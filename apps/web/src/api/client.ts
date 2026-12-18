import type { components } from './schema'
import { getStoredLang } from '../i18n/LanguageContext'

export type Goal = components['schemas']['GoalResponse']
export type ActivityEvent = components['schemas']['ActivityEvent']
export type MemoryItem = components['schemas']['MemoryItem']
export type AttachmentMeta = components['schemas']['AttachmentMeta']
export type StageSnapshot = components['schemas']['StageSnapshotResponse']
export type ChoiceCard = components['schemas']['ChoiceCardPayload']
export type DraftCard = components['schemas']['DraftCardPayload']
export type PlanCard = components['schemas']['PlanCardPayload']
export type ConfirmCard = components['schemas']['ConfirmCardPayload']
export type BillingCard = components['schemas']['BillingCardPayload']
export type UserDecision = components['schemas']['UserDecisionRequest']
export type ActionButton = components['schemas']['ActionButton']
export type MissionState = components['schemas']['MissionState']
export type MissionStep = components['schemas']['MissionStep']
export type FollowUpSuggestion = components['schemas']['FollowUpSuggestion']
export type FinalArtifact = components['schemas']['FinalArtifact']
export type TokenWallet = components['schemas']['TokenWallet']
export type SavedCardInfo = components['schemas']['SavedCardInfo']
export type ManageCardResponse = components['schemas']['ManageCardResponse']
export type TokenUsageEntry = components['schemas']['TokenUsageEntry']
export type PaymentOrderSummary = components['schemas']['PaymentOrderSummary']
export type AgenticCheckoutResponse = components['schemas']['AgenticCheckoutResponse']
export type BogSandboxCompleteResponse = components['schemas']['BogSandboxCompleteResponse']
export type UserProfile = components['schemas']['UserProfile']
export type HandshakeResponse = components['schemas']['HandshakeResponse']
export type VoiceHandshakeResponse = components['schemas']['VoiceHandshakeResponse']
export type VoiceEnrollResponse = components['schemas']['VoiceEnrollResponse']
export type AwakenAgentResponse = components['schemas']['AwakenAgentResponse']
export type RotateCodeResponse = components['schemas']['RotateCodeResponse']
export type PromptKnockResponse = components['schemas']['PromptKnockResponse']
export type PromptVerifyResponse = components['schemas']['PromptVerifyResponse']
export type UpdateSecretPromptResponse = components['schemas']['UpdateSecretPromptResponse']
export type CalendarEvent = components['schemas']['CalendarEvent']
export type CalendarPrefs = components['schemas']['CalendarPrefs']
export type CalendarSnapshot = components['schemas']['CalendarSnapshotResponse']
export type CalendarAgentResponse = components['schemas']['CalendarAgentCommandResponse']
export type UpdateCalendarEvent = components['schemas']['UpdateCalendarEventRequest']
export type UpdateCalendarPrefs = components['schemas']['UpdateCalendarPrefsRequest']
export type PushStatus = components['schemas']['PushStatusResponse']
export type PushTestResponse = components['schemas']['PushTestResponse']
export type QuickNote = components['schemas']['QuickNote']
export type MovieItem = components['schemas']['MovieItem']
export type MovieTasteProfile = components['schemas']['MovieTasteProfile']
export type MovieSearchResult = components['schemas']['MovieSearchResult']
export type MoviesSnapshot = components['schemas']['MoviesSnapshotResponse']
export type SuggestMoviesResponse = components['schemas']['SuggestMoviesResponse']
export type ScheduleMovieNightResponse = components['schemas']['ScheduleMovieNightResponse']
export type HydrationSlot = components['schemas']['HydrationSlot']
export type HydrationPlan = components['schemas']['HydrationPlan']
export type HydrationDayLog = components['schemas']['HydrationDayLog']
export type HydrationSnapshot = components['schemas']['HydrationSnapshotResponse']
export type HydrationActionResponse = components['schemas']['HydrationActionResponse']
export type NoteChecklistItem = components['schemas']['NoteChecklistItem']
export type NoteCategory = QuickNote['category']
export type NoteAccent = QuickNote['accent_color']
export type CreateNotePayload = components['schemas']['CreateNoteRequest']
export type UpdateNotePayload = components['schemas']['UpdateNoteRequest']
export type BriefingPrefs = components['schemas']['BriefingPrefs']
export type MorningBriefing = components['schemas']['MorningBriefing']
export type VoiceName = 'nova' | 'alloy' | 'echo' | 'fable' | 'onyx' | 'shimmer'
export type WatcherItem = components['schemas']['WatcherItem']
export type WatcherCheckResponse = components['schemas']['WatcherCheckResponse']
export type SnapMode = 'auto' | 'note' | 'calendar' | 'mission'
export type SnapResultResponse = components['schemas']['SnapResultResponse']
export type CalendarFeedUrlResponse = components['schemas']['CalendarFeedUrlResponse']
export type TelegramStatusResponse = components['schemas']['TelegramStatusResponse']
export type TelegramLinkCodeResponse = components['schemas']['TelegramLinkCodeResponse']
export type CreateShareResponse = components['schemas']['CreateShareResponse']
export type PublicShareResponse = components['schemas']['PublicShareResponse']
export type CreatePublicLockResponse = components['schemas']['CreatePublicLockResponse']
export type PublicLockInfoResponse = components['schemas']['PublicLockInfoResponse']
export type PublicLockAttemptResponse = components['schemas']['PublicLockAttemptResponse']
export type DietPlan = components['schemas']['DietPlan']
export type DietDay = components['schemas']['DietDay']
export type DietMeal = components['schemas']['DietMeal']
export type DietGroceryItem = components['schemas']['DietGroceryItem']
export type DietPlanActionResponse = components['schemas']['DietPlanActionResponse']
export type WorkoutPlan = components['schemas']['WorkoutPlan']
export type WorkoutDay = components['schemas']['WorkoutDay']
export type WorkoutExercise = components['schemas']['WorkoutExercise']
export type WorkoutSetLog = components['schemas']['WorkoutSetLog']
export type WorkoutPlanActionResponse = components['schemas']['WorkoutPlanActionResponse']
export type CoachAdjustWorkoutResponse = components['schemas']['CoachAdjustWorkoutResponse']
export type SnapEquipmentResponse = components['schemas']['SnapEquipmentResponse']
export type AutonomyLevel = Goal['autonomy']

