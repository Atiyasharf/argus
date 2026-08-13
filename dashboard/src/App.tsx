import { Route, Routes } from 'react-router'
import NavBar from './components/NavBar'
import HomePage from './pages/HomePage'
import NewScanPage from './pages/NewScanPage'
import JobsPage from './pages/JobsPage'
import HistoryListPage from './pages/HistoryListPage'
import HistoryDetailPage from './pages/HistoryDetailPage'
import CustomPatternsPage from './pages/CustomPatternsPage'

export default function App() {
  return (
    <div className="min-h-full">
      <NavBar />
      <main className="mx-auto max-w-5xl px-6 py-8">
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/scan" element={<NewScanPage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/scans" element={<HistoryListPage />} />
          <Route path="/scans/:id" element={<HistoryDetailPage />} />
          <Route path="/patterns" element={<CustomPatternsPage />} />
        </Routes>
      </main>
    </div>
  )
}
