from datetime import datetime
from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, Field, field_validator

AutonomyLevel = Literal["watch", "prep", "handle"]
GoalStatus = Literal["working", "needs_call", "mission", "handled", "deferred"]
LangCode = Literal["en", "ka"]


# ---------- Executable Smart Action Buttons ----------


class ActionButton(BaseModel):
    id: str = Field(description="Short stable id like act_1")
    label: str = Field(description="Crisp CTA label e.g. 'Buy on Amazon', 'Open in Google Maps', 'Open in Mail'")
    kind: Literal["link", "shop", "maps", "flights", "mail", "calendar", "copy"] = "link"
    url: str | None = Field(default=None, description="Direct clickable https:// URL")
    mailto_to: str | None = None
    mailto_subject: str | None = None
    mailto_body: str | None = None
    calendar_title: str | None = None
    calendar_start_iso: str | None = Field(
        default=None, description="ISO-8601 datetime e.g. 2026-12-20T10:00:00"
    )
    calendar_duration_mins: int | None = 60
    calendar_location: str | None = None
    calendar_description: str | None = None


class ArtifactSection(BaseModel):
    heading: str = Field(description="Section title e.g. 'Day 1 · Alfama & Baixa' or 'Why It Fits'")
    items: list[str] = Field(default_factory=list, description="2-6 crisp bullet items")


class FollowUpSuggestion(BaseModel):
    label: str = Field(description="Short 2-5 word chip label e.g. 'Draft birthday note'")
    intent: str = Field(description="Full contextual intent dropped if user clicks this chip")
    autonomy: AutonomyLevel = "prep"


# ---------- Morphing Decision Card Schemas (Pydantic <-> OpenAPI <-> React) ----------


class ChoiceOption(BaseModel):
    id: str = Field(description="Short stable id such as opt_1, opt_2, opt_3")
    title: str = Field(description="Concise option title")
    subtitle: str = Field(description="1-line summary of why this fits")
    price_or_metric: str | None = Field(
        default=None, description="Price, duration, distance, or key metric e.g. '$45' or '25 min'"
    )
    pros: list[str] = Field(default_factory=list, description="2-3 concise strengths")
    tradeoff: str | None = Field(default=None, description="Honest 1-line caveat or tradeoff")
    url: str | None = Field(default=None, description="Real verified source URL if found via research")
    shop_query: str | None = Field(
        default=None,
        description="Search query for shopping/maps/booking deep link if no direct URL exists",
    )
    recommended: bool = Field(default=False, description="True for the single best pick")


class ChoiceCardPayload(BaseModel):
    card_type: Literal["choice"] = "choice"
    headline: str = Field(description="Crisp decision question or summary (max 10 words)")
    agent_note: str = Field(description="1-2 sentences explaining what the agent researched/prepared")
    options: list[ChoiceOption] = Field(min_length=1)
    steering_chips: list[str] = Field(
        default_factory=lambda: ["Cheaper", "More unique", "Go deeper"],
        description="2-4 short 1-tap steering pills",
    )


class DraftCardPayload(BaseModel):
    card_type: Literal["draft"] = "draft"
    headline: str = Field(description="Crisp title e.g. 'Draft ready for Friday decline'")
    agent_note: str = Field(description="1-2 sentences explaining the framing chosen")
    draft_kind: Literal["email", "message", "note", "outline", "post"] = "message"
    subject: str | None = None
    recipient: str | None = None
    body: str = Field(description="Ready-to-use drafted text")
    tone_chips: list[str] = Field(
        default_factory=lambda: ["Shorter", "Warmer", "More direct"],
        description="2-4 1-tap tone rewrite pills",
    )
    steering_chips: list[str] = Field(
        default_factory=lambda: ["Add specifics", "Different angle"],
        description="1-3 contextual steering pills",
    )


class PlanStep(BaseModel):
    id: str = Field(description="step_1, step_2, ...")
    title: str = Field(description="Concise action step")
    detail: str = Field(description="Concrete 1-line execution detail")
    owner: Literal["agent", "user"] = Field(
        description="Whether the agent can prep/handle this or the user must do it"
    )
    enabled: bool = True
    eta: str | None = Field(default=None, description="e.g. '2 min', 'Today', 'Next week'")


class PlanCardPayload(BaseModel):
    card_type: Literal["plan"] = "plan"
    headline: str = Field(description="Crisp headline for the proposed plan")
    agent_note: str = Field(description="1-2 sentences explaining how the agent broke this down")
    steps: list[PlanStep] = Field(min_length=1)
    steering_chips: list[str] = Field(
        default_factory=lambda: ["Simpler", "More detailed", "Do research first"],
        description="2-4 short steering pills",
    )


class ConfirmCardPayload(BaseModel):
    card_type: Literal["confirm"] = "confirm"
    headline: str = Field(description="Crisp yes/no call")
    agent_note: str = Field(description="1-2 sentences explaining why the agent recommends this")
    proposed_action: str = Field(description="Clear statement of what will be finalized")
    details: list[str] = Field(default_factory=list, description="2-4 key bullet facts")
    confirm_label: str = Field(default="Approve & Handle")
    steering_chips: list[str] = Field(
        default_factory=lambda: ["Give me options", "Go deeper"],
        description="1-3 short steering pills",
    )


