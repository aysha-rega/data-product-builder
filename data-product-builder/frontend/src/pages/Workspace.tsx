import * as Tabs from '@radix-ui/react-tabs'
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router'
import { CatalogPicker } from '../components/CatalogPicker'
import { Conversation } from '../components/chat/Conversation'
import { History } from '../components/History'
import { InputsUsed } from '../components/InputsUsed'
import { StatusBadge } from '../components/StatusBadge'
import { StepTracker } from '../components/StepTracker'
import { Panel, PanelTitle } from '../components/ui'
import { api } from '../lib/api'

const tab =
  'border-b-2 border-transparent px-1 pb-2 text-sm text-soft hover:text-ink data-[state=active]:border-brand data-[state=active]:font-medium data-[state=active]:text-ink'

/** One request: the steps on the left, the conversation in the middle, the data and history on the right. On a wide
 * screen it fills the screen and only the parts inside scroll. */
export function Workspace() {
  const { requestId = '' } = useParams()
  const request = useQuery({ queryKey: ['request', requestId], queryFn: () => api.request(requestId) })

  if (request.isLoading) return <p className="text-sm text-soft">Loading…</p>
  if (request.isError || !request.data)
    return (
      <p role="alert" className="text-sm text-bad">
        This request couldn't be found.
      </p>
    )

  const { title, state, details } = request.data
  return (
    <div className="flex flex-col gap-4 xl:h-full">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="line-clamp-2 min-w-0 max-w-[70ch] text-lg font-semibold leading-snug tracking-tight">{title}</h1>
        <StatusBadge state={state} />
      </header>

      <div className="grid gap-4 xl:min-h-0 xl:flex-1 xl:grid-cols-[14.5rem_minmax(0,1fr)_17.5rem] 2xl:grid-cols-[15.5rem_minmax(0,1fr)_23rem]">
        <Panel className="h-fit p-4">
          <PanelTitle className="mb-4">Steps</PanelTitle>
          <StepTracker state={state} details={details as Record<string, any>} />
        </Panel>

        <Panel className="flex min-h-[34rem] flex-col xl:min-h-0">
          <Conversation request={request.data} />
        </Panel>

        <Panel className="flex flex-col xl:min-h-0">
          <Tabs.Root defaultValue="data" className="flex min-h-0 flex-1 flex-col">
            <Tabs.List aria-label="Request details" className="flex gap-5 border-b border-line px-4 pt-3">
              <Tabs.Trigger value="data" className={tab}>
                Data
              </Tabs.Trigger>
              <Tabs.Trigger value="history" className={tab}>
                History
              </Tabs.Trigger>
            </Tabs.List>
            <Tabs.Content value="data" className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto p-4">
              <InputsUsed details={details as Record<string, any>} />
              {state === 'DRAFT' && <CatalogPicker requestId={requestId} editable />}
            </Tabs.Content>
            <Tabs.Content value="history" className="min-h-0 flex-1 overflow-y-auto p-4">
              <History requestId={requestId} />
            </Tabs.Content>
          </Tabs.Root>
        </Panel>
      </div>
    </div>
  )
}
