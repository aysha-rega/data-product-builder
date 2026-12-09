import { useQuery } from '@tanstack/react-query'
import { ChevronRight, Database, Plus, ShieldAlert, Table2, X } from 'lucide-react'
import { useState } from 'react'
import { api } from '../lib/api'
import { cn } from '../lib/cn'
import { useConversation } from '../lib/conversation'
import { NONE, useSelection } from '../lib/selection'
import { Badge, Button } from './ui'

type Path = { catalog?: string; schema?: string; table?: string }

/** Unity Catalog, as the signed-in user sees it: catalog → schema → table → columns. */
export function CatalogPicker({ requestId, editable = true }: { requestId: string; editable?: boolean }) {
  const [path, setPath] = useState<Path>({})
  const picked = useSelection((state) => state.inputs[requestId] ?? NONE)
  const toggle = useSelection((state) => state.toggle)
  const send = useConversation((state) => state.send)
  const busy = useConversation((state) => !!state.busy[requestId])

  const catalogs = useQuery({ queryKey: ['catalogs'], queryFn: api.catalogs })
  const schemas = useQuery({
    queryKey: ['schemas', path.catalog],
    queryFn: () => api.schemas(path.catalog!),
    enabled: !!path.catalog,
  })
  const tables = useQuery({
    queryKey: ['tables', path.catalog, path.schema],
    queryFn: () => api.tables(path.catalog!, path.schema!),
    enabled: !!path.schema,
  })
  const table = useQuery({
    queryKey: ['table', path.catalog, path.schema, path.table],
    queryFn: () => api.table(path.catalog!, path.schema!, path.table!),
    enabled: !!path.table,
  })

  const level = path.table ? table : path.schema ? tables : path.catalog ? schemas : catalogs
  const crumbs: [string, Path][] = [['Catalogs', {}]]
  if (path.catalog) crumbs.push([path.catalog, { catalog: path.catalog }])
  if (path.schema) crumbs.push([path.schema, { catalog: path.catalog, schema: path.schema }])
  if (path.table) crumbs.push([path.table, path])

  return (
    <section aria-labelledby="browse-title" className="flex flex-col gap-3">
      <h2 id="browse-title" className="text-sm font-semibold">Browse the catalog</h2>
      <nav aria-label="Catalog path" className="flex flex-wrap items-center gap-1 text-sm">
        {crumbs.map(([label, target], index) => (
          <span key={label + index} className="flex items-center gap-1">
            {index > 0 && <ChevronRight aria-hidden className="size-3.5 text-soft" />}
            <button
              type="button"
              className={cn('rounded px-1 hover:bg-raised', index === crumbs.length - 1 && 'font-medium')}
              onClick={() => setPath(target)}
            >
              {label}
            </button>
          </span>
        ))}
      </nav>

      {level.isLoading && <p className="text-sm text-soft">Loading…</p>}
      {level.isError && (
        <p role="alert" className="text-sm text-bad">
          {(level.error as Error).message || "Couldn't read Unity Catalog."}
        </p>
      )}

      {!path.table && level.data && Array.isArray(level.data) && (
        <ul className="flex flex-col divide-y divide-line rounded-[var(--radius-control)] border border-line">
          {level.data.length === 0 && <li className="px-3 py-2 text-sm text-soft">Nothing here yet.</li>}
          {level.data.map((item) => {
            const next: Path = !path.catalog
              ? { catalog: item.name }
              : !path.schema
                ? { catalog: path.catalog, schema: item.name }
                : { ...path, table: item.name }
            const Icon = path.schema ? Table2 : Database
            return (
              <li key={item.name}>
                <button
                  type="button"
                  onClick={() => setPath(next)}
                  className="flex w-full items-start gap-2 px-3 py-2 text-left hover:bg-raised"
                >
                  <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-soft" />
                  <span className="min-w-0">
                    <span className="block font-mono text-sm">{item.name}</span>
                    {item.comment && <span className="block truncate text-xs text-soft">{item.comment}</span>}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}

      {path.table && table.data && (
        <div className="flex flex-col gap-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="font-mono text-sm font-medium">{table.data.full_name}</p>
              {table.data.comment && <p className="text-xs text-soft">{table.data.comment}</p>}
            </div>
            <Button
              size="sm"
              variant={picked.includes(table.data.full_name) ? 'secondary' : 'primary'}
              onClick={() => toggle(requestId, table.data!.full_name)}
            >
              {picked.includes(table.data.full_name) ? (
                <>
                  <X aria-hidden className="size-4" /> Remove input
                </>
              ) : (
                <>
                  <Plus aria-hidden className="size-4" /> Use as input
                </>
              )}
            </Button>
          </div>
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Columns of {table.data.full_name}</caption>
            <thead className="text-xs text-soft">
              <tr>
                <th className="py-1 pr-3 font-medium">Column</th>
                <th className="py-1 pr-3 font-medium">Type</th>
                <th className="py-1 font-medium">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {table.data.columns.map((column) => (
                <tr key={column.name}>
                  <td className="py-1.5 pr-3 font-mono">{column.name}</td>
                  <td className="py-1.5 pr-3 text-soft">{column.type}</td>
                  <td className="py-1.5">
                    {column.pii && (
                      <Badge tone="warn" className="mr-2">
                        <ShieldAlert aria-hidden className="size-3" /> Personal data
                      </Badge>
                    )}
                    <span className="text-xs text-soft">{column.comment}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div>
        <p className="mb-1 text-sm font-semibold">Picked to send</p>
        {picked.length === 0 ? (
          <p className="text-sm text-soft">Open a table and choose “Use as input”.</p>
        ) : (
          <ul className="flex flex-wrap gap-1.5">
            {picked.map((name) => (
              <li key={name}>
                <Badge tone="active" className="font-mono">
                  {name}
                  <button type="button" aria-label={`Remove ${name}`} onClick={() => toggle(requestId, name)}>
                    <X aria-hidden className="size-3" />
                  </button>
                </Badge>
              </li>
            ))}
          </ul>
        )}
        {picked.length > 0 && editable && (
          <Button
            size="sm"
            variant="primary"
            className="mt-2"
            disabled={busy}
            onClick={() => send(requestId, `Use these tables as inputs: ${picked.join(', ')}`)}
          >
            Send these tables to the assistant
          </Button>
        )}
      </div>
    </section>
  )
}
