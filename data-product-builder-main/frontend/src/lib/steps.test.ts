import { describe, expect, it } from 'vitest'
import { lifecycleStatuses, STEPS, stepStatuses, viewOf } from './steps'
import { lifeOf } from './products'

describe('steps', () => {
  it('a draft moves through its first three steps as the details arrive', () => {
    expect(stepStatuses('DRAFT')).toEqual(['current', 'todo', 'todo', 'todo', 'todo', 'todo', 'todo'])
    expect(stepStatuses('DRAFT', { inputs: ['a.b.c'] })[1]).toBe('current')
    expect(stepStatuses('DRAFT', { inputs: ['a.b.c'], kpi: {} }).slice(0, 3)).toEqual(['done', 'done', 'current'])
  })

  it('a failed step is marked, not shown as current', () => {
    expect(stepStatuses('DEV_BUILD_FAILED')[5]).toBe('failed')
  })

  it('labels are business words', () => {
    for (const label of ['PR open', 'Built in DEV', 'dbt'])
      expect(Object.values(STEPS).map((s) => s.label)).not.toContain(label)
    expect(viewOf('PR_OPEN').label).toBe('Awaiting approval')
  })

  it('contract review is at Contract', () => {
    expect(stepStatuses('CONTRACT_REVIEW')[3]).toBe('current')
  })

  it('an open PR is at the last step', () => {
    expect(stepStatuses('PR_OPEN').at(-1)).toBe('current')
  })

  it('deployed means every step is done', () => {
    expect(stepStatuses('PROD_DEPLOYED').every((status) => status === 'done')).toBe(true)
  })

  it('every backend state has a label and a tone', () => {
    const states = ['DRAFT', 'CONTRACT_REVIEW', 'MODEL_GENERATING', 'PREVIEW_RUNNING', 'PREVIEW_FAILED',
      'MODEL_REVIEW', 'PRECHECK', 'DEV_BUILD_RUNNING', 'DEV_BUILD_FAILED', 'DEV_BUILT',
      'PR_RAISING', 'PR_FAILED', 'PR_OPEN', 'PR_CLOSED', 'MERGED', 'PROD_DEPLOYED', 'PROD_DEPLOY_FAILED',
      'DECLINED', 'CAP_REACHED', 'HANDED_OFF', 'ABANDONED']
    for (const state of states) expect(viewOf(state).label).not.toBe(state)
    expect(stepStatuses('DRAFT')).toHaveLength(STEPS.length)
  })

  it('a review or retire request has three steps: look, decide, send for approval', () => {
    expect(lifecycleStatuses('DRAFT')).toEqual(['current', 'todo', 'todo'])
    expect(lifecycleStatuses('LIFECYCLE_REVIEW')).toEqual(['done', 'current', 'todo'])
    expect(lifecycleStatuses('PR_OPEN')).toEqual(['done', 'done', 'current'])
  })

  it('a product’s place in its life reads in words', () => {
    const base = { id: 'p', title: 'TRIR', version: '1.0.0', owner: 'o', dbt_project: 'd', purpose: '', gold: 'g',
      status: 'active' as const, review_every: 6, review_date: '2026-12-20', last_reviewed: null, retirement_date: null,
      versions: [], latest_version: null, old_version_retires: null }
    expect(lifeOf({ ...base, attention: 'ok' }).label).toBe('Active')
    expect(lifeOf({ ...base, attention: 'review_due' }).label).toMatch(/^Review due/)
    expect(lifeOf({ ...base, attention: 'ready_to_remove' }).tone).toBe('warn')
  })
})
