import * as Dialog from '@radix-ui/react-dialog'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Folder, FolderInput, FolderPlus, MoreHorizontal, Pencil, Trash2 } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { NavLink, useMatch, useNavigate } from 'react-router'
import { api, type Folder as FolderRow, type RequestRow } from '../lib/api'
import { cn } from '../lib/cn'
import { viewOf } from '../lib/steps'
import { Button } from './ui'

const menu = 'arrive z-50 min-w-48 rounded-[var(--radius-control)] border border-line bg-surface p-1 text-sm text-ink shadow-lg'
const item =
  'flex cursor-pointer select-none items-center gap-2 rounded px-2 py-1.5 outline-none data-[highlighted]:bg-tint data-[disabled]:opacity-50'

/** A small dialog asking for one thing: a folder's name, or a yes to deleting. */
function Ask({ open, onOpenChange, title, children }: { open: boolean; onOpenChange: (o: boolean) => void; title: string; children: ReactNode }) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-ink/40" />
        <Dialog.Content className="arrive fixed left-1/2 top-1/3 w-[min(92vw,26rem)] -translate-x-1/2 rounded-[var(--radius-card)] border border-line bg-surface p-6 text-ink shadow-xl">
          <Dialog.Title className="text-base font-semibold">{title}</Dialog.Title>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function NameForm({ initial = '', action, onDone }: { initial?: string; action: string; onDone: (name: string) => void }) {
  const [name, setName] = useState(initial)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (name.trim()) onDone(name.trim())
  }
  return (
    <form onSubmit={submit} className="mt-4 flex flex-col gap-3">
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium">Folder name</span>
        <input
          autoFocus
          value={name}
          maxLength={80}
          onChange={(e) => setName(e.target.value)}
          className="h-9 rounded-[var(--radius-control)] border border-line bg-surface px-3 outline-none focus:border-accent"
        />
      </label>
      <div className="flex justify-end gap-2">
        <Dialog.Close asChild>
          <Button variant="ghost">Cancel</Button>
        </Dialog.Close>
        <Button type="submit" variant="primary" disabled={!name.trim()}>
          {action}
        </Button>
      </div>
    </form>
  )
}

