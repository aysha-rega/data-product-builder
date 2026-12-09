// A live data product's place in its life, in words (the backend computes attention: lifecycle.attention).

import type { DataProduct } from './api'
import type { Tone } from './steps'

const day = (iso: string | null) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : ''

/** Where a product is in its life, in words, with a tone for its badge. */
export function lifeOf(p: DataProduct): { label: string; tone: Tone } {
  switch (p.attention) {
    case 'review_due':
      return { label: p.review_date ? `Review due ${day(p.review_date)}` : 'First review due', tone: 'warn' }
    case 'overdue':
      return { label: `Review overdue since ${day(p.review_date)}`, tone: 'bad' }
    case 'retiring':
      return { label: `Retiring ${day(p.retirement_date)}`, tone: 'neutral' }
    case 'ready_to_remove':
      return { label: 'Ready to remove', tone: 'warn' }
    case 'retired':
      return { label: 'Retired', tone: 'neutral' }
    default:
      return { label: 'Active', tone: 'ok' }
  }
}

export const needsAttention = (p: DataProduct) => ['review_due', 'overdue', 'ready_to_remove'].includes(p.attention)
