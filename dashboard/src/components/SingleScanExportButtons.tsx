import { useState } from 'react'
import { exportSingleScanCsv, exportSingleScanPdf, type SingleScanReport } from '../lib/reportExport'

export default function SingleScanExportButtons({
  scan,
  filenamePrefix = 'argus-scan-report',
}: {
  scan: SingleScanReport
  filenamePrefix?: string
}) {
  const [generatingPdf, setGeneratingPdf] = useState(false)

  async function handlePdfClick() {
    setGeneratingPdf(true)
    try {
      await exportSingleScanPdf(scan, filenamePrefix)
    } finally {
      setGeneratingPdf(false)
    }
  }

  return (
    <div className="flex shrink-0 gap-2">
      <button
        type="button"
        onClick={() => exportSingleScanCsv(scan, filenamePrefix)}
        className="rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)]"
      >
        Download CSV
      </button>
      <button
        type="button"
        disabled={generatingPdf}
        onClick={handlePdfClick}
        className="rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {generatingPdf ? 'Preparing…' : 'Download PDF'}
      </button>
    </div>
  )
}
