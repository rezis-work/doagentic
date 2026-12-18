import { useEffect, useMemo, useRef, useState } from 'react'
import {
  CalendarCheck2,
  CalendarDays,
  CalendarX2,
  Camera,
  Check,
  CheckCircle2,
  Clock,
  Dumbbell,
  Flame,
  Loader2,
  Play,
  Plus,
  Share2,
  SkipForward,
  Sparkles,
  Timer,
  Trash2,
  UtensilsCrossed,
  Volume2,
  X,
  Zap,
} from 'lucide-react'
import {
  api,
  type DietPlan,
  type SnapEquipmentResponse,
  type WorkoutExercise,
  type WorkoutPlan,
} from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { NoteMarkdown } from './NoteMarkdown'
import { SpeakButton } from './SpeakButton'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface WorkoutWorkspaceProps {
  plans: WorkoutPlan[]
  onPlansChange: (nextPlans: WorkoutPlan[]) => void
  onDietCreated: (dietPlan: DietPlan) => void
  onOpenCalendar: () => void
}

function playRestDoneChime() {
  try {
    if (typeof navigator !== 'undefined' && 'vibrate' in navigator) {
      navigator.vibrate([140, 80, 140])
    }
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
    if (!AudioCtx) return
    const ctx = new AudioCtx()
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = 'sine'
    osc.frequency.setValueAtTime(880, ctx.currentTime)
    osc.frequency.exponentialRampToValueAtTime(1320, ctx.currentTime + 0.18)
    gain.gain.setValueAtTime(0.14, ctx.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35)
    osc.connect(gain)
    gain.connect(ctx.destination)
    osc.start()
    osc.stop(ctx.currentTime + 0.35)
  } catch {
    // ignore audio errors
  }
}

