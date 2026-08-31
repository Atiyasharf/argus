import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, retryJob } from '../api'
import type { JobSummary } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import { useJobs } from '../hooks/useJobs'

// Mirrors api/main.py's _RETRYABLE_SCAN_TYPES: file/db scans never persist
// what they'd need to replay (uploaded bytes, DSN), so retry isn't offered
// for them client-side either - showing a button that always 400s is worse
// than not showing one.
const RETRYABLE_SCAN_TYPES = new Set(['s3', 's3_prefix'])

const STATUS_STYLE: Record<string, string> = {
  pending: 'bg-[var(--surface-sunken)] text-[var(--ink-faint)]',
  started: 'bg-[var(--accent-soft)] text-[var(--accent-ink)]',
  success: 'bg-[var(--tier-public-soft)] text-[var(--tier-public)]',
  failure: 'bg-[var(--tier-restricted-soft)] text-[var(--tier-restricted)]',
}

function StatusPill({ status }: { status: string }) {
  const style = STATUS_STYLE[status] ?? 'bg-[var(--surface-sunken)] text-[var(--ink-muted)]'
  return (
    <span className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide uppercase ${style}`}>
      {status}
    </span>
  )
}

function summarizeSource(job: JobSummary): string {
  const s = job.source
  if (typeof s.filename === 'string') return s.filename
  if (typeof s.bucket === 'string' && typeof s.key === 'string') return `s3://${s.bucket}/${s.key}`
  if (typeof s.bucket === 'string' && typeof s.prefix === 'string') return `s3://${s.bucket}/${s.prefix}*`
  if (typeof s.table === 'string') return s.table
  // db_discover/folder jobs don't know which tables/files until the scan
  // actually runs - only the request-time cap is known at submit time.
  if (typeof s.max_tables === 'number') return `whole database (up to ${s.max_tables} tables)`
  if (typeof s.max_files === 'number') return `folder: ${(s.path as string) || '/'} (up to ${s.max_files} files)`
  // folder_upload jobs know their exact file count at submit time - the
  // files already arrived in the request, unlike a path-based folder scan.
  if (typeof s.file_count === 'number') return `uploaded folder (${s.file_count} file${s.file_count === 1 ? '' : 's'})`
  return '—'
}

// Full job ids are UUIDs - too long to show inline for lineage. The first 8
// chars are enough to tell rows apart at a glance; the full id is still in
// the title attribute for anyone who needs to copy it.
function shortId(id: string): string {
  return id.slice(0, 8)
}

export default function JobsPage() {
  const { jobs, error: loadError, refresh } = useJobs(100)
  const [retryError, setRetryError] = useState<string | null>(null)
  const [retryingId, setRetryingId] = useState<string | null>(null)
  const error = loadError ?? retryError

  // Reverse of each job's own `retried_from`: which job(s), if any, retried
  // *this* one. Built client-side from the already-loaded list rather than a
  // dedicated endpoint - a job is normally retried at most a couple of times,
  // and the full list is already in hand for the table itself.
  const retriedAs = useMemo(() => {
    const map = new Map<string, string[]>()
    for (const job of jobs ?? []) {
      if (!job.retried_from) continue
      const siblings = map.get(job.retried_from) ?? []
      siblings.push(job.job_id)
      map.set(job.retried_from, siblings)
    }
    return map
  }, [jobs])

  async function handleRetry(jobId: string) {
    setRetryingId(jobId)
    setRetryError(null)
    try {
      await retryJob(jobId)
      await refresh() // pick up the new job immediately, and resume polling for it
    } catch (err) {
      setRetryError(err instanceof ApiError ? err.message : 'Could not retry this job.')
    } finally {
      setRetryingId(null)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-bold text-[var(--ink)]">Jobs</h1>
      <p className="text-sm text-[var(--ink-faint)]">
        Background scans submitted via "Run in background" or S3 Prefix, newest first. Refreshes
        automatically while any job is still pending or running.
      </p>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && jobs === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {jobs !== null && jobs.length === 0 && (
        <p className="text-sm text-[var(--ink-faint)]">No background jobs submitted yet.</p>
      )}

      {jobs !== null && jobs.length > 0 && (
        <div className="flex flex-col gap-2.5">
          {jobs.map((job) => {
            const failed = job.status === 'failure' || Boolean(job.result?.error)
            return (
              <div
                key={job.job_id}
                className={`flex flex-col gap-2 rounded-xl border p-3.5 text-sm ${
                  failed
                    ? 'border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)]'
                    : 'border-[var(--border)] bg-[var(--surface)] shadow-sm'
                }`}
              >
                <div className="flex flex-wrap items-center gap-2.5">
                  <StatusPill status={job.status} />
                  <span className="font-mono text-xs text-[var(--ink-muted)]">{job.scan_type}</span>
                  <span className="font-mono text-xs text-[var(--ink-faint)]">policy: {job.policy}</span>
                  <span className="ml-auto text-xs text-[var(--ink-faint)]">
                    {new Date(job.submitted_at).toLocaleString()}
                  </span>
                </div>

                <div className="font-mono text-xs text-[var(--ink-muted)]">{summarizeSource(job)}</div>

                {(job.retried_from || (retriedAs.get(job.job_id) ?? []).length > 0) && (
                  <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-[var(--ink-faint)]">
                    {job.retried_from && (
                      <span title={job.retried_from}>↻ retry of {shortId(job.retried_from)}</span>
                    )}
                    {(retriedAs.get(job.job_id) ?? []).map((childId) => (
                      <span key={childId} title={childId}>
                        → retried as {shortId(childId)}
                      </span>
                    ))}
                  </div>
                )}

                {job.result?.error && (
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="text-xs text-[var(--tier-restricted)]">{job.result.error}</span>
                    {RETRYABLE_SCAN_TYPES.has(job.scan_type) && (
                      <button
                        type="button"
                        onClick={() => handleRetry(job.job_id)}
                        disabled={retryingId === job.job_id}
                        className="shrink-0 rounded-md border border-[var(--tier-restricted)] bg-[var(--surface)] px-2.5 py-1 text-xs font-semibold text-[var(--tier-restricted)] transition-colors hover:bg-[var(--tier-restricted-soft)] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {retryingId === job.job_id ? 'Retrying…' : 'Retry'}
                      </button>
                    )}
                  </div>
                )}

                {job.result?.classification && (
                  <Link to={`/scans/${job.job_id}`} className="flex w-fit items-center gap-2 hover:underline">
                    <SensitivityBadge tier={job.result.classification} />
                    <span className="text-xs text-[var(--ink-faint)]">
                      {job.result.match_count} match{job.result.match_count === 1 ? '' : 'es'}
                    </span>
                  </Link>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
