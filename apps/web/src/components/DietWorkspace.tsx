import { useMemo, useState } from 'react'
import {
  ArrowLeft,
  CalendarCheck2,
  CalendarDays,
  CalendarX2,
  Check,
  CheckSquare,
  ChefHat,
  Clock,
  Droplets,
  Dumbbell,
  Flame,
  Loader2,
  Play,
  Share2,
  ShoppingBasket,
  Sparkles,
  Square,
  Trash2,
  UtensilsCrossed,
  X,
} from 'lucide-react'
import { api, type DietMeal, type DietPlan, type WorkoutPlan } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { SpeakButton } from './SpeakButton'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface DietWorkspaceProps {
  plans: DietPlan[]
  onPlansChange: (nextPlans: DietPlan[]) => void
  onOpenCalendar: () => void
  onBack: () => void
  embedded?: boolean
  onWorkoutCreated?: (workoutPlan: WorkoutPlan) => void
}

const SLOT_EMOJI: Record<string, string> = {
  breakfast: '🍳',
  morning_snack: '🍎',
  lunch: '🥗',
  afternoon_snack: '🥜',
  dinner: '🍽️',
  evening_snack: '🍵',
}

export function DietWorkspace({
  plans,
  onPlansChange,
  onOpenCalendar,
  onBack,
  embedded = false,
  onWorkoutCreated,
}: DietWorkspaceProps) {
  const { t } = useI18n()

  // Builder form state
  const [prompt, setPrompt] = useState('')
  const [daysCount, setDaysCount] = useState<number>(3)
  const [kcalInput, setKcalInput] = useState('')
  const [startDate, setStartDate] = useState('')
  const [attachToCalendar, setAttachToCalendar] = useState(true)
  const [creating, setCreating] = useState(false)
  const [matchingWorkout, setMatchingWorkout] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Viewer state
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(plans[0]?.id || null)
  const [activeDayIdx, setActiveDayIdx] = useState(0)
  const [viewTab, setViewTab] = useState<'meals' | 'grocery'>('meals')
  const [busyPlanId, setBusyPlanId] = useState<string | null>(null)
  const [sharedId, setSharedId] = useState<string | null>(null)

  const selectedPlan = useMemo(
    () => plans.find((p) => p.id === selectedPlanId) || plans[0] || null,
    [plans, selectedPlanId],
  )

  const activeDay = selectedPlan?.days?.[activeDayIdx] || selectedPlan?.days?.[0] || null

  const slotLabel = (slot: DietMeal['slot']) => {
    const map: Record<string, string> = {
      breakfast: t('diet_slot_breakfast'),
      morning_snack: t('diet_slot_morning_snack'),
      lunch: t('diet_slot_lunch'),
      afternoon_snack: t('diet_slot_afternoon_snack'),
      dinner: t('diet_slot_dinner'),
      evening_snack: t('diet_slot_evening_snack'),
    }
    return map[slot || 'lunch'] || slot
  }

  const upsertPlan = (saved: DietPlan) => {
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
      const kcalNum = kcalInput.trim() ? Number(kcalInput.trim()) : undefined
      const res = await api.createDietPlan({
        prompt: trimmed,
        days_count: daysCount,
        daily_calories: kcalNum && kcalNum >= 900 && kcalNum <= 6000 ? kcalNum : undefined,
        start_date: startDate || undefined,
        attach_to_calendar: attachToCalendar,
      })
      upsertPlan(res.plan)
      setActiveDayIdx(0)
      setViewTab('meals')
      setPrompt('')
      setNotice(res.agent_reply)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to build diet plan')
    } finally {
      setCreating(false)
    }
  }

  const handleAttachCalendar = async (plan: DietPlan) => {
    setBusyPlanId(plan.id)
    setErrorMsg(null)
    try {
      const res = await api.attachDietCalendar(plan.id, startDate || undefined)
      upsertPlan(res.plan)
      setNotice(res.agent_reply)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not attach to calendar')
    } finally {
      setBusyPlanId(null)
    }
  }

  const handleDetachCalendar = async (plan: DietPlan) => {
    setBusyPlanId(plan.id)
    setErrorMsg(null)
    try {
      const res = await api.detachDietCalendar(plan.id)
      upsertPlan(res.plan)
      setNotice(res.agent_reply)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not detach from calendar')
    } finally {
      setBusyPlanId(null)
    }
  }

  const handleToggleGrocery = async (plan: DietPlan, itemId: string) => {
    const curList = plan.grocery_list ?? []
    const optimistic: DietPlan = {
      ...plan,
      grocery_list: curList.map((g) => (g.id === itemId ? { ...g, checked: !g.checked } : g)),
    }
    upsertPlan(optimistic)
    try {
      const updated = await api.toggleDietGrocery(plan.id, itemId)
      upsertPlan(updated)
    } catch {
      upsertPlan(plan)
    }
  }

  const handleShare = async (plan: DietPlan) => {
    setBusyPlanId(plan.id)
    try {
      const res = await api.createShare('diet', plan.id)
      await navigator.clipboard.writeText(res.share_url).catch(() => {})
      setSharedId(plan.id)
      setTimeout(() => setSharedId((cur) => (cur === plan.id ? null : cur)), 2600)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not share diet plan')
    } finally {
      setBusyPlanId(null)
    }
  }

  const handleDelete = async (plan: DietPlan) => {
    setBusyPlanId(plan.id)
    try {
      await api.deleteDietPlan(plan.id, true)
      const remaining = plans.filter((p) => p.id !== plan.id)
      onPlansChange(remaining)
      setSelectedPlanId(remaining[0]?.id || null)
      setActiveDayIdx(0)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not delete diet plan')
    } finally {
      setBusyPlanId(null)
    }
  }

  const handleMatchWorkout = async (plan: DietPlan) => {
    if (matchingWorkout) return
    setMatchingWorkout(true)
    setErrorMsg(null)
    try {
      const res = await api.matchWorkoutFromDiet(plan.id)
      onWorkoutCreated?.(res.plan)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not build matching workout split')
    } finally {
      setMatchingWorkout(false)
    }
  }

  const presets = [
    { label: t('diet_preset_1_label'), text: t('diet_preset_1_text'), days: 3 },
    { label: t('diet_preset_2_label'), text: t('diet_preset_2_text'), days: 5 },
    { label: t('diet_preset_3_label'), text: t('diet_preset_3_text'), days: 3 },
  ]

  const groupedGroceries = useMemo(() => {
    const groups: Record<string, NonNullable<DietPlan['grocery_list']>> = {}
    for (const item of selectedPlan?.grocery_list ?? []) {
      const cat = item.category || 'General'
      if (!groups[cat]) groups[cat] = []
      groups[cat].push(item)
    }
    return Object.entries(groups)
  }, [selectedPlan])

  return (
    <div className="min-w-0 space-y-5">
      {/* Header (hidden when embedded inside Unified BodyStudio) */}
      {!embedded && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <UtensilsCrossed className="h-4 w-4 text-emerald-300" />
              <h2
                className="text-2xl tracking-tight text-[#F4F2EC]"
                style={{ fontFamily: 'var(--font-serif)' }}
              >
                {t('diet_title')}
              </h2>
              <span className="rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2 py-0.5 font-mono text-[10px] text-emerald-200">
                gpt-6-luna
              </span>
            </div>
            <p className="mt-0.5 text-xs text-zinc-400">{t('diet_subtitle')}</p>
          </div>

          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:border-white/20 hover:text-white"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>{t('notes_back_stage')}</span>
          </button>
        </div>
      )}

      {/* Diet Plan Builder Card */}
      <div className="rounded-2xl border border-emerald-400/20 bg-[#12151D] p-4 shadow-lg shadow-black/25 sm:p-5">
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
          placeholder={t('diet_prompt_ph')}
          className="w-full resize-none rounded-xl border border-white/[0.08] bg-[#0B0C0F]/85 p-3 text-sm leading-relaxed text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-emerald-400/45"
        />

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
              className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-emerald-400/40 hover:bg-emerald-400/10 hover:text-emerald-100"
            >
              {p.label}
            </button>
          ))}
        </div>

        {/* Controls Row */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2.5 border-t border-white/[0.06] pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <VoiceRecorderButton
              variant="pill"
              disabled={creating}
              onTranscript={(spoken) =>
                setPrompt((prev) => (prev.trim() ? `${prev.trim()} ${spoken}` : spoken))
              }
              onError={(msg) => setErrorMsg(msg)}
            />

            {/* Days pill selector */}
            <div className="inline-flex items-center rounded-full border border-white/[0.08] bg-[#0B0C0F] p-0.5 text-[11px]">
              {[1, 3, 5, 7].map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setDaysCount(d)}
                  className={`rounded-full px-2.5 py-1 font-mono transition ${
                    daysCount === d
                      ? 'bg-emerald-400/20 font-semibold text-emerald-200'
                      : 'text-zinc-500 hover:text-zinc-300'
                  }`}
                >
                  {d}d
                </button>
              ))}
            </div>

            <input
              type="number"
              min={900}
              max={6000}
              step={50}
              value={kcalInput}
              onChange={(e) => setKcalInput(e.target.value)}
              placeholder={t('diet_kcal_ph')}
              className="w-28 rounded-full border border-white/[0.08] bg-[#0B0C0F] px-3 py-1.5 font-mono text-[11px] text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-emerald-400/45"
            />

            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="rounded-full border border-white/[0.08] bg-[#0B0C0F] px-3 py-1.5 font-mono text-[11px] text-zinc-200 outline-none focus:border-emerald-400/45"
            />

            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-white/[0.08] bg-[#0B0C0F] px-3 py-1.5 text-[11px] text-zinc-300">
              <input
                type="checkbox"
                checked={attachToCalendar}
                onChange={(e) => setAttachToCalendar(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
              <span>{t('diet_auto_cal')}</span>
            </label>
          </div>

          <button
            type="button"
            disabled={!prompt.trim() || creating}
            onClick={() => void handleGenerate()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {creating ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>{t('diet_building')}</span>
              </>
            ) : (
              <>
                <Sparkles className="h-3.5 w-3.5" />
                <span>{t('diet_build_btn')}</span>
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

      {/* Saved Diet Plans Switcher */}
      {plans.length > 1 && (
        <div className="flex items-center gap-2 overflow-x-auto pb-1">
          {plans.map((p) => {
            const active = selectedPlan?.id === p.id
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setSelectedPlanId(p.id)
                  setActiveDayIdx(0)
                }}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? 'border-emerald-400/45 bg-emerald-400/15 text-emerald-100'
                    : 'border-white/[0.08] bg-white/[0.02] text-zinc-400 hover:text-zinc-200'
                }`}
              >
                <UtensilsCrossed className="h-3 w-3" />
                <span className="max-w-[180px] truncate">{p.title}</span>
                <span className="font-mono text-[10px] opacity-75">{p.days_count}d</span>
              </button>
            )
          })}
        </div>
      )}

      {/* Selected Diet Plan Details */}
      {!selectedPlan ? (
        <div className="rounded-2xl border border-dashed border-white/[0.09] bg-[#101218]/60 p-8 text-center">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-emerald-400/25 bg-emerald-400/10 text-emerald-300">
            <ChefHat className="h-5 w-5" />
          </div>
          <h3
            className="mt-3.5 text-xl text-[#F4F2EC]"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {t('diet_empty_title')}
          </h3>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
            {t('diet_empty_body')}
          </p>
        </div>
      ) : (
        <article className="overflow-hidden rounded-2xl border border-white/[0.09] bg-[#12151D]">
          <div className="h-[3px] w-full bg-gradient-to-r from-emerald-400 via-amber-300/70 to-transparent" />
          <div className="p-5 sm:p-6">
            {/* Plan Title & Action Bar */}
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-emerald-200">
                    {selectedPlan.days_count} {t('diet_days_label')} · {selectedPlan.start_date}
                  </span>
                  {selectedPlan.calendar_attached && (
                    <button
                      type="button"
                      onClick={onOpenCalendar}
                      className="inline-flex items-center gap-1 rounded-full border border-amber-300/30 bg-amber-300/10 px-2.5 py-0.5 font-mono text-[10px] text-amber-200 hover:bg-amber-300/20"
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
                {onWorkoutCreated && (
                  <button
                    type="button"
                    disabled={matchingWorkout}
                    onClick={() => void handleMatchWorkout(selectedPlan)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-amber-300/40 bg-amber-300/15 px-3 py-1.5 text-xs font-semibold text-amber-100 transition hover:bg-amber-300/25 disabled:opacity-50"
                  >
                    {matchingWorkout ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Dumbbell className="h-3.5 w-3.5 text-amber-300" />
                    )}
                    <span>
                      {matchingWorkout ? t('diet_matching_workout') : t('diet_match_workout')}
                    </span>
                  </button>
                )}

                <SpeakButton
                  text={`${selectedPlan.title}. ${selectedPlan.summary}. ${selectedPlan.hydration_tip || ''}`}
                  compact
                />

                {selectedPlan.calendar_attached ? (
                  <button
                    type="button"
                    disabled={busyPlanId === selectedPlan.id}
                    onClick={() => void handleDetachCalendar(selectedPlan)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs text-zinc-300 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-50"
                  >
                    <CalendarX2 className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">{t('diet_detach_cal')}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={busyPlanId === selectedPlan.id}
                    onClick={() => void handleAttachCalendar(selectedPlan)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-amber-300/40 bg-amber-300/15 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-300/25 disabled:opacity-50"
                  >
                    <CalendarCheck2 className="h-3.5 w-3.5 text-amber-300" />
                    <span>{t('diet_attach_cal')}</span>
                  </button>
                )}

                <button
                  type="button"
                  disabled={busyPlanId === selectedPlan.id}
                  onClick={() => void handleShare(selectedPlan)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1.5 text-xs text-zinc-200 transition hover:border-amber-300/40 hover:text-amber-100 disabled:opacity-50"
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
                  className="rounded-full border border-white/10 bg-white/[0.04] p-1.5 text-zinc-400 transition hover:border-rose-400/40 hover:text-rose-300"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {/* Daily Macro Targets Strip */}
            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded-xl border border-amber-300/20 bg-amber-300/[0.05] px-3 py-2.5">
                <p className="font-mono text-[10px] uppercase text-amber-200/80">Calories</p>
                <p className="mt-0.5 flex items-center gap-1 font-mono text-base font-semibold text-[#F4F2EC]">
                  <Flame className="h-3.5 w-3.5 text-amber-300" />
                  {selectedPlan.daily_calories_target} kcal
                </p>
              </div>
              <div className="rounded-xl border border-emerald-400/20 bg-emerald-400/[0.05] px-3 py-2.5">
                <p className="font-mono text-[10px] uppercase text-emerald-200/80">Protein</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-[#F4F2EC]">
                  {selectedPlan.daily_protein_g}g
                </p>
              </div>
              <div className="rounded-xl border border-sky-400/20 bg-sky-400/[0.05] px-3 py-2.5">
                <p className="font-mono text-[10px] uppercase text-sky-200/80">Carbs</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-[#F4F2EC]">
                  {selectedPlan.daily_carbs_g}g
                </p>
              </div>
              <div className="rounded-xl border border-violet-400/20 bg-violet-400/[0.05] px-3 py-2.5">
                <p className="font-mono text-[10px] uppercase text-violet-200/80">Fat</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-[#F4F2EC]">
                  {selectedPlan.daily_fat_g}g
                </p>
              </div>
            </div>

            {selectedPlan.hydration_tip && (
              <div className="mt-3 flex items-start gap-2 rounded-xl border border-sky-400/20 bg-sky-400/[0.05] px-3.5 py-2.5 text-xs text-sky-100">
                <Droplets className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-300" />
                <span>{selectedPlan.hydration_tip}</span>
              </div>
            )}

            {/* Schedule vs Grocery Tabs */}
            <div className="mt-5 flex items-center gap-1 rounded-xl border border-white/[0.07] bg-[#0B0C0F] p-1">
              <button
                type="button"
                onClick={() => setViewTab('meals')}
                className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-medium transition ${
                  viewTab === 'meals' ? 'bg-white/[0.09] text-[#F4F2EC]' : 'text-zinc-500 hover:text-zinc-300'
                }`}
              >
                <UtensilsCrossed className="h-3.5 w-3.5" />
                <span>{t('diet_tab_meals')}</span>
              </button>
              <button
                type="button"
                onClick={() => setViewTab('grocery')}
                className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-medium transition ${
                  viewTab === 'grocery' ? 'bg-white/[0.09] text-[#F4F2EC]' : 'text-zinc-500 hover:text-zinc-300'
                }`}
              >
                <ShoppingBasket className="h-3.5 w-3.5" />
                <span>{t('diet_tab_grocery')}</span>
                <span className="font-mono text-[10px] text-zinc-400">
                  ({(selectedPlan.grocery_list ?? []).filter((g) => g.checked).length}/
                  {(selectedPlan.grocery_list ?? []).length})
                </span>
              </button>
            </div>

            {/* MEALS SCHEDULE VIEW */}
            {viewTab === 'meals' && (
              <div className="mt-4 space-y-4">
                {/* Day Tabs */}
                <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
                  {(selectedPlan.days ?? []).map((day, idx) => (
                    <button
                      key={day.day_number}
                      type="button"
                      onClick={() => setActiveDayIdx(idx)}
                      className={`shrink-0 rounded-xl border px-3 py-2 text-left transition ${
                        activeDayIdx === idx
                          ? 'border-emerald-400/50 bg-emerald-400/15 text-emerald-100'
                          : 'border-white/[0.08] bg-[#0B0C0F]/70 text-zinc-400 hover:text-zinc-200'
                      }`}
                    >
                      <p className="font-mono text-[10px] uppercase">
                        Day {day.day_number} · {day.date_iso.slice(5)}
                      </p>
                      <p className="mt-0.5 font-mono text-[11px] font-semibold">
                        {day.total_calories} kcal
                      </p>
                    </button>
                  ))}
                </div>

                {activeDay && (
                  <div className="space-y-3.5">
                    {activeDay.theme && (
                      <p className="font-mono text-[11px] uppercase tracking-wider text-amber-200/85">
                        ✨ {activeDay.theme}
                      </p>
                    )}

                    {(activeDay.meals ?? []).map((meal) => (
                      <div
                        key={meal.id}
                        className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#0D1016] p-4 sm:p-5"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="inline-flex items-center gap-1 rounded-full border border-amber-300/30 bg-amber-300/12 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-amber-200">
                                <Clock className="h-3 w-3" />
                                {meal.time_local}
                              </span>
                              <span className="text-xs font-medium text-zinc-300">
                                {SLOT_EMOJI[meal.slot || 'lunch'] || '🍽️'} {slotLabel(meal.slot)}
                              </span>
                              <span className="font-mono text-[10px] text-zinc-500">
                                ⏱ {meal.prep_mins}m
                              </span>
                              {meal.calendar_event_id && (
                                <span className="rounded-full bg-emerald-400/12 px-2 py-0.5 font-mono text-[9px] text-emerald-300">
                                  ✓ Calendar
                                </span>
                              )}
                            </div>

                            <h4
                              className="mt-2 break-words text-xl text-[#F4F2EC]"
                              style={{ fontFamily: 'var(--font-serif)' }}
                            >
                              {meal.name}
                            </h4>

                            <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px]">
                              <span className="rounded-md bg-amber-300/10 px-2 py-0.5 text-amber-200">
                                {meal.calories} kcal
                              </span>
                              <span className="rounded-md bg-emerald-400/10 px-2 py-0.5 text-emerald-200">
                                P {meal.protein_g}g
                              </span>
                              <span className="rounded-md bg-sky-400/10 px-2 py-0.5 text-sky-200">
                                C {meal.carbs_g}g
                              </span>
                              <span className="rounded-md bg-violet-400/10 px-2 py-0.5 text-violet-200">
                                F {meal.fat_g}g
                              </span>
                            </div>
                          </div>

                          {/* Real YouTube Cooking Tutorial Button */}
                          {meal.youtube_url && (
                            <a
                              href={meal.youtube_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={meal.youtube_title || t('diet_watch_youtube')}
                              className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-100 transition hover:bg-rose-500/25"
                            >
                              <Play className="h-3.5 w-3.5 fill-rose-400 text-rose-400" />
                              <span>{t('diet_watch_youtube')}</span>
                            </a>
                          )}
                        </div>

                        {/* Ingredients & Recipe Steps Grid */}
                        <div className="mt-4 grid gap-4 border-t border-white/[0.06] pt-4 sm:grid-cols-2">
                          <div>
                            <p className="mb-2 font-mono text-[10px] uppercase tracking-wider text-amber-200/85">
                              {t('diet_ingredients')}
                            </p>
                            <ul className="space-y-1 text-xs text-zinc-300">
                              {(meal.ingredients ?? []).map((ing, i) => (
                                <li key={i} className="flex items-start gap-2">
                                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400/80" />
                                  <span className="min-w-0 flex-1 break-words">{ing}</span>
                                </li>
                              ))}
                            </ul>
                          </div>

                          <div>
                            <p className="mb-2 font-mono text-[10px] uppercase tracking-wider text-emerald-300/90">
                              {t('diet_recipe_steps')}
                            </p>
                            <ol className="space-y-1.5 text-xs leading-relaxed text-zinc-300">
                              {(meal.recipe_steps ?? []).map((step, i) => (
                                <li key={i} className="flex items-start gap-2">
                                  <span className="shrink-0 font-mono text-[10px] font-semibold text-emerald-300">
                                    {i + 1}.
                                  </span>
                                  <span className="min-w-0 flex-1 break-words">{step}</span>
                                </li>
                              ))}
                            </ol>
                          </div>
                        </div>

                        {meal.chef_tip && (
                          <div className="mt-3.5 rounded-xl border border-amber-300/15 bg-amber-300/[0.04] px-3 py-2 text-xs text-amber-100/90">
                            <span className="font-mono text-[10px] uppercase text-amber-300">
                              {t('diet_chef_tip')}:{' '}
                            </span>
                            {meal.chef_tip}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* GROCERY LIST VIEW */}
            {viewTab === 'grocery' && (
              <div className="mt-4 grid gap-3.5 sm:grid-cols-2">
                {groupedGroceries.map(([category, items]) => (
                  <div
                    key={category}
                    className="rounded-xl border border-white/[0.08] bg-[#0D1016] p-4"
                  >
                    <p className="mb-2.5 font-mono text-[10px] uppercase tracking-wider text-amber-200">
                      {category}
                    </p>
                    <ul className="space-y-1.5">
                      {items.map((item) => (
                        <li key={item.id}>
                          <button
                            type="button"
                            onClick={() => void handleToggleGrocery(selectedPlan, item.id)}
                            className="flex w-full items-start gap-2 rounded-lg px-1.5 py-1 text-left text-xs transition hover:bg-white/[0.04]"
                          >
                            {item.checked ? (
                              <CheckSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                            ) : (
                              <Square className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-500" />
                            )}
                            <span
                              className={`min-w-0 flex-1 ${
                                item.checked ? 'text-zinc-500 line-through' : 'text-zinc-200'
                              }`}
                            >
                              {item.name}
                            </span>
                            {item.amount && (
                              <span className="shrink-0 font-mono text-[10px] text-zinc-400">
                                {item.amount}
                              </span>
                            )}
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            )}
          </div>
        </article>
      )}
    </div>
  )
}