class BillingPackOption(BaseModel):
    id: str
    name: str
    plan_tier: str
    model_id: str = "gpt-6-luna"
    model_label: str = "⚡ GPT-6 Luna"
    tokens: int
    amount_gel: float
    currency: str = "GEL"
    billing_cycle: Literal["monthly", "one_time"] = "one_time"
    tagline: str
    highlights: list[str] = Field(default_factory=list)
    recommended: bool = False


class SavedCardInfo(BaseModel):
    brand: str = "BOG Card"
    mask: str = "••••"
    expiry: str | None = None
    mode: Literal["subscription", "card"] = "subscription"
    saved_plan_id: str | None = None
    auto_renew_enabled: bool = False
    last_renewal_error: str | None = None


class BillingCardPayload(BaseModel):
    card_type: Literal["billing"] = "billing"
    headline: str
    agent_note: str
    reason: Literal["depleted", "proactive", "requested"] = "requested"
    pending_intent: str | None = None
    tokens_used: int
    tokens_limit: int
    tokens_remaining: int
    bog_mode: Literal["live", "sandbox"] = "sandbox"
    saved_card: SavedCardInfo | None = None
    packs: list[BillingPackOption]


DecisionCardPayload = Annotated[
    Union[
        ChoiceCardPayload,
        DraftCardPayload,
        PlanCardPayload,
        ConfirmCardPayload,
        BillingCardPayload,
    ],
    Field(discriminator="card_type"),
]


# ---------- Living Mission (Multi-Step Plan Execution) ----------


class MissionStep(BaseModel):
    id: str
    title: str
    detail: str
    owner: Literal["agent", "user"]
    status: Literal["pending", "running", "needs_call", "done", "skipped"] = "pending"
    eta: str | None = None
    outcome_summary: str | None = None
    highlights: list[str] = Field(default_factory=list)
    actions: list[ActionButton] = Field(default_factory=list)


class MissionState(BaseModel):
    mission_title: str
    overview: str
    steps: list[MissionStep]
    active_step_id: str | None = None


# ---------- Rich Outcome Dossier ----------


class FinalArtifactLink(BaseModel):
    label: str
    url: str


class FinalArtifact(BaseModel):
    outcome_title: str
    summary: str
    sections: list[ArtifactSection] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    copyable_text: str | None = None
    actions: list[ActionButton] = Field(default_factory=list)
    links: list[FinalArtifactLink] = Field(default_factory=list)
    follow_ups: list[FollowUpSuggestion] = Field(default_factory=list)


class AttachmentMeta(BaseModel):
    key: str
    filename: str
    content_type: str
    size: int


# ---------- API Request / Response Models ----------


class CreateGoalRequest(BaseModel):
    raw_intent: str = Field(min_length=1, max_length=4000)
    autonomy: AutonomyLevel = "prep"
    attachments: list[AttachmentMeta] = Field(default_factory=list)
    lang: LangCode = "en"


class UserDecisionRequest(BaseModel):
    action: Literal["approve", "select_option", "steer", "defer", "drop"]
    selected_option_id: str | None = None
    edited_body: str | None = None
    enabled_step_ids: list[str] | None = None
    steer_chip: str | None = None
    nudge: str | None = None


class UpdateAutonomyRequest(BaseModel):
    autonomy: AutonomyLevel


ActivityStepType = Literal[
    "info", "search", "memory", "card", "done", "error", "calendar", "note", "diet", "workout"
]
_VALID_ACTIVITY_STEP_TYPES = {
    "info", "search", "memory", "card", "done", "error", "calendar", "note", "diet", "workout"
}


class ActivityEvent(BaseModel):
    id: str
    goal_id: str
    message: str
    step_type: ActivityStepType = "info"
    created_at: datetime

    @field_validator("step_type", mode="before")
    @classmethod
    def _coerce_step_type(cls, value: Any) -> str:
        s = str(value or "info").strip().lower()
        return s if s in _VALID_ACTIVITY_STEP_TYPES else "info"


class GoalResponse(BaseModel):
    id: str
    raw_intent: str
    title: str
    status: GoalStatus
    autonomy: AutonomyLevel
    current_step: str | None = None
    card: DecisionCardPayload | None = None
    mission: MissionState | None = None
    artifact: FinalArtifact | None = None
    attachments: list[AttachmentMeta] = Field(default_factory=list)
    recalled_memories: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class MemoryItem(BaseModel):
    id: str
    content: str
    category: str
    source_goal_id: str | None = None
    created_at: datetime


class TokenUsageEntry(BaseModel):
    id: str
    goal_id: str | None = None
    operation: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    created_at: datetime


class PaymentOrderSummary(BaseModel):
    id: str
    plan_id: str
    tokens_amount: int
    amount_gel: float
    currency: str = "GEL"
    provider: str
    bog_order_id: str | None = None
    status: Literal["pending", "paid", "failed"]
    created_at: datetime
    paid_at: datetime | None = None


