import { useEffect, useState } from 'react'
import { listPolicies } from '../api'
import { POLICIES } from '../types'

// Shared by HomePage, NewScanPage, and SchedulesPage - all three need the
// same "built-in packs plus whatever custom policies exist" list for their
// policy dropdown/quick-links. Silently falls back to just the built-ins on
// a fetch failure (e.g. not signed in) rather than surfacing an error for
// what's a convenience list, not the page's main content.
export function usePolicyOptions(): string[] {
  const [customNames, setCustomNames] = useState<string[]>([])

  useEffect(() => {
    let cancelled = false
    listPolicies()
      .then((rows) => {
        if (!cancelled) setCustomNames(rows.map((r) => r.name))
      })
      .catch(() => {
        if (!cancelled) setCustomNames([])
      })
    return () => {
      cancelled = true
    }
  }, [])

  return [...POLICIES, ...customNames]
}
