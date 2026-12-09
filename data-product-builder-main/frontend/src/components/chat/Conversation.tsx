import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Loader2, SendHorizontal, Settings2, Sparkles } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { api, type Message, type RequestRow } from '../../lib/api'
import { cn } from '../../lib/cn'
import { useConversation } from '../../lib/conversation'
import { Button } from '../ui'
import { CardView, ReplacedCard, type CardStatus } from './Cards'

const EMPTY: never[] = []
const FINISHED = ['PR_OPEN', 'MERGED', 'PROD_DEPLOYED', 'DECLINED', 'HANDED_OFF', 'ABANDONED', 'PR_CLOSED']

/** What became of each card: the newest one is live; an older one was approved, declined, answered, or replaced by
 * a newer version of itself (shown folded). */
function cardStatuses(messages: Message[], busy: boolean, finished: boolean) {
  const lastCard = messages.reduce((found, message, index) => (message.card ? index : found), -1)
  return messages.map((message, index) => {
    const card = message.card
    if (!card) return null
    const reply = messages.slice(index + 1).find((m) => m.role === 'user')?.text
    const newer = messages.slice(index + 1).find((m) => m.card?.type === card.type && m.card?.number > card.number)?.card
    if (reply === card.confirm) return { status: 'approved' as CardStatus }
    if (reply && reply === card.decline) return { status: 'declined' as CardStatus }
    if (newer && (card.type === 'contract' || card.type === 'model')) return { replacedBy: newer.number as number }
    if (index === lastCard) return { status: (busy ? 'busy' : finished ? 'closed' : 'live') as CardStatus }
    return { status: 'answered' as CardStatus }
  })
}

/** The conversation with the assistant: messages, cards, and the box to type in. A tap on a card's button is sent
 * as its words, like a typed message; only the newest card can be answered. Only the messages scroll. */
export function Conversation({ request }: { request: RequestRow }) {
  const requestId = request.id
  const queries = useQueryClient()
  const { load, send, toggleDetails, details } = useConversation()
  const messages = useConversation((state) => state.messages[requestId] ?? EMPTY)
  const busy = useConversation((state) => state.busy[requestId] ?? null)
  const history = useQuery({ queryKey: ['messages', requestId], queryFn: () => api.messages(requestId) })
  const [text, setText] = useState('')
  const log = useRef<HTMLDivElement>(null)
  const location = useLocation()
  const navigate = useNavigate()

  useEffect(() => {
    if (history.data) load(requestId, history.data, true)
  }, [history.data, load, requestId])
  // Waiting for the approver: look at the review now and every 20 seconds; when it's decided, the closing card
  // arrives in the conversation.
  useEffect(() => {
    if (request.state !== 'PR_OPEN') return
    const look = () =>
      api.refresh(requestId).then((updated) => {
        if (updated.state !== 'PR_OPEN') {
          queries.setQueryData(['request', requestId], updated)
          queries.invalidateQueries({ queryKey: ['messages', requestId] })
          queries.invalidateQueries({ queryKey: ['requests'] })
          queries.invalidateQueries({ queryKey: ['data-products'] })
        }
      }, () => {})
    look()
    const timer = setInterval(look, 20_000)
    return () => clearInterval(timer)
  }, [request.state, requestId, queries])
  useEffect(() => {
    // Scroll the log only (never the page). A new card is shown from its top, so a long card can be read from the
    // start; anything else goes to the bottom.
    const box = log.current
    if (!box) return
    const last = messages[messages.length - 1]
    const target = last?.card ? box.querySelector<HTMLElement>(`[data-message="${messages.length - 1}"]`) : null
    box.scrollTo({ top: target ? target.offsetTop - 12 : box.scrollHeight, behavior: 'smooth' })
  }, [messages, busy])

  const say = useCallback(
    (message: string, reason?: string) =>
      send(requestId, message, reason, (updated) => {
        queries.setQueryData(['request', requestId], updated)
        queries.invalidateQueries({ queryKey: ['requests'] })
        queries.invalidateQueries({ queryKey: ['history', requestId] })
      }),
    [send, requestId, queries],
  )
  // what was typed in the New data product box is the first message: sent once, then cleared from the page's state
  const first = (location.state as { first?: string } | null)?.first
  useEffect(() => {
    if (first && history.data?.length === 0) {
      navigate(location.pathname, { replace: true, state: null })
      say(first)
    }
  }, [first, history.data, location.pathname, navigate, say])
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (text.trim() && !busy) {
      say(text.trim())
      setText('')
    }
  }
  const finished = FINISHED.includes(request.state)
  const statuses = cardStatuses(messages, !!busy, finished)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="text-sm font-semibold">Conversation</h2>
        <Button variant="ghost" size="sm" onClick={toggleDetails} aria-pressed={details} className="whitespace-nowrap">
          <Settings2 aria-hidden className="size-4" /> {details ? 'Hide' : 'Show'} agent steps
        </Button>
      </div>

      <div
        ref={log}
        role="log"
        aria-live="polite"
        className="relative flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-5 sm:px-5"
      >
        {messages.length === 0 && !history.isLoading && (
          <div className="m-auto flex max-w-md flex-col items-center gap-2 text-center text-sm text-soft">
            <Sparkles aria-hidden className="size-7 text-accent" />
            <p className="text-base font-medium text-ink">What data product do you need?</p>
            <p>
              Describe it in a sentence: what it measures, for which team, and why. For example: “TRIR per site per
              month for the HSE analytics team, to compare safety across sites.”
            </p>
          </div>
        )}
        {messages.map((message, index) => {
          const shown = statuses[index]
          return (
            <div
              key={index}
              data-message={index}
              className={cn('flex flex-col gap-2', message.role === 'user' && 'items-end')}
            >
              {message.text && (
                <p
                  className={cn(
                    'max-w-[min(85%,62ch)] whitespace-pre-wrap rounded-2xl px-3.5 py-2 text-sm leading-relaxed',
                    message.role === 'user' ? 'rounded-br-md bg-brand text-brand-ink' : 'rounded-bl-md bg-raised',
                  )}
                >
                  {message.text}
                </p>
              )}
              {details && !!message.tools?.length && (
                <p className="font-mono text-[11px] text-soft">steps: {message.tools.join(' → ')}</p>
              )}
              {message.card && shown && (
                <div className="w-full">
                  {'replacedBy' in shown && shown.replacedBy ? (
                    <ReplacedCard card={message.card} by={shown.replacedBy} />
                  ) : (
                    <CardView card={message.card} active={shown.status === 'live'} status={shown.status} send={say} />
                  )}
                </div>
              )}
            </div>
          )
        })}
        {busy && (
          <p className="flex items-center gap-2 text-sm text-soft" role="status">
            <Loader2 aria-hidden className="size-4 animate-spin" /> {busy}…
          </p>
        )}
      </div>

      <form onSubmit={submit} className="flex gap-2 border-t border-line p-3">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={!!busy || finished}
          placeholder={finished ? 'This request is finished.' : 'Describe what you need, or what to change…'}
          aria-label="Message"
          className="h-10 min-w-0 flex-1 rounded-[var(--radius-control)] border border-line bg-surface px-3 text-sm outline-none focus:border-accent disabled:opacity-60"
        />
        <Button type="submit" variant="primary" className="h-10" disabled={!text.trim() || !!busy || finished} aria-label="Send">
          <SendHorizontal aria-hidden className="size-4" />
        </Button>
      </form>
    </div>
  )
}