class TokenWallet(BaseModel):
    plan_tier: str
    active_model: str = "gpt-6-luna"
    active_model_label: str = "⚡ GPT-6 Luna"
    bulk_model: str = "gpt-6-luna"
    tokens_limit: int
    tokens_used: int
    tokens_remaining: int
    pct_used: float
    bog_mode: Literal["live", "sandbox"]
    subscription_status: Literal["none", "active", "expired"] = "none"
    subscription_expires_at: datetime | None = None
    saved_card: SavedCardInfo | None = None
    auto_renew_enabled: bool = False
    recent_usage: list[TokenUsageEntry] = Field(default_factory=list)
    orders: list[PaymentOrderSummary] = Field(default_factory=list)


class AgenticCheckoutRequest(BaseModel):
    plan_id: Literal["spark", "pro_monthly", "studio_monthly", "pro", "studio"]
    goal_id: str | None = None
    pending_intent: str | None = None
    save_card: bool = True
    use_saved_card: bool = False
    lang: LangCode = "en"


class AgenticCheckoutResponse(BaseModel):
    order: PaymentOrderSummary
    mode: Literal["bog_live", "bog_sandbox", "bog_saved_instant"]
    redirect_url: str | None = None
    save_card_armed: bool = False
    wallet: TokenWallet | None = None
    resumed_goal: GoalResponse | None = None
    agent_note: str


class UpdateAutoRenewRequest(BaseModel):
    enabled: bool
    lang: LangCode = "en"


class ManageCardResponse(BaseModel):
    wallet: TokenWallet
    agent_reply: str


class BogSandboxCompleteRequest(BaseModel):
    outcome: Literal["paid", "failed"] = "paid"


class BogSandboxCompleteResponse(BaseModel):
    order: PaymentOrderSummary
    wallet: TokenWallet
    resumed_goal: GoalResponse | None = None
    agent_reply: str


class StageSnapshotResponse(BaseModel):
    goals: list[GoalResponse]
    activities: list[ActivityEvent]
    memories: list[MemoryItem]
    wallet: TokenWallet
    calendar_events: list["CalendarEvent"] = Field(default_factory=list)
    calendar_prefs: "CalendarPrefs | None" = None
    notes: list["QuickNote"] = Field(default_factory=list)
    diet_plans: list["DietPlan"] = Field(default_factory=list)
    workout_plans: list["WorkoutPlan"] = Field(default_factory=list)
    briefing: "MorningBriefing | None" = None
    briefing_prefs: "BriefingPrefs | None" = None
    watchers: list["WatcherItem"] = Field(default_factory=list)
    storage_mode: Literal["tigris", "local"]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    storage_mode: Literal["tigris", "local"]
    redis_enabled: bool = False
    model: str
    crypto_suite: str = "PQ-v1 · ML-DSA-65 (FIPS 204) + scrypt-512 + SHA3-512"


class TranscriptionResponse(BaseModel):
    text: str
    language: LangCode


# ---------- Agent-Native Handshake Auth Models ----------


class UserProfile(BaseModel):
    id: str
    display_name: str
    agent_name: str
    handle: str | None = None
    has_secret_prompt: bool = False
    secret_prompt_mode: Literal["challenge", "direct"] = "direct"
    crypto_suite: str = "PQ-v1 · ML-DSA-65 (FIPS 204) + scrypt-512 + SHA3-512"
    voice_enrolled: bool = False
    voice_samples: int = 0
    created_at: datetime


class HandshakeRequest(BaseModel):
    message: str = Field(min_length=1, max_length=300)
    lang: LangCode = "en"


class HandshakeResponse(BaseModel):
    status: Literal["authenticated", "unknown_code"]
    agent_reply: str
    token: str | None = None
    user: UserProfile | None = None
    extracted_code: str | None = None
    suggested_code: str | None = None


class VoiceHandshakeResponse(BaseModel):
    status: Literal["authenticated", "voice_mismatch", "unknown_code", "unclear_audio"]
    agent_reply: str
    transcript: str = ""
    detected_language: LangCode = "en"
    voice_match_status: Literal["verified", "enrolled", "mismatch", "unavailable"] = "unavailable"
    voice_score: float | None = None
    cached: bool = False
    token: str | None = None
    user: UserProfile | None = None
    extracted_code: str | None = None
    suggested_code: str | None = None


class VoiceEnrollResponse(BaseModel):
    voice_enrolled: bool
    voice_samples: int
    transcript: str = ""
    agent_reply: str


class AwakenAgentRequest(BaseModel):
    display_name: str = Field(default="Director", max_length=60)
    agent_name: str = Field(default="Atlas", max_length=40)
    custom_code: str | None = Field(default=None, max_length=120)
    lang: LangCode = "en"


class AwakenAgentResponse(BaseModel):
    token: str
    user: UserProfile
    agent_code: str
    agent_reply: str
    transcript: str = ""
    saved_secret_prompt: str = ""
    detected_language: LangCode = "en"


class RotateCodeRequest(BaseModel):
    custom_code: str | None = Field(default=None, max_length=120)


