import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, listFalsePositives } from '../api'
import type { FalsePositive } from '../types'
import ConfidenceBadge from '../components/ConfidenceBadge'

// Plain list, on purpose - no charts, no per-detector rollups, no
// auto-suppression. Just what's been flagged, who flagged it, and a link
// back to the scan it came from - see the plan this page shipped under.
export default function FalsePositivesPage() {
  const [rows, setRows] = useState<FalsePositive[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    listFalsePositives(100)
      .then((data) => {
        if (!cancelled) setRows(data)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load flagged false positives.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">False positives</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">
          Matches reviewed and flagged as not actually sensitive. The matched value itself is never
          recorded here, same as scan history.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && rows === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {rows !== null && rows.length === 0 && (
        <p className="text-sm text-[var(--ink-faint)]">No matches have been flagged as false positives yet.</p>
      )}

      {rows !== null && rows.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[var(--border)]">
          <table className="w-full min-w-[640px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2">When</th>
                <th className="px-3 py-2">Detector</th>
                <th className="px-3 py-2">Confidence</th>
                <th className="px-3 py-2">Scan</th>
                <th className="px-3 py-2">Flagged by</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t border-[var(--border)] hover:bg-[var(--surface-sunken)]">
                  <td className="px-3 py-2">{new Date(row.created_at).toLocaleString()}</td>
                  <td className="px-3 py-2 font-semibold">{row.detector_type}</td>
                  <td className="px-3 py-2">
                    <ConfidenceBadge level={row.confidence} />
                  </td>
                  <td className="px-3 py-2">
                    <Link
                      to={`/scans/${row.scan_id}`}
                      title={row.scan_id}
                      className="font-mono text-xs text-[var(--accent-ink)] hover:underline"
                    >
                      {row.scan_id.slice(0, 8)}…
                    </Link>
                  </td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{row.flagged_by ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
