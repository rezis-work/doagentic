import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  CalendarDays,
  Check,
  Copy,
  Eye,
  Loader2,
  Lock,
  Pause,
  Play,
  Radar,
  RefreshCw,
  Send,
  Sparkles,
  Sun,
  Trash2,
  Unlink,
} from 'lucide-react'
import {
  api,
  type BriefingPrefs,
  type CalendarFeedUrlResponse,
  type CreatePublicLockResponse,
  type MorningBriefing,
  type TelegramStatusResponse,
  type UserProfile,
  type VoiceName,
  type WatcherItem,
} from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { SpeakButton } from './SpeakButton'

interface ProactiveHubProps {
  user: UserProfile
  briefing: MorningBriefing | null
  briefingPrefs: BriefingPrefs | null
  watchers: WatcherItem[]
  onBriefingChange: (next: MorningBriefing | null) => void
  onBriefingPrefsChange: (next: BriefingPrefs) => void
  onWatchersChange: (next: WatcherItem[]) => void
  onBack: () => void
  initialTab?: 'watchers' | 'briefing' | 'bridges'
}

const VOICES: VoiceName[] = ['nova', 'alloy', 'onyx', 'shimmer', 'echo', 'fable']

export function ProactiveHub({
  user,
  briefing,
  briefingPrefs,
  watchers,
  onBriefingChange,
  onBriefingPrefsChange,
  onWatchersChange,
  onBack,
  initialTab = 'watchers',
}: ProactiveHubProps) {
  const { t } = useI18n()
  const [tab, setTab] = useState<'watchers' | 'briefing' | 'bridges'>(initialTab)

  // Watcher form
  const [condInput, setCondInput] = useState('')
  const [urlInput, setUrlInput] = useState('')
  const [cadenceHours, setCadenceHours] = useState(24)
  const [creatingWatcher, setCreatingWatcher] = useState(false)
  const [checkingId, setCheckingId] = useState<string | null>(null)
  const [watcherNotice, setWatcherNotice] = useState<string | null>(null)

  // Briefing prefs form
  const [briefEnabled, setBriefEnabled] = useState(briefingPrefs?.enabled ?? true)
  const [briefTime, setBriefTime] = useState(briefingPrefs?.time_local ?? '08:30')
  const [briefVoice, setBriefVoice] = useState<VoiceName>(briefingPrefs?.voice_name ?? 'nova')
  const [savingBrief, setSavingBrief] = useState(false)
  const [briefSavedMsg, setBriefSavedMsg] = useState(false)
  const [generatingBrief, setGeneratingBrief] = useState(false)

  // Bridges & Viral
  const [feedInfo, setFeedInfo] = useState<CalendarFeedUrlResponse | null>(null)
  const [tgInfo, setTgInfo] = useState<TelegramStatusResponse | null>(null)
  const [copiedKey, setCopiedKey] = useState<string | null>(null)
  const [loadingBridges, setLoadingBridges] = useState(false)

  // Viral Lock Creator
  const [lockTitle, setLockTitle] = useState('')
  const [lockTeaser, setLockTeaser] = useState('')
  const [lockRule, setLockRule] = useState('')
  const [creatingLock, setCreatingLock] = useState(false)
  const [createdLock, setCreatedLock] = useState<CreatePublicLockResponse | null>(null)

  useEffect(() => {
    if (tab !== 'bridges') return
    setLoadingBridges(true)
    Promise.all([
      api.getCalendarFeedUrl().catch(() => null),
      api.getTelegramStatus().catch(() => null),
    ])
      .then(([f, tg]) => {
        if (f) setFeedInfo(f)
        if (tg) setTgInfo(tg)
      })
      .finally(() => setLoadingBridges(false))
  }, [tab])

  const copyVal = async (key: string, val: string) => {
    try {
      await navigator.clipboard.writeText(val)
      setCopiedKey(key)
      setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 2000)
    } catch {
      // ignore
    }
  }

  const handleCreateWatcher = async () => {
    if (!condInput.trim() || creatingWatcher) return
    setCreatingWatcher(true)
    setWatcherNotice(null)
    try {
      const res = await api.createWatcher({
        condition_prompt: condInput.trim(),
        target_url: urlInput.trim() || undefined,
        cadence_hours: cadenceHours,
        check_now: true,
      })
      onWatchersChange([res.watcher, ...watchers.filter((w) => w.id !== res.watcher.id)])
      setCondInput('')
      setUrlInput('')
      setWatcherNotice(res.summary || 'Watcher created & checked!')
    } catch (err) {
      setWatcherNotice(err instanceof Error ? err.message : 'Failed to create watcher')
    } finally {
      setCreatingWatcher(false)
    }
  }

  const handleCheckWatcher = async (id: string) => {
    setCheckingId(id)
    setWatcherNotice(null)
    try {
      const res = await api.checkWatcherNow(id)
      onWatchersChange(watchers.map((w) => (w.id === id ? res.watcher : w)))
      setWatcherNotice(res.summary)
    } finally {
      setCheckingId(null)
    }
  }

  const handleTogglePause = async (w: WatcherItem) => {
    const nextStatus = w.status === 'paused' ? 'active' : 'paused'
    const updated = await api.updateWatcher(w.id, { status: nextStatus })
    onWatchersChange(watchers.map((item) => (item.id === w.id ? updated : item)))
  }

  const handleDeleteWatcher = async (id: string) => {
    await api.deleteWatcher(id)
    onWatchersChange(watchers.filter((w) => w.id !== id))
  }

  const handleSaveBriefingPrefs = async () => {
    setSavingBrief(true)
    try {
      const updated = await api.updateBriefingPrefs({
        enabled: briefEnabled,
        time_local: briefTime,
        voice_name: briefVoice,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Tbilisi',
      })
      onBriefingPrefsChange(updated)
      setBriefSavedMsg(true)
      setTimeout(() => setBriefSavedMsg(false), 2500)
    } finally {
      setSavingBrief(false)
    }
  }

  const handleGenerateBriefing = async () => {
    setGeneratingBrief(true)
    try {
      const next = await api.generateBriefing()
      onBriefingChange(next)
    } finally {
      setGeneratingBrief(false)
    }
  }

  const handleCreateViralLock = async () => {
    if (!lockTitle.trim() || lockRule.trim().length < 8 || creatingLock) return
    setCreatingLock(true)
    try {
      const res = await api.createPublicLock({
        creator_name: user.display_name,
        title: lockTitle.trim(),
        teaser: lockTeaser.trim(),
        secret_prompt: lockRule.trim(),
      })
      setCreatedLock(res)
      setLockTitle('')
      setLockTeaser('')
      setLockRule('')
    } finally {
      setCreatingLock(false)
    }
  }

  return (
    <div className="min-w-0 space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Radar className="h-4 w-4 text-emerald-300" />
            <h2
              className="text-2xl tracking-tight text-[#F4F2EC]"
              style={{ fontFamily: 'var(--font-serif)' }}
            >
              {t('radar_title')}
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">{t('radar_subtitle')}</p>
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

      {/* Sub-Tabs */}
      <div className="flex items-center gap-1 rounded-xl border border-white/[0.08] bg-[#0B0C0F] p-1">
        {(
          [
            { id: 'watchers', label: t('tab_watchers'), icon: Eye, count: watchers.filter((w) => w.status === 'active').length },
            { id: 'briefing', label: t('tab_briefing'), icon: Sun, count: 0 },
            { id: 'bridges', label: t('tab_bridges'), icon: Send, count: 0 },
          ] as const
        ).map((item) => {
          const Icon = item.icon
          const active = tab === item.id
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`flex min-w-0 flex-1 items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-xs font-medium transition ${
                active ? 'bg-white/[0.09] text-[#F4F2EC]' : 'text-zinc-500 hover:text-zinc-300'
              }`}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">{item.label}</span>
              {item.count > 0 && (
                <span className="rounded-full bg-emerald-400/20 px-1.5 font-mono text-[10px] text-emerald-200">
                  {item.count}
                </span>
              )}
            </button>
          )
        })}
      </div>

      {/* TAB 1: AUTONOMOUS WATCHERS */}
      {tab === 'watchers' && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-white/[0.1] bg-[#12151D] p-4 sm:p-5">
            <textarea
              rows={2}
              value={condInput}
              onChange={(e) => setCondInput(e.target.value)}
              placeholder={t('watcher_add_ph')}
              className="w-full resize-none rounded-xl border border-white/[0.08] bg-[#0B0C0F] p-3 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-emerald-400/45"
            />
            <div className="mt-2.5 flex flex-col gap-2 sm:flex-row sm:items-center">
              <input
                type="url"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder={t('watcher_url_ph')}
                className="min-w-0 flex-1 rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-emerald-400/45"
              />
              <select
                value={cadenceHours}
                onChange={(e) => setCadenceHours(Number(e.target.value))}
                className="rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3 py-2 text-xs text-zinc-200 outline-none"
              >
                <option value={6}>Every 6h</option>
                <option value={12}>Every 12h</option>
                <option value={24}>Daily (24h)</option>
                <option value={72}>Every 3 days</option>
              </select>
              <button
                type="button"
                disabled={!condInput.trim() || creatingWatcher}
                onClick={() => void handleCreateWatcher()}
                className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-45"
              >
                {creatingWatcher ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Eye className="h-3.5 w-3.5" />
                )}
                <span>{creatingWatcher ? t('watcher_checking') : t('watcher_add_btn')}</span>
              </button>
            </div>
            {watcherNotice && (
              <p className="mt-2.5 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.06] px-3 py-2 text-xs text-emerald-100">
                {watcherNotice}
              </p>
            )}
          </div>

          {watchers.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-white/[0.09] bg-[#101218]/60 p-8 text-center text-xs text-zinc-400">
              {t('watcher_empty')}
            </div>
          ) : (
            <div className="space-y-3">
              {watchers.map((w) => (
                <div
                  key={w.id}
                  className="rounded-2xl border border-white/[0.08] bg-[#12151D] p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-full border px-2 py-0.5 font-mono text-[9px] uppercase tracking-wider ${
                            w.status === 'triggered'
                              ? 'border-amber-300/40 bg-amber-300/15 text-amber-200'
                              : w.status === 'paused'
                                ? 'border-white/10 bg-white/5 text-zinc-400'
                                : 'border-emerald-400/30 bg-emerald-400/10 text-emerald-200'
                          }`}
                        >
                          {w.status === 'triggered'
                            ? t('watcher_status_triggered')
                            : w.status === 'paused'
                              ? t('watcher_status_paused')
                              : t('watcher_status_active')}
                        </span>
                        <span className="font-mono text-[10px] text-zinc-500">
                          every {w.cadence_hours}h · {w.check_count} checks
                        </span>
                      </div>
                      <h3 className="mt-1.5 text-sm font-semibold text-[#F4F2EC]">{w.title}</h3>
                      <p className="mt-0.5 text-xs text-zinc-400">{w.condition_prompt}</p>
                      {w.last_result_summary && (
                        <p className="mt-2 rounded-lg border border-white/[0.06] bg-[#0B0C0F]/70 px-3 py-2 text-xs text-zinc-300">
                          {w.last_result_summary}
                        </p>
                      )}
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5">
                      <button
                        type="button"
                        disabled={checkingId === w.id}
                        onClick={() => void handleCheckWatcher(w.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1.5 text-[11px] font-medium text-zinc-200 transition hover:border-emerald-400/40 hover:text-emerald-200 disabled:opacity-50"
                      >
                        <RefreshCw className={`h-3 w-3 ${checkingId === w.id ? 'animate-spin' : ''}`} />
                        <span>{t('watcher_check_now')}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleTogglePause(w)}
                        className="rounded-lg border border-white/10 p-1.5 text-zinc-400 hover:text-white"
                      >
                        {w.status === 'paused' ? (
                          <Play className="h-3.5 w-3.5" />
                        ) : (
                          <Pause className="h-3.5 w-3.5" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDeleteWatcher(w.id)}
                        className="rounded-lg border border-white/10 p-1.5 text-zinc-400 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: MORNING AUDIO BRIEFING */}
      {tab === 'briefing' && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-white/[0.1] bg-[#12151D] p-5">
            <h3 className="text-sm font-semibold text-[#F4F2EC]">{t('briefing_schedule_title')}</h3>
            <div className="mt-4 grid gap-3 sm:grid-cols-3">
              <label className="flex items-center justify-between rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3.5 py-2.5 text-xs text-zinc-300">
                <span>Auto Push</span>
                <input
                  type="checkbox"
                  checked={briefEnabled}
                  onChange={(e) => setBriefEnabled(e.target.checked)}
                  className="h-4 w-4 accent-amber-300"
                />
              </label>

              <label className="flex items-center justify-between gap-2 rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3.5 py-2 text-xs text-zinc-400">
                <span>{t('briefing_time_label')}</span>
                <input
                  type="time"
                  value={briefTime}
                  onChange={(e) => setBriefTime(e.target.value)}
                  className="bg-transparent font-mono text-xs text-[#F4F2EC] outline-none"
                />
              </label>

              <label className="flex items-center justify-between gap-2 rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3.5 py-2 text-xs text-zinc-400">
                <span>{t('briefing_voice_label')}</span>
                <select
                  value={briefVoice}
                  onChange={(e) => setBriefVoice(e.target.value as VoiceName)}
                  className="bg-transparent font-mono text-xs text-[#F4F2EC] outline-none"
                >
                  {VOICES.map((v) => (
                    <option key={v} value={v} className="bg-[#0B0C0F]">
                      {v}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
              <button
                type="button"
                disabled={generatingBrief}
                onClick={() => void handleGenerateBriefing()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-amber-300/35 bg-amber-300/12 px-3.5 py-2 text-xs font-medium text-amber-100 transition hover:bg-amber-300/20 disabled:opacity-50"
              >
                {generatingBrief ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5 text-amber-300" />
                )}
                <span>{generatingBrief ? t('briefing_generating') : t('briefing_refresh')}</span>
              </button>

              <button
                type="button"
                disabled={savingBrief}
                onClick={() => void handleSaveBriefingPrefs()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-amber-300 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-50"
              >
                {briefSavedMsg ? <Check className="h-3.5 w-3.5" /> : null}
                <span>{briefSavedMsg ? t('briefing_saved') : t('briefing_save_prefs')}</span>
              </button>
            </div>
          </div>

          {briefing && (
            <div className="rounded-2xl border border-amber-300/25 bg-[#12151D] p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-amber-200">
                    {briefing.briefing_date}
                  </p>
                  <h3
                    className="mt-0.5 text-xl text-[#F4F2EC]"
                    style={{ fontFamily: 'var(--font-serif)' }}
                  >
                    {briefing.headline}
                  </h3>
                </div>
                <SpeakButton
                  text={briefing.spoken_script || briefing.summary}
                  voice={briefVoice}
                  label={t('briefing_play')}
                />
              </div>
              <p className="mt-2.5 text-xs leading-relaxed text-zinc-300">{briefing.summary}</p>
              {(briefing.highlights ?? []).length > 0 && (
                <ul className="mt-3 space-y-1.5 text-xs text-zinc-300">
                  {(briefing.highlights ?? []).map((h, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-300" />
                      <span>{h}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: BRIDGES (.ics FEED, TELEGRAM) & VIRAL AI LOCK GAME */}
      {tab === 'bridges' && (
        <div className="space-y-4">
          {loadingBridges && (
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-300" />
              Loading integrations…
            </div>
          )}

          {/* Live Calendar .ics Feed */}
          <div className="rounded-2xl border border-white/[0.1] bg-[#12151D] p-5">
            <div className="flex items-center gap-2">
              <CalendarDays className="h-4 w-4 text-amber-300" />
              <h3 className="text-sm font-semibold text-[#F4F2EC]">{t('cal_feed_title')}</h3>
            </div>
            <p className="mt-1 text-xs text-zinc-400">{t('cal_feed_desc')}</p>

            {feedInfo && (
              <div className="mt-3.5 space-y-2.5">
                <div className="flex items-center gap-2 rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3 py-2 font-mono text-[11px] text-amber-200">
                  <span className="min-w-0 flex-1 truncate">{feedInfo.https_url}</span>
                  <button
                    type="button"
                    onClick={() => void copyVal('ics', feedInfo.https_url)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-amber-300 px-2.5 py-1 text-[11px] font-semibold text-[#0B0C0F]"
                  >
                    {copiedKey === 'ics' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                    <span>{copiedKey === 'ics' ? t('notes_copied') : t('cal_feed_copy')}</span>
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <a
                    href={feedInfo.webcal_url}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-amber-300/35 bg-amber-300/12 px-3 py-1.5 text-xs font-medium text-amber-100 hover:bg-amber-300/20"
                  >
                    <span>{t('cal_feed_apple')}</span>
                    <ArrowUpRight className="h-3.5 w-3.5" />
                  </a>
                  <button
                    type="button"
                    onClick={async () => {
                      const next = await api.rotateCalendarFeedUrl()
                      setFeedInfo(next)
                    }}
                    className="rounded-xl border border-white/[0.08] px-3 py-1.5 text-xs text-zinc-400 hover:text-zinc-200"
                  >
                    {t('cal_feed_rotate')}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Personal Telegram Bot Bridge */}
          <div className="rounded-2xl border border-white/[0.1] bg-[#12151D] p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Send className="h-4 w-4 text-sky-300" />
                <h3 className="text-sm font-semibold text-[#F4F2EC]">{t('tg_title')}</h3>
              </div>
              {tgInfo && (
                <span
                  className={`rounded-full border px-2.5 py-0.5 font-mono text-[10px] ${
                    tgInfo.linked
                      ? 'border-emerald-400/35 bg-emerald-400/15 text-emerald-200'
                      : 'border-white/10 bg-white/5 text-zinc-400'
                  }`}
                >
                  {tgInfo.linked
                    ? `${t('tg_connected')}${tgInfo.telegram_username ? ` (@${tgInfo.telegram_username})` : ''}`
                    : t('tg_not_linked')}
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-zinc-400">{t('tg_desc')}</p>

            {tgInfo && (
              <div className="mt-3.5 space-y-2.5">
                {!tgInfo.bot_configured && (
                  <p className="rounded-lg border border-amber-300/25 bg-amber-300/[0.06] px-3 py-2 text-[11px] text-amber-200">
                    {t('tg_bot_unconfigured')}
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={async () => {
                      const res = await api.createTelegramLinkCode()
                      setTgInfo((prev) =>
                        prev
                          ? { ...prev, link_code: res.link_code, deep_link: res.deep_link }
                          : prev,
                      )
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-sky-400/20 px-3.5 py-2 text-xs font-medium text-sky-100 transition hover:bg-sky-400/30"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>{t('tg_generate_code')}</span>
                  </button>

                  {tgInfo.linked && (
                    <button
                      type="button"
                      onClick={async () => {
                        await api.unlinkTelegram()
                        setTgInfo((prev) =>
                          prev ? { ...prev, linked: false, telegram_username: null } : prev,
                        )
                      }}
                      className="inline-flex items-center gap-1 rounded-xl border border-rose-400/30 px-3 py-2 text-xs text-rose-200 hover:bg-rose-500/10"
                    >
                      <Unlink className="h-3.5 w-3.5" />
                      <span>{t('tg_unlink')}</span>
                    </button>
                  )}
                </div>

                {tgInfo.link_code && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-sky-400/25 bg-[#0B0C0F] px-3.5 py-2.5 font-mono text-xs text-sky-200">
                    <span>/start {tgInfo.link_code}</span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void copyVal('tg', `/start ${tgInfo.link_code}`)}
                        className="rounded-md bg-white/10 px-2 py-1 text-[10px] text-white"
                      >
                        {copiedKey === 'tg' ? t('notes_copied') : t('notes_copy')}
                      </button>
                      {tgInfo.deep_link && (
                        <a
                          href={tgInfo.deep_link}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-md bg-sky-400 px-2.5 py-1 text-[10px] font-semibold text-[#0B0C0F]"
                        >
                          <span>Open Telegram</span>
                          <ArrowUpRight className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Viral "Try to Crack My AI Lock" Creator */}
          <div className="rounded-2xl border border-emerald-400/20 bg-[#12151D] p-5">
            <div className="flex items-center gap-2">
              <Lock className="h-4 w-4 text-emerald-300" />
              <h3 className="text-sm font-semibold text-[#F4F2EC]">{t('viral_lock_title')}</h3>
            </div>
            <p className="mt-1 text-xs text-zinc-400">{t('viral_lock_desc')}</p>

            {createdLock ? (
              <div className="mt-3.5 space-y-2.5 rounded-xl border border-emerald-400/30 bg-emerald-400/[0.07] p-3.5">
                <p className="text-xs font-semibold text-emerald-100">
                  🔒 “{createdLock.title}” is ready to share!
                </p>
                <div className="flex items-center gap-2 rounded-lg bg-[#0B0C0F] px-3 py-2 font-mono text-[11px] text-amber-200">
                  <span className="min-w-0 flex-1 truncate">{createdLock.url}</span>
                  <button
                    type="button"
                    onClick={() => void copyVal('vlock', createdLock.url)}
                    className="rounded-md bg-amber-300 px-2.5 py-1 text-[10px] font-semibold text-[#0B0C0F]"
                  >
                    {copiedKey === 'vlock' ? t('notes_copied') : t('notes_copy')}
                  </button>
                </div>
                <div className="flex gap-2">
                  <a
                    href={`/lock/${createdLock.slug}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-[#0B0C0F]"
                  >
                    <span>Play Now</span>
                    <ArrowUpRight className="h-3.5 w-3.5" />
                  </a>
                  <button
                    type="button"
                    onClick={() => setCreatedLock(null)}
                    className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-zinc-300"
                  >
                    New Lock
                  </button>
                </div>
              </div>
            ) : (
              <div className="mt-3.5 space-y-2.5">
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <input
                    type="text"
                    value={lockTitle}
                    onChange={(e) => setLockTitle(e.target.value)}
                    placeholder={t('viral_lock_name_ph')}
                    className="rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-emerald-400/45"
                  />
                  <input
                    type="text"
                    value={lockTeaser}
                    onChange={(e) => setLockTeaser(e.target.value)}
                    placeholder={t('viral_lock_teaser_ph')}
                    className="rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-emerald-400/45"
                  />
                </div>
                <textarea
                  rows={2}
                  value={lockRule}
                  onChange={(e) => setLockRule(e.target.value)}
                  placeholder={t('viral_lock_rule_ph')}
                  className="w-full resize-none rounded-xl border border-white/[0.08] bg-[#0B0C0F] p-3 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-emerald-400/45"
                />
                <button
                  type="button"
                  disabled={creatingLock || !lockTitle.trim() || lockRule.trim().length < 8}
                  onClick={() => void handleCreateViralLock()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-45"
                >
                  {creatingLock ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Lock className="h-3.5 w-3.5" />
                  )}
                  <span>{t('viral_lock_create')}</span>
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
