import { Route, Routes } from 'react-router'
import Sidebar from './components/Sidebar'
import HomePage from './pages/HomePage'
import NewScanPage from './pages/NewScanPage'
import JobsPage from './pages/JobsPage'
import HistoryListPage from './pages/HistoryListPage'
import HistoryDetailPage from './pages/HistoryDetailPage'
import CustomPatternsPage from './pages/CustomPatternsPage'
import ReportsPage from './pages/ReportsPage'

export default function App() {
  return (
    <div className="flex min-h-full">
      <Sidebar />
      <main className="min-w-0 flex-1 px-8 py-8">
        <div className="mx-auto max-w-6xl">
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/scan" element={<NewScanPage />} />
            <Route path="/jobs" element={<JobsPage />} />
            <Route path="/scans" element={<HistoryListPage />} />
            <Route path="/scans/:id" element={<HistoryDetailPage />} />
            <Route path="/patterns" element={<CustomPatternsPage />} />
            <Route path="/reports" element={<ReportsPage />} />
          </Routes>
        </div>
      </main>
    </div>
  )
}
