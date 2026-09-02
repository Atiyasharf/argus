import { Link } from 'react-router'
import type { JobSummary } from '../types'
import { ACTIVE_STATUSES } from '../hooks/useJobs'
import type { ScheduledScanNotification } from '../hooks/useScheduledScanNotifications'
import { formatRelativeTime } from '../lib/scheduledScanNotifications'
import SensitivityBadge from './SensitivityBadge'

function summarizeSource(job: JobSummary): string {
  const s = job.source
  if (typeof s.filename === 'string') return s.filename
  if (typeof s.bucket === 'string' && typeof s.key === 'string') return `s3://${s.bucket}/${s.key}`
  if (typeof s.bucket === 'string' && typeof s.prefix === 'string') return `s3://${s.bucket}/${s.prefix}*`
  if (typeof s.table === 'string') return s.table
  return '—'
}

// Only rendered when there's something worth surfacing - an empty "all
// clear" card would just be noise above the recent-activity section that
// already covers the steady-state case.
export default function ActiveScansPanel({
  jobs,
  scheduledNotifications = [],
  onNotificationSeen,
}: {
  jobs: JobSummary[]
  scheduledNotifications?: ScheduledScanNotification[]
  onNotificationSeen?: (jobId: string) => void
}) {
  const active = jobs.filter((j) => ACTIVE_STATUSES.has(j.status))
  const failed = jobs.filter((j) => j.status === 'failure' || j.result?.error)
  const unseenCount = scheduledNotifications.filter((n) => !n.seen).length

  if (active.length === 0 && failed.length === 0 && scheduledNotifications.length === 0) return null

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">Active scans</h2>
          {unseenCount > 0 && (
            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--accent)] px-1 text-[10px] font-semibold text-white tabular-nums">
              {unseenCount}
            </span>
          )}
        </div>
        <Link to="/jobs" className="text-xs font-medium text-[var(--accent-ink)] hover:underline">
          View all jobs →
        </Link>
      </div>
      <div className="flex flex-col gap-2">
        {active.slice(0, 4).map((job) => (
          <div
            key={job.job_id}
            className="flex items-center gap-3 rounded-lg border border-[var(--border)] px-3.5 py-2.5 text-sm"
          >
            <span className="relative flex h-2 w-2 shrink-0">
              <span
                className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-75"
                style={{ background: 'var(--accent)' }}
              />
              <span className="relative inline-flex h-2 w-2 rounded-full" style={{ background: 'var(--accent)' }} />
            </span>
            <span className="font-mono text-xs text-[var(--ink-muted)]">{job.scan_type}</span>
            <span className="flex-1 truncate text-[var(--ink-muted)]">{summarizeSource(job)}</span>
            <span className="text-xs font-medium text-[var(--accent-ink)] capitalize">{job.status}</span>
          </div>
        ))}
        {failed.slice(0, 4).map((job) => (
          <div
            key={job.job_id}
            className="flex items-center gap-3 rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-3.5 py-2.5 text-sm"
          >
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: 'var(--tier-restricted)' }} />
            <span className="font-mono text-xs text-[var(--ink-muted)]">{job.scan_type}</span>
            <span className="flex-1 truncate text-[var(--tier-restricted)]">{job.result?.error ?? 'Failed'}</span>
          </div>
        ))}
        {scheduledNotifications.map((n) => (
          <div
            key={n.jobId}
            className={`flex items-center gap-3 rounded-lg border px-3.5 py-2.5 text-sm ${
              n.seen ? 'border-[var(--border)]' : 'border-[var(--accent)] bg-[var(--accent-soft)]'
            }`}
          >
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: 'var(--accent)' }} />
            <span className="flex-1 truncate text-[var(--ink-muted)]">
              Scheduled scan on <span className="font-medium text-[var(--ink)]">{n.source}</span> completed{' '}
              {formatRelativeTime(n.completedAt)}
            </span>
            <SensitivityBadge tier={n.classification} />
            <Link
              to={`/scans/${n.jobId}`}
              onClick={() => onNotificationSeen?.(n.jobId)}
              className="shrink-0 text-xs font-medium text-[var(--accent-ink)] hover:underline"
            >
              View results →
            </Link>
          </div>
        ))}
      </div>
    </section>
  )
}
