import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CatalogPicker } from './CatalogPicker'
import { InputsUsed } from './InputsUsed'
import { RequestList } from './RequestList'
import { MemoryRouter } from 'react-router'
import { StepTracker } from './StepTracker'

const replies: Record<string, unknown> = {
  '/api/catalog/catalogs': [{ name: 'hse_dev', comment: 'HSE, development' }],
  '/api/catalog/schemas?catalog=hse_dev': [{ name: 'silver', comment: 'Cleaned' }],
  '/api/catalog/tables?catalog=hse_dev&schema=silver': [{ name: 'slv_hse_incidents', comment: 'Incidents' }],
  '/api/catalog/table?catalog=hse_dev&schema=silver&name=slv_hse_incidents': {
    catalog: 'hse_dev', schema: 'silver', name: 'slv_hse_incidents', full_name: 'hse_dev.silver.slv_hse_incidents',
    comment: 'Incidents',
    columns: [
      { name: 'incident_id', type: 'int', comment: '', pii: false },
      { name: 'reported_by', type: 'string', comment: 'Who reported it', pii: true },
    ],
  },
}

function withQueries(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>)
}

afterEach(() => vi.restoreAllMocks())

describe('StepTracker', () => {
  it('marks the current step for assistive technology', () => {
    render(<StepTracker state="CONTRACT_REVIEW" />)
    expect(screen.getByText('Agree the contract').closest('li')).toHaveAttribute('aria-current', 'step')
    expect(screen.getAllByText('(done)')).toHaveLength(3)
  })

  it('explains each step on focus', async () => {
    const user = userEvent.setup()
    render(<StepTracker state="CONTRACT_REVIEW" />)
    await user.tab()
    expect((await screen.findAllByText(/source tables the measure is built from/)).length).toBeGreaterThan(0)
  })
})

describe('InputsUsed', () => {
  it('shows catalog, schema and table, and the columns the measure uses with their meaning', () => {
    render(
      <InputsUsed
        details={{
          inputs: ['hse_dev.silver.slv_hse_incidents'],
          tables: {
            slv_hse_incidents: {
              site_id: { data_type: 'string', description: 'The site' },
              reported_by: { data_type: 'string', pii: true, description: 'Who reported it' },
              notes: { data_type: 'string' },
            },
          },
          inputs_used: { slv_hse_incidents: ['site_id', 'reported_by'] },
        }}
      />,
    )
    expect(screen.getByText('slv_hse_incidents')).toBeInTheDocument()
    expect(screen.getByText('hse_dev')).toBeInTheDocument()
    expect(screen.getByText('silver')).toBeInTheDocument()
    expect(screen.getByText('Columns the measure uses (2)')).toBeInTheDocument()
    expect(screen.getByText('Who reported it')).toBeInTheDocument()
    expect(screen.getByText('Personal data')).toBeInTheDocument()
    expect(screen.queryByText('notes')).not.toBeInTheDocument()
  })
})

describe('CatalogPicker', () => {
  it('walks down to a table, flags personal data, and picks it as an input', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const body = replies[String(url)]
      return new Response(JSON.stringify(body ?? { detail: 'not found' }), { status: body ? 200 : 404 })
    })
    const user = userEvent.setup()
    withQueries(<CatalogPicker requestId="r1" />)

    await user.click(await screen.findByRole('button', { name: /hse_dev/ }))
    await user.click(await screen.findByRole('button', { name: /silver/ }))
    await user.click(await screen.findByRole('button', { name: /slv_hse_incidents/ }))

    expect(await screen.findByText('hse_dev.silver.slv_hse_incidents')).toBeInTheDocument()
    expect(screen.getByText('Personal data').closest('tr')).toHaveTextContent('reported_by')
    await user.click(screen.getByRole('button', { name: /Use as input/ }))
    expect(screen.getByRole('button', { name: 'Remove hse_dev.silver.slv_hse_incidents' })).toBeInTheDocument()
  })

  it('shows an error it can read when Unity Catalog refuses', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: "Not found, or you don't have access." }), { status: 404 }),
    )
    withQueries(<CatalogPicker requestId="r2" />)
    expect(await screen.findByRole('alert')).toHaveTextContent("you don't have access")
  })
})


describe('RequestList', () => {
  it('shows folders with their requests, then the requests in no folder', async () => {
    const row = (id: string, title: string, folder_id: string | null) => ({ id, title, folder_id, state: 'DRAFT' })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const body = String(url) === '/api/folders' ? [{ id: 'f1', owner: 'a', name: 'Safety KPIs' }]
        : [row('r1', 'TRIR per site', 'f1'), row('r2', 'LTIFR per site', null)]
      return new Response(JSON.stringify(body), { status: 200 })
    })
    withQueries(<MemoryRouter><RequestList /></MemoryRouter>)
    const folder = await screen.findByRole('button', { name: /^Safety KPIs/ })
    expect(folder).toHaveAttribute('aria-expanded', 'true')
    expect(await screen.findByText('TRIR per site')).toBeInTheDocument()
    expect(screen.getByText('LTIFR per site')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Options for TRIR per site' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New folder' })).toBeInTheDocument()
  })
})
