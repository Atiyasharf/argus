import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, createFileSchedule, createSchedule, deleteSchedule, listSchedules, updateSchedule } from '../api'
import type { ScheduledScan, ScheduleScanType } from '../types'
import { usePolicyOptions } from '../hooks/usePolicyOptions'

const SCHEDULABLE_TYPES: ScheduleScanType[] = ['s3', 's3_prefix', 'db', 'db_discover', 'file', 'folder']

const TYPE_LABELS: Record<ScheduleScanType, string> = {
  db: 'Database',
  db_discover: 'Discover DB',
  s3: 'S3',
  s3_prefix: 'S3 Prefix',
  file: 'File',
  folder: 'Folder',
}

const INTERVAL_PRESETS = [
  { label: 'Every hour', minutes: 60 },
  { label: 'Every 6 hours', minutes: 360 },
  { label: 'Every day', minutes: 1440 },
  { label: 'Every week', minutes: 10080 },
  { label: 'Custom', minutes: 0 },
]

const inputClass =
  'w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-[var(--ink-muted)]">
      {label}
      {children}
      {hint && <span className="text-[11px] font-normal text-[var(--ink-faint)]">{hint}</span>}
    </label>
  )
}

function humanizeInterval(minutes: number): string {
  if (minutes % 1440 === 0) return `Every ${minutes / 1440} day${minutes === 1440 ? '' : 's'}`
  if (minutes % 60 === 0) return `Every ${minutes / 60} hour${minutes === 60 ? '' : 's'}`
  return `Every ${minutes} min`
}

function summarizeSource(s: ScheduledScan): string {
  const c = s.config
  if (s.scan_type === 's3') return `s3://${c.bucket}/${c.key}`
  if (s.scan_type === 's3_prefix') return `s3://${c.bucket}/${c.prefix ?? ''}*`
  if (s.scan_type === 'db') return String(c.table ?? '—')
  if (s.scan_type === 'db_discover') return `whole database (up to ${c.max_tables ?? '?'} tables)`
  if (s.scan_type === 'file') return s.filename ?? '—'
  if (s.scan_type === 'folder') return `folder: ${c.path || '/'} (up to ${c.max_files ?? '?'} files)`
  return '—'
}

