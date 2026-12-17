import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  ArrowUpRight,
  Brain,
  CheckCircle2,
  Flame,
  HardDrive,
  Loader2,
  LogOut,
  RotateCcw,
  Sparkles,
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
  type Goal,
  type MemoryItem,
  type TokenWallet,
  type UserDecision,
  type UserProfile,
} from './api/client'
import { AgentGate } from './components/AgentGate'
import { AgentIdentityMenu } from './components/AgentIdentityMenu'
import { InstallPwaBanner } from './components/InstallPwaBanner'
import { IntentBar } from './components/IntentBar'
import { MemoryDrawer } from './components/MemoryDrawer'
import { MissionWorkspace } from './components/MissionWorkspace'
import { OutcomeDossier } from './components/OutcomeDossier'
import { PulseRail } from './components/PulseRail'
import { TokenFuelDrawer } from './components/TokenFuelDrawer'
import { MorphingCard } from './components/cards/MorphingCard'

const STARTER_INTENTS = [
  {
    label: 'Research & Buy Link',
    prompt: 'Find a thoughtful birthday gift for my dad who loves espresso, under $100',
    autonomy: 'prep' as AutonomyLevel,
  },
  {
    label: 'Draft & Open in Mail',
    prompt:
      'Politely decline Friday afternoon product sync with Alex and suggest Tuesday morning instead',
    autonomy: 'prep' as AutonomyLevel,
  },
  {
    label: 'Living Mission (Multi-Step)',
    prompt:
      'Plan a 3-day weekend escape to Lisbon for two focused on food, walkability, and viewpoints',
    autonomy: 'prep' as AutonomyLevel,
  },
]

