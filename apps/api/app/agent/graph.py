import json
import re
from typing import Any, Literal, TypedDict

import tiktoken
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from app.agent.tools import (
    amazon_search_url,
    embed_text,
    fetch_urls_from_text,
    google_flights_url,
    google_maps_url,
    google_shopping_url,
    is_clean_url,
    normalize_actions,
    web_search,
)
from app.config import get_settings
from app.db.postgres import db
from app.events.bus import event_bus
from app.llm import make_chat_llm
from app.schemas.models import (
    ActionButton,
    AttachmentMeta,
    AutonomyLevel,
    ChoiceCardPayload,
    ConfirmCardPayload,
    DraftCardPayload,
    FinalArtifact,
    FinalArtifactLink,
    FollowUpSuggestion,
    GoalResponse,
    MissionState,
    MissionStep,
    PlanCardPayload,
)
from app.storage.tigris import StorageService


class TriageDecision(BaseModel):
    title: str = Field(description="Clean 3-7 word title capturing the user's goal")
    recommended_card_type: Literal["choice", "draft", "plan", "confirm"] = Field(
        description=(
            "Best morphing UI card for this intent: "
            "'choice' for researching/comparing options, gifts, places, tools, purchases; "
            "'draft' for writing emails, replies, messages, posts, outlines; "
            "'plan' for multi-step goals, trips, projects, workflows; "
            "'confirm' for single clear actions or reminders needing a simple go/no-go."
        )
    )
    needs_web_search: bool = Field(
        description="True if live web research will make the prepared options/facts much better"
    )
    search_queries: list[str] = Field(
        default_factory=list,
        description="1-2 focused web search queries if needs_web_search is True",
    )
    can_auto_handle: bool = Field(
        description="True ONLY if autonomy is 'handle' and the agent can produce a complete final outcome without needing a human decision"
    )


class LearnedPreference(BaseModel):
    should_remember: bool = Field(
        description="True if the user's action/steer reveals a durable personal preference worth remembering for future goals"
    )
    memory_text: str = Field(
        default="",
        description="Short, reusable preference statement e.g. 'Prefers concise, warm email replies' or 'Likes thoughtful gifts under $100'",
    )
    category: Literal["preference", "style", "budget", "context"] = "preference"


class UserStepPrep(BaseModel):
    step_id: str
    actions: list[ActionButton] = Field(default_factory=list)


class UserStepsPrepBatch(BaseModel):
    items: list[UserStepPrep] = Field(default_factory=list)


class MissionStepExecutionPlan(BaseModel):
    search_query: str = Field(
        description="Focused live web search query to gather real venues, products, hotels, or facts for this step"
    )
    execution_mode: Literal["needs_choice", "complete_step"] = Field(
        description=(
            "Pick 'needs_choice' if this step involves selecting between distinct options the user should pick "
            "(e.g., hotels, neighborhoods, gifts, restaurants to book). "
            "Pick 'complete_step' if the agent can directly produce a concrete curated result with real links "
            "(e.g., walking route, viewpoint list, food shortlist, checklist)."
        )
    )


class MissionStepOutcome(BaseModel):
    outcome_summary: str = Field(description="Crisp 1-2 sentence summary of what the agent prepared for this step")
    highlights: list[str] = Field(description="3-5 concrete, specific findings/items (real names, times, tips)")
    actions: list[ActionButton] = Field(
        default_factory=list,
        description="1-4 clickable ActionButtons (Google Maps links, real web URLs from search, booking/shopping/flight links)",
    )


class AgentState(TypedDict, total=False):
    user_id: str
    goal_id: str
    lang: Literal["en", "ka"]
    raw_intent: str
    autonomy: AutonomyLevel
    attachments: list[dict[str, Any]]
    title: str
    recalled_memories: list[str]
    card_type: Literal["choice", "draft", "plan", "confirm"]
    can_auto_handle: bool
    research_notes: list[str]
    sources: list[dict[str, str]]
    steer_history: list[str]
    current_card: dict[str, Any] | None
    mission: dict[str, Any] | None
    active_mission_step_id: str | None
    single_step_only: bool
    last_decision: dict[str, Any] | None
    final_artifact: dict[str, Any] | None
    next_route: Literal[
        "research",
        "compose",
        "start_mission",
        "execute_mission_step",
        "finalize",
        "end",
    ]
    iteration: int


GEORGIAN_CHAR_RE = re.compile(r"[\u10A0-\u10FF]")


def resolve_lang(requested_lang: str | None, text: str = "") -> Literal["en", "ka"]:
    """Use Georgian if UI is set to 'ka' OR the user writes in Georgian script."""
    if requested_lang == "ka" or GEORGIAN_CHAR_RE.search(text or ""):
        return "ka"
    return "en"


def _lang_rule(lang: Literal["en", "ka"]) -> str:
    if lang == "ka":
        return (
            " LANGUAGE REQUIREMENT: Write ALL user-facing text (titles, headlines, agent_note, option titles/subtitles/pros/tradeoffs, "
            "drafts, plan steps, steering_chips, tone_chips, action button labels, dossier sections, summaries, highlights, follow_ups, and learned memories) "
            "in clean, natural, idiomatic Georgian (ქართული ენა, მხედრული დამწერლობა). "
            "STRICT SCRIPT RULE: Use ONLY Georgian script (ა-ჰ), standard punctuation, numbers, and proper Latin brand/place names or URLs — "
            "NEVER output Chinese, Japanese, Russian/Cyrillic, or mixed random characters. Keep JSON field keys, IDs, enum values, and URLs unchanged."
        )
    return ""


def _t(lang: Literal["en", "ka"], en: str, ka: str) -> str:
    return ka if lang == "ka" else en


def _get_llm(temperature: float = 0.3, model: str | None = None) -> ChatOpenAI:
    return make_chat_llm(model=model, temperature=temperature, reasoning_effort="low")


