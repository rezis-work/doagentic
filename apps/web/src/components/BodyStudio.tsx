import { useState } from 'react'
import { ArrowLeft, Droplets, Dumbbell, Link2, UtensilsCrossed } from 'lucide-react'
import type { DietPlan, WorkoutPlan } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { DietWorkspace } from './DietWorkspace'
import { WaterWorkspace } from './WaterWorkspace'
import { WorkoutWorkspace } from './WorkoutWorkspace'

interface BodyStudioProps {
  dietPlans: DietPlan[]
  workoutPlans: WorkoutPlan[]
  onDietPlansChange: (next: DietPlan[]) => void
  onWorkoutPlansChange: (next: WorkoutPlan[]) => void
  onOpenCalendar: () => void
  onBack: () => void
  initialTab?: 'diet' | 'gym' | 'water'
}

export function BodyStudio({
  dietPlans,
  workoutPlans,
  onDietPlansChange,
  onWorkoutPlansChange,
  onOpenCalendar,
  onBack,
  initialTab = 'gym',
}: BodyStudioProps) {
  const { t } = useI18n()
  const [tab, setTab] = useState<'diet' | 'gym' | 'water'>(initialTab)

  const hasSyncedPair =
    dietPlans.some((d) => Boolean(d.linked_workout_plan_id)) ||
    workoutPlans.some((w) => Boolean(w.linked_diet_plan_id))

  return (
    <div className="min-w-0 space-y-5">
      {/* Unified Body Studio Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2
              className="text-2xl tracking-tight text-[#F4F2EC]"
              style={{ fontFamily: 'var(--font-serif)' }}
            >
              {t('fit_studio_title')}
            </h2>
            <span className="rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2 py-0.5 font-mono text-[10px] text-emerald-200">
              gpt-6-luna
            </span>
            {hasSyncedPair && (
              <span className="inline-flex items-center gap-1 rounded-full border border-amber-300/30 bg-amber-300/12 px-2 py-0.5 font-mono text-[10px] text-amber-200">
                <Link2 className="h-2.5 w-2.5" />
                Synced
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">{t('fit_studio_subtitle')}</p>
        </div>

        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:border-white/20 hover:text-white"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>{t('notes_back_stage')}</span>
        </button>
      </div>

      {/* Unified Diet | Gym Switcher */}
      <div className="flex items-center gap-1 rounded-xl border border-white/[0.08] bg-[#0B0C0F] p-1">
        <button
          type="button"
          onClick={() => setTab('diet')}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2.5 text-xs font-semibold transition ${
            tab === 'diet'
              ? 'bg-emerald-400/15 text-emerald-100 ring-1 ring-emerald-400/35'
              : 'text-zinc-500 hover:text-zinc-200'
          }`}
        >
          <UtensilsCrossed className="h-3.5 w-3.5 text-emerald-300" />
          <span>{t('diet')}</span>
          {dietPlans.length > 0 && (
            <span className="rounded-full bg-emerald-400/20 px-1.5 font-mono text-[10px] text-emerald-200">
              {dietPlans.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setTab('gym')}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2.5 text-xs font-semibold transition ${
            tab === 'gym'
              ? 'bg-amber-300/15 text-amber-100 ring-1 ring-amber-300/35'
              : 'text-zinc-500 hover:text-zinc-200'
          }`}
        >
          <Dumbbell className="h-3.5 w-3.5 text-amber-300" />
          <span>{t('gym')}</span>
          {workoutPlans.length > 0 && (
            <span className="rounded-full bg-amber-300/20 px-1.5 font-mono text-[10px] text-amber-200">
              {workoutPlans.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setTab('water')}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2.5 text-xs font-semibold transition ${
            tab === 'water'
              ? 'bg-sky-400/15 text-sky-100 ring-1 ring-sky-400/35'
              : 'text-zinc-500 hover:text-zinc-200'
          }`}
        >
          <Droplets className="h-3.5 w-3.5 text-sky-300" />
          <span>{t('water')}</span>
        </button>
      </div>

      {tab === 'diet' ? (
        <DietWorkspace
          embedded
          plans={dietPlans}
          onPlansChange={onDietPlansChange}
          onWorkoutCreated={(workoutPlan) => {
            onWorkoutPlansChange([
              workoutPlan,
              ...workoutPlans.filter((w) => w.id !== workoutPlan.id),
            ])
            setTab('gym')
          }}
          onOpenCalendar={onOpenCalendar}
          onBack={onBack}
        />
      ) : tab === 'gym' ? (
        <WorkoutWorkspace
          plans={workoutPlans}
          onPlansChange={onWorkoutPlansChange}
          onDietCreated={(dietPlan) => {
            onDietPlansChange([dietPlan, ...dietPlans.filter((d) => d.id !== dietPlan.id)])
            setTab('diet')
          }}
          onOpenCalendar={onOpenCalendar}
        />
      ) : (
        <WaterWorkspace onOpenCalendar={onOpenCalendar} />
      )}
    </div>
  )
}