export function App() {
  const [user, setUser] = useState<UserProfile | null>(null)
  const [authChecking, setAuthChecking] = useState(true)
  const [greeting, setGreeting] = useState<string | null>(null)

  const [goals, setGoals] = useState<Goal[]>([])
  const [activities, setActivities] = useState<ActivityEvent[]>([])
  const [memories, setMemories] = useState<MemoryItem[]>([])
  const [wallet, setWallet] = useState<TokenWallet | null>(null)
  const [storageMode, setStorageMode] = useState<'tigris' | 'local'>('local')
  const [connected, setConnected] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busyGoalIds, setBusyGoalIds] = useState<Record<string, boolean>>({})
  const [memoryOpen, setMemoryOpen] = useState(false)
  const [fuelOpen, setFuelOpen] = useState(false)
  const [mobileTab, setMobileTab] = useState<'stage' | 'handled' | 'pulse'>('stage')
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
    setConnected(false)
    setActiveDossierId(null)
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
    try {
      const snap = await api.getStage()
      setGoals(snap.goals)
      snap.goals.forEach((g) => {
        prevStatusRef.current[g.id] = g.status
      })
      setActivities(snap.activities)
      setMemories(snap.memories)
      setWallet(snap.wallet)
      setStorageMode(snap.storage_mode)
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        setSessionToken(null)
        setUser(null)
        resetWorkspaceState()
      } else {
        console.error('Failed to load stage snapshot', err)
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

  const selectedDossier = useMemo(
    () => goals.find((g) => g.id === activeDossierId && g.status === 'handled') || null,
    [goals, activeDossierId],
  )

  if (authChecking) {
    return (
      <div className="flex min-h-screen items-center justify-center text-xs text-zinc-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin text-amber-300" />
        Waking your agent...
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
    const created = await api.createGoal(rawIntent, autonomy, attachments)
    upsertGoal(created)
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

  const hasStageActivity =
    activeMissions.length > 0 || standaloneWorking.length > 0 || standaloneNeedsCall.length > 0

  return (
    <div className="min-h-dvh px-4 pt-5 pb-24 sm:px-8 sm:pt-8 lg:pb-10">
      <div className="mx-auto max-w-6xl">
        <InstallPwaBanner />
        {/* Top Horizon Bar */}
        <header className="flex flex-wrap items-center justify-between gap-4 pb-6">
          <div className="flex items-center gap-3.5">
            <button
              type="button"
              onClick={() => setActiveDossierId(null)}
              className="text-3xl tracking-tight text-[#F4F2EC]"
              style={{ fontFamily: 'var(--font-serif)' }}
            >
              do<span className="text-amber-300">.</span>
            </button>
            <span className="hidden h-4 w-[1px] bg-white/10 sm:inline-block" />
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <span className="relative flex h-2 w-2">
                {connected && (
                  <span className="agent-pulse-ring absolute inline-flex h-full w-full rounded-full bg-emerald-400" />
                )}
                <span
                  className={`relative inline-flex h-2 w-2 rounded-full ${
                    connected ? 'bg-emerald-400' : 'bg-zinc-600'
                  }`}
                />
              </span>
              <span>{connected ? `${user.agent_name} Live` : 'Connecting...'}</span>
              <span className="hidden items-center gap-1 rounded-full border border-white/[0.07] bg-white/[0.03] px-2 py-0.5 font-mono text-[10px] text-zinc-500 sm:inline-flex">
                <HardDrive className="h-2.5 w-2.5" />
                {storageMode === 'tigris' ? 'Tigris' : 'Local'}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="hidden items-center gap-1.5 rounded-full border border-white/[0.07] bg-[#12141A] px-3 py-1 text-xs md:flex">
              {activeMissions.length > 0 && (
                <>
                  <span className="text-emerald-300">
                    {activeMissions.length} mission{activeMissions.length > 1 ? 's' : ''}
                  </span>
                  <span className="text-zinc-600">·</span>
                </>
              )}
              <span className="text-amber-200">{standaloneNeedsCall.length} your call</span>
              <span className="text-zinc-600">·</span>
              <span className="text-zinc-400">{handledGoals.length} handled</span>
            </div>

            {/* Live Token Fuel Pill */}
            {wallet && (
              <button
                type="button"
                onClick={() => setFuelOpen(true)}
                title="View live token tracker or refuel via Bank of Georgia"
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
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
                <span className="hidden rounded-full bg-black/25 px-1.5 py-0.5 font-mono text-[9px] uppercase md:inline">
                  {wallet.plan_tier}
                </span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setMemoryOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-full border border-violet-400/25 bg-violet-400/10 px-3 py-1.5 text-xs font-medium text-violet-200 transition hover:bg-violet-400/20"
            >
              <Brain className="h-3.5 w-3.5" />
              <span>Memory</span>
              {memories.length > 0 && (
                <span className="font-mono text-[11px] text-violet-300">{memories.length}</span>
              )}
            </button>

            <AgentIdentityMenu user={user} onLock={() => void handleLock()} />

            <button
              type="button"
              onClick={() => void handleLock()}
              title="Log out & lock your stage"
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-400 transition hover:border-rose-400/35 hover:bg-rose-500/10 hover:text-rose-200"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Log out</span>
            </button>
          </div>
        </header>

        {/* Warm Agent Handshake Welcome Toast */}
        <AnimatePresence>
          {greeting && (
            <motion.div
              initial={{ opacity: 0, y: -8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-amber-300/25 bg-amber-300/[0.06] px-4 py-2.5 text-xs text-amber-100"
            >
              <span className="flex items-center gap-2">
                <Sparkles className="h-3.5 w-3.5 text-amber-300" />
                {greeting}
              </span>
              <button
                type="button"
                onClick={() => setGreeting(null)}
                className="text-zinc-400 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Zero-Form Intent Bar */}
        <IntentBar onDropIntent={handleDropIntent} />

        {/* Fresh Outcome Ready Banner */}
        <AnimatePresence>
          {recentHandledBanner && activeDossierId !== recentHandledBanner.id && (
            <motion.div
              initial={{ opacity: 0, y: -8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-400/30 bg-emerald-400/[0.08] px-4 py-3"
            >
              <div className="flex items-center gap-2.5 text-xs text-emerald-100">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                <span>
                  Outcome ready:{' '}
                  <strong>
                    {recentHandledBanner.artifact?.outcome_title || recentHandledBanner.title}
                  </strong>
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setActiveDossierId(recentHandledBanner.id)
                    setRecentHandledBanner(null)
                  }}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300"
                >
                  <span>Open Full Dossier</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setRecentHandledBanner(null)}
                  className="text-xs text-zinc-400 hover:text-zinc-200"
                >
                  Dismiss
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Main Living Stage Grid */}
        <main className="mt-6 grid gap-6 lg:mt-7 lg:grid-cols-[minmax(0,1fr)_330px]">
          <section className={`space-y-6 ${mobileTab !== 'stage' && !selectedDossier ? 'hidden lg:block' : ''}`}>
            {selectedDossier ? (
              <OutcomeDossier
                goal={selectedDossier}
                onBack={() => setActiveDossierId(null)}
                onFollowUp={(intent, autonomy) => void handleDropIntent(intent, autonomy, [])}
                onDelete={(id) => void handleDeleteGoal(id)}
              />
            ) : (
              <>
                {/* Live Agent Working Strip (for non-mission goals) */}
                <AnimatePresence>
                  {standaloneWorking.length > 0 && (
                    <motion.div
                      initial={{ opacity: 0, y: -8 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -8 }}
                      className="space-y-2.5"
                    >
                      <p className="font-mono text-[11px] uppercase tracking-widest text-emerald-300/80">
                        Agent Working
                      </p>
                      {standaloneWorking.map((goal) => (
                        <motion.div
                          key={goal.id}
                          layout
                          initial={{ opacity: 0, scale: 0.98 }}
                          animate={{ opacity: 1, scale: 1 }}
                          exit={{ opacity: 0, scale: 0.96 }}
                          className="flex items-center justify-between gap-4 rounded-xl border border-emerald-400/20 bg-emerald-400/[0.04] px-4 py-3"
                        >
                          <div className="flex min-w-0 items-center gap-3">
                            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-emerald-400" />
                            <div className="min-w-0">
                              <p className="truncate text-sm font-medium text-[#F4F2EC]">
                                {goal.title}
                              </p>
                              <p className="truncate font-mono text-[11px] text-emerald-200/80">
                                {goal.current_step || 'Preparing your decision surface...'}
                              </p>
                            </div>
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <span className="rounded-full border border-emerald-400/20 bg-emerald-400/10 px-2.5 py-0.5 font-mono text-[10px] uppercase text-emerald-200">
                              {goal.autonomy}
                            </span>
                            <button
                              type="button"
                              onClick={() => void handleReopen(goal.id)}
                              title="Restart agent on this goal"
                              className="rounded-md p-1 text-zinc-500 transition hover:bg-white/10 hover:text-amber-200"
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleDeleteGoal(goal.id)}
                              title="Cancel & remove"
                              className="rounded-md p-1 text-zinc-500 transition hover:bg-rose-500/10 hover:text-rose-300"
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </motion.div>
                      ))}
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* Active Living Missions (Center Stage!) */}
                <AnimatePresence>
                  {activeMissions.length > 0 && (
                    <div className="space-y-4">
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
                <div>
                  {(standaloneNeedsCall.length > 0 || !hasStageActivity) && (
                    <div className="mb-3 flex items-center justify-between">
                      <p className="font-mono text-[11px] uppercase tracking-widest text-amber-200/80">
                        Needs Your Call
                      </p>
                      {standaloneNeedsCall.length > 0 && (
                        <span className="text-xs text-zinc-500">
                          Tap to resolve · steer without chat
                        </span>
                      )}
                    </div>
                  )}

                  {loading ? (
                    <div className="flex items-center justify-center rounded-2xl border border-white/[0.07] bg-[#12141A] py-16 text-xs text-zinc-500">
                      <Loader2 className="mr-2 h-4 w-4 animate-spin text-amber-300" />
                      Loading your stage...
                    </div>
                  ) : standaloneNeedsCall.length > 0 ? (
                    <div className="space-y-4">
                      <AnimatePresence mode="popLayout">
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
                    <div className="rounded-2xl border border-dashed border-white/[0.09] bg-[#101218]/60 p-8 text-center">
                      <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-amber-300/20 bg-amber-300/10 text-amber-200">
                        <Sparkles className="h-5 w-5" />
                      </div>
                      <h3
                        className="mt-4 text-2xl text-[#F4F2EC]"
                        style={{ fontFamily: 'var(--font-serif)' }}
                      >
                        Your stage is clear, {user.display_name}.
                      </h3>
                      <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
                        Drop any intent above. {user.agent_name} searches live links, runs
                        multi-step missions, and brings you 1-tap decision cards & full outcome
                        dossiers.
                      </p>

                      <div className="mt-6 grid gap-2.5 text-left sm:grid-cols-3">
                        {STARTER_INTENTS.map((item) => (
                          <button
                            key={item.label}
                            type="button"
                            onClick={() => void handleDropIntent(item.prompt, item.autonomy, [])}
                            className="group rounded-xl border border-white/[0.07] bg-[#141720] p-3.5 transition hover:border-amber-300/35 hover:bg-amber-300/[0.04]"
                          >
                            <p className="font-mono text-[10px] uppercase tracking-wider text-amber-200/80">
                              {item.label}
                            </p>
                            <p className="mt-1.5 text-xs leading-relaxed text-zinc-300 group-hover:text-white">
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
          <div className={mobileTab === 'stage' || Boolean(selectedDossier) ? 'hidden lg:block' : 'block'}>
            <PulseRail
              key={mobileTab}
              initialTab={mobileTab === 'pulse' ? 'pulse' : 'handled'}
              handledGoals={handledGoals}
              deferredGoals={deferredGoals}
              activities={activities}
              selectedDossierId={activeDossierId}
              onOpenDossier={(id) => {
                setActiveDossierId(id)
                setRecentHandledBanner(null)
                setMobileTab('stage')
              }}
              onReopen={(id) => {
                void handleReopen(id)
                setMobileTab('stage')
              }}
              onDelete={(id) => void handleDeleteGoal(id)}
            />
          </div>
        </main>
      </div>

      {/* Mobile-Native Frosted Bottom Navigation Dock */}
      <nav
        aria-label="Mobile navigation"
        className="pb-safe fixed right-0 bottom-0 left-0 z-30 border-t border-white/[0.08] bg-[#0B0C0F]/92 px-3 pt-2 backdrop-blur-xl lg:hidden"
      >
        <div className="mx-auto grid max-w-md grid-cols-4 gap-1">
          <button
            type="button"
            onClick={() => {
              setMobileTab('stage')
              setActiveDossierId(null)
            }}
            className={`flex flex-col items-center gap-0.5 rounded-xl py-1.5 text-[10px] font-medium transition ${
              mobileTab === 'stage' && !selectedDossier
                ? 'bg-amber-300/12 text-amber-200'
                : 'text-zinc-400'
            }`}
          >
            <Sparkles className="h-4 w-4" />
            <span>Stage</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setActiveDossierId(null)
              setMobileTab('handled')
            }}
            className={`flex flex-col items-center gap-0.5 rounded-xl py-1.5 text-[10px] font-medium transition ${
              mobileTab === 'handled'
                ? 'bg-emerald-400/12 text-emerald-200'
                : 'text-zinc-400'
            }`}
          >
            <CheckCircle2 className="h-4 w-4" />
            <span>Handled{handledGoals.length > 0 ? ` · ${handledGoals.length}` : ''}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setActiveDossierId(null)
              setMobileTab('pulse')
            }}
            className={`flex flex-col items-center gap-0.5 rounded-xl py-1.5 text-[10px] font-medium transition ${
              mobileTab === 'pulse' ? 'bg-white/[0.08] text-white' : 'text-zinc-400'
            }`}
          >
            <Activity className="h-4 w-4" />
            <span>Pulse</span>
          </button>

          <button
            type="button"
            onClick={() => setFuelOpen(true)}
            className="flex flex-col items-center gap-0.5 rounded-xl py-1.5 text-[10px] font-medium text-zinc-400 transition active:bg-white/10"
          >
            <Flame className="h-4 w-4 text-amber-300" />
            <span>{wallet ? formatFuel(wallet.tokens_remaining) : 'Fuel'}</span>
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
      />
    </div>
  )
}
