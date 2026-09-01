import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, listScans } from '../api'
import type { ScanHistorySummary, ScanType } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import ExportButtons from '../components/ExportButtons'
import RowExportButtons from '../components/RowExportButtons'

const SCAN_TYPES: Array<ScanType | 'all'> = [
  'all',
  'text',
  'file',
  'db',
  'db_discover',
  's3',
  's3_prefix',
  'folder',
  'folder_upload',
  'archive',
]

function summarizeSource(row: ScanHistorySummary): string {
  const s = row.source
  if (typeof s.filename === 'string') return s.filename
  if (typeof s.bucket === 'string' && typeof s.key === 'string') return `s3://${s.bucket}/${s.key}`
  if (typeof s.bucket === 'string' && typeof s.prefix === 'string') return `s3://${s.bucket}/${s.prefix}*`
  if (Array.isArray(s.scanned_tables)) return `${s.scanned_tables.length} table(s)`
  if (Array.isArray(s.scanned_paths)) return `${s.scanned_paths.length} file(s)`
  if (typeof s.table === 'string') return s.table
  return '—'
}

export default function HistoryListPage() {
  const [scanType, setScanType] = useState<ScanType | 'all'>('all')
  const [scans, setScans] = useState<ScanHistorySummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    listScans({ limit: 100, scanType })
      .then((rows) => {
        if (!cancelled) setScans(rows)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load scan history.')
      })
    return () => {
      cancelled = true
    }
  }, [scanType])

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold text-[var(--ink)]">History</h1>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-[var(--ink-muted)]">
            Type
            <select
              value={scanType}
              onChange={(e) => setScanType(e.target.value as ScanType | 'all')}
              className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-sm text-[var(--ink)]"
            >
              {SCAN_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>
          <ExportButtons scans={scans ?? []} filenamePrefix={`argus-history-${scanType}`} />
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && scans === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {scans !== null && scans.length === 0 && (
        <p className="text-sm text-[var(--ink-faint)]">No scans recorded yet.</p>
      )}

      {scans !== null && scans.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[var(--border)]">
          <table className="w-full min-w-[720px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2">When</th>
                <th className="px-3 py-2">Scan ID</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Mode</th>
                <th className="px-3 py-2">Source</th>
                <th className="px-3 py-2">Policy</th>
                <th className="px-3 py-2">Matches</th>
                <th className="px-3 py-2">Classification</th>
                <th className="px-3 py-2">Triggered by</th>
                <th className="px-3 py-2">Report</th>
              </tr>
            </thead>
            <tbody>
              {scans.map((row) => (
                <tr key={row.id} className="border-t border-[var(--border)] hover:bg-[var(--surface-sunken)]">
                  <td className="px-3 py-2">
                    <Link to={`/scans/${row.id}`} className="text-[var(--accent-ink)] hover:underline">
                      {new Date(row.created_at).toLocaleString()}
                    </Link>
                  </td>
                  <td className="px-3 py-2">
                    <Link
                      to={`/scans/${row.id}`}
                      title={row.id}
                      className="font-mono text-xs text-[var(--accent-ink)] hover:underline"
                    >
                      {row.id.slice(0, 8)}…
                    </Link>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{row.scan_type}</td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{row.mode}</td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{summarizeSource(row)}</td>
                  <td className="px-3 py-2 font-mono text-xs">{row.policy}</td>
                  <td className="px-3 py-2 tabular-nums">{row.match_count}</td>
                  <td className="px-3 py-2">
                    <SensitivityBadge tier={row.classification} />
                  </td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{row.triggered_by ?? '—'}</td>
                  <td className="px-3 py-2">
                    <RowExportButtons scan={row} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
