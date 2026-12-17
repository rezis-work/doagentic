import { useEffect, useState } from 'react'
import { Check, Copy, Wand2 } from 'lucide-react'
import type { DraftCard, Goal, UserDecision } from '../../api/client'
import { useI18n } from '../../i18n/LanguageContext'
import { DecisionCardShell } from './DecisionCardShell'

interface Props {
  goal: Goal
  card: DraftCard
  busy: boolean
  onDecide: (decision: UserDecision) => void
}

export function DraftCardView({ goal, card, busy, onDecide }: Props) {
  const { t } = useI18n()
  const [body, setBody] = useState(card.body)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    setBody(card.body)
  }, [card.body])

  const approveAndCopy = async () => {
    try {
      await navigator.clipboard.writeText(body)
      setCopied(true)
      setTimeout(() => setCopied(false), 1200)
    } catch {
      // Clipboard optional
    }
    onDecide({ action: 'approve', edited_body: body })
  }

  return (
    <DecisionCardShell
      goal={goal}
      cardBadge={`${t('badge_draft')} · ${card.draft_kind ?? 'message'}`}
      headline={card.headline}
      agentNote={card.agent_note}
      steeringChips={card.steering_chips ?? []}
      busy={busy}
      onDecide={onDecide}
    >
      <div className="min-w-0 rounded-xl border border-white/[0.08] bg-[#0C0E13] p-3.5 sm:p-4">
        {(card.recipient || card.subject) && (
          <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 border-b border-white/[0.06] pb-3 text-xs">
            {card.recipient && (
              <span className="break-words text-zinc-400">
                {t('to_label')} <strong className="font-medium text-zinc-200">{card.recipient}</strong>
              </span>
            )}
            {card.subject && (
              <span className="break-words text-zinc-400">
                {t('subject_label')} <strong className="font-medium text-zinc-200">{card.subject}</strong>
              </span>
            )}
          </div>
        )}

        <textarea
          value={body}
          onChange={(e) => setBody(e.target.value)}
          rows={Math.min(10, Math.max(4, body.split('\n').length + 1))}
          className="w-full min-w-0 resize-y bg-transparent text-sm leading-relaxed text-[#F4F2EC] focus:outline-none"
        />

        {/* Instant 1-tap Tone Dials */}
        <div className="mt-3 flex flex-col gap-3 border-t border-white/[0.06] pt-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-[11px] text-zinc-500">
              <Wand2 className="h-3 w-3 shrink-0" /> {t('tone_label')}
            </span>
            {(card.tone_chips ?? []).map((tone) => (
              <button
                key={tone}
                type="button"
                disabled={busy}
                onClick={() => onDecide({ action: 'steer', steer_chip: `Rewrite tone: ${tone}` })}
                className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-zinc-300 transition hover:border-amber-300/40 hover:bg-amber-300/10 hover:text-amber-100 disabled:opacity-40"
              >
                {tone}
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={busy}
            onClick={() => void approveAndCopy()}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-40 sm:w-auto"
          >
            {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
            <span>{copied ? t('copied_approved') : t('approve_copy')}</span>
          </button>
        </div>
      </div>
    </DecisionCardShell>
  )
}
