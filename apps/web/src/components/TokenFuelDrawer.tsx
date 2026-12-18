import { Flame, Landmark, Sparkles, X } from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import type { TokenWallet } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'

interface TokenFuelDrawerProps {
  open: boolean
  wallet: TokenWallet | null
  onClose: () => void
  onRequestRefuel: () => void
}

export function TokenFuelDrawer({
  open,
  wallet,
  onClose,
  onRequestRefuel,
}: TokenFuelDrawerProps) {
  const { t } = useI18n()
  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs"
          />
          <motion.div
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ type: 'spring', stiffness: 360, damping: 34 }}
            className="pb-safe fixed top-0 right-0 bottom-0 z-50 flex w-full max-w-md flex-col border-l border-white/10 bg-[#111319] px-5 pt-[max(1.5rem,env(safe-area-inset-top))] shadow-2xl sm:p-6"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Flame className="h-5 w-5 text-amber-300" />
                <h2 className="text-lg font-semibold text-[#F4F2EC]">{t('fuel_title')}</h2>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {wallet && (
              <>
                <div className="mt-5 rounded-2xl border border-white/[0.09] bg-[#161922] p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="rounded-full border border-amber-300/30 bg-amber-300/10 px-2.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-amber-200">
                      {wallet.plan_tier.replace('_monthly', ' monthly')} · {t('plan_suffix')}
                    </span>
                    <span className="font-mono text-[10px] text-zinc-500">
                      {wallet.bog_mode === 'live' ? t('bog_live') : t('bog_sandbox')}
                    </span>
                  </div>

                  {wallet.subscription_status === 'active' && wallet.subscription_expires_at && (
                    <p className="mt-2 font-mono text-[10px] text-emerald-300">
                      ✓ Active membership until{' '}
                      {new Date(wallet.subscription_expires_at).toLocaleDateString()}
                    </p>
                  )}

                  <div className="mt-3 flex items-baseline justify-between">
                    <div>
                      <p className="font-mono text-2xl font-semibold text-[#F4F2EC]">
                        {wallet.tokens_remaining.toLocaleString()}
                      </p>
                      <p className="text-[11px] text-zinc-400">{t('tokens_remaining')}</p>
                    </div>
                    <p className="font-mono text-xs text-zinc-400">
                      {wallet.tokens_used.toLocaleString()} / {wallet.tokens_limit.toLocaleString()}
                    </p>
                  </div>

                  <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-white/[0.07]">
                    <div
                      style={{ width: `${wallet.pct_used}%` }}
                      className={`h-full rounded-full transition-all ${
                        wallet.pct_used >= 95
                          ? 'bg-rose-400'
                          : wallet.pct_used >= 75
                            ? 'bg-amber-300'
                            : 'bg-emerald-400'
                      }`}
                    />
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      onClose()
                      onRequestRefuel()
                    }}
                    className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-[#F96302] px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-[#ff741a]"
                  >
                    <Landmark className="h-3.5 w-3.5" />
                    <span>{t('refuel_bog_btn')}</span>
                  </button>
                  <p className="mt-2 text-center text-[11px] text-zinc-500">{t('refuel_hint')}</p>
                </div>

                {wallet.orders && wallet.orders.length > 0 && (
                  <div className="mt-5">
                    <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                      {t('bog_orders')}
                    </p>
                    <div className="mt-2 space-y-2">
                      {wallet.orders.slice(0, 5).map((ord) => (
                        <div
                          key={ord.id}
                          className="flex items-center justify-between rounded-xl border border-white/[0.07] bg-[#141720] px-3 py-2.5 text-xs"
                        >
                          <div>
                            <p className="font-medium text-[#F4F2EC]">
                              +{ord.tokens_amount.toLocaleString()} ({ord.plan_id})
                            </p>
                            <p className="font-mono text-[10px] text-zinc-500">
                              {ord.amount_gel.toFixed(2)} ₾ · {ord.provider}
                            </p>
                          </div>
                          <span
                            className={`rounded-full px-2 py-0.5 font-mono text-[10px] uppercase ${
                              ord.status === 'paid'
                                ? 'bg-emerald-400/15 text-emerald-300'
                                : ord.status === 'failed'
                                  ? 'bg-rose-400/15 text-rose-300'
                                  : 'bg-amber-400/15 text-amber-200'
                            }`}
                          >
                            {ord.status}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div className="mt-5 flex-1 overflow-y-auto">
                  <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                    {t('live_token_ledger')}
                  </p>
                  {wallet.recent_usage && wallet.recent_usage.length > 0 ? (
                    <div className="mt-2 space-y-1.5">
                      {wallet.recent_usage.map((entry) => (
                        <div
                          key={entry.id}
                          className="flex items-center justify-between rounded-lg border border-white/[0.05] bg-[#141720]/70 px-3 py-2"
                        >
                          <div className="min-w-0">
                            <p className="truncate font-mono text-[11px] text-zinc-200">
                              {entry.operation}
                            </p>
                            <p className="font-mono text-[10px] text-zinc-500">
                              in {entry.prompt_tokens} · out {entry.completion_tokens}
                            </p>
                          </div>
                          <span className="shrink-0 font-mono text-xs text-amber-200">
                            -{entry.total_tokens.toLocaleString()}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="mt-2 flex items-center gap-2 rounded-xl border border-dashed border-white/10 p-4 text-xs text-zinc-500">
                      <Sparkles className="h-4 w-4 text-amber-300" />
                      <span>{t('ledger_empty')}</span>
                    </div>
                  )}
                </div>
              </>
            )}
          </motion.div>
        </>
      )}
    </AnimatePresence>
  )
}
