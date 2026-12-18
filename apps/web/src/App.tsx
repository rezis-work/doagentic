import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowUpRight,
  BellRing,
  Brain,
  CalendarDays,
  CheckCircle2,
  Dumbbell,
  Film,
  Flame,
  HardDrive,
  Loader2,
  LogOut,
  Radar,
  RotateCcw,
  Sparkles,
  StickyNote,
  X,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import {
  api,
  getSessionToken,
  setSessionToken,
  UnauthorizedError,
  type ActivityEvent,
  type AttachmentMeta,
  type AutonomyLevel,
  type BriefingPrefs,
  type CalendarEvent,
  type CalendarPrefs,
  type DietPlan,
  type Goal,
  type MemoryItem,
  type MorningBriefing,
  type QuickNote,
  type SnapResultResponse,
  type TokenWallet,
  type UserDecision,
  type UserProfile,
  type WatcherItem,
  type WorkoutPlan,
} from './api/client'
import { AgentGate } from './components/AgentGate'
import { AdminDashboard } from './components/AdminDashboard'
import { AgentIdentityMenu } from './components/AgentIdentityMenu'
import { BodyStudio } from './components/BodyStudio'
import { BriefingCard } from './components/BriefingCard'
import { CalendarWorkspace } from './components/CalendarWorkspace'
import { InstallPwaBanner } from './components/InstallPwaBanner'
import { IntentBar } from './components/IntentBar'
import { MemoryDrawer } from './components/MemoryDrawer'
import { MissionWorkspace } from './components/MissionWorkspace'
import { MoviesWorkspace } from './components/MoviesWorkspace'
import { NotesWorkspace } from './components/NotesWorkspace'
import { OutcomeDossier } from './components/OutcomeDossier'
import { ProactiveHub } from './components/ProactiveHub'
import { PublicLockGame } from './components/PublicLockGame'
import { PublicShareView } from './components/PublicShareView'
import { PulseRail } from './components/PulseRail'
import { TokenFuelDrawer } from './components/TokenFuelDrawer'
import { VoiceRecorderButton } from './components/VoiceRecorderButton'
import { MorphingCard } from './components/cards/MorphingCard'
import { LanguageToggle, useI18n } from './i18n/LanguageContext'

export function App() {
  // Executive Admin Portal (/admin) & zero-login public routes (/s/:slug, /lock/:slug)
  const pathname = typeof window !== 'undefined' ? window.location.pathname : '/'
  if (pathname === '/admin' || pathname.startsWith('/admin/')) {
    return <AdminDashboard />
  }
  const shareMatch = pathname.match(/^\/s\/([a-zA-Z0-9_-]+)\/?$/)
  if (shareMatch) {
    return <PublicShareView slug={shareMatch[1]} />
  }
  const lockMatch = pathname.match(/^\/lock\/([a-zA-Z0-9_-]+)\/?$/)
  if (lockMatch) {
    return <PublicLockGame slug={lockMatch[1]} />
  }

  return <AuthenticatedApp />
}

