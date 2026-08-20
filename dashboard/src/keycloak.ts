import Keycloak from 'keycloak-js'

// Browser-facing Keycloak URL - distinct from the api/worker containers'
// KEYCLOAK_URL env var (see api/config.py), which is the internal
// container-to-container address. docker-compose.dev.yml maps Keycloak's
// 8080 straight through to the host, so the same origin the browser already
// uses for everything else works here unmodified.
export const keycloak = new Keycloak({
  url: 'http://localhost:8080',
  realm: 'argus',
  clientId: 'argus-dashboard',
})

let initPromise: Promise<boolean> | null = null

// check-sso (not login-required) picks up an existing Keycloak session
// without forcing a redirect - the dashboard stays fully reachable with no
// sign-in at all, matching local dev's "open by default" behavior. Only
// POST /scan (require_role("admin")) actually needs a token; every other
// endpoint keeps working via the shared API key or no auth at all.
export function initKeycloak(): Promise<boolean> {
  if (!initPromise) {
    initPromise = keycloak.init({ onLoad: 'check-sso', pkceMethod: 'S256' }).catch(() => false)
  }
  return initPromise
}

export function currentEmail(): string | null {
  const parsed = keycloak.tokenParsed as { email?: string } | undefined
  return parsed?.email ?? null
}

export function hasRole(role: string): boolean {
  const parsed = keycloak.tokenParsed as { realm_access?: { roles?: string[] } } | undefined
  return parsed?.realm_access?.roles?.includes(role) ?? false
}
