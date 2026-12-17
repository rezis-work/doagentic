import { useState } from 'react'
import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  RotateCcw,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import type { ActivityEvent, Goal } from '../api/client'

interface PulseRailProps {
  handledGoals: Goal[]
  deferredGoals: Goal[]
  activities: ActivityEvent[]
  selectedDossierId: string | null
  initialTab?: 'handled' | 'pulse' | 'deferred'
  onOpenDossier: (goalId: string) => void
  onReopen: (goalId: string) => void
  onDelete: (goalId: string) => void
}

type Tab = 'handled' | 'pulse' | 'deferred'

export function PulseRail({
  handledGoals,
  deferredGoals,
  activities,
  selectedDossierId,
  initialTab = 'handled',
  onOpenDossier,
  onReopen,
  onDelete,
}: PulseRailProps) {
  const [tab, setTab] = useState<Tab>(initialTab)

  return (
    <aside className="rounded-2xl border border-white/[0.08] bg-[#101218]/90 p-4">
      <div className="flex items-center gap-1 rounded-xl border border-white/[0.06] bg-[#0B0C0F] p-1">
        {(
          [
            { id: 'handled', label: 'Handled', count: handledGoals.length, icon: CheckCircle2 },
            { id: 'pulse', label: 'Pulse', count: activities.length, icon: Activity },
            { id: 'deferred', label: 'Later', count: deferredGoals.length, icon: Clock },
          ] as const
        ).map((t) => {
          const Icon = t.icon
          const active = tab === t.id
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium transition ${
                active ? 'bg-white/[0.09] text-[#F4F2EC]' : 'text-zinc-500 hover:text-zinc-300'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{t.label}</span>
              {t.count > 0 && (
                <span className="font-mono text-[10px] text-zinc-400">{t.count}</span>
              )}
            </button>
          )
        })}
      </div>

      <div className="mt-4 max-h-[68vh] space-y-2.5 overflow-y-auto pr-1">
        {tab === 'handled' && (
          <>
            {handledGoals.length === 0 ? (
              <p className="py-10 text-center text-xs text-zinc-500">
                Completed outcomes land here. Click any to open its full Dossier canvas.
              </p>
            ) : (
              <AnimatePresence initial={false}>
                {handledGoals.map((goal) => {
                  const art = goal.artifact
                  const isSelected = selectedDossierId === goal.id
                  const actionCount = art?.actions?.length || 0
                  return (
                    <motion.button
                      key={goal.id}
                      type="button"
                      layout
                      initial={{ opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      onClick={() => onOpenDossier(goal.id)}
                      className={`group w-full rounded-xl border p-3.5 text-left transition ${
                        isSelected
                          ? 'border-emerald-400/45 bg-emerald-400/[0.07]'
                          : 'border-white/[0.07] bg-[#141720] hover:border-white/20 hover:bg-[#171B26]'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                          <span className="truncate text-xs font-semibold text-[#F4F2EC]">
                            {art?.outcome_title || goal.title}
                          </span>
                        </div>
                        <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-zinc-500 transition group-hover:text-emerald-300" />
                      </div>

                      <p className="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-zinc-400">
                        {art?.summary || goal.raw_intent}
                      </p>

                      <div className="mt-2.5 flex items-center justify-between text-[10px]">
                        <span className="font-mono text-emerald-300/80">
                          {actionCount > 0 ? `${actionCount} action${actionCount > 1 ? 's' : ''} ready` : 'Open Dossier'}
                        </span>
                        <span className="font-mono text-zinc-600">
                          {new Date(goal.updated_at).toLocaleTimeString([], {
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </span>
                      </div>
                    </motion.button>
                  )
                })}
              </AnimatePresence>
            )}
          </>
        )}

        {tab === 'pulse' && (
          <>
            {activities.length === 0 ? (
              <p className="py-10 text-center text-xs text-zinc-500">
                Live agent activity will stream here in real time.
              </p>
            ) : (
              <div className="space-y-2">
                {activities.map((act) => (
                  <div
                    key={act.id}
                    className="rounded-lg border border-white/[0.05] bg-[#141720]/70 px-3 py-2"
                  >
                    <p className="text-[11px] leading-snug text-zinc-300">{act.message}</p>
                    <p className="mt-1 font-mono text-[10px] text-zinc-500">
                      {new Date(act.created_at).toLocaleTimeString([], {
                        hour: '2-digit',
                        minute: '2-digit',
                        second: '2-digit',
                      })}{' '}
                      · {act.step_type}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </>
        )}

        {tab === 'deferred' && (
          <>
            {deferredGoals.length === 0 ? (
              <p className="py-10 text-center text-xs text-zinc-500">
                Nothing deferred right now.
              </p>
            ) : (
              <div className="space-y-2.5">
                {deferredGoals.map((goal) => (
                  <div
                    key={goal.id}
                    className="rounded-xl border border-white/[0.07] bg-[#141720] p-3.5"
                  >
                    <p className="text-xs font-semibold text-[#F4F2EC]">{goal.title}</p>
                    <p className="mt-1 line-clamp-2 text-[11px] text-zinc-400">
                      {goal.current_step || goal.raw_intent}
                    </p>
                    <div className="mt-3 flex items-center justify-between">
                      <button
                        type="button"
                        onClick={() => onReopen(goal.id)}
                        className="inline-flex items-center gap-1 rounded-full border border-amber-300/30 bg-amber-300/10 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-300/20"
                      >
                        <RotateCcw className="h-3 w-3" /> Wake Up
                      </button>
                      <button
                        type="button"
                        onClick={() => onDelete(goal.id)}
                        className="text-[11px] text-zinc-500 hover:text-rose-300"
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  )
}
