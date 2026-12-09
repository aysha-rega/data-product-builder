import { useQuery } from '@tanstack/react-query'
import { BookOpen, Database, Moon, Sun } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { NavLink } from 'react-router'
import { api } from '../lib/api'
import { cn } from '../lib/cn'
import { needsAttention } from '../lib/products'
import { GeaLogo } from './GeaLogo'
import { NewRequestDialog } from './NewRequestDialog'
import { RequestList } from './RequestList'
import { Button } from './ui'

function useTheme() {
  const [theme, setTheme] = useState<string | null>(() => document.documentElement.getAttribute('data-theme'))
  const toggle = () => {
    const dark = theme === 'dark' || (!theme && matchMedia('(prefers-color-scheme: dark)').matches)
    const next = dark ? 'light' : 'dark'
    document.documentElement.setAttribute('data-theme', next)
    setTheme(next)
  }
  const dark = theme === 'dark' || (!theme && matchMedia('(prefers-color-scheme: dark)').matches)
  return { dark, toggle }
}

const navLink = ({ isActive }: { isActive: boolean }) =>
  cn(
    'flex items-center gap-2.5 rounded-[var(--radius-control)] px-2.5 py-1.5 text-sm text-band-soft hover:bg-white/10 hover:text-band-ink',
    isActive && 'bg-white/15 font-medium text-band-ink',
  )

/** The page: a GEA-blue sidebar (brand, new request, library, my requests) and the working area beside it. On a
 * wide screen the whole thing is one screen high; each area scrolls on its own. */
export function AppShell({ children }: { children: ReactNode }) {
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const products = useQuery({ queryKey: ['data-products'], queryFn: api.dataProducts, staleTime: 300_000 })
  const waiting = (products.data ?? []).filter(needsAttention).length
  const { dark, toggle } = useTheme()
  const org = me.data?.org ?? 'GEA'
  useEffect(() => {
    document.title = `${org} Data Product Builder`
  }, [org])

  return (
    <div className="flex min-h-full flex-col md:grid md:h-dvh md:grid-cols-[16.5rem_minmax(0,1fr)]">
      <aside className="flex flex-col gap-5 bg-band p-4 text-band-ink md:min-h-0">
        <NavLink to="/" className="flex flex-col gap-1.5 px-1 pt-1" aria-label={`${org} Data Product Builder, home`}>
          {org === 'GEA' ? <GeaLogo className="h-7 w-auto self-start" /> : <span className="text-2xl font-semibold">{org}</span>}
          <span className="text-[13px] font-medium tracking-tight text-band-soft">Data Product Builder</span>
        </NavLink>
        <NewRequestDialog />
        <nav aria-label="Library" className="flex flex-col gap-0.5">
          <NavLink to="/data-products" className={navLink}>
            <Database aria-hidden className="size-4" /> Data products
            {waiting > 0 && (
              <span className="ml-auto rounded-full bg-band-ink px-1.5 text-xs font-semibold text-band" aria-label={`${waiting} need attention`}>
                {waiting}
              </span>
            )}
          </NavLink>
          <NavLink to="/kpi-library" className={navLink}>
            <BookOpen aria-hidden className="size-4" /> KPI library
          </NavLink>
        </nav>
        <RequestList />
        <div className="flex items-center justify-between gap-2 border-t border-white/15 pt-3 text-xs text-band-soft">
          <span className="truncate">{me.data?.email}</span>
          <Button
            variant="ghost"
            size="sm"
            onClick={toggle}
            aria-label={dark ? 'Use light mode' : 'Use dark mode'}
            className="text-band-soft hover:bg-white/10 hover:text-band-ink"
          >
            {dark ? <Sun aria-hidden className="size-4" /> : <Moon aria-hidden className="size-4" />}
          </Button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-4 md:min-h-0 md:overflow-y-auto md:p-6">{children}</main>
    </div>
  )
}
