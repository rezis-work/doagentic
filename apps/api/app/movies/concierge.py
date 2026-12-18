from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any, Literal
from urllib.parse import quote, quote_plus
from zoneinfo import ZoneInfo

import httpx
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.agent.tools import embed_text
from app.config import get_settings
from app.db.postgres import db
from app.diet.planner import resolve_youtube_batch
from app.events.bus import event_bus
from app.llm import openai_parse_kwargs
from app.schemas.models import (
    CalendarEvent,
    MovieItem,
    MovieMediaType,
    MovieSearchResult,
    MovieTasteProfile,
)

logger = logging.getLogger("do-agentic.movies")

_GEORGIAN_RE = re.compile(r"[\u10A0-\u10FF]")
_IMDB_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


def _resize_imdb_poster(url: str, width: int = 500) -> str:
    """Resize huge Amazon/IMDb poster URLs to crisp mobile-friendly ~500px posters."""
    if not url:
        return ""
    if "._V1_" in url:
        base, _ = url.split("._V1_", 1)
        return f"{base}._V1_SX{width}.jpg"
    return url


def _safe_tz(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Asia/Tbilisi")
    except Exception:
        return ZoneInfo("Asia/Tbilisi")


def _justwatch_url(title: str) -> str:
    return f"https://www.justwatch.com/us/search?q={quote_plus(title)}"


# ---------- Live Movie Provider (IMDb + TVMaze + Optional TMDB + Direct YouTube Trailers) ----------


async def search_movies_live(
    query: str,
    *,
    limit: int = 8,
    http_client: httpx.AsyncClient | None = None,
) -> list[MovieSearchResult]:
    """
    Zero-key live movie & series search using IMDb's public suggestion API.
    Returns verified IMDb IDs (`tt...`), official posters, release years, and lead cast in ~0.3s!
    """
    q = query.strip()
    if len(q) < 2:
        return []

    first_char = next((ch.lower() for ch in q if ch.isalnum() and ch.isascii()), "a")
    url = f"https://v3.sg.media-imdb.com/suggestion/{first_char}/{quote(q)}.json"

    try:
        if http_client is not None:
            res = await http_client.get(url, timeout=4.0)
        else:
            async with httpx.AsyncClient(timeout=4.0, headers=_IMDB_HEADERS) as client:
                res = await client.get(url)
        if res.status_code != 200:
            return []
        data = res.json()
    except Exception:
        logger.debug("IMDb search failed for %s", q)
        return []

    results: list[MovieSearchResult] = []
    for item in data.get("d") or []:
        if not isinstance(item, dict):
            continue
        imdb_id = str(item.get("id") or "")
        if not imdb_id.startswith("tt"):
            continue
        title = str(item.get("l") or "").strip()
        if not title:
            continue
        qid = str(item.get("qid") or item.get("q") or "").lower()
        media_type: MovieMediaType = (
            "series" if any(k in qid for k in ("tvseries", "tvminiseries", "tv series", "mini")) else "movie"
        )
        img_obj = item.get("i")
        poster = _resize_imdb_poster(str(img_obj.get("imageUrl") or "")) if isinstance(img_obj, dict) else ""
        year_val = item.get("y")
        year = int(year_val) if isinstance(year_val, int) else None
        cast_summary = str(item.get("s") or "").strip()
        results.append(
            MovieSearchResult(
                imdb_id=imdb_id,
                title=title,
                media_type=media_type,
                year=year,
                poster_url=poster,
                cast_summary=cast_summary,
                imdb_url=f"https://www.imdb.com/title/{imdb_id}/",
            )
        )
        if len(results) >= limit:
            break
    return results


async def _fetch_tvmaze_series(
    title: str,
    http_client: httpx.AsyncClient,
) -> dict[str, Any] | None:
    try:
        res = await http_client.get(
            f"https://api.tvmaze.com/search/shows?q={quote_plus(title)}",
            timeout=3.0,
        )
        if res.status_code != 200:
            return None
        arr = res.json()
        if isinstance(arr, list) and arr:
            show = arr[0].get("show")
            if isinstance(show, dict):
                return show
    except Exception:
        pass
    return None


async def _fetch_tmdb_details(
    title: str,
    media_type: MovieMediaType,
    year: int | None,
    http_client: httpx.AsyncClient,
) -> dict[str, Any] | None:
    """Optional TMDB enrichment when TMDB_API_KEY is configured."""
    key = get_settings().tmdb_api_key.strip()
    if not key:
        return None
    kind = "tv" if media_type == "series" else "movie"
    params: dict[str, Any] = {"api_key": key, "query": title}
    if year and kind == "movie":
        params["year"] = year
    try:
        res = await http_client.get(f"https://api.themoviedb.org/3/search/{kind}", params=params, timeout=3.5)
        if res.status_code != 200:
            return None
        items = res.json().get("results") or []
        if items:
            return items[0]
    except Exception:
        pass
    return None


async def enrich_movie_live(
    *,
    title: str,
    english_title: str = "",
    media_type: MovieMediaType = "movie",
    year: int | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """
    Resolve verified IMDb ID, official high-res poster, cast, IMDb URL & JustWatch link
    in ~0.3-0.6s with ZERO API keys required (and auto-enriches with TMDB if key is set).
    """
    search_q = (english_title or title).strip()
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=4.0, headers=_IMDB_HEADERS)
    try:
        hits = await search_movies_live(search_q, limit=5, http_client=client)
        best: MovieSearchResult | None = None
        if hits:
            # Prefer exact media_type & year match when available
            for h in hits:
                if h.media_type == media_type and (year is None or h.year is None or abs(h.year - year) <= 1):
                    best = h
                    break
            best = best or hits[0]

        imdb_id = best.imdb_id if best else None
        poster_url = best.poster_url if best else ""
        resolved_year = best.year if (best and best.year) else year
        cast_list = [c.strip() for c in (best.cast_summary.split(",") if best and best.cast_summary else []) if c.strip()][:5]
        imdb_url = best.imdb_url if best else f"https://www.imdb.com/find/?q={quote_plus(search_q)}"
        rating: float | None = None

        if media_type == "series" and (not poster_url or rating is None):
            tv = await _fetch_tvmaze_series(search_q, client)
            if tv:
                if not poster_url:
                    img = tv.get("image") or {}
                    poster_url = str(img.get("medium") or img.get("original") or "")
                r_avg = (tv.get("rating") or {}).get("average")
                if isinstance(r_avg, (int, float)):
                    rating = round(float(r_avg), 1)
                ext_imdb = (tv.get("externals") or {}).get("imdb")
                if not imdb_id and ext_imdb:
                    imdb_id = str(ext_imdb)
                    imdb_url = f"https://www.imdb.com/title/{imdb_id}/"

        if get_settings().tmdb_api_key.strip():
            tm = await _fetch_tmdb_details(search_q, media_type, resolved_year, client)
            if tm:
                if tm.get("poster_path"):
                    poster_url = f"https://image.tmdb.org/t/p/w500{tm['poster_path']}"
                if isinstance(tm.get("vote_average"), (int, float)) and tm["vote_average"] > 0:
                    rating = round(float(tm["vote_average"]), 1)

        return {
            "imdb_id": imdb_id,
            "poster_url": poster_url,
            "year": resolved_year,
            "cast": cast_list,
            "imdb_url": imdb_url,
            "watch_url": _justwatch_url(search_q),
            "provider_rating": rating,
        }
    finally:
        if own_client:
            await client.aclose()


# ---------- AI Taste-Learning Concierge ----------


class _MoviePickDraft(BaseModel):
    title: str = Field(description="Movie or series title (localized or well-known title in user's language)")
    english_title: str = Field(
        description="Exact original/English title for accurate IMDb & YouTube trailer lookup (e.g. 'Interstellar', 'Parasite')"
    )
    media_type: MovieMediaType = "movie"
    year: int = Field(ge=1920, le=2027)
    runtime_mins: int = Field(ge=15, le=300, description="Movie runtime in minutes, or average episode length for series")
    imdb_rating: float = Field(ge=1.0, le=10.0, description="Approximate well-known IMDb rating e.g. 8.4")
    genres: list[str] = Field(description="2-4 clean genre tags e.g. ['Sci-Fi', 'Thriller', 'Drama']")
    director: str = Field(description="Director or series creator name")
    overview: str = Field(description="Compelling 2-sentence spoiler-free synopsis in the user's language")
    why_for_you: str = Field(
        description="Personal 1-2 sentence pitch referencing the user's specific taste/loved movies in their language"
    )
    match_score: int = Field(ge=60, le=99, description="Honest personalized match score 60-99")


class _MovieSuggestionsDraft(BaseModel):
    picks: list[_MoviePickDraft]
    updated_taste_summary: str = Field(
        description="Crisp 1-2 sentence evolving summary of this user's cinema taste DNA in their language"
    )
    agent_reply: str = Field(
        description="Warm 1-sentence personal curator intro in the user's language"
    )


async def _record_cinema_memory(user_id: str, text: str) -> None:
    """Persist loved/disliked cinema signals into pgvector semantic memory so the whole agent learns."""
    try:
        vec = await embed_text(text)
        await db.add_memory(user_id, text, "preference", vec, source_goal_id=None)
    except Exception:
        logger.debug("Optional cinema memory save skipped")


async def learn_from_movie_reaction(
    user_id: str,
    movie: MovieItem,
    *,
    previous_reaction: str = "none",
) -> MovieTasteProfile:
    """
    Immediately evolve the user's Cinema Taste Profile whenever they Love, Like, or Dislike a movie!
    """
    profile = await db.get_or_create_movie_profile(user_id)
    fav_genres = list(profile.favorite_genres)
    dis_genres = list(profile.disliked_genres)
    fav_dirs = list(profile.favorite_directors)

    def _add_unique(lst: list[str], item: str, cap: int) -> list[str]:
        clean = item.strip()
        if not clean:
            return lst
        low = clean.lower()
        existing = [x for x in lst if x.lower() != low]
        return ([clean] + existing)[:cap]

    if movie.reaction in ("loved", "liked"):
        for g in movie.genres[:4]:
            fav_genres = _add_unique(fav_genres, g, 12)
            dis_genres = [x for x in dis_genres if x.lower() != g.lower()]
        if movie.director:
            fav_dirs = _add_unique(fav_dirs, movie.director, 10)
        if movie.reaction == "loved" and previous_reaction != "loved":
            genres_txt = ", ".join(movie.genres[:3])
            asyncio.create_task(
                _record_cinema_memory(
                    user_id,
                    f"Loves the {movie.media_type} '{movie.title}' ({movie.year or ''})"
                    + (f" [{genres_txt}]" if genres_txt else "")
                    + (f" directed by {movie.director}" if movie.director else ""),
                )
            )
    elif movie.reaction == "disliked":
        # Only add a genre to disliked if it isn't already a strong favorite
        fav_low = {g.lower() for g in fav_genres}
        for g in movie.genres[:2]:
            if g.lower() not in fav_low:
                dis_genres = _add_unique(dis_genres, g, 8)
        if previous_reaction != "disliked":
            asyncio.create_task(
                _record_cinema_memory(
                    user_id,
                    f"Dislikes / skipped the {movie.media_type} '{movie.title}' — avoid similar picks.",
                )
            )

    return await db.update_movie_profile(
        user_id,
        favorite_genres=fav_genres,
        disliked_genres=dis_genres,
        favorite_directors=fav_dirs,
    )


async def suggest_personalized_movies(
    user_id: str,
    *,
    prompt: str = "",
    media_type: Literal["any", "movie", "series"] = "any",
    count: int = 5,
    lang: str = "en",
) -> tuple[list[MovieItem], MovieTasteProfile, str]:
    """
    Generate hyper-personalized movie/series picks using the user's tier AI model + Taste DNA,
    enrich with live IMDb posters & direct YouTube trailers, persist to Postgres, and emit SSE.
    """
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OpenAI API key is not configured.")

    profile = await db.get_or_create_movie_profile(user_id)
    existing = await db.list_user_movies(user_id, limit=150)
    memories = await db.list_memories(user_id, limit=15)

    loved = [m for m in existing if m.reaction == "loved"]
    liked = [m for m in existing if m.reaction == "liked"]
    watchlist = [m for m in existing if m.status == "watchlist"]
    disliked = [m for m in existing if m.reaction == "disliked" or m.status == "dismissed"]
    all_seen_titles = [f"{m.title} ({m.year})" if m.year else m.title for m in existing[:100]]

    effective_lang: Literal["en", "ka"] = (
        "ka" if (_GEORGIAN_RE.search(prompt) or lang == "ka") else "en"
    )
    lang_rule = (
        "Write `overview`, `why_for_you`, `updated_taste_summary`, and `agent_reply` in rich, natural Georgian (ქართული). "
        "Keep `english_title` in exact English for IMDb/YouTube lookup, and `title` cleanly readable (e.g. Georgian or iconic original title)."
        if effective_lang == "ka"
        else "Write `overview`, `why_for_you`, `updated_taste_summary`, and `agent_reply` in crisp, cinematic English."
    )

    media_rule = (
        "Suggest ONLY movies (`media_type='movie'`)."
        if media_type == "movie"
        else "Suggest ONLY TV series / miniseries (`media_type='series'`)."
        if media_type == "series"
        else "Suggest a great mix of movies and/or series tailored to the user's mood."
    )

    taste_lines = [
        f"FAVORITE GENRES: {', '.join(profile.favorite_genres) or '(learning)'}",
        f"DISLIKED GENRES: {', '.join(profile.disliked_genres) or '(none)'}",
        f"FAVORITE DIRECTORS: {', '.join(profile.favorite_directors) or '(learning)'}",
        f"PREFERRED LANGUAGES: {', '.join(profile.preferred_languages) or '(any)'}",
        f"USER TASTE NOTES: {profile.taste_notes or '(none)'}",
        f"PRIOR TASTE SUMMARY: {profile.taste_summary or '(first session)'}",
        "",
        "MOVIES / SERIES THIS USER LOVED (HIGHEST SIGNAL — MATCH THIS MAGIC!):",
        *(
            [
                f"- ❤️ {m.title} ({m.year or '?'}) [{', '.join(m.genres)}] dir: {m.director}"
                + (f" — note: {m.user_note}" if m.user_note else "")
                for m in loved[:15]
            ]
            or ["- (None added yet — pick universally acclaimed crowd-pleasers & hidden gems matching their request)"]
        ),
        "",
        "MOVIES LIKED / ON WATCHLIST:",
        *(
            [f"- 👍 {m.title} ({m.year or '?'})" for m in (liked + watchlist)[:12]]
            or ["- (None yet)"]
        ),
        "",
        "DISLIKED / SKIPPED (STRONG NEGATIVE SIGNAL — AVOID THIS STYLE):",
        *([f"- 👎 {m.title} ({', '.join(m.genres)})" for m in disliked[:12]] or ["- (None)"]),
        "",
        "DO NOT RECOMMEND ANY OF THESE ALREADY SEEN/SUGGESTED TITLES:",
        ", ".join(all_seen_titles) if all_seen_titles else "(none yet)",
    ]
    if memories:
        taste_lines.append("\nGENERAL USER MEMORIES:")
        taste_lines.extend([f"- {mem.content}" for mem in memories[:6]])

    system_prompt = (
        "You are `do.`'s Personal Cinema Concierge — with the taste of an elite film curator who truly knows this user.\n"
        f"Recommend EXACTLY {count} REAL, acclaimed, genuinely existing movies/series.\n"
        f"{media_rule}\n"
        "Rules:\n"
        "- NEVER invent fake movies, directors, or years. Every pick must be a real film/series.\n"
        "- NEVER repeat any title in the 'DO NOT RECOMMEND' list.\n"
        "- Balance 1-2 spot-on masterpieces with 1-2 thrilling deeper cuts / hidden gems they might not have discovered yet.\n"
        "- Make `why_for_you` genuinely personal — reference their loved films, themes, pacing, or current mood.\n"
        f"- {lang_rule}"
    )

    user_content = (
        "\n".join(taste_lines)
        + f"\n\nCURRENT MOOD / REQUEST:\n{prompt.strip() or 'Surprise me with your best personalized picks for tonight!'}"
    )

    target_model = await db.get_user_model_for_task(user_id, "primary")
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.beta.chat.completions.parse(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        response_format=_MovieSuggestionsDraft,
        **openai_parse_kwargs(model=target_model, max_tokens=2800, temperature=0.45, reasoning_effort="low"),
    )
    parsed = resp.choices[0].message.parsed
    usage = resp.usage
    if usage and (usage.prompt_tokens or usage.completion_tokens):
        next_wallet = await db.record_token_usage(
            user_id,
            None,
            f"movie_suggest [{target_model}]",
            int(usage.prompt_tokens or 0),
            int(usage.completion_tokens or 0),
        )
        await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))

    if not parsed or not parsed.picks:
        raise RuntimeError("Could not curate movie suggestions.")

    # Concurrently enrich ALL picks with real IMDb posters + YouTube official trailers (~1.5s total!)
    picks = parsed.picks[:count]
    async with httpx.AsyncClient(timeout=4.0, headers=_IMDB_HEADERS) as http_client:
        enrich_tasks = [
            enrich_movie_live(
                title=p.title,
                english_title=p.english_title,
                media_type=p.media_type,
                year=p.year,
                http_client=http_client,
            )
            for p in picks
        ]
        yt_queries = {
            f"p_{i}": (p.english_title, f"{p.english_title} {p.year} official trailer")
            for i, p in enumerate(picks)
        }
        enriched_list, yt_map = await asyncio.gather(
            asyncio.gather(*enrich_tasks, return_exceptions=True),
            resolve_youtube_batch(yt_queries, default_suffix=None, max_total_secs=5.5),
        )

    saved_items: list[MovieItem] = []
    for idx, p in enumerate(picks):
        enr = enriched_list[idx] if isinstance(enriched_list[idx], dict) else {}
        yt_url, _yt_title = yt_map.get(
            f"p_{idx}",
            (f"https://www.youtube.com/results?search_query={quote_plus(p.english_title + ' official trailer')}", ""),
        )
        rating = enr.get("provider_rating") or p.imdb_rating
        item = await db.upsert_user_movie(
            user_id,
            title=p.title.strip(),
            imdb_id=enr.get("imdb_id"),
            media_type=p.media_type,
            year=enr.get("year") or p.year,
            runtime_mins=int(p.runtime_mins),
            imdb_rating=round(float(rating), 1) if rating else None,
            genres=[g.strip()[:28] for g in p.genres if g and g.strip()][:4],
            director=p.director.strip()[:100],
            cast=enr.get("cast") or [],
            poster_url=str(enr.get("poster_url") or ""),
            trailer_url=yt_url,
            imdb_url=str(enr.get("imdb_url") or f"https://www.imdb.com/find/?q={quote_plus(p.english_title)}"),
            watch_url=str(enr.get("watch_url") or _justwatch_url(p.english_title)),
            overview=p.overview.strip()[:700],
            why_for_you=p.why_for_you.strip()[:450],
            match_score=int(p.match_score),
            status="suggested",
            reaction="none",
        )
        saved_items.append(item)

    updated_profile = await db.update_movie_profile(
        user_id,
        taste_summary=parsed.updated_taste_summary.strip()[:500],
    )

    all_movies = await db.list_user_movies(user_id)
    await event_bus.publish(
        user_id,
        "movies.updated",
        {
            "profile": updated_profile.model_dump(mode="json"),
            "movies": [m.model_dump(mode="json") for m in all_movies],
        },
    )
    return saved_items, updated_profile, parsed.agent_reply.strip()


