import asyncio
import re
from urllib.parse import quote_plus

import httpx
from ddgs import DDGS
from langchain_openai import OpenAIEmbeddings
from tavily import AsyncTavilyClient

from app.config import get_settings
from app.schemas.models import ActionButton

URL_REGEX = re.compile(r"https?://[^\s<>\"']+")
AD_DOMAINS = (
    "bing.com/aclick",
    "duckduckgo.com/y.js",
    "googleadservices.com",
    "doubleclick.net",
    "example.com",
)


def is_clean_url(url: str | None) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    lower = url.lower()
    return not any(bad in lower for bad in AD_DOMAINS)


def amazon_search_url(query: str) -> str:
    return f"https://www.amazon.com/s?k={quote_plus(query.strip())}"


def google_shopping_url(query: str) -> str:
    return f"https://www.google.com/search?tbm=shop&q={quote_plus(query.strip())}"


def google_maps_url(query: str) -> str:
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(query.strip())}"


def google_flights_url(query: str) -> str:
    return f"https://www.google.com/travel/flights?q={quote_plus(query.strip())}"


_tavily_disabled = False


def normalize_actions(
    actions: list[ActionButton],
    verified_urls: set[str] | None = None,
) -> list[ActionButton]:
    """Ensure every ActionButton has a valid, real, properly encoded URL or payload."""
    cleaned: list[ActionButton] = []
    seen: set[str] = set()
    known = verified_urls or set()
    for idx, act in enumerate(actions):
        key = f"{act.kind}:{act.label.lower().strip()}"
        if key in seen:
            continue

        if act.kind in ("mail", "calendar", "copy"):
            cleaned.append(act.model_copy(update={"id": act.id or f"act_{idx + 1}"}))
            seen.add(key)
            continue

        url = act.url
        # Prevent hallucinated Amazon ASINs like /dp/B07... unless verified from search
        if url and "amazon.com/dp/" in url.lower() and url not in known:
            url = None

        if not is_clean_url(url):
            q = (
                act.label.replace("Shop on Amazon", "")
                .replace("Buy on Amazon", "")
                .replace("Shop ", "")
                .replace("Buy ", "")
                .replace("Open in Google Maps: ", "")
                .replace("Open in Google Maps", "")
                .strip()
            ) or act.label
            if act.kind == "shop":
                url = amazon_search_url(q) if "amazon" in act.label.lower() else google_shopping_url(q)
            elif act.kind == "maps":
                url = google_maps_url(q)
            elif act.kind == "flights":
                url = google_flights_url(q)
            else:
                continue

        cleaned.append(act.model_copy(update={"id": act.id or f"act_{idx + 1}", "url": url}))
        seen.add(key)
    return cleaned


async def embed_text(text: str) -> list[float]:
    settings = get_settings()
    embeddings = OpenAIEmbeddings(
        api_key=settings.openai_api_key,
        model=settings.openai_embedding_model,
    )
    return await embeddings.aembed_query(text[:4000])


def _ddgs_search_sync(query: str, max_results: int = 5) -> list[dict[str, str]]:
    try:
        raw = DDGS().text(query, max_results=max_results + 5)
        results: list[dict[str, str]] = []
        for item in raw or []:
            href = str(item.get("href") or item.get("link") or "")
            if not is_clean_url(href):
                continue
            results.append(
                {
                    "title": str(item.get("title", "")).strip(),
                    "url": href,
                    "snippet": str(item.get("body") or item.get("snippet") or "")[:700],
                }
            )
            if len(results) >= max_results:
                break
        return results
    except Exception:
        return []


async def web_search(query: str, max_results: int = 5) -> tuple[list[dict[str, str]], str]:
    """
    Live web search: tries Tavily first if configured, automatically falls back to
    zero-key DuckDuckGo (`ddgs`) so the agent always returns real live URLs.
    Returns (results, provider_name).
    """
    global _tavily_disabled
    settings = get_settings()
    if settings.tavily_api_key and not _tavily_disabled:
        raw_key = settings.tavily_api_key.strip()
        candidate_keys = [raw_key]
        if not raw_key.startswith("tvly-"):
            candidate_keys.append(f"tvly-{raw_key}")

        auth_failed_all = True
        for key in candidate_keys:
            try:
                client = AsyncTavilyClient(api_key=key)
                resp = await client.search(
                    query=query,
                    max_results=max_results,
                    search_depth="basic",
                    include_answer=True,
                )
                auth_failed_all = False
                results: list[dict[str, str]] = []
                if resp.get("answer"):
                    results.append(
                        {
                            "title": "Quick Synthesis",
                            "url": "",
                            "snippet": str(resp["answer"])[:800],
                        }
                    )
                for item in resp.get("results", []):
                    href = str(item.get("url", ""))
                    if is_clean_url(href):
                        results.append(
                            {
                                "title": str(item.get("title", "")),
                                "url": href,
                                "snippet": str(item.get("content", ""))[:700],
                            }
                        )
                if results:
                    return results, "tavily"
            except Exception as exc:
                if "unauthorized" not in str(exc).lower() and "invalid" not in str(exc).lower():
                    auth_failed_all = False
                continue
        if auth_failed_all:
            _tavily_disabled = True

    # Zero-key DuckDuckGo fallback
    ddg_results = await asyncio.to_thread(_ddgs_search_sync, query, max_results)
    return ddg_results, "ddgs"


async def fetch_urls_from_text(text: str) -> list[dict[str, str]]:
    """Detect URLs inside a raw intent and fetch lightweight readable snippets."""
    urls = URL_REGEX.findall(text)[:2]
    fetched: list[dict[str, str]] = []
    if not urls:
        return fetched

    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
        for url in urls:
            try:
                res = await client.get(
                    url,
                    headers={"User-Agent": "do-agentic-bot/0.1"},
                )
                if res.status_code == 200 and "text" in res.headers.get("content-type", ""):
                    clean = re.sub(r"<script[\s\S]*?</script>", " ", res.text, flags=re.I)
                    clean = re.sub(r"<style[\s\S]*?</style>", " ", clean, flags=re.I)
                    clean = re.sub(r"<[^>]+>", " ", clean)
                    clean = re.sub(r"\s+", " ", clean).strip()
                    fetched.append({"title": url, "url": url, "snippet": clean[:1800]})
            except Exception:
                continue
    return fetched
