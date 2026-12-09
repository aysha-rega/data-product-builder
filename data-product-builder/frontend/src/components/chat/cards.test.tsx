import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { diffLines } from '../../lib/diff'
import { CardView, ReplacedCard } from './Cards'

const contract = {
  type: 'contract', kind: 'contract', number: 2, hash: 'h', confirm: 'Approve contract', decline: 'Decline',
  title: 'TRIR', product_id: 'hse-trir', gold: 'gld_hse_trir', version: '1.0.0', version_label: '1.0.0 (new)',
  fields: { title: 'TRIR', owner: 'HSE analytics', purpose: 'Compare sites', refresh: 'daily' },
  rows: [{ label: 'Definition', value: 'Recordable incidents per 200,000 hours' }],
  checks: [{ name: 'Valid ODCS', passed: true }],
  files: [{ path: 'models/gold/gld_hse_trir.odcs.yaml', text: 'id: hse-trir\nversion: 1.1.0', previous: 'id: hse-trir\nversion: 1.0.0' }],
}

const model = {
  type: 'model', kind: 'model', number: 1, hash: 'm', confirm: 'Approve model', decline: 'Decline', gold: 'gld_hse_trir',
  note: 'Preview only', checks: [{ name: 'One row per site_id, month', passed: true }],
  preview: { columns: ['site_id', 'trir', 'reported_by'], rows: [['S02', '13.22', '•••'], ['S03', '', '•••']], hidden: ['reported_by'] },
  files: [{ path: 'models/gold/gld_hse_trir.sql', text: 'select 1' }],
}

describe('cards', () => {
  it('Approve sends the card’s button words, exactly', async () => {
    const send = vi.fn()
    render(<CardView card={contract} active send={send} />)
    await userEvent.click(screen.getByRole('button', { name: 'Approve contract' }))
    expect(send).toHaveBeenCalledWith('Approve contract')
  })

  it('Decline needs a reason, and sends it with the tap', async () => {
    const send = vi.fn()
    render(<CardView card={contract} active send={send} />)
    await userEvent.click(screen.getByRole('button', { name: 'Decline' }))
    const confirm = within(screen.getByRole('dialog')).getByRole('button', { name: 'Decline' })
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Why?'), 'Wrong grain')
    await userEvent.click(confirm)
    expect(send).toHaveBeenCalledWith('Decline', 'Wrong grain')
  })

  it('an approved card can’t be tapped again, and says it was approved', () => {
    render(<CardView card={contract} active={false} status="approved" send={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Approve contract' })).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('Approved')
  })

  it('an older version folds to one line that points to the newer one', () => {
    render(<ReplacedCard card={contract} by={3} />)
    expect(screen.getByText('Data contract, version 2: replaced by version 3 below')).toBeInTheDocument()
  })

  it('technical names stay folded under Technical details', () => {
    render(<CardView card={{ ...contract, technical: [{ label: 'Table', value: 'gld_hse_trir' }] }} active send={vi.fn()} />)
    expect(screen.getByText('Technical details').closest('details')).not.toHaveAttribute('open')
  })

  it('Request changes sends what the user wrote, through the assistant', async () => {
    const send = vi.fn()
    render(<CardView card={model} active send={send} />)
    await userEvent.click(screen.getByRole('button', { name: /Request changes/ }))
    await userEvent.type(screen.getByLabelText('What would you like changed?'), 'days lost never negative')
    await userEvent.click(screen.getByRole('button', { name: 'Send to the assistant' }))
    expect(send).toHaveBeenCalledWith('Change: days lost never negative')
  })

  it('a receipt wraps long names instead of spilling out', () => {
    const long = 'tests/datacontract_cli/hse_near_miss_ratio/hse_near_miss_ratio__1_0_0__generated_test.sql'
    render(<CardView card={{ type: 'receipt', title: 'Sent for approval', tone: 'ok', rows: [{ label: 'Files', value: long }] }} active send={vi.fn()} />)
    expect(screen.getByText(long).className).toContain('overflow-wrap:anywhere')
  })

  it('Edit sends only the fields that changed', async () => {
    const send = vi.fn()
    render(<CardView card={contract} active send={send} />)
    await userEvent.click(screen.getByRole('button', { name: /Edit/ }))
    const owner = screen.getByDisplayValue('HSE analytics')
    await userEvent.clear(owner)
    await userEvent.type(owner, 'Site safety')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(send).toHaveBeenCalledWith('Edit: owner = Site safety')
  })

  it('the model card shows the preview, nulls, and hidden personal data', () => {
    render(<CardView card={model} active send={vi.fn()} />)
    expect(screen.getByRole('table', { name: /Preview/ })).toHaveTextContent('13.22')
    expect(screen.getByText('empty')).toBeInTheDocument()
    expect(screen.getByText(/Personal data hidden: reported_by/)).toBeInTheDocument()
  })

  it('the diff marks what changed between versions', () => {
    expect(diffLines('a\nb\nc', 'a\nB\nc')).toEqual([
      { kind: 'same', text: 'a' }, { kind: 'removed', text: 'b' }, { kind: 'added', text: 'B' }, { kind: 'same', text: 'c' },
    ])
  })
})


describe('contract lifecycle fields', () => {
  it('Edit offers the owner review interval and a retire date, and sends only what changed', async () => {
    const send = vi.fn()
    render(<CardView card={{ ...contract, fields: { ...contract.fields, review_every: '6', retire_on: '' } }} active send={send} />)
    await userEvent.click(screen.getByRole('button', { name: /Edit/ }))
    await userEvent.selectOptions(screen.getByLabelText('Owner review'), '12')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(send).toHaveBeenCalledWith('Edit: review_every = 12')
  })
})

describe('lifecycle cards', () => {
  const review = { type: 'review', kind: 'review', number: 1, hash: 'r', title: 'Owner review: TRIR', confirm: 'Keep it',
    decline: 'Retire it', plain_decline: true, rows: [{ label: 'Used', value: 'Nobody has read it in the last 90 days.' }] }

  it('Retire it is a choice: sent at once, no reason dialog', async () => {
    const send = vi.fn()
    render(<CardView card={review} active send={send} />)
    await userEvent.click(screen.getByRole('button', { name: 'Retire it' }))
    expect(send).toHaveBeenCalledWith('Retire it')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('after the choice, the card says what was chosen', () => {
    render(<CardView card={review} active={false} status="declined" send={vi.fn()} />)
    expect(screen.getByRole('status')).toHaveTextContent('Chose: Retire it')
  })
})