class RotateCodeResponse(BaseModel):
    agent_code: str
    agent_reply: str


# ---------- Living Secret Prompt Auth Models ----------


class PromptRegisterRequest(BaseModel):
    handle: str = Field(min_length=2, max_length=40)
    display_name: str = Field(default="Director", max_length=60)
    agent_name: str = Field(default="Atlas", max_length=40)
    secret_prompt: str = Field(min_length=8, max_length=500)
    lang: LangCode = "en"


class PromptKnockRequest(BaseModel):
    handle: str = Field(min_length=1, max_length=60)
    lang: LangCode = "en"


class PromptKnockResponse(BaseModel):
    status: Literal["challenge_ready", "unknown_handle", "no_prompt_set"]
    challenge_id: str | None = None
    handle: str
    display_name: str | None = None
    agent_name: str | None = None
    challenge_message: str = ""
    mode: Literal["challenge", "direct"] = "direct"
    agent_reply: str = ""


class PromptVerifyRequest(BaseModel):
    challenge_id: str = Field(min_length=6, max_length=120)
    attempt: str = Field(min_length=1, max_length=600)
    lang: LangCode = "en"


class PromptVerifyResponse(BaseModel):
    status: Literal["authenticated", "denied", "expired"]
    agent_reply: str
    transcript: str = ""
    injection_detected: bool = False
    token: str | None = None
    user: UserProfile | None = None
    next_challenge_id: str | None = None
    next_challenge_message: str | None = None


class UpdateSecretPromptRequest(BaseModel):
    secret_prompt: str = Field(min_length=8, max_length=500)
    handle: str | None = Field(default=None, max_length=40)
    lang: LangCode = "en"


class UpdateSecretPromptResponse(BaseModel):
    handle: str | None = None
    secret_prompt: str = ""
    secret_prompt_mode: Literal["challenge", "direct"] = "direct"
    summary_hint: str = ""
    agent_reply: str


# ---------- Agentic Calendar & Web Push Notification Models ----------

CalendarEventStatus = Literal["scheduled", "done", "cancelled"]


class CalendarEvent(BaseModel):
    id: str
    goal_id: str | None = None
    title: str
    notes: str = ""
    location: str = ""
    starts_at: datetime
    ends_at: datetime | None = None
    all_day: bool = False
    status: CalendarEventStatus = "scheduled"
    source: Literal["agent", "user"] = "agent"
    remind_before_mins: list[int] = Field(default_factory=lambda: [60, 0])
    sent_reminders: list[int] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class CalendarPrefs(BaseModel):
    default_reminders: list[int] = Field(default_factory=lambda: [60, 0])
    timezone: str = "Asia/Tbilisi"
    quiet_hours_start: int | None = None
    quiet_hours_end: int | None = None
    push_enabled: bool = True
    agent_note: str = ""
    updated_at: datetime


class UpdateCalendarPrefsRequest(BaseModel):
    default_reminders: list[int] | None = None
    timezone: str | None = None
    quiet_hours_start: int | None = None
    quiet_hours_end: int | None = None
    push_enabled: bool | None = None
    agent_note: str | None = None


class UpdateCalendarEventRequest(BaseModel):
    title: str | None = None
    notes: str | None = None
    location: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    status: CalendarEventStatus | None = None
    remind_before_mins: list[int] | None = None


class CalendarAgentCommandRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=1000)
    timezone: str | None = None
    lang: LangCode = "en"


class CalendarAgentCommandResponse(BaseModel):
    agent_reply: str
    events: list[CalendarEvent]
    prefs: CalendarPrefs
    created_count: int = 0
    updated_count: int = 0
    deleted_count: int = 0
    prefs_updated: bool = False


class CalendarSnapshotResponse(BaseModel):
    events: list[CalendarEvent]
    prefs: CalendarPrefs
    push_subscriptions_count: int = 0
    vapid_public_key: str = ""


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)
    p256dh: str = Field(min_length=10, max_length=500)
    auth: str = Field(min_length=6, max_length=200)
    user_agent: str = ""
    lang: LangCode = "en"
    timezone: str | None = None


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)


class PushStatusResponse(BaseModel):
    vapid_public_key: str
    subscriptions_count: int
    push_enabled: bool


class PushTestResponse(BaseModel):
    sent: int
    failed: int
    message: str


# ---------- Agentic Quick Notes ----------

NoteCategory = Literal["note", "idea", "meeting", "checklist", "plan", "reference", "journal"]
NoteAccent = Literal["amber", "emerald", "violet", "sky", "rose"]


class NoteChecklistItem(BaseModel):
    id: str
    text: str
    done: bool = False


class QuickNote(BaseModel):
    id: str
    title: str
    raw_content: str
    rendered_markdown: str
    summary: str = ""
    category: NoteCategory = "note"
    tags: list[str] = Field(default_factory=list)
    checklist: list[NoteChecklistItem] = Field(default_factory=list)
    accent_color: NoteAccent = "amber"
    pinned: bool = False
    ai_polished: bool = True
    created_at: datetime
    updated_at: datetime


