import { useMutation, useQuery } from '@tanstack/react-query'
import { ExternalLink, Pencil } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Badge, Button, Panel } from '../components/ui'
import { api, type KpiEntry } from '../lib/api'
import { cn } from '../lib/cn'

function formula(entry: KpiEntry): string {
  const measure = (m: any) =>
    `${m.aggregate}(${m.column}) from ${m.source}${m.filters?.length ? ` where ${m.filters.map((f: any) => `${f.column} ${f.op ?? '='} ${f.value}`).join(' and ')}` : ''}`
  if (entry.shape === 'ratio')
    return `${entry.output} = ${entry.numerator.name} × ${entry.constant} ÷ ${entry.denominator.name}\n${entry.numerator.name} = ${measure(entry.numerator)}\n${entry.denominator.name} = ${measure(entry.denominator)}`
  if (entry.shape === 'aggregate') return entry.measures.map((m: any) => `${m.name} = ${measure(m)}`).join('\n')
  return `rows of ${entry.source}`
}

const SHAPE_WORDS: Record<string, string> = { ratio: 'Rate', aggregate: 'Totals', detail: 'List' }

/** The KPI library: the formulas data products use. Editing opens inside the KPI's own card; saving sends the change
 * for review, and nothing changes until the KPI's owner approves it. */
export function KpiLibrary() {
  const library = useQuery({ queryKey: ['kpi-library'], queryFn: api.kpiLibrary })
  const [editing, setEditing] = useState<string | null>(null)
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header className="max-w-[70ch]">
        <h1 className="text-2xl font-semibold tracking-tight">KPI library</h1>
        <p className="mt-1 text-sm text-soft">
          The calculations data products are built from. Every change is sent to the KPI's owner for approval before
          it's used.
        </p>
      </header>
      {library.isError && <p role="alert" className="text-sm text-bad">Couldn't load the library.</p>}
      <div className="grid gap-4 md:grid-cols-2">
        {library.data?.map((entry) => {
          const open = editing === entry.name
          return (
            <Panel key={entry.name} className={cn('flex min-w-0 flex-col gap-3 p-5', open && 'md:col-span-2')}>
              <div className="flex items-start justify-between gap-2">
                <h2 className="text-[15px] font-semibold tracking-tight">{entry.title}</h2>
                {!open && (
                  <Button size="sm" variant="ghost" onClick={() => setEditing(entry.name)} aria-label={`Edit ${entry.title}`}>
                    <Pencil aria-hidden className="size-4" />
                  </Button>
                )}
              </div>
              {open ? (
                <EditEntry entry={entry} onClose={() => setEditing(null)} />
              ) : (
                <>
                  <p className="text-sm">{entry.definition}</p>
                  <div className="flex flex-wrap gap-1.5">
                    <Badge>{SHAPE_WORDS[entry.shape] ?? entry.shape}</Badge>
                    {entry.grain?.time_grain && <Badge>By {entry.grain.time_grain}</Badge>}
                    {entry.owner && <Badge tone="active">Owner: {entry.owner}</Badge>}
                  </div>
                  <details className="group text-xs">
                    <summary className="cursor-pointer list-none text-soft hover:text-ink [&::-webkit-details-marker]:hidden">
                      Show the formula
                    </summary>
                    <pre className="mt-2 overflow-x-auto rounded-[var(--radius-control)] bg-raised p-2.5 font-mono text-xs">
                      {formula(entry)}
                    </pre>
                  </details>
                </>
              )}
            </Panel>
          )
        })}
      </div>
    </div>
  )
}

function EditEntry({ entry, onClose }: { entry: KpiEntry; onClose: () => void }) {
  const [draft, setDraft] = useState<KpiEntry>(entry)
  const save = useMutation({ mutationFn: api.changeKpi })
  const form = useRef<HTMLFormElement>(null)
  useEffect(() => {
    form.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    form.current?.querySelector('input')?.focus()
  }, [])
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate(draft)
  }
  const field = 'h-9 rounded-[var(--radius-control)] border border-line bg-surface px-2.5 outline-none focus:border-accent'
  return (
    <form ref={form} onSubmit={submit} aria-label={`Change ${entry.title}`} className="arrive grid gap-3 sm:grid-cols-2">
      <label className="flex flex-col gap-1 text-sm">
        <span className="text-soft">Title</span>
        <input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} className={field} />
      </label>
      {draft.shape === 'ratio' && (
        <label className="flex flex-col gap-1 text-sm">
          <span className="text-soft">Constant</span>
          <input
            type="number"
            min={1}
            value={draft.constant}
            onChange={(e) => setDraft({ ...draft, constant: Number(e.target.value) })}
            className={field}
          />
        </label>
      )}
      <label className="flex flex-col gap-1 text-sm sm:col-span-2">
        <span className="text-soft">What it means</span>
        <textarea
          rows={2}
          value={draft.definition}
          onChange={(e) => setDraft({ ...draft, definition: e.target.value })}
          className="rounded-[var(--radius-control)] border border-line bg-surface p-2.5 outline-none focus:border-accent"
        />
      </label>
      <label className="flex flex-col gap-1 text-sm">
        <span className="text-soft">Owner</span>
        <input value={draft.owner ?? ''} onChange={(e) => setDraft({ ...draft, owner: e.target.value })} className={field} />
      </label>
      <div className="flex items-end gap-2 sm:col-span-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          {save.isPending ? 'Sending for approval…' : 'Send for approval'}
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      {save.isError && (
        <p role="alert" className="text-sm text-bad sm:col-span-2">
          {(save.error as Error).message}
        </p>
      )}
      {save.data && (
        <a
          href={save.data.pull_request.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 text-sm font-medium text-accent sm:col-span-2"
        >
          Done. Sent to the owner for approval: view the review request <ExternalLink aria-hidden className="size-3.5" />
        </a>
      )}
    </form>
  )
}
