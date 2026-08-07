import { NavLink } from 'react-router'

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
    isActive
      ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)]'
      : 'text-[var(--ink-muted)] hover:bg-[var(--surface-sunken)] hover:text-[var(--ink)]'
  }`

export default function NavBar() {
  return (
    <header className="border-b border-[var(--border)] bg-[var(--surface)]">
      <div className="mx-auto flex max-w-5xl items-center gap-6 px-6 py-3">
        <span className="font-mono text-sm font-bold tracking-wide text-[var(--accent-ink)]">
          ARGUS
        </span>
        <nav className="flex gap-1">
          <NavLink to="/" end className={linkClass}>
            New scan
          </NavLink>
          <NavLink to="/jobs" className={linkClass}>
            Jobs
          </NavLink>
          <NavLink to="/scans" className={linkClass}>
            History
          </NavLink>
        </nav>
      </div>
    </header>
  )
}
