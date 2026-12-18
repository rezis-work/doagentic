import { useCallback, useEffect, useState } from 'react'
import {
  Bell,
  BellOff,
  CalendarDays,
  CalendarPlus,
  Check,
  Droplets,
  Flame,
  Loader2,
  Minus,
  Plus,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import {
  api,
  type HydrationDayLog,
  type HydrationPlan,
} from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface WaterWorkspaceProps {
  onOpenCalendar: () => void
}

export function WaterWorkspace({ onOpenCalendar }: WaterWorkspaceProps) {
  const { lang } = useI18n()
  const isKa = lang === 'ka'

  const [loading, setLoading] = useState(true)
  const [plan, setPlan] = useState<HydrationPlan | null>(null)
  const [todayLog, setTodayLog] = useState<HydrationDayLog | null>(null)
  const [recentLogs, setRecentLogs] = useState<HydrationDayLog[]>([])
  const [streakDays, setStreakDays] = useState(0)

  const [editingProfile, setEditingProfile] = useState(false)
  const [prompt, setPrompt] = useState('')
  const [weightKg, setWeightKg] = useState('')
  const [heightCm, setHeightCm] = useState('')
  const [age, setAge] = useState('')
  const [activityLevel, setActivityLevel] = useState('moderate')
  const [healthConditions, setHealthConditions] = useState('')
  const [wakeTime, setWakeTime] = useState('07:30')
  const [sleepTime, setSleepTime] = useState('23:00')
  const [scheduleSpan, setScheduleSpan] = useState<'month' | 'year'>('month')
  const [attachCalendar, setAttachCalendar] = useState(true)

  const [building, setBuilding] = useState(false)
  const [extending, setExtending] = useState<'month' | 'year' | null>(null)
  const [loggingBusy, setLoggingBusy] = useState(false)
  const [agentCmd, setAgentCmd] = useState('')
  const [agentBusy, setAgentBusy] = useState(false)
  const [banner, setBanner] = useState<string | null>(null)
  const [errMsg, setErrMsg] = useState<string | null>(null)

  const applySnapshot = useCallback(
    (snap: {
      plan?: HydrationPlan | null
      today_log: HydrationDayLog
      recent_logs?: HydrationDayLog[]
      streak_days?: number
    }) => {
      const p = snap.plan ?? null
      setPlan(p)
      setTodayLog(snap.today_log)
      setRecentLogs(snap.recent_logs ?? [])
      setStreakDays(snap.streak_days ?? 0)
      if (p) {
        if (p.weight_kg) setWeightKg(String(p.weight_kg))
        if (p.height_cm) setHeightCm(String(p.height_cm))
        if (p.age) setAge(String(p.age))
        if (p.activity_level) setActivityLevel(p.activity_level)
        if (p.health_conditions) setHealthConditions(p.health_conditions)
        if (p.wake_time) setWakeTime(p.wake_time)
        if (p.sleep_time) setSleepTime(p.sleep_time)
        setScheduleSpan(p.schedule_span === 'year' ? 'year' : 'month')
      }
    },
    [],
  )

  const loadSnapshot = useCallback(async () => {
    setLoading(true)
    setErrMsg(null)
    try {
      const snap = await api.getHydration()
      applySnapshot(snap)
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Failed to load hydration coach')
    } finally {
      setLoading(false)
    }
  }, [applySnapshot])

  useEffect(() => {
    void loadSnapshot()
  }, [loadSnapshot])

  const handleCreatePlan = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!prompt.trim() && !weightKg) {
      setErrMsg(
        isKa
          ? 'ჩაწერე შენი წონა, სიმაღლე, ასაკი ან აღწერე შენი მონაცემები.'
          : 'Describe your weight, height, age & health notes (or fill in weight below).',
      )
      return
    }
    setBuilding(true)
    setErrMsg(null)
    setBanner(null)
    try {
      const res = await api.createHydrationPlan({
        prompt: prompt.trim(),
        weight_kg: weightKg ? Number(weightKg) : null,
        height_cm: heightCm ? Number(heightCm) : null,
        age: age ? parseInt(age, 10) : null,
        activity_level: activityLevel || null,
        health_conditions: healthConditions.trim() || null,
        wake_time: wakeTime || null,
        sleep_time: sleepTime || null,
        schedule_span: scheduleSpan,
        attach_to_calendar: attachCalendar,
      })
      applySnapshot(res)
      setEditingProfile(false)
      setBanner(res.agent_reply || (isKa ? '💧 წყლის გეგმა მზადაა!' : '💧 Hydration plan ready!'))
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not create hydration plan')
    } finally {
      setBuilding(false)
    }
  }

  const handleExtend = async (mode: 'month' | 'year') => {
    setExtending(mode)
    setErrMsg(null)
    try {
      const res = await api.extendHydration(mode, true)
      applySnapshot(res)
      setBanner(res.agent_reply || (isKa ? 'გეგმა გაგრძელდა!' : 'Schedule extended!'))
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not extend hydration schedule')
    } finally {
      setExtending(null)
    }
  }

  const handleSyncCalendarCups = async () => {
    setLoggingBusy(true)
    setErrMsg(null)
    try {
      const res = await api.syncHydrationCalendar()
      applySnapshot(res)
      setBanner(
        res.agent_reply ||
          (isKa
            ? '📅 კალენდარში ყველა ჭიქის საათი დაემატა (10 წთ ადრე შეხსენებით)!'
            : '📅 Synced every cup hour to Calendar (10m-before alerts)!'),
      )
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not sync calendar cups')
    } finally {
      setLoggingBusy(false)
    }
  }

  const handleLog = async (payload: { slot_id?: string; add_ml?: number }) => {
    setLoggingBusy(true)
    try {
      const snap = await api.logWater(payload)
      applySnapshot(snap)
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not log water')
    } finally {
      setLoggingBusy(false)
    }
  }

  const handleAgentCommand = async (customCmd?: string) => {
    const text = (customCmd ?? agentCmd).trim()
    if (!text) return
    setAgentBusy(true)
    setErrMsg(null)
    try {
      const res = await api.hydrationAgentCommand(text)
      applySnapshot(res)
      setAgentCmd('')
      setBanner(res.agent_reply || (isKa ? 'განახლდა!' : 'Updated!'))
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not apply instruction')
    } finally {
      setAgentBusy(false)
    }
  }

  const handleToggleReminders = async () => {
    if (!plan) return
    setLoggingBusy(true)
    try {
      const snap = await api.toggleHydrationReminders(!plan.push_reminders_enabled)
      applySnapshot(snap)
      setBanner(
        !plan.push_reminders_enabled
          ? isKa
            ? '🔔 წყლის push შეხსენებები ჩართულია!'
            : '🔔 Exact-time water push reminders enabled!'
          : isKa
            ? '🔕 წყლის push შეხსენებები შეჩერებულია.'
            : '🔕 Water push reminders paused.',
      )
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not update reminders')
    } finally {
      setLoggingBusy(false)
    }
  }

  const handleResetPlan = async () => {
    setLoggingBusy(true)
    try {
      await api.deleteHydrationPlan()
      setPlan(null)
      setEditingProfile(true)
      setBanner(isKa ? 'წყლის გეგმა წაიშალა — შეგიძლია ახალი შექმნა.' : 'Hydration plan reset.')
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not delete plan')
    } finally {
      setLoggingBusy(false)
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12 text-sky-300">
        <Loader2 className="h-5 w-5 animate-spin" />
      </div>
    )
  }

  const targetMl = plan?.daily_target_ml ?? todayLog?.target_ml ?? 2500
  const loggedMl = todayLog?.total_ml ?? 0
  const pct = Math.min(100, Math.round((loggedMl / Math.max(1, targetMl)) * 100))
  const completedIds = new Set(todayLog?.completed_slot_ids ?? [])

  return (
    <div className="space-y-4">
      {banner && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-sky-400/35 bg-sky-400/10 px-3.5 py-2.5 text-xs text-sky-100">
          <span>{banner}</span>
          <button type="button" onClick={() => setBanner(null)} className="text-sky-300/70 hover:text-white">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      {errMsg && (
        <div className="rounded-xl border border-rose-400/35 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
          {errMsg}
        </div>
      )}

      {/* ---------- PROFILE BUILDER (First Time OR Edit Mode) ---------- */}
      {(!plan || editingProfile) && (
        <form
          onSubmit={(e) => void handleCreatePlan(e)}
          className="space-y-4 rounded-2xl border border-sky-400/25 bg-gradient-to-br from-[#0F1724] via-[#121620] to-[#0E1118] p-4 sm:p-5"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-sky-400/35 bg-sky-400/15 text-sky-200">
                <Droplets className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-base font-semibold text-[#F4F2EC]">
                  {isKa ? 'წყლის აგენტი · პერსონალური გათვლა' : 'Drink Water Agent · Personal Hydration Plan'}
                </h3>
                <p className="text-xs text-zinc-400">
                  {isKa
                    ? 'მოუყევი შენი წონა, სიმაღლე, ასაკი, ვარჯიში და ჯანმრთელობის მდგომარეობა — აგენტი გამოთვლის ლიტრაჟს და დაგიგეგმავს.'
                    : 'Describe your weight, height, age, activity & any health conditions — your agent computes exact daily liters & schedules every glass.'}
                </p>
              </div>
            </div>
            {plan && (
              <button
                type="button"
                onClick={() => setEditingProfile(false)}
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          {/* Natural Language + Voice Box */}
          <div>
            <label className="mb-1.5 block font-mono text-[10px] uppercase tracking-widest text-sky-300/90">
              {isKa ? 'აღწერე შენი მონაცემები (ტექსტით ან ხმით)' : 'Tell Your Agent About Yourself (Type or Speak)'}
            </label>
            <div className="flex items-start gap-2">
              <textarea
                rows={3}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder={
                  isKa
                    ? 'მაგ: ვარ 29 წლის, 82 კგ, 181 სმ, ვვარჯიშობ კვირაში 4-ჯერ, ვსვამ 2 ყავას, ვიღვიძებ 08:00-ზე, ჯანმრთელობის პრობლემა არ მაქვს. დამიგეგმე 1 თვით...'
                    : 'e.g. 29 years old, 82kg, 181cm, lift weights 4x/week, drink 2 coffees, wake at 08:00, no kidney or heart issues. Schedule for 1 month...'
                }
                className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#0B0D13] px-3.5 py-2.5 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-sky-400/50"
              />
              <VoiceRecorderButton
                disabled={building}
                onTranscript={(txt) => setPrompt((prev) => (prev ? `${prev} ${txt}` : txt))}
              />
            </div>
          </div>

          {/* Quick Biometric Inputs (Optional — AI extracts from prompt too!) */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase text-zinc-400">
                {isKa ? 'წონა (კგ)' : 'Weight (kg)'}
              </label>
              <input
                type="number"
                step="0.5"
                value={weightKg}
                onChange={(e) => setWeightKg(e.target.value)}
                placeholder="78"
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3 py-2 text-xs text-[#F4F2EC] outline-none focus:border-sky-400/50"
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase text-zinc-400">
                {isKa ? 'სიმაღლე (სმ)' : 'Height (cm)'}
              </label>
              <input
                type="number"
                value={heightCm}
                onChange={(e) => setHeightCm(e.target.value)}
                placeholder="178"
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3 py-2 text-xs text-[#F4F2EC] outline-none focus:border-sky-400/50"
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase text-zinc-400">
                {isKa ? 'ასაკი' : 'Age'}
              </label>
              <input
                type="number"
                value={age}
                onChange={(e) => setAge(e.target.value)}
                placeholder="29"
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3 py-2 text-xs text-[#F4F2EC] outline-none focus:border-sky-400/50"
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase text-zinc-400">
                {isKa ? 'აქტიურობა' : 'Activity'}
              </label>
              <select
                value={activityLevel}
                onChange={(e) => setActivityLevel(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-2.5 py-2 text-xs text-[#F4F2EC] outline-none focus:border-sky-400/50"
              >
                <option value="sedentary">{isKa ? 'მჯდომარე' : 'Sedentary'}</option>
                <option value="light">{isKa ? 'მსუბუქი' : 'Light'}</option>
                <option value="moderate">{isKa ? 'საშუალო' : 'Moderate'}</option>
                <option value="active">{isKa ? 'აქტიური (დარბაზი)' : 'Active (Gym)'}</option>
                <option value="athlete">{isKa ? 'სპორტსმენი' : 'Athlete'}</option>
              </select>
            </div>
          </div>

          <div className="grid gap-2.5 sm:grid-cols-3">
            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase text-zinc-400">
                {isKa ? 'გაღვიძება / ძილი' : 'Wake / Sleep'}
              </label>
              <div className="flex items-center gap-1.5">
                <input
                  type="time"
                  value={wakeTime}
                  onChange={(e) => setWakeTime(e.target.value)}
                  className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-2.5 py-2 text-xs text-[#F4F2EC] outline-none"
                />
                <span className="text-zinc-500">→</span>
                <input
                  type="time"
                  value={sleepTime}
                  onChange={(e) => setSleepTime(e.target.value)}
                  className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-2.5 py-2 text-xs text-[#F4F2EC] outline-none"
                />
              </div>
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block font-mono text-[10px] uppercase text-zinc-400">
                {isKa ? 'ჯანმრთელობის მდგომარეობა / შენიშვნა' : 'Health Conditions / Medications (optional)'}
              </label>
              <input
                type="text"
                value={healthConditions}
                onChange={(e) => setHealthConditions(e.target.value)}
                placeholder={
                  isKa
                    ? 'მაგ: არ მაქვს, ან თირკმელი / წნევა / ორსულობა / შაკიკი...'
                    : 'e.g. None, or kidney/heart, migraines, high BP, pregnancy, caffeine...'
                }
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3 py-2 text-xs text-[#F4F2EC] outline-none focus:border-sky-400/50"
              />
            </div>
          </div>

          {/* Schedule Horizon: 1 Month vs Full Year */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#0B0E15] p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[10px] uppercase text-zinc-400">
                {isKa ? 'ხანგრძლივობა:' : 'Schedule Span:'}
              </span>
              <button
                type="button"
                onClick={() => setScheduleSpan('month')}
                className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                  scheduleSpan === 'month'
                    ? 'bg-sky-400/20 text-sky-100 ring-1 ring-sky-400/45'
                    : 'bg-white/[0.04] text-zinc-400 hover:text-white'
                }`}
              >
                {isKa ? '1 თვე (30 დღე)' : '1 Month (30d)'}
              </button>
              <button
                type="button"
                onClick={() => setScheduleSpan('year')}
                className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                  scheduleSpan === 'year'
                    ? 'bg-sky-400/20 text-sky-100 ring-1 ring-sky-400/45'
                    : 'bg-white/[0.04] text-zinc-400 hover:text-white'
                }`}
              >
                {isKa ? 'მთელი წელი (365 დღე)' : 'Full Year (365d)'}
              </button>
            </div>

            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={attachCalendar}
                onChange={(e) => setAttachCalendar(e.target.checked)}
                className="h-3.5 w-3.5 accent-sky-400"
              />
              <span>{isKa ? 'კალენდარში დამატება + Push' : 'Attach to Calendar + Push Alerts'}</span>
            </label>
          </div>

          <button
            type="submit"
            disabled={building}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-sky-400 px-4 py-2.5 text-sm font-semibold text-zinc-950 transition hover:bg-sky-300 disabled:opacity-50"
          >
            {building ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            <span>
              {building
                ? isKa
                  ? 'ვითვლი წყლის ნორმას და განრიგს...'
                  : 'Calculating daily liters & schedule...'
                : isKa
                  ? 'გამოთვალე და დაგეგმე წყლის განრიგი'
                  : 'Calculate Liters & Schedule Water Plan'}
            </span>
          </button>
        </form>
      )}

      {/* ---------- ACTIVE HYDRATION DASHBOARD ---------- */}
      {plan && !editingProfile && (
        <div className="space-y-4">
          {/* Today's Hydration Hero Gauge */}
          <div className="rounded-2xl border border-sky-400/30 bg-gradient-to-br from-[#0F1B2B] via-[#121622] to-[#0E1118] p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-lg font-semibold text-[#F4F2EC]">{plan.title}</h3>
                  <span className="rounded-full border border-sky-400/35 bg-sky-400/15 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-sky-200">
                    {plan.daily_target_liters.toFixed(2)} {isKa ? 'ლ/დღე' : 'L/day'}
                  </span>
                  {streakDays > 0 && (
                    <span className="inline-flex items-center gap-1 rounded-full border border-amber-300/35 bg-amber-300/15 px-2 py-0.5 font-mono text-[10px] text-amber-200">
                      <Flame className="h-3 w-3" /> {streakDays}d
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-zinc-400">{plan.summary}</p>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={loggingBusy}
                  onClick={() => void handleToggleReminders()}
                  title={plan.push_reminders_enabled ? 'Push alerts ON' : 'Push alerts PAUSED'}
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                    plan.push_reminders_enabled
                      ? 'border-emerald-400/35 bg-emerald-400/12 text-emerald-200'
                      : 'border-white/10 bg-white/[0.04] text-zinc-400'
                  }`}
                >
                  {plan.push_reminders_enabled ? <Bell className="h-3 w-3" /> : <BellOff className="h-3 w-3" />}
                  <span>{plan.push_reminders_enabled ? 'Push ON' : 'Paused'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setEditingProfile(true)}
                  className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-white/[0.09]"
                >
                  <RefreshCw className="h-3 w-3" />
                  <span>{isKa ? 'შეცვლა' : 'Edit'}</span>
                </button>
              </div>
            </div>

            {/* Today's Liters Progress */}
            <div className="mt-4 rounded-xl border border-white/[0.08] bg-[#0A0E16] p-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <span className="font-mono text-3xl font-semibold text-sky-200">
                    {(loggedMl / 1000).toFixed(2)}
                  </span>
                  <span className="ml-1 font-mono text-sm text-zinc-400">
                    / {plan.daily_target_liters.toFixed(2)} {isKa ? 'ლ' : 'L'}
                  </span>
                  <span className="ml-2 font-mono text-xs text-zinc-500">
                    ({loggedMl.toLocaleString()} / {targetMl.toLocaleString()} ml)
                  </span>
                </div>
                <span className="font-mono text-sm font-semibold text-sky-300">{pct}%</span>
              </div>

              <div className="mt-2.5 h-3 w-full overflow-hidden rounded-full bg-white/[0.07]">
                <div
                  style={{ width: `${pct}%` }}
                  className={`h-full rounded-full transition-all duration-300 ${
                    pct >= 100
                      ? 'bg-gradient-to-r from-emerald-400 to-sky-300'
                      : 'bg-gradient-to-r from-sky-500 to-cyan-300'
                  }`}
                />
              </div>

              {/* Quick +250ml / +500ml Buttons */}
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={loggingBusy}
                  onClick={() => void handleLog({ add_ml: 250 })}
                  className="inline-flex items-center gap-1 rounded-lg bg-sky-400/20 px-3 py-1.5 font-mono text-xs font-semibold text-sky-100 transition hover:bg-sky-400/30 disabled:opacity-50"
                >
                  <Plus className="h-3.5 w-3.5" /> 250 ml
                </button>
                <button
                  type="button"
                  disabled={loggingBusy}
                  onClick={() => void handleLog({ add_ml: 500 })}
                  className="inline-flex items-center gap-1 rounded-lg bg-sky-400/20 px-3 py-1.5 font-mono text-xs font-semibold text-sky-100 transition hover:bg-sky-400/30 disabled:opacity-50"
                >
                  <Plus className="h-3.5 w-3.5" /> 500 ml
                </button>
                {loggedMl > 0 && (
                  <button
                    type="button"
                    disabled={loggingBusy}
                    onClick={() => void handleLog({ add_ml: -250 })}
                    className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1.5 font-mono text-xs text-zinc-400 hover:text-white disabled:opacity-50"
                  >
                    <Minus className="h-3 w-3" /> 250 ml
                  </button>
                )}
              </div>
            </div>

            {/* Schedule Window + 1-Tap Extend Month / Whole Year Controls */}
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.07] bg-white/[0.02] px-3.5 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-zinc-300">
                <CalendarDays className="h-3.5 w-3.5 text-sky-300" />
                <span>
                  {plan.start_date} → <strong className="text-sky-200">{plan.active_until}</strong>
                </span>
                <span className="rounded-full bg-sky-400/15 px-2 py-0.5 text-[10px] text-sky-200">
                  {plan.schedule_span === 'year'
                    ? isKa
                      ? 'მთელი წელი (365დ)'
                      : 'Full Year (365d)'
                    : isKa
                      ? '1 თვე (30დ)'
                      : '1 Month (30d)'}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={extending !== null}
                  onClick={() => void handleExtend('month')}
                  className="inline-flex items-center gap-1 rounded-lg border border-sky-400/35 bg-sky-400/15 px-2.5 py-1 text-[11px] font-semibold text-sky-100 transition hover:bg-sky-400/25 disabled:opacity-50"
                >
                  {extending === 'month' ? <Loader2 className="h-3 w-3 animate-spin" /> : <CalendarPlus className="h-3 w-3" />}
                  <span>{isKa ? 'გაგრძელება +1 თვე' : 'Extend +1 Month'}</span>
                </button>
                {plan.schedule_span !== 'year' && (
                  <button
                    type="button"
                    disabled={extending !== null}
                    onClick={() => void handleExtend('year')}
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/35 bg-emerald-400/12 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 transition hover:bg-emerald-400/25 disabled:opacity-50"
                  >
                    {extending === 'year' ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
                    <span>{isKa ? 'მთელი წლით (365დ)' : 'Whole Year (365d)'}</span>
                  </button>
                )}
                <button
                  type="button"
                  disabled={loggingBusy}
                  onClick={() => void handleSyncCalendarCups()}
                  className="inline-flex items-center gap-1 rounded-lg border border-cyan-400/30 bg-cyan-400/10 px-2.5 py-1 text-[11px] font-medium text-cyan-200 transition hover:bg-cyan-400/20 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${loggingBusy ? 'animate-spin' : ''}`} />
                  <span>{isKa ? 'ყველა ჭიქა კალენდარში' : 'Sync Every Cup'}</span>
                </button>
                <button
                  type="button"
                  onClick={onOpenCalendar}
                  className="rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-white/[0.1]"
                >
                  {isKa ? 'კალენდარი' : 'Calendar'}
                </button>
              </div>
            </div>
          </div>

          {/* Natural-Language Water Agent Bar */}
          <div className="rounded-2xl border border-white/[0.08] bg-[#12151E] p-3.5">
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={agentCmd}
                onChange={(e) => setAgentCmd(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !agentBusy) void handleAgentCommand()
                }}
                placeholder={
                  isKa
                    ? 'უთხარი წყლის აგენტს: „გააგრძელე შემდეგ თვეზე“, „მთელი წლით“, „დილის ჭიქა 09:00-ზე გადაიტანე“...'
                    : 'Tell your Water Agent: "extend for next month", "schedule whole year", "move first glass to 09:00"...'
                }
                className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#0B0D13] px-3.5 py-2 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-sky-400/50"
              />
              <VoiceRecorderButton
                disabled={agentBusy}
                onTranscript={(txt) => setAgentCmd((prev) => (prev ? `${prev} ${txt}` : txt))}
              />
              <button
                type="button"
                disabled={agentBusy || !agentCmd.trim()}
                onClick={() => void handleAgentCommand()}
                className="inline-flex shrink-0 items-center gap-1 rounded-xl bg-sky-400/20 px-3.5 py-2 text-xs font-semibold text-sky-100 transition hover:bg-sky-400/30 disabled:opacity-40"
              >
                {agentBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                <span>{isKa ? 'შეასრულე' : 'Apply'}</span>
              </button>
            </div>
          </div>

          {/* Daily Glass-by-Glass Schedule */}
          <div className="rounded-2xl border border-white/[0.08] bg-[#12151E] p-4">
            <div className="flex items-center justify-between">
              <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                {isKa
                  ? `დღის განრიგი (${plan.slots?.length || 0} მიღება · შეეხე დასანიშნად)`
                  : `Daily Drinking Schedule (${plan.slots?.length || 0} slots · tap to log)`}
              </p>
              <span className="font-mono text-[10px] text-sky-300">
                {completedIds.size} / {plan.slots?.length || 0} ✓
              </span>
            </div>

            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {(plan.slots || []).map((slot) => {
                const done = completedIds.has(slot.id)
                return (
                  <button
                    key={slot.id}
                    type="button"
                    disabled={loggingBusy}
                    onClick={() => void handleLog({ slot_id: slot.id })}
                    className={`flex items-start gap-3 rounded-xl border p-3 text-left transition ${
                      done
                        ? 'border-sky-400/40 bg-sky-400/12'
                        : 'border-white/[0.07] bg-[#0C0F16] hover:border-sky-400/30'
                    }`}
                  >
                    <div
                      className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border transition ${
                        done
                          ? 'border-sky-300 bg-sky-400 text-zinc-950'
                          : 'border-white/20 bg-white/[0.03] text-sky-300'
                      }`}
                    >
                      {done ? <Check className="h-3.5 w-3.5" /> : <Droplets className="h-3 w-3" />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-semibold text-sky-200">{slot.time_local}</span>
                        <span className="rounded-full bg-white/[0.06] px-2 py-0.5 font-mono text-[10px] font-semibold text-[#F4F2EC]">
                          {slot.amount_ml} ml
                        </span>
                      </div>
                      <p className={`mt-0.5 text-xs font-medium ${done ? 'text-sky-100 line-through opacity-80' : 'text-[#F4F2EC]'}`}>
                        {slot.label}
                      </p>
                      {slot.tip && <p className="mt-0.5 text-[11px] text-zinc-400">{slot.tip}</p>}
                    </div>
                  </button>
                )
              })}
            </div>
          </div>

          {/* 7-Day History + Science Rationale & Medical Safety Note */}
          <div className="grid gap-4 lg:grid-cols-2">
            {recentLogs.length > 0 && (
              <div className="rounded-2xl border border-white/[0.08] bg-[#12151E] p-4">
                <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                  {isKa ? 'ბოლო 7 დღის წყლის მიღება' : 'Last 7 Days Hydration'}
                </p>
                <div className="mt-4 flex h-24 items-end gap-2">
                  {recentLogs.map((lg) => {
                    const p = Math.min(100, Math.round((lg.total_ml / Math.max(1, lg.target_ml)) * 100))
                    return (
                      <div
                        key={lg.date_iso}
                        title={`${lg.date_iso}: ${lg.total_ml} / ${lg.target_ml} ml (${p}%)`}
                        className="flex h-full flex-1 flex-col items-center justify-end gap-1"
                      >
                        <div className="flex h-full w-full items-end">
                          <div
                            style={{ height: `${Math.max(6, p)}%` }}
                            className={`w-full rounded-t-md transition-all ${
                              p >= 80 ? 'bg-emerald-400' : p > 0 ? 'bg-sky-400' : 'bg-white/[0.06]'
                            }`}
                          />
                        </div>
                        <span className="font-mono text-[9px] text-zinc-500">{lg.date_iso.slice(8)}</span>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}

            <div className="space-y-2.5 rounded-2xl border border-white/[0.08] bg-[#12151E] p-4">
              {plan.calculation_rationale && (
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-widest text-sky-300">
                    {isKa ? 'როგორ გამოითვალა შენი ნორმა' : 'How Your Daily Liters Were Calculated'}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-zinc-300">{plan.calculation_rationale}</p>
                </div>
              )}

              {plan.medical_safety_note && (
                <div className="flex items-start gap-2 rounded-xl border border-amber-300/25 bg-amber-300/[0.06] p-2.5 text-[11px] text-amber-100/90">
                  <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" />
                  <span>{plan.medical_safety_note}</span>
                </div>
              )}

              <div className="pt-1 text-right">
                <button
                  type="button"
                  disabled={loggingBusy}
                  onClick={() => void handleResetPlan()}
                  className="inline-flex items-center gap-1 text-[11px] text-zinc-500 hover:text-rose-300"
                >
                  <Trash2 className="h-3 w-3" />
                  <span>{isKa ? 'გეგმის წაშლა' : 'Reset Water Plan'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
