import { CheckCircle2 } from 'lucide-react'
import type { ConfirmCard, Goal, UserDecision } from '../../api/client'
import { useI18n } from '../../i18n/LanguageContext'
import { DecisionCardShell } from './DecisionCardShell'

interface Props {
  goal: Goal
  card: ConfirmCard
  busy: boolean
  onDecide: (decision: UserDecision) => void
}

export function ConfirmCardView({ goal, card, busy, onDecide }: Props) {
  const { t } = useI18n()
  return (
    <DecisionCardShell
      goal={goal}
      cardBadge={t('badge_confirm')}
      headline={card.headline}
      agentNote={card.agent_note}
      steeringChips={card.steering_chips ?? []}
      busy={busy}
      onDecide={onDecide}
    >
      <div className="min-w-0 rounded-xl border border-white/[0.08] bg-[#0E1015] p-3.5 sm:p-4">
        <p className="break-words text-sm font-medium text-[#F4F2EC]">{card.proposed_action}</p>
        {card.details && card.details.length > 0 && (
          <ul className="mt-3 space-y-1.5">
            {card.details.map((d, idx) => (
              <li key={idx} className="flex min-w-0 items-start gap-2 text-xs text-zinc-400">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-amber-300" />
                <span className="min-w-0 break-words">{d}</span>
              </li>
            ))}
          </ul>
        )}

        <div className="mt-4 flex justify-end">
          <button
            type="button"
            disabled={busy}
            onClick={() => onDecide({ action: 'approve' })}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-40 sm:w-auto"
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            <span>{card.confirm_label || t('approve_handle')}</span>
          </button>
        </div>
      </div>
    </DecisionCardShell>
  )
}
