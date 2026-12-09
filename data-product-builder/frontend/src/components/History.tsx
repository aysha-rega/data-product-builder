import { useQuery } from '@tanstack/react-query'
import { api, type HistoryEvent } from '../lib/api'
import { viewOf } from '../lib/steps'

const WORDS: Record<string, string> = {
  created: 'Request started',
  card_shown: 'Card shown',
  user_message: 'Message',
  product_claimed: 'Data product claimed',
  action_failed: 'Action failed',
  updated: 'Details updated',
}

function describe(event: HistoryEvent): string {
  if (event.data.to) return `${viewOf(String(event.data.from)).label} → ${viewOf(String(event.data.to)).label}`
  if (event.type === 'card_shown') return `${event.data.kind} card, version ${event.data.number}`
  if (event.type === 'user_message') return `“${String(event.data.text ?? '')}”`
  return WORDS[event.type] ?? event.type
}

/** Everything that happened to the request: who did what, when. The audit trail. */
export function History({ requestId }: { requestId: string }) {
  const history = useQuery({ queryKey: ['history', requestId], queryFn: () => api.history(requestId) })
  if (history.isLoading) return <p className="text-sm text-soft">Loading…</p>
  if (history.isError) return <p role="alert" className="text-sm text-bad">Couldn't load the history.</p>
  return (
    <ol className="flex flex-col gap-3 border-l border-line pl-4">
      {history.data!.map((event) => (
        <li key={event.id} className="relative">
          <span aria-hidden className="absolute -left-[21px] top-1.5 size-2.5 rounded-full border-2 border-surface bg-brand" />
          <p className="text-sm">{describe(event)}</p>
          <p className="text-xs text-soft">
            {event.actor} · <time dateTime={event.created_at}>{new Date(event.created_at).toLocaleString()}</time>
          </p>
        </li>
      ))}
    </ol>
  )
}
