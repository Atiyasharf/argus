import { useEffect, useState } from 'react'
import { Navigate, Outlet, Route, Routes } from 'react-router'
import { currentEmail, hasRole, initKeycloak } from './keycloak'
import Sidebar from './components/Sidebar'
import HomePage from './pages/HomePage'
import NewScanPage from './pages/NewScanPage'
import JobsPage from './pages/JobsPage'
import HistoryListPage from './pages/HistoryListPage'
import HistoryDetailPage from './pages/HistoryDetailPage'
import FalsePositivesPage from './pages/FalsePositivesPage'
import AuditLogPage from './pages/AuditLogPage'
import CustomPatternsPage from './pages/CustomPatternsPage'
import StandardsPage from './pages/StandardsPage'
import ReportsPage from './pages/ReportsPage'
import DataMapPage from './pages/DataMapPage'
import SchedulesPage from './pages/SchedulesPage'
import IntegrationsPage from './pages/IntegrationsPage'
import CustomPoliciesPage from './pages/CustomPoliciesPage'
import SettingsPage from './pages/SettingsPage'
import LoginRedirectPage from './pages/LoginRedirectPage'
import { useIdleLogout } from './hooks/useIdleLogout'

// The dashboard itself now requires a signed-in Keycloak session to be
// visible at all - a deliberate change from this project's earlier
// "open by default" dashboard (API endpoints without their own auth
// configured are a separate, unchanged story - see api/auth.py). "checking"
// exists so an already-signed-in visitor doesn't get bounced to /login for
// the brief moment check-sso is still resolving.
type AuthStatus = 'checking' | 'authenticated' | 'unauthenticated'

// Passed down to routed pages (e.g. SettingsPage) via <Outlet context>,
// since Sidebar gets these as direct props but nested routes can't reach
// AppLayout's props any other way.
export type AuthContext = { email: string | null; isAdmin: boolean }

function AppLayout() {
  const [auth, setAuth] = useState<{ status: AuthStatus; email: string | null; isAdmin: boolean }>({
    status: 'checking',
    email: null,
    isAdmin: false,
  })

  useEffect(() => {
    let cancelled = false
    initKeycloak().then((authenticated) => {
      if (!cancelled) {
        setAuth({
          status: authenticated ? 'authenticated' : 'unauthenticated',
          email: authenticated ? currentEmail() : null,
          isAdmin: authenticated && hasRole('admin'),
        })
      }
    })
    return () => {
      cancelled = true
    }
  }, [])

  useIdleLogout(auth.status === 'authenticated')

  if (auth.status === 'checking') return null // brief in-flight check-sso - avoid flashing the dashboard before we know
  if (auth.status === 'unauthenticated') return <Navigate to="/login" replace />

  return (
    <div className="flex min-h-full">
      <Sidebar authenticated email={auth.email} isAdmin={auth.isAdmin} />
      <main className="min-w-0 flex-1 px-8 py-8">
        <div className="mx-auto max-w-6xl">
          <Outlet context={{ email: auth.email, isAdmin: auth.isAdmin } satisfies AuthContext} />
        </div>
      </main>
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/scan" element={<NewScanPage />} />
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/scans" element={<HistoryListPage />} />
        <Route path="/scans/:id" element={<HistoryDetailPage />} />
        <Route path="/false-positives" element={<FalsePositivesPage />} />
        <Route path="/audit-log" element={<AuditLogPage />} />
        <Route path="/patterns" element={<CustomPatternsPage />} />
        <Route path="/standards" element={<StandardsPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/data-map" element={<DataMapPage />} />
        <Route path="/schedules" element={<SchedulesPage />} />
        <Route path="/integrations" element={<IntegrationsPage />} />
        <Route path="/policies" element={<CustomPoliciesPage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Route>
      {/* Outside AppLayout - no Sidebar/shell needed for a page whose only
          job is to immediately redirect to Keycloak's own hosted login form. */}
      <Route path="/login" element={<LoginRedirectPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
