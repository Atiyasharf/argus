import { useEffect, useState } from 'react'
import { Navigate, Outlet, Route, Routes } from 'react-router'
import { getMe } from './api'
import type { Me } from './types'
import Sidebar from './components/Sidebar'
import LoginPage from './pages/LoginPage'
import HomePage from './pages/HomePage'
import NewScanPage from './pages/NewScanPage'
import JobsPage from './pages/JobsPage'
import HistoryListPage from './pages/HistoryListPage'
import HistoryDetailPage from './pages/HistoryDetailPage'
import CustomPatternsPage from './pages/CustomPatternsPage'
import ReportsPage from './pages/ReportsPage'
import SchedulesPage from './pages/SchedulesPage'

// GET /auth/me reports one of three states (see api/auth.py's require_auth):
// a real logged-in session, the legacy shared API key, or "open" (no user
// account exists on this deployment yet, so nothing is required at all).
// Only a genuine 401 - not authenticated at all - sends the browser to
// /login; "open" is treated as authenticated-enough to render the app, which
// is what keeps a fresh install reachable with no login wall, matching the
// backend's own bootstrap rule.
function AppLayout() {
  const [me, setMe] = useState<Me | null>(null)
  const [unauthenticated, setUnauthenticated] = useState(false)

  useEffect(() => {
    let cancelled = false
    getMe()
      .then((result) => {
        if (!cancelled) setMe(result)
      })
      .catch(() => {
        if (!cancelled) setUnauthenticated(true)
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (unauthenticated) return <Navigate to="/login" replace />
  if (me === null) return null // brief in-flight check - avoid flashing the app shell before we know

  return (
    <div className="flex min-h-full">
      <Sidebar authMethod={me.auth_method} email={me.email} />
      <main className="min-w-0 flex-1 px-8 py-8">
        <div className="mx-auto max-w-6xl">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<AppLayout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/scan" element={<NewScanPage />} />
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/scans" element={<HistoryListPage />} />
        <Route path="/scans/:id" element={<HistoryDetailPage />} />
        <Route path="/patterns" element={<CustomPatternsPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/schedules" element={<SchedulesPage />} />
      </Route>
    </Routes>
  )
}
