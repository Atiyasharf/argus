import { useEffect, useRef } from 'react'
import { keycloak } from '../keycloak'

const TIMEOUT_STORAGE_KEY = 'argus_idle_timeout_minutes'
const DEFAULT_TIMEOUT_MINUTES = 5

export const IDLE_TIMEOUT_OPTIONS_MINUTES = [5, 15, 30, 60] as const

export function getIdleTimeoutMinutes(): number {
  const stored = Number(localStorage.getItem(TIMEOUT_STORAGE_KEY))
  return stored > 0 ? stored : DEFAULT_TIMEOUT_MINUTES
}

export function setIdleTimeoutMinutes(minutes: number): void {
  localStorage.setItem(TIMEOUT_STORAGE_KEY, String(minutes))
}

// Checked far more often than the idle timeout itself so the actual
// logout happens close to the configured mark, not just "eventually."
const CHECK_INTERVAL_MS = 15 * 1000

// Any interaction anywhere in the tab resets the clock - not just page
// navigation, since someone reading a long report without clicking
// shouldn't get logged out mid-read.
const ACTIVITY_EVENTS = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart', 'click'] as const

// Signs the user out after N minutes (configurable via Settings, default 5)
// with no activity in the tab - separate from Keycloak's own token
// expiry/refresh, which on its own would keep a session alive indefinitely
// as long as the tab stays open, active or not.
//
// Tracks a last-activity timestamp + polls it, rather than a single
// window.setTimeout(..., N minutes) - a long setTimeout is exactly the case
// browsers throttle hardest in a backgrounded tab (Chrome can clamp it to
// fire far later than scheduled once the tab isn't focused), and "not
// touching anything for N minutes" very often means the tab got backgrounded
// (switched away from), not just sat there in the foreground untouched. The
// visibilitychange check below catches the elapsed idle time immediately
// when the tab regains focus, instead of waiting on a possibly-delayed timer.
//
// The timeout is read fresh on every check (not captured once) so a change
// made on the Settings page takes effect immediately, without a reload.
//
// Only runs while actually authenticated (see App.tsx) - nothing to time out
// from an already-signed-out visitor, and initKeycloak() is guaranteed to
// have already resolved by the time `enabled` can be true, so no need to
// re-wait for it here the way the Sidebar's manual logout button does.
export function useIdleLogout(enabled: boolean): void {
  const lastActivityRef = useRef(Date.now())

  useEffect(() => {
    if (!enabled) return

    function markActive() {
      lastActivityRef.current = Date.now()
    }

    function checkIdle() {
      const timeoutMs = getIdleTimeoutMinutes() * 60 * 1000
      if (Date.now() - lastActivityRef.current >= timeoutMs) {
        keycloak.logout({ redirectUri: window.location.origin })
      }
    }

    markActive()
    for (const event of ACTIVITY_EVENTS) {
      window.addEventListener(event, markActive, { passive: true })
    }
    document.addEventListener('visibilitychange', checkIdle)
    const intervalId = window.setInterval(checkIdle, CHECK_INTERVAL_MS)

    return () => {
      window.clearInterval(intervalId)
      document.removeEventListener('visibilitychange', checkIdle)
      for (const event of ACTIVITY_EVENTS) {
        window.removeEventListener(event, markActive)
      }
    }
  }, [enabled])
}
