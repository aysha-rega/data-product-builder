import { AlertTriangle, Check } from 'lucide-react'
import { cn } from '../lib/cn'
import { isLifecycle, LIFECYCLE_STEPS, lifecycleStatuses, STEPS, stepStatuses } from '../lib/steps'
import { Hint } from './ui'

const SPOKEN = { done: '(done)', current: '(current)', failed: '(needs attention)', todo: '' }

/** The seven steps of a request, with where this one is. Each step explains itself on hover or focus. */
export function StepTracker({ state, details }: { state: string; details?: Record<string, any> }) {
  const lifecycle = isLifecycle(details)
  const steps = lifecycle ? LIFECYCLE_STEPS : STEPS
  const statuses = lifecycle ? lifecycleStatuses(state) : stepStatuses(state, details)
  return (
    <ol aria-label="Steps" className="flex flex-col">
      {steps.map((step, index) => {
        const status = statuses[index]
        return (
          <li
            key={step.key}
            aria-current={status === 'current' ? 'step' : undefined}
            className="relative flex items-start gap-3 pb-4 last:pb-0"
          >
            {index < steps.length - 1 && (
              <span
                aria-hidden
                className={cn('absolute left-[11px] top-6 h-[calc(100%-1.5rem)] w-px', status === 'done' ? 'bg-ok/50' : 'bg-line')}
              />
            )}
            <span
              className={cn(
                'relative flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-medium',
                status === 'done' && 'border-ok bg-ok text-white',
                status === 'current' && 'border-brand bg-brand text-brand-ink',
                status === 'failed' && 'border-bad bg-bad/10 text-bad',
                status === 'todo' && 'border-line bg-surface text-soft',
              )}
            >
              {status === 'done' ? (
                <Check aria-hidden className="size-3.5" />
              ) : status === 'failed' ? (
                <AlertTriangle aria-hidden className="size-3.5" />
              ) : (
                index + 1
              )}
            </span>
            <span className="min-w-0 pt-0.5 leading-5">
              <span className={cn('mr-1.5 text-[13.5px]', status === 'todo' ? 'text-soft' : 'text-ink', status === 'current' && 'font-semibold')}>
                {step.label}
              </span>
              <span className="inline-flex translate-y-0.5 align-baseline">
                <Hint label={step.label}>{step.about}</Hint>
              </span>
              <span className="sr-only">{SPOKEN[status]}</span>
            </span>
          </li>
        )
      })}
    </ol>
  )
}