class CreateNoteRequest(BaseModel):
    raw_content: str = Field(min_length=1, max_length=12000)
    title: str | None = Field(default=None, max_length=180)
    enhance_with_ai: bool = True
    accent_color: NoteAccent | None = None
    lang: LangCode = "en"


class UpdateNoteRequest(BaseModel):
    title: str | None = Field(default=None, max_length=180)
    raw_content: str | None = Field(default=None, max_length=12000)
    rendered_markdown: str | None = Field(default=None, max_length=16000)
    summary: str | None = Field(default=None, max_length=400)
    category: NoteCategory | None = None
    tags: list[str] | None = None
    checklist: list[NoteChecklistItem] | None = None
    toggle_checklist_id: str | None = None
    accent_color: NoteAccent | None = None
    pinned: bool | None = None
    re_render: bool = False
    lang: LangCode = "en"


class NotesListResponse(BaseModel):
    notes: list[QuickNote] = Field(default_factory=list)


# ---------- Proactive Morning Briefing & Audio ----------

VoiceName = Literal["nova", "alloy", "echo", "fable", "onyx", "shimmer"]


class BriefingPrefs(BaseModel):
    enabled: bool = True
    time_local: str = "08:30"
    timezone: str = "Asia/Tbilisi"
    voice_enabled: bool = True
    voice_name: VoiceName = "nova"
    last_sent_date: str | None = None
    updated_at: datetime | None = None


class UpdateBriefingPrefsRequest(BaseModel):
    enabled: bool | None = None
    time_local: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    timezone: str | None = Field(default=None, max_length=64)
    voice_enabled: bool | None = None
    voice_name: VoiceName | None = None


class MorningBriefing(BaseModel):
    id: str
    briefing_date: str
    headline: str
    summary: str
    highlights: list[str] = Field(default_factory=list)
    action_focus: str = ""
    spoken_script: str = ""
    lang: LangCode = "en"
    created_at: datetime


class BriefingSnapshotResponse(BaseModel):
    briefing: MorningBriefing | None = None
    prefs: BriefingPrefs


# ---------- Autonomous Background Watchers ----------

WatcherStatus = Literal["active", "triggered", "paused"]


class WatcherItem(BaseModel):
    id: str
    title: str
    condition_prompt: str
    search_query: str = ""
    target_url: str | None = None
    cadence_hours: int = 24
    status: WatcherStatus = "active"
    last_checked_at: datetime | None = None
    last_result_summary: str = ""
    triggered_at: datetime | None = None
    triggered_goal_id: str | None = None
    check_count: int = 0
    created_at: datetime
    updated_at: datetime


class CreateWatcherRequest(BaseModel):
    condition_prompt: str = Field(min_length=4, max_length=500)
    target_url: str | None = Field(default=None, max_length=1000)
    cadence_hours: int = Field(default=24, ge=1, le=168)
    check_now: bool = True
    lang: LangCode = "en"


class UpdateWatcherRequest(BaseModel):
    status: WatcherStatus | None = None
    cadence_hours: int | None = Field(default=None, ge=1, le=168)
    condition_prompt: str | None = Field(default=None, min_length=4, max_length=500)


class WatchersListResponse(BaseModel):
    watchers: list[WatcherItem] = Field(default_factory=list)


class WatcherCheckResponse(BaseModel):
    watcher: WatcherItem
    triggered: bool = False
    summary: str = ""
    spawned_goal: GoalResponse | None = None


# ---------- Multi-Modal: Snap-to-Agent (Vision) & Agent Talks Back (TTS) ----------

SnapMode = Literal["auto", "note", "calendar", "mission"]


class SnapResultResponse(BaseModel):
    detected_kind: Literal["note", "calendar", "mission"]
    agent_reply: str
    extracted_summary: str
    created_note: QuickNote | None = None
    created_event: CalendarEvent | None = None
    created_goal: GoalResponse | None = None


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    voice: VoiceName = "nova"


# ---------- External Loops: Live Calendar .ics Feed & Telegram Bot Bridge ----------


class CalendarFeedUrlResponse(BaseModel):
    https_url: str
    webcal_url: str
    token_preview: str


class TelegramStatusResponse(BaseModel):
    bot_configured: bool
    bot_username: str = ""
    linked: bool = False
    telegram_username: str | None = None
    link_code: str | None = None
    deep_link: str | None = None
    webhook_url: str = ""


class TelegramLinkCodeResponse(BaseModel):
    link_code: str
    deep_link: str | None = None
    expires_in_mins: int = 15
    bot_configured: bool = False
    bot_username: str = ""


# ---------- Growth & Viral: 1-Tap Public Shares & "Crack My AI Lock" Game ----------


class CreateShareRequest(BaseModel):
    kind: Literal["note", "dossier", "diet", "workout"]
    source_id: str = Field(min_length=3, max_length=80)


class CreateShareResponse(BaseModel):
    slug: str
    share_url: str
    kind: Literal["note", "dossier", "diet", "workout"]
    title: str


