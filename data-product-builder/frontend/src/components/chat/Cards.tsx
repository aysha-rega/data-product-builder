import * as Dialog from '@radix-ui/react-dialog'
import * as Tabs from '@radix-ui/react-tabs'
import { CheckCircle2, ChevronRight, ExternalLink, MessageSquarePlus, Pencil, Plus, ShieldAlert, XCircle } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import type { Card } from '../../lib/api'
import { cn } from '../../lib/cn'
import { CodeView } from '../CodeView'
import { Badge, Button } from '../ui'

type Send = (text: string, reason?: string) => void
/** What became of a card: still waiting for the user, or what they did with it. */
export type CardStatus = 'live' | 'busy' | 'approved' | 'declined' | 'answered' | 'closed'
type Props = { card: Card; active: boolean; send: Send; status?: CardStatus }

const STATUS_WORDS: Record<CardStatus, string> = {
  live: '',
  busy: 'Working on it…',
  approved: 'Approved',
  declined: 'Declined',
  answered: 'Answered',
  closed: 'This request is finished.',
}

/** The card registry: one renderer per kind of card the assistant shows. */
export function CardView(props: Props) {
  switch (props.card.type) {
    case 'question':
      return <QuestionCard {...props} />
    case 'contract':
      return <ContractCard {...props} />
    case 'model':
      return <ModelCard {...props} />
    case 'review':
    case 'retire':
      return <LifecycleCard {...props} />
    case 'receipt':
      return <ReceiptCard card={props.card} />
    default:
      return null
  }
}

/** An older version of a card, folded to one line: the newer one below is the one to answer. */
export function ReplacedCard({ card, by }: { card: Card; by: number }) {
  const kind = card.type === 'contract' ? 'Data contract' : 'Results'
  return (
    <details className="group rounded-[var(--radius-card)] border border-dashed border-line px-4 py-2.5 text-sm text-soft">
      <summary className="flex cursor-pointer list-none items-center gap-2 [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-4 transition-transform group-open:rotate-90" />
        {kind}, version {card.number}: replaced by version {by} below
      </summary>
      <div className="mt-3 opacity-80">
        <CardView card={card} active={false} send={() => {}} status="answered" />
      </div>
    </details>
  )
}

const ACCENT: Record<string, string> = {
  contract: 'border-l-brand',
  model: 'border-l-ink/70',
  ok: 'border-l-ok',
  neutral: 'border-l-soft/50',
}

function Shell({ title, badge, accent, children }: { title: string; badge?: ReactNode; accent: string; children: ReactNode }) {
  return (
    <article
      className={cn(
        'arrive @container flex flex-col gap-4 rounded-[var(--radius-card)] border border-l-[3px] border-line bg-surface p-4 sm:p-5',
        ACCENT[accent],
      )}
    >
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="text-[15px] font-semibold tracking-tight">{title}</h3>
        {badge}
      </header>
      {children}
    </article>
  )
}

