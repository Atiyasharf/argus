import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, listJobs } from '../api'
import type { JobSummary } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'

const POLL_INTERVAL_MS = 3000
const ACTIVE_STATUSES = new Set(['pending', 'started'])

const STATUS_STYLE: Record<string, string> = {
  pending: 'bg-[var(--surface-sunken)] text-[var(--ink-muted)]',
  started: 'bg-[var(--accent-soft)] text-[var(--accent-ink)]',
  success: 'bg-[var(--tier-public-soft)] text-[var(--tier-public)]',
  failure: 'bg-[var(--tier-restricted-soft)] text-[var(--tier-restricted)]',
}

function StatusPill({ status }: { status: string }) {
  const style = STATUS_STYLE[status] ?? 'bg-[var(--surface-sunken)] text-[var(--ink-muted)]'
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium capitalize ${style}`}>{status}</span>
  )
}

function summarizeSource(job: JobSummary): string {
  const s = job.source
  if (typeof s.filename === 'string') return s.filename
  if (typeof s.bucket === 'string' && typeof s.key === 'string') return `s3://${s.bucket}/${s.key}`
  if (typeof s.bucket === 'string' && typeof s.prefix === 'string') return `s3://${s.bucket}/${s.prefix}*`
  if (typeof s.table === 'string') return s.table
  return '—'
}

export default function JobsPage() {
  const [jobs, setJobs] = useState<JobSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const timerRef = useRef<number | undefined>(undefined)

  useEffect(() => {
    let cancelled = false

    async function load() {
      try {
        const rows = await listJobs(100)
        if (cancelled) return
        setJobs(rows)
        setError(null)
        const stillActive = rows.some((row) => ACTIVE_STATUSES.has(row.status))
        if (stillActive) {
          timerRef.current = window.setTimeout(load, POLL_INTERVAL_MS)
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load jobs.')
      }
    }

    load()
    return () => {
      cancelled = true
      window.clearTimeout(timerRef.current)
    }
  }, [])

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-bold text-[var(--ink)]">Jobs</h1>
      <p className="text-sm text-[var(--ink-faint)]">
        Background scans submitted via "Run in background" or S3 Prefix, newest first. Refreshes
        automatically while any job is still pending or running.
      </p>

      {error && (
        <div className="rounded-md border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && jobs === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {jobs !== null && jobs.length === 0 && (
        <p className="text-sm text-[var(--ink-faint)]">No background jobs submitted yet.</p>
      )}

      {jobs !== null && jobs.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-[var(--border)]">
          <table className="w-full min-w-[760px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2">Submitted</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Source</th>
                <th className="px-3 py-2">Policy</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Result</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.job_id} className="border-t border-[var(--border)] hover:bg-[var(--surface-sunken)]">
                  <td className="px-3 py-2 whitespace-nowrap">{new Date(job.submitted_at).toLocaleString()}</td>
                  <td className="px-3 py-2 font-mono text-xs">{job.scan_type}</td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{summarizeSource(job)}</td>
                  <td className="px-3 py-2 font-mono text-xs">{job.policy}</td>
                  <td className="px-3 py-2">
                    <StatusPill status={job.status} />
                  </td>
                  <td className="px-3 py-2">
                    {job.result?.error && (
                      <span className="text-xs text-[var(--tier-restricted)]">{job.result.error}</span>
                    )}
                    {job.result?.classification && (
                      <Link to={`/scans/${job.job_id}`} className="flex items-center gap-2 hover:underline">
                        <SensitivityBadge tier={job.result.classification} />
                        <span className="text-xs text-[var(--ink-faint)]">
                          {job.result.match_count} match{job.result.match_count === 1 ? '' : 'es'}
                        </span>
                      </Link>
                    )}
                    {!job.result && <span className="text-xs text-[var(--ink-faint)]">—</span>}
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
