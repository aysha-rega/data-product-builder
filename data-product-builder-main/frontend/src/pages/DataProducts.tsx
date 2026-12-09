import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { Badge, Button, Panel } from '../components/ui'
import { api, type DataProduct, type LifecycleKind } from '../lib/api'
import { lifeOf, needsAttention } from '../lib/products'

/** The first message of a request about a live product, in the user's words. */
function ask(kind: LifecycleKind, p: DataProduct): string {
  const [old, newest] = [Math.min(...p.versions), Math.max(...p.versions)]
  return {
    review: `Review ${p.title}`,
    retire: `Retire ${p.title}`,
    promote: `Switch everyone to version ${newest} of ${p.title}`,
    drop_version: `Remove version ${old} of ${p.title}`,
  }[kind]
}

/** The live data products, with where each one is in its life. Review and retire start a conversation with the
 * assistant about that product: a review or version switch goes to its data product owner for approval, a
 * retirement to its data owner. */
export function DataProducts() {
  const products = useQuery({ queryKey: ['data-products'], queryFn: api.dataProducts })
  const [only, setOnly] = useState(false)
  const navigate = useNavigate()
  const queries = useQueryClient()
  const start = useMutation({
    mutationFn: ({ kind, product }: { kind: LifecycleKind; product: DataProduct }) =>
      api.createRequest(`${ask(kind, product)}`, { kind, product_id: product.id }),
    onSuccess: (request, { kind, product }) => {
      queries.invalidateQueries({ queryKey: ['requests'] })
      navigate(`/requests/${request.id}`, { state: { first: ask(kind, product) } })
    },
  })
  const shown = (products.data ?? []).filter((p) => !only || needsAttention(p))
  const waiting = (products.data ?? []).filter(needsAttention).length

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="max-w-[70ch]">
          <h1 className="text-2xl font-semibold tracking-tight">Data products</h1>
          <p className="mt-1 text-sm text-soft">
            Approved by their data product owners and available to use. Each is reviewed by its data product owner on
            a schedule, and retired in two steps approved by its data owner when it's no longer needed.
          </p>
        </div>
        <Button variant={only ? 'primary' : 'secondary'} size="sm" aria-pressed={only} onClick={() => setOnly(!only)}>
          Needs attention ({waiting})
        </Button>
      </header>
      {start.isError && (
        <p role="alert" className="text-sm text-bad">
          {(start.error as Error).message}
        </p>
      )}
      <Panel className="overflow-x-auto">
        {products.isLoading && <p className="p-4 text-sm text-soft">Loading…</p>}
        {products.isError && <p role="alert" className="p-4 text-sm text-bad">Couldn't load the data products.</p>}
        {products.data && shown.length === 0 && (
          <p className="p-4 text-sm text-soft">{only ? 'Nothing needs attention.' : 'None approved yet.'}</p>
        )}
        {!!shown.length && (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line text-xs text-soft">
              <tr>
                {['Data product', 'Status', 'Version', 'Owner', ''].map((h, i) => (
                  <th key={i} className="px-4 py-2.5 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {shown.map((p) => {
                const life = lifeOf(p)
                const busy = start.isPending && start.variables?.product.id === p.id
                return (
                  <tr key={p.id} className="align-top">
                    <td className="px-4 py-3">
                      <span className="block font-medium">{p.title}</span>
                      {p.purpose && <span className="block max-w-[46ch] text-xs text-soft">{p.purpose}</span>}
                      <span className="block font-mono text-[11px] text-soft">{p.gold}</span>
                    </td>
                    <td className="px-4 py-3">
                      <Badge tone={life.tone}>{life.label}</Badge>
                      {p.versions.length > 1 && (
                        <span className="mt-1 block text-xs text-soft">
                          Versions {p.versions.join(' and ')}; everyone gets {p.latest_version}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">{p.version}</td>
                    <td className="px-4 py-3">{p.owner}</td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1.5">
                        {p.status === 'active' && (
                          <Button size="sm" disabled={busy} onClick={() => start.mutate({ kind: 'review', product: p })}>
                            Review
                          </Button>
                        )}
                        {p.status === 'active' && p.versions.length > 1 && p.latest_version !== Math.max(...p.versions) && (
                          <Button size="sm" disabled={busy} onClick={() => start.mutate({ kind: 'promote', product: p })}>
                            Switch to version {Math.max(...p.versions)}
                          </Button>
                        )}
                        {p.status === 'active' && p.versions.length > 1 && (
                          <Button size="sm" variant="ghost" disabled={busy} onClick={() => start.mutate({ kind: 'drop_version', product: p })}>
                            Remove version {Math.min(...p.versions)}
                          </Button>
                        )}
                        {(p.status === 'active' || p.attention === 'ready_to_remove') && (
                          <Button size="sm" variant="ghost" disabled={busy} onClick={() => start.mutate({ kind: 'retire', product: p })}>
                            {p.attention === 'ready_to_remove' ? 'Remove…' : 'Retire…'}
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  )
}