class PublicShareResponse(BaseModel):
    slug: str
    kind: Literal["note", "dossier", "diet", "workout"]
    title: str
    subtitle: str = ""
    creator_name: str = "Atlas"
    views: int = 0
    created_at: datetime
    note: QuickNote | None = None
    dossier: FinalArtifact | None = None
    diet_plan: "DietPlan | None" = None
    workout_plan: "WorkoutPlan | None" = None


class PublicLockWinner(BaseModel):
    name: str
    attempts: int = 1
    cracked_at: str


class CreatePublicLockRequest(BaseModel):
    creator_name: str = Field(min_length=1, max_length=48)
    title: str = Field(min_length=2, max_length=90)
    teaser: str = Field(default="", max_length=240)
    secret_prompt: str = Field(min_length=8, max_length=700)
    lang: LangCode = "en"


class CreatePublicLockResponse(BaseModel):
    slug: str
    url: str
    title: str
    creator_name: str
    mode: Literal["direct", "challenge"] = "direct"


class PublicLockInfoResponse(BaseModel):
    slug: str
    creator_name: str
    title: str
    teaser: str
    mode: Literal["direct", "challenge"] = "direct"
    attempts_count: int = 0
    cracked_count: int = 0
    recent_winners: list[PublicLockWinner] = Field(default_factory=list)
    challenge_id: str
    challenge_message: str
    created_at: datetime


class PublicLockAttemptRequest(BaseModel):
    challenge_id: str = Field(min_length=4, max_length=80)
    attempt: str = Field(min_length=1, max_length=800)
    player_name: str = Field(default="Challenger", max_length=40)
    lang: LangCode = "en"


class PublicLockAttemptResponse(BaseModel):
    status: Literal["cracked", "denied", "expired"]
    agent_reply: str
    injection_detected: bool = False
    attempts_count: int = 0
    cracked_count: int = 0
    recent_winners: list[PublicLockWinner] = Field(default_factory=list)
    next_challenge_id: str | None = None
    next_challenge_message: str | None = None


# ---------- Agentic Diet Plans (Recipes + Macros + YouTube + Calendar Sync) ----------

DietMealSlot = Literal[
    "breakfast", "morning_snack", "lunch", "afternoon_snack", "dinner", "evening_snack"
]
DietGoalType = Literal[
    "weight_loss", "muscle_gain", "balanced", "keto", "vegan", "mediterranean", "high_protein", "custom"
]


class DietMeal(BaseModel):
    id: str
    slot: DietMealSlot = "lunch"
    time_local: str = "13:00"
    name: str
    calories: int = 0
    protein_g: int = 0
    carbs_g: int = 0
    fat_g: int = 0
    prep_mins: int = 15
    ingredients: list[str] = Field(default_factory=list)
    recipe_steps: list[str] = Field(default_factory=list)
    chef_tip: str = ""
    youtube_url: str = ""
    youtube_title: str = ""
    calendar_event_id: str | None = None


class DietDay(BaseModel):
    day_number: int
    date_iso: str
    theme: str = ""
    total_calories: int = 0
    meals: list[DietMeal] = Field(default_factory=list)


class DietGroceryItem(BaseModel):
    id: str
    name: str
    amount: str = ""
    category: str = "Produce"
    checked: bool = False


class DietPlan(BaseModel):
    id: str
    title: str
    summary: str = ""
    raw_prompt: str = ""
    goal_type: DietGoalType = "balanced"
    days_count: int = 3
    start_date: str
    daily_calories_target: int = 2000
    daily_protein_g: int = 120
    daily_carbs_g: int = 200
    daily_fat_g: int = 65
    hydration_tip: str = ""
    days: list[DietDay] = Field(default_factory=list)
    grocery_list: list[DietGroceryItem] = Field(default_factory=list)
    calendar_attached: bool = False
    calendar_events_count: int = 0
    linked_workout_plan_id: str | None = None
    lang: LangCode = "en"
    created_at: datetime
    updated_at: datetime


class CreateDietPlanRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    days_count: int | None = Field(default=None, ge=1, le=7)
    daily_calories: int | None = Field(default=None, ge=900, le=6000)
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    attach_to_calendar: bool = True
    timezone: str | None = None
    lang: LangCode = "en"


class AttachDietCalendarRequest(BaseModel):
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    timezone: str | None = None


class DietPlanActionResponse(BaseModel):
    plan: DietPlan
    calendar_events_created: int = 0
    agent_reply: str = ""


class DietPlansListResponse(BaseModel):
    plans: list[DietPlan] = Field(default_factory=list)


# ---------- Agentic Gym Workouts (Splits, Live Gym Mode, Progressive Overload, YouTube Form, Vision) ----------

WorkoutGoalType = Literal[
    "hypertrophy", "strength", "fat_loss", "athletic", "home_bodyweight", "mobility", "custom"
]


class WorkoutSetLog(BaseModel):
    set_number: int
    weight_kg: float | None = None
    reps: int | None = None
    completed: bool = False
    logged_at: str | None = None


class WorkoutExercise(BaseModel):
    id: str
    name: str
    muscle_group: str = ""
    sets: int = 3
    reps_target: str = "8-12"
    rest_secs: int = 90
    target_weight_hint: str = ""
    form_cues: list[str] = Field(default_factory=list)
    equipment: str = ""
    youtube_url: str = ""
    youtube_title: str = ""
    set_logs: list[WorkoutSetLog] = Field(default_factory=list)


