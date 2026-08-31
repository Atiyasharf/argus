import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, getDataMap } from '../api'
import type { DataMapEntry, Sensitivity } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import SensitivityMix from '../components/SensitivityMix'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

type KindFilter = DataMapEntry['source_kind'] | 'all'

const KIND_FILTERS: KindFilter[] = ['all', 'db_table', 's3_object', 'file', 'folder_file']

const KIND_LABELS: Record<DataMapEntry['source_kind'], string> = {
  db_table: 'Table',
  s3_object: 'S3 Object',
  file: 'File',
  folder_file: 'Folder File',
}

export default function DataMapPage() {
  const [kind, setKind] = useState<KindFilter>('all')
  const [entries, setEntries] = useState<DataMapEntry[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    getDataMap(500)
      .then((rows) => {
        if (!cancelled) setEntries(rows)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load the data map.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  const filtered = entries?.filter((e) => kind === 'all' || e.source_kind === kind) ?? null
  const total = filtered?.length ?? 0
  const tierCounts = TIERS.reduce(
    (acc, tier) => {
      acc[tier] = filtered?.filter((e) => e.classification === tier).length ?? 0
      return acc
    },
    {} as Record<Sensitivity, number>,
  )

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-[var(--ink)]">Data map</h1>
          <p className="mt-1 max-w-2xl text-sm text-[var(--ink-muted)]">
            Every distinct file, database table, or S3 object that a scan has ever found sensitive data
            in — one row per source, not per scan, showing the highest tier ever seen. Sources with
            nothing above <code>public</code> aren't shown; this is a map of where sensitive data lives,
            not a full inventory of everything scanned.
          </p>
        </div>
        <label className="flex items-center gap-2 text-sm text-[var(--ink-muted)]">
          Kind
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as KindFilter)}
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-sm text-[var(--ink)]"
          >
            {KIND_FILTERS.map((k) => (
              <option key={k} value={k}>
                {k === 'all' ? 'all' : KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && entries === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {filtered !== null && total === 0 && !error && (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-[var(--border)] bg-[var(--surface)] px-6 py-10 text-center">
          <p className="text-sm font-medium text-[var(--ink)]">Nothing to show yet</p>
          <p className="max-w-xs text-xs text-[var(--ink-faint)]">
            Once a scan finds sensitive data somewhere, that source shows up here.
          </p>
        </div>
      )}

      {filtered !== null && total > 0 && (
        <>
          <SensitivityMix total={total} tierCounts={tierCounts} />

          <div className="overflow-x-auto rounded-xl border border-[var(--border)] shadow-sm">
            <table className="w-full min-w-[720px] border-collapse text-sm">
              <thead>
                <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                  <th className="px-3 py-2">Kind</th>
                  <th className="px-3 py-2">Source</th>
                  <th className="px-3 py-2">Classification</th>
                  <th className="px-3 py-2">Scanned</th>
                  <th className="px-3 py-2">Last scanned</th>
                  <th className="px-3 py-2">Latest scan</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((e) => (
                  <tr key={`${e.source_kind}:${e.source_key}`} className="border-t border-[var(--border)]">
                    <td className="px-3 py-2 text-[var(--ink-muted)]">{KIND_LABELS[e.source_kind]}</td>
                    <td className="max-w-[320px] truncate px-3 py-2 font-mono text-xs" title={e.source_key}>
                      {e.source_key}
                    </td>
                    <td className="px-3 py-2">
                      <SensitivityBadge tier={e.classification} />
                    </td>
                    <td className="px-3 py-2 tabular-nums text-[var(--ink-muted)]">
                      {e.scan_count} time{e.scan_count === 1 ? '' : 's'}
                    </td>
                    <td className="px-3 py-2 text-[var(--ink-muted)]">{new Date(e.last_scanned_at).toLocaleString()}</td>
                    <td className="px-3 py-2">
                      <Link to={`/scans/${e.latest_scan_id}`} className="text-[var(--accent-ink)] hover:underline">
                        View →
                      </Link>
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
