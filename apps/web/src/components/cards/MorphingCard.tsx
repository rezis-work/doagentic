import type { Goal, TokenWallet, UserDecision } from '../../api/client'
import { BillingCardView } from './BillingCardView'
import { ChoiceCardView } from './ChoiceCardView'
import { ConfirmCardView } from './ConfirmCardView'
import { DraftCardView } from './DraftCardView'
import { PlanCardView } from './PlanCardView'

interface Props {
  goal: Goal
  busy: boolean
  onDecide: (goalId: string, decision: UserDecision) => void
  onPaymentCompleted?: (wallet: TokenWallet, reply: string) => void
}

export function MorphingCard({ goal, busy, onDecide, onPaymentCompleted }: Props) {
  const card = goal.card
  if (!card) return null

  const handle = (decision: UserDecision) => onDecide(goal.id, decision)

  switch (card.card_type) {
    case 'choice':
      return <ChoiceCardView goal={goal} card={card} busy={busy} onDecide={handle} />
    case 'draft':
      return <DraftCardView goal={goal} card={card} busy={busy} onDecide={handle} />
    case 'plan':
      return <PlanCardView goal={goal} card={card} busy={busy} onDecide={handle} />
    case 'confirm':
      return <ConfirmCardView goal={goal} card={card} busy={busy} onDecide={handle} />
    case 'billing':
      return (
        <BillingCardView
          goal={goal}
          card={card}
          busy={busy}
          onDecide={handle}
          onPaymentCompleted={onPaymentCompleted}
        />
      )
    default:
      return null
  }
}