function AddScheduleForm({ onAdded }: { onAdded: () => void }) {
  const policies = usePolicyOptions()
  const [scanType, setScanType] = useState<ScheduleScanType>('s3')
  const [policy, setPolicy] = useState<string>('default')
  const [intervalPreset, setIntervalPreset] = useState(60)
  const [customMinutes, setCustomMinutes] = useState('120')

  const [bucket, setBucket] = useState('')
  const [objectKey, setObjectKey] = useState('')
  const [prefix, setPrefix] = useState('')
  const [maxObjects, setMaxObjects] = useState('')

  const [dsn, setDsn] = useState('')
  const [table, setTable] = useState('')
  const [columns, setColumns] = useState('')
  const [limit, setLimit] = useState('')
  const [maxTables, setMaxTables] = useState('')

  const [folderPath, setFolderPath] = useState('')
  const [maxFiles, setMaxFiles] = useState('')

  const [file, setFile] = useState<File | null>(null)

  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const intervalMinutes = intervalPreset === 0 ? Number(customMinutes) || 0 : intervalPreset

  const canSubmit =
    intervalMinutes >= 5 &&
    (scanType === 's3'
      ? bucket.trim().length > 0 && objectKey.trim().length > 0
      : scanType === 's3_prefix'
        ? bucket.trim().length > 0
        : scanType === 'db'
          ? dsn.trim().length > 0 && table.trim().length > 0
          : scanType === 'db_discover'
            ? dsn.trim().length > 0
            : scanType === 'folder'
              ? true // no required field - an empty path means "the whole configured root"
              : file !== null)

  function resetFields() {
    setBucket('')
    setObjectKey('')
    setPrefix('')
    setMaxObjects('')
    setDsn('')
    setTable('')
    setColumns('')
    setLimit('')
    setMaxTables('')
    setFolderPath('')
    setMaxFiles('')
    setFile(null)
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!canSubmit || submitting) return
    setSubmitting(true)
    setFormError(null)
    try {
      if (scanType === 'file') {
        await createFileSchedule(file!, policy, intervalMinutes)
      } else {
        const parsedColumns = columns
          .split(',')
          .map((c) => c.trim())
          .filter(Boolean)
        await createSchedule({
          scanType,
          policy,
          intervalMinutes,
          bucket: bucket.trim() || undefined,
          key: objectKey.trim() || undefined,
          prefix: prefix.trim() || undefined,
          maxObjects: maxObjects.trim() ? Number(maxObjects) : undefined,
          dsn: dsn.trim() || undefined,
          table: table.trim() || undefined,
          columns: parsedColumns,
          limit: limit.trim() ? Number(limit) : undefined,
          maxTables: maxTables.trim() ? Number(maxTables) : undefined,
          path: folderPath.trim() || undefined,
          maxFiles: maxFiles.trim() ? Number(maxFiles) : undefined,
        })
      }
      resetFields()
      onAdded()
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : 'Could not create the schedule.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="flex flex-col gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center gap-4">
        <div className="flex flex-wrap rounded-lg border border-[var(--border)] p-0.5">
          {SCHEDULABLE_TYPES.map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setScanType(t)}
              className={`rounded px-3 py-1 text-sm font-medium transition-colors ${
                scanType === t ? 'bg-[var(--accent)] text-white' : 'text-[var(--ink-muted)]'
              }`}
            >
              {TYPE_LABELS[t]}
            </button>
          ))}
        </div>

        <label className="flex items-center gap-2 text-sm text-[var(--ink-muted)]">
          Policy
          <select
            value={policy}
            onChange={(e) => setPolicy(e.target.value)}
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-sm text-[var(--ink)]"
          >
            {policies.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </label>

        <label className="ml-auto flex items-center gap-2 text-sm text-[var(--ink-muted)]">
          Runs
          <select
            value={intervalPreset}
            onChange={(e) => setIntervalPreset(Number(e.target.value))}
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-sm text-[var(--ink)]"
          >
            {INTERVAL_PRESETS.map((p) => (
              <option key={p.label} value={p.minutes}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        {intervalPreset === 0 && (
          <input
            type="number"
            min={5}
            value={customMinutes}
            onChange={(e) => setCustomMinutes(e.target.value)}
            className="w-24 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-sm text-[var(--ink)]"
          />
        )}
      </div>

      {scanType === 's3' && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Bucket">
            <input value={bucket} onChange={(e) => setBucket(e.target.value)} placeholder="my-bucket" className={inputClass} />
          </Field>
          <Field label="Key">
            <input value={objectKey} onChange={(e) => setObjectKey(e.target.value)} placeholder="customers/notes.txt" className={inputClass} />
          </Field>
        </div>
      )}

      {scanType === 's3_prefix' && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Field label="Bucket">
            <input value={bucket} onChange={(e) => setBucket(e.target.value)} placeholder="my-bucket" className={inputClass} />
          </Field>
          <Field label="Prefix (optional — blank = whole bucket)">
            <input value={prefix} onChange={(e) => setPrefix(e.target.value)} placeholder="customers/" className={inputClass} />
          </Field>
          <Field label="Max objects (optional, cap 5000)">
            <input
              type="number"
              min={1}
              max={5000}
              value={maxObjects}
              onChange={(e) => setMaxObjects(e.target.value)}
              placeholder="500"
              className={inputClass}
            />
          </Field>
        </div>
      )}

      {scanType === 'db' && (
        <div className="flex flex-col gap-3">
          <p className="text-xs text-[var(--ink-faint)]">
            Unlike a one-off database scan, this connection string is <strong>encrypted and stored</strong> so
            the schedule can repeat without you resupplying it each time — the server needs
            SCHEDULE_ENCRYPTION_KEY configured for this to work.
          </p>
          <Field label="Connection string (DSN)">
            <input
              type="password"
              autoComplete="off"
              value={dsn}
              onChange={(e) => setDsn(e.target.value)}
              placeholder="postgresql://user:password@host:5432/dbname"
              className={inputClass}
            />
          </Field>
          <p className="text-xs text-[var(--ink-faint)]">
            Supports PostgreSQL, MySQL/MariaDB, SQL Server, Oracle, and MongoDB — use the matching scheme
            (<code>postgresql://</code>, <code>mysql://</code>, <code>mssql://</code>, <code>oracle://</code>,
            <code>mongodb://</code>).
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Field label="Table">
              <input value={table} onChange={(e) => setTable(e.target.value)} placeholder="customers" className={inputClass} />
            </Field>
            <Field label="Columns (optional, comma-separated)">
              <input value={columns} onChange={(e) => setColumns(e.target.value)} placeholder="notes, address" className={inputClass} />
            </Field>
            <Field label="Row limit (optional)">
              <input
                type="number"
                min={1}
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
                placeholder="1000"
                className={inputClass}
              />
            </Field>
          </div>
        </div>
      )}

      {scanType === 'db_discover' && (
        <div className="flex flex-col gap-3">
          <p className="text-xs text-[var(--ink-faint)]">
            Unlike a Database schedule, no table is needed — every table (or MongoDB collection) is
            re-discovered from the database's own catalog each time this fires, so newly added tables are
            picked up automatically. This connection string is <strong>encrypted and stored</strong> the same
            way a Database schedule's is — the server needs SCHEDULE_ENCRYPTION_KEY configured.
          </p>
          <Field label="Connection string (DSN)">
            <input
              type="password"
              autoComplete="off"
              value={dsn}
              onChange={(e) => setDsn(e.target.value)}
              placeholder="postgresql://user:password@host:5432/dbname"
              className={inputClass}
            />
          </Field>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Max tables (optional, cap 1000)">
              <input
                type="number"
                min={1}
                max={1000}
                value={maxTables}
                onChange={(e) => setMaxTables(e.target.value)}
                placeholder="100"
                className={inputClass}
              />
            </Field>
            <Field label="Row limit per table (optional)">
              <input
                type="number"
                min={1}
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
                placeholder="1000"
                className={inputClass}
              />
            </Field>
          </div>
        </div>
      )}

      {scanType === 'folder' && (
        <div className="flex flex-col gap-3">
          <p className="text-xs text-[var(--ink-faint)]">
            Scans a folder already accessible to the server (see LOCAL_SCAN_ROOT) — files added since the
            last run are picked up automatically. Disabled unless the server has that configured.
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Path (optional — blank = whole configured root)">
              <input value={folderPath} onChange={(e) => setFolderPath(e.target.value)} placeholder="customers/" className={inputClass} />
            </Field>
            <Field label="Max files (optional, cap 5000)">
              <input
                type="number"
                min={1}
                max={5000}
                value={maxFiles}
                onChange={(e) => setMaxFiles(e.target.value)}
                placeholder="500"
                className={inputClass}
              />
            </Field>
          </div>
        </div>
      )}

      {scanType === 'file' && (
        <div className="flex flex-col gap-2">
          <p className="text-xs text-[var(--ink-faint)]">
            This exact file is stored and rescanned every interval — it isn't re-fetched fresh from
            anywhere, so if the underlying file changes, delete this schedule and create a new one.
          </p>
          <input
            type="file"
            accept=".txt,.csv,.md,.tsv,.json,.xml,.yaml,.yml,.sql,.log,.rtf,.xlsx,.docx,.ods,.odt,.pdf,.png,.jpg,.jpeg,.tiff,.bmp,.eml,.mbox"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm text-[var(--ink-muted)] file:mr-3 file:rounded-lg file:border-0 file:bg-[var(--accent-soft)] file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-[var(--accent-ink)]"
          />
        </div>
      )}

      {formError && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {formError}
        </div>
      )}

      <button
        type="submit"
        disabled={!canSubmit || submitting}
        className="self-start rounded-full bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white shadow-sm transition-all hover:-translate-y-px hover:opacity-90 hover:shadow disabled:opacity-50"
      >
        {submitting ? 'Adding…' : 'Add schedule'}
      </button>
    </form>
  )
}

