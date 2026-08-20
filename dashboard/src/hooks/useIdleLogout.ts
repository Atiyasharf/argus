import { useEffect, useRef } from 'react'
import { keycloak } from '../keycloak'

const IDLE_TIMEOUT_MS = 5 * 60 * 1000

// Any interaction anywhere in the tab resets the clock - not just page
// navigation, since someone reading a long report without clicking
// shouldn't get logged out mid-read.
const ACTIVITY_EVENTS = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart', 'click'] as const

// Signs the user out after 5 minutes with no activity in the tab - separate
// from Keycloak's own token expiry/refresh, which on its own would keep a
// session alive indefinitely as long as the tab stays open, active or not.
// Only runs while actually authenticated (see App.tsx) - nothing to time out
// from an already-signed-out visitor, and initKeycloak() is guaranteed to
// have already resolved by the time `enabled` can be true, so no need to
// re-wait for it here the way the Sidebar's manual logout button does.
export function useIdleLogout(enabled: boolean): void {
  const timerRef = useRef<number | undefined>(undefined)

  useEffect(() => {
    if (!enabled) return

    function resetTimer() {
      window.clearTimeout(timerRef.current)
      timerRef.current = window.setTimeout(() => {
        keycloak.logout({ redirectUri: window.location.origin })
      }, IDLE_TIMEOUT_MS)
    }

    resetTimer()
    for (const event of ACTIVITY_EVENTS) {
      window.addEventListener(event, resetTimer, { passive: true })
    }

    return () => {
      window.clearTimeout(timerRef.current)
      for (const event of ACTIVITY_EVENTS) {
        window.removeEventListener(event, resetTimer)
      }
    }
  }, [enabled])
}
