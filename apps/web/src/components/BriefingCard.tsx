import { useState } from 'react'
import { ChevronDown, ChevronUp, Loader2, RefreshCw, Sparkles, Sun } from 'lucide-react'
import { api, type BriefingPrefs, type MorningBriefing } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { SpeakButton } from './SpeakButton'

interface BriefingCardProps {
  briefing: MorningBriefing | null
  prefs: BriefingPrefs | null
  onBriefingUpdated: (next: MorningBriefing) => void
  onOpenRadar: () => void
}

export function BriefingCard({
  briefing,
  prefs,
  onBriefingUpdated,
  onOpenRadar,
}: BriefingCardProps) {
  const { t } = useI18n()
  const [expanded, setExpanded] = useState(false)
  const [generating, setGenerating] = useState(false)

  const handleGenerate = async () => {
    if (generating) return
    setGenerating(true)
    try {
      const next = await api.generateBriefing()
      onBriefingUpdated(next)
      setExpanded(true)
    } catch {
      // ignore transient error
    } finally {
      setGenerating(false)
    }
  }

  if (!briefing) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-300/20 bg-gradient-to-r from-amber-300/[0.06] via-[#12151D] to-[#12151D] px-4 py-3">
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-amber-300/25 bg-amber-300/12 text-amber-300">
            <Sun className="h-4 w-4" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="font-mono text-[10px] uppercase tracking-wider text-amber-200/90">
              {t('briefing_label')} · {prefs?.time_local || '08:30'}
            </p>
            <p className="truncate text-xs text-zinc-400">{t('briefing_empty')}</p>
          </div>
        </div>
        <button
          type="button"
          disabled={generating}
          onClick={() => void handleGenerate()}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-amber-300/15 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-300/25 disabled:opacity-50"
        >
          {generating ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Sparkles className="h-3.5 w-3.5 text-amber-300" />
          )}
          <span>{generating ? t('briefing_generating') : t('briefing_refresh')}</span>
        </button>
      </div>
    )
  }

  const highlights = briefing.highlights ?? []
  const spoken = briefing.spoken_script || `${briefing.headline}. ${briefing.summary}`

  return (
    <div className="overflow-hidden rounded-2xl border border-amber-300/22 bg-gradient-to-br from-amber-300/[0.07] via-[#12151D] to-[#12151D]">
      <div className="flex flex-wrap items-center justify-between gap-2.5 px-4 py-3.5">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex min-w-0 flex-1 items-start gap-2.5 text-left"
        >
          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-amber-300/30 bg-amber-300/12 text-amber-300">
            <Sun className="h-4 w-4" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[10px] uppercase tracking-wider text-amber-200/85">
                {t('briefing_label')} · {briefing.briefing_date}
              </span>
            </div>
            <h3
              className="mt-0.5 truncate text-base text-[#F4F2EC]"
              style={{ fontFamily: 'var(--font-serif)' }}
            >
              {briefing.headline}
            </h3>
            {!expanded && (
              <p className="mt-0.5 line-clamp-1 text-xs text-zinc-400">{briefing.summary}</p>
            )}
          </div>
        </button>

        <div className="flex shrink-0 items-center gap-1.5">
          <SpeakButton
            text={spoken}
            voice={prefs?.voice_name || 'nova'}
            label={t('briefing_play')}
          />
          <button
            type="button"
            disabled={generating}
            onClick={() => void handleGenerate()}
            title={t('briefing_refresh')}
            className="rounded-full border border-white/[0.09] bg-white/[0.03] p-1.5 text-zinc-400 transition hover:text-amber-200 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${generating ? 'animate-spin text-amber-300' : ''}`} />
          </button>
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="rounded-full border border-white/[0.09] bg-white/[0.03] p-1.5 text-zinc-400 transition hover:text-white"
          >
            {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="space-y-3 border-t border-white/[0.07] px-4 py-3.5 text-xs">
          <p className="leading-relaxed text-zinc-200">{briefing.summary}</p>

          {highlights.length > 0 && (
            <ul className="space-y-1.5">
              {highlights.map((h, i) => (
                <li key={i} className="flex items-start gap-2 text-zinc-300">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-300/80" />
                  <span className="min-w-0 flex-1 break-words">{h}</span>
                </li>
              ))}
            </ul>
          )}

          {briefing.action_focus && (
            <div className="rounded-xl border border-emerald-400/20 bg-emerald-400/[0.06] px-3 py-2 text-emerald-100">
              <span className="font-mono text-[10px] uppercase tracking-wider text-emerald-300">
                {t('briefing_focus')}:{' '}
              </span>
              <span>{briefing.action_focus}</span>
            </div>
          )}

          <div className="flex justify-end">
            <button
              type="button"
              onClick={onOpenRadar}
              className="font-mono text-[10px] text-amber-200/80 underline-offset-2 hover:underline"
            >
              {t('briefing_schedule_title')} ({prefs?.time_local || '08:30'}) →
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