async def _invoke_metered(
    user_id: str,
    goal_id: str | None,
    operation: str,
    runnable: Any,
    messages: list[Any],
    lang: Literal["en", "ka"] = "en",
) -> Any:
    """Execute an OpenAI call, injecting language rules cleanly, metering exact tokens, and streaming SSE wallet update."""
    patched = list(messages)
    rule = _lang_rule(lang)
    if rule and patched and isinstance(patched[0], SystemMessage):
        patched[0] = SystemMessage(content=str(patched[0].content) + rule)
    cb = UsageMetadataCallbackHandler()
    result = await runnable.ainvoke(patched, config={"callbacks": [cb]})
    prompt_tokens = 0
    completion_tokens = 0
    for meta in cb.usage_metadata.values():
        prompt_tokens += int(meta.get("input_tokens", 0))
        completion_tokens += int(meta.get("output_tokens", 0))
    if prompt_tokens + completion_tokens > 0:
        wallet = await db.record_token_usage(
            user_id=user_id,
            goal_id=goal_id,
            operation=operation,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        await event_bus.publish(user_id, "tokens.updated", wallet.model_dump(mode="json"))
    return result


async def _embed_metered(user_id: str, goal_id: str | None, operation: str, text: str) -> list[float]:
    vec = await embed_text(text)
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        toks = len(enc.encode(text[:4000]))
    except Exception:
        toks = max(1, len(text[:4000]) // 4)
    wallet = await db.record_token_usage(
        user_id=user_id,
        goal_id=goal_id,
        operation=operation,
        prompt_tokens=toks,
        completion_tokens=0,
    )
    await event_bus.publish(user_id, "tokens.updated", wallet.model_dump(mode="json"))
    return vec


async def _emit_step(user_id: str, goal_id: str, message: str, step_type: str = "info") -> None:
    event = await db.add_activity(user_id, goal_id, message, step_type)
    goal = await db.update_goal(goal_id, current_step=message)
    await event_bus.publish(user_id, "agent.step", event.model_dump(mode="json"))
    if goal:
        await event_bus.publish(user_id, "goal.updated", goal.model_dump(mode="json"))


async def _publish_goal(user_id: str, goal_id: str) -> None:
    goal = await db.get_goal(goal_id)
    if goal:
        await event_bus.publish(user_id, "goal.updated", goal.model_dump(mode="json"))


def _sanitize_choice_card(card: ChoiceCardPayload) -> ChoiceCardPayload:
    cleaned_options = []
    for opt in card.options:
        clean_url = opt.url if is_clean_url(opt.url) else None
        shop_q = opt.shop_query or opt.title
        cleaned_options.append(opt.model_copy(update={"url": clean_url, "shop_query": shop_q}))
    return card.model_copy(update={"options": cleaned_options})


def _ensure_fallback_actions(
    artifact: FinalArtifact,
    card: dict[str, Any] | None,
    decision: dict[str, Any] | None,
    raw_intent: str,
) -> FinalArtifact:
    """Guarantee every completed outcome has crisp, real executable ActionButtons."""
    actions = normalize_actions(list(artifact.actions))

    # Clean hallucinated links too
    clean_links = [l for l in artifact.links if is_clean_url(l.url)]

    if card and card.get("card_type") == "draft":
        has_mail = any(a.kind == "mail" for a in actions)
        if not has_mail and card.get("draft_kind") in ("email", "message"):
            body_text = (decision or {}).get("edited_body") or artifact.copyable_text or card.get("body", "")
            actions.insert(
                0,
                ActionButton(
                    id="act_mail",
                    label="Open in Mail",
                    kind="mail",
                    mailto_to=card.get("recipient") or "",
                    mailto_subject=card.get("subject") or artifact.outcome_title,
                    mailto_body=body_text,
                ),
            )

    if card and card.get("card_type") == "choice":
        selected_id = (decision or {}).get("selected_option_id")
        options = card.get("options", [])
        chosen = next((o for o in options if o.get("id") == selected_id), None) or (
            options[0] if options else None
        )
        if chosen:
            chosen_title = str(chosen.get("title", artifact.outcome_title))
            chosen_url = chosen.get("url")
            if is_clean_url(chosen_url) and not any(a.url == chosen_url for a in actions):
                actions.insert(
                    0,
                    ActionButton(
                        id="act_source",
                        label=f"Open {chosen_title[:28]}",
                        kind="link",
                        url=chosen_url,
                    ),
                )
            lower_intent = (raw_intent + " " + chosen_title).lower()
            is_place = any(
                w in lower_intent
                for w in ("hotel", "restaurant", "cafe", "airbnb", "bar", "lisbon", "paris", "dinner", "stay", "viewpoint")
            )
            if is_place:
                if not any(a.kind == "maps" for a in actions):
                    actions.append(
                        ActionButton(
                            id="act_maps",
                            label="Open in Google Maps",
                            kind="maps",
                            url=google_maps_url(chosen_title),
                        )
                    )
            else:
                if not any(a.kind == "shop" for a in actions):
                    query = str(chosen.get("shop_query") or chosen_title)
                    actions.append(
                        ActionButton(
                            id="act_amazon",
                            label="Shop on Amazon",
                            kind="shop",
                            url=amazon_search_url(query),
                        )
                    )
                    actions.append(
                        ActionButton(
                            id="act_gshop",
                            label="Compare Prices",
                            kind="shop",
                            url=google_shopping_url(query),
                        )
                    )

    if not artifact.follow_ups:
        artifact = artifact.model_copy(
            update={
                "follow_ups": [
                    FollowUpSuggestion(
                        label="Draft a follow-up message",
                        intent=f"Draft a short message sharing this outcome: {artifact.outcome_title}",
                        autonomy="prep",
                    )
                ]
            }
        )

    return artifact.model_copy(
        update={
            "actions": normalize_actions(actions),
            "links": clean_links,
        }
    )


async def _learn_preference(
    user_id: str,
    goal_id: str,
    raw_intent: str,
    card_shown: dict[str, Any] | None,
    decision: dict[str, Any],
    lang: Literal["en", "ka"] = "en",
) -> None:
    try:
        llm = _get_llm(temperature=0.1)
        learned: LearnedPreference = await _invoke_metered(
            user_id,
            goal_id,
            "learn_preference",
            llm.with_structured_output(LearnedPreference, method="function_calling"),
            [
                SystemMessage(
                    content=(
                        "Analyze the user's interaction with a Decision Card. "
                        "Only set should_remember=True if it reveals a reusable personal preference, "
                        "budget taste, communication style, or lifestyle fact useful for FUTURE goals."
                    )
                ),
                HumanMessage(
                    content=(
                        f"Goal: {raw_intent}\n"
                        f"Card shown: {json.dumps(card_shown)[:1500]}\n"
                        f"User decision: {json.dumps(decision)}"
                    )
                ),
            ],
            lang=lang,
        )
        if learned.should_remember and learned.memory_text.strip():
            emb = await _embed_metered(user_id, goal_id, "embed_memory", learned.memory_text)
            mem = await db.save_memory(
                user_id=user_id,
                content=learned.memory_text.strip(),
                embedding=emb,
                category=learned.category,
                source_goal_id=goal_id,
            )
            await event_bus.publish(user_id, "memory.learned", mem.model_dump(mode="json"))
            await _emit_step(
                user_id,
                goal_id,
                _t(lang, f"Learned preference: {mem.content}", f"დამახსოვრებული პრეფერენცია: {mem.content}"),
                "memory",
            )
    except Exception:
        pass


def build_agent_graph(checkpointer: AsyncPostgresSaver, storage: StorageService):
    async def recall_memory(state: AgentState) -> dict[str, Any]:
        user_id = state["user_id"]
        goal_id = state["goal_id"]
        lang = resolve_lang(state.get("lang"), state.get("raw_intent", ""))
        # If launched directly into a single mission step, jump straight there
        if state.get("active_mission_step_id") and state.get("mission"):
            return {"lang": lang, "next_route": "execute_mission_step"}

        await _emit_step(
            user_id,
            goal_id,
            _t(lang, "Checking semantic memory & past preferences...", "ვამოწმებ მეხსიერებას და შენს პრეფერენციებს..."),
            "memory",
        )

        recalled: list[str] = []
        try:
            embedding = await _embed_metered(user_id, goal_id, "recall_memory", state["raw_intent"])
            memories = await db.recall_memories(user_id, embedding, limit=5, min_similarity=0.28)
            recalled = [f"[{m.category}] {m.content}" for m in memories]
            if recalled:
                await db.update_goal(goal_id, recalled_memories=recalled)
                await _emit_step(
                    user_id,
                    goal_id,
                    _t(
                        lang,
                        f"Recalled {len(recalled)} preference(s) from memory",
                        f"მეხსიერებიდან მოვიძიე {len(recalled)} პრეფერენცია",
                    ),
                    "memory",
                )
        except Exception:
            recalled = []

        return {
            "lang": lang,
            "recalled_memories": recalled,
            "research_notes": state.get("research_notes", []),
            "sources": state.get("sources", []),
            "steer_history": state.get("steer_history", []),
            "iteration": state.get("iteration", 0),
            "next_route": "research",
        }

    async def triage_and_research(state: AgentState) -> dict[str, Any]:
        user_id = state["user_id"]
        goal_id = state["goal_id"]
        lang = resolve_lang(state.get("lang"), state.get("raw_intent", ""))
        raw_intent = state["raw_intent"]
        autonomy = state["autonomy"]
        recalled = state.get("recalled_memories", [])
        steer_history = state.get("steer_history", [])
        iteration = state.get("iteration", 0) + 1

        await _emit_step(
            user_id,
            goal_id,
            _t(lang, "Adapting plan to your steer...", "ვაზუსტებ გეგმას შენი მითითებით...")
            if steer_history
            else _t(lang, "Analyzing intent & planning prep work...", "ვაანალიზებ მიზანს და ვამზადებ ნაბიჯებს..."),
            "info",
        )

        attachment_texts: list[str] = []
        image_blocks: list[dict[str, Any]] = []
        for raw_att in state.get("attachments", []):
            meta = AttachmentMeta.model_validate(raw_att)
            loaded = storage.read_for_llm(meta)
            if not loaded:
                continue
            if loaded["kind"] == "image":
                image_blocks.append(
                    {"type": "image_url", "image_url": {"url": loaded["data_url"]}}
                )
            elif loaded["kind"] == "text":
                attachment_texts.append(
                    f"--- Attached file: {loaded['filename']} ---\n{loaded['text']}"
                )

        if image_blocks or attachment_texts:
            await _emit_step(
                user_id,
                goal_id,
                f"Inspecting {len(image_blocks) + len(attachment_texts)} dropped attachment(s)...",
                "info",
            )

        triage_prompt = (
            f"User intent: {raw_intent}\n"
            f"Autonomy mode: {autonomy} ('watch'=track/confirm, 'prep'=do 80% prep and ask user call, 'handle'=execute fully if unambiguous)\n"
            f"Recalled user preferences: {json.dumps(recalled)}\n"
            f"User steering feedback so far: {json.dumps(steer_history)}\n"
        )
        if attachment_texts:
            triage_prompt += "\nAttached text files:\n" + "\n\n".join(attachment_texts)

        human_content: Any = triage_prompt
        if image_blocks:
            human_content = [{"type": "text", "text": triage_prompt}, *image_blocks]

        llm = _get_llm(temperature=0.2)
        triage: TriageDecision = await _invoke_metered(
            user_id,
            goal_id,
            "triage",
            llm.with_structured_output(TriageDecision, method="function_calling"),
            [
                SystemMessage(
                    content=(
                        "You are the triage brain of an Agentic-as-a-Service (GaaS) personal operator. "
                        "Your job is NOT to chat — it is to do the prep work and pick the exact morphing UI card "
                        "that lets the user resolve their goal in 1 tap. "
                        "If the user steered toward options, pick 'choice'; toward writing, pick 'draft'; toward breaking down steps, pick 'plan'."
                    )
                ),
                HumanMessage(content=human_content),
            ],
            lang=lang,
        )

        await db.update_goal(goal_id, title=triage.title)
        await _publish_goal(user_id, goal_id)

        research_notes = list(state.get("research_notes", []))
        sources = list(state.get("sources", []))

        url_results = await fetch_urls_from_text(raw_intent)
        if url_results:
            await _emit_step(
                user_id,
                goal_id,
                _t(lang, f"Reading {len(url_results)} link(s) from your drop...", f"ვკითხულობ {len(url_results)} ბმულს..."),
                "search",
            )
            for u in url_results:
                research_notes.append(f"[URL: {u['url']}] {u['snippet']}")
                sources.append({"label": u["title"][:60], "url": u["url"]})

        if triage.needs_web_search and triage.search_queries:
            for query in triage.search_queries[:2]:
                await _emit_step(
                    user_id,
                    goal_id,
                    _t(lang, f"Searching live web: \"{query}\"", f"ვეძებ ინტერნეტში: \"{query}\""),
                    "search",
                )
                results, provider = await web_search(query, max_results=5)
                if results:
                    await _emit_step(
                        user_id,
                        goal_id,
                        _t(
                            lang,
                            f"Found {len(results)} live source(s) via {provider}",
                            f"ვიპოვე {len(results)} ცოცხალი წყარო ({provider})",
                        ),
                        "search",
                    )
                for r in results:
                    snippet = f"[{r['title']}]({r['url']}): {r['snippet']}"
                    research_notes.append(snippet)
                    if is_clean_url(r["url"]):
                        sources.append({"label": r["title"][:60], "url": r["url"]})

        if image_blocks and not any(n.startswith("[Image insight]") for n in research_notes):
            vision_resp = await _invoke_metered(
                user_id,
                goal_id,
                "vision_inspect",
                llm,
                [
                    HumanMessage(
                        content=[
                            {
                                "type": "text",
                                "text": f"Extract all useful facts, dates, prices, names, or text from these image(s) relevant to: {raw_intent}",
                            },
                            *image_blocks,
                        ]
                    )
                ],
            )
            research_notes.append(f"[Image insight] {vision_resp.content}")

        if attachment_texts and not any(n.startswith("[Attachment]") for n in research_notes):
            for t in attachment_texts:
                research_notes.append(f"[Attachment] {t[:1500]}")

        next_route: Literal["compose", "finalize"] = (
            "finalize" if (autonomy == "handle" and triage.can_auto_handle and not steer_history) else "compose"
        )

        return {
            "title": triage.title,
            "card_type": triage.recommended_card_type,
            "can_auto_handle": triage.can_auto_handle,
            "research_notes": research_notes[-14:],
            "sources": sources[-10:],
            "iteration": iteration,
            "next_route": next_route,
        }

    async def compose_surface(state: AgentState) -> dict[str, Any]:
        user_id = state["user_id"]
        goal_id = state["goal_id"]
        lang = resolve_lang(state.get("lang"), state.get("raw_intent", ""))
        card_type = state.get("card_type", "choice")
        await _emit_step(
            user_id,
            goal_id,
            _t(lang, f"Composing interactive {card_type} card...", "ვამზადებ ინტერაქტიულ ბარათს..."),
            "card",
        )

        schema_map = {
            "choice": ChoiceCardPayload,
            "draft": DraftCardPayload,
            "plan": PlanCardPayload,
            "confirm": ConfirmCardPayload,
        }
        target_schema = schema_map[card_type]

        context_blob = (
            f"Goal title: {state.get('title', '')}\n"
            f"Original user intent: {state['raw_intent']}\n"
            f"Autonomy mode: {state['autonomy']}\n"
            f"Recalled user preferences: {json.dumps(state.get('recalled_memories', []))}\n"
            f"Previous steering adjustments from user: {json.dumps(state.get('steer_history', []))}\n"
            f"Live research & attachment context:\n"
            + ("\n".join(state.get("research_notes", [])) or "(No external research needed)")
        )

        model_id = await db.get_user_model_for_task(user_id, "primary")
        llm = _get_llm(temperature=0.35, model=model_id)
        card_obj = await _invoke_metered(
            user_id,
            goal_id,
            f"compose_{card_type}_card [{model_id}]",
            llm.with_structured_output(target_schema, method="function_calling"),
            [
                SystemMessage(
                    content=(
                        "You are designing a crisp, high-craft interactive Decision Card for a zero-chat Agentic Todo app. "
                        "Do the heavy lifting for the user so they only have to make a 1-tap call. "
                        "Use concrete, specific real-world names, brands, prices, or wording (never generic placeholders). "
                        "CRITICAL: NEVER invent or hallucinate URLs (never use example.com). Only populate `url` if that exact URL appears in the live research context; otherwise leave `url` as null and fill `shop_query` with the exact product/place search query. "
                        "For PlanCard: mark research/curation/drafting steps as owner='agent' and real-world personal bookings/payments as owner='user' (keep plans to 3-5 high-impact steps). "
                        "Keep copy tight, scannable, human, and opinionated."
                    )
                ),
                HumanMessage(content=context_blob),
            ],
            lang=lang,
        )

        if isinstance(card_obj, ChoiceCardPayload):
            card_obj = _sanitize_choice_card(card_obj)

        card_dict = card_obj.model_dump()
        goal = await db.update_goal(
            goal_id,
            status="needs_call",
            card=card_dict,
            clear_current_step=True,
        )
        act = await db.add_activity(
            user_id,
            goal_id,
            _t(
                lang,
                f"Ready for your call: {card_dict.get('headline', state.get('title', ''))}",
                f"მზადაა შენი გადაწყვეტილებისთვის: {card_dict.get('headline', state.get('title', ''))}",
            ),
            "card",
        )
        await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
        if goal:
            await event_bus.publish(user_id, "goal.updated", goal.model_dump(mode="json"))

        return {"current_card": card_dict}

    async def start_mission(state: AgentState) -> dict[str, Any]:
        """Turn a greenlit PlanCard into a Living Mission that executes Agent steps for real."""
        user_id = state["user_id"]
        goal_id = state["goal_id"]
        lang = resolve_lang(state.get("lang"), state.get("raw_intent", ""))
        card = state.get("current_card") or {}
        decision = state.get("last_decision") or {}
        enabled_ids = set(decision.get("enabled_step_ids") or [])

        raw_steps = card.get("steps", [])
        mission_steps: list[MissionStep] = []
        for s in raw_steps:
            if enabled_ids and s["id"] not in enabled_ids:
                continue
            mission_steps.append(
                MissionStep(
                    id=s["id"],
                    title=s["title"],
                    detail=s["detail"],
                    owner=s["owner"],
                    status="pending",
                    eta=s.get("eta"),
                )
            )

        await _emit_step(
            user_id,
            goal_id,
            f"Mission launched ({len(mission_steps)} steps) — prepping quick links & starting agent work...",
            "info",
        )

        # Enrich 'user' steps immediately with pre-filled executable ActionButtons (e.g. Google Flights, Maps)
        user_steps = [s for s in mission_steps if s.owner == "user"]
        if user_steps:
            try:
                llm = _get_llm(temperature=0.2)
                prep_batch: UserStepsPrepBatch = await _invoke_metered(
                    user_id,
                    goal_id,
                    "mission_user_links",
                    llm.with_structured_output(UserStepsPrepBatch, method="function_calling"),
                    [
                        SystemMessage(
                            content=(
                                "For each user-owned step in this mission, generate 1-2 immediately useful ActionButtons "
                                "so the user can execute it in 1 click (e.g., kind='flights' with Google Flights query URL, "
                                "kind='maps' with Google Maps search URL, kind='shop' with Amazon/Google Shopping search URL, "
                                "or kind='calendar' for scheduling). Never use example.com."
                            )
                        ),
                        HumanMessage(
                            content=(
                                f"Goal: {state['raw_intent']}\n"
                                f"User steps: {json.dumps([s.model_dump() for s in user_steps])}"
                            )
                        ),
                    ],
                    lang=lang,
                )
                by_id = {item.step_id: normalize_actions(item.actions) for item in prep_batch.items}
                for idx, step in enumerate(mission_steps):
                    if step.id in by_id and by_id[step.id]:
                        mission_steps[idx] = step.model_copy(update={"actions": by_id[step.id]})
            except Exception:
                pass

        first_agent = next((s for s in mission_steps if s.owner == "agent" and s.status == "pending"), None)

        mission = MissionState(
            mission_title=card.get("headline") or state.get("title") or "Active Mission",
            overview=card.get("agent_note") or state["raw_intent"],
            steps=mission_steps,
            active_step_id=first_agent.id if first_agent else None,
        )
        mission_dict = mission.model_dump()

        if first_agent:
            await db.update_goal(
                goal_id,
                status="working",
                clear_card=True,
                mission=mission_dict,
                current_step=f"Starting step: {first_agent.title}...",
            )
            await _publish_goal(user_id, goal_id)
            return {
                "mission": mission_dict,
                "active_mission_step_id": first_agent.id,
                "current_card": None,
                "next_route": "execute_mission_step",
            }

        # Only user steps enabled -> settle as active mission on stage
        await db.update_goal(
            goal_id,
            status="mission",
            clear_card=True,
            mission=mission_dict,
            clear_current_step=True,
        )
        await _publish_goal(user_id, goal_id)
        return {
            "mission": mission_dict,
            "active_mission_step_id": None,
            "current_card": None,
            "next_route": "end",
        }

    async def execute_mission_step(state: AgentState) -> dict[str, Any]:
        """Actually executes an Agent step inside a Living Mission using live web search."""
        user_id = state["user_id"]
        goal_id = state["goal_id"]
        lang = resolve_lang(state.get("lang"), state.get("raw_intent", ""))
        mission = MissionState.model_validate(state["mission"])
        step_id = state.get("active_mission_step_id")
        step_idx = next((i for i, s in enumerate(mission.steps) if s.id == step_id), -1)

        if step_idx == -1:
            mission.active_step_id = None
            await db.update_goal(
                goal_id,
                status="mission",
                clear_card=True,
                mission=mission.model_dump(),
                clear_current_step=True,
            )
            await _publish_goal(user_id, goal_id)
            return {"mission": mission.model_dump(), "active_mission_step_id": None, "next_route": "end"}

        step = mission.steps[step_idx]
        mission.steps[step_idx] = step.model_copy(update={"status": "running"})
        mission.active_step_id = step.id
        await db.update_goal(
            goal_id,
            status="working",
            clear_card=True,
            mission=mission.model_dump(),
            current_step=f"Working on step: {step.title}...",
        )
        await _publish_goal(user_id, goal_id)

        # 1. Plan search & decide whether this step needs a ChoiceCard or direct completion
        model_id = await db.get_user_model_for_task(user_id, "primary")
        llm = _get_llm(temperature=0.25, model=model_id)
        exec_plan: MissionStepExecutionPlan = await _invoke_metered(
            user_id,
            goal_id,
            f"mission_plan:{step.id} [{model_id}]",
            llm.with_structured_output(MissionStepExecutionPlan, method="function_calling"),
            [
                SystemMessage(
                    content=(
                        "You are executing one concrete step inside an active Living Mission for the user. "
                        "Generate a focused live web search query to find real places, hotels, products, or info. "
                        "Choose 'needs_choice' ONLY when the user genuinely needs to pick between distinct options "
                        "(e.g., choosing a hotel, restaurant reservation, or product). "
                        "Choose 'complete_step' when you can deliver a complete curated result with real links directly."
                    )
                ),
                HumanMessage(
                    content=(
                        f"Overall Mission: {mission.mission_title} ({state['raw_intent']})\n"
                        f"Current Step: {step.title} — {step.detail}\n"
                        f"Completed steps so far: {json.dumps([s.model_dump() for s in mission.steps if s.status == 'done'])}\n"
                        f"Steer history: {json.dumps(state.get('steer_history', []))}"
                    )
                ),
            ],
        )

        # 2. Live Web Search
        await _emit_step(user_id, goal_id, f"[{step.title}] Searching: \"{exec_plan.search_query}\"", "search")
        results, provider = await web_search(exec_plan.search_query, max_results=5)
        step_notes = [f"[{r['title']}]({r['url']}): {r['snippet']}" for r in results]
        sources = list(state.get("sources", []))
        for r in results:
            if is_clean_url(r["url"]):
                sources.append({"label": r["title"][:60], "url": r["url"]})
        if results:
            await _emit_step(user_id, goal_id, f"[{step.title}] Found {len(results)} live source(s) via {provider}", "search")

        # 3a. Step needs a 1-tap ChoiceCard from the user
        if exec_plan.execution_mode == "needs_choice":
            await _emit_step(user_id, goal_id, f"[{step.title}] Composing 1-tap options for your call...", "card")
            choice_card: ChoiceCardPayload = await _invoke_metered(
                user_id,
                goal_id,
                f"mission_choice:{step.id}",
                llm.with_structured_output(ChoiceCardPayload, method="function_calling"),
                [
                    SystemMessage(
                        content=(
                            "Build a crisp ChoiceCard for this specific mission step so the user can pick in 1 tap. "
                            "Use real names, neighborhoods, prices, and exact URLs from the live search results. "
                            "NEVER invent fake URLs (no example.com). Leave url null if not in results and fill shop_query."
                        )
                    ),
                    HumanMessage(
                        content=(
                            f"Overall Mission: {mission.mission_title} ({state['raw_intent']})\n"
                            f"Step: {step.title} — {step.detail}\n"
                            f"Recalled preferences: {json.dumps(state.get('recalled_memories', []))}\n"
                            f"Steer feedback: {json.dumps(state.get('steer_history', []))}\n"
                            f"Live search results:\n" + ("\n".join(step_notes) or "(None)")
                        )
                    ),
                ],
                lang=lang,
            )
            choice_card = _sanitize_choice_card(choice_card)
            card_dict = choice_card.model_dump()

            mission.steps[step_idx] = step.model_copy(update={"status": "needs_call"})
            mission.active_step_id = step.id
            mission_dict = mission.model_dump()

            goal = await db.update_goal(
                goal_id,
                status="needs_call",
                card=card_dict,
                mission=mission_dict,
                clear_current_step=True,
            )
            act = await db.add_activity(
                user_id,
                goal_id,
                f"Mission step ready for your call: {step.title}",
                "card",
            )
            await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
            if goal:
                await event_bus.publish(user_id, "goal.updated", goal.model_dump(mode="json"))

            return {
                "mission": mission_dict,
                "current_card": card_dict,
                "sources": sources[-12:],
                "research_notes": [*state.get("research_notes", []), *step_notes][-16:],
                "next_route": "compose",  # routes into await_human_call
            }

        # 3b. Step can be completed directly with rich research + executable ActionButtons!
        await _emit_step(user_id, goal_id, f"[{step.title}] Synthesizing findings & real links...", "info")
        step_outcome: MissionStepOutcome = await _invoke_metered(
            user_id,
            goal_id,
            f"mission_step:{step.id}",
            llm.with_structured_output(MissionStepOutcome, method="function_calling"),
            [
                SystemMessage(
                    content=(
                        "Complete this mission step thoroughly and concretely. "
                        "Provide specific real-world names, neighborhoods, timings, and tips in highlights. "
                        "Attach 2-4 clickable ActionButtons using exact URLs from the live search results "
                        "AND/OR Google Maps links (kind='maps') for real places/restaurants/viewpoints so the user can open them in 1 click. "
                        "NEVER invent fake URLs (no example.com)."
                    )
                ),
                HumanMessage(
                    content=(
                        f"Overall Mission: {mission.mission_title} ({state['raw_intent']})\n"
                        f"Step: {step.title} — {step.detail}\n"
                        f"Completed steps so far: {json.dumps([s.model_dump() for s in mission.steps if s.status == 'done'])}\n"
                        f"Live search results:\n" + ("\n".join(step_notes) or "(None)")
                    )
                ),
            ],
            lang=lang,
        )

        # Ensure at least one real clickable action from search results or maps
        step_actions = normalize_actions(step_outcome.actions)
        if not step_actions and results:
            for idx_r, r in enumerate(results[:2]):
                if is_clean_url(r["url"]):
                    step_actions.append(
                        ActionButton(
                            id=f"sact_{idx_r + 1}",
                            label=r["title"][:36] or "View Source",
                            kind="link",
                            url=r["url"],
                        )
                    )

        mission.steps[step_idx] = step.model_copy(
            update={
                "status": "done",
                "outcome_summary": step_outcome.outcome_summary,
                "highlights": step_outcome.highlights,
                "actions": step_actions,
            }
        )

        act = await db.add_activity(user_id, goal_id, f"Completed step: {step.title}", "done")
        await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))

        # Check whether to auto-advance to the next pending agent step
        next_agent = (
            None
            if state.get("single_step_only")
            else next((s for s in mission.steps if s.owner == "agent" and s.status == "pending"), None)
        )

        if next_agent:
            mission.active_step_id = next_agent.id
            mission_dict = mission.model_dump()
            await db.update_goal(
                goal_id,
                status="working",
                mission=mission_dict,
                current_step=f"Advancing to next step: {next_agent.title}...",
            )
            await _publish_goal(user_id, goal_id)
            return {
                "mission": mission_dict,
                "active_mission_step_id": next_agent.id,
                "sources": sources[-12:],
                "research_notes": [*state.get("research_notes", []), *step_notes][-16:],
                "next_route": "execute_mission_step",
            }

        # All agent steps done (or single-step run finished) -> settle onto Stage as Active Mission!
        mission.active_step_id = None
        mission_dict = mission.model_dump()
        await db.update_goal(
            goal_id,
            status="mission",
            clear_card=True,
            mission=mission_dict,
            clear_current_step=True,
        )
        await _publish_goal(user_id, goal_id)
        return {
            "mission": mission_dict,
            "active_mission_step_id": None,
            "sources": sources[-12:],
            "research_notes": [*state.get("research_notes", []), *step_notes][-16:],
            "next_route": "end",
        }

    async def await_human_call(state: AgentState) -> dict[str, Any]:
        """Native LangGraph interrupt(): freezes state to Postgres until the user taps the card."""
        decision: dict[str, Any] = interrupt(state["current_card"])

        user_id = state["user_id"]
        goal_id = state["goal_id"]
        lang = resolve_lang(state.get("lang"), state.get("raw_intent", ""))
        action = decision.get("action", "approve")
        card = state.get("current_card") or {}
        in_mission = bool(state.get("mission") and state.get("active_mission_step_id"))

        await _learn_preference(user_id, goal_id, state["raw_intent"], card, decision, lang=lang)

        if action == "defer":
            if in_mission:
                mission = MissionState.model_validate(state["mission"])
                for idx, s in enumerate(mission.steps):
                    if s.id == state.get("active_mission_step_id"):
                        mission.steps[idx] = s.model_copy(update={"status": "pending"})
                mission.active_step_id = None
                goal = await db.update_goal(
                    goal_id,
                    status="mission",
                    clear_card=True,
                    mission=mission.model_dump(),
                    clear_current_step=True,
                )
            else:
                goal = await db.update_goal(
                    goal_id,
                    status="deferred",
                    clear_current_step=True,
                )
            act = await db.add_activity(user_id, goal_id, "Paused for later", "info")
            await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
            if goal:
                await event_bus.publish(user_id, "goal.updated", goal.model_dump(mode="json"))
            return {"last_decision": decision, "next_route": "end"}

        if action == "drop":
            dropped_artifact = FinalArtifact(
                outcome_title="Dropped",
                summary="You decided not to pursue this goal. Cleared off your stage.",
            ).model_dump()
            goal = await db.update_goal(
                goal_id,
                status="handled",
                clear_card=True,
                clear_mission=True,
                clear_current_step=True,
                artifact=dropped_artifact,
            )
            act = await db.add_activity(user_id, goal_id, "Dropped and cleared from stage", "done")
            await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
            if goal:
                await event_bus.publish(user_id, "goal.updated", goal.model_dump(mode="json"))
            return {"last_decision": decision, "final_artifact": dropped_artifact, "next_route": "end"}

        if action == "steer":
            steer_text = decision.get("steer_chip") or decision.get("nudge") or "Refine this"
            if decision.get("steer_chip") and decision.get("nudge"):
                steer_text = f"{decision['steer_chip']} — {decision['nudge']}"
            new_history = [*state.get("steer_history", []), steer_text]
            await db.update_goal(
                goal_id,
                status="working",
                current_step=f"Steering: {steer_text}...",
            )
            await _publish_goal(user_id, goal_id)
            return {
                "last_decision": decision,
                "steer_history": new_history,
                "next_route": "execute_mission_step" if in_mission else "research",
            }

        # If approving a PlanCard -> launch a Living Mission instead of ending!
        if card.get("card_type") == "plan" and not in_mission:
            return {
                "last_decision": decision,
                "next_route": "start_mission",
            }

        # If approving/selecting inside an active Mission Step -> record outcome & auto-advance!
        if in_mission:
            mission = MissionState.model_validate(state["mission"])
            step_id = state.get("active_mission_step_id")
            step_idx = next((i for i, s in enumerate(mission.steps) if s.id == step_id), -1)
            if step_idx != -1:
                step = mission.steps[step_idx]
                selected_id = decision.get("selected_option_id")
                chosen = next(
                    (o for o in card.get("options", []) if o.get("id") == selected_id),
                    None,
                )
                step_actions: list[ActionButton] = []
                highlights: list[str] = []
                if chosen:
                    summary = f"Picked {chosen['title']}" + (
                        f" ({chosen['price_or_metric']})" if chosen.get("price_or_metric") else ""
                    )
                    if chosen.get("subtitle"):
                        summary += f" — {chosen['subtitle']}"
                    highlights = list(chosen.get("pros", []))
                    if is_clean_url(chosen.get("url")):
                        step_actions.append(
                            ActionButton(
                                id="pick_url",
                                label=f"Open {chosen['title'][:26]}",
                                kind="link",
                                url=chosen["url"],
                            )
                        )
                    step_actions.append(
                        ActionButton(
                            id="pick_maps",
                            label="Open in Google Maps",
                            kind="maps",
                            url=google_maps_url(chosen.get("shop_query") or chosen["title"]),
                        )
                    )
                else:
                    summary = f"Confirmed: {step.title}"

                mission.steps[step_idx] = step.model_copy(
                    update={
                        "status": "done",
                        "outcome_summary": summary,
                        "highlights": highlights,
                        "actions": normalize_actions(step_actions),
                    }
                )
                act = await db.add_activity(user_id, goal_id, f"Mission step done: {summary[:90]}", "done")
                await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))

            next_agent = (
                None
                if state.get("single_step_only")
                else next((s for s in mission.steps if s.owner == "agent" and s.status == "pending"), None)
            )

            if next_agent:
                mission.active_step_id = next_agent.id
                mission_dict = mission.model_dump()
                await db.update_goal(
                    goal_id,
                    status="working",
                    clear_card=True,
                    mission=mission_dict,
                    current_step=f"Next mission step: {next_agent.title}...",
                )
                await _publish_goal(user_id, goal_id)
                return {
                    "mission": mission_dict,
                    "active_mission_step_id": next_agent.id,
                    "current_card": None,
                    "steer_history": [],
                    "last_decision": decision,
                    "next_route": "execute_mission_step",
                }

            mission.active_step_id = None
            mission_dict = mission.model_dump()
            await db.update_goal(
                goal_id,
                status="mission",
                clear_card=True,
                mission=mission_dict,
                clear_current_step=True,
            )
            await _publish_goal(user_id, goal_id)
            return {
                "mission": mission_dict,
                "active_mission_step_id": None,
                "current_card": None,
                "last_decision": decision,
                "next_route": "end",
            }

        # Standard single-card goal approved/selected -> finalize rich Outcome Dossier!
        await db.update_goal(
            goal_id,
            status="working",
            current_step="Packaging your Outcome Dossier & action links...",
        )
        await _publish_goal(user_id, goal_id)
        return {"last_decision": decision, "next_route": "finalize"}

    async def finalize_outcome(state: AgentState) -> dict[str, Any]:
        user_id = state["user_id"]
        goal_id = state["goal_id"]
        lang = resolve_lang(state.get("lang"), state.get("raw_intent", ""))
        await _emit_step(
            user_id,
            goal_id,
            _t(lang, "Packaging Outcome Dossier with real action links...", "ვამზადებ შედეგის დოსიეს და ბმულებს..."),
            "info",
        )

        model_id = await db.get_user_model_for_task(user_id, "primary")
        llm = _get_llm(temperature=0.25, model=model_id)
        artifact: FinalArtifact = await _invoke_metered(
            user_id,
            goal_id,
            f"finalize_dossier [{model_id}]",
            llm.with_structured_output(FinalArtifact, method="function_calling"),
            [
                SystemMessage(
                    content=(
                        "Produce a rich, high-craft FinalArtifact Outcome Dossier for a completed GaaS goal. "
                        "- Populate `sections` (2-3 clean structured sections with concrete items). "
                        "- Populate `actions` with 2-4 real executable ActionButtons: "
                        "  * For products/gifts: exact source URL from research (kind='link') + Amazon/Google Shopping (kind='shop'). "
                        "  * For places/restaurants/hotels: Google Maps link (kind='maps') + exact source URL. "
                        "  * For emails/messages: kind='mail' with mailto_to, mailto_subject, mailto_body (and put full polished text in copyable_text). "
                        "  * For dated events/meetings: kind='calendar' with calendar_title, calendar_start_iso, calendar_duration_mins. "
                        "- Populate `follow_ups` with 2-3 smart next-step intents the user might want to chain right from this outcome. "
                        "- CRITICAL: NEVER invent fake URLs like example.com."
                    )
                ),
                HumanMessage(
                    content=(
                        f"Goal: {state['raw_intent']}\n"
                        f"Title: {state.get('title', '')}\n"
                        f"Card shown: {json.dumps(state.get('current_card'))}\n"
                        f"User decision: {json.dumps(state.get('last_decision'))}\n"
                        f"Research notes: {json.dumps(state.get('research_notes', []))[:2500]}\n"
                        f"Sources: {json.dumps(state.get('sources', []))}"
                    )
                ),
            ],
            lang=lang,
        )

        artifact = _ensure_fallback_actions(
            artifact,
            state.get("current_card"),
            state.get("last_decision"),
            state["raw_intent"],
        )

        artifact_dict = artifact.model_dump()
        goal = await db.update_goal(
            goal_id,
            status="handled",
            clear_card=True,
            clear_current_step=True,
            artifact=artifact_dict,
        )
        act = await db.add_activity(user_id, goal_id, f"Handled: {artifact.outcome_title}", "done")
        await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
        if goal:
            await event_bus.publish(user_id, "goal.updated", goal.model_dump(mode="json"))

        return {"final_artifact": artifact_dict}

    def route_after_recall(state: AgentState) -> str:
        return state.get("next_route", "research")

    def route_after_research(state: AgentState) -> str:
        return state.get("next_route", "compose")

    def route_after_mission_start(state: AgentState) -> str:
        route = state.get("next_route", "end")
        if route == "execute_mission_step":
            return "execute_mission_step"
        return END

    def route_after_mission_step(state: AgentState) -> str:
        route = state.get("next_route", "end")
        if route == "compose":
            return "await_human_call"
        if route == "execute_mission_step":
            return "execute_mission_step"
        return END

    def route_after_human(state: AgentState) -> str:
        route = state.get("next_route", "finalize")
        if route == "research":
            return "triage_and_research"
        if route == "start_mission":
            return "start_mission"
        if route == "execute_mission_step":
            return "execute_mission_step"
        if route == "finalize":
            return "finalize_outcome"
        return END

    builder = StateGraph(AgentState)
    builder.add_node("recall_memory", recall_memory)
    builder.add_node("triage_and_research", triage_and_research)
    builder.add_node("compose_surface", compose_surface)
    builder.add_node("start_mission", start_mission)
    builder.add_node("execute_mission_step", execute_mission_step)
    builder.add_node("await_human_call", await_human_call)
    builder.add_node("finalize_outcome", finalize_outcome)

    builder.add_edge(START, "recall_memory")
    builder.add_conditional_edges(
        "recall_memory",
        route_after_recall,
        {
            "research": "triage_and_research",
            "execute_mission_step": "execute_mission_step",
        },
    )
    builder.add_conditional_edges(
        "triage_and_research",
        route_after_research,
        {"compose": "compose_surface", "finalize": "finalize_outcome"},
    )
    builder.add_edge("compose_surface", "await_human_call")
    builder.add_conditional_edges(
        "start_mission",
        route_after_mission_start,
        {"execute_mission_step": "execute_mission_step", END: END},
    )
    builder.add_conditional_edges(
        "execute_mission_step",
        route_after_mission_step,
        {
            "await_human_call": "await_human_call",
            "execute_mission_step": "execute_mission_step",
            END: END,
        },
    )
    builder.add_conditional_edges(
        "await_human_call",
        route_after_human,
        {
            "triage_and_research": "triage_and_research",
            "start_mission": "start_mission",
            "execute_mission_step": "execute_mission_step",
            "finalize_outcome": "finalize_outcome",
            END: END,
        },
    )
    builder.add_edge("finalize_outcome", END)

    return builder.compile(checkpointer=checkpointer)


