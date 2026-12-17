import { useState } from 'react'
import { Bot, Check, Play, User } from 'lucide-react'
import type { Goal, PlanCard, UserDecision } from '../../api/client'
import { useI18n } from '../../i18n/LanguageContext'
import { DecisionCardShell } from './DecisionCardShell'

interface Props {
  goal: Goal
  card: PlanCard
  busy: boolean
  onDecide: (decision: UserDecision) => void
}

export function PlanCardView({ goal, card, busy, onDecide }: Props) {
  const { t } = useI18n()
  const [enabledIds, setEnabledIds] = useState<string[]>(() =>
    card.steps.filter((s) => s.enabled !== false).map((s) => s.id),
  )

  const toggle = (id: string) => {
    setEnabledIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }

  return (
    <DecisionCardShell
      goal={goal}
      cardBadge={t('badge_plan')}
      headline={card.headline}
      agentNote={card.agent_note}
      steeringChips={card.steering_chips ?? []}
      busy={busy}
      onDecide={onDecide}
    >
      <div className="space-y-2">
        {card.steps.map((step, idx) => {
          const active = enabledIds.includes(step.id)
          return (
            <button
              key={step.id}
              type="button"
              onClick={() => toggle(step.id)}
              className={`flex w-full items-start gap-3 rounded-xl border p-3.5 text-left transition ${
                active
                  ? 'border-white/[0.1] bg-[#0E1015] hover:border-white/20'
                  : 'border-white/[0.04] bg-[#0B0C0F]/60 opacity-45'
              }`}
            >
              <span
                className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md border transition ${
                  active
                    ? 'border-emerald-400/60 bg-emerald-400/15 text-emerald-300'
                    : 'border-white/15 bg-transparent text-transparent'
                }`}
              >
                <Check className="h-3 w-3" />
              </span>

              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
                  <span className="font-mono text-[11px] text-zinc-500">0{idx + 1}</span>
                  <span className="break-words text-sm font-medium text-[#F4F2EC]">{step.title}</span>
                  <span
                    className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      step.owner === 'agent'
                        ? 'bg-emerald-400/10 text-emerald-300'
                        : 'bg-amber-400/10 text-amber-200'
                    }`}
                  >
                    {step.owner === 'agent' ? <Bot className="h-2.5 w-2.5" /> : <User className="h-2.5 w-2.5" />}
                    {step.owner === 'agent' ? t('owner_agent') : t('owner_you')}
                  </span>
                  {step.eta && <span className="font-mono text-[11px] text-zinc-500">{step.eta}</span>}
                </div>
                <p className="mt-1 break-words text-xs leading-relaxed text-zinc-400">{step.detail}</p>
              </div>
            </button>
          )
        })}
      </div>

      <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
        <span className="text-xs text-zinc-500">
          {enabledIds.length}/{card.steps.length} {t('plan_active_hint')}
        </span>
        <button
          type="button"
          disabled={busy || enabledIds.length === 0}
          onClick={() =>
            onDecide({
              action: 'approve',
              enabled_step_ids: enabledIds,
            })
          }
          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-300 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40 sm:w-auto"
        >
          <Play className="h-3.5 w-3.5 fill-current" />
          <span>{t('greenlight_plan')}</span>
        </button>
      </div>
    </DecisionCardShell>
  )
}
