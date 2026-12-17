import { Check, ExternalLink, Search, Star } from 'lucide-react'
import type { ChoiceCard, Goal, UserDecision } from '../../api/client'
import { useI18n } from '../../i18n/LanguageContext'
import { DecisionCardShell } from './DecisionCardShell'

interface Props {
  goal: Goal
  card: ChoiceCard
  busy: boolean
  onDecide: (decision: UserDecision) => void
}

export function ChoiceCardView({ goal, card, busy, onDecide }: Props) {
  const { t } = useI18n()
  return (
    <DecisionCardShell
      goal={goal}
      cardBadge={t('badge_choice')}
      headline={card.headline}
      agentNote={card.agent_note}
      steeringChips={card.steering_chips ?? []}
      busy={busy}
      onDecide={onDecide}
    >
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {card.options.map((opt) => {
          const fallbackSearchUrl = `https://www.google.com/search?q=${encodeURIComponent(
            opt.shop_query || opt.title,
          )}`
          const href = opt.url || fallbackSearchUrl
          const isDirectUrl = Boolean(opt.url)

          return (
            <div
              key={opt.id}
              className={`flex min-w-0 flex-col justify-between rounded-xl border p-3.5 transition-all sm:p-4 ${
                opt.recommended
                  ? 'border-amber-300/35 bg-amber-300/[0.04]'
                  : 'border-white/[0.08] bg-[#0E1015] hover:border-white/20'
              }`}
            >
              <div className="min-w-0">
                <div className="flex items-start justify-between gap-2">
                  <h3 className="min-w-0 break-words text-sm font-semibold text-[#F4F2EC] leading-snug">
                    {opt.title}
                  </h3>
                  {opt.recommended && (
                    <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-amber-300/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-200">
                      <Star className="h-2.5 w-2.5 fill-amber-300 text-amber-300" />
                      {t('top_pick')}
                    </span>
                  )}
                </div>

                {opt.price_or_metric && (
                  <p className="mt-1.5 break-words font-mono text-xs text-emerald-300">
                    {opt.price_or_metric}
                  </p>
                )}

                <p className="mt-2 break-words text-xs leading-relaxed text-zinc-400">
                  {opt.subtitle}
                </p>

                {opt.pros && opt.pros.length > 0 && (
                  <ul className="mt-3 space-y-1">
                    {opt.pros.map((pro, idx) => (
                      <li key={idx} className="flex min-w-0 items-start gap-1.5 text-xs text-zinc-300">
                        <Check className="mt-0.5 h-3 w-3 shrink-0 text-emerald-400" />
                        <span className="min-w-0 break-words">{pro}</span>
                      </li>
                    ))}
                  </ul>
                )}

                {opt.tradeoff && (
                  <p className="mt-2.5 break-words border-t border-white/[0.05] pt-2 text-[11px] text-zinc-500">
                    {t('tradeoff')} {opt.tradeoff}
                  </p>
                )}
              </div>

              <div className="mt-4 flex items-center gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    onDecide({
                      action: 'select_option',
                      selected_option_id: opt.id,
                    })
                  }
                  className={`flex-1 rounded-lg px-3 py-2 text-xs font-semibold transition disabled:opacity-40 ${
                    opt.recommended
                      ? 'bg-amber-300 text-[#0B0C0F] hover:bg-amber-200'
                      : 'bg-white/[0.08] text-[#F4F2EC] hover:bg-white/[0.15]'
                  }`}
                >
                  {t('pick_this')}
                </button>
                <a
                  href={href}
                  target="_blank"
                  rel="noreferrer"
                  title={isDirectUrl ? t('open_source') : t('inspect_google')}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 text-zinc-300 transition hover:border-amber-300/40 hover:text-amber-100"
                >
                  {isDirectUrl ? (
                    <ExternalLink className="h-3.5 w-3.5" />
                  ) : (
                    <Search className="h-3.5 w-3.5" />
                  )}
                </a>
              </div>
            </div>
          )
        })}
      </div>
    </DecisionCardShell>
  )
}
