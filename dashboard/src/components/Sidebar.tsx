import { useState } from 'react'
import { Link, NavLink } from 'react-router'
import { getApiKey, setApiKey } from '../api'
import { initKeycloak, keycloak } from '../keycloak'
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
  { to: '/patterns', label: 'Custom Classifier' },
]

export default function Sidebar({
  authenticated,
  email,
  isAdmin,
}: {
  authenticated: boolean
  email: string | null
  isAdmin: boolean
}) {
  const [apiKey, setApiKeyState] = useState(() => getApiKey())

  function handleApiKeyChange(e: React.ChangeEvent<HTMLInputElement>) {
    setApiKeyState(e.target.value)
    setApiKey(e.target.value)
  }

  // Admin-only per the Argus/Viewer role matrix - not fetched here, just
  // hidden when the signed-in user's token doesn't carry the admin role
  // (see keycloak.ts's hasRole). The API enforces this independently
  // (require_role("admin") on every /integrations endpoint), so this is
  // convenience, not the actual security boundary.
  const items = isAdmin
    ? [...NAV_ITEMS, { to: '/integrations', label: 'Integrations' }, { to: '/policies', label: 'Custom Policy' }]
    : NAV_ITEMS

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
        {items.map((item) => (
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

        <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border)] p-3">
          {authenticated ? (
            <>
              <span className="min-w-0 truncate text-xs text-[var(--ink-muted)]" title={email ?? undefined}>
                {email}
              </span>
              <button
                type="button"
                onClick={() => initKeycloak().then(() => keycloak.logout({ redirectUri: window.location.origin }))}
                className="shrink-0 text-xs font-medium text-[var(--accent-ink)] hover:underline"
              >
                Log out
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => initKeycloak().then(() => keycloak.login())}
              className="w-full text-xs font-medium text-[var(--accent-ink)] hover:underline"
            >
              Sign in with Keycloak
            </button>
          )}
        </div>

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
