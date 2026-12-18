import { useState } from 'react'
import {
  Check,
  CreditCard,
  Flame,
  Landmark,
  Loader2,
  ShieldCheck,
  Sparkles,
  Star,
  Trash2,
  Zap,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import {
  api,
  type AgenticCheckoutResponse,
  type BillingCard,
  type Goal,
  type TokenWallet,
  type UserDecision,
} from '../../api/client'
import { useI18n } from '../../i18n/LanguageContext'

interface Props {
  goal: Goal
  card: BillingCard
  busy: boolean
  onDecide: (decision: UserDecision) => void
  onPaymentCompleted?: (wallet: TokenWallet, reply: string) => void
}

function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n % 1_000_000 === 0 ? 0 : 1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(n % 1_000 === 0 ? 0 : 1)}k`
  return String(n)
}

export function BillingCardView({ goal, card, busy, onDecide, onPaymentCompleted }: Props) {
  const { t } = useI18n()
  const [loadingPlan, setLoadingPlan] = useState<string | null>(null)
  const [sandboxOrder, setSandboxOrder] = useState<AgenticCheckoutResponse | null>(null)
  const [settling, setSettling] = useState(false)
  const [errMsg, setErrMsg] = useState<string | null>(null)
  const [saveCard, setSaveCard] = useState(true)
  const [useSavedCard, setUseSavedCard] = useState(Boolean(card.saved_card))

  const savedCard = card.saved_card ?? null
  const activeSavedMode = Boolean(savedCard) && useSavedCard
  const pct = Math.min(100, Math.round((card.tokens_used / Math.max(1, card.tokens_limit)) * 100))

  const canOneClickPack = (packId: string, billingCycle?: string) => {
    if (!activeSavedMode || !savedCard) return false
    if (savedCard.mode === 'card') return true
    // Subscription saved card supports instant 1-click for its bound monthly plan (or any plan in sandbox)
    if (card.bog_mode === 'sandbox') return true
    return billingCycle === 'monthly' && (!savedCard.saved_plan_id || savedCard.saved_plan_id === packId)
  }

  const startCheckout = async (
    planId: 'spark' | 'pro_monthly' | 'studio_monthly' | 'pro' | 'studio',
    billingCycle?: string,
  ) => {
    setLoadingPlan(planId)
    setErrMsg(null)
    const instantWithSaved = canOneClickPack(planId, billingCycle)
    try {
      const res = await api.startBogCheckout(planId, goal.id, card.pending_intent, {
        save_card: saveCard,
        use_saved_card: instantWithSaved,
      })
      if (res.mode === 'bog_saved_instant' && res.wallet) {
        onPaymentCompleted?.(res.wallet, res.agent_note)
        return
      }
      if (res.mode === 'bog_live' && res.redirect_url) {
        window.location.href = res.redirect_url
        return
      }
      setSandboxOrder(res)
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Checkout failed')
    } finally {
      setLoadingPlan(null)
    }
  }

  const settleSandbox = async (outcome: 'paid' | 'failed') => {
    if (!sandboxOrder) return
    setSettling(true)
    setErrMsg(null)
    try {
      const res = await api.completeBogSandbox(sandboxOrder.order.id, outcome)
      setSandboxOrder(null)
      onPaymentCompleted?.(res.wallet, res.agent_reply)
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not settle sandbox order')
    } finally {
      setSettling(false)
    }
  }

  return (
    <motion.article
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -10 }}
      transition={{ duration: 0.2 }}
      className="relative w-full min-w-0 overflow-hidden rounded-2xl border border-[#F96302]/35 bg-[#13151B] shadow-[0_24px_60px_-30px_rgba(0,0,0,0.9)]"
    >
      {/* Bank of Georgia warm orange-amber accent */}
      <div className="h-[2px] w-full bg-gradient-to-r from-[#F96302] via-amber-300/80 to-transparent" />

      <div className="p-4 sm:p-6">
        {/* Meta Row */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#F96302]/35 bg-[#F96302]/15 px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wider text-orange-200">
              <Landmark className="h-3 w-3 shrink-0" />
              {t('bog_badge')}
            </span>
            <span className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-0.5 font-mono text-[10px] uppercase text-zinc-400">
              {card.bog_mode === 'live' ? t('bog_live') : t('bog_sandbox')}
            </span>
          </div>

          <button
            type="button"
            disabled={busy}
            onClick={() => onDecide({ action: 'drop' })}
            className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs text-zinc-500 transition hover:bg-rose-500/10 hover:text-rose-300"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>{t('dismiss')}</span>
          </button>
        </div>

        {/* Headline & Agent Note */}
        <h2
          className="mt-3 break-words text-2xl sm:text-[26px] leading-tight text-[#F4F2EC]"
          style={{ fontFamily: 'var(--font-serif)' }}
        >
          {card.headline}
        </h2>
        <p className="mt-1.5 break-words text-sm leading-relaxed text-zinc-400">{card.agent_note}</p>

        {/* Fuel Gauge Bar */}
        <div className="mt-4 min-w-0 rounded-xl border border-white/[0.07] bg-[#0C0E13] p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-1.5 text-xs">
            <span className="inline-flex items-center gap-1.5 text-zinc-300">
              <Flame className="h-3.5 w-3.5 shrink-0 text-amber-300" />
              <span>
                <strong>{card.tokens_remaining.toLocaleString()}</strong> {t('tokens_remaining')}
              </span>
            </span>
            <span className="font-mono text-[11px] text-zinc-500">
              {card.tokens_used.toLocaleString()} / {card.tokens_limit.toLocaleString()} {t('tokens_used_of')} ({pct}%)
            </span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.07]">
            <div
              style={{ width: `${pct}%` }}
              className={`h-full rounded-full transition-all ${
                pct >= 95 ? 'bg-rose-400' : pct >= 75 ? 'bg-amber-300' : 'bg-emerald-400'
              }`}
            />
          </div>
          {card.pending_intent && (
            <p className="mt-2.5 flex min-w-0 items-center gap-1.5 text-[11px] text-amber-200/90">
              <Sparkles className="h-3 w-3 shrink-0" />
              <span className="min-w-0 truncate">
                {t('will_autorun')} “{card.pending_intent}”
              </span>
            </p>
          )}
        </div>

        {errMsg && <p className="mt-3 text-xs text-rose-300">{errMsg}</p>}

        {/* Saved Card 1-Click Bar OR Save Card Toggle */}
        {!sandboxOrder && (
          <div className="mt-4">
            {savedCard ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-400/25 bg-emerald-400/[0.06] px-3.5 py-2.5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-400/15 text-emerald-300">
                    <CreditCard className="h-3.5 w-3.5" />
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-xs font-semibold text-emerald-100">
                      {savedCard.brand} {savedCard.mask}
                      {savedCard.expiry ? ` · ${savedCard.expiry}` : ''}
                    </p>
                    <p className="truncate text-[11px] text-emerald-300/80">
                      {activeSavedMode ? t('saved_card_ready') : t('save_card_pci_note')}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setUseSavedCard((v) => !v)}
                  className="shrink-0 rounded-lg border border-white/15 bg-white/[0.05] px-2.5 py-1 text-[11px] font-medium text-zinc-200 transition hover:bg-white/[0.1]"
                >
                  {activeSavedMode ? t('saved_card_use_new') : t('saved_card_use_saved')}
                </button>
              </div>
            ) : (
              <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-white/[0.08] bg-white/[0.025] px-3.5 py-2.5 transition hover:border-white/15">
                <input
                  type="checkbox"
                  checked={saveCard}
                  onChange={(e) => setSaveCard(e.target.checked)}
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[#F96302]"
                />
                <div className="min-w-0">
                  <p className="text-xs font-medium text-zinc-200">{t('save_card_checkbox')}</p>
                  <p className="text-[11px] text-zinc-500">{t('save_card_pci_note')}</p>
                </div>
              </label>
            )}
          </div>
        )}

        {/* Interactive BOG Sandbox Checkout Panel OR Pack Selector */}
        <AnimatePresence mode="wait">
          {sandboxOrder ? (
            <motion.div
              key="sandbox"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="mt-5 rounded-xl border border-[#F96302]/40 bg-[#191310] p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#F96302] text-white">
                    <Landmark className="h-4 w-4" />
                  </div>
                  <div>
                    <p className="text-sm font-semibold text-[#F4F2EC]">
                      Bank of Georgia · Interactive Sandbox
                    </p>
                    <p className="font-mono text-[10px] text-orange-200/75">
                      Order {sandboxOrder.order.id} · +{sandboxOrder.order.tokens_amount.toLocaleString()} tokens
                    </p>
                  </div>
                </div>
                <span className="font-mono text-lg font-semibold text-orange-200">
                  {sandboxOrder.order.amount_gel.toFixed(2)} GEL
                </span>
              </div>

              <p className="mt-3 text-xs leading-relaxed text-zinc-300">
                {sandboxOrder.agent_note}
              </p>

              <div className="mt-4 flex flex-wrap items-center gap-2.5">
                <button
                  type="button"
                  disabled={settling}
                  onClick={() => void settleSandbox('paid')}
                  className="inline-flex items-center gap-2 rounded-xl bg-[#F96302] px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-[#ff741a] disabled:opacity-50"
                >
                  {settling ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <CreditCard className="h-3.5 w-3.5" />
                  )}
                  <span>Confirm BOG Payment ({sandboxOrder.order.amount_gel.toFixed(0)} GEL)</span>
                </button>

                <button
                  type="button"
                  disabled={settling}
                  onClick={() => void settleSandbox('failed')}
                  className="rounded-xl border border-white/12 bg-white/[0.04] px-3.5 py-2.5 text-xs text-zinc-300 transition hover:bg-white/[0.08]"
                >
                  Cancel / Simulate Fail
                </button>
              </div>
            </motion.div>
          ) : (
            <motion.div
              key="packs"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="mt-5 grid gap-3 sm:grid-cols-3"
            >
              {card.packs.map((pack) => {
                const isLoading = loadingPlan === pack.id
                return (
                  <div
                    key={pack.id}
                    className={`flex flex-col justify-between rounded-xl border p-4 transition-all ${
                      pack.recommended
                        ? 'border-[#F96302]/45 bg-[#F96302]/[0.06]'
                        : 'border-white/[0.08] bg-[#0E1015] hover:border-white/20'
                    }`}
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="text-sm font-semibold text-[#F4F2EC]">{pack.name}</h3>
                        {pack.recommended && (
                          <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-[#F96302]/20 px-2 py-0.5 text-[10px] font-semibold uppercase text-orange-200">
                            <Star className="h-2.5 w-2.5 fill-orange-300 text-orange-300" />
                            Best
                          </span>
                        )}
                      </div>

                      {pack.model_label && (
                        <div className="mt-2">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                              pack.model_id?.includes('astra')
                                ? 'border-violet-400/40 bg-violet-400/15 text-violet-200'
                                : pack.model_id?.includes('sol')
                                  ? 'border-amber-300/40 bg-amber-300/15 text-amber-200'
                                  : 'border-sky-400/35 bg-sky-400/12 text-sky-200'
                            }`}
                          >
                            {pack.model_label}
                          </span>
                        </div>
                      )}

                      <div className="mt-2 flex flex-wrap items-baseline gap-1.5">
                        <span className="font-mono text-xl font-semibold text-[#F4F2EC]">
                          {pack.amount_gel.toFixed(0)} ₾
                          {pack.billing_cycle === 'monthly' && (
                            <span className="text-xs font-normal text-zinc-400">/mo</span>
                          )}
                        </span>
                        <span className="font-mono text-xs text-emerald-300">
                          +{formatTokens(pack.tokens)}
                          {pack.billing_cycle === 'monthly' ? '/mo' : ''}
                        </span>
                      </div>

                      <p className="mt-2 text-xs leading-relaxed text-zinc-400">{pack.tagline}</p>

                      <ul className="mt-3 space-y-1.5">
                        {(pack.highlights || []).map((h, i) => (
                          <li key={i} className="flex items-start gap-1.5 text-[11px] text-zinc-300">
                            <Check className="mt-0.5 h-3 w-3 shrink-0 text-emerald-400" />
                            <span>{h}</span>
                          </li>
                        ))}
                      </ul>
                    </div>

                    <button
                      type="button"
                      disabled={Boolean(loadingPlan) || busy}
                      onClick={() =>
                        void startCheckout(
                          pack.id as 'spark' | 'pro_monthly' | 'studio_monthly' | 'pro' | 'studio',
                          pack.billing_cycle,
                        )
                      }
                      className={`mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition disabled:opacity-40 ${
                        canOneClickPack(pack.id, pack.billing_cycle)
                          ? 'bg-emerald-500 text-zinc-950 hover:bg-emerald-400'
                          : pack.recommended
                            ? 'bg-[#F96302] text-white hover:bg-[#ff741a]'
                            : 'bg-white/[0.09] text-[#F4F2EC] hover:bg-white/[0.16]'
                      }`}
                    >
                      {isLoading ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : canOneClickPack(pack.id, pack.billing_cycle) ? (
                        <Zap className="h-3.5 w-3.5" />
                      ) : (
                        <Landmark className="h-3.5 w-3.5" />
                      )}
                      <span>
                        {isLoading
                          ? canOneClickPack(pack.id, pack.billing_cycle)
                            ? t('charging_saved_card')
                            : t('opening_bog')
                          : canOneClickPack(pack.id, pack.billing_cycle) && savedCard
                            ? `${t('one_click_pay_prefix')} ${pack.amount_gel.toFixed(0)} ₾${pack.billing_cycle === 'monthly' ? '/mo' : ''} · ${savedCard.mask}`
                            : `${t('pay_bog_prefix')} ${pack.amount_gel.toFixed(0)} ₾${pack.billing_cycle === 'monthly' ? '/mo' : ''} · BOG`}
                      </span>
                    </button>
                  </div>
                )
              })}
            </motion.div>
          )}
        </AnimatePresence>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] pt-3 text-[11px] text-zinc-500">
          <span className="inline-flex items-center gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            {t('bog_footer')}
          </span>
          <span className="font-mono">{t('free_allowance_note')}</span>
        </div>
      </div>
    </motion.article>
  )
}