async def add_favorite_movie(
    user_id: str,
    *,
    title: str,
    imdb_id: str | None = None,
    media_type: MovieMediaType = "movie",
    year: int | None = None,
    poster_url: str | None = None,
    status: str = "watched",
    reaction: str = "loved",
    user_note: str = "",
) -> tuple[MovieItem, MovieTasteProfile]:
    """Add any movie/series directly to the user's library (with live poster + trailer enrichment) and learn from it."""
    enr = await enrich_movie_live(title=title, english_title=title, media_type=media_type, year=year)
    yt_map = await resolve_youtube_batch(
        {"fav": (title, f"{title} {year or ''} official trailer".strip())},
        default_suffix=None,
        max_total_secs=4.0,
    )
    trailer_url = yt_map["fav"][0]
    final_imdb_id = imdb_id or enr.get("imdb_id")
    final_imdb_url = (
        f"https://www.imdb.com/title/{final_imdb_id}/"
        if final_imdb_id
        else str(enr.get("imdb_url") or f"https://www.imdb.com/find/?q={quote_plus(title)}")
    )

    movie = await db.upsert_user_movie(
        user_id,
        title=title.strip(),
        imdb_id=final_imdb_id,
        media_type=media_type,
        year=year or enr.get("year"),
        imdb_rating=enr.get("provider_rating"),
        cast=enr.get("cast") or [],
        poster_url=(poster_url or str(enr.get("poster_url") or "")),
        trailer_url=trailer_url,
        imdb_url=final_imdb_url,
        watch_url=str(enr.get("watch_url") or _justwatch_url(title)),
        match_score=99 if reaction == "loved" else 90,
        status=status,
        reaction=reaction,
        user_note=user_note,
    )
    profile = await learn_from_movie_reaction(user_id, movie)
    all_movies = await db.list_user_movies(user_id)
    await event_bus.publish(
        user_id,
        "movies.updated",
        {
            "profile": profile.model_dump(mode="json"),
            "movies": [m.model_dump(mode="json") for m in all_movies],
        },
    )
    return movie, profile


