import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, listJobs } from '../api'
import type { JobSummary } from '../types'

const POLL_INTERVAL_MS = 3000
export const ACTIVE_STATUSES = new Set(['pending', 'started'])

// Shared by JobsPage (full list) and the Home page's Active scans panel
// (recent-N summary) - both need the same fetch-then-poll-while-active
// behavior, so it lives here once instead of being duplicated.
export function useJobs(limit: number) {
  const [jobs, setJobs] = useState<JobSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const timerRef = useRef<number | undefined>(undefined)
  const cancelledRef = useRef(false)

  const refresh = useCallback(async () => {
    window.clearTimeout(timerRef.current)
    try {
      const rows = await listJobs(limit)
      if (cancelledRef.current) return
      setJobs(rows)
      setError(null)
      if (rows.some((row) => ACTIVE_STATUSES.has(row.status))) {
        timerRef.current = window.setTimeout(refresh, POLL_INTERVAL_MS)
      }
    } catch (err) {
      if (!cancelledRef.current) setError(err instanceof ApiError ? err.message : 'Could not load jobs.')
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

  return { jobs, error, refresh }
}
