import { viewOf } from '../lib/steps'
import { Badge } from './ui'

export function StatusBadge({ state }: { state: string }) {
  const { label, tone } = viewOf(state)
  return <Badge tone={tone}>{label}</Badge>
}