export const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
const TOKEN_STORAGE_KEY = 'do_agentic_session_token'

export function getSessionToken(): string {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY) || ''
  } catch {
    return ''
  }
}

export function setSessionToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token)
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY)
    }
  } catch {
    // ignore storage errors
  }
}

export class UnauthorizedError extends Error {
  constructor(message = 'Unauthorized') {
    super(message)
    this.name = 'UnauthorizedError'
  }
}

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const headers: Record<string, string> = {
    'Accept-Language': getStoredLang(),
    ...extra,
  }
  const token = getSessionToken()
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  return headers
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method || 'GET').toUpperCase()
  const maxAttempts = method === 'GET' ? 2 : 2
  let lastErr: Error | null = null

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    let res: Response
    try {
      res = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers: authHeaders(
          init?.body instanceof FormData
            ? {}
            : { 'Content-Type': 'application/json', ...(init?.headers as Record<string, string>) },
        ),
      })
    } catch (netErr) {
      if (attempt < maxAttempts && method === 'GET') {
        await new Promise((r) => setTimeout(r, 450))
        continue
      }
      throw netErr instanceof Error ? netErr : new Error('Network error')
    }

    if (res.status === 401) {
      throw new UnauthorizedError()
    }

    // Transparently retry once on brief 502/503/504 (DB socket refresh or Fly rolling restart)
    if ((res.status === 502 || res.status === 503 || res.status === 504) && attempt < maxAttempts) {
      await new Promise((r) => setTimeout(r, 450))
      continue
    }

    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const json = (await res.json()) as { detail?: string }
        if (json.detail) detail = json.detail
      } catch {
        const text = await res.text()
        if (text) detail = text
      }
      lastErr = new Error(detail)
      throw lastErr
    }
    return res.json() as Promise<T>
  }

  throw lastErr ?? new Error('Request failed')
}

