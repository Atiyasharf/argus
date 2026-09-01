import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import {
  ApiError,
  getJob,
  submitDbDiscoverScan,
  submitDbScan,
  submitDbScanAsync,
  submitFileScan,
  submitFileScanAsync,
  submitArchiveScan,
  submitFolderScan,
  submitFolderUploadScan,
  submitS3PrefixScan,
  submitS3Scan,
  submitS3ScanAsync,
  submitTextScan,
} from '../api'
import type { ScanResult, SkippedObject } from '../types'
import ScanReportView from '../components/ScanReportView'
import { usePolicyOptions } from '../hooks/usePolicyOptions'

type Mode = 'text' | 'file' | 'db' | 'dbdiscover' | 's3' | 's3prefix' | 'folder' | 'folderupload' | 'archive'

const MODES: Mode[] = ['text', 'file', 'db', 'dbdiscover', 's3', 's3prefix', 'folder', 'folderupload', 'archive']

const MODE_LABELS: Record<Mode, string> = {
  text: 'Text',
  file: 'File',
  db: 'Database',
  dbdiscover: 'Discover DB',
  s3: 'S3',
  s3prefix: 'S3 Prefix',
  folder: 'Folder',
  folderupload: 'Upload Folder',
  archive: 'Archive',
}

// dbdiscover/s3prefix/folder/folderupload/archive have no sync endpoint at
// all - listing+scanning an unknown number of tables/objects/files/archive
// members is exactly the kind of work the job queue exists for - so all
// five are always async and have no "run in background" toggle to show.
const ASYNC_CAPABLE: Mode[] = ['file', 'db', 's3']

const JOB_POLL_INTERVAL_MS = 800
const JOB_POLL_TIMEOUT_MS = 120_000

function sourceOf(result: ScanResult): Record<string, unknown> {
  const source: Record<string, unknown> = {}
  if (result.filename !== undefined) source.filename = result.filename
  if (result.table !== undefined) source.table = result.table
  if (result.columns !== undefined) source.columns = result.columns
  if (result.rows_scanned !== undefined) source.rows_scanned = result.rows_scanned
  if (result.bucket !== undefined) source.bucket = result.bucket
  if (result.key !== undefined) source.key = result.key
  if (result.prefix !== undefined) source.prefix = result.prefix
  if (result.scanned_tables !== undefined) source.scanned_tables = result.scanned_tables
  if (result.path !== undefined) source.path = result.path
  if (result.scanned_paths !== undefined) source.scanned_paths = result.scanned_paths
  return source
}

// Shared shape for the three "scanned many items at once" result types
// (s3prefix/dbdiscover/folder) - each names its scanned-item list and its
// skipped-item key differently, but the summary panel below them is
// otherwise identical, so this picks whichever one the result actually has
// rather than a three-way ternary chain in the render itself.
function multiItemSummary(
  result: ScanResult,
): { count: number; noun: string; itemKeyOf: (s: SkippedObject) => string | undefined; canNarrow: boolean } | null {
  if (result.scanned_keys) {
    return { count: result.scanned_keys.length, noun: 'object', itemKeyOf: (s) => s.key, canNarrow: true }
  }
  if (result.scanned_tables) {
    return { count: result.scanned_tables.length, noun: 'table', itemKeyOf: (s) => s.table, canNarrow: false }
  }
  if (result.scanned_paths) {
    return { count: result.scanned_paths.length, noun: 'file', itemKeyOf: (s) => s.path, canNarrow: true }
  }
  return null
}

async function waitForJob(jobId: string, onStatus: (status: string) => void): Promise<ScanResult> {
  const deadline = Date.now() + JOB_POLL_TIMEOUT_MS
  while (true) {
    const job = await getJob(jobId)
    onStatus(job.status)

    if (job.status === 'success') {
      const jobResult = job.result
      if (jobResult && typeof (jobResult as { error?: unknown }).error === 'string') {
        // The task ran to completion but caught an expected failure (bad DSN,
        // missing S3 key, ...) - surface it the same way a sync 400 would be.
        throw new ApiError((jobResult as { error: string }).error)
      }
      return jobResult as ScanResult
    }
    if (job.status === 'failure') {
      throw new ApiError('The background job failed unexpectedly.')
    }
    if (Date.now() > deadline) {
      throw new ApiError('Timed out waiting for the background job to finish.')
    }
    await new Promise((resolve) => setTimeout(resolve, JOB_POLL_INTERVAL_MS))
  }
}

