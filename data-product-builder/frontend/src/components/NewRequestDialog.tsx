import * as Dialog from '@radix-ui/react-dialog'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { Button } from './ui'

export function NewRequestDialog() {
  // ?new=1 (the "Start a new data product" button at the end of a request) opens the box
  const [search, setSearch] = useSearchParams()
  const [open, setOpenState] = useState(false)
  const setOpen = (value: boolean) => {
    setOpenState(value)
    if (!value && search.get('new')) setSearch({}, { replace: true })
  }
  const shown = open || search.get('new') === '1'
  const [title, setTitle] = useState('')
  const navigate = useNavigate()
  const queries = useQueryClient()
  const description = title.trim()
  const create = useMutation({
    // the request's name is the start of the description; the whole description goes to the assistant
    mutationFn: () => api.createRequest(description.length > 80 ? `${description.slice(0, 77)}…` : description),
    onSuccess: (request) => {
      queries.invalidateQueries({ queryKey: ['requests'] })
      setOpen(false)
      setTitle('')
      navigate(`/requests/${request.id}`, { state: { first: description } })
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (description.length >= 3) create.mutate()
  }

  return (
    <Dialog.Root open={shown} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <Button variant="band" className="w-full">
          <Plus aria-hidden className="size-4" /> New data product
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-ink/40" />
        <Dialog.Content className="arrive fixed left-1/2 top-1/4 w-[min(92vw,32rem)] -translate-x-1/2 rounded-[var(--radius-card)] border border-line bg-surface p-6 text-ink shadow-xl">
          <Dialog.Title className="text-base font-semibold">New data product</Dialog.Title>
          <Dialog.Description className="mt-1 text-sm text-soft">
            Describe it in a sentence: what it measures, for which team, and why. The assistant takes it from there.
          </Dialog.Description>
          <form onSubmit={submit} className="mt-4 flex flex-col gap-3">
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Describe the data product</span>
              <textarea
                autoFocus
                rows={3}
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault()
                    if (description.length >= 3 && !create.isPending) create.mutate()
                  }
                }}
                placeholder="e.g. TRIR per site per month for the HSE analytics team, to compare sites."
                maxLength={1000}
                className="resize-none rounded-[var(--radius-control)] border border-line bg-surface px-3 py-2 outline-none focus:border-accent"
              />
            </label>
            {create.isError && (
              <p role="alert" className="text-sm text-bad">
                {(create.error as Error).message}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Dialog.Close asChild>
                <Button variant="ghost">Cancel</Button>
              </Dialog.Close>
              <Button type="submit" variant="primary" disabled={description.length < 3 || create.isPending}>
                {create.isPending ? 'Starting…' : 'Start'}
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
