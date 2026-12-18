import { useEffect, useMemo, useState } from 'react'
import {
  ArrowLeft,
  Bell,
  BellOff,
  BellRing,
  Bot,
  CalendarDays,
  CalendarPlus,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  Loader2,
  MapPin,
  Send,
  Sparkles,
  Trash2,
  User,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import {
  api,
  type CalendarEvent,
  type CalendarPrefs,
} from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import {
  detectPushSupport,
  disableDevicePush,
  enableDevicePush,
  getCurrentBrowserSubscription,
  type PushSupportState,
} from '../lib/push'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface CalendarWorkspaceProps {
  events: CalendarEvent[]
  prefs: CalendarPrefs | null
  onBack?: () => void
  onSync: (events: CalendarEvent[], prefs: CalendarPrefs) => void
}

const REMINDER_PRESETS = [
  { mins: 1440, en: '1d', ka: '1დ' },
  { mins: 60, en: '1h', ka: '1სთ' },
  { mins: 30, en: '30m', ka: '30წთ' },
  { mins: 15, en: '15m', ka: '15წთ' },
  { mins: 10, en: '10m', ka: '10წთ' },
  { mins: 0, en: 'At time', ka: 'ზუსტ დროს' },
] as const

function formatOffsetBadge(mins: number, lang: 'en' | 'ka', atStartLabel: string): string {
  if (mins === 0) return atStartLabel
  if (mins % 1440 === 0) return lang === 'ka' ? `${mins / 1440}დ ადრე` : `${mins / 1440}d`
  if (mins % 60 === 0) return lang === 'ka' ? `${mins / 60}სთ ადრე` : `${mins / 60}h`
  return lang === 'ka' ? `${mins}წთ ადრე` : `${mins}m`
}

function sameLocalDay(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  )
}

