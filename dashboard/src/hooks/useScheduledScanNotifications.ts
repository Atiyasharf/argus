import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, getScan, listSchedules } from '../api'
import type { ScheduledScan, Sensitivity } from '../types'
import { isNotificationSeen, markNotificationSeen } from '../lib/scheduledScanNotifications'

const POLL_INTERVAL_MS = 5000

export interface ScheduledScanNotification {
  scheduleId: string
  jobId: string
  scanType: string
  source: string
  classification: Sensitivity
  completedAt: string
  seen: boolean
}

function sourceLabel(schedule: ScheduledScan): string {
  const c = schedule.config
  if (schedule.scan_type === 'file') return schedule.filename ?? 'uploaded file'
  if (typeof c.bucket === 'string' && typeof c.key === 'string') return `s3://${c.bucket}/${c.key}`
  if (typeof c.bucket === 'string') return `s3://${c.bucket}/${(c.prefix as string) || ''}*`
  if (typeof c.table === 'string') return c.table
  if (schedule.scan_type === 'db_discover') return 'whole-database discovery'
  if (typeof c.path === 'string') return c.path || '(configured root)'
  return schedule.scan_type
}

// A schedule's last_job_id is the scan_id its most recent run was fired with
// (see api/tasks.py's _fire_schedule, which enqueues with the same id
// jobs.record_job and scan_history both end up keyed by). Once that id shows
// up in scan_history (GET /scans/{id} succeeds), the run has actually
// finished - not just been enqueued, which last_run_status alone can't tell
// you (it only reflects whether the *enqueue* succeeded). Reading
// scan_history rather than the Celery job status also avoids depending on
// the Redis result backend, which expires results after 24h (see
// celery_app.conf.result_expires) - scan_history has no such expiry within
// this feature's timeframe.
//
// Deliberately scoped to successful completions only, matching the "X
// completed - view results" notification this hook feeds: a scan_history row
// is written on success but never for a scan that reported an internal error
// before doing any work (see e.g. scan_file_task's early-return on an
// unsupported file type) - that case already surfaces through the existing,
// schedule-agnostic "failed jobs" bucket in ActiveScansPanel, which every
// async job (scheduled or manual) already flows through.
export function useScheduledScanNotifications(limit = 5) {
  const [notifications, setNotifications] = useState<ScheduledScanNotification[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const timerRef = useRef<number | undefined>(undefined)
  const cancelledRef = useRef(false)

  const refresh = useCallback(async () => {
    window.clearTimeout(timerRef.current)
    try {
      const schedules = await listSchedules()
      // last_run_status "enqueued" means the most recent fire's enqueue
      // succeeded (see schedules.py) - "error" schedules never got a job id
      // at all, nothing to look up. Capped so one refresh can't fan out into
      // an unbounded number of GET /scans/{id} calls.
      const candidates = schedules.filter((s) => s.last_job_id && s.last_run_status === 'enqueued').slice(0, 20)

      const settled = await Promise.all(
        candidates.map(async (schedule) => {
          try {
            const scan = await getScan(schedule.last_job_id as string)
            return { schedule, scan }
          } catch {
            return null // not finished yet, or the id no longer resolves - just skip it this round
          }
        }),
      )
      if (cancelledRef.current) return

      const resolved: ScheduledScanNotification[] = settled
        .filter((entry): entry is NonNullable<typeof entry> => entry !== null)
        .map(({ schedule, scan }) => ({
          scheduleId: schedule.id,
          jobId: scan.id,
          scanType: schedule.scan_type,
          source: sourceLabel(schedule),
          classification: scan.classification,
          completedAt: scan.created_at,
          seen: isNotificationSeen(scan.id),
        }))
        .sort((a, b) => new Date(b.completedAt).getTime() - new Date(a.completedAt).getTime())
        .slice(0, limit)

      setNotifications(resolved)
      setError(null)

      // Keep polling only while some enqueued run hasn't resolved to a
      // scan_history row yet (still actually running) - once every candidate
      // has resolved, nothing here changes again until the next schedule
      // fires (up to interval_minutes away), so there's no reason to keep
      // polling every 5s in the meantime.
      const unresolvedCount = candidates.length - settled.filter((entry) => entry !== null).length
      if (unresolvedCount > 0) timerRef.current = window.setTimeout(refresh, POLL_INTERVAL_MS)
    } catch (err) {
      if (!cancelledRef.current) {
        setError(err instanceof ApiError ? err.message : 'Could not load scheduled scan notifications.')
      }
    }
  }, [limit])

  useEffect(() => {
    cancelledRef.current = false
    refresh()
    return () => {
      cancelledRef.current = true
      window.clearTimeout(timerRef.current)
    }
  }, [refresh])

  const markSeen = useCallback((jobId: string) => {
    markNotificationSeen(jobId)
    setNotifications((prev) => (prev ? prev.map((n) => (n.jobId === jobId ? { ...n, seen: true } : n)) : prev))
  }, [])

  return { notifications, error, markSeen }
}
