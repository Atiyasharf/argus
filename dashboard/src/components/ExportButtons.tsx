import { useState } from 'react'
import { exportScansCsv, exportScansPdf } from '../lib/reportExport'
import type { ScanHistorySummary } from '../types'

export default function ExportButtons({
  scans,
  filenamePrefix = 'argus-report',
}: {
  scans: ScanHistorySummary[]
  filenamePrefix?: string
}) {
  const [generatingPdf, setGeneratingPdf] = useState(false)
  const disabled = scans.length === 0

  async function handlePdfClick() {
    setGeneratingPdf(true)
    try {
      await exportScansPdf(scans, filenamePrefix)
    } finally {
      setGeneratingPdf(false)
    }
  }

  return (
    <div className="flex gap-2">
      <button
        type="button"
        disabled={disabled}
        onClick={() => exportScansCsv(scans, filenamePrefix)}
        className="rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        Export CSV
      </button>
      <button
        type="button"
        disabled={disabled || generatingPdf}
        onClick={handlePdfClick}
        className="rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {generatingPdf ? 'Preparing…' : 'Export PDF'}
      </button>
    </div>
  )
}