function localDayKey(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function downloadEventIcs(ev: CalendarEvent) {
  const start = new Date(ev.starts_at)
  const end = ev.ends_at ? new Date(ev.ends_at) : new Date(start.getTime() + 60 * 60 * 1000)
  const fmt = (d: Date) =>
    d
      .toISOString()
      .replace(/[-:]/g, '')
      .replace(/\.\d{3}Z$/, 'Z')
  const esc = (s: string) => s.replace(/[\r\n]+/g, '\\n').replace(/,/g, '\\,')
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//do-agentic//AgenticCalendar//EN',
    'BEGIN:VEVENT',
    `DTSTART:${fmt(start)}`,
    `DTEND:${fmt(end)}`,
    `SUMMARY:${esc(ev.title)}`,
    ev.location ? `LOCATION:${esc(ev.location)}` : '',
    ev.notes ? `DESCRIPTION:${esc(ev.notes)}` : '',
    'END:VEVENT',
    'END:VCALENDAR',
  ]
    .filter(Boolean)
    .join('\r\n')
  const blob = new Blob([lines], { type: 'text/calendar;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${ev.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 36) || 'event'}.ics`
  a.click()
  URL.revokeObjectURL(url)
}

export function CalendarWorkspace({
  events,
  prefs,
  onBack,
  onSync,
}: CalendarWorkspaceProps) {
  const { lang, t } = useI18n()
  const [command, setCommand] = useState('')
  const [running, setRunning] = useState(false)
  const [agentReply, setAgentReply] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const [vapidPublicKey, setVapidPublicKey] = useState('')
  const [subsCount, setSubsCount] = useState(0)
  const [deviceSubscribed, setDeviceSubscribed] = useState(false)
  const [pushSupport, setPushSupport] = useState<PushSupportState>('supported')
  const [pushBusy, setPushBusy] = useState(false)
  const [testNotice, setTestNotice] = useState<string | null>(null)

  const [monthCursor, setMonthCursor] = useState(() => {
    const now = new Date()
    return new Date(now.getFullYear(), now.getMonth(), 1)
  })
  const [selectedDayKey, setSelectedDayKey] = useState<string | null>(null)
  const [showAllFutureWater, setShowAllFutureWater] = useState(false)

  // Load full calendar + VAPID key + device subscription state
  useEffect(() => {
    setPushSupport(detectPushSupport())
    let cancelled = false

    const hydrate = async () => {
      try {
        const snap = await api.getCalendar()
        if (cancelled) return
        setVapidPublicKey(snap.vapid_public_key)
        setSubsCount(snap.push_subscriptions_count)
        onSync(snap.events, snap.prefs)

        // Sync browser timezone automatically once if different
        const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone
        if (browserTz && snap.prefs.timezone !== browserTz) {
          const updatedPrefs = await api.updateCalendarPrefs({ timezone: browserTz })
          if (!cancelled) onSync(snap.events, updatedPrefs)
        }
      } catch (err) {
        console.error('Failed to load calendar snapshot', err)
      }

      const sub = await getCurrentBrowserSubscription()
      if (!cancelled) {
        setDeviceSubscribed(Boolean(sub))
      }
    }

    void hydrate()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const runAgentCommand = async (raw?: string) => {
    const text = (raw ?? command).trim()
    if (!text || running) return
    setRunning(true)
    setErrorMsg(null)
    try {
      const res = await api.calendarAgent(text)
      onSync(res.events, res.prefs)
      setAgentReply(res.agent_reply)
      setCommand('')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Calendar agent failed')
    } finally {
      setRunning(false)
    }
  }

  const handleEnablePush = async () => {
    if (!vapidPublicKey || pushBusy) return
    setPushBusy(true)
    setErrorMsg(null)
    try {
      const status = await enableDevicePush(vapidPublicKey)
      setDeviceSubscribed(true)
      setSubsCount(status.subscriptions_count)
      setPushSupport(detectPushSupport())
      try {
        const testRes = await api.sendTestPush()
        if (testRes.sent > 0) {
          setTestNotice(testRes.message)
          setTimeout(() => setTestNotice(null), 5000)
        } else if (testRes.failed > 0) {
          setErrorMsg(
            lang === 'ka'
              ? 'მოწყობილობა დაკავშირდა, მაგრამ ტესტ-შეტყობინება ვერ გაიგზავნა — სცადე ტესტ Push თავიდან.'
              : 'Device linked, but test push failed — try tapping Test push again.',
          )
        }
      } catch {
        // Subscription already succeeded
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not enable push alerts')
      setPushSupport(detectPushSupport())
    } finally {
      setPushBusy(false)
    }
  }

  const handleDisablePush = async () => {
    if (pushBusy) return
    setPushBusy(true)
    setErrorMsg(null)
    try {
      const status = await disableDevicePush()
      setDeviceSubscribed(false)
      if (status) setSubsCount(status.subscriptions_count)
    } catch {
      // ignore
    } finally {
      setPushBusy(false)
    }
  }

  const handleTestPush = async () => {
    if (pushBusy) return
    setPushBusy(true)
    setErrorMsg(null)
    try {
      const res = await api.sendTestPush()
      setTestNotice(res.message)
      setTimeout(() => setTestNotice(null), 5000)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Test push failed')
    } finally {
      setPushBusy(false)
    }
  }

  const handleToggleDone = async (ev: CalendarEvent) => {
    const nextStatus = ev.status === 'done' ? 'scheduled' : 'done'
    try {
      const updated = await api.updateCalendarEvent(ev.id, { status: nextStatus })
      onSync(
        events.map((e) => (e.id === updated.id ? updated : e)),
        prefs!,
      )
    } catch (err) {
      console.error('Toggle event status failed', err)
    }
  }

  const handleToggleEventReminder = async (ev: CalendarEvent, offsetMins: number) => {
    const cur = ev.remind_before_mins || []
    const next = cur.includes(offsetMins)
      ? cur.filter((x) => x !== offsetMins)
      : [...cur, offsetMins].sort((a, b) => b - a)
    try {
      const updated = await api.updateCalendarEvent(ev.id, { remind_before_mins: next })
      onSync(
        events.map((e) => (e.id === updated.id ? updated : e)),
        prefs!,
      )
    } catch (err) {
      console.error('Update reminder offsets failed', err)
    }
  }

  const handleDeleteEvent = async (eventId: string) => {
    try {
      await api.deleteCalendarEvent(eventId)
      if (prefs) {
        onSync(
          events.filter((e) => e.id !== eventId),
          prefs,
        )
      }
    } catch (err) {
      console.error('Delete event failed', err)
    }
  }

  // Month grid math (Monday-first)
  const monthDays = useMemo(() => {
    const year = monthCursor.getFullYear()
    const month = monthCursor.getMonth()
    const first = new Date(year, month, 1)
    const startWeekday = (first.getDay() + 6) % 7 // Mon=0 .. Sun=6
    const daysInMonth = new Date(year, month + 1, 0).getDate()
    const cells: Array<Date | null> = []
    for (let i = 0; i < startWeekday; i++) cells.push(null)
    for (let d = 1; d <= daysInMonth; d++) cells.push(new Date(year, month, d))
    return cells
  }, [monthCursor])

  const eventsByDay = useMemo(() => {
    const map = new Map<string, CalendarEvent[]>()
    for (const ev of events) {
      const key = localDayKey(new Date(ev.starts_at))
      const list = map.get(key) || []
      list.push(ev)
      map.set(key, list)
    }
    return map
  }, [events])

  const filteredEvents = useMemo(() => {
    if (!selectedDayKey) return events
    return eventsByDay.get(selectedDayKey) || []
  }, [events, eventsByDay, selectedDayKey])

  const { groupedAgenda, hiddenFutureWaterCount } = useMemo(() => {
    const now = new Date()
    const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1)
    const todayList: CalendarEvent[] = []
    const tomorrowList: CalendarEvent[] = []
    const upcomingList: CalendarEvent[] = []
    const pastList: CalendarEvent[] = []
    let hiddenWater = 0

    for (const ev of filteredEvents) {
      const start = new Date(ev.starts_at)
      if (ev.status === 'done' || start.getTime() < now.getTime() - 2 * 60 * 60 * 1000) {
        pastList.push(ev)
      } else if (sameLocalDay(start, now)) {
        todayList.push(ev)
      } else if (sameLocalDay(start, tomorrow)) {
        tomorrowList.push(ev)
      } else {
        // When viewing all days (no specific day picked), keep distant future water cups
        // collapsed behind a 1-tap expand toggle while Today, Tomorrow & any clicked day show every cup!
        if (!selectedDayKey && !showAllFutureWater && ev.title.startsWith('💧')) {
          hiddenWater += 1
          continue
        }
        upcomingList.push(ev)
      }
    }
    return {
      groupedAgenda: [
        { key: 'today', label: t('calendar_today'), items: todayList },
        { key: 'tomorrow', label: t('calendar_tomorrow'), items: tomorrowList },
        { key: 'upcoming', label: t('calendar_upcoming'), items: upcomingList },
        { key: 'past', label: t('calendar_past'), items: pastList },
      ].filter((g) => g.items.length > 0),
      hiddenFutureWaterCount: hiddenWater,
    }
  }, [filteredEvents, selectedDayKey, showAllFutureWater, t])

  const weekdayLabels =
    lang === 'ka'
      ? ['ორშ', 'სამ', 'ოთხ', 'ხუთ', 'პარ', 'შაბ', 'კვი']
      : ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

  const monthTitle = monthCursor.toLocaleDateString(lang === 'ka' ? 'ka-GE' : 'en-US', {
    month: 'long',
    year: 'numeric',
  })

  const quickPrompts = [t('calendar_quick_1'), t('calendar_quick_2'), t('calendar_quick_3')]

  const now = new Date()

  return (
    <section className="w-full min-w-0 space-y-5">
      {/* Header & Phone/Browser Push Control Card */}
      <div className="w-full min-w-0 overflow-hidden rounded-2xl border border-amber-300/20 bg-[#12151C] shadow-[0_24px_60px_-30px_rgba(0,0,0,0.9)]">
        <div className="h-[2px] w-full bg-gradient-to-r from-amber-300 via-emerald-400/70 to-transparent" />
        <div className="p-4 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                {onBack && (
                  <button
                    type="button"
                    onClick={onBack}
                    className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-zinc-300 transition hover:bg-white/[0.08]"
                  >
                    <ArrowLeft className="h-3 w-3" />
                    <span>{t('stage')}</span>
                  </button>
                )}
                <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300/30 bg-amber-300/10 px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wider text-amber-200">
                  <CalendarDays className="h-3 w-3 shrink-0" />
                  {t('calendar_title')}
                </span>
              </div>

              <h2
                className="mt-2.5 text-2xl sm:text-3xl leading-tight text-[#F4F2EC]"
                style={{ fontFamily: 'var(--font-serif)' }}
              >
                {t('calendar_title')}
              </h2>
              <p className="mt-1 text-xs sm:text-sm leading-relaxed text-zinc-400">
                {t('calendar_subtitle')}
              </p>
            </div>
          </div>

          {/* Native Push Notification Status & Default Rules Bar */}
          <div className="mt-4 rounded-xl border border-white/[0.08] bg-[#0C0E14] p-3.5">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 space-y-1.5">
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <BellRing
                    className={`h-3.5 w-3.5 shrink-0 ${
                      deviceSubscribed ? 'text-emerald-400' : 'text-amber-300'
                    }`}
                  />
                  <span className="font-medium text-zinc-200">
                    {t('calendar_default_alerts')}
                  </span>
                  {(prefs?.default_reminders || [60, 0]).map((m) => (
                    <span
                      key={m}
                      className="rounded-full border border-amber-300/30 bg-amber-300/10 px-2 py-0.5 font-mono text-[10px] text-amber-100"
                    >
                      {formatOffsetBadge(m, lang, t('calendar_alert_at_start'))}
                    </span>
                  ))}
                  {prefs?.quiet_hours_start != null && prefs?.quiet_hours_end != null && (
                    <span className="rounded-full border border-violet-400/25 bg-violet-400/10 px-2 py-0.5 font-mono text-[10px] text-violet-200">
                      {t('calendar_quiet_hours')} {String(prefs.quiet_hours_start).padStart(2, '0')}:00–
                      {String(prefs.quiet_hours_end).padStart(2, '0')}:00
                    </span>
                  )}
                </div>

                {prefs?.timezone && (
                  <p className="font-mono text-[10px] text-zinc-500">
                    {prefs.timezone}
                    {subsCount > 0 ? ` · ${subsCount} ${t('push_devices_suffix')}` : ''}
                  </p>
                )}
              </div>

              {/* Push Action Buttons */}
              <div className="flex flex-wrap items-center gap-2">
                {pushSupport === 'supported' && !deviceSubscribed && (
                  <button
                    type="button"
                    disabled={pushBusy || !vapidPublicKey}
                    onClick={() => void handleEnablePush()}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-40 sm:w-auto"
                  >
                    {pushBusy ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Bell className="h-3.5 w-3.5 shrink-0" />
                    )}
                    <span>{t('push_enable_btn')}</span>
                  </button>
                )}

                {deviceSubscribed && (
                  <>
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-1 text-[11px] font-medium text-emerald-200">
                      <Check className="h-3 w-3 shrink-0" />
                      {t('push_active')}
                    </span>
                    <button
                      type="button"
                      disabled={pushBusy}
                      onClick={() => void handleTestPush()}
                      className="inline-flex items-center gap-1 rounded-lg border border-amber-300/30 bg-amber-300/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-100 transition hover:bg-amber-300/20 disabled:opacity-40"
                    >
                      <BellRing className="h-3 w-3 shrink-0" />
                      <span>{t('push_test_btn')}</span>
                    </button>
                    <button
                      type="button"
                      disabled={pushBusy}
                      onClick={() => void handleDisablePush()}
                      className="inline-flex items-center gap-1 rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-zinc-400 transition hover:border-rose-400/30 hover:text-rose-200"
                    >
                      <BellOff className="h-3 w-3 shrink-0" />
                      <span>{t('push_disable')}</span>
                    </button>
                  </>
                )}
              </div>
            </div>

            {pushSupport === 'ios_needs_install' && (
              <p className="mt-2.5 rounded-lg border border-amber-300/20 bg-amber-300/[0.06] px-3 py-2 text-[11px] leading-relaxed text-amber-100">
                {t('push_ios_tip')}
              </p>
            )}
            {pushSupport === 'denied' && (
              <p className="mt-2.5 rounded-lg border border-rose-400/20 bg-rose-500/[0.06] px-3 py-2 text-[11px] leading-relaxed text-rose-200">
                {t('push_denied_tip')}
              </p>
            )}
            {pushSupport === 'unsupported' && (
              <p className="mt-2 text-[11px] text-zinc-500">{t('push_unsupported')}</p>
            )}
            {testNotice && (
              <p className="mt-2 text-xs text-emerald-300">✓ {testNotice}</p>
            )}
          </div>

          {/* Agentic Calendar Command Input (Schedule OR Configure Notifications by Voice/Text) */}
          <div className="mt-4 rounded-xl border border-white/[0.09] bg-[#0D0F15] p-3 focus-within:border-amber-300/45">
            <div className="flex min-w-0 items-center gap-2">
              <Sparkles className="h-4 w-4 shrink-0 text-amber-300" />
              <input
                type="text"
                value={command}
                onChange={(e) => setCommand(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') void runAgentCommand()
                }}
                placeholder={t('calendar_prompt_ph')}
                className="min-w-0 flex-1 bg-transparent text-xs sm:text-sm text-[#F4F2EC] placeholder:text-zinc-500 focus:outline-none"
              />
              <VoiceRecorderButton
                variant="compact"
                disabled={running}
                onTranscript={(spoken) => void runAgentCommand(spoken)}
                onError={(msg) => setErrorMsg(msg)}
              />
              <button
                type="button"
                disabled={!command.trim() || running}
                onClick={() => void runAgentCommand()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-amber-300 px-3 py-1.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
              >
                {running ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Send className="h-3.5 w-3.5" />
                )}
                <span>{running ? t('calendar_running') : t('calendar_ask_agent')}</span>
              </button>
            </div>

            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {quickPrompts.map((qp) => (
                <button
                  key={qp}
                  type="button"
                  disabled={running}
                  onClick={() => void runAgentCommand(qp)}
                  className="max-w-full rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-left text-[11px] text-zinc-300 transition hover:border-amber-300/40 hover:bg-amber-300/10 hover:text-amber-100 disabled:opacity-40"
                >
                  {qp}
                </button>
              ))}
            </div>
          </div>

          <AnimatePresence>
            {agentReply && (
              <motion.div
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                className="mt-3 flex items-start gap-2 rounded-xl border border-emerald-400/25 bg-emerald-400/[0.07] px-3.5 py-2.5 text-xs text-emerald-100"
              >
                <Bot className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-300" />
                <span className="min-w-0 flex-1 break-words">{agentReply}</span>
              </motion.div>
            )}
          </AnimatePresence>
          {errorMsg && <p className="mt-2.5 break-words text-xs text-rose-300">{errorMsg}</p>}
        </div>
      </div>

      {/* Interactive Month Grid + Agenda Timeline */}
      <div className="grid grid-cols-1 gap-5 md:grid-cols-[270px_minmax(0,1fr)]">
        {/* Compact Visual Month Calendar */}
        <div className="min-w-0 rounded-2xl border border-white/[0.08] bg-[#12151C] p-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold capitalize text-[#F4F2EC]">{monthTitle}</h3>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() =>
                  setMonthCursor(
                    new Date(monthCursor.getFullYear(), monthCursor.getMonth() - 1, 1),
                  )
                }
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() =>
                  setMonthCursor(
                    new Date(monthCursor.getFullYear(), monthCursor.getMonth() + 1, 1),
                  )
                }
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="mt-3 grid grid-cols-7 gap-1 text-center font-mono text-[10px] text-zinc-500">
            {weekdayLabels.map((w) => (
              <span key={w} className="py-1">
                {w}
              </span>
            ))}
          </div>

          <div className="mt-1 grid grid-cols-7 gap-1">
            {monthDays.map((day, idx) => {
              if (!day) return <div key={`pad-${idx}`} className="h-9" />
              const key = localDayKey(day)
              const dayEvents = eventsByDay.get(key) || []
              const isToday = sameLocalDay(day, now)
              const isSelected = selectedDayKey === key
              const hasActive = dayEvents.some((e) => e.status === 'scheduled')
              const hasAny = dayEvents.length > 0
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setSelectedDayKey(isSelected ? null : key)}
                  className={`relative flex h-9 flex-col items-center justify-center rounded-xl text-xs font-medium transition ${
                    isSelected
                      ? 'bg-amber-300 font-semibold text-[#0B0C0F]'
                      : isToday
                        ? 'border border-amber-300/45 bg-amber-300/10 text-amber-100'
                        : 'text-zinc-300 hover:bg-white/[0.06]'
                  }`}
                >
                  <span>{day.getDate()}</span>
                  {hasAny && (
                    <span
                      className={`mt-0.5 h-1.5 w-1.5 rounded-full ${
                        isSelected
                          ? 'bg-[#0B0C0F]'
                          : hasActive
                            ? 'bg-emerald-400'
                            : 'bg-zinc-500'
                      }`}
                    />
                  )}
                </button>
              )
            })}
          </div>

          {selectedDayKey && (
            <button
              type="button"
              onClick={() => setSelectedDayKey(null)}
              className="mt-3 w-full rounded-xl border border-white/10 bg-white/[0.04] py-1.5 text-xs font-medium text-zinc-300 transition hover:bg-white/[0.08]"
            >
              {t('calendar_clear_day')} ({events.length})
            </button>
          )}
        </div>

        {/* Chronological Event Cards */}
        <div className="min-w-0 space-y-4">
          {groupedAgenda.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-white/[0.09] bg-[#101218]/60 p-8 text-center">
              <CalendarDays className="mx-auto h-7 w-7 text-amber-300/70" />
              <p className="mx-auto mt-3 max-w-sm text-xs leading-relaxed text-zinc-400">
                {t('calendar_empty')}
              </p>
            </div>
          ) : (
            groupedAgenda.map((group) => (
              <div key={group.key} className="space-y-2.5">
                <p className="font-mono text-[11px] uppercase tracking-widest text-zinc-500">
                  {group.label} · {group.items.length}
                </p>

                {group.items.map((ev) => {
                  const start = new Date(ev.starts_at)
                  const isDone = ev.status === 'done'
                  const timeStr = start.toLocaleTimeString(lang === 'ka' ? 'ka-GE' : 'en-US', {
                    hour: '2-digit',
                    minute: '2-digit',
                    hour12: false,
                  })
                  const dateStr = start.toLocaleDateString(lang === 'ka' ? 'ka-GE' : 'en-US', {
                    month: 'short',
                    day: 'numeric',
                    weekday: 'short',
                  })
                  const activeOffsets = ev.remind_before_mins || []
                  const sentOffsets = ev.sent_reminders || []

                  return (
                    <div
                      key={ev.id}
                      className={`min-w-0 rounded-2xl border p-4 transition ${
                        isDone
                          ? 'border-white/[0.06] bg-[#0F1117]/75 opacity-65'
                          : 'border-white/[0.09] bg-[#13161E]'
                      }`}
                    >
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="inline-flex items-center gap-1 rounded-lg bg-amber-300/12 px-2 py-0.5 font-mono text-xs font-semibold text-amber-200">
                              <Clock className="h-3 w-3 shrink-0" />
                              {timeStr}
                            </span>
                            <span className="font-mono text-[11px] text-zinc-400">{dateStr}</span>
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                ev.source === 'agent'
                                  ? 'bg-emerald-400/10 text-emerald-300'
                                  : 'bg-white/[0.06] text-zinc-300'
                              }`}
                            >
                              {ev.source === 'agent' ? (
                                <Bot className="h-2.5 w-2.5" />
                              ) : (
                                <User className="h-2.5 w-2.5" />
                              )}
                              {ev.source === 'agent'
                                ? t('calendar_agent_scheduled')
                                : t('calendar_user_scheduled')}
                            </span>
                          </div>

                          <h4
                            className={`mt-2 break-words text-sm font-semibold ${
                              isDone ? 'text-zinc-400 line-through' : 'text-[#F4F2EC]'
                            }`}
                          >
                            {ev.title}
                          </h4>

                          {ev.location && (
                            <p className="mt-1 flex items-center gap-1 text-xs text-zinc-400">
                              <MapPin className="h-3 w-3 shrink-0 text-emerald-400" />
                              <span className="min-w-0 break-words">{ev.location}</span>
                            </p>
                          )}

                          {ev.notes && (() => {
                            const ytMatches = Array.from(
                              new Set(
                                ev.notes.match(/https?:\/\/(?:www\.|m\.)?(?:youtube\.com\/[^\s]+|youtu\.be\/[^\s]+)/gi) || [],
                              ),
                            )
                            const isRichPlan = ev.notes.includes('\n') && ev.notes.length > 140
                            const firstLine = ev.notes.split('\n')[0]
                            return (
                              <div className="mt-1.5 space-y-2">
                                {isRichPlan ? (
                                  <details className="group rounded-xl border border-white/[0.07] bg-[#0B0C0F]/65 px-3 py-2">
                                    <summary className="cursor-pointer list-none text-xs font-medium text-zinc-300">
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="min-w-0 truncate">{firstLine}</span>
                                        <span className="shrink-0 font-mono text-[10px] text-amber-300 group-open:hidden">
                                          + Details
                                        </span>
                                        <span className="hidden shrink-0 font-mono text-[10px] text-zinc-400 group-open:inline">
                                          − Hide
                                        </span>
                                      </div>
                                    </summary>
                                    <pre className="mt-2 whitespace-pre-wrap break-words border-t border-white/[0.06] pt-2 font-sans text-xs leading-relaxed text-zinc-300">
                                      {ev.notes}
                                    </pre>
                                  </details>
                                ) : (
                                  <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-400">
                                    {ev.notes}
                                  </p>
                                )}
                                {ytMatches.length > 0 && (
                                  <div className="flex flex-wrap gap-1.5">
                                    {ytMatches.slice(0, 4).map((url, idx) => (
                                      <a
                                        key={url}
                                        href={url}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-500/15 px-3 py-1 text-[11px] font-semibold text-rose-100 transition hover:bg-rose-500/25"
                                      >
                                        <span>
                                          ▶ {ytMatches.length === 1 ? t('diet_watch_youtube') : `YouTube #${idx + 1}`}
                                        </span>
                                      </a>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )
                          })()}

                          {/* 1-tap Interactive Push Reminder Pills */}
                          {!isDone && (
                            <div className="mt-3 flex flex-wrap items-center gap-1.5">
                              <Bell className="h-3 w-3 shrink-0 text-zinc-500" />
                              {REMINDER_PRESETS.map((preset) => {
                                const enabled = activeOffsets.includes(preset.mins)
                                const alreadySent = sentOffsets.includes(preset.mins)
                                return (
                                  <button
                                    key={preset.mins}
                                    type="button"
                                    onClick={() => void handleToggleEventReminder(ev, preset.mins)}
                                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] transition ${
                                      alreadySent
                                        ? 'border-emerald-400/40 bg-emerald-400/15 text-emerald-200'
                                        : enabled
                                          ? 'border-amber-300/40 bg-amber-300/15 text-amber-100'
                                          : 'border-white/[0.07] bg-transparent text-zinc-500 hover:border-white/20 hover:text-zinc-300'
                                    }`}
                                  >
                                    {alreadySent && <Check className="h-2.5 w-2.5" />}
                                    <span>{lang === 'ka' ? preset.ka : preset.en}</span>
                                  </button>
                                )
                              })}
                            </div>
                          )}
                        </div>

                        {/* Event Row Controls */}
                        <div className="flex shrink-0 items-center justify-end gap-1.5 sm:justify-start">
                          <button
                            type="button"
                            onClick={() => void handleToggleDone(ev)}
                            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition ${
                              isDone
                                ? 'border-emerald-400/30 bg-emerald-400/10 text-emerald-200'
                                : 'border-white/12 bg-white/[0.04] text-zinc-200 hover:border-emerald-400/40 hover:text-emerald-200'
                            }`}
                          >
                            <Check className="h-3 w-3" />
                            <span>{isDone ? t('done') : t('mark_done')}</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => downloadEventIcs(ev)}
                            title="Export .ics"
                            className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.03] px-2 py-1.5 font-mono text-[10px] text-zinc-300 transition hover:border-violet-400/40 hover:text-violet-200"
                          >
                            <CalendarPlus className="h-3 w-3" />
                            <span>{t('calendar_ics')}</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => void handleDeleteEvent(ev.id)}
                            aria-label={t('delete')}
                            className="rounded-lg p-1.5 text-zinc-500 transition hover:bg-rose-500/10 hover:text-rose-300"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            ))
          )}

          {!selectedDayKey && (hiddenFutureWaterCount > 0 || showAllFutureWater) && (
            <button
              type="button"
              onClick={() => setShowAllFutureWater((v) => !v)}
              className="w-full rounded-xl border border-sky-400/25 bg-sky-400/[0.06] px-3 py-2 text-xs font-medium text-sky-200 transition hover:bg-sky-400/[0.12]"
            >
              {showAllFutureWater
                ? lang === 'ka'
                  ? '💧 მომდევნო დღეების წყლის ჭიქების ჩაკეცვა (დააჭირე დღეს კალენდარში)'
                  : '💧 Collapse future water cups (tap any day on the calendar to inspect)'
                : lang === 'ka'
                  ? `💧 +${hiddenFutureWaterCount} დაგეგმილი წყლის ჭიქა მომდევნო დღეებში — აჩვენე ყველა`
                  : `💧 +${hiddenFutureWaterCount} scheduled water cups on future days — show all`}
            </button>
          )}
        </div>
      </div>
    </section>
  )
}
