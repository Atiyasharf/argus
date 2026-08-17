import { useState } from 'react'
import { getScan } from '../api'
import { exportSingleScanCsv, exportSingleScanPdf, type SingleScanReport } from '../lib/reportExport'
import type { ScanHistorySummary } from '../types'

function toReport(detail: Awaited<ReturnType<typeof getScan>>): SingleScanReport {
  return {
    id: detail.id,
    scanType: detail.scan_type,
    mode: detail.mode,
    policy: detail.policy,
    classification: detail.classification,
    source: detail.source,
    createdAt: detail.created_at,
    matches: detail.matches,
  }
}

export default function RowExportButtons({ scan }: { scan: ScanHistorySummary }) {
  const [loading, setLoading] = useState<'csv' | 'pdf' | null>(null)
  const [failed, setFailed] = useState(false)

  async function handle(kind: 'csv' | 'pdf') {
    setLoading(kind)
    setFailed(false)
    try {
      const report = toReport(await getScan(scan.id))
      if (kind === 'csv') exportSingleScanCsv(report, `argus-scan-${scan.id}`)
      else await exportSingleScanPdf(report, `argus-scan-${scan.id}`)
    } catch {
      setFailed(true)
    } finally {
      setLoading(null)
    }
  }

  return (
    <div className="flex items-center gap-1.5">
      <button
        type="button"
        onClick={() => handle('csv')}
        disabled={loading !== null}
        title="Download CSV report"
        className="rounded-md border border-[var(--border)] px-2 py-1 text-xs font-medium text-[var(--ink-muted)] transition-colors hover:bg-[var(--surface-sunken)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {loading === 'csv' ? '…' : 'CSV'}
      </button>
      <button
        type="button"
        onClick={() => handle('pdf')}
        disabled={loading !== null}
        title="Download PDF report"
        className="rounded-md border border-[var(--border)] px-2 py-1 text-xs font-medium text-[var(--ink-muted)] transition-colors hover:bg-[var(--surface-sunken)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {loading === 'pdf' ? '…' : 'PDF'}
      </button>
      {failed && <span className="text-xs text-[var(--tier-restricted)]">Failed</span>}
    </div>
  )
}
