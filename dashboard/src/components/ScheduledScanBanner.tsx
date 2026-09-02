import { Link } from 'react-router'
import type { ScheduledScanNotification } from '../hooks/useScheduledScanNotifications'
import { formatRelativeTime } from '../lib/scheduledScanNotifications'
import SensitivityBadge from './SensitivityBadge'

// Deliberately separate from ActiveScansPanel and rendered at the very top
// of the Home page, above everything else including the loading skeleton -
// this is the "you need to notice this" surface for a scheduled scan that
// just finished unattended. Only ever shows *unseen* notifications; the
// instant one is viewed or dismissed it drops out of here and (if still
// within the hook's recency window) shows up as an ordinary, unhighlighted
// row in ActiveScansPanel instead - the "checked once, now just normal
// activity" behavior this was built for.
export default function ScheduledScanBanner({
  notifications,
  onDismiss,
}: {
  notifications: ScheduledScanNotification[]
  onDismiss: (jobId: string) => void
}) {
  if (notifications.length === 0) return null

  return (
    <div className="flex flex-col gap-2.5">
      {notifications.map((n) => (
        <div
          key={n.jobId}
          className="flex flex-wrap items-center gap-3 rounded-xl border-2 border-[var(--accent)] bg-[var(--accent-soft)] px-5 py-4 shadow-md"
        >
          <span className="relative flex h-3 w-3 shrink-0">
            <span
              className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-75"
              style={{ background: 'var(--accent)' }}
            />
            <span className="relative inline-flex h-3 w-3 rounded-full" style={{ background: 'var(--accent)' }} />
          </span>
          <p className="min-w-0 flex-1 text-sm text-[var(--ink)]">
            <span className="font-semibold">Scheduled scan on {n.source}</span> completed{' '}
            {formatRelativeTime(n.completedAt)}
          </p>
          <SensitivityBadge tier={n.classification} />
          <Link
            to={`/scans/${n.jobId}`}
            onClick={() => onDismiss(n.jobId)}
            className="shrink-0 rounded-full bg-[var(--accent)] px-4 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90"
          >
            View results →
          </Link>
          <button
            type="button"
            onClick={() => onDismiss(n.jobId)}
            aria-label="Dismiss"
            title="Dismiss"
            className="shrink-0 rounded-full px-1.5 py-1 text-sm text-[var(--ink-faint)] transition-colors hover:bg-[var(--surface)] hover:text-[var(--ink)]"
          >
            ×
          </button>
        </div>
      ))}
    </div>
  )
}
