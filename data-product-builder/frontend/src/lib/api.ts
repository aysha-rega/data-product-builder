// The backend API (backend/app/api.py). Every call is same-origin: the Databricks App serves both.

export type RequestRow = {
  id: string
  title: string
  requester: string
  state: string
  row_version: number
  domain: string | null
  product_id: string | null
  dbt_project: string | null
  details: Record<string, unknown>
  card: Record<string, unknown> | null
  edits: Record<string, number>
  external: Record<string, unknown>
  folder_id?: string | null
  created_at: string
  updated_at: string
  allowed_events?: string[]
}

export type HistoryEvent = {
  id: number
  request_id: string
  type: string
  actor: string
  data: Record<string, unknown>
  created_at: string
}

export type CatalogItem = { name: string; comment: string }

export type Column = { name: string; type: string; comment: string; pii: boolean }

export type TableDetail = {
  catalog: string
  schema: string
  name: string
  full_name: string
  comment: string
  columns: Column[]
}

export type Card = Record<string, any> & { type: string }

export type Message = { role: 'user' | 'assistant'; text: string; card?: Card | null; at?: string; tools?: string[] }

export type StreamEvent =
  | { type: 'tool'; name: string; status: 'start' | 'done' }
  | { type: 'text'; text: string }
  | { type: 'card'; card: Card }
  | { type: 'request'; request: RequestRow }
  | { type: 'error'; message: string }
  | { type: 'done' }

export type KpiEntry = Record<string, any> & { name: string; title: string; definition: string; shape: string }

export type DataProduct = {
  id: string
  title: string
  version: string
  owner: string
  dbt_project: string
  purpose: string
  gold: string
  status: 'active' | 'deprecated' | 'retired'
  attention: 'ok' | 'review_due' | 'overdue' | 'retiring' | 'ready_to_remove' | 'retired'
  review_every: number
  review_date: string | null
  last_reviewed: string | null
  retirement_date: string | null
  versions: number[]
  latest_version: number | null
  old_version_retires: string | null
}

export type Folder = { id: string; owner: string; name: string }

export type LifecycleKind = 'review' | 'retire' | 'promote' | 'drop_version'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new ApiError(response.status, typeof body.detail === 'string' ? body.detail : response.statusText)
  }
  if (response.status === 204) return undefined as T   // deleted, filed, renamed: nothing to read back
  return response.json() as Promise<T>
}

const query = (params: Record<string, string>) => new URLSearchParams(params).toString()

export const api = {
  me: () => call<{ email: string; org: string }>('/me'),
  health: () => call<{ ok: boolean; platform: string; catalog: string }>('/health'),
  requests: () => call<RequestRow[]>('/requests'),
  request: (id: string) => call<RequestRow>(`/requests/${encodeURIComponent(id)}`),
  history: (id: string) => call<HistoryEvent[]>(`/requests/${encodeURIComponent(id)}/history`),
  createRequest: (title: string, about?: { kind: LifecycleKind; product_id: string }) =>
    call<RequestRow>('/requests', { method: 'POST', body: JSON.stringify({ title, ...about }) }),
  catalogs: () => call<CatalogItem[]>('/catalog/catalogs'),
  schemas: (catalog: string) => call<CatalogItem[]>(`/catalog/schemas?${query({ catalog })}`),
  tables: (catalog: string, schema: string) =>
    call<CatalogItem[]>(`/catalog/tables?${query({ catalog, schema })}`),
  table: (catalog: string, schema: string, name: string) =>
    call<TableDetail>(`/catalog/table?${query({ catalog, schema, name })}`),
  messages: (id: string) => call<Message[]>(`/requests/${encodeURIComponent(id)}/messages`),
  kpiLibrary: () => call<KpiEntry[]>('/kpi-library'),
  changeKpi: (entry: KpiEntry) =>
    call<{ pull_request: { number: number; url: string } }>('/kpi-library', {
      method: 'POST',
      body: JSON.stringify({ entry }),
    }),
  dataProducts: () => call<DataProduct[]>('/data-products'),
  refresh: (id: string) => call<RequestRow>(`/requests/${id}/refresh`, { method: 'POST' }),
  deleteRequest: (id: string) => call<void>(`/requests/${id}`, { method: 'DELETE' }),
  fileRequest: (id: string, folder_id: string | null) =>
    call<void>(`/requests/${id}/folder`, { method: 'PUT', body: JSON.stringify({ folder_id }) }),
  folders: () => call<Folder[]>('/folders'),
  createFolder: (name: string) => call<Folder>('/folders', { method: 'POST', body: JSON.stringify({ name }) }),
  renameFolder: (id: string, name: string) =>
    call<void>(`/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) }),
  deleteFolder: (id: string) => call<void>(`/folders/${id}`, { method: 'DELETE' }),
}

/** One turn with the assistant: posts the message, then reads the server-sent events as they arrive. */
export async function chat(requestId: string, message: string, reason: string | undefined,
                           onEvent: (event: StreamEvent) => void): Promise<void> {
  const response = await fetch(`/api/requests/${encodeURIComponent(requestId)}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, reason: reason ?? null }),
  })
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => ({}))
    throw new ApiError(response.status, typeof body.detail === 'string' ? body.detail : response.statusText)
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const chunks = buffer.split('\n\n')
    buffer = chunks.pop() ?? ''
    for (const chunk of chunks) {
      const line = chunk.split('\n').find((l) => l.startsWith('data: '))
      if (line) onEvent(JSON.parse(line.slice(6)) as StreamEvent)
    }
  }
}
