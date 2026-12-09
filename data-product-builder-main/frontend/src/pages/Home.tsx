import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { StatusBadge } from '../components/StatusBadge'
import { Panel, PanelTitle } from '../components/ui'
import { api } from '../lib/api'

export function Home() {
  const requests = useQuery({ queryKey: ['requests'], queryFn: api.requests })
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">My data product requests</h1>
        <p className="mt-1 max-w-[70ch] text-sm text-soft">
          Describe a business measure in a sentence. You'll agree its data contract, check the results from the real
          data, and then send it to its data product owner for approval.
        </p>
      </header>
      <Panel className="overflow-x-auto">
        <div className="border-b border-line px-4 py-3">
          <PanelTitle>Requests</PanelTitle>
        </div>
        {requests.isError && (
          <p role="alert" className="p-4 text-sm text-bad">
            Couldn't load your requests.
          </p>
        )}
        {requests.data?.length === 0 && (
          <p className="p-4 text-sm text-soft">No requests yet. Start one with “New data product” on the left.</p>
        )}
        {!!requests.data?.length && (
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-soft">
              <tr>
                <th className="px-4 py-2 font-medium">Request</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Updated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {requests.data.map((request) => (
                <tr key={request.id} className="hover:bg-raised">
                  <td className="px-4 py-2.5">
                    <Link to={`/requests/${request.id}`} className="font-medium hover:underline">
                      {request.title}
                    </Link>
                  </td>
                  <td className="px-4 py-2.5">
                    <StatusBadge state={request.state} />
                  </td>
                  <td className="px-4 py-2.5 text-soft">
                    <time dateTime={request.updated_at}>{new Date(request.updated_at).toLocaleString()}</time>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  )
}
