import { useEffect } from 'react'
import { initKeycloak, keycloak } from '../keycloak'

// A stable, bookmarkable /login URL - Keycloak itself hosts the actual login
// form (no fixed URL for that exists, since keycloak-js generates a fresh
// PKCE challenge on every attempt), so this page's only job is to kick off
// that redirect immediately on load.
//
// redirectUri is pinned to "/" (Home), not left to default to this page's
// own URL - nothing on /login ever calls keycloak.init(), so a default
// same-page redirectUri would send Keycloak's callback (?code=&state=...)
// straight back here unprocessed, and this effect would just fire keycloak.
// login() again on the fresh page load - an infinite silent redirect loop
// whenever an SSO session already exists. Home's AppLayout already calls
// initKeycloak() on mount, which is what actually consumes the callback and
// completes the session.
//
// initKeycloak() must resolve before .login() is called at all - keycloak-js
// doesn't fully wire up its instance methods until init() has run; calling
// .login() first throws "Cannot read properties of undefined" instead of
// redirecting. This page never mounts AppLayout (no Sidebar needed for a
// pure redirect), so nothing else on this route calls init() first.
export default function LoginRedirectPage() {
  useEffect(() => {
    initKeycloak().then(() => {
      keycloak.login({ redirectUri: `${window.location.origin}/` })
    })
  }, [])

  return (
    <div className="flex min-h-screen items-center justify-center text-sm text-[var(--ink-muted)]">
      Redirecting to sign in…
    </div>
  )
}
