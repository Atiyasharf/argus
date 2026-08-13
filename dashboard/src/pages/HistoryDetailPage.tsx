import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError, deleteScan, getScan } from '../api'
import type { ScanHistoryDetail } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import MatchesTable from '../components/MatchesTable'

export default function HistoryDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [scan, setScan] = useState<ScanHistoryDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)

  useEffect(() => {
    if (!id) return
    let cancelled = false
    setScan(null)
    setError(null)
    getScan(id)
      .then((row) => {
        if (!cancelled) setScan(row)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load this scan.')
      })
    return () => {
      cancelled = true
    }
  }, [id])

  async function handleDelete() {
    if (!id) return
    if (!window.confirm('Delete this scan record? This cannot be undone.')) return
    setDeleting(true)
    setError(null)
    try {
      await deleteScan(id)
      navigate('/scans')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not delete this scan.')
      setDeleting(false)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <Link to="/scans" className="text-sm text-[var(--accent-ink)] hover:underline">
          ← Back to history
        </Link>
        {scan && (
          <button
            type="button"
            onClick={handleDelete}
            disabled={deleting}
            className="rounded-full border border-[var(--tier-restricted)] px-3 py-1.5 text-sm text-[var(--tier-restricted)] hover:bg-[var(--tier-restricted-soft)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {deleting ? 'Deleting…' : 'Delete scan'}
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && !scan && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {scan && (
        <div className="flex flex-col gap-5">
          <div className="flex flex-wrap items-center gap-3">
            <SensitivityBadge tier={scan.classification} />
            <span className="font-mono text-xs text-[var(--ink-faint)]">{scan.id}</span>
            <span className="text-sm text-[var(--ink-muted)]">
              {scan.scan_type} · {scan.mode} · policy <code>{scan.policy}</code>
            </span>
            <span className="ml-auto text-sm text-[var(--ink-faint)]">
              {new Date(scan.created_at).toLocaleString()}
            </span>
          </div>

          {Object.keys(scan.source).length > 0 && (
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
              <p className="mb-2 text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                Source
              </p>
              <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
                {Object.entries(scan.source).map(([key, value]) => (
                  <div key={key} className="contents">
                    <dt className="text-[var(--ink-muted)]">{key}</dt>
                    <dd className="font-mono text-xs break-all">
                      {Array.isArray(value) ? JSON.stringify(value) : String(value)}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          )}

          <div>
            <p className="mb-2 text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
              Matches ({scan.match_count})
            </p>
            <MatchesTable matches={scan.matches} />
          </div>
        </div>
      )}
    </div>
  )
}