function Rows({ rows }: { rows: { label: string; value: string }[] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-5 gap-y-1 text-sm @md:grid-cols-[9rem_minmax(0,1fr)] @md:gap-y-2">
      {rows.map(({ label, value }) => (
        <div key={label} className="contents">
          <dt className="text-soft">{label}</dt>
          <dd className="min-w-0 whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function Checks({ checks }: { checks: { name: string; passed: boolean }[] }) {
  if (!checks?.length) return null
  return (
    <section aria-label="Checks" className="flex flex-col gap-1.5">
      <h4 className="text-xs font-medium text-soft">Checks</h4>
      <ul className="grid gap-1.5 text-sm @xl:grid-cols-2">
        {checks.map((check) => (
          <li key={check.name} className="flex items-start gap-2">
            {check.passed ? (
              <CheckCircle2 aria-label="passed" className="mt-0.5 size-4 shrink-0 text-ok" />
            ) : (
              <XCircle aria-label="failed" className="mt-0.5 size-4 shrink-0 text-bad" />
            )}
            <span>{check.name}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

const tab =
  'border-b-2 border-transparent px-2 py-1.5 font-mono text-xs text-soft data-[state=active]:border-brand data-[state=active]:text-ink'

/** Ids, file names, SQL and YAML: folded away for business readers, one click for engineers. */
function TechnicalDetails({ rows, files }: { rows?: { label: string; value: string }[]; files?: { path: string; text: string; previous?: string | null }[] }) {
  if (!rows?.length && !files?.length) return null
  return (
    <details className="group rounded-[var(--radius-control)] bg-raised/60 px-3 py-2">
      <summary className="flex cursor-pointer list-none items-center gap-1.5 text-xs font-medium text-soft hover:text-ink [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-3.5 transition-transform group-open:rotate-90" />
        Technical details
      </summary>
      <div className="mt-3 flex flex-col gap-3">
        {!!rows?.length && (
          <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 text-xs @md:grid-cols-[8rem_minmax(0,1fr)]">
            {rows.map(({ label, value }) => (
              <div key={label} className="contents">
                <dt className="text-soft">{label}</dt>
                <dd className="min-w-0 whitespace-pre-wrap font-mono [overflow-wrap:anywhere]">{value}</dd>
              </div>
            ))}
          </dl>
        )}
        {!!files?.length && (
          <Tabs.Root defaultValue={files[0].path} className="min-w-0">
            <Tabs.List aria-label="Files" className="flex flex-wrap border-b border-line">
              {files.map((file) => (
                <Tabs.Trigger key={file.path} value={file.path} className={tab}>
                  {file.path.split('/').pop()}
                </Tabs.Trigger>
              ))}
            </Tabs.List>
            {files.map((file) => (
              <Tabs.Content key={file.path} value={file.path} className="pt-2">
                <CodeView text={file.text} previous={file.previous} />
              </Tabs.Content>
            ))}
          </Tabs.Root>
        )}
      </div>
    </details>
  )
}

/** Approve · (Edit | Request changes) · Decline. Decline asks for a reason first; it goes with the tap. */
function Actions({ card, active, send, status, onEdit, onChange }: Props & { onEdit?: () => void; onChange?: () => void }) {
  const [declining, setDeclining] = useState(false)
  const [reason, setReason] = useState('')
  const submitDecline = (event: FormEvent) => {
    event.preventDefault()
    if (!reason.trim()) return
    setDeclining(false)
    send(card.decline, reason.trim())
  }
  const shown = status ?? (active ? 'live' : 'answered')
  // a review's "Retire it" is a choice, not a refusal: say which was chosen
  const words = shown === 'declined' && card.plain_decline ? `Chose: ${card.decline}` : STATUS_WORDS[shown]
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
      <Button variant="primary" disabled={!active} onClick={() => send(card.confirm)}>
        {card.confirm}
      </Button>
      {onEdit && (
        <Button disabled={!active} onClick={onEdit}>
          <Pencil aria-hidden className="size-4" /> Edit
        </Button>
      )}
      {onChange && (
        <Button disabled={!active} onClick={onChange}>
          <MessageSquarePlus aria-hidden className="size-4" /> {card.change ?? 'Request changes'}
        </Button>
      )}
      {card.plain_decline ? (
        <Button variant="ghost" disabled={!active} onClick={() => send(card.decline)}>
          {card.decline}
        </Button>
      ) : (
      <Dialog.Root open={declining} onOpenChange={setDeclining}>
        <Dialog.Trigger asChild>
          <Button variant="ghost" disabled={!active}>
            {card.decline}
          </Button>
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 bg-ink/40" />
          <Dialog.Content className="arrive fixed left-1/2 top-1/3 w-[min(92vw,28rem)] -translate-x-1/2 rounded-[var(--radius-card)] border border-line bg-surface p-6 text-ink shadow-xl">
            <Dialog.Title className="text-base font-semibold">Decline this request?</Dialog.Title>
            <Dialog.Description className="mt-1 text-sm text-soft">
              It closes the request. Your reason is kept in its history.
            </Dialog.Description>
            <form onSubmit={submitDecline} className="mt-4 flex flex-col gap-3">
              <label className="flex flex-col gap-1 text-sm">
                <span className="font-medium">Why?</span>
                <textarea
                  autoFocus
                  required
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  rows={3}
                  maxLength={1000}
                  className="rounded-[var(--radius-control)] border border-line bg-surface p-2 outline-none focus:border-accent"
                />
              </label>
              <div className="flex justify-end gap-2">
                <Dialog.Close asChild>
                  <Button variant="ghost">Cancel</Button>
                </Dialog.Close>
                <Button type="submit" variant="primary" disabled={!reason.trim()}>
                  Decline
                </Button>
              </div>
            </form>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      )}
      {words && (
        <span className={cn('ml-auto text-xs', status === 'approved' ? 'text-ok' : 'text-soft')} role="status">
          {words}
        </span>
      )}
    </div>
  )
}

function QuestionCard({ card, active, send }: Props) {
  const [text, setText] = useState('')
  return (
    <div className="arrive flex flex-wrap items-center gap-2">
      {card.options?.map((option: string) => (
        <Button key={option} size="sm" disabled={!active} onClick={() => send(option)}>
          {option}
        </Button>
      ))}
      {card.input && active && (
        <form
          className="flex min-w-[16rem] flex-1 gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim()) send(text.trim())
          }}
        >
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-label={card.detail ? `Your answer (${card.detail})` : 'Your answer'}
            placeholder="Type your answer…"
            className="h-8 flex-1 rounded-[var(--radius-control)] border border-line bg-surface px-2.5 text-sm outline-none focus:border-accent"
          />
          <Button size="sm" type="submit" variant="primary" disabled={!text.trim()}>
            Send
          </Button>
        </form>
      )}
    </div>
  )
}

const FIELD_LABELS: Record<string, string> = { title: 'Title', owner: 'Owner', purpose: 'Purpose', refresh: 'Refresh' }
// editable too, but shown on the card in words by the backend ("Every 6 months, next by …")
const LIFECYCLE_LABELS: Record<string, string> = { review_every: 'Owner review', retire_on: 'Retire on' }
const CHOICES: Record<string, [string, string][]> = {
  refresh: [['hourly', 'hourly'], ['daily', 'daily'], ['weekly', 'weekly']],
  review_every: [['3', 'Every 3 months'], ['6', 'Every 6 months'], ['12', 'Every 12 months']],
}

const tomorrowIso = () => new Date(Date.now() + 86_400_000).toISOString().slice(0, 10)

function ContractCard({ card, active, send, status }: Props) {
  const [editing, setEditing] = useState(false)
  const [tomorrow] = useState(tomorrowIso)
  const [fields, setFields] = useState<Record<string, string>>(card.fields ?? {})
  const saveEdits = (event: FormEvent) => {
    event.preventDefault()
    const changed = Object.entries(fields).filter(([name, value]) => value !== (card.fields ?? {})[name])
    if (changed.length) send(`Edit: ${changed.map(([name, value]) => `${name} = ${value}`).join('; ')}`)
    setEditing(false)
  }
  return (
    <Shell
      accent="contract"
      title={`Data contract: ${card.title}`}
      badge={
        <>
          <Badge tone="neutral">Version {card.number}</Badge>
          {card.custom && <Badge tone="warn">Custom measure</Badge>}
        </>
      }
    >
      {card.version_note && (
        <p className={cn('text-xs', card.version_label?.includes('BREAKING') ? 'text-bad' : 'text-soft')}>{card.version_note}</p>
      )}
      {editing ? (
        <form onSubmit={saveEdits} className="grid gap-3 rounded-[var(--radius-control)] bg-tint/60 p-3 sm:grid-cols-2">
          {Object.entries({ ...FIELD_LABELS, ...LIFECYCLE_LABELS }).map(([name, label]) => (
            <label key={name} className="flex flex-col gap-1 text-sm">
              <span className="text-soft">{label}</span>
              {CHOICES[name] ? (
                <select
                  value={fields[name] || CHOICES[name][1][0]}
                  onChange={(e) => setFields({ ...fields, [name]: e.target.value })}
                  className="h-8 rounded-[var(--radius-control)] border border-line bg-surface px-2"
                >
                  {CHOICES[name].map(([value, words]) => (
                    <option key={value} value={value}>
                      {words}
                    </option>
                  ))}
                </select>
              ) : name === 'retire_on' ? (
                <input
                  type="date"
                  value={fields[name] ?? ''}
                  min={tomorrow}
                  onChange={(e) => setFields({ ...fields, [name]: e.target.value })}
                  className="h-8 rounded-[var(--radius-control)] border border-line bg-surface px-2 outline-none focus:border-accent"
                />
              ) : (
                <input
                  autoFocus={name === 'title'}
                  value={fields[name] ?? ''}
                  onChange={(e) => setFields({ ...fields, [name]: e.target.value })}
                  className="h-8 rounded-[var(--radius-control)] border border-line bg-surface px-2 outline-none focus:border-accent"
                />
              )}
            </label>
          ))}
          <p className="text-xs text-soft sm:col-span-2">
            To change how it's calculated, say it in the chat, for example “only count recordable injuries”.
          </p>
          <div className="flex gap-2 sm:col-span-2">
            <Button type="submit" variant="primary" size="sm">
              Save changes
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <Rows
          rows={[
            ...Object.keys(FIELD_LABELS).map((name) => ({ label: FIELD_LABELS[name], value: card.fields?.[name] || '—' })),
            ...(card.rows ?? []),
          ]}
        />
      )}
      <Checks checks={card.checks ?? []} />
      <TechnicalDetails rows={card.technical} files={card.files} />
      <Actions card={card} active={active && !editing} send={send} status={status} onEdit={() => setEditing(true)} />
    </Shell>
  )
}

/** "Request changes": what the user would like different, in their own words; the assistant does the rest. */
function ChangeRequest({ onSend, onClose }: { onSend: (text: string) => void; onClose: () => void }) {
  const [text, setText] = useState('')
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (text.trim()) onSend(text.trim())
      }}
      className="arrive flex flex-col gap-2 rounded-[var(--radius-control)] bg-tint/60 p-3"
    >
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium">What would you like changed?</span>
        <textarea
          autoFocus
          rows={3}
          maxLength={1000}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="For example: also check that days lost is never negative, or only include sites S01 and S02."
          className="rounded-[var(--radius-control)] border border-line bg-surface p-2 outline-none focus:border-accent"
        />
      </label>
      <div className="flex gap-2">
        <Button type="submit" variant="primary" size="sm" disabled={!text.trim()}>
          Send to the assistant
        </Button>
        <Button variant="ghost" size="sm" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

function ModelCard({ card, active, send, status }: Props) {
  const [changing, setChanging] = useState(false)
  const preview = card.preview ?? { columns: [], rows: [], hidden: [] }
  return (
    <Shell accent="model" title={`Results: ${card.title}`} badge={<Badge tone="neutral">Version {card.number}</Badge>}>
      <p className="text-xs text-soft">{card.note}</p>
      <div className="max-h-80 overflow-auto rounded-[var(--radius-control)] border border-line">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Preview of {card.title}</caption>
          <thead className="sticky top-0 bg-raised text-xs text-soft">
            <tr>
              {preview.columns.map((column: string) => (
                <th key={column} className="whitespace-nowrap px-3 py-2 font-medium">
                  {column}
                  {preview.hidden?.includes(column) && (
                    <ShieldAlert aria-label="personal data, hidden" className="ml-1 inline size-3 text-warn" />
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {preview.rows.map((row: string[], index: number) => (
              <tr key={index}>
                {row.map((value, column) => (
                  <td key={column} className="whitespace-nowrap px-3 py-1.5">
                    {value === '' ? <span className="text-soft">empty</span> : value}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-soft">
        {preview.rows.length} row{preview.rows.length === 1 ? '' : 's'} shown
        {preview.hidden?.length ? `. Personal data hidden: ${preview.hidden.join(', ')}` : ''}
      </p>
      <Checks checks={card.checks ?? []} />
      <TechnicalDetails rows={card.technical} files={card.files} />
      {changing && active && (
        <ChangeRequest
          onClose={() => setChanging(false)}
          onSend={(text) => {
            setChanging(false)
            send(`Change: ${text}`)
          }}
        />
      )}
      <Actions card={card} active={active && !changing} send={send} status={status} onChange={() => setChanging(true)} />
    </Shell>
  )
}

/** A live product's owner review (Keep it · Retire it) or retirement (Retire / Remove · Cancel request). */
function LifecycleCard({ card, active, send, status }: Props) {
  return (
    <Shell accent={card.type === 'retire' ? 'neutral' : 'contract'} title={card.title} badge={card.type === 'retire' ? <Badge tone="warn">Needs approval</Badge> : undefined}>
      <Rows rows={card.rows ?? []} />
      <TechnicalDetails rows={card.technical} />
      <Actions card={card} active={active} send={send} status={status} />
    </Shell>
  )
}

function ReceiptCard({ card }: { card: Card }) {
  const done = card.tone === 'ok'
  return (
    <Shell accent={done ? 'ok' : 'neutral'} title={card.title} badge={<Badge tone={done ? 'ok' : 'neutral'}>{done ? 'Done' : 'Closed'}</Badge>}>
      {!!card.rows?.length && <Rows rows={card.rows} />}
      {!!card.links?.length && (
        <div className="flex flex-wrap gap-2">
          {card.links.map((link: { label: string; url: string }) => (
            <a
              key={link.url}
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-line px-3 py-1.5 text-sm font-medium text-accent hover:bg-tint"
            >
              {link.label} <ExternalLink aria-hidden className="size-3.5" />
            </a>
          ))}
        </div>
      )}
      <TechnicalDetails rows={card.technical} />
      {card.next && <NextStep label={card.next} />}
    </Shell>
  )
}

/** The end of a request: start the next one (opens the New data product box). */
function NextStep({ label }: { label: string }) {
  const navigate = useNavigate()
  return (
    <div className="flex items-center gap-3 border-t border-line pt-4">
      <Button variant="primary" onClick={() => navigate('/?new=1')}>
        <Plus aria-hidden className="size-4" /> {label}
      </Button>
      <span className="text-xs text-soft">This request is complete.</span>
    </div>
  )
}
