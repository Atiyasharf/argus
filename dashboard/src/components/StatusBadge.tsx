import { useEffect, useState } from 'react'
import { checkHealth } from '../api'

const POLL_INTERVAL_MS = 30_000

type Status = 'checking' | 'up' | 'down'

export default function StatusBadge() {
  const [status, setStatus] = useState<Status>('checking')

  useEffect(() => {
    let cancelled = false

    async function poll() {
      const ok = await checkHealth()
      if (!cancelled) setStatus(ok ? 'up' : 'down')
    }

    poll()
    const timer = window.setInterval(poll, POLL_INTERVAL_MS)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [])

  const dotColor = status === 'up' ? 'var(--accent)' : status === 'down' ? 'var(--tier-restricted)' : 'var(--ink-faint)'
  const label = status === 'up' ? 'API reachable' : status === 'down' ? 'API unreachable' : 'Checking…'

  return (
    <div className="flex items-center gap-2 rounded-lg border border-[var(--border)] px-3 py-2 text-xs text-[var(--ink-muted)]">
      <span
        className={`h-1.5 w-1.5 shrink-0 rounded-full ${status === 'up' ? 'animate-pulse' : ''}`}
        style={{ background: dotColor }}
      />
      {label}
    </div>
  )
}