export function WorkoutWorkspace({
  plans,
  onPlansChange,
  onDietCreated,
  onOpenCalendar,
}: WorkoutWorkspaceProps) {
  const { t } = useI18n()

  // Builder state
  const [prompt, setPrompt] = useState('')
  const [daysCount, setDaysCount] = useState<number>(4)
  const [gymTime, setGymTime] = useState('18:30')
  const [startDate, setStartDate] = useState('')
  const [attachToCalendar, setAttachToCalendar] = useState(true)
  const [creating, setCreating] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Snap Equipment / Machine Vision state
  const snapInputRef = useRef<HTMLInputElement>(null)
  const [snapFile, setSnapFile] = useState<File | null>(null)
  const [snapPreview, setSnapPreview] = useState<string | null>(null)
  const [snapMode, setSnapMode] = useState<'explain' | 'build_workout'>('explain')
  const [snapping, setSnapping] = useState(false)
  const [machineGuide, setMachineGuide] = useState<SnapEquipmentResponse | null>(null)

  // Viewer & Live Gym Mode state
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(plans[0]?.id || null)
  const [activeDayIdx, setActiveDayIdx] = useState(0)
  const [liveGymMode, setLiveGymMode] = useState(false)
  const [busyPlanId, setBusyPlanId] = useState<string | null>(null)
  const [matchingDiet, setMatchingDiet] = useState(false)
  const [sharedId, setSharedId] = useState<string | null>(null)

  // Live Gym Mode: Rest Timer + Weight/Reps drafts + Live Voice Coach
  const [restSecondsLeft, setRestSecondsLeft] = useState<number>(0)
  const [restTotalSecs, setRestTotalSecs] = useState<number>(90)
  const [draftInputs, setDraftInputs] = useState<Record<string, { w: string; r: string }>>({})
  const [coachText, setCoachText] = useState('')
  const [coachBusy, setCoachBusy] = useState(false)
  const [coachReply, setCoachReply] = useState<{ text: string; key: string } | null>(null)
  const [airpodsAutoSpeak, setAirpodsAutoSpeak] = useState(true)

  const selectedPlan = useMemo(
    () => plans.find((p) => p.id === selectedPlanId) || plans[0] || null,
    [plans, selectedPlanId],
  )
  const activeDay = selectedPlan?.days?.[activeDayIdx] || selectedPlan?.days?.[0] || null

  // Rest timer ticker
  useEffect(() => {
    if (restSecondsLeft <= 0) return
    const timer = window.setInterval(() => {
      setRestSecondsLeft((prev) => {
        if (prev <= 1) {
          playRestDoneChime()
          return 0
        }
        return prev - 1
      })
    }, 1000)
    return () => window.clearInterval(timer)
  }, [restSecondsLeft])

  const upsertPlan = (saved: WorkoutPlan) => {
    const next = [saved, ...plans.filter((p) => p.id !== saved.id)]
    onPlansChange(next)
    setSelectedPlanId(saved.id)
  }

  const handleGenerate = async () => {
    const trimmed = prompt.trim()
    if (!trimmed || creating) return
    setCreating(true)
    setErrorMsg(null)
    setNotice(null)
    try {
      const res = await api.createWorkoutPlan({
        prompt: trimmed,
        days_count: daysCount,
        preferred_time: gymTime,
        start_date: startDate || undefined,
        attach_to_calendar: attachToCalendar,
      })
      upsertPlan(res.plan)
      setActiveDayIdx(0)
      setLiveGymMode(false)
      setPrompt('')
      setNotice(res.agent_reply)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to build workout split')
    } finally {
      setCreating(false)
    }
  }

  const handlePickSnap = (files: FileList | null) => {
    if (!files || !files[0]) return
    if (snapPreview) URL.revokeObjectURL(snapPreview)
    setSnapFile(files[0])
    setSnapPreview(URL.createObjectURL(files[0]))
    setErrorMsg(null)
  }

  const clearSnap = () => {
    if (snapPreview) URL.revokeObjectURL(snapPreview)
    setSnapFile(null)
    setSnapPreview(null)
    if (snapInputRef.current) snapInputRef.current.value = ''
  }

  const handleSubmitEquipmentSnap = async () => {
    if (!snapFile || snapping) return
    setSnapping(true)
    setErrorMsg(null)
    try {
      const res = await api.snapGymEquipment(snapFile, {
        mode: snapMode,
        instruction: prompt.trim(),
        attach_to_calendar: attachToCalendar,
      })
      setMachineGuide(res)
      if (res.created_plan) {
        upsertPlan(res.created_plan)
        setActiveDayIdx(0)
      }
      setNotice(res.agent_reply)
      clearSnap()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Equipment vision analysis failed')
    } finally {
      setSnapping(false)
    }
  }

  const handleToggleSet = async (
    plan: WorkoutPlan,
    dayNumber: number,
    ex: WorkoutExercise,
    setNumber: number,
    currentlyDone: boolean,
  ) => {
    const key = `${ex.id}_${setNumber}`
    const draft = draftInputs[key]
    const existingLog = (ex.set_logs ?? []).find((s) => s.set_number === setNumber)
    const weightVal =
      draft?.w !== undefined && draft.w !== ''
        ? Number(draft.w)
        : existingLog?.weight_kg ?? null
    const repsVal =
      draft?.r !== undefined && draft.r !== ''
        ? Number(draft.r)
        : existingLog?.reps ?? null
    const nextDone = !currentlyDone

    if (nextDone) {
      const restSecs = ex.rest_secs || 90
      setRestTotalSecs(restSecs)
      setRestSecondsLeft(restSecs)
    }

    try {
      const updated = await api.logWorkoutSet(plan.id, {
        day_number: dayNumber,
        exercise_id: ex.id,
        set_number: setNumber,
        weight_kg: Number.isFinite(weightVal) ? weightVal : null,
        reps: Number.isFinite(repsVal) ? repsVal : null,
        completed: nextDone,
      })
      upsertPlan(updated)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not log set')
    }
  }

  const handleCoachSubmit = async (overrideInstruction?: string) => {
    const text = (overrideInstruction ?? coachText).trim()
    if (!selectedPlan || !activeDay || !text || coachBusy) return
    setCoachBusy(true)
    setErrorMsg(null)
    try {
      const res = await api.coachAdjustWorkout(selectedPlan.id, {
        day_number: activeDay.day_number,
        instruction: text,
      })
      upsertPlan(res.plan)
      setCoachText('')
      setCoachReply({ text: res.agent_reply, key: `${Date.now()}` })
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Coach request failed')
    } finally {
      setCoachBusy(false)
    }
  }

  const handleMatchDiet = async (plan: WorkoutPlan) => {
    if (matchingDiet) return
    setMatchingDiet(true)
    setErrorMsg(null)
    try {
      const res = await api.matchDietFromWorkout(plan.id)
      onDietCreated(res.plan)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not build matching diet')
    } finally {
      setMatchingDiet(false)
    }
  }

  const handleAttachCalendar = async (plan: WorkoutPlan) => {
    setBusyPlanId(plan.id)
    try {
      const res = await api.attachWorkoutCalendar(plan.id, {
        start_date: startDate || undefined,
        preferred_time: gymTime,
      })
      upsertPlan(res.plan)
      setNotice(res.agent_reply)
    } finally {
      setBusyPlanId(null)
    }
  }

  const handleDetachCalendar = async (plan: WorkoutPlan) => {
    setBusyPlanId(plan.id)
    try {
      const res = await api.detachWorkoutCalendar(plan.id)
      upsertPlan(res.plan)
      setNotice(res.agent_reply)
    } finally {
      setBusyPlanId(null)
    }
  }

  const handleShare = async (plan: WorkoutPlan) => {
    setBusyPlanId(plan.id)
    try {
      const res = await api.createShare('workout', plan.id)
      await navigator.clipboard.writeText(res.share_url).catch(() => {})
      setSharedId(plan.id)
      setTimeout(() => setSharedId((cur) => (cur === plan.id ? null : cur)), 2600)
    } finally {
      setBusyPlanId(null)
    }
  }

  const handleDelete = async (plan: WorkoutPlan) => {
    setBusyPlanId(plan.id)
    try {
      await api.deleteWorkoutPlan(plan.id, true)
      const remaining = plans.filter((p) => p.id !== plan.id)
      onPlansChange(remaining)
      setSelectedPlanId(remaining[0]?.id || null)
      setActiveDayIdx(0)
      setLiveGymMode(false)
    } finally {
      setBusyPlanId(null)
    }
  }

  const formatTimer = (secs: number) => {
    const m = Math.floor(secs / 60)
    const s = secs % 60
    return `${m}:${s.toString().padStart(2, '0')}`
  }

  const presets = [
    { label: t('gym_preset_1_label'), text: t('gym_preset_1_text'), days: 4 },
    { label: t('gym_preset_2_label'), text: t('gym_preset_2_text'), days: 3 },
    { label: t('gym_preset_3_label'), text: t('gym_preset_3_text'), days: 3 },
  ]

  // ---------- LIVE MOBILE GYM FLOOR MODE ----------
  if (liveGymMode && selectedPlan && activeDay) {
    const exercises = activeDay.exercises ?? []
    const totalSets = exercises.reduce((acc, ex) => acc + (ex.set_logs?.length || ex.sets || 0), 0)
    const doneSets = exercises.reduce(
      (acc, ex) => acc + (ex.set_logs ?? []).filter((s) => s.completed).length,
      0,
    )
    const pct = totalSets > 0 ? Math.round((doneSets / totalSets) * 100) : 0

    return (
      <div className="min-w-0 space-y-4">
        {/* Live Gym Header */}
        <div className="rounded-2xl border border-amber-300/35 bg-gradient-to-br from-amber-300/[0.1] via-[#12151D] to-[#12151D] p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/35 bg-emerald-400/15 px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-emerald-200">
                <Zap className="h-3 w-3" />
                {t('gym_start_live')} · Day {activeDay.day_number}
              </span>
              <h3
                className="mt-1.5 break-words text-xl text-[#F4F2EC] sm:text-2xl"
                style={{ fontFamily: 'var(--font-serif)' }}
              >
                {activeDay.focus}
              </h3>
            </div>
            <button
              type="button"
              onClick={() => {
                setLiveGymMode(false)
                setRestSecondsLeft(0)
              }}
              className="rounded-full border border-white/15 bg-white/[0.06] px-3.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-white/[0.12]"
            >
              {t('gym_exit_live')}
            </button>
          </div>

          {/* Live Session Progress Bar */}
          <div className="mt-3">
            <div className="mb-1 flex items-center justify-between font-mono text-[11px] text-zinc-400">
              <span>
                {doneSets}/{totalSets} sets
              </span>
              <span className="text-emerald-300">{pct}%</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.08]">
              <div
                className="h-full rounded-full bg-gradient-to-r from-amber-300 to-emerald-400 transition-all duration-300"
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>

          {/* Active Rest Timer Pill */}
          {restSecondsLeft > 0 && (
            <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-400/45 bg-emerald-400/15 px-4 py-3">
              <div className="flex items-center gap-2.5">
                <Timer className="h-5 w-5 animate-pulse text-emerald-300" />
                <div>
                  <p className="font-mono text-[10px] uppercase text-emerald-200">
                    {t('gym_rest_timer')}
                  </p>
                  <p className="font-mono text-2xl font-bold text-white">
                    {formatTimer(restSecondsLeft)}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setRestSecondsLeft((s) => s + 15)}
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-300/40 bg-black/30 px-2.5 py-1.5 font-mono text-xs text-emerald-100"
                >
                  <Plus className="h-3 w-3" />
                  15s
                </button>
                <button
                  type="button"
                  onClick={() => setRestSecondsLeft(0)}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-[#0B0C0F]"
                >
                  <SkipForward className="h-3.5 w-3.5" />
                  <span>Skip</span>
                </button>
              </div>
              <div className="h-1 w-full overflow-hidden rounded-full bg-black/30">
                <div
                  className="h-full bg-emerald-300 transition-all duration-1000"
                  style={{ width: `${Math.min(100, Math.round((restSecondsLeft / Math.max(1, restTotalSecs)) * 100))}%` }}
                />
              </div>
            </div>
          )}
        </div>

        {/* Hands-Free Voice Coach Bar (Live Swaps + Spoken Set Logging + AirPods Talk-Back) */}
        <div className="rounded-2xl border border-white/[0.1] bg-[#12151D] p-3.5 sm:p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-amber-200">
              <Sparkles className="h-3 w-3 text-amber-300" />
              Live AI Coach (Swap / Log by Voice)
            </span>
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-zinc-400">
              <Volume2 className="h-3 w-3 text-emerald-300" />
              <input
                type="checkbox"
                checked={airpodsAutoSpeak}
                onChange={(e) => setAirpodsAutoSpeak(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
              <span>{t('gym_coach_airpods')}</span>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <VoiceRecorderButton
              variant="pill"
              disabled={coachBusy}
              onTranscript={(spoken) => void handleCoachSubmit(spoken)}
              onError={(m) => setErrorMsg(m)}
            />
            <input
              type="text"
              value={coachText}
              onChange={(e) => setCoachText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  void handleCoachSubmit()
                }
              }}
              placeholder={t('gym_coach_ph')}
              className="min-w-0 flex-1 rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/50"
            />
            <button
              type="button"
              disabled={!coachText.trim() || coachBusy}
              onClick={() => void handleCoachSubmit()}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-amber-300 px-3.5 py-2 text-xs font-semibold text-[#0B0C0F] disabled:opacity-45"
            >
              {coachBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <span>{t('gym_coach_send')}</span>}
            </button>
          </div>

          {coachReply && (
            <div className="mt-2.5 flex items-center justify-between gap-2 rounded-xl border border-emerald-400/25 bg-emerald-400/[0.07] px-3 py-2 text-xs text-emerald-100">
              <span className="min-w-0 flex-1 break-words">{coachReply.text}</span>
              <SpeakButton
                text={coachReply.text}
                compact
                autoPlayKey={airpodsAutoSpeak ? coachReply.key : null}
              />
            </div>
          )}
        </div>

        {/* Thumb-Friendly Exercise Set Cards */}
        <div className="space-y-3.5">
          {exercises.map((ex, idx) => {
            const logs = ex.set_logs ?? []
            const exDone = logs.length > 0 && logs.every((s) => s.completed)
            return (
              <div
                key={ex.id}
                className={`rounded-2xl border p-4 transition ${
                  exDone
                    ? 'border-emerald-400/35 bg-emerald-400/[0.04]'
                    : 'border-white/[0.09] bg-[#12151D]'
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[10px] font-semibold text-amber-300">
                        #{idx + 1}
                      </span>
                      <span className="rounded-full bg-white/[0.06] px-2 py-0.5 font-mono text-[10px] text-zinc-300">
                        {ex.muscle_group}
                      </span>
                      <span className="font-mono text-[10px] text-zinc-500">
                        {ex.sets}×{ex.reps_target} · rest {ex.rest_secs}s
                      </span>
                    </div>
                    <h4 className="mt-1 text-base font-semibold text-[#F4F2EC]">{ex.name}</h4>
                    {ex.target_weight_hint && (
                      <p className="mt-0.5 font-mono text-[11px] text-amber-200/90">
                        Target: {ex.target_weight_hint}
                      </p>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <SpeakButton
                      text={`${ex.name}. ${ex.sets} sets of ${ex.reps_target}. ${(ex.form_cues ?? []).join('. ')}`}
                      compact
                    />
                    {ex.youtube_url && (
                      <a
                        href={ex.youtube_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-[11px] font-semibold text-rose-100"
                      >
                        <Play className="h-3 w-3 fill-rose-400 text-rose-400" />
                        <span>{t('gym_youtube_form')}</span>
                      </a>
                    )}
                  </div>
                </div>

                {/* Big Tappable Set Rows */}
                <div className="mt-3 space-y-2">
                  {logs.map((setLog) => {
                    const key = `${ex.id}_${setLog.set_number}`
                    const draft = draftInputs[key] || {
                      w: setLog.weight_kg != null ? String(setLog.weight_kg) : '',
                      r: setLog.reps != null ? String(setLog.reps) : '',
                    }
                    return (
                      <div
                        key={setLog.set_number}
                        className={`flex items-center gap-2 rounded-xl border px-3 py-2 ${
                          setLog.completed
                            ? 'border-emerald-400/35 bg-emerald-400/12'
                            : 'border-white/[0.07] bg-[#0B0C0F]/80'
                        }`}
                      >
                        <span className="w-10 shrink-0 font-mono text-xs text-zinc-400">
                          Set {setLog.set_number}
                        </span>
                        <input
                          type="number"
                          inputMode="decimal"
                          placeholder="kg"
                          value={draft.w}
                          onChange={(e) =>
                            setDraftInputs((prev) => ({
                              ...prev,
                              [key]: { ...draft, w: e.target.value },
                            }))
                          }
                          className="w-20 rounded-lg border border-white/[0.08] bg-[#12151D] px-2.5 py-1.5 text-center font-mono text-xs text-[#F4F2EC] outline-none focus:border-amber-300/50"
                        />
                        <span className="text-xs text-zinc-500">×</span>
                        <input
                          type="number"
                          inputMode="numeric"
                          placeholder={ex.reps_target}
                          value={draft.r}
                          onChange={(e) =>
                            setDraftInputs((prev) => ({
                              ...prev,
                              [key]: { ...draft, r: e.target.value },
                            }))
                          }
                          className="w-20 rounded-lg border border-white/[0.08] bg-[#12151D] px-2.5 py-1.5 text-center font-mono text-xs text-[#F4F2EC] outline-none focus:border-amber-300/50"
                        />
                        <button
                          type="button"
                          onClick={() =>
                            void handleToggleSet(
                              selectedPlan,
                              activeDay.day_number,
                              ex,
                              setLog.set_number,
                              Boolean(setLog.completed),
                            )
                          }
                          className={`ml-auto inline-flex h-9 w-12 shrink-0 items-center justify-center rounded-xl font-semibold transition active:scale-95 ${
                            setLog.completed
                              ? 'bg-emerald-400 text-[#0B0C0F]'
                              : 'border border-white/15 bg-white/[0.06] text-zinc-300 hover:border-emerald-400/50'
                          }`}
                        >
                          <Check className="h-4 w-4" />
                        </button>
                      </div>
                    )
                  })}
                </div>
              </div>
            )
          })}
        </div>
      </div>
    )
  }

  // ---------- STANDARD GYM BUILDER & PLAN VIEWER ----------
  return (
    <div className="min-w-0 space-y-5">
      {/* Builder Card */}
      <div className="rounded-2xl border border-amber-300/20 bg-[#12151D] p-4 shadow-lg shadow-black/25 sm:p-5">
        <textarea
          rows={2}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
              e.preventDefault()
              void handleGenerate()
            }
          }}
          placeholder={t('gym_prompt_ph')}
          className="w-full resize-none rounded-xl border border-white/[0.08] bg-[#0B0C0F]/85 p-3 text-sm leading-relaxed text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/45"
        />

        {/* Quick Equipment Photo Snap Preview */}
        {snapFile && snapPreview && (
          <div className="mt-2.5 flex flex-wrap items-center gap-3 rounded-xl border border-emerald-400/30 bg-emerald-400/[0.06] p-3">
            <img
              src={snapPreview}
              alt="Equipment preview"
              className="h-14 w-14 shrink-0 rounded-lg border border-white/15 object-cover"
            />
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setSnapMode('explain')}
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                    snapMode === 'explain'
                      ? 'bg-emerald-400 text-[#0B0C0F]'
                      : 'border border-white/10 bg-black/30 text-zinc-300'
                  }`}
                >
                  {t('gym_snap_explain')}
                </button>
                <button
                  type="button"
                  onClick={() => setSnapMode('build_workout')}
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                    snapMode === 'build_workout'
                      ? 'bg-amber-300 text-[#0B0C0F]'
                      : 'border border-white/10 bg-black/30 text-zinc-300'
                  }`}
                >
                  {t('gym_snap_build')}
                </button>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={snapping}
                  onClick={() => void handleSubmitEquipmentSnap()}
                  className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-3 py-1 text-xs font-semibold text-[#0B0C0F] disabled:opacity-50"
                >
                  {snapping ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      <span>{t('gym_snap_analyzing')}</span>
                    </>
                  ) : (
                    <>
                      <Sparkles className="h-3.5 w-3.5" />
                      <span>{t('snap_send')}</span>
                    </>
                  )}
                </button>
                <button type="button" onClick={clearSnap} className="text-zinc-400 hover:text-white">
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Quick 1-Tap Presets */}
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          {presets.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => {
                setPrompt(p.text)
                setDaysCount(p.days)
              }}
              className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-amber-300/40 hover:bg-amber-300/10 hover:text-amber-100"
            >
              {p.label}
            </button>
          ))}
        </div>

        {/* Controls */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2.5 border-t border-white/[0.06] pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <VoiceRecorderButton
              variant="pill"
              disabled={creating}
              onTranscript={(spoken) =>
                setPrompt((prev) => (prev.trim() ? `${prev.trim()} ${spoken}` : spoken))
              }
              onError={(m) => setErrorMsg(m)}
            />

            {/* Snap Equipment / Machine Camera */}
            <input
              ref={snapInputRef}
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(e) => handlePickSnap(e.target.files)}
            />
            <button
              type="button"
              onClick={() => snapInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-400/[0.08] px-3 py-1.5 text-xs text-emerald-200 transition hover:bg-emerald-400/[0.16]"
            >
              <Camera className="h-3.5 w-3.5" />
              <span>{t('gym_snap_btn')}</span>
            </button>

            <div className="inline-flex items-center rounded-full border border-white/[0.08] bg-[#0B0C0F] p-0.5 text-[11px]">
              {[2, 3, 4, 5, 6].map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setDaysCount(d)}
                  className={`rounded-full px-2 py-1 font-mono transition ${
                    daysCount === d
                      ? 'bg-amber-300/20 font-semibold text-amber-200'
                      : 'text-zinc-500 hover:text-zinc-300'
                  }`}
                >
                  {d}d
                </button>
              ))}
            </div>

            <input
              type="time"
              value={gymTime}
              onChange={(e) => setGymTime(e.target.value)}
              className="rounded-full border border-white/[0.08] bg-[#0B0C0F] px-3 py-1.5 font-mono text-[11px] text-zinc-200 outline-none"
            />

            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="rounded-full border border-white/[0.08] bg-[#0B0C0F] px-3 py-1.5 font-mono text-[11px] text-zinc-200 outline-none"
            />

            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-white/[0.08] bg-[#0B0C0F] px-3 py-1.5 text-[11px] text-zinc-300">
              <input
                type="checkbox"
                checked={attachToCalendar}
                onChange={(e) => setAttachToCalendar(e.target.checked)}
                className="h-3.5 w-3.5 accent-amber-300"
              />
              <span>{t('gym_auto_cal')}</span>
            </label>
          </div>

          <button
            type="button"
            disabled={!prompt.trim() || creating}
            onClick={() => void handleGenerate()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-amber-300 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-45"
          >
            {creating ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>{t('gym_building')}</span>
              </>
            ) : (
              <>
                <Dumbbell className="h-3.5 w-3.5" />
                <span>{t('gym_build_btn')}</span>
              </>
            )}
          </button>
        </div>

        {notice && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-400/30 bg-emerald-400/[0.08] px-3.5 py-2.5 text-xs text-emerald-100">
            <span className="min-w-0 flex-1 break-words">{notice}</span>
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={onOpenCalendar}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-400 px-2.5 py-1 text-[11px] font-semibold text-[#0B0C0F]"
              >
                <CalendarDays className="h-3 w-3" />
                <span>{t('diet_open_calendar')}</span>
              </button>
              <button type="button" onClick={() => setNotice(null)}>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}

        {errorMsg && (
          <div className="mt-3 flex items-center justify-between rounded-xl border border-rose-400/30 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-200">
            <span>{errorMsg}</span>
            <button type="button" onClick={() => setErrorMsg(null)}>
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* Vision Machine Guide Card (after snapping a gym machine) */}
      {machineGuide && machineGuide.machine_guide_markdown && (
        <div className="rounded-2xl border border-emerald-400/30 bg-[#12151D] p-5">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <Camera className="h-4 w-4 text-emerald-300" />
              <span className="font-mono text-xs font-semibold uppercase tracking-wider text-emerald-200">
                Vision Coach · {(machineGuide.equipment_detected ?? []).join(', ')}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setMachineGuide(null)}
              className="text-zinc-400 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <NoteMarkdown content={machineGuide.machine_guide_markdown} />
        </div>
      )}

      {/* Saved Workout Splits Switcher */}
      {plans.length > 1 && (
        <div className="flex items-center gap-2 overflow-x-auto pb-1">
          {plans.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => {
                setSelectedPlanId(p.id)
                setActiveDayIdx(0)
              }}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                selectedPlan?.id === p.id
                  ? 'border-amber-300/45 bg-amber-300/15 text-amber-100'
                  : 'border-white/[0.08] bg-white/[0.02] text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <Dumbbell className="h-3 w-3" />
              <span className="max-w-[180px] truncate">{p.title}</span>
              <span className="font-mono text-[10px] opacity-75">{p.days_per_week}d/wk</span>
            </button>
          ))}
        </div>
      )}

      {/* Selected Workout Plan Viewer */}
      {!selectedPlan ? (
        <div className="rounded-2xl border border-dashed border-white/[0.09] bg-[#101218]/60 p-8 text-center">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-amber-300/25 bg-amber-300/10 text-amber-300">
            <Dumbbell className="h-5 w-5" />
          </div>
          <h3
            className="mt-3.5 text-xl text-[#F4F2EC]"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {t('gym_empty_title')}
          </h3>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
            {t('gym_empty_body')}
          </p>
        </div>
      ) : (
        <article className="overflow-hidden rounded-2xl border border-white/[0.09] bg-[#12151D]">
          <div className="h-[3px] w-full bg-gradient-to-r from-amber-300 via-emerald-400/70 to-transparent" />
          <div className="p-5 sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-full border border-amber-300/30 bg-amber-300/10 px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-amber-200">
                    {selectedPlan.days_per_week}d/wk · {selectedPlan.default_time_local} · {selectedPlan.experience_level}
                  </span>
                  {selectedPlan.calendar_attached && (
                    <button
                      type="button"
                      onClick={onOpenCalendar}
                      className="inline-flex items-center gap-1 rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 font-mono text-[10px] text-emerald-200"
                    >
                      <CalendarCheck2 className="h-3 w-3" />
                      <span>
                        {t('diet_calendar_synced')} ({selectedPlan.calendar_events_count})
                      </span>
                    </button>
                  )}
                </div>
                <h3
                  className="mt-2 break-words text-2xl text-[#F4F2EC] sm:text-3xl"
                  style={{ fontFamily: 'var(--font-serif)' }}
                >
                  {selectedPlan.title}
                </h3>
                {selectedPlan.summary && (
                  <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
                    {selectedPlan.summary}
                  </p>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                {/* 1-Tap Diet <-> Gym Brain Sync */}
                <button
                  type="button"
                  disabled={matchingDiet}
                  onClick={() => void handleMatchDiet(selectedPlan)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/40 bg-emerald-400/15 px-3 py-1.5 text-xs font-semibold text-emerald-100 transition hover:bg-emerald-400/25 disabled:opacity-50"
                >
                  {matchingDiet ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <UtensilsCrossed className="h-3.5 w-3.5 text-emerald-300" />
                  )}
                  <span>{matchingDiet ? t('gym_matching_diet') : t('gym_match_diet')}</span>
                </button>

                <SpeakButton
                  text={`${selectedPlan.title}. ${selectedPlan.summary}. ${selectedPlan.progression_rule || ''}`}
                  compact
                />

                {selectedPlan.calendar_attached ? (
                  <button
                    type="button"
                    disabled={busyPlanId === selectedPlan.id}
                    onClick={() => void handleDetachCalendar(selectedPlan)}
                    className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1.5 text-xs text-zinc-300 hover:border-rose-400/40 hover:text-rose-200"
                  >
                    <CalendarX2 className="h-3.5 w-3.5" />
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={busyPlanId === selectedPlan.id}
                    onClick={() => void handleAttachCalendar(selectedPlan)}
                    className="inline-flex items-center gap-1 rounded-full border border-amber-300/35 bg-amber-300/12 px-2.5 py-1.5 text-xs text-amber-100"
                  >
                    <CalendarCheck2 className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">{t('diet_attach_cal')}</span>
                  </button>
                )}

                <button
                  type="button"
                  disabled={busyPlanId === selectedPlan.id}
                  onClick={() => void handleShare(selectedPlan)}
                  className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1.5 text-xs text-zinc-200 hover:border-amber-300/40"
                >
                  {sharedId === selectedPlan.id ? (
                    <Check className="h-3.5 w-3.5 text-emerald-400" />
                  ) : (
                    <Share2 className="h-3.5 w-3.5 text-amber-300" />
                  )}
                  <span className="hidden sm:inline">
                    {sharedId === selectedPlan.id ? t('share_copied') : t('share_btn')}
                  </span>
                </button>

                <button
                  type="button"
                  disabled={busyPlanId === selectedPlan.id}
                  onClick={() => void handleDelete(selectedPlan)}
                  className="rounded-full border border-white/10 bg-white/[0.04] p-1.5 text-zinc-400 hover:border-rose-400/40 hover:text-rose-300"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {selectedPlan.progression_rule && (
              <div className="mt-3.5 flex items-start gap-2 rounded-xl border border-amber-300/20 bg-amber-300/[0.05] px-3.5 py-2.5 text-xs text-amber-100">
                <Flame className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" />
                <span>{selectedPlan.progression_rule}</span>
              </div>
            )}

            {/* Day Tabs */}
            <div className="mt-5 flex items-center gap-1.5 overflow-x-auto pb-1">
              {(selectedPlan.days ?? []).map((day, idx) => (
                <button
                  key={day.day_number}
                  type="button"
                  onClick={() => setActiveDayIdx(idx)}
                  className={`shrink-0 rounded-xl border px-3 py-2 text-left transition ${
                    activeDayIdx === idx
                      ? 'border-amber-300/50 bg-amber-300/15 text-amber-100'
                      : 'border-white/[0.08] bg-[#0B0C0F]/70 text-zinc-400 hover:text-zinc-200'
                  }`}
                >
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono text-[10px] uppercase">
                      Day {day.day_number} · {day.date_iso.slice(5)}
                    </span>
                    {day.completed && <CheckCircle2 className="h-3 w-3 text-emerald-400" />}
                  </div>
                  <p className="mt-0.5 max-w-[130px] truncate text-[11px] font-semibold">
                    {day.is_rest_day ? 'Rest' : day.focus}
                  </p>
                </button>
              ))}
            </div>

            {/* Active Day Workout Content */}
            {activeDay && (
              <div className="mt-4 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="text-base font-semibold text-[#F4F2EC]">
                      {activeDay.is_rest_day ? t('gym_rest_day') : activeDay.focus}
                    </h4>
                    <p className="mt-0.5 flex items-center gap-2 font-mono text-[11px] text-zinc-400">
                      <Clock className="h-3 w-3 text-amber-300" />
                      <span>
                        {activeDay.time_local} · {activeDay.duration_mins} min
                      </span>
                    </p>
                  </div>

                  {!activeDay.is_rest_day && (activeDay.exercises ?? []).length > 0 && (
                    <button
                      type="button"
                      onClick={() => setLiveGymMode(true)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] shadow-lg shadow-emerald-400/20 transition hover:bg-emerald-300"
                    >
                      <Zap className="h-3.5 w-3.5" />
                      <span>{t('gym_start_live')}</span>
                    </button>
                  )}
                </div>

                {(activeDay.warmup ?? []).length > 0 && (
                  <div className="rounded-xl border border-white/[0.07] bg-[#0B0C0F]/70 p-3.5 text-xs">
                    <p className="mb-1.5 font-mono text-[10px] uppercase tracking-wider text-amber-200/85">
                      🔥 {t('gym_warmup')}
                    </p>
                    <ul className="space-y-1 text-zinc-300">
                      {(activeDay.warmup ?? []).map((w, i) => (
                        <li key={i}>• {w}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="space-y-3">
                  {(activeDay.exercises ?? []).map((ex, idx) => (
                    <div
                      key={ex.id}
                      className="rounded-2xl border border-white/[0.08] bg-[#0D1016] p-4"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono text-[10px] font-semibold text-amber-300">
                              #{idx + 1}
                            </span>
                            <span className="rounded-full bg-white/[0.06] px-2 py-0.5 font-mono text-[10px] text-zinc-300">
                              {ex.muscle_group}
                            </span>
                            <span className="rounded-md bg-amber-300/12 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-200">
                              {ex.sets} × {ex.reps_target}
                            </span>
                            <span className="font-mono text-[10px] text-zinc-500">
                              rest {ex.rest_secs}s
                            </span>
                          </div>
                          <h5
                            className="mt-1.5 text-lg text-[#F4F2EC]"
                            style={{ fontFamily: 'var(--font-serif)' }}
                          >
                            {ex.name}
                          </h5>
                          {ex.target_weight_hint && (
                            <p className="mt-0.5 font-mono text-[11px] text-emerald-300/90">
                              {ex.target_weight_hint}
                            </p>
                          )}
                        </div>

                        {ex.youtube_url && (
                          <a
                            href={ex.youtube_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            title={ex.youtube_title || t('gym_youtube_form')}
                            className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-100 transition hover:bg-rose-500/25"
                          >
                            <Play className="h-3.5 w-3.5 fill-rose-400 text-rose-400" />
                            <span>{t('gym_youtube_form')}</span>
                          </a>
                        )}
                      </div>

                      {(ex.form_cues ?? []).length > 0 && (
                        <ul className="mt-2.5 space-y-1 border-t border-white/[0.06] pt-2.5 text-xs text-zinc-400">
                          {(ex.form_cues ?? []).map((cue, i) => (
                            <li key={i} className="flex items-start gap-2">
                              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-amber-300/80" />
                              <span>{cue}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>

                {(activeDay.cooldown ?? []).length > 0 && (
                  <div className="rounded-xl border border-white/[0.07] bg-[#0B0C0F]/70 p-3.5 text-xs">
                    <p className="mb-1.5 font-mono text-[10px] uppercase tracking-wider text-emerald-300/85">
                      🧘 {t('gym_cooldown')}
                    </p>
                    <ul className="space-y-1 text-zinc-300">
                      {(activeDay.cooldown ?? []).map((c, i) => (
                        <li key={i}>• {c}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>
        </article>
      )}
    </div>
  )
}
