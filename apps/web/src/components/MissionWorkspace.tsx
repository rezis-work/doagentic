import {
  Bot,
  Check,
  CheckCircle2,
  Circle,
  Loader2,
  Play,
  Rocket,
  Sparkles,
  User,
} from 'lucide-react'
import { motion } from 'motion/react'
import type { Goal, UserDecision } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { ActionButtonBar } from './ActionButtonBar'
import { MorphingCard } from './cards/MorphingCard'

interface MissionWorkspaceProps {
  goal: Goal
  busy: boolean
  onDecide: (goalId: string, decision: UserDecision) => void
  onToggleStep: (goalId: string, stepId: string) => void
  onRunStep: (goalId: string, stepId: string) => void
  onCompleteMission: (goalId: string) => void
}

export function MissionWorkspace({
  goal,
  busy,
  onDecide,
  onToggleStep,
  onRunStep,
  onCompleteMission,
}: MissionWorkspaceProps) {
  const { t } = useI18n()
  const mission = goal.mission
  if (!mission) return null

  const doneCount = mission.steps.filter((s) => s.status === 'done').length
  const totalCount = mission.steps.length
  const pct = totalCount > 0 ? Math.round((doneCount / totalCount) * 100) : 0
  const isWorking = goal.status === 'working'
  const activeStep = mission.steps.find((s) => s.id === mission.active_step_id)

  return (
    <motion.section
      layout
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -12 }}
      transition={{ type: 'spring', stiffness: 340, damping: 30 }}
      className="overflow-hidden rounded-2xl border border-emerald-400/25 bg-[#12151C] shadow-[0_24px_60px_-30px_rgba(0,0,0,0.9)]"
    >
      {/* Top gradient bar */}
      <div className="h-[2px] w-full bg-gradient-to-r from-emerald-400 via-amber-300/70 to-transparent" />

      <div className="p-5 sm:p-6">
        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-400/12 px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wider text-emerald-200">
                <Rocket className="h-3 w-3" />
                {t('living_mission')}
              </span>
              <span className="font-mono text-[11px] text-zinc-400">
                {doneCount}/{totalCount} {t('steps_done')} · {pct}%
              </span>
            </div>

            <h2
              className="mt-2.5 text-2xl sm:text-[28px] leading-tight text-[#F4F2EC]"
              style={{ fontFamily: 'var(--font-serif)' }}
            >
              {mission.mission_title}
            </h2>
            <p className="mt-1 text-xs sm:text-sm leading-relaxed text-zinc-400">
              {mission.overview}
            </p>
          </div>

          <button
            type="button"
            disabled={isWorking || busy}
            onClick={() => onCompleteMission(goal.id)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-40"
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            <span>{t('wrap_up_dossier')}</span>
          </button>
        </div>

        {/* Progress Bar */}
        <div className="mt-4 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
          <motion.div
            initial={{ width: 0 }}
            animate={{ width: `${pct}%` }}
            transition={{ type: 'spring', stiffness: 200, damping: 28 }}
            className="h-full rounded-full bg-gradient-to-r from-emerald-400 to-amber-300"
          />
        </div>

        {/* Live status banner if agent is currently working on a mission step */}
        {isWorking && goal.current_step && (
          <div className="mt-4 flex items-center gap-2.5 rounded-xl border border-emerald-400/20 bg-emerald-400/[0.05] px-3.5 py-2.5">
            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-emerald-400" />
            <span className="font-mono text-xs text-emerald-200">{goal.current_step}</span>
          </div>
        )}

        {/* Interactive Mission Steps */}
        <div className="mt-5 space-y-2.5">
          {mission.steps.map((step, idx) => {
            const isRunning = step.status === 'running' || (isWorking && mission.active_step_id === step.id)
            const isNeedsCall = step.status === 'needs_call' && Boolean(goal.card)
            const isDone = step.status === 'done'

            return (
              <div
                key={step.id}
                className={`rounded-xl border p-4 transition-all ${
                  isNeedsCall
                    ? 'border-amber-300/45 bg-amber-300/[0.05]'
                    : isRunning
                      ? 'border-emerald-400/35 bg-emerald-400/[0.04]'
                      : isDone
                        ? 'border-emerald-400/15 bg-[#0E1117]'
                        : 'border-white/[0.08] bg-[#0D0F15]'
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-1 items-start gap-3">
                    {/* Status Icon */}
                    <div className="mt-0.5 shrink-0">
                      {isRunning ? (
                        <Loader2 className="h-4 w-4 animate-spin text-emerald-400" />
                      ) : isDone ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                      ) : isNeedsCall ? (
                        <Sparkles className="h-4 w-4 text-amber-300" />
                      ) : (
                        <Circle className="h-4 w-4 text-zinc-600" />
                      )}
                    </div>

                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[11px] text-zinc-500">0{idx + 1}</span>
                        <h3
                          className={`text-sm font-semibold ${
                            isDone ? 'text-zinc-200' : 'text-[#F4F2EC]'
                          }`}
                        >
                          {step.title}
                        </h3>
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            step.owner === 'agent'
                              ? 'bg-emerald-400/10 text-emerald-300'
                              : 'bg-amber-400/10 text-amber-200'
                          }`}
                        >
                          {step.owner === 'agent' ? (
                            <Bot className="h-2.5 w-2.5" />
                          ) : (
                            <User className="h-2.5 w-2.5" />
                          )}
                          {step.owner === 'agent' ? t('owner_agent') : t('owner_you')}
                        </span>
                        {step.eta && (
                          <span className="font-mono text-[10px] text-zinc-500">{step.eta}</span>
                        )}
                      </div>

                      <p className="mt-1 text-xs leading-relaxed text-zinc-400">
                        {step.outcome_summary || step.detail}
                      </p>

                      {step.highlights && step.highlights.length > 0 && (
                        <ul className="mt-2.5 space-y-1 border-l-2 border-emerald-400/25 pl-3">
                          {step.highlights.map((h, i) => (
                            <li key={i} className="text-xs leading-relaxed text-zinc-300">
                              {h}
                            </li>
                          ))}
                        </ul>
                      )}

                      {step.actions && step.actions.length > 0 && (
                        <div className="mt-3">
                          <ActionButtonBar actions={step.actions} size="sm" />
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Step Controls */}
                  <div className="flex shrink-0 items-center gap-1.5">
                    {step.owner === 'user' && (
                      <button
                        type="button"
                        disabled={isWorking}
                        onClick={() => onToggleStep(goal.id, step.id)}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition ${
                          isDone
                            ? 'border-emerald-400/30 bg-emerald-400/10 text-emerald-200 hover:bg-emerald-400/20'
                            : 'border-white/12 bg-white/[0.04] text-zinc-200 hover:border-emerald-400/40 hover:text-emerald-200'
                        }`}
                      >
                        <Check className="h-3 w-3" />
                        <span>{isDone ? t('done') : t('mark_done')}</span>
                      </button>
                    )}

                    {!isRunning && !isNeedsCall && (
                      <button
                        type="button"
                        disabled={isWorking || busy}
                        onClick={() => onRunStep(goal.id, step.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-300/25 bg-amber-300/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-100 transition hover:bg-amber-300/20 disabled:opacity-40"
                      >
                        <Play className="h-3 w-3 fill-current" />
                        <span>{isDone ? t('rerun') : t('let_agent_run')}</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )
          })}
        </div>

        {/* Embedded Decision Card when the active mission step needs your 1-tap call! */}
        {goal.status === 'needs_call' && goal.card && (
          <div className="mt-5">
            <div className="mb-2 flex items-center gap-2 text-xs text-amber-200">
              <Sparkles className="h-3.5 w-3.5" />
              <span className="font-mono text-[11px] uppercase tracking-wider">
                {t('decision_for_step')} {activeStep?.title || ''}
              </span>
            </div>
            <MorphingCard goal={goal} busy={busy} onDecide={onDecide} />
          </div>
        )}
      </div>
    </motion.section>
  )
}
