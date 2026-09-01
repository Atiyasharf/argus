import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, listScans } from '../api'
import type { ScanHistorySummary, ScanType, Sensitivity } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import SensitivityMix from '../components/SensitivityMix'
import ExportButtons from '../components/ExportButtons'
import RowExportButtons from '../components/RowExportButtons'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']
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

export default function ReportsPage() {
  const [scanType, setScanType] = useState<ScanType | 'all'>('all')
  const [scans, setScans] = useState<ScanHistorySummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    listScans({ limit: 200, scanType })
      .then((rows) => {
        if (!cancelled) setScans(rows)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load report data.')
      })
    return () => {
      cancelled = true
    }
  }, [scanType])

  const total = scans?.length ?? 0
  const tierCounts = TIERS.reduce(
    (acc, tier) => {
      acc[tier] = scans?.filter((s) => s.classification === tier).length ?? 0
      return acc
    },
    {} as Record<Sensitivity, number>,
  )

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-[var(--ink)]">Reports</h1>
          <p className="mt-1 text-sm text-[var(--ink-muted)]">
            Summary and detailed export of recorded scans, up to the most recent 200.
          </p>
        </div>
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
          <ExportButtons scans={scans ?? []} filenamePrefix={`argus-report-${scanType}`} />
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && scans === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {scans !== null && total === 0 && !error && (
        <p className="text-sm text-[var(--ink-faint)]">No scans to report on yet.</p>
      )}

      {scans !== null && total > 0 && (
        <>
          <SensitivityMix total={total} tierCounts={tierCounts} />

          <div className="overflow-x-auto rounded-xl border border-[var(--border)] shadow-sm">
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
                  <th className="px-3 py-2">Report</th>
                </tr>
              </thead>
              <tbody>
                {scans.map((row) => (
                  <tr key={row.id} className="border-t border-[var(--border)]">
                    <td className="px-3 py-2">{new Date(row.created_at).toLocaleString()}</td>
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
                    <td className="px-3 py-2">
                      <RowExportButtons scan={row} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
