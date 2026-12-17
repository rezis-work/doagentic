import { useState } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Share2,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { motion } from 'motion/react'
import { api, type AutonomyLevel, type FollowUpSuggestion, type Goal } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { ActionButtonBar } from './ActionButtonBar'
import { SpeakButton } from './SpeakButton'

interface OutcomeDossierProps {
  goal: Goal
  onBack: () => void
  onFollowUp: (intent: string, autonomy: AutonomyLevel) => void
  onDelete: (goalId: string) => void
}

export function OutcomeDossier({ goal, onBack, onFollowUp, onDelete }: OutcomeDossierProps) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [shareCopied, setShareCopied] = useState(false)
  const art = goal.artifact

  const handleShare = async () => {
    if (sharing) return
    setSharing(true)
    try {
      const res = await api.createShare('dossier', goal.id)
      await navigator.clipboard.writeText(res.share_url).catch(() => {})
      setShareCopied(true)
      setTimeout(() => setShareCopied(false), 2600)
    } finally {
      setSharing(false)
    }
  }

  const copyDraft = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // ignore
    }
  }

  const handleFollowUp = (f: FollowUpSuggestion) => {
    onFollowUp(f.intent, f.autonomy || 'prep')
    onBack()
  }

  return (
    <motion.article
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -10 }}
      transition={{ type: 'spring', stiffness: 360, damping: 32 }}
      className="w-full min-w-0 overflow-hidden rounded-2xl border border-emerald-400/20 bg-[#12151C] shadow-[0_28px_70px_-30px_rgba(0,0,0,0.95)]"
    >
      <div className="h-[2px] w-full bg-gradient-to-r from-emerald-400 via-emerald-300/40 to-transparent" />

      <div className="p-4 sm:p-8">
        {/* Top Navigation Row */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 sm:gap-3">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-white/25 hover:bg-white/[0.08]"
          >
            <ArrowLeft className="h-3.5 w-3.5 shrink-0" />
            <span>{t('back_to_stage')}</span>
          </button>

          <div className="flex flex-wrap items-center gap-2">
            <SpeakButton
              text={`${art?.outcome_title || goal.title}. ${art?.summary || ''} ${(art?.highlights || []).slice(0, 4).join('. ')}`}
              compact
            />
            <button
              type="button"
              disabled={sharing}
              onClick={() => void handleShare()}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-zinc-200 transition hover:border-amber-300/40 hover:text-amber-100 disabled:opacity-50"
            >
              {shareCopied ? (
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Share2 className="h-3.5 w-3.5 text-amber-300" />
              )}
              <span>{shareCopied ? t('share_copied') : t('share_btn')}</span>
            </button>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2.5 py-1 text-[11px] font-medium text-emerald-200">
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              {t('outcome_dossier')}
            </span>
            <button
              type="button"
              onClick={() => {
                onDelete(goal.id)
                onBack()
              }}
              className="rounded-lg p-1.5 text-zinc-500 transition hover:bg-rose-500/10 hover:text-rose-300"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Hero */}
        <div className="mt-5 min-w-0 sm:mt-6">
          <p className="break-words font-mono text-[11px] text-zinc-500">
            {t('original_intent')} “{goal.raw_intent}”
          </p>
          <h1
            className="mt-2 break-words text-2xl sm:text-4xl leading-tight text-[#F4F2EC]"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {art?.outcome_title || goal.title}
          </h1>
          <p className="mt-2.5 max-w-2xl break-words text-sm leading-relaxed text-zinc-300">
            {art?.summary}
          </p>
        </div>

        {/* Executable Action Bar */}
        {art?.actions && art.actions.length > 0 && (
          <div className="mt-5 min-w-0 rounded-xl border border-white/[0.08] bg-[#0C0E14] p-3.5 sm:mt-6 sm:p-4">
            <p className="mb-2.5 font-mono text-[10px] uppercase tracking-widest text-zinc-500">
              {t('ready_to_execute')}
            </p>
            <ActionButtonBar actions={art.actions} size="md" />
          </div>
        )}

        {/* Copyable Draft / Ready Text */}
        {art?.copyable_text && (
          <div className="mt-5 min-w-0 rounded-xl border border-white/[0.08] bg-[#0C0E14] p-4 sm:mt-6 sm:p-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                {t('ready_text')}
              </span>
              <button
                type="button"
                onClick={() => void copyDraft(art.copyable_text!)}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-emerald-400/30 bg-emerald-400/10 px-3 py-1 text-xs font-medium text-emerald-200 transition hover:bg-emerald-400/20"
              >
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copied ? t('copied') : t('copy')}</span>
              </button>
            </div>
            <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-[#F4F2EC]">
              {art.copyable_text}
            </p>
          </div>
        )}

        {/* Structured Multi-Section Dossier Grid */}
        {art?.sections && art.sections.length > 0 && (
          <div className="mt-5 grid gap-3.5 sm:mt-6 sm:grid-cols-2 sm:gap-4">
            {art.sections.map((sec, idx) => (
              <div
                key={idx}
                className="min-w-0 rounded-xl border border-white/[0.08] bg-[#0E1016] p-4"
              >
                <h3 className="break-words text-xs font-semibold uppercase tracking-wider text-amber-200/90">
                  {sec.heading}
                </h3>
                <ul className="mt-3 space-y-2">
                  {(sec.items || []).map((item, i) => (
                    <li
                      key={i}
                      className="flex min-w-0 items-start gap-2 text-xs leading-relaxed text-zinc-300"
                    >
                      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400/70" />
                      <span className="min-w-0 break-words">{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}

        {/* Key Highlights (fallback / summary bullets) */}
        {art?.highlights && art.highlights.length > 0 && (!art.sections || art.sections.length === 0) && (
          <div className="mt-5 min-w-0 rounded-xl border border-white/[0.08] bg-[#0E1016] p-4 sm:mt-6 sm:p-5">
            <h3 className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
              {t('key_highlights')}
            </h3>
            <ul className="mt-3 space-y-2">
              {art.highlights.map((h, i) => (
                <li key={i} className="flex min-w-0 items-start gap-2 text-sm text-zinc-300">
                  <Check className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <span className="min-w-0 break-words">{h}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Source Links */}
        {art?.links && art.links.length > 0 && (
          <div className="mt-5 flex flex-wrap items-center gap-2">
            <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
              {t('sources')}
            </span>
            {art.links.map((l, idx) => (
              <a
                key={idx}
                href={l.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex max-w-full items-center gap-1 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-xs text-zinc-300 transition hover:border-amber-300/40 hover:text-amber-100"
              >
                <span className="max-w-[min(200px,68vw)] truncate">{l.label}</span>
                <ExternalLink className="h-3 w-3 shrink-0" />
              </a>
            ))}
          </div>
        )}

        {/* "Keep Going" Follow-up Chaining Pills */}
        {art?.follow_ups && art.follow_ups.length > 0 && (
          <div className="mt-6 border-t border-white/[0.07] pt-5 sm:mt-7">
            <div className="flex items-center gap-1.5 text-xs text-zinc-400">
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-amber-300" />
              <span className="font-medium text-zinc-300">{t('keep_going')}</span>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {art.follow_ups.map((f, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => handleFollowUp(f)}
                  className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-amber-300/25 bg-amber-300/[0.08] px-3.5 py-1.5 text-left text-xs font-medium text-amber-100 transition hover:border-amber-300/50 hover:bg-amber-300/15"
                >
                  <span className="break-words">{f.label}</span>
                  <ArrowUpRight className="h-3.5 w-3.5 shrink-0" />
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </motion.article>
  )
}