export default function SchedulesPage() {
  const [items, setItems] = useState<ScheduledScan[] | null>(null)
  const [listError, setListError] = useState<string | null>(null)

  function refresh() {
    listSchedules()
      .then((rows) => {
        setItems(rows)
        setListError(null)
      })
      .catch((err) => setListError(err instanceof ApiError ? err.message : 'Could not load schedules.'))
  }

  useEffect(refresh, [])

  async function handleToggle(s: ScheduledScan) {
    try {
      await updateSchedule(s.id, { enabled: !s.enabled })
      refresh()
    } catch (err) {
      setListError(err instanceof ApiError ? err.message : 'Could not update the schedule.')
    }
  }

  async function handleDelete(s: ScheduledScan) {
    if (!window.confirm(`Delete this ${TYPE_LABELS[s.scan_type]} schedule? This can't be undone.`)) return
    try {
      await deleteSchedule(s.id)
      refresh()
    } catch (err) {
      setListError(err instanceof ApiError ? err.message : 'Could not delete the schedule.')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">Scheduled scans</h1>
        <p className="mt-1 max-w-2xl text-sm text-[var(--ink-muted)]">
          Set a database table, S3 object, S3 prefix, or uploaded file to rescan on a repeating interval.
          Each firing shows up as a normal background job — check the Jobs and History pages for results.
          This is a passive scheduler only: nothing here sends alerts or notifications.
        </p>
      </div>

      <AddScheduleForm onAdded={refresh} />

      {listError && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {listError}
        </div>
      )}

      {items === null && !listError && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {items !== null && items.length === 0 && (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-[var(--border)] bg-[var(--surface)] px-6 py-10 text-center">
          <p className="text-sm font-medium text-[var(--ink)]">No scheduled scans yet</p>
          <p className="max-w-xs text-xs text-[var(--ink-faint)]">
            Add one above to start rescanning a source automatically on an interval.
          </p>
        </div>
      )}

      {items !== null && items.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[var(--border)] shadow-sm">
          <table className="w-full min-w-[880px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2.5">Type</th>
                <th className="px-3 py-2.5">Source</th>
                <th className="px-3 py-2.5">Policy</th>
                <th className="px-3 py-2.5">Interval</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Last run</th>
                <th className="px-3 py-2.5">Next run</th>
                <th className="px-3 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id} className="border-t border-[var(--border)] transition-colors hover:bg-[var(--surface-sunken)]">
                  <td className="px-3 py-2.5 font-mono text-xs">{s.scan_type}</td>
                  <td className="px-3 py-2.5 text-[var(--ink-muted)]">{summarizeSource(s)}</td>
                  <td className="px-3 py-2.5 font-mono text-xs">{s.policy}</td>
                  <td className="px-3 py-2.5 text-[var(--ink-muted)]">{humanizeInterval(s.interval_minutes)}</td>
                  <td className="px-3 py-2.5">
                    <button
                      type="button"
                      onClick={() => handleToggle(s)}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-wide uppercase transition-colors ${
                        s.enabled
                          ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)] hover:opacity-80'
                          : 'bg-[var(--surface-sunken)] text-[var(--ink-faint)] hover:opacity-80'
                      }`}
                    >
                      {s.enabled ? 'Active' : 'Paused'}
                    </button>
                  </td>
                  <td className="px-3 py-2.5 text-xs text-[var(--ink-muted)]">
                    {s.last_run_at ? (
                      <div className="flex flex-col gap-0.5">
                        <span>{new Date(s.last_run_at).toLocaleString()}</span>
                        {s.last_job_id ? (
                          <Link to={`/scans/${s.last_job_id}`} className="text-[var(--accent-ink)] hover:underline">
                            {s.last_run_status === 'error' ? 'Enqueue failed' : 'Enqueued →'}
                          </Link>
                        ) : (
                          s.last_run_error && <span className="text-[var(--tier-restricted)]">{s.last_run_error}</span>
                        )}
                      </div>
                    ) : (
                      <span className="text-[var(--ink-faint)]">Never run yet</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-xs text-[var(--ink-muted)]">
                    {s.enabled ? new Date(s.next_run_at).toLocaleString() : '—'}
                  </td>
                  <td className="px-3 py-2.5 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => handleDelete(s)}
                      className="text-xs text-[var(--tier-restricted)] hover:underline"
                    >
                      Delete
                    </button>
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