function initialPolicyFrom(searchParams: URLSearchParams): string {
  // Trusts a ?policy= query param at face value rather than validating
  // against the known-policies list here - that list is fetched
  // asynchronously (usePolicyOptions), so a deep link to a just-created
  // custom policy would otherwise get incorrectly reset to "default" for
  // the brief moment before the list arrives. An actually-invalid name just
  // 400s on submit, through the same error banner every other bad input does.
  return searchParams.get('policy') || 'default'
}

export default function NewScanPage() {
  const [searchParams] = useSearchParams()
  const [mode, setMode] = useState<Mode>('text')
  const [policy, setPolicy] = useState<string>(() => initialPolicyFrom(searchParams))
  const policies = usePolicyOptions()
  const [runAsync, setRunAsync] = useState(false)

  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)

  const [dsn, setDsn] = useState('')
  const [table, setTable] = useState('')
  const [columns, setColumns] = useState('')
  const [limit, setLimit] = useState('')
  const [maxTables, setMaxTables] = useState('')

  const [bucket, setBucket] = useState('')
  const [objectKey, setObjectKey] = useState('')
  const [prefix, setPrefix] = useState('')
  const [maxObjects, setMaxObjects] = useState('')

  const [folderPath, setFolderPath] = useState('')
  const [maxFiles, setMaxFiles] = useState('')

  const [folderUploadFiles, setFolderUploadFiles] = useState<File[]>([])
  const [folderUploadMaxFiles, setFolderUploadMaxFiles] = useState('')

  const [archiveFile, setArchiveFile] = useState<File | null>(null)
  const [archiveMaxFiles, setArchiveMaxFiles] = useState('')

  const [submitting, setSubmitting] = useState(false)
  const [jobStatus, setJobStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ScanResult | null>(null)

  const canSubmit =
    mode === 'text'
      ? text.trim().length > 0
      : mode === 'file'
        ? file !== null
        : mode === 'db'
          ? dsn.trim().length > 0 && table.trim().length > 0
          : mode === 'dbdiscover'
            ? dsn.trim().length > 0
            : mode === 's3'
              ? bucket.trim().length > 0 && objectKey.trim().length > 0
              : mode === 'folder'
                ? true // no required field - an empty path means "the whole configured root"
                : mode === 'folderupload'
                  ? folderUploadFiles.length > 0
                  : mode === 'archive'
                    ? archiveFile !== null
                    : bucket.trim().length > 0

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!canSubmit || submitting) return
    setSubmitting(true)
    setJobStatus(null)
    setError(null)
    setResult(null)
    try {
      const parsedColumns = columns
        .split(',')
        .map((c) => c.trim())
        .filter(Boolean)
      const parsedLimit = limit.trim() ? Number(limit) : undefined

      if (mode === 's3prefix') {
        const { job_id } = await submitS3PrefixScan(
          bucket,
          prefix,
          maxObjects.trim() ? Number(maxObjects) : undefined,
          policy,
        )
        setResult(await waitForJob(job_id, setJobStatus))
      } else if (mode === 'dbdiscover') {
        const { job_id } = await submitDbDiscoverScan(
          dsn,
          maxTables.trim() ? Number(maxTables) : undefined,
          parsedLimit,
          policy,
        )
        setResult(await waitForJob(job_id, setJobStatus))
      } else if (mode === 'folder') {
        const { job_id } = await submitFolderScan(folderPath, maxFiles.trim() ? Number(maxFiles) : undefined, policy)
        setResult(await waitForJob(job_id, setJobStatus))
      } else if (mode === 'folderupload') {
        const { job_id } = await submitFolderUploadScan(
          folderUploadFiles,
          folderUploadMaxFiles.trim() ? Number(folderUploadMaxFiles) : undefined,
          policy,
        )
        setResult(await waitForJob(job_id, setJobStatus))
      } else if (mode === 'archive') {
        const { job_id } = await submitArchiveScan(
          archiveFile!,
          archiveMaxFiles.trim() ? Number(archiveMaxFiles) : undefined,
          policy,
        )
        setResult(await waitForJob(job_id, setJobStatus))
      } else if (mode !== 'text' && runAsync) {
        const { job_id } =
          mode === 'file'
            ? await submitFileScanAsync(file!, policy)
            : mode === 'db'
              ? await submitDbScanAsync({ dsn, table, columns: parsedColumns, limit: parsedLimit }, policy)
              : await submitS3ScanAsync(bucket, objectKey, policy)
        setResult(await waitForJob(job_id, setJobStatus))
      } else {
        const scan =
          mode === 'text'
            ? await submitTextScan(text, policy)
            : mode === 'file'
              ? await submitFileScan(file!, policy)
              : mode === 'db'
                ? await submitDbScan({ dsn, table, columns: parsedColumns, limit: parsedLimit }, policy)
                : await submitS3Scan(bucket, objectKey, policy)
        setResult(scan)
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong submitting the scan.')
    } finally {
      setSubmitting(false)
      setJobStatus(null)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">New scan</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">
          Scan text, a file, a database table, a single S3 object, or a whole S3 prefix. File/Database/S3
          scans can run in the background; text and prefix scans always run inline or in the background
          respectively, matching what the API itself offers.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5">
        <div className="flex flex-wrap items-center gap-4">
          <div className="flex flex-wrap rounded-lg border border-[var(--border)] p-0.5">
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

          {ASYNC_CAPABLE.includes(mode) && (
            <label className="flex items-center gap-1.5 text-sm text-[var(--ink-muted)]">
              <input type="checkbox" checked={runAsync} onChange={(e) => setRunAsync(e.target.checked)} />
              Run in background
            </label>
          )}

          <label className="ml-auto flex items-center gap-2 text-sm text-[var(--ink-muted)]">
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
        </div>

        {mode === 'text' && (
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste text to scan…"
            rows={8}
            className="w-full resize-y rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3 font-mono text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]"
          />
        )}

        {mode === 'file' && (
          <input
            type="file"
            accept=".txt,.csv,.md,.tsv,.json,.xml,.yaml,.yml,.sql,.log,.rtf,.xlsx,.docx,.ods,.odt,.pdf,.png,.jpg,.jpeg,.tiff,.bmp,.eml,.mbox"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm text-[var(--ink-muted)] file:mr-3 file:rounded-lg file:border-0 file:bg-[var(--accent-soft)] file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-[var(--accent-ink)]"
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
            <p className="text-xs text-[var(--ink-faint)]">
              Supports PostgreSQL, MySQL/MariaDB, SQL Server, Oracle, and MongoDB — use the matching scheme
              (<code>postgresql://</code>, <code>mysql://</code>, <code>mssql://</code>, <code>oracle://</code>,
              <code>mongodb://</code>).
            </p>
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

        {mode === 'dbdiscover' && (
          <div className="flex flex-col gap-3">
            <p className="text-xs text-[var(--ink-faint)]">
              Always runs in the background — no table name needed. Every table (or MongoDB collection) the
              DSN's user can see is discovered and scanned on its own; a table Argus can't scan (permissions,
              a transient error) is skipped, not fatal. Supports PostgreSQL, MySQL/MariaDB, SQL Server,
              Oracle, and MongoDB.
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

        {mode === 's3prefix' && (
          <div className="flex flex-col gap-3">
            <p className="text-xs text-[var(--ink-faint)]">
              Always runs in the background — scanning a whole prefix has no synchronous equivalent.
              Objects the engine can't scan (unsupported type, too large) are skipped, not fatal.
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Field label="Bucket">
                <input
                  value={bucket}
                  onChange={(e) => setBucket(e.target.value)}
                  placeholder="my-bucket"
                  className={inputClass}
                />
              </Field>
              <Field label="Prefix (optional — blank = whole bucket)">
                <input
                  value={prefix}
                  onChange={(e) => setPrefix(e.target.value)}
                  placeholder="customers/"
                  className={inputClass}
                />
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
          </div>
        )}

        {mode === 'folder' && (
          <div className="flex flex-col gap-3">
            <p className="text-xs text-[var(--ink-faint)]">
              Always runs in the background — scans a folder already accessible to the server (see
              LOCAL_SCAN_ROOT). Disabled unless the server has that configured. Files the engine can't scan
              (unsupported type, too large) are skipped, not fatal.
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Path (optional — blank = whole configured root)">
                <input
                  value={folderPath}
                  onChange={(e) => setFolderPath(e.target.value)}
                  placeholder="customers/"
                  className={inputClass}
                />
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

        {mode === 'folderupload' && (
          <div className="flex flex-col gap-3">
            <p className="text-xs text-[var(--ink-faint)]">
              Always runs in the background. No server configuration needed — pick a folder from your own
              device and it's uploaded and scanned directly, mixed file types included. Files the engine
              can't scan (unsupported type, too large) are skipped, not fatal.
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Folder">
                <input
                  type="file"
                  // webkitdirectory/directory aren't in React's built-in input
                  // typings - real DOM attributes browsers support regardless.
                  {...({ webkitdirectory: '', directory: '' } as Record<string, string>)}
                  multiple
                  onChange={(e) => setFolderUploadFiles(Array.from(e.target.files ?? []))}
                  className="text-sm text-[var(--ink-muted)] file:mr-3 file:rounded-lg file:border-0 file:bg-[var(--accent-soft)] file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-[var(--accent-ink)]"
                />
              </Field>
              <Field label="Max files (optional, cap 5000)">
                <input
                  type="number"
                  min={1}
                  max={5000}
                  value={folderUploadMaxFiles}
                  onChange={(e) => setFolderUploadMaxFiles(e.target.value)}
                  placeholder="500"
                  className={inputClass}
                />
              </Field>
            </div>
            {folderUploadFiles.length > 0 && (
              <p className="text-xs text-[var(--ink-muted)]">
                {folderUploadFiles.length} file{folderUploadFiles.length === 1 ? '' : 's'} selected
              </p>
            )}
          </div>
        )}

        {mode === 'archive' && (
          <div className="flex flex-col gap-3">
            <p className="text-xs text-[var(--ink-faint)]">
              Always runs in the background. Every file inside the archive is scanned on its own, mixed file
              types included — a nested archive inside this one is reported as unsupported, not recursed
              into. Supports .zip, .tar, .tar.gz/.tgz, .gz, and .7z.
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Archive">
                <input
                  type="file"
                  accept=".zip,.tar,.gz,.tgz,.7z"
                  onChange={(e) => setArchiveFile(e.target.files?.[0] ?? null)}
                  className="text-sm text-[var(--ink-muted)] file:mr-3 file:rounded-lg file:border-0 file:bg-[var(--accent-soft)] file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-[var(--accent-ink)]"
                />
              </Field>
              <Field label="Max files (optional, cap 5000)">
                <input
                  type="number"
                  min={1}
                  max={5000}
                  value={archiveMaxFiles}
                  onChange={(e) => setArchiveMaxFiles(e.target.value)}
                  placeholder="500"
                  className={inputClass}
                />
              </Field>
            </div>
          </div>
        )}

        <button
          type="submit"
          disabled={!canSubmit || submitting}
          className="self-start rounded-full bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white transition-opacity disabled:opacity-50"
        >
          {submitting ? (jobStatus ? `Waiting for job… (${jobStatus})` : 'Scanning…') : 'Scan'}
        </button>
      </form>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {result && (
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--ink)]">Scan report</h2>
            <Link to={`/scans/${result.scan_id}`} className="text-sm text-[var(--accent-ink)] hover:underline">
              View in history →
            </Link>
          </div>
          <ScanReportView
            id={result.scan_id}
            scanType={
              mode === 's3prefix'
                ? 's3_prefix'
                : mode === 'dbdiscover'
                  ? 'db_discover'
                  : mode === 'folder'
                    ? 'folder'
                    : mode === 'folderupload'
                      ? 'folder_upload'
                      : mode
            }
            mode={
              mode === 's3prefix' ||
              mode === 'dbdiscover' ||
              mode === 'folder' ||
              mode === 'folderupload' ||
              mode === 'archive' ||
              runAsync
                ? 'async'
                : 'sync'
            }
            policy={result.policy}
            classification={result.classification}
            source={sourceOf(result)}
            matches={result.matches}
            filenamePrefix={`argus-scan-${result.scan_id}`}
            extra={
              (() => {
                const summary = multiItemSummary(result)
                if (!summary) return null
                return (
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-sunken)] p-3 text-xs text-[var(--ink-muted)]">
                    <p>
                      Scanned {summary.count} {summary.noun}
                      {summary.count === 1 ? '' : 's'}
                      {result.truncated && (
                        <span className="font-medium text-[var(--tier-confidential)]">
                          {' '}
                          · truncated — more {summary.noun}s exist beyond the cap
                          {summary.canNarrow ? ', narrow the request to see the rest' : ''}
                        </span>
                      )}
                    </p>
                    {result.skipped && result.skipped.length > 0 && (
                      <details className="mt-1">
                        <summary className="cursor-pointer">
                          Skipped {result.skipped.length} {summary.noun}
                          {result.skipped.length === 1 ? '' : 's'}
                        </summary>
                        <ul className="mt-1 list-disc pl-4">
                          {result.skipped.map((s) => (
                            <li key={summary.itemKeyOf(s)}>
                              <code>{summary.itemKeyOf(s)}</code>: {s.reason}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </div>
                )
              })()
            }
          />
        </div>
      )}
    </div>
  )
}

const inputClass =
  'w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-[var(--ink-muted)]">
      {label}
      {children}
    </label>
  )
}
