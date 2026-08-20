import { useEffect, useRef } from 'react'
import { keycloak } from '../keycloak'

const IDLE_TIMEOUT_MS = 5 * 60 * 1000

// Checked far more often than the idle timeout itself so the actual
// logout happens close to the 5-minute mark, not just "eventually."
const CHECK_INTERVAL_MS = 15 * 1000

// Any interaction anywhere in the tab resets the clock - not just page
// navigation, since someone reading a long report without clicking
// shouldn't get logged out mid-read.
const ACTIVITY_EVENTS = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart', 'click'] as const

// Signs the user out after 5 minutes with no activity in the tab - separate
// from Keycloak's own token expiry/refresh, which on its own would keep a
// session alive indefinitely as long as the tab stays open, active or not.
//
// Tracks a last-activity timestamp + polls it, rather than a single
// window.setTimeout(..., 5 minutes) - a long setTimeout is exactly the case
// browsers throttle hardest in a backgrounded tab (Chrome can clamp it to
// fire far later than scheduled once the tab isn't focused), and "not
// touching anything for 5 minutes" very often means the tab got backgrounded
// (switched away from), not just sat there in the foreground untouched. The
// visibilitychange check below catches the elapsed idle time immediately
// when the tab regains focus, instead of waiting on a possibly-delayed timer.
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
      if (Date.now() - lastActivityRef.current >= IDLE_TIMEOUT_MS) {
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