/** One request in the sidebar, with its menu: move to a folder, or delete it from the list. */
function RequestItem({ request, folders }: { request: RequestRow; folders: FolderRow[] }) {
  const queries = useQueryClient()
  const navigate = useNavigate()
  const here = useMatch(`/requests/${request.id}`)
  const [deleting, setDeleting] = useState(false)
  const refresh = () => queries.invalidateQueries({ queryKey: ['requests'] })
  const move = useMutation({ mutationFn: (folder: string | null) => api.fileRequest(request.id, folder), onSuccess: refresh })
  const remove = useMutation({
    mutationFn: () => api.deleteRequest(request.id),
    onSuccess: () => {
      setDeleting(false)
      refresh()
      if (here) navigate('/')
    },
  })
  const finished = ['DECLINED', 'HANDED_OFF', 'ABANDONED', 'PR_CLOSED', 'PROD_DEPLOYED', 'MERGED', 'PR_OPEN'].includes(request.state)
  return (
    <div className="group relative">
      <NavLink
        to={`/requests/${request.id}`}
        className={({ isActive }) =>
          cn('flex flex-col rounded-[var(--radius-control)] py-2 pl-2.5 pr-8 hover:bg-white/10', isActive && 'bg-white/15')
        }
      >
        <span className="truncate text-sm font-medium">{request.title}</span>
        <span className="text-xs text-band-soft">{viewOf(request.state).label}</span>
      </NavLink>
      <Menu.Root>
        <Menu.Trigger
          aria-label={`Options for ${request.title}`}
          className="absolute right-1 top-2 rounded p-1 text-band-soft opacity-0 hover:bg-white/15 hover:text-band-ink focus-visible:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100"
        >
          <MoreHorizontal aria-hidden className="size-4" />
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content align="start" sideOffset={4} className={menu}>
            <Menu.Sub>
              <Menu.SubTrigger className={item}>
                <FolderInput aria-hidden className="size-4 text-soft" /> Move to folder
                <ChevronRight aria-hidden className="ml-auto size-4 text-soft" />
              </Menu.SubTrigger>
              <Menu.Portal>
                <Menu.SubContent className={menu} sideOffset={6}>
                  {folders.length === 0 && <Menu.Item disabled className={item}>No folders yet</Menu.Item>}
                  {folders.map((folder) => (
                    <Menu.Item key={folder.id} className={item} disabled={request.folder_id === folder.id} onSelect={() => move.mutate(folder.id)}>
                      <Folder aria-hidden className="size-4 text-soft" /> {folder.name}
                    </Menu.Item>
                  ))}
                  {request.folder_id && (
                    <>
                      <Menu.Separator className="my-1 h-px bg-line" />
                      <Menu.Item className={item} onSelect={() => move.mutate(null)}>
                        Take out of the folder
                      </Menu.Item>
                    </>
                  )}
                </Menu.SubContent>
              </Menu.Portal>
            </Menu.Sub>
            <Menu.Separator className="my-1 h-px bg-line" />
            <Menu.Item className={cn(item, 'text-bad')} onSelect={() => setDeleting(true)}>
              <Trash2 aria-hidden className="size-4" /> Delete
            </Menu.Item>
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>
      <Ask open={deleting} onOpenChange={setDeleting} title="Delete this request?">
        <p className="mt-1 text-sm text-soft">
          {finished
            ? 'It is removed from your list. Its history is kept for the audit trail.'
            : 'It is still in progress, so it will be closed first. It is removed from your list; its history is kept for the audit trail.'}
        </p>
        {remove.isError && (
          <p role="alert" className="mt-2 text-sm text-bad">
            {(remove.error as Error).message}
          </p>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <Dialog.Close asChild>
            <Button variant="ghost">Cancel</Button>
          </Dialog.Close>
          <Button variant="primary" className="bg-bad hover:bg-bad/90" disabled={remove.isPending} onClick={() => remove.mutate()}>
            Delete
          </Button>
        </div>
      </Ask>
    </div>
  )
}

/** A folder: its name (with rename and delete), and its requests, folded open or shut. */
function FolderGroup({ folder, requests, folders }: { folder: FolderRow; requests: RequestRow[]; folders: FolderRow[] }) {
  const queries = useQueryClient()
  const [open, setOpen] = useState(true)
  const [renaming, setRenaming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const refresh = () => {
    queries.invalidateQueries({ queryKey: ['folders'] })
    queries.invalidateQueries({ queryKey: ['requests'] })
  }
  const rename = useMutation({ mutationFn: (name: string) => api.renameFolder(folder.id, name), onSuccess: () => { setRenaming(false); refresh() } })
  const remove = useMutation({ mutationFn: () => api.deleteFolder(folder.id), onSuccess: () => { setDeleting(false); refresh() } })
  return (
    <div className="flex flex-col">
      <div className="group relative flex items-center">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="flex w-full items-center gap-1.5 rounded-[var(--radius-control)] py-1.5 pl-1.5 pr-8 text-sm font-medium hover:bg-white/10"
        >
          <ChevronRight aria-hidden className={cn('size-4 text-band-soft transition-transform', open && 'rotate-90')} />
          <Folder aria-hidden className="size-4 text-band-soft" />
          <span className="truncate">{folder.name}</span>
          <span className="ml-auto text-xs text-band-soft">{requests.length}</span>
        </button>
        <Menu.Root>
          <Menu.Trigger
            aria-label={`Options for folder ${folder.name}`}
            className="absolute right-1 rounded p-1 text-band-soft opacity-0 hover:bg-white/15 hover:text-band-ink focus-visible:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100"
          >
            <MoreHorizontal aria-hidden className="size-4" />
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Content align="start" sideOffset={4} className={menu}>
              <Menu.Item className={item} onSelect={() => setRenaming(true)}>
                <Pencil aria-hidden className="size-4 text-soft" /> Rename
              </Menu.Item>
              <Menu.Item className={cn(item, 'text-bad')} onSelect={() => setDeleting(true)}>
                <Trash2 aria-hidden className="size-4" /> Delete folder
              </Menu.Item>
            </Menu.Content>
          </Menu.Portal>
        </Menu.Root>
      </div>
      {open && (
        <div className="ml-3 flex flex-col gap-0.5 border-l border-white/15 pl-1.5">
          {requests.length === 0 && <p className="px-2.5 py-1 text-xs text-band-soft">Empty. Use a request's ⋯ menu to move it here.</p>}
          {requests.map((request) => (
            <RequestItem key={request.id} request={request} folders={folders} />
          ))}
        </div>
      )}
      <Ask open={renaming} onOpenChange={setRenaming} title="Rename folder">
        <NameForm initial={folder.name} action="Rename" onDone={(name) => rename.mutate(name)} />
      </Ask>
      <Ask open={deleting} onOpenChange={setDeleting} title={`Delete the folder “${folder.name}”?`}>
        <p className="mt-1 text-sm text-soft">Its requests are kept; they move out of the folder.</p>
        <div className="mt-4 flex justify-end gap-2">
          <Dialog.Close asChild>
            <Button variant="ghost">Cancel</Button>
          </Dialog.Close>
          <Button variant="primary" className="bg-bad hover:bg-bad/90" disabled={remove.isPending} onClick={() => remove.mutate()}>
            Delete folder
          </Button>
        </div>
      </Ask>
    </div>
  )
}

/** "My requests" in the sidebar: folders first, then the requests in no folder. */
export function RequestList() {
  const queries = useQueryClient()
  const requests = useQuery({ queryKey: ['requests'], queryFn: api.requests })
  const folders = useQuery({ queryKey: ['folders'], queryFn: api.folders })
  const [creating, setCreating] = useState(false)
  const create = useMutation({
    mutationFn: api.createFolder,
    onSuccess: () => {
      setCreating(false)
      queries.invalidateQueries({ queryKey: ['folders'] })
    },
  })
  const all = requests.data ?? []
  const list = folders.data ?? []
  const loose = all.filter((r) => !r.folder_id || !list.some((f) => f.id === r.folder_id))
  return (
    <nav aria-label="My requests" className="flex min-h-0 flex-1 flex-col gap-1">
      <div className="flex items-center justify-between px-2.5">
        <h2 className="text-xs font-medium text-band-soft">My requests</h2>
        <button
          type="button"
          onClick={() => setCreating(true)}
          aria-label="New folder"
          title="New folder"
          className="rounded p-1 text-band-soft hover:bg-white/15 hover:text-band-ink"
        >
          <FolderPlus aria-hidden className="size-4" />
        </button>
      </div>
      <div className="-mx-1 flex min-h-0 flex-col gap-0.5 overflow-y-auto px-1">
        {requests.isLoading && <p className="px-2.5 text-sm text-band-soft">Loading…</p>}
        {list.map((folder) => (
          <FolderGroup key={folder.id} folder={folder} folders={list} requests={all.filter((r) => r.folder_id === folder.id)} />
        ))}
        {requests.data && all.length === 0 && list.length === 0 && <p className="px-2.5 text-sm text-band-soft">None yet.</p>}
        {loose.map((request) => (
          <RequestItem key={request.id} request={request} folders={list} />
        ))}
      </div>
      <Ask open={creating} onOpenChange={setCreating} title="New folder">
        <NameForm action="Create folder" onDone={(name) => create.mutate(name)} />
      </Ask>
    </nav>
  )
}
