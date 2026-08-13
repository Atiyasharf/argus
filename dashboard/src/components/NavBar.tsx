import { useState } from 'react'
import { Link, NavLink } from 'react-router'
import { getApiKey, setApiKey } from '../api'

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
    isActive
      ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)]'
      : 'text-[var(--ink-muted)] hover:bg-[var(--surface-sunken)] hover:text-[var(--ink)]'
  }`

export default function NavBar() {
  const [apiKey, setApiKeyState] = useState(() => getApiKey())

  function handleApiKeyChange(e: React.ChangeEvent<HTMLInputElement>) {
    setApiKeyState(e.target.value)
    setApiKey(e.target.value)
  }

  return (
    <header className="border-b border-[var(--border)] bg-[var(--surface)]">
      <div className="mx-auto flex max-w-5xl items-center gap-6 px-6 py-3">
        <Link to="/" className="font-mono text-sm font-bold tracking-wide text-[var(--accent-ink)]">
          ARGUS
        </Link>
        <nav className="flex gap-1">
          <NavLink to="/" end className={linkClass}>
            Home
          </NavLink>
          <NavLink to="/scan" className={linkClass}>
            New scan
          </NavLink>
          <NavLink to="/jobs" className={linkClass}>
            Jobs
          </NavLink>
          <NavLink to="/scans" className={linkClass}>
            History
          </NavLink>
          <NavLink to="/patterns" className={linkClass}>
            Custom patterns
          </NavLink>
        </nav>
        <label className="ml-auto flex items-center gap-1.5 text-xs text-[var(--ink-faint)]">
          API key
          <input
            type="password"
            value={apiKey}
            onChange={handleApiKeyChange}
            autoComplete="off"
            placeholder="only needed if the server requires one"
            className="w-56 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-xs text-[var(--ink)] outline-none focus:border-[var(--accent)]"
          />
        </label>
      </div>
    </header>
  )
}