class WorkoutDay(BaseModel):
    day_number: int
    date_iso: str
    is_rest_day: bool = False
    focus: str = ""
    time_local: str = "18:30"
    duration_mins: int = 50
    warmup: list[str] = Field(default_factory=list)
    exercises: list[WorkoutExercise] = Field(default_factory=list)
    cooldown: list[str] = Field(default_factory=list)
    completed: bool = False
    calendar_event_id: str | None = None


class WorkoutPlan(BaseModel):
    id: str
    title: str
    summary: str = ""
    raw_prompt: str = ""
    goal_type: WorkoutGoalType = "hypertrophy"
    days_per_week: int = 4
    total_days: int = 7
    default_time_local: str = "18:30"
    start_date: str
    experience_level: str = "intermediate"
    equipment_notes: str = ""
    progression_rule: str = ""
    days: list[WorkoutDay] = Field(default_factory=list)
    calendar_attached: bool = False
    calendar_events_count: int = 0
    linked_diet_plan_id: str | None = None
    lang: LangCode = "en"
    created_at: datetime
    updated_at: datetime


class CreateWorkoutPlanRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    days_count: int | None = Field(default=None, ge=1, le=7)
    preferred_time: str = Field(default="18:30", pattern=r"^\d{2}:\d{2}$")
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    attach_to_calendar: bool = True
    linked_diet_plan_id: str | None = None
    timezone: str | None = None
    lang: LangCode = "en"


class AttachWorkoutCalendarRequest(BaseModel):
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    preferred_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    timezone: str | None = None


class LogWorkoutSetRequest(BaseModel):
    day_number: int = Field(ge=1, le=7)
    exercise_id: str
    set_number: int = Field(ge=1, le=20)
    weight_kg: float | None = Field(default=None, ge=0, le=1000)
    reps: int | None = Field(default=None, ge=0, le=500)
    completed: bool = True


class CoachAdjustWorkoutRequest(BaseModel):
    day_number: int = Field(ge=1, le=7)
    instruction: str = Field(min_length=2, max_length=800)
    exercise_id: str | None = None
    lang: LangCode = "en"


class CoachAdjustWorkoutResponse(BaseModel):
    plan: WorkoutPlan
    agent_reply: str
    swapped_exercise_name: str | None = None
    logged_sets_count: int = 0


class WorkoutPlanActionResponse(BaseModel):
    plan: WorkoutPlan
    calendar_events_created: int = 0
    agent_reply: str = ""


class WorkoutPlansListResponse(BaseModel):
    plans: list[WorkoutPlan] = Field(default_factory=list)


class SnapEquipmentResponse(BaseModel):
    mode: Literal["explain", "build_workout"]
    equipment_detected: list[str] = Field(default_factory=list)
    agent_reply: str
    machine_guide_markdown: str = ""
    created_plan: WorkoutPlan | None = None
    calendar_events_created: int = 0


class AdminLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AdminLoginResponse(BaseModel):
    token: str
    username: str
    expires_at: datetime


class AdminUpdateUserRequest(BaseModel):
    plan_tier: Literal["free", "spark", "pro_monthly", "studio_monthly"] | None = None
    add_tokens: int | None = Field(default=None, ge=-10_000_000, le=50_000_000)
    set_tokens_limit: int | None = Field(default=None, ge=0, le=100_000_000)
    subscription_days: int | None = Field(default=None, ge=1, le=3650)
    auto_renew_enabled: bool | None = None


# ---------- Agentic Cinema / Personalized Movie Concierge ----------

MovieMediaType = Literal["movie", "series"]
MovieStatus = Literal["suggested", "watchlist", "watched", "dismissed"]
MovieReaction = Literal["none", "loved", "liked", "disliked"]


class MovieItem(BaseModel):
    id: str
    imdb_id: str | None = None
    title: str
    media_type: MovieMediaType = "movie"
    year: int | None = None
    runtime_mins: int | None = None
    imdb_rating: float | None = None
    genres: list[str] = Field(default_factory=list)
    director: str = ""
    cast: list[str] = Field(default_factory=list)
    poster_url: str = ""
    trailer_url: str = ""
    imdb_url: str = ""
    watch_url: str = ""
    overview: str = ""
    why_for_you: str = ""
    match_score: int = 88
    status: MovieStatus = "suggested"
    reaction: MovieReaction = "none"
    user_note: str = ""
    calendar_event_id: str | None = None
    created_at: datetime
    updated_at: datetime


class MovieTasteProfile(BaseModel):
    favorite_genres: list[str] = Field(default_factory=list)
    disliked_genres: list[str] = Field(default_factory=list)
    favorite_directors: list[str] = Field(default_factory=list)
    preferred_languages: list[str] = Field(default_factory=list)
    preferred_moods: list[str] = Field(default_factory=list)
    taste_summary: str = ""
    taste_notes: str = ""
    updated_at: datetime | None = None


