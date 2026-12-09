// How a request's state (backend/app/states.py) looks on screen: which of the seven steps it's at, and its badge.
// Words are for business readers: no "PR", "DEV" or "dbt" here.

export const STEPS = [
  { key: 'data', label: 'Choose the data', about: 'The source tables the measure is built from.' },
  { key: 'measure', label: 'Define the measure', about: 'Which KPI, how it is calculated, and by what (site, month).' },
  { key: 'describe', label: 'Describe the product', about: 'Who owns it, what it is for and how often it refreshes.' },
  { key: 'contract', label: 'Agree the contract', about: 'The promise to everyone who uses it: its columns, their meaning and the checks it must pass.' },
  { key: 'results', label: 'Check the results', about: 'A preview of the real numbers and the quality checks. Nothing is saved yet.' },
  { key: 'build', label: 'Build and test', about: 'Built in the development area and tested.' },
  { key: 'approval', label: 'Send for approval', about: 'Sent to the data product owner. It goes live once they approve.' },
] as const

/** A request about a live product (an owner review, or retiring it) has three steps. */
export const LIFECYCLE_STEPS = [
  { key: 'look', label: 'Look at the product', about: 'Its purpose, owner, dates and who uses it.' },
  { key: 'decide', label: 'Decide', about: 'Keep it (the next review date moves on), or retire it in two approved steps.' },
  { key: 'approval', label: 'Send for approval', about: 'Sent for approval: to the data owner for a retirement, to the data product owner otherwise. Nothing changes until they approve.' },
] as const

export type Tone = 'neutral' | 'active' | 'ok' | 'warn' | 'bad'
export type StepStatus = 'done' | 'current' | 'todo' | 'failed'

type StateView = { step: number; label: string; tone: Tone; done?: boolean; failed?: boolean }

const VIEW: Record<string, StateView> = {
  DRAFT: { step: 0, label: 'In progress', tone: 'neutral' },
  CONTRACT_REVIEW: { step: 3, label: 'Contract to review', tone: 'active' },
  MODEL_GENERATING: { step: 4, label: 'Preparing results', tone: 'active' },
  PREVIEW_RUNNING: { step: 4, label: 'Preparing results', tone: 'active' },
  PREVIEW_FAILED: { step: 4, label: "Results didn't run", tone: 'bad', failed: true },
  MODEL_REVIEW: { step: 4, label: 'Results to review', tone: 'active' },
  PRECHECK: { step: 5, label: 'Building', tone: 'active' },
  DEV_BUILD_RUNNING: { step: 5, label: 'Building', tone: 'active' },
  DEV_BUILD_FAILED: { step: 5, label: 'Build failed', tone: 'bad', failed: true },
  DEV_BUILT: { step: 6, label: 'Sending for approval', tone: 'active' },
  PR_RAISING: { step: 6, label: 'Sending for approval', tone: 'active' },
  PR_FAILED: { step: 6, label: "Couldn't send", tone: 'bad', failed: true },
  PR_OPEN: { step: 6, label: 'Awaiting approval', tone: 'ok' },
  PR_CLOSED: { step: 6, label: 'Not approved', tone: 'neutral', done: true },
  MERGED: { step: 6, label: 'Approved', tone: 'ok', done: true },
  PROD_DEPLOYED: { step: 6, label: 'Live', tone: 'ok', done: true },
  PROD_DEPLOY_FAILED: { step: 6, label: "Couldn't go live", tone: 'bad', failed: true },
  DECLINED: { step: -1, label: 'Closed', tone: 'neutral', done: true },
  CAP_REACHED: { step: -1, label: 'Needs a decision', tone: 'warn' },
  HANDED_OFF: { step: -1, label: 'With a data engineer', tone: 'neutral', done: true },
  ABANDONED: { step: -1, label: 'Expired', tone: 'neutral', done: true },
  LIFECYCLE_REVIEW: { step: 1, label: 'Awaiting your decision', tone: 'active' },
}

export function viewOf(state: string): StateView {
  return VIEW[state] ?? { step: 0, label: state, tone: 'neutral' }
}

/** The details a draft has so far decide which of the first three steps it's on. */
type Details = { inputs?: unknown[]; kpi?: unknown; output?: { owner?: string; purpose?: string }; kind?: string }

export const isLifecycle = (details?: Details) =>
  ['review', 'retire', 'promote', 'drop_version'].includes(details?.kind ?? '')

/** The steps of a lifecycle request: look (draft), decide (card on screen), approval (sent). */
export function lifecycleStatuses(state: string): StepStatus[] {
  const view = viewOf(state)
  const step = state === 'DRAFT' ? 0 : state === 'LIFECYCLE_REVIEW' ? 1 : view.step < 0 ? -1 : 2
  return LIFECYCLE_STEPS.map((_, index) => {
    if (step < 0) return 'todo'
    if (index < step || (view.done && index <= step)) return 'done'
    if (index === step) return view.failed ? 'failed' : 'current'
    return 'todo'
  })
}

function draftStep(details?: Details): number {
  if (!details?.inputs?.length) return 0
  if (!details.kpi) return 1
  return 2
}

/** Each step's status for the tracker: done, current, failed, or to do. */
export function stepStatuses(state: string, details?: Details): StepStatus[] {
  const view = viewOf(state)
  const step = state === 'DRAFT' ? draftStep(details) : view.step
  return STEPS.map((_, index) => {
    if (view.done && step >= 0) return index <= step ? 'done' : 'todo'
    if (step < 0) return 'todo'
    if (index < step) return 'done'
    if (index === step) return view.failed ? 'failed' : 'current'
    return 'todo'
  })
}