export const api = {
  // Agent-Native Handshake Auth (Text + AI Voice Login)
  handshake: (message: string) =>
    request<HandshakeResponse>('/api/auth/handshake', {
      method: 'POST',
      body: JSON.stringify({ message, lang: getStoredLang() }),
    }),

  voiceHandshake: async (blob: Blob): Promise<VoiceHandshakeResponse> => {
    const ext = blob.type.includes('mp4') ? 'mp4' : blob.type.includes('ogg') ? 'ogg' : 'webm'
    const form = new FormData()
    form.append('audio', blob, `voice-auth.${ext}`)
    form.append('lang', getStoredLang())
    return request<VoiceHandshakeResponse>('/api/auth/voice-handshake', {
      method: 'POST',
      body: form,
    })
  },

  enrollVoiceprint: async (blob: Blob): Promise<VoiceEnrollResponse> => {
    const ext = blob.type.includes('mp4') ? 'mp4' : blob.type.includes('ogg') ? 'ogg' : 'webm'
    const form = new FormData()
    form.append('audio', blob, `voice-enroll.${ext}`)
    form.append('lang', getStoredLang())
    return request<VoiceEnrollResponse>('/api/auth/voiceprint/enroll', {
      method: 'POST',
      body: form,
    })
  },

  clearVoiceprint: () =>
    request<VoiceEnrollResponse>('/api/auth/voiceprint', {
      method: 'DELETE',
    }),

  // Living Secret Prompt Auth (Teach Your Agent How to Recognize You)
  promptRegister: (payload: {
    handle: string
    display_name: string
    agent_name: string
    secret_prompt: string
  }) =>
    request<AwakenAgentResponse>('/api/auth/prompt/register', {
      method: 'POST',
      body: JSON.stringify({ ...payload, lang: getStoredLang() }),
    }),

  promptVoiceRegister: async (blob: Blob): Promise<AwakenAgentResponse> => {
    const ext = blob.type.includes('mp4') ? 'mp4' : blob.type.includes('ogg') ? 'ogg' : 'webm'
    const form = new FormData()
    form.append('audio', blob, `prompt-setup.${ext}`)
    form.append('lang', getStoredLang())
    return request<AwakenAgentResponse>('/api/auth/prompt/voice-register', {
      method: 'POST',
      body: form,
    })
  },

  promptKnock: (handle: string) =>
    request<PromptKnockResponse>('/api/auth/prompt/knock', {
      method: 'POST',
      body: JSON.stringify({ handle, lang: getStoredLang() }),
    }),

  promptVerify: (challenge_id: string, attempt: string) =>
    request<PromptVerifyResponse>('/api/auth/prompt/verify', {
      method: 'POST',
      body: JSON.stringify({ challenge_id, attempt, lang: getStoredLang() }),
    }),

  promptVerifyVoice: async (challengeId: string, blob: Blob): Promise<PromptVerifyResponse> => {
    const ext = blob.type.includes('mp4') ? 'mp4' : blob.type.includes('ogg') ? 'ogg' : 'webm'
    const form = new FormData()
    form.append('challenge_id', challengeId)
    form.append('audio', blob, `prompt-answer.${ext}`)
    form.append('lang', getStoredLang())
    return request<PromptVerifyResponse>('/api/auth/prompt/verify-voice', {
      method: 'POST',
      body: form,
    })
  },

  getSecretPrompt: () => request<UpdateSecretPromptResponse>('/api/auth/prompt'),

  updateSecretPrompt: (secret_prompt: string, handle?: string) =>
    request<UpdateSecretPromptResponse>('/api/auth/prompt', {
      method: 'PATCH',
      body: JSON.stringify({
        secret_prompt,
        handle: handle || null,
        lang: getStoredLang(),
      }),
    }),

  awaken: (display_name: string, agent_name: string, custom_code?: string) =>
    request<AwakenAgentResponse>('/api/auth/awaken', {
      method: 'POST',
      body: JSON.stringify({
        display_name,
        agent_name,
        custom_code: custom_code || null,
        lang: getStoredLang(),
      }),
    }),

  voiceAwaken: async (blob: Blob): Promise<AwakenAgentResponse> => {
    const ext = blob.type.includes('mp4') ? 'mp4' : blob.type.includes('ogg') ? 'ogg' : 'webm'
    const form = new FormData()
    form.append('audio', blob, `voice-awaken.${ext}`)
    form.append('lang', getStoredLang())
    return request<AwakenAgentResponse>('/api/auth/voice-awaken', {
      method: 'POST',
      body: form,
    })
  },

  me: () => request<UserProfile>('/api/auth/me'),

  rotateCode: (custom_code?: string) =>
    request<RotateCodeResponse>('/api/auth/rotate', {
      method: 'POST',
      body: JSON.stringify({ custom_code: custom_code || null }),
    }),

  lock: () =>
    request<{ locked: boolean }>('/api/auth/lock', {
      method: 'POST',
    }),

  // Agentic Billing & Bank of Georgia (BOG)
  getWallet: () => request<TokenWallet>('/api/billing/wallet'),

  proposeBilling: () =>
    request<Goal>('/api/billing/propose', {
      method: 'POST',
    }),

  startBogCheckout: (
    plan_id: 'spark' | 'pro_monthly' | 'studio_monthly' | 'pro' | 'studio',
    goal_id?: string | null,
    pending_intent?: string | null,
    opts?: { save_card?: boolean; use_saved_card?: boolean },
  ) =>
    request<AgenticCheckoutResponse>('/api/billing/checkout', {
      method: 'POST',
      body: JSON.stringify({
        plan_id,
        goal_id: goal_id || null,
        pending_intent: pending_intent || null,
        save_card: opts?.save_card ?? true,
        use_saved_card: opts?.use_saved_card ?? false,
        lang: getStoredLang(),
      }),
    }),

  toggleAutoRenew: (enabled: boolean) =>
    request<ManageCardResponse>('/api/billing/subscription/auto-renew', {
      method: 'PATCH',
      body: JSON.stringify({ enabled, lang: getStoredLang() }),
    }),

  deleteSavedCard: () =>
    request<ManageCardResponse>('/api/billing/saved-card', {
      method: 'DELETE',
    }),

  verifyBogOrder: (orderId: string) =>
    request<BogSandboxCompleteResponse>(`/api/billing/orders/${orderId}/verify`, {
      method: 'POST',
    }),

  completeBogSandbox: (orderId: string, outcome: 'paid' | 'failed') =>
    request<BogSandboxCompleteResponse>(`/api/billing/orders/${orderId}/sandbox-complete`, {
      method: 'POST',
      body: JSON.stringify({ outcome }),
    }),

  // Living Stage
  getStage: () => request<StageSnapshot>('/api/stage'),

  createGoal: (raw_intent: string, autonomy: AutonomyLevel, attachments: AttachmentMeta[]) =>
    request<Goal>('/api/goals', {
      method: 'POST',
      body: JSON.stringify({ raw_intent, autonomy, attachments, lang: getStoredLang() }),
    }),

  decideGoal: (goalId: string, decision: UserDecision) =>
    request<Goal>(`/api/goals/${goalId}/decide`, {
      method: 'POST',
      body: JSON.stringify(decision),
    }),

  toggleMissionStep: (goalId: string, stepId: string) =>
    request<Goal>(`/api/goals/${goalId}/mission/steps/${stepId}/toggle`, {
      method: 'POST',
    }),

  runMissionStep: (goalId: string, stepId: string) =>
    request<Goal>(`/api/goals/${goalId}/mission/steps/${stepId}/run`, {
      method: 'POST',
    }),

  completeMission: (goalId: string) =>
    request<Goal>(`/api/goals/${goalId}/mission/complete`, {
      method: 'POST',
    }),

  updateAutonomy: (goalId: string, autonomy: AutonomyLevel) =>
    request<Goal>(`/api/goals/${goalId}/autonomy`, {
      method: 'PATCH',
      body: JSON.stringify({ autonomy }),
    }),

  reopenGoal: (goalId: string) =>
    request<Goal>(`/api/goals/${goalId}/reopen`, {
      method: 'POST',
    }),

  deleteGoal: (goalId: string) =>
    request<{ deleted: boolean }>(`/api/goals/${goalId}`, {
      method: 'DELETE',
    }),

  deleteMemory: (memoryId: string) =>
    request<{ deleted: boolean }>(`/api/memories/${memoryId}`, {
      method: 'DELETE',
    }),

  uploadAttachment: async (file: File): Promise<AttachmentMeta> => {
    const form = new FormData()
    form.append('file', file)
    return request<AttachmentMeta>('/api/attachments', {
      method: 'POST',
      body: form,
    })
  },

  transcribeVoice: async (blob: Blob): Promise<{ text: string; language: 'en' | 'ka' }> => {
    const ext = blob.type.includes('mp4') ? 'mp4' : blob.type.includes('ogg') ? 'ogg' : 'webm'
    const form = new FormData()
    form.append('audio', blob, `voice.${ext}`)
    form.append('lang', getStoredLang())
    return request<{ text: string; language: 'en' | 'ka' }>('/api/voice/transcribe', {
      method: 'POST',
      body: form,
    })
  },

  // Agentic Calendar & Web Push
  getCalendar: () => request<CalendarSnapshot>('/api/calendar'),

  calendarAgent: (instruction: string, timezone?: string) =>
    request<CalendarAgentResponse>('/api/calendar/agent', {
      method: 'POST',
      body: JSON.stringify({
        instruction,
        timezone: timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
        lang: getStoredLang(),
      }),
    }),

  updateCalendarEvent: (eventId: string, patch: UpdateCalendarEvent) =>
    request<CalendarEvent>(`/api/calendar/events/${eventId}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  deleteCalendarEvent: (eventId: string) =>
    request<{ deleted: boolean }>(`/api/calendar/events/${eventId}`, {
      method: 'DELETE',
    }),

  updateCalendarPrefs: (patch: UpdateCalendarPrefs) =>
    request<CalendarPrefs>('/api/calendar/prefs', {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  getPushStatus: () => request<PushStatus>('/api/push/status'),

  subscribePush: (payload: {
    endpoint: string
    p256dh: string
    auth: string
    user_agent?: string
    timezone?: string
  }) =>
    request<PushStatus>('/api/push/subscribe', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        lang: getStoredLang(),
        timezone:
          payload.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
      }),
    }),

  unsubscribePush: (endpoint: string) =>
    request<PushStatus>('/api/push/unsubscribe', {
      method: 'POST',
      body: JSON.stringify({ endpoint }),
    }),

  sendTestPush: () =>
    request<PushTestResponse>('/api/push/test', {
      method: 'POST',
    }),

  // Agentic Quick Notes
  listNotes: () => request<{ notes: QuickNote[] }>('/api/notes'),

  createNote: (payload: {
    raw_content: string
    title?: string
    enhance_with_ai?: boolean
    accent_color?: NoteAccent
  }) =>
    request<QuickNote>('/api/notes', {
      method: 'POST',
      body: JSON.stringify({
        raw_content: payload.raw_content,
        title: payload.title || undefined,
        enhance_with_ai: payload.enhance_with_ai ?? true,
        accent_color: payload.accent_color || undefined,
        lang: getStoredLang(),
      }),
    }),

  updateNote: (noteId: string, payload: Partial<UpdateNotePayload>) =>
    request<QuickNote>(`/api/notes/${noteId}`, {
      method: 'PATCH',
      body: JSON.stringify({ ...payload, lang: getStoredLang() }),
    }),

  deleteNote: (noteId: string) =>
    request<{ status: string; id: string }>(`/api/notes/${noteId}`, {
      method: 'DELETE',
    }),

  // Proactive Morning Audio Briefing
  getBriefing: () => request<{ briefing: MorningBriefing | null; prefs: BriefingPrefs }>('/api/briefing'),

  generateBriefing: () =>
    request<MorningBriefing>('/api/briefing/generate', {
      method: 'POST',
    }),

  updateBriefingPrefs: (payload: Partial<BriefingPrefs>) =>
    request<BriefingPrefs>('/api/briefing/prefs', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  // Autonomous Watchers
  listWatchers: () => request<{ watchers: WatcherItem[] }>('/api/watchers'),

  createWatcher: (payload: {
    condition_prompt: string
    target_url?: string
    cadence_hours?: number
    check_now?: boolean
  }) =>
    request<WatcherCheckResponse>('/api/watchers', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        lang: getStoredLang(),
      }),
    }),

  checkWatcherNow: (watcherId: string) =>
    request<WatcherCheckResponse>(`/api/watchers/${watcherId}/check`, {
      method: 'POST',
    }),

  updateWatcher: (
    watcherId: string,
    payload: { status?: 'active' | 'triggered' | 'paused'; cadence_hours?: number },
  ) =>
    request<WatcherItem>(`/api/watchers/${watcherId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  deleteWatcher: (watcherId: string) =>
    request<{ status: string; id: string }>(`/api/watchers/${watcherId}`, {
      method: 'DELETE',
    }),

  // Multi-Modal: Snap-to-Agent (Vision)
  snapImage: async (
    file: File,
    opts?: { mode?: SnapMode; instruction?: string },
  ): Promise<SnapResultResponse> => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('mode', opts?.mode || 'auto')
    fd.append('instruction', opts?.instruction || '')
    fd.append('lang', getStoredLang())
    fd.append(
      'timezone_name',
      Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
    )
    return request<SnapResultResponse>('/api/snap', {
      method: 'POST',
      body: fd,
    })
  },

  // Multi-Modal: Agent Talks Back (OpenAI TTS MP3 Blob)
  speakText: async (text: string, voice: VoiceName = 'nova', isPublicGate = false): Promise<Blob> => {
    const endpoint = isPublicGate ? '/api/auth/prompt/speak' : '/api/voice/speak'
    const res = await fetch(`${API_BASE}${endpoint}`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ text, voice }),
    })
    if (res.status === 401) throw new UnauthorizedError()
    if (!res.ok) {
      throw new Error(`Speech HTTP ${res.status}`)
    }
    return res.blob()
  },

  // External Loops: Live Calendar .ics Feed & Telegram Bridge
  getCalendarFeedUrl: () => request<CalendarFeedUrlResponse>('/api/calendar/feed-url'),

  rotateCalendarFeedUrl: () =>
    request<CalendarFeedUrlResponse>('/api/calendar/feed-url/rotate', {
      method: 'POST',
    }),

  getTelegramStatus: () => request<TelegramStatusResponse>('/api/integrations/telegram/status'),

  createTelegramLinkCode: () =>
    request<TelegramLinkCodeResponse>('/api/integrations/telegram/link-code', {
      method: 'POST',
    }),

  unlinkTelegram: () =>
    request<{ status: string }>('/api/integrations/telegram/unlink', {
      method: 'POST',
    }),

  // Growth & Viral: 1-Tap Shareable Dossiers, Notes, Diet & Workout Plans
  createShare: (kind: 'note' | 'dossier' | 'diet' | 'workout', source_id: string) =>
    request<CreateShareResponse>('/api/share', {
      method: 'POST',
      body: JSON.stringify({ kind, source_id }),
    }),

  getPublicShare: (slug: string) =>
    request<PublicShareResponse>(`/api/public/share/${encodeURIComponent(slug)}`),

  // Agentic Diet Plans (Recipes + Macros + YouTube + Calendar Sync)
  listDietPlans: () => request<{ plans: DietPlan[] }>('/api/diet-plans'),

  createDietPlan: (payload: {
    prompt: string
    days_count?: number
    daily_calories?: number
    start_date?: string
    attach_to_calendar?: boolean
  }) =>
    request<DietPlanActionResponse>('/api/diet-plans', {
      method: 'POST',
      body: JSON.stringify({
        prompt: payload.prompt,
        days_count: payload.days_count,
        daily_calories: payload.daily_calories,
        start_date: payload.start_date || undefined,
        attach_to_calendar: payload.attach_to_calendar ?? true,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
        lang: getStoredLang(),
      }),
    }),

  attachDietCalendar: (planId: string, start_date?: string) =>
    request<DietPlanActionResponse>(`/api/diet-plans/${planId}/attach-calendar`, {
      method: 'POST',
      body: JSON.stringify({
        start_date: start_date || undefined,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
      }),
    }),

  detachDietCalendar: (planId: string) =>
    request<DietPlanActionResponse>(`/api/diet-plans/${planId}/detach-calendar`, {
      method: 'POST',
    }),

  toggleDietGrocery: (planId: string, itemId: string) =>
    request<DietPlan>(`/api/diet-plans/${planId}/grocery/${itemId}/toggle`, {
      method: 'PATCH',
    }),

  deleteDietPlan: (planId: string, removeCalendarEvents = true) =>
    request<{ status: string; id: string }>(
      `/api/diet-plans/${planId}?remove_calendar_events=${removeCalendarEvents ? 'true' : 'false'}`,
      { method: 'DELETE' },
    ),

  matchWorkoutFromDiet: (dietPlanId: string) =>
    request<WorkoutPlanActionResponse>(`/api/diet-plans/${dietPlanId}/match-workout`, {
      method: 'POST',
    }),

  // Agentic Gym Workouts (Splits, Live Gym Mode, Coach Swaps, Vision & Diet Sync)
  listWorkoutPlans: () => request<{ plans: WorkoutPlan[] }>('/api/workout-plans'),

  createWorkoutPlan: (payload: {
    prompt: string
    days_count?: number
    preferred_time?: string
    start_date?: string
    attach_to_calendar?: boolean
    linked_diet_plan_id?: string
  }) =>
    request<WorkoutPlanActionResponse>('/api/workout-plans', {
      method: 'POST',
      body: JSON.stringify({
        prompt: payload.prompt,
        days_count: payload.days_count,
        preferred_time: payload.preferred_time || '18:30',
        start_date: payload.start_date || undefined,
        attach_to_calendar: payload.attach_to_calendar ?? true,
        linked_diet_plan_id: payload.linked_diet_plan_id || undefined,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
        lang: getStoredLang(),
      }),
    }),

  attachWorkoutCalendar: (planId: string, opts?: { start_date?: string; preferred_time?: string }) =>
    request<WorkoutPlanActionResponse>(`/api/workout-plans/${planId}/attach-calendar`, {
      method: 'POST',
      body: JSON.stringify({
        start_date: opts?.start_date || undefined,
        preferred_time: opts?.preferred_time || undefined,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
      }),
    }),

  detachWorkoutCalendar: (planId: string) =>
    request<WorkoutPlanActionResponse>(`/api/workout-plans/${planId}/detach-calendar`, {
      method: 'POST',
    }),

  logWorkoutSet: (
    planId: string,
    payload: {
      day_number: number
      exercise_id: string
      set_number: number
      weight_kg?: number | null
      reps?: number | null
      completed: boolean
    },
  ) =>
    request<WorkoutPlan>(`/api/workout-plans/${planId}/log-set`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  coachAdjustWorkout: (
    planId: string,
    payload: { day_number: number; instruction: string; exercise_id?: string },
  ) =>
    request<CoachAdjustWorkoutResponse>(`/api/workout-plans/${planId}/coach`, {
      method: 'POST',
      body: JSON.stringify({ ...payload, lang: getStoredLang() }),
    }),

  matchDietFromWorkout: (workoutPlanId: string) =>
    request<DietPlanActionResponse>(`/api/workout-plans/${workoutPlanId}/match-diet`, {
      method: 'POST',
    }),

  snapGymEquipment: async (
    file: File,
    opts?: { mode?: 'explain' | 'build_workout'; instruction?: string; attach_to_calendar?: boolean },
  ): Promise<SnapEquipmentResponse> => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('mode', opts?.mode || 'explain')
    fd.append('instruction', opts?.instruction || '')
    fd.append('attach_to_calendar', String(opts?.attach_to_calendar ?? true))
    fd.append('lang', getStoredLang())
    fd.append(
      'timezone_name',
      Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
    )
    return request<SnapEquipmentResponse>('/api/workout-plans/snap-equipment', {
      method: 'POST',
      body: fd,
    })
  },

  deleteWorkoutPlan: (planId: string, removeCalendarEvents = true) =>
    request<{ status: string; id: string }>(
      `/api/workout-plans/${planId}?remove_calendar_events=${removeCalendarEvents ? 'true' : 'false'}`,
      { method: 'DELETE' },
    ),

  // Agentic Cinema / Personalized Movie Concierge
  getMovies: () => request<MoviesSnapshot>('/api/movies'),

  searchMovies: (q: string) =>
    request<{ results: MovieSearchResult[] }>(`/api/movies/search?q=${encodeURIComponent(q)}`),

  suggestMovies: (payload: {
    prompt?: string
    media_type?: 'any' | 'movie' | 'series'
    count?: number
  }) =>
    request<SuggestMoviesResponse>('/api/movies/suggest', {
      method: 'POST',
      body: JSON.stringify({
        prompt: payload.prompt || '',
        media_type: payload.media_type || 'any',
        count: payload.count ?? 5,
        lang: getStoredLang(),
      }),
    }),

  addFavoriteMovie: (payload: {
    title: string
    imdb_id?: string | null
    media_type?: 'movie' | 'series'
    year?: number | null
    poster_url?: string | null
    status?: 'suggested' | 'watchlist' | 'watched' | 'dismissed'
    reaction?: 'none' | 'loved' | 'liked' | 'disliked'
    user_note?: string
  }) =>
    request<MoviesSnapshot>('/api/movies/favorites', {
      method: 'POST',
      body: JSON.stringify({ ...payload, lang: getStoredLang() }),
    }),

  updateMovie: (
    movieId: string,
    payload: {
      status?: 'suggested' | 'watchlist' | 'watched' | 'dismissed'
      reaction?: 'none' | 'loved' | 'liked' | 'disliked'
      user_note?: string
    },
  ) =>
    request<MoviesSnapshot>(`/api/movies/${movieId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  scheduleMovieNight: (movieId: string, opts?: { date_iso?: string; time_local?: string }) =>
    request<ScheduleMovieNightResponse>(`/api/movies/${movieId}/schedule`, {
      method: 'POST',
      body: JSON.stringify({
        date_iso: opts?.date_iso || null,
        time_local: opts?.time_local || '21:00',
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
        lang: getStoredLang(),
      }),
    }),

  updateMovieProfile: (payload: {
    favorite_genres?: string[]
    disliked_genres?: string[]
    favorite_directors?: string[]
    preferred_languages?: string[]
    taste_notes?: string
  }) =>
    request<MovieTasteProfile>('/api/movies/profile', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  deleteMovie: (movieId: string) =>
    request<{ status: string; id: string }>(`/api/movies/${movieId}`, {
      method: 'DELETE',
    }),

  // Agentic Hydration / Drink Water Coach
  getHydration: () => request<HydrationSnapshot>('/api/hydration'),

  createHydrationPlan: (payload: {
    prompt?: string
    weight_kg?: number | null
    height_cm?: number | null
    age?: number | null
    activity_level?: string | null
    health_conditions?: string | null
    wake_time?: string | null
    sleep_time?: string | null
    schedule_span?: 'month' | 'year'
    attach_to_calendar?: boolean
  }) =>
    request<HydrationActionResponse>('/api/hydration/plan', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
        lang: getStoredLang(),
      }),
    }),

  extendHydration: (mode: 'month' | 'year', attach_to_calendar = true) =>
    request<HydrationActionResponse>('/api/hydration/extend', {
      method: 'POST',
      body: JSON.stringify({ mode, attach_to_calendar, lang: getStoredLang() }),
    }),

  logWater: (payload: { slot_id?: string | null; add_ml?: number | null; date_iso?: string | null }) =>
    request<HydrationSnapshot>('/api/hydration/log', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  hydrationAgentCommand: (instruction: string) =>
    request<HydrationActionResponse>('/api/hydration/agent', {
      method: 'POST',
      body: JSON.stringify({ instruction, lang: getStoredLang() }),
    }),

  toggleHydrationReminders: (enabled: boolean) =>
    request<HydrationSnapshot>(`/api/hydration/reminders?enabled=${enabled ? 'true' : 'false'}`, {
      method: 'PATCH',
    }),

  syncHydrationCalendar: () =>
    request<HydrationActionResponse>('/api/hydration/sync-calendar', {
      method: 'POST',
    }),

  deleteHydrationPlan: () =>
    request<{ status: string }>('/api/hydration/plan', { method: 'DELETE' }),

  // Growth & Viral: "Try to Crack My AI Lock" Game
  createPublicLock: (payload: {
    creator_name: string
    title: string
    teaser?: string
    secret_prompt: string
  }) =>
    request<CreatePublicLockResponse>('/api/public/locks', {
      method: 'POST',
      body: JSON.stringify({ ...payload, lang: getStoredLang() }),
    }),

  getPublicLock: (slug: string) =>
    request<PublicLockInfoResponse>(`/api/public/locks/${encodeURIComponent(slug)}`),

  attemptPublicLock: (
    slug: string,
    payload: { challenge_id: string; attempt: string; player_name?: string },
  ) =>
    request<PublicLockAttemptResponse>(`/api/public/locks/${encodeURIComponent(slug)}/attempt`, {
      method: 'POST',
      body: JSON.stringify({ ...payload, lang: getStoredLang() }),
    }),

  eventsUrl: () => {
    const base = `${API_BASE}/api/events`
    const token = getSessionToken()
    return token ? `${base}?token=${encodeURIComponent(token)}` : base
  },
}
