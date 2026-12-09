import { useMemo, useState } from 'react'
import { cn } from '../lib/cn'
import { diffLines } from '../lib/diff'

/** A file from a card: numbered lines, and, when there's an earlier version, a "what changed" view. */
export function CodeView({ text, previous }: { text: string; previous?: string | null }) {
  const [showChanges, setShowChanges] = useState(false)
  const changed = useMemo(() => (previous && previous !== text ? diffLines(previous, text) : null), [previous, text])
  const lines = showChanges && changed ? changed : text.split('\n').map((line) => ({ kind: 'same' as const, text: line }))
  return (
    <div className="flex flex-col gap-1">
      {changed && (
        <label className="flex items-center gap-2 self-end text-xs text-soft">
          <input type="checkbox" checked={showChanges} onChange={(e) => setShowChanges(e.target.checked)} />
          Show what changed since the last version
        </label>
      )}
      <pre className="max-h-80 overflow-auto rounded-lg bg-raised p-3 font-mono text-xs leading-5">
        <code>
          {lines.map((line, index) => (
            <div
              key={index}
              className={cn(
                'flex gap-3',
                line.kind === 'added' && 'bg-ok/15',
                line.kind === 'removed' && 'bg-bad/15 line-through decoration-bad/40',
              )}
            >
              <span aria-hidden className="w-6 shrink-0 select-none text-right text-soft">
                {line.kind === 'added' ? '+' : line.kind === 'removed' ? '−' : index + 1}
              </span>
              <span className="whitespace-pre">{line.text}</span>
            </div>
          ))}
        </code>
      </pre>
    </div>
  )
}
