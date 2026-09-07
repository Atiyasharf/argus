import { useEffect, useState } from 'react'
import { ApiError, listAuditLog } from '../api'
import type { AuditLogEntry } from '../types'

function formatDetails(details: Record<string, unknown>): string {
  const entries = Object.entries(details)
  if (entries.length === 0) return '—'
  return entries.map(([key, value]) => `${key}: ${String(value)}`).join(', ')
}

// Plain list, same treatment as FalsePositivesPage/AlertsPage - no charts,
// no filtering. Just who did what admin-level action, when, and to what.
export default function AuditLogPage() {
  const [rows, setRows] = useState<AuditLogEntry[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    listAuditLog(100)
      .then((data) => {
        if (!cancelled) setRows(data)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load the audit log.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">Audit log</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">
          Who created, changed, or deleted a custom pattern, custom policy, or integration, and who
          downloaded or restored a backup. Admin-only.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && rows === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {rows !== null && rows.length === 0 && <p className="text-sm text-[var(--ink-faint)]">No admin actions recorded yet.</p>}

      {rows !== null && rows.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[var(--border)]">
          <table className="w-full min-w-[720px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2">When</th>
                <th className="px-3 py-2">Action</th>
                <th className="px-3 py-2">Resource</th>
                <th className="px-3 py-2">Actor</th>
                <th className="px-3 py-2">Details</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t border-[var(--border)] hover:bg-[var(--surface-sunken)]">
                  <td className="px-3 py-2 whitespace-nowrap">{new Date(row.created_at).toLocaleString()}</td>
                  <td className="px-3 py-2 font-mono text-xs font-semibold">{row.action}</td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">
                    {row.resource_type}
                    {row.resource_id && (
                      <span className="ml-1 font-mono text-xs text-[var(--ink-faint)]" title={row.resource_id}>
                        {row.resource_id.slice(0, 8)}…
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{row.actor ?? '—'}</td>
                  <td className="px-3 py-2 text-xs text-[var(--ink-faint)]">{formatDetails(row.details)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
