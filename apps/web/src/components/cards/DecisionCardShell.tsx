import { useState, type ReactNode } from 'react'
import { Brain, Clock, SlidersHorizontal, Sparkles, Trash2 } from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import type { Goal, UserDecision } from '../../api/client'
import { useI18n } from '../../i18n/LanguageContext'
import { VoiceRecorderButton } from '../VoiceRecorderButton'

interface DecisionCardShellProps {
  goal: Goal
  cardBadge: string
  headline: string
  agentNote: string
  steeringChips: string[]
  busy: boolean
  onDecide: (decision: UserDecision) => void
  children: ReactNode
}

export function DecisionCardShell({
  goal,
  cardBadge,
  headline,
  agentNote,
  steeringChips,
  busy,
  onDecide,
  children,
}: DecisionCardShellProps) {
  const { t } = useI18n()
  const [nudgeOpen, setNudgeOpen] = useState(false)
  const [nudgeText, setNudgeText] = useState('')
  const [showMemories, setShowMemories] = useState(false)

  const submitNudge = () => {
    const trimmed = nudgeText.trim()
    if (!trimmed) return
    onDecide({ action: 'steer', nudge: trimmed })
    setNudgeText('')
    setNudgeOpen(false)
  }

  return (
    <motion.article
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -10 }}
      transition={{ duration: 0.2 }}
      className="group relative w-full min-w-0 overflow-hidden rounded-2xl border border-white/[0.09] bg-[#13151B] shadow-[0_24px_60px_-30px_rgba(0,0,0,0.9)]"
    >
      {/* Subtle amber accent bar indicating agent paused for your call */}
      <div className="h-[2px] w-full bg-gradient-to-r from-amber-400/80 via-amber-200/40 to-transparent" />

      <div className="p-4 sm:p-6">
        {/* Header meta row */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-amber-400/25 bg-amber-400/10 px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wider text-amber-200">
              <Sparkles className="h-3 w-3 shrink-0" />
              {cardBadge}
            </span>
            <span className="min-w-0 truncate font-mono text-[11px] text-zinc-500">{goal.title}</span>
          </div>

          {goal.recalled_memories && goal.recalled_memories.length > 0 && (
            <button
              type="button"
              onClick={() => setShowMemories((v) => !v)}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-violet-400/25 bg-violet-400/10 px-2.5 py-0.5 text-[11px] font-medium text-violet-200 transition hover:bg-violet-400/20"
            >
              <Brain className="h-3 w-3 shrink-0" />
              <span>
                {goal.recalled_memories.length} {t('used_memory')}
              </span>
            </button>
          )}
        </div>

        <AnimatePresence>
          {showMemories && goal.recalled_memories && goal.recalled_memories.length > 0 && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="mt-2.5 overflow-hidden rounded-xl border border-violet-400/15 bg-violet-500/[0.06] px-3.5 py-2.5 text-xs text-violet-200/90"
            >
              <p className="mb-1 font-mono text-[10px] uppercase tracking-wider text-violet-300/70">
                {t('recalled_from')}
              </p>
              <ul className="space-y-1">
                {goal.recalled_memories.map((m, idx) => (
                  <li key={idx} className="break-words">
                    • {m}
                  </li>
                ))}
              </ul>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Headline + Agent Synthesis */}
        <h2
          className="mt-3 break-words text-2xl sm:text-[26px] leading-tight text-[#F4F2EC]"
          style={{ fontFamily: 'var(--font-serif)' }}
        >
          {headline}
        </h2>
        <p className="mt-1.5 break-words text-sm leading-relaxed text-zinc-400">{agentNote}</p>

        {/* Morphing Card Body */}
        <div className="mt-4 min-w-0 sm:mt-5">{children}</div>

        {/* Zero-Chat Steering Bar */}
        <div className="mt-5 border-t border-white/[0.06] pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
              {steeringChips.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  disabled={busy}
                  onClick={() => onDecide({ action: 'steer', steer_chip: chip })}
                  className="max-w-full rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1 text-left text-xs text-zinc-300 transition hover:border-amber-300/40 hover:bg-amber-300/10 hover:text-amber-100 disabled:opacity-40"
                >
                  {chip}
                </button>
              ))}
              <button
                type="button"
                disabled={busy}
                onClick={() => setNudgeOpen((v) => !v)}
                className={`inline-flex items-center gap-1 rounded-full border px-3 py-1 text-xs transition ${
                  nudgeOpen
                    ? 'border-amber-300/50 bg-amber-300/15 text-amber-100'
                    : 'border-white/[0.08] bg-transparent text-zinc-400 hover:border-white/20 hover:text-zinc-200'
                }`}
              >
                <SlidersHorizontal className="h-3 w-3 shrink-0" />
                <span>{t('nudge')}</span>
              </button>
              <VoiceRecorderButton
                variant="compact"
                disabled={busy}
                onTranscript={(spoken) => onDecide({ action: 'steer', nudge: spoken })}
              />
            </div>

            <div className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide({ action: 'defer' })}
                className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs text-zinc-400 transition hover:bg-white/[0.05] hover:text-zinc-200 disabled:opacity-40"
              >
                <Clock className="h-3.5 w-3.5 shrink-0" />
                <span>{t('later')}</span>
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide({ action: 'drop' })}
                className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs text-zinc-500 transition hover:bg-rose-500/10 hover:text-rose-300 disabled:opacity-40"
              >
                <Trash2 className="h-3.5 w-3.5 shrink-0" />
                <span>{t('drop')}</span>
              </button>
            </div>
          </div>

          <AnimatePresence>
            {nudgeOpen && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                className="mt-3 flex min-w-0 items-center gap-2 overflow-hidden"
              >
                <input
                  type="text"
                  value={nudgeText}
                  onChange={(e) => setNudgeText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') submitNudge()
                  }}
                  placeholder={t('nudge_ph')}
                  className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#0B0C0F] px-3.5 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-500 focus:border-amber-300/40 focus:outline-none"
                  autoFocus
                />
                <button
                  type="button"
                  onClick={submitNudge}
                  disabled={!nudgeText.trim() || busy}
                  className="shrink-0 rounded-xl bg-amber-300 px-3.5 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
                >
                  {t('steer')}
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </motion.article>
  )
}
