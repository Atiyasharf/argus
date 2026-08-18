import { useState } from 'react'
import { Link, NavLink, useNavigate } from 'react-router'
import { getApiKey, logout, setApiKey } from '../api'
import type { AuthMethod } from '../types'
import ArgusLogo from './ArgusLogo'
import ThemeToggle from './ThemeToggle'
import StatusBadge from './StatusBadge'

const NAV_ITEMS: Array<{ to: string; label: string; end?: boolean }> = [
  { to: '/', label: 'Home', end: true },
  { to: '/scan', label: 'New scan' },
  { to: '/jobs', label: 'Jobs' },
  { to: '/scans', label: 'History' },
  { to: '/reports', label: 'Reports' },
  { to: '/schedules', label: 'Scheduled scans' },
  { to: '/patterns', label: 'Custom patterns' },
]

export default function Sidebar({ authMethod, email }: { authMethod: AuthMethod; email: string | null }) {
  const [apiKey, setApiKeyState] = useState(() => getApiKey())
  const navigate = useNavigate()
  const [loggingOut, setLoggingOut] = useState(false)

  function handleApiKeyChange(e: React.ChangeEvent<HTMLInputElement>) {
    setApiKeyState(e.target.value)
    setApiKey(e.target.value)
  }

  async function handleLogout() {
    setLoggingOut(true)
    try {
      await logout()
    } finally {
      navigate('/login')
    }
  }

  return (
    <aside className="flex w-60 shrink-0 flex-col gap-6 border-r border-[var(--border)] bg-[var(--surface)] px-4 py-5">
      <div className="flex items-center gap-2 px-1">
        <Link to="/" className="flex flex-1 items-center gap-2.5">
          <ArgusLogo size={30} />
          <span className="font-mono text-sm font-bold tracking-[0.16em] text-[var(--ink)]">ARGUS</span>
        </Link>
        <ThemeToggle />
      </div>

      <nav className="flex flex-col gap-0.5">
        {NAV_ITEMS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) =>
              `flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium transition-colors ${
                isActive
                  ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)]'
                  : 'text-[var(--ink-muted)] hover:bg-[var(--surface-sunken)] hover:text-[var(--ink)]'
              }`
            }
          >
            {({ isActive }) => (
              <>
                <span
                  className="h-1.5 w-1.5 shrink-0 rounded-full"
                  style={{ background: isActive ? 'var(--accent)' : 'var(--border)' }}
                />
                {item.label}
              </>
            )}
          </NavLink>
        ))}
      </nav>

      <div className="mt-auto flex flex-col gap-3">
        <StatusBadge />

        {authMethod === 'session' && (
          <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border)] p-3">
            <span className="min-w-0 truncate text-xs text-[var(--ink-muted)]" title={email ?? undefined}>
              {email}
            </span>
            <button
              type="button"
              onClick={handleLogout}
              disabled={loggingOut}
              className="shrink-0 text-xs font-medium text-[var(--accent-ink)] hover:underline disabled:opacity-50"
            >
              {loggingOut ? 'Signing out…' : 'Log out'}
            </button>
          </div>
        )}

        <div className="flex flex-col gap-1.5 rounded-lg border border-[var(--border)] p-3">
          <label htmlFor="api-key" className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
            API key
          </label>
          <input
            id="api-key"
            type="password"
            value={apiKey}
            onChange={handleApiKeyChange}
            autoComplete="off"
            placeholder="only if the server requires one"
            className="w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5 text-xs text-[var(--ink)] outline-none focus:border-[var(--accent)]"
          />
        </div>
      </div>
    </aside>
  )
}