function AuthenticatedApp() {
  const { t } = useI18n()
  const [user, setUser] = useState<UserProfile | null>(null)
  const [authChecking, setAuthChecking] = useState(true)
  const [greeting, setGreeting] = useState<string | null>(null)
  const [liveReminderToast, setLiveReminderToast] = useState<{ title: string; body: string } | null>(null)

  const [goals, setGoals] = useState<Goal[]>([])
  const [activities, setActivities] = useState<ActivityEvent[]>([])
  const [memories, setMemories] = useState<MemoryItem[]>([])
  const [wallet, setWallet] = useState<TokenWallet | null>(null)
  const [calendarEvents, setCalendarEvents] = useState<CalendarEvent[]>([])
  const [calendarPrefs, setCalendarPrefs] = useState<CalendarPrefs | null>(null)
  const [notes, setNotes] = useState<QuickNote[]>([])
  const [dietPlans, setDietPlans] = useState<DietPlan[]>([])
  const [workoutPlans, setWorkoutPlans] = useState<WorkoutPlan[]>([])
  const [briefing, setBriefing] = useState<MorningBriefing | null>(null)
  const [briefingPrefs, setBriefingPrefs] = useState<BriefingPrefs | null>(null)
  const [watchers, setWatchers] = useState<WatcherItem[]>([])
  const [storageMode, setStorageMode] = useState<'tigris' | 'local'>('local')
  const [connected, setConnected] = useState(false)
  const [loading, setLoading] = useState(true)
  const [stageError, setStageError] = useState<string | null>(null)
  const [busyGoalIds, setBusyGoalIds] = useState<Record<string, boolean>>({})
  const [memoryOpen, setMemoryOpen] = useState(false)
  const [fuelOpen, setFuelOpen] = useState(false)
  const [radarOpen, setRadarOpen] = useState(false)
  const [dietOpen, setDietOpen] = useState(false)
  const [moviesOpen, setMoviesOpen] = useState(false)
  const [radarTab, setRadarTab] = useState<'watchers' | 'briefing' | 'bridges'>('watchers')
  const [notesOpen, setNotesOpen] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get('view') === 'notes'
    } catch {
      return false
    }
  })
  const [calendarOpen, setCalendarOpen] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get('view') === 'calendar'
    } catch {
      return false
    }
  })
  const [mobileTab, setMobileTab] = useState<'stage' | 'calendar' | 'handled'>(() => {
    try {
      return new URLSearchParams(window.location.search).get('view') === 'calendar'
        ? 'calendar'
        : 'stage'
    } catch {
      return 'stage'
    }
  })
  const [activeDossierId, setActiveDossierId] = useState<string | null>(null)
  const [recentHandledBanner, setRecentHandledBanner] = useState<Goal | null>(null)
  const prevStatusRef = useRef<Record<string, Goal['status']>>({})

  // Verify existing agent session on initial load
  useEffect(() => {
    const token = getSessionToken()
    if (!token) {
      setAuthChecking(false)
      return
    }
    api
      .me()
      .then((profile) => setUser(profile))
      .catch(() => {
        setSessionToken(null)
        setUser(null)
      })
      .finally(() => setAuthChecking(false))
  }, [])

  const resetWorkspaceState = useCallback(() => {
    setGoals([])
    setActivities([])
    setMemories([])
    setWallet(null)
    setCalendarEvents([])
    setCalendarPrefs(null)
    setNotes([])
    setDietPlans([])
    setWorkoutPlans([])
    setBriefing(null)
    setBriefingPrefs(null)
    setWatchers([])
    setStageError(null)
    setConnected(false)
    setActiveDossierId(null)
    setCalendarOpen(false)
    setNotesOpen(false)
    setRadarOpen(false)
    setDietOpen(false)
    setRecentHandledBanner(null)
    setBusyGoalIds({})
    prevStatusRef.current = {}
  }, [])

  const handleLock = useCallback(async () => {
    try {
      await api.lock()
    } catch {
      // ignore
    }
    setSessionToken(null)
    setUser(null)
    resetWorkspaceState()
  }, [resetWorkspaceState])

  const upsertGoal = useCallback((incoming: Goal) => {
    const prevStatus = prevStatusRef.current[incoming.id]
    prevStatusRef.current[incoming.id] = incoming.status

    if (
      prevStatus &&
      prevStatus !== 'handled' &&
      incoming.status === 'handled' &&
      incoming.artifact &&
      incoming.artifact.outcome_title !== 'Dropped'
    ) {
      setRecentHandledBanner(incoming)
    }

    setGoals((prev) => {
      const idx = prev.findIndex((g) => g.id === incoming.id)
      if (idx === -1) return [incoming, ...prev]
      const next = [...prev]
      next[idx] = incoming
      return next
    })
    setBusyGoalIds((prev) => {
      if (!prev[incoming.id]) return prev
      const copy = { ...prev }
      delete copy[incoming.id]
      return copy
    })
  }, [])

  const loadSnapshot = useCallback(async () => {
    setLoading(true)
    setStageError(null)
    try {
      const snap = await api.getStage()
      setGoals(snap.goals)
      snap.goals.forEach((g) => {
        prevStatusRef.current[g.id] = g.status
      })
      setActivities(snap.activities)
      setMemories(snap.memories)
      setWallet(snap.wallet)
      setCalendarEvents(snap.calendar_events || [])
      setCalendarPrefs(snap.calendar_prefs || null)
      setNotes(snap.notes || [])
      setDietPlans(snap.diet_plans || [])
      setWorkoutPlans(snap.workout_plans || [])
      setBriefing(snap.briefing || null)
      setBriefingPrefs(snap.briefing_prefs || null)
      setWatchers(snap.watchers || [])
      setStorageMode(snap.storage_mode)
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        setSessionToken(null)
        setUser(null)
        resetWorkspaceState()
      } else {
        console.error('Failed to load stage snapshot', err)
        setStageError(err instanceof Error ? err.message : 'Failed to load stage')
      }
    } finally {
      setLoading(false)
    }
  }, [resetWorkspaceState])

  // Subscribe to per-user SSE stream only when unlocked
  useEffect(() => {
    if (!user) return

    void loadSnapshot()

    const es = new EventSource(api.eventsUrl())
    es.addEventListener('connected', () => setConnected(true))
    es.onerror = () => setConnected(false)

    es.addEventListener('goal.updated', (e) => {
      try {
        const goal = JSON.parse((e as MessageEvent).data) as Goal
        upsertGoal(goal)
      } catch {
        // ignore
      }
    })

    es.addEventListener('goal.deleted', (e) => {
      try {
        const { id } = JSON.parse((e as MessageEvent).data) as { id: string }
        setGoals((prev) => prev.filter((g) => g.id !== id))
        setActiveDossierId((cur) => (cur === id ? null : cur))
      } catch {
        // ignore
      }
    })

    es.addEventListener('agent.step', (e) => {
      try {
        const act = JSON.parse((e as MessageEvent).data) as ActivityEvent
        setActivities((prev) => [act, ...prev.filter((a) => a.id !== act.id)].slice(0, 40))
      } catch {
        // ignore
      }
    })

    es.addEventListener('memory.learned', (e) => {
      try {
        const mem = JSON.parse((e as MessageEvent).data) as MemoryItem
        setMemories((prev) => [mem, ...prev.filter((m) => m.id !== mem.id)])
      } catch {
        // ignore
      }
    })

    es.addEventListener('memory.deleted', (e) => {
      try {
        const { id } = JSON.parse((e as MessageEvent).data) as { id: string }
        setMemories((prev) => prev.filter((m) => m.id !== id))
      } catch {
        // ignore
      }
    })

    es.addEventListener('tokens.updated', (e) => {
      try {
        const nextWallet = JSON.parse((e as MessageEvent).data) as TokenWallet
        setWallet(nextWallet)
      } catch {
        // ignore
      }
    })

    es.addEventListener('calendar.updated', (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data) as {
          events?: CalendarEvent[]
          prefs?: CalendarPrefs
        }
        if (data.events) setCalendarEvents(data.events)
        if (data.prefs) setCalendarPrefs(data.prefs)
      } catch {
        // ignore
      }
    })

    es.addEventListener('notes.updated', (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data) as { notes?: QuickNote[] }
        if (data.notes) setNotes(data.notes)
      } catch {
        // ignore
      }
    })

    es.addEventListener('diet.updated', (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data) as { plans?: DietPlan[] }
        if (data.plans) setDietPlans(data.plans)
      } catch {
        // ignore
      }
    })

    es.addEventListener('workout.updated', (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data) as { plans?: WorkoutPlan[] }
        if (data.plans) setWorkoutPlans(data.plans)
      } catch {
        // ignore
      }
    })

    es.addEventListener('briefing.updated', (e) => {
      try {
        const nextBrief = JSON.parse((e as MessageEvent).data) as MorningBriefing
        setBriefing(nextBrief)
      } catch {
        // ignore
      }
    })

    es.addEventListener('watchers.updated', (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data) as { watchers?: WatcherItem[] }
        if (data.watchers) setWatchers(data.watchers)
      } catch {
        // ignore
      }
    })

    es.addEventListener('calendar.reminder', (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data) as { title?: string; body?: string }
        if (data.title) {
          setLiveReminderToast({ title: data.title, body: data.body || '' })
          setTimeout(() => setLiveReminderToast(null), 9000)
        }
      } catch {
        // ignore
      }
    })

    // Handle return from Bank of Georgia (BOG) redirect checkout (?bog_return=...&order_id=...)
    const params = new URLSearchParams(window.location.search)
    const bogOrderId = params.get('order_id')
    if (params.get('bog_return') && bogOrderId) {
      api
        .verifyBogOrder(bogOrderId)
        .then((res) => {
          setWallet(res.wallet)
          setGreeting(res.agent_reply)
          setTimeout(() => setGreeting(null), 6000)
          void loadSnapshot()
        })
        .catch(() => {})
        .finally(() => {
          window.history.replaceState({}, '', window.location.pathname)
        })
    }

    return () => {
      es.close()
    }
  }, [user, loadSnapshot, upsertGoal])

  const activeMissions = useMemo(
    () =>
      goals.filter(
        (g) => Boolean(g.mission) && g.status !== 'handled' && g.status !== 'deferred',
      ),
    [goals],
  )
  const standaloneWorking = useMemo(
    () => goals.filter((g) => g.status === 'working' && !g.mission),
    [goals],
  )
  const standaloneNeedsCall = useMemo(
    () => goals.filter((g) => g.status === 'needs_call' && !g.mission),
    [goals],
  )
  const handledGoals = useMemo(() => goals.filter((g) => g.status === 'handled'), [goals])
  const deferredGoals = useMemo(() => goals.filter((g) => g.status === 'deferred'), [goals])
  const upcomingCalendarCount = useMemo(
    () =>
      calendarEvents.filter(
        (ev) => ev.status === 'scheduled' && new Date(ev.starts_at).getTime() >= Date.now() - 3600_000,
      ).length,
    [calendarEvents],
  )

  const selectedDossier = useMemo(
    () => goals.find((g) => g.id === activeDossierId && g.status === 'handled') || null,
    [goals, activeDossierId],
  )

  if (authChecking) {
    return (
      <div className="flex min-h-screen items-center justify-center text-xs text-zinc-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin text-amber-300" />
        {t('waking_agent')}
      </div>
    )
  }

  if (!user) {
    return (
      <AgentGate
        onAuthenticated={(profile, reply) => {
          setUser(profile)
          if (reply) {
            setGreeting(reply)
            setTimeout(() => setGreeting(null), 5000)
          }
        }}
      />
    )
  }

  const handleDropIntent = async (
    rawIntent: string,
    autonomy: AutonomyLevel,
    attachments: AttachmentMeta[],
  ) => {
    setActiveDossierId(null)
    setCalendarOpen(false)
    setNotesOpen(false)
    setRadarOpen(false)
    setDietOpen(false)
    setMobileTab('stage')
    const created = await api.createGoal(rawIntent, autonomy, attachments)
    upsertGoal(created)
  }

  const handleSnapResult = (res: SnapResultResponse) => {
    setGreeting(res.agent_reply)
    setTimeout(() => setGreeting(null), 6500)
    if (res.created_note) {
      setNotes((prev) => [res.created_note!, ...prev.filter((n) => n.id !== res.created_note!.id)])
    }
    if (res.created_event) {
      setCalendarEvents((prev) => [
        res.created_event!,
        ...prev.filter((e) => e.id !== res.created_event!.id),
      ])
    }
    if (res.created_goal) {
      upsertGoal(res.created_goal)
    }
    if (res.detected_kind === 'note') {
      setNotesOpen(true)
      setCalendarOpen(false)
      setRadarOpen(false)
      setActiveDossierId(null)
    } else if (res.detected_kind === 'calendar') {
      setCalendarOpen(true)
      setNotesOpen(false)
      setRadarOpen(false)
      setActiveDossierId(null)
    } else {
      setNotesOpen(false)
      setCalendarOpen(false)
      setRadarOpen(false)
      setActiveDossierId(null)
    }
  }

  const handleDecide = async (goalId: string, decision: UserDecision) => {
    setBusyGoalIds((prev) => ({ ...prev, [goalId]: true }))
    try {
      const updated = await api.decideGoal(goalId, decision)
      upsertGoal(updated)
    } catch (err) {
      console.error('Decision failed', err)
      setBusyGoalIds((prev) => {
        const copy = { ...prev }
        delete copy[goalId]
        return copy
      })
    }
  }

  const handleToggleMissionStep = async (goalId: string, stepId: string) => {
    const updated = await api.toggleMissionStep(goalId, stepId)
    upsertGoal(updated)
  }

  const handleRunMissionStep = async (goalId: string, stepId: string) => {
    setBusyGoalIds((prev) => ({ ...prev, [goalId]: true }))
    try {
      const updated = await api.runMissionStep(goalId, stepId)
      upsertGoal(updated)
    } finally {
      setBusyGoalIds((prev) => {
        const copy = { ...prev }
        delete copy[goalId]
        return copy
      })
    }
  }

  const handleCompleteMission = async (goalId: string) => {
    setBusyGoalIds((prev) => ({ ...prev, [goalId]: true }))
    try {
      const updated = await api.completeMission(goalId)
      upsertGoal(updated)
    } finally {
      setBusyGoalIds((prev) => {
        const copy = { ...prev }
        delete copy[goalId]
        return copy
      })
    }
  }

  const handleReopen = async (goalId: string) => {
    const updated = await api.reopenGoal(goalId)
    upsertGoal(updated)
  }

  const handleDeleteGoal = async (goalId: string) => {
    await api.deleteGoal(goalId)
    setGoals((prev) => prev.filter((g) => g.id !== goalId))
    setActiveDossierId((cur) => (cur === goalId ? null : cur))
  }

  const handleDeleteMemory = async (memoryId: string) => {
    await api.deleteMemory(memoryId)
    setMemories((prev) => prev.filter((m) => m.id !== memoryId))
  }

  const handleRequestRefuel = async () => {
    setActiveDossierId(null)
    const cardGoal = await api.proposeBilling()
    upsertGoal(cardGoal)
  }

  const formatFuel = (n: number) =>
    n >= 1_000_000
      ? `${(n / 1_000_000).toFixed(1)}M`
      : n >= 1_000
        ? `${(n / 1_000).toFixed(1)}k`
        : `${n}`

  const starterIntents = [
    { label: t('starter_1_label'), prompt: t('starter_1_prompt'), autonomy: 'prep' as AutonomyLevel },
    { label: t('starter_2_label'), prompt: t('starter_2_prompt'), autonomy: 'prep' as AutonomyLevel },
    { label: t('starter_3_label'), prompt: t('starter_3_prompt'), autonomy: 'prep' as AutonomyLevel },
  ]

  const hasStageActivity =
    activeMissions.length > 0 || standaloneWorking.length > 0 || standaloneNeedsCall.length > 0

  return (
    <div className="min-h-dvh w-full max-w-full overflow-x-clip px-3.5 pt-4 pb-28 sm:px-8 sm:pt-8 lg:pb-10">
      <div className="mx-auto w-full max-w-6xl">
        <InstallPwaBanner />
        {/* Top Horizon Bar */}
        <header className="flex flex-wrap items-center justify-between gap-2.5 pb-4 sm:gap-4 sm:pb-6">
          <div className="flex min-w-0 items-center gap-2.5 sm:gap-3.5">
            <button
              type="button"
              onClick={() => {
                setActiveDossierId(null)
                setCalendarOpen(false)
                setNotesOpen(false)
                setRadarOpen(false)
                setDietOpen(false)
                setMobileTab('stage')
              }}
              className="shrink-0 text-2xl tracking-tight text-[#F4F2EC] sm:text-3xl"
              style={{ fontFamily: 'var(--font-serif)' }}
            >
              do<span className="text-amber-300">.</span>
            </button>
            <span className="hidden h-4 w-[1px] bg-white/10 sm:inline-block" />
            <div className="flex min-w-0 items-center gap-1.5 text-xs text-zinc-400 sm:gap-2">
              <span className="relative flex h-2 w-2 shrink-0" title={connected ? `${user.agent_name} · ${t('live')}` : t('connecting')}>
                {connected && (
                  <span className="agent-pulse-ring absolute inline-flex h-full w-full rounded-full bg-emerald-400" />
                )}
                <span
                  className={`relative inline-flex h-2 w-2 rounded-full ${
                    connected ? 'bg-emerald-400' : 'bg-zinc-600'
                  }`}
                />
              </span>
              <span className="hidden truncate sm:inline">
                {connected ? `${user.agent_name} · ${t('live')}` : t('connecting')}
              </span>
              <span className="hidden shrink-0 items-center gap-1 rounded-full border border-white/[0.07] bg-white/[0.03] px-2 py-0.5 font-mono text-[10px] text-zinc-500 sm:inline-flex">
                <HardDrive className="h-2.5 w-2.5" />
                {storageMode === 'tigris' ? 'Tigris' : 'Local'}
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
            <LanguageToggle />

            {/* Unified Fit / Body Studio Toggle (Diet <-> Gym in one clean button!) */}
            <button
              type="button"
              onClick={() => {
                setActiveDossierId(null)
                setCalendarOpen(false)
                setNotesOpen(false)
                setRadarOpen(false)
                setMoviesOpen(false)
                setDietOpen((v) => !v)
                setMobileTab('stage')
              }}
              aria-label={t('fit')}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition sm:px-3 ${
                dietOpen
                  ? 'border-emerald-400/50 bg-emerald-400/18 text-emerald-100'
                  : 'border-white/[0.1] bg-white/[0.03] text-zinc-200 hover:border-emerald-400/35 hover:text-emerald-100'
              }`}
            >
              <Dumbbell className="h-3.5 w-3.5 shrink-0 text-emerald-300" />
              <span className="hidden sm:inline">{t('fit')}</span>
              {dietPlans.length + workoutPlans.length > 0 && (
                <span className="rounded-full bg-emerald-400/20 px-1.5 py-0.2 font-mono text-[10px] text-emerald-200">
                  {dietPlans.length + workoutPlans.length}
                </span>
              )}
            </button>

            {/* Cinema Concierge (Personalized Movies & Taste DNA) */}
            <button
              type="button"
              onClick={() => {
                setActiveDossierId(null)
                setCalendarOpen(false)
                setNotesOpen(false)
                setRadarOpen(false)
                setDietOpen(false)
                setMoviesOpen((v) => !v)
                setMobileTab('stage')
              }}
              aria-label={t('movies_nav')}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition sm:px-3 ${
                moviesOpen
                  ? 'border-rose-400/50 bg-rose-500/20 text-rose-100'
                  : 'border-white/[0.1] bg-white/[0.03] text-zinc-200 hover:border-rose-400/35 hover:text-rose-100'
              }`}
            >
              <Film className="h-3.5 w-3.5 shrink-0 text-rose-300" />
              <span className="hidden sm:inline">{t('movies_nav')}</span>
            </button>

            {/* Proactive Radar Hub (Watchers, Briefing, Bridges & Viral Lock) */}
            <button
              type="button"
              onClick={() => {
                setActiveDossierId(null)
                setCalendarOpen(false)
                setNotesOpen(false)
                setDietOpen(false)
                setMoviesOpen(false)
                setRadarTab('watchers')
                setRadarOpen((v) => !v)
                setMobileTab('stage')
              }}
              aria-label={t('radar')}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition sm:px-3 ${
                radarOpen
                  ? 'border-emerald-400/50 bg-emerald-400/18 text-emerald-100'
                  : 'border-white/[0.1] bg-white/[0.03] text-zinc-200 hover:border-emerald-400/35 hover:text-emerald-100'
              }`}
            >
              <Radar className="h-3.5 w-3.5 shrink-0 text-emerald-300" />
              <span className="hidden sm:inline">{t('radar')}</span>
              {watchers.filter((w) => w.status === 'active' || w.status === 'triggered').length > 0 && (
                <span className="rounded-full bg-emerald-400/20 px-1.5 py-0.2 font-mono text-[10px] text-emerald-200">
                  {watchers.filter((w) => w.status === 'active' || w.status === 'triggered').length}
                </span>
              )}
            </button>

            {/* Quick Notes Toggle (1 tap on both mobile and desktop) */}
            <button
              type="button"
              onClick={() => {
                setActiveDossierId(null)
                setCalendarOpen(false)
                setRadarOpen(false)
                setDietOpen(false)
                setMoviesOpen(false)
                const next = !notesOpen
                setNotesOpen(next)
                setMobileTab('stage')
              }}
              aria-label={t('notes')}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition sm:px-3 ${
                notesOpen
                  ? 'border-amber-300/50 bg-amber-300/18 text-amber-100'
                  : 'border-white/[0.1] bg-white/[0.03] text-zinc-200 hover:border-amber-300/35 hover:text-amber-100'
              }`}
            >
              <StickyNote className="h-3.5 w-3.5 shrink-0 text-amber-300" />
              <span className="hidden sm:inline">{t('notes')}</span>
              {notes.length > 0 && (
                <span className="rounded-full bg-amber-300/20 px-1.5 py-0.2 font-mono text-[10px] text-amber-200">
                  {notes.length}
                </span>
              )}
            </button>

            {/* Desktop/Tablet Agentic Calendar Toggle (mobile also has Calendar in bottom dock) */}
            <button
              type="button"
              onClick={() => {
                setActiveDossierId(null)
                setNotesOpen(false)
                setRadarOpen(false)
                setDietOpen(false)
                setMoviesOpen(false)
                const next = !calendarOpen
                setCalendarOpen(next)
                setMobileTab(next ? 'calendar' : 'stage')
              }}
              className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition sm:inline-flex sm:px-3 ${
                calendarOpen
                  ? 'border-amber-300/50 bg-amber-300/18 text-amber-100'
                  : 'border-white/[0.1] bg-white/[0.03] text-zinc-200 hover:border-amber-300/35 hover:text-amber-100'
              }`}
            >
              <CalendarDays className="h-3.5 w-3.5 shrink-0 text-amber-300" />
              <span>{t('calendar')}</span>
              {upcomingCalendarCount > 0 && (
                <span className="rounded-full bg-amber-300/20 px-1.5 py-0.2 font-mono text-[10px] text-amber-200">
                  {upcomingCalendarCount}
                </span>
              )}
            </button>

            {/* Live Token Fuel Pill (shown on desktop/tablet; mobile also has Fuel in bottom dock) */}
            {wallet && (
              <button
                type="button"
                onClick={() => setFuelOpen(true)}
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition sm:inline-flex sm:px-3 ${
                  wallet.tokens_remaining <= 0
                    ? 'border-rose-400/40 bg-rose-500/15 text-rose-200 hover:bg-rose-500/25'
                    : wallet.pct_used >= 80
                      ? 'border-amber-300/35 bg-amber-300/12 text-amber-100 hover:bg-amber-300/20'
                      : 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200 hover:bg-emerald-400/20'
                }`}
              >
                <Flame className="h-3.5 w-3.5" />
                <span className="font-mono text-[11px]">
                  {formatFuel(wallet.tokens_remaining)}
                </span>
                <span className="hidden text-zinc-500 sm:inline">/</span>
                <span className="hidden font-mono text-[10px] text-zinc-400 sm:inline">
                  {formatFuel(wallet.tokens_limit)}
                </span>
                <span className="hidden rounded-full bg-black/25 px-1.5 py-0.5 font-mono text-[9px] md:inline">
                  {wallet.active_model_label || wallet.plan_tier}
                </span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setMemoryOpen(true)}
              aria-label={t('memory')}
              className="inline-flex items-center gap-1.5 rounded-full border border-violet-400/25 bg-violet-400/10 px-2.5 py-1.5 text-xs font-medium text-violet-200 transition hover:bg-violet-400/20 sm:px-3"
            >
              <Brain className="h-3.5 w-3.5 shrink-0" />
              <span className="hidden sm:inline">{t('memory')}</span>
              {memories.length > 0 && (
                <span className="font-mono text-[11px] text-violet-300">{memories.length}</span>
              )}
            </button>

            <AgentIdentityMenu user={user} onLock={() => void handleLock()} />

            <button
              type="button"
              onClick={() => void handleLock()}
              title={t('logout_lock')}
              aria-label={t('log_out')}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-1.5 text-xs font-medium text-zinc-400 transition hover:border-rose-400/35 hover:bg-rose-500/10 hover:text-rose-200 sm:px-3"
            >
              <LogOut className="h-3.5 w-3.5 shrink-0" />
              <span className="hidden sm:inline">{t('log_out')}</span>
            </button>
          </div>
        </header>

        {/* Live Calendar Reminder Push Toast (when app is open) */}
        <AnimatePresence>
          {liveReminderToast && (
            <motion.div
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
              className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-emerald-400/40 bg-emerald-400/[0.12] px-3.5 py-3 text-xs text-emerald-100 shadow-lg sm:px-4"
            >
              <button
                type="button"
                onClick={() => {
                  setCalendarOpen(true)
                  setNotesOpen(false)
                  setMobileTab('calendar')
                  setActiveDossierId(null)
                  setLiveReminderToast(null)
                }}
                className="flex min-w-0 flex-1 items-start gap-2.5 text-left"
              >
                <BellRing className="mt-0.5 h-4 w-4 shrink-0 text-emerald-300" />
                <div className="min-w-0 flex-1">
                  <p className="break-words font-semibold text-white">{liveReminderToast.title}</p>
                  {liveReminderToast.body && (
                    <p className="mt-0.5 break-words text-[11px] text-emerald-100/85">
                      {liveReminderToast.body}
                    </p>
                  )}
                </div>
              </button>
              <button
                type="button"
                onClick={() => setLiveReminderToast(null)}
                className="shrink-0 text-emerald-200/80 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Warm Agent Handshake Welcome Toast */}
        <AnimatePresence>
          {greeting && (
            <motion.div
              initial={{ opacity: 0, y: -8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-amber-300/25 bg-amber-300/[0.06] px-3.5 py-2.5 text-xs text-amber-100 sm:px-4"
            >
              <span className="flex min-w-0 flex-1 items-start gap-2 break-words">
                <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" />
                <span className="min-w-0 break-words">{greeting}</span>
              </span>
              <button
                type="button"
                onClick={() => setGreeting(null)}
                className="shrink-0 text-zinc-400 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Zero-Form Intent Bar (with Voice + Snap-to-Agent Vision Camera) */}
        <IntentBar onDropIntent={handleDropIntent} onSnapResult={handleSnapResult} />

        {/* Fresh Outcome Ready Banner */}
        <AnimatePresence>
          {recentHandledBanner && activeDossierId !== recentHandledBanner.id && (
            <motion.div
              initial={{ opacity: 0, y: -8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-400/30 bg-emerald-400/[0.08] px-3.5 py-3 sm:px-4"
            >
              <div className="flex min-w-0 flex-1 items-start gap-2.5 text-xs text-emerald-100">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                <span className="min-w-0 break-words">
                  {t('outcome_ready')}{' '}
                  <strong>
                    {recentHandledBanner.artifact?.outcome_title || recentHandledBanner.title}
                  </strong>
                </span>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setActiveDossierId(recentHandledBanner.id)
                    setRecentHandledBanner(null)
                    setMobileTab('stage')
                  }}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300"
                >
                  <span>{t('open_full_dossier')}</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setRecentHandledBanner(null)}
                  className="text-xs text-zinc-400 hover:text-zinc-200"
                >
                  {t('dismiss')}
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Stage Sync Retry Banner (never silently show an empty stage if API hiccups) */}
        {stageError && (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-400/35 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-100 sm:px-4">
            <span className="min-w-0 flex-1 break-words">
              {t('stage_sync_error')} ({stageError})
            </span>
            <button
              type="button"
              onClick={() => void loadSnapshot()}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-rose-400/25 px-3 py-1 font-medium text-rose-100 transition hover:bg-rose-400/35"
            >
              <RotateCcw className="h-3 w-3" />
              <span>{t('retry_sync')}</span>
            </button>
          </div>
        )}

        {/* Main Living Stage Grid */}
        <main className="mt-5 grid grid-cols-1 gap-5 sm:mt-6 sm:gap-6 lg:mt-7 lg:grid-cols-[minmax(0,1fr)_330px]">
          <section className={`min-w-0 space-y-5 sm:space-y-6 ${mobileTab === 'handled' && !selectedDossier && !calendarOpen && !notesOpen && !radarOpen && !dietOpen && !moviesOpen ? 'hidden lg:block' : ''}`}>
            {moviesOpen ? (
              <MoviesWorkspace
                onClose={() => {
                  setMoviesOpen(false)
                  setMobileTab('stage')
                }}
              />
            ) : dietOpen ? (
              <BodyStudio
                dietPlans={dietPlans}
                workoutPlans={workoutPlans}
                onDietPlansChange={setDietPlans}
                onWorkoutPlansChange={setWorkoutPlans}
                onOpenCalendar={() => {
                  setDietOpen(false)
                  setCalendarOpen(true)
                  setMobileTab('calendar')
                }}
                onBack={() => {
                  setDietOpen(false)
                  setMobileTab('stage')
                }}
              />
            ) : radarOpen ? (
              <ProactiveHub
                user={user}
                briefing={briefing}
                briefingPrefs={briefingPrefs}
                watchers={watchers}
                initialTab={radarTab}
                onBriefingChange={setBriefing}
                onBriefingPrefsChange={setBriefingPrefs}
                onWatchersChange={setWatchers}
                onBack={() => {
                  setRadarOpen(false)
                  setMobileTab('stage')
                }}
              />
            ) : notesOpen ? (
              <NotesWorkspace
                notes={notes}
                onNotesChange={setNotes}
                onBack={() => {
                  setNotesOpen(false)
                  setMobileTab('stage')
                }}
                onSendToAgent={(intent) => {
                  void handleDropIntent(intent, 'prep', [])
                }}
              />
            ) : calendarOpen ? (
              <CalendarWorkspace
                events={calendarEvents}
                prefs={calendarPrefs}
                onBack={() => {
                  setCalendarOpen(false)
                  setMobileTab('stage')
                }}
                onSync={(nextEvents, nextPrefs) => {
                  setCalendarEvents(nextEvents)
                  setCalendarPrefs(nextPrefs)
                }}
              />
            ) : selectedDossier ? (
              <OutcomeDossier
                goal={selectedDossier}
                onBack={() => setActiveDossierId(null)}
                onFollowUp={(intent, autonomy) => void handleDropIntent(intent, autonomy, [])}
                onDelete={(id) => void handleDeleteGoal(id)}
              />
            ) : (
              <>
                {/* Proactive Morning Audio Briefing Card */}
                {!loading && (
                  <BriefingCard
                    briefing={briefing}
                    prefs={briefingPrefs}
                    onBriefingUpdated={setBriefing}
                    onOpenRadar={() => {
                      setRadarTab('briefing')
                      setRadarOpen(true)
                    }}
                  />
                )}

                {/* Live Agent Working Strip (for non-mission goals) */}
                <AnimatePresence>
                  {standaloneWorking.length > 0 && (
                    <motion.div
                      initial={{ opacity: 0, y: -8 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -8 }}
                      className="min-w-0 space-y-2.5"
                    >
                      <p className="font-mono text-[11px] uppercase tracking-widest text-emerald-300/80">
                        {t('agent_working')}
                      </p>
                      {standaloneWorking.map((goal) => (
                        <motion.div
                          key={goal.id}
                          initial={{ opacity: 0, y: 6 }}
                          animate={{ opacity: 1, y: 0 }}
                          exit={{ opacity: 0, y: -6 }}
                          className="relative w-full min-w-0 overflow-hidden rounded-xl border border-emerald-400/25 bg-emerald-400/[0.04]"
                        >
                          {/* Subtle animated top shimmer bar */}
                          <div className="h-[2px] w-full overflow-hidden bg-emerald-400/10">
                            <div className="agent-working-bar h-full w-1/3 rounded-full bg-gradient-to-r from-transparent via-emerald-400 to-transparent" />
                          </div>

                          <div className="flex flex-col gap-2 px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:px-4">
                            <div className="flex min-w-0 flex-1 items-start gap-2.5 sm:items-center sm:gap-3">
                              <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-emerald-400 sm:mt-0" />
                              <div className="min-w-0 flex-1">
                                <p className="line-clamp-2 break-words text-sm font-medium text-[#F4F2EC] sm:truncate">
                                  {goal.title}
                                </p>
                                <p className="mt-0.5 line-clamp-2 break-words font-mono text-[11px] leading-snug text-emerald-200/80">
                                  {goal.current_step || t('preparing_surface')}
                                </p>
                              </div>
                            </div>

                            <div className="flex shrink-0 items-center justify-end gap-1.5 border-t border-emerald-400/10 pt-2 sm:border-0 sm:pt-0 sm:gap-2">
                              <span className="rounded-full border border-emerald-400/20 bg-emerald-400/10 px-2.5 py-0.5 font-mono text-[10px] uppercase text-emerald-200">
                                {goal.autonomy}
                              </span>
                              <button
                                type="button"
                                onClick={() => void handleReopen(goal.id)}
                                title={t('restart_goal')}
                                className="rounded-md p-1.5 text-zinc-400 transition hover:bg-white/10 hover:text-amber-200 sm:p-1"
                              >
                                <RotateCcw className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleDeleteGoal(goal.id)}
                                title={t('cancel_remove')}
                                className="rounded-md p-1.5 text-zinc-400 transition hover:bg-rose-500/10 hover:text-rose-300 sm:p-1"
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>
                        </motion.div>
                      ))}
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* Active Living Missions (Center Stage!) */}
                <AnimatePresence>
                  {activeMissions.length > 0 && (
                    <div className="min-w-0 space-y-4">
                      {activeMissions.map((goal) => (
                        <MissionWorkspace
                          key={goal.id}
                          goal={goal}
                          busy={Boolean(busyGoalIds[goal.id])}
                          onDecide={handleDecide}
                          onToggleStep={(gid, sid) => void handleToggleMissionStep(gid, sid)}
                          onRunStep={(gid, sid) => void handleRunMissionStep(gid, sid)}
                          onCompleteMission={(gid) => void handleCompleteMission(gid)}
                        />
                      ))}
                    </div>
                  )}
                </AnimatePresence>

                {/* Center Stage: Needs Your Call (Standalone Decision Deck) */}
                <div className="min-w-0">
                  {(standaloneNeedsCall.length > 0 || !hasStageActivity) && (
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                      <p className="font-mono text-[11px] uppercase tracking-widest text-amber-200/80">
                        {t('needs_your_call')}
                      </p>
                      {standaloneNeedsCall.length > 0 && (
                        <span className="text-xs text-zinc-500">{t('tap_to_resolve')}</span>
                      )}
                    </div>
                  )}

                  {loading ? (
                    <div className="flex items-center justify-center rounded-2xl border border-white/[0.07] bg-[#12141A] py-16 text-xs text-zinc-500">
                      <Loader2 className="mr-2 h-4 w-4 animate-spin text-amber-300" />
                      {t('loading_stage')}
                    </div>
                  ) : standaloneNeedsCall.length > 0 ? (
                    <div className="min-w-0 space-y-4">
                      <AnimatePresence>
                        {standaloneNeedsCall.map((goal) => (
                          <MorphingCard
                            key={goal.id}
                            goal={goal}
                            busy={Boolean(busyGoalIds[goal.id])}
                            onDecide={handleDecide}
                            onPaymentCompleted={(nextWallet, reply) => {
                              setWallet(nextWallet)
                              setGreeting(reply)
                              setTimeout(() => setGreeting(null), 6000)
                            }}
                          />
                        ))}
                      </AnimatePresence>
                    </div>
                  ) : !hasStageActivity ? (
                    <div className="rounded-2xl border border-dashed border-white/[0.09] bg-[#101218]/60 p-5 text-center sm:p-8">
                      <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-amber-300/20 bg-amber-300/10 text-amber-200">
                        <Sparkles className="h-5 w-5" />
                      </div>
                      <h3
                        className="mt-4 text-2xl text-[#F4F2EC]"
                        style={{ fontFamily: 'var(--font-serif)' }}
                      >
                        {t('stage_clear_title')}, {user.display_name}.
                      </h3>
                      <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
                        {user.agent_name} {t('stage_clear_body')}
                      </p>

                      <div className="mt-6 grid gap-2.5 text-left sm:grid-cols-3">
                        {starterIntents.map((item) => (
                          <button
                            key={item.label}
                            type="button"
                            onClick={() => void handleDropIntent(item.prompt, item.autonomy, [])}
                            className="group min-w-0 rounded-xl border border-white/[0.07] bg-[#141720] p-3.5 transition hover:border-amber-300/35 hover:bg-amber-300/[0.04]"
                          >
                            <p className="font-mono text-[10px] uppercase tracking-wider text-amber-200/80">
                              {item.label}
                            </p>
                            <p className="mt-1.5 break-words text-xs leading-relaxed text-zinc-300 group-hover:text-white">
                              “{item.prompt}”
                            </p>
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              </>
            )}
          </section>

          {/* Right Rail: Quiet Handled Index, Live Pulse & Deferred */}
          <div className={`min-w-0 ${mobileTab !== 'handled' || Boolean(selectedDossier) || calendarOpen || notesOpen || radarOpen || dietOpen ? 'hidden lg:block' : 'block'}`}>
            <PulseRail
              key={mobileTab}
              initialTab="handled"
              handledGoals={handledGoals}
              deferredGoals={deferredGoals}
              activities={activities}
              selectedDossierId={activeDossierId}
              onOpenDossier={(id) => {
                setActiveDossierId(id)
                setCalendarOpen(false)
                setNotesOpen(false)
                setRadarOpen(false)
                setDietOpen(false)
                setRecentHandledBanner(null)
                setMobileTab('stage')
              }}
              onReopen={(id) => {
                void handleReopen(id)
                setCalendarOpen(false)
                setNotesOpen(false)
                setRadarOpen(false)
                setDietOpen(false)
                setMobileTab('stage')
              }}
              onDelete={(id) => void handleDeleteGoal(id)}
            />
          </div>
        </main>
      </div>

      {/* Mobile-Native Frosted Bottom Navigation Dock with Center Voice Orb */}
      <nav
        aria-label="Mobile navigation"
        className="pb-safe fixed right-0 bottom-0 left-0 z-30 border-t border-white/[0.08] bg-[#0B0C0F]/94 px-2 pt-2 backdrop-blur-xl lg:hidden"
      >
        <div className="mx-auto grid max-w-md grid-cols-5 items-center gap-1">
          <button
            type="button"
            onClick={() => {
              setMobileTab('stage')
              setCalendarOpen(false)
              setNotesOpen(false)
              setRadarOpen(false)
              setDietOpen(false)
              setActiveDossierId(null)
            }}
            className={`relative flex min-w-0 flex-col items-center gap-0.5 rounded-xl px-1 py-1.5 text-[10px] font-medium transition ${
              mobileTab === 'stage' && !selectedDossier && !calendarOpen && !notesOpen && !radarOpen && !dietOpen
                ? 'bg-amber-300/12 text-amber-200'
                : 'text-zinc-400'
            }`}
          >
            <div className="relative">
              <Sparkles className="h-4 w-4 shrink-0" />
              {standaloneWorking.length > 0 && (
                <span className="absolute -top-0.5 -right-1 h-2 w-2 rounded-full bg-emerald-400" />
              )}
            </div>
            <span className="max-w-full truncate">{t('stage')}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setActiveDossierId(null)
              setNotesOpen(false)
              setRadarOpen(false)
              setDietOpen(false)
              setCalendarOpen(true)
              setMobileTab('calendar')
            }}
            className={`relative flex min-w-0 flex-col items-center gap-0.5 rounded-xl px-1 py-1.5 text-[10px] font-medium transition ${
              calendarOpen || mobileTab === 'calendar'
                ? 'bg-amber-300/12 text-amber-200'
                : 'text-zinc-400'
            }`}
          >
            <div className="relative">
              <CalendarDays className="h-4 w-4 shrink-0" />
              {upcomingCalendarCount > 0 && (
                <span className="absolute -top-1.5 -right-2.5 flex h-3.5 min-w-[14px] items-center justify-center rounded-full bg-amber-300 px-1 font-mono text-[8px] font-bold text-[#0B0C0F]">
                  {upcomingCalendarCount}
                </span>
              )}
            </div>
            <span className="max-w-full truncate">{t('calendar')}</span>
          </button>

          {/* Center Floating Voice Delegation Orb */}
          <div className="flex min-w-0 flex-col items-center justify-center">
            <VoiceRecorderButton
              variant="fab"
              onTranscript={async (spoken) => {
                setMobileTab('stage')
                setCalendarOpen(false)
                setNotesOpen(false)
                setMoviesOpen(false)
                setActiveDossierId(null)
                await handleDropIntent(spoken, 'prep', [])
              }}
              onError={(msg) => {
                setGreeting(msg)
                setTimeout(() => setGreeting(null), 5000)
              }}
            />
          </div>

          <button
            type="button"
            onClick={() => {
              setActiveDossierId(null)
              setCalendarOpen(false)
              setNotesOpen(false)
              setRadarOpen(false)
              setDietOpen(false)
              setMoviesOpen(false)
              setMobileTab('handled')
            }}
            className={`relative flex min-w-0 flex-col items-center gap-0.5 rounded-xl px-1 py-1.5 text-[10px] font-medium transition ${
              mobileTab === 'handled' && !calendarOpen && !notesOpen && !radarOpen && !dietOpen && !moviesOpen
                ? 'bg-emerald-400/12 text-emerald-200'
                : 'text-zinc-400'
            }`}
          >
            <div className="relative">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              {handledGoals.length > 0 && (
                <span className="absolute -top-1.5 -right-2.5 flex h-3.5 min-w-[14px] items-center justify-center rounded-full bg-emerald-400 px-1 font-mono text-[8px] font-bold text-[#0B0C0F]">
                  {handledGoals.length}
                </span>
              )}
            </div>
            <span className="max-w-full truncate">{t('handled_short')}</span>
          </button>

          <button
            type="button"
            onClick={() => setFuelOpen(true)}
            className="flex min-w-0 flex-col items-center gap-0.5 rounded-xl px-1 py-1.5 text-[10px] font-medium text-zinc-400 transition active:bg-white/10"
          >
            <Flame className="h-4 w-4 shrink-0 text-amber-300" />
            <span className="max-w-full truncate">
              {wallet ? formatFuel(wallet.tokens_remaining) : t('fuel')}
            </span>
          </button>
        </div>
      </nav>

      <MemoryDrawer
        open={memoryOpen}
        memories={memories}
        onClose={() => setMemoryOpen(false)}
        onDelete={(id) => void handleDeleteMemory(id)}
      />

      <TokenFuelDrawer
        open={fuelOpen}
        wallet={wallet}
        onClose={() => setFuelOpen(false)}
        onRequestRefuel={() => void handleRequestRefuel()}
        onWalletUpdated={(nextWallet) => setWallet(nextWallet)}
      />
    </div>
  )
}