async def schedule_movie_night(
    user_id: str,
    movie: MovieItem,
    *,
    date_iso: str | None = None,
    time_local: str = "21:00",
    timezone_name: str | None = None,
    lang: str = "en",
) -> tuple[MovieItem, CalendarEvent, str]:
    """1-tap Schedule Movie Night into the user's Agentic Calendar with trailer & streaming link."""
    cal_prefs = await db.get_or_create_calendar_prefs(user_id)
    tz_str = timezone_name or cal_prefs.timezone or "Asia/Tbilisi"
    tz = _safe_tz(tz_str)
    now_local = datetime.now(tz)

    hh, mm = 21, 0
    try:
        p = time_local.split(":")
        hh, mm = max(0, min(23, int(p[0]))), max(0, min(59, int(p[1])))
    except Exception:
        pass

    if date_iso:
        try:
            target_date = date.fromisoformat(date_iso)
        except Exception:
            target_date = now_local.date()
    else:
        target_date = now_local.date()
        if now_local.hour > hh or (now_local.hour == hh and now_local.minute >= mm):
            target_date = (now_local + timedelta(days=1)).date()

    starts_local = datetime.combine(target_date, dt_time(hh, mm), tzinfo=tz)
    dur_mins = movie.runtime_mins if (movie.runtime_mins and movie.runtime_mins >= 25) else 120
    ends_local = starts_local + timedelta(minutes=dur_mins)

    is_ka = lang == "ka"
    ev_title = (
        f"🎬 კინოს საღამო: {movie.title}" if is_ka else f"🎬 Movie Night: {movie.title}"
    )
    notes_parts = []
    meta_bits = []
    if movie.year:
        meta_bits.append(str(movie.year))
    if movie.imdb_rating:
        meta_bits.append(f"★ {movie.imdb_rating}")
    if movie.runtime_mins:
        meta_bits.append(f"{movie.runtime_mins} min")
    if movie.genres:
        meta_bits.append(", ".join(movie.genres[:3]))
    if meta_bits:
        notes_parts.append(" · ".join(meta_bits))
    if movie.overview:
        notes_parts.append(movie.overview)
    if movie.trailer_url:
        notes_parts.append(f"▶️ Trailer: {movie.trailer_url}")
    if movie.watch_url:
        notes_parts.append(f"🍿 Where to watch: {movie.watch_url}")
    if movie.imdb_url:
        notes_parts.append(f"⭐ IMDb: {movie.imdb_url}")

    ev = await db.create_calendar_event(
        user_id=user_id,
        title=ev_title,
        notes="\n\n".join(notes_parts),
        location="",
        starts_at=starts_local.astimezone(timezone.utc),
        ends_at=ends_local.astimezone(timezone.utc),
        all_day=False,
        source="agent",
        remind_before_mins=cal_prefs.default_reminders or [60, 0],
    )

    next_status = "watchlist" if movie.status == "suggested" else movie.status
    updated = await db.update_user_movie(
        movie.id,
        user_id,
        status=next_status,
        calendar_event_id=ev.id,
    )
    assert updated is not None

    all_events = await db.list_calendar_events(user_id)
    await event_bus.publish(
        user_id,
        "calendar.updated",
        {"events": [e.model_dump(mode="json") for e in all_events], "prefs": cal_prefs.model_dump(mode="json")},
    )
    profile = await db.get_or_create_movie_profile(user_id)
    all_movies = await db.list_user_movies(user_id)
    await event_bus.publish(
        user_id,
        "movies.updated",
        {"profile": profile.model_dump(mode="json"), "movies": [m.model_dump(mode="json") for m in all_movies]},
    )

    reply = (
        f"🎬 „{movie.title}“ ჩაინიშნა კალენდარში: {target_date.isoformat()} · {hh:02d}:{mm:02d}!"
        if is_ka
        else f"🎬 Scheduled Movie Night for “{movie.title}” on {target_date.isoformat()} at {hh:02d}:{mm:02d}!"
    )
    return updated, ev, reply