async def synthesize_mission_dossier(
    user_id: str,
    goal: GoalResponse,
    lang: Literal["en", "ka"] = "en",
) -> GoalResponse:
    """Wrap up an Active Mission into a full, structured Outcome Dossier with all real links."""
    mission = goal.mission
    assert mission is not None
    effective_lang = resolve_lang(lang, goal.raw_intent)

    await _emit_step(
        user_id,
        goal.id,
        _t(effective_lang, "Synthesizing full Mission Dossier & action links...", "ვადგენ მისიის სრულ დოსიეს..."),
        "info",
    )

    # Collect all verified actions already gathered across steps
    existing_actions: list[ActionButton] = []
    for s in mission.steps:
        existing_actions.extend(s.actions)

    model_id = await db.get_user_model_for_task(user_id, "primary")
    llm = _get_llm(temperature=0.25, model=model_id)
    artifact: FinalArtifact = await _invoke_metered(
        user_id,
        goal.id,
        f"synthesize_mission [{model_id}]",
        llm.with_structured_output(FinalArtifact, method="function_calling"),
        [
            SystemMessage(
                content=(
                    "Synthesize this completed Living Mission into a rich, spacious Outcome Dossier (FinalArtifact). "
                    "Organize all completed research, choices, and highlights into clean `sections` "
                    "(e.g., for trips: 'Where You're Staying', 'Day 1', 'Day 2', 'Day 3', 'Food & Viewpoints'). "
                    "Carry over the best real ActionButtons (maps, flights, bookings, links) and add 2-3 thoughtful "
                    "`follow_ups` (e.g., 'Build a packing list', 'Draft email to travel partner'). "
                    "NEVER invent fake URLs."
                )
            ),
            HumanMessage(
                content=(
                    f"Mission Title: {mission.mission_title}\n"
                    f"Original Intent: {goal.raw_intent}\n"
                    f"Steps & Outcomes: {json.dumps([s.model_dump() for s in mission.steps])}"
                )
            ),
        ],
        lang=effective_lang,
    )

    merged_actions = normalize_actions([*artifact.actions, *existing_actions])
    clean_links = [l for l in artifact.links if is_clean_url(l.url)]
    artifact = artifact.model_copy(update={"actions": merged_actions[:8], "links": clean_links})

    updated = await db.update_goal(
        goal.id,
        status="handled",
        clear_card=True,
        clear_current_step=True,
        artifact=artifact.model_dump(),
    )
    assert updated is not None
    act = await db.add_activity(user_id, goal.id, f"Mission complete: {artifact.outcome_title}", "done")
    await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
    await event_bus.publish(user_id, "goal.updated", updated.model_dump(mode="json"))
    return updated