class MovieSearchResult(BaseModel):
    imdb_id: str
    title: str
    media_type: MovieMediaType = "movie"
    year: int | None = None
    poster_url: str = ""
    cast_summary: str = ""
    imdb_url: str = ""


class MovieSearchResponse(BaseModel):
    results: list[MovieSearchResult] = Field(default_factory=list)


class MoviesSnapshotResponse(BaseModel):
    profile: MovieTasteProfile
    movies: list[MovieItem] = Field(default_factory=list)


class SuggestMoviesRequest(BaseModel):
    prompt: str = Field(default="", max_length=600)
    media_type: Literal["any", "movie", "series"] = "any"
    count: int = Field(default=5, ge=3, le=8)
    lang: LangCode = "en"


class SuggestMoviesResponse(BaseModel):
    suggestions: list[MovieItem] = Field(default_factory=list)
    profile: MovieTasteProfile
    agent_reply: str = ""


class AddFavoriteMovieRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    imdb_id: str | None = Field(default=None, max_length=32)
    media_type: MovieMediaType = "movie"
    year: int | None = None
    poster_url: str | None = None
    status: MovieStatus = "watched"
    reaction: MovieReaction = "loved"
    user_note: str = Field(default="", max_length=400)
    lang: LangCode = "en"


class UpdateMovieRequest(BaseModel):
    status: MovieStatus | None = None
    reaction: MovieReaction | None = None
    user_note: str | None = Field(default=None, max_length=400)


class UpdateMovieProfileRequest(BaseModel):
    favorite_genres: list[str] | None = None
    disliked_genres: list[str] | None = None
    favorite_directors: list[str] | None = None
    preferred_languages: list[str] | None = None
    taste_notes: str | None = Field(default=None, max_length=1000)


class ScheduleMovieNightRequest(BaseModel):
    date_iso: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time_local: str = Field(default="21:00", pattern=r"^\d{2}:\d{2}$")
    timezone: str | None = None
    lang: LangCode = "en"


class ScheduleMovieNightResponse(BaseModel):
    movie: MovieItem
    calendar_event: CalendarEvent
    agent_reply: str = ""


# ---------- Agentic Hydration / Drink Water Coach ----------

HydrationSpan = Literal["month", "year"]


class HydrationSlot(BaseModel):
    id: str
    time_local: str = "08:00"
    amount_ml: int = 300
    label: str = ""
    tip: str = ""


class HydrationPlan(BaseModel):
    id: str
    title: str
    summary: str = ""
    raw_profile_prompt: str = ""
    weight_kg: float | None = None
    height_cm: float | None = None
    age: int | None = None
    activity_level: str = "moderate"
    health_conditions: str = ""
    wake_time: str = "07:30"
    sleep_time: str = "23:00"
    daily_target_ml: int = 2500
    daily_target_liters: float = 2.5
    calculation_rationale: str = ""
    medical_safety_note: str = ""
    slots: list[HydrationSlot] = Field(default_factory=list)
    schedule_span: HydrationSpan = "month"
    start_date: str
    active_until: str
    timezone: str = "Asia/Tbilisi"
    push_reminders_enabled: bool = True
    calendar_attached: bool = False
    calendar_events_count: int = 0
    calendar_event_ids: list[str] = Field(default_factory=list)
    lang: LangCode = "en"
    created_at: datetime
    updated_at: datetime


class HydrationDayLog(BaseModel):
    date_iso: str
    total_ml: int = 0
    target_ml: int = 2500
    completed_slot_ids: list[str] = Field(default_factory=list)
    extra_ml: int = 0


class HydrationSnapshotResponse(BaseModel):
    plan: HydrationPlan | None = None
    today_log: HydrationDayLog
    recent_logs: list[HydrationDayLog] = Field(default_factory=list)
    streak_days: int = 0


class CreateHydrationPlanRequest(BaseModel):
    prompt: str = Field(default="", max_length=1500)
    weight_kg: float | None = Field(default=None, ge=25, le=300)
    height_cm: float | None = Field(default=None, ge=100, le=250)
    age: int | None = Field(default=None, ge=10, le=110)
    activity_level: str | None = Field(default=None, max_length=40)
    health_conditions: str | None = Field(default=None, max_length=600)
    wake_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    sleep_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    schedule_span: HydrationSpan = "month"
    attach_to_calendar: bool = True
    timezone: str | None = None
    lang: LangCode = "en"


class ExtendHydrationRequest(BaseModel):
    mode: HydrationSpan = "month"
    attach_to_calendar: bool = True
    lang: LangCode = "en"


class LogWaterRequest(BaseModel):
    slot_id: str | None = None
    add_ml: int | None = Field(default=None, ge=-2000, le=3000)
    date_iso: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class HydrationAgentCommandRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=800)
    lang: LangCode = "en"


class HydrationActionResponse(BaseModel):
    plan: HydrationPlan | None = None
    today_log: HydrationDayLog
    recent_logs: list[HydrationDayLog] = Field(default_factory=list)
    streak_days: int = 0
    calendar_events_created: int = 0
    agent_reply: str = ""


StageSnapshotResponse.model_rebuild()
PublicShareResponse.model_rebuild()
