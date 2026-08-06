import { useState } from 'react'
import { Link } from 'react-router'
import { ApiError, submitDbScan, submitFileScan, submitS3Scan, submitTextScan } from '../api'
import { POLICIES, type PolicyName, type ScanResult } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import MatchesTable from '../components/MatchesTable'

type Mode = 'text' | 'file' | 'db' | 's3'

const MODES: Mode[] = ['text', 'file', 'db', 's3']

const MODE_LABELS: Record<Mode, string> = {
  text: 'Text',
  file: 'File',
  db: 'Database',
  s3: 'S3',
}

function describeSource(result: ScanResult): string | null {
  if (result.filename) return result.filename
  if (result.table) {
    return `table: ${result.table}${result.rows_scanned !== undefined ? ` (${result.rows_scanned} rows scanned)` : ''}`
  }
  if (result.bucket && result.key) return `s3://${result.bucket}/${result.key}`
  return null
}

export default function NewScanPage() {
  const [mode, setMode] = useState<Mode>('text')
  const [policy, setPolicy] = useState<PolicyName>('default')

  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)

  const [dsn, setDsn] = useState('')
  const [table, setTable] = useState('')
  const [columns, setColumns] = useState('')
  const [limit, setLimit] = useState('')

  const [bucket, setBucket] = useState('')
  const [objectKey, setObjectKey] = useState('')

  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ScanResult | null>(null)

  const canSubmit =
    mode === 'text'
      ? text.trim().length > 0
      : mode === 'file'
        ? file !== null
        : mode === 'db'
          ? dsn.trim().length > 0 && table.trim().length > 0
          : bucket.trim().length > 0 && objectKey.trim().length > 0

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!canSubmit || submitting) return
    setSubmitting(true)
    setError(null)
    setResult(null)
    try {
      let scan: ScanResult
      if (mode === 'text') {
        scan = await submitTextScan(text, policy)
      } else if (mode === 'file') {
        scan = await submitFileScan(file!, policy)
      } else if (mode === 'db') {
        const parsedColumns = columns
          .split(',')
          .map((c) => c.trim())
          .filter(Boolean)
        const parsedLimit = limit.trim() ? Number(limit) : undefined
        scan = await submitDbScan({ dsn, table, columns: parsedColumns, limit: parsedLimit }, policy)
      } else {
        scan = await submitS3Scan(bucket, objectKey, policy)
      }
      setResult(scan)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong submitting the scan.')
    } finally {
      setSubmitting(false)
    }
  }

  const sourceSummary = result ? describeSource(result) : null

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">New scan</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">
          Scan text, a file, a database table, or a single S3 object. Whole-bucket/prefix S3 scanning and
          async job submission aren't in the UI yet — see <code>docs/architecture.md</code>.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        <div className="flex flex-wrap items-center gap-4">
          <div className="flex flex-wrap rounded-md border border-[var(--border)] p-0.5">
            {MODES.map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`rounded px-3 py-1 text-sm font-medium transition-colors ${
                  mode === m ? 'bg-[var(--accent)] text-white' : 'text-[var(--ink-muted)]'
                }`}
              >
                {MODE_LABELS[m]}
              </button>
            ))}
          </div>

          <label className="ml-auto flex items-center gap-2 text-sm text-[var(--ink-muted)]">
            Policy
            <select
              value={policy}
              onChange={(e) => setPolicy(e.target.value as PolicyName)}
              className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-sm text-[var(--ink)]"
            >
              {POLICIES.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
        </div>

        {mode === 'text' && (
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste text to scan…"
            rows={8}
            className="w-full resize-y rounded-md border border-[var(--border)] bg-[var(--surface)] p-3 font-mono text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]"
          />
        )}

        {mode === 'file' && (
          <input
            type="file"
            accept=".txt,.csv"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm text-[var(--ink-muted)] file:mr-3 file:rounded-md file:border-0 file:bg-[var(--accent-soft)] file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-[var(--accent-ink)]"
          />
        )}

        {mode === 'db' && (
          <div className="flex flex-col gap-3">
            <p className="text-xs text-[var(--ink-faint)]">
              The connection string is sent directly to the API for this one scan — never saved, never
              included in scan history. It isn't stored anywhere in the browser either.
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
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Field label="Table">
                <input
                  value={table}
                  onChange={(e) => setTable(e.target.value)}
                  placeholder="customers"
                  className={inputClass}
                />
              </Field>
              <Field label="Columns (optional, comma-separated)">
                <input
                  value={columns}
                  onChange={(e) => setColumns(e.target.value)}
                  placeholder="notes, address"
                  className={inputClass}
                />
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

        {mode === 's3' && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Bucket">
              <input
                value={bucket}
                onChange={(e) => setBucket(e.target.value)}
                placeholder="my-bucket"
                className={inputClass}
              />
            </Field>
            <Field label="Key">
              <input
                value={objectKey}
                onChange={(e) => setObjectKey(e.target.value)}
                placeholder="customers/notes.txt"
                className={inputClass}
              />
            </Field>
          </div>
        )}

        <button
          type="submit"
          disabled={!canSubmit || submitting}
          className="self-start rounded-md bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white transition-opacity disabled:opacity-50"
        >
          {submitting ? 'Scanning…' : 'Scan'}
        </button>
      </form>

      {error && (
        <div className="rounded-md border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {result && (
        <div className="flex flex-col gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
          <div className="flex flex-wrap items-center gap-3">
            <SensitivityBadge tier={result.classification} />
            <span className="text-sm text-[var(--ink-muted)]">
              {result.matches.length} match{result.matches.length === 1 ? '' : 'es'} · policy{' '}
              <code>{result.policy}</code>
              {sourceSummary && <> · {sourceSummary}</>}
            </span>
            <Link to={`/scans/${result.scan_id}`} className="ml-auto text-sm text-[var(--accent-ink)] hover:underline">
              View in history →
            </Link>
          </div>
          <MatchesTable matches={result.matches} />
        </div>
      )}
    </div>
  )
}

const inputClass =
  'w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-[var(--ink-muted)]">
      {label}
      {children}
    </label>
  )
}
