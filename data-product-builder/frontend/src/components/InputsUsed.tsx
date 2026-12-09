import { ShieldAlert, Table2 } from 'lucide-react'
import { PanelTitle } from './ui'

type ColumnInfo = { data_type?: string; pii?: boolean; description?: string }
type Details = {
  inputs?: string[]
  tables?: Record<string, Record<string, ColumnInfo>>
  inputs_used?: Record<string, string[]>
}

/** The source data this request uses, as saved on the request: each table under its catalog and schema, with the
 * columns the measure reads (or all of them, before the measure is chosen), their meaning and personal data. */
export function InputsUsed({ details }: { details: Details }) {
  const inputs = details.inputs ?? []
  if (!inputs.length)
    return (
      <section aria-labelledby="inputs-title" className="flex flex-col gap-1">
        <PanelTitle id="inputs-title">Source data</PanelTitle>
        <p className="text-sm text-soft">None chosen yet. Pick tables below, or name them in the chat.</p>
      </section>
    )
  return (
    <section aria-labelledby="inputs-title" className="flex flex-col gap-3">
      <PanelTitle id="inputs-title">Source data</PanelTitle>
      {inputs.map((fullName) => {
        const [catalog, schema, table] = fullName.split('.')
        const columns = details.tables?.[table] ?? {}
        const used = details.inputs_used?.[table]
        const shown = (used ?? Object.keys(columns)).filter((name) => name in columns)
        return (
          <article key={fullName} className="rounded-[var(--radius-control)] border border-line">
            <header className="flex items-start gap-2 border-b border-line px-3 py-2">
              <Table2 aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
              <div className="min-w-0">
                <p className="break-all text-sm font-medium">{table}</p>
                <p className="text-xs text-soft">
                  Catalog <span className="text-ink">{catalog}</span>, schema <span className="text-ink">{schema}</span>
                </p>
              </div>
            </header>
            <div className="px-3 py-2">
              <p className="mb-1.5 text-xs text-soft">
                {used ? `Columns the measure uses (${shown.length})` : `Columns (${shown.length})`}
              </p>
              <dl className="flex flex-col gap-2">
                {shown.map((name) => {
                  const info = columns[name]
                  return (
                    <div key={name} className="text-sm">
                      <dt className="flex flex-wrap items-center gap-x-2">
                        <span className="break-all font-medium">{name}</span>
                        <span className="text-xs text-soft">{info.data_type}</span>
                        {info.pii && (
                          <span className="inline-flex items-center gap-1 text-xs text-warn">
                            <ShieldAlert aria-hidden className="size-3" /> Personal data
                          </span>
                        )}
                      </dt>
                      {info.description && <dd className="text-xs text-soft">{info.description}</dd>}
                    </div>
                  )
                })}
              </dl>
            </div>
          </article>
        )
      })}
    </section>
  )
}
