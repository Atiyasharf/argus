import type { ScanHistorySummary, Sensitivity } from '../types'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

function summarizeSource(row: ScanHistorySummary): string {
  const s = row.source
  if (typeof s.filename === 'string') return s.filename
  if (typeof s.bucket === 'string' && typeof s.key === 'string') return `s3://${s.bucket}/${s.key}`
  if (typeof s.bucket === 'string' && typeof s.prefix === 'string') return `s3://${s.bucket}/${s.prefix}*`
  if (typeof s.table === 'string') return s.table
  return '—'
}

function tierCountsOf(scans: ScanHistorySummary[]): Record<Sensitivity, number> {
  return TIERS.reduce(
    (acc, tier) => {
      acc[tier] = scans.filter((s) => s.classification === tier).length
      return acc
    },
    {} as Record<Sensitivity, number>,
  )
}

function detailRow(row: ScanHistorySummary): string[] {
  return [
    new Date(row.created_at).toLocaleString(),
    row.scan_type,
    row.mode,
    summarizeSource(row),
    row.policy,
    String(row.match_count),
    row.classification,
  ]
}

const DETAIL_HEAD = ['When', 'Type', 'Mode', 'Source', 'Policy', 'Matches', 'Classification']

function csvEscape(value: string): string {
  return /[",\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value
}

function csvRow(cells: string[]): string {
  return cells.map(csvEscape).join(',') + '\r\n'
}

function triggerDownload(filename: string, blob: Blob) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

export function exportScansCsv(scans: ScanHistorySummary[], filenamePrefix = 'argus-report') {
  const total = scans.length
  const tierCounts = tierCountsOf(scans)

  let csv = 'Summary\r\n'
  csv += csvRow(['Tier', 'Count', 'Percent'])
  for (const tier of TIERS) {
    const pct = total > 0 ? `${Math.round((tierCounts[tier] / total) * 100)}%` : '0%'
    csv += csvRow([capitalize(tier), String(tierCounts[tier]), pct])
  }
  csv += csvRow(['Total', String(total), '100%'])
  csv += '\r\n'

  csv += 'Detail\r\n'
  csv += csvRow(DETAIL_HEAD)
  for (const row of scans) csv += csvRow(detailRow(row))

  triggerDownload(`${filenamePrefix}.csv`, new Blob([csv], { type: 'text/csv;charset=utf-8;' }))
}

// jsPDF pulls in html2canvas/dompurify as transitive deps (~700KB) - loaded
// lazily here so PDF generation doesn't bloat the main bundle every visitor
// downloads, only the ones who actually click "Export PDF".
export async function exportScansPdf(scans: ScanHistorySummary[], filenamePrefix = 'argus-report') {
  const [{ jsPDF }, { default: autoTable }] = await Promise.all([import('jspdf'), import('jspdf-autotable')])

  const total = scans.length
  const tierCounts = tierCountsOf(scans)

  const doc = new jsPDF()
  doc.setFontSize(16)
  doc.text('Argus — Scan Report', 14, 18)
  doc.setFontSize(10)
  doc.setTextColor(120)
  doc.text(`Generated ${new Date().toLocaleString()} · ${total} scan${total === 1 ? '' : 's'}`, 14, 25)
  doc.setTextColor(0)

  autoTable(doc, {
    startY: 32,
    head: [['Tier', 'Count', 'Percent']],
    body: TIERS.map((tier) => [
      capitalize(tier),
      String(tierCounts[tier]),
      total > 0 ? `${Math.round((tierCounts[tier] / total) * 100)}%` : '0%',
    ]),
    theme: 'grid',
    headStyles: { fillColor: [15, 107, 60] },
    styles: { fontSize: 9 },
  })

  const finalY = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY

  autoTable(doc, {
    startY: finalY + 10,
    head: [DETAIL_HEAD],
    body: scans.map(detailRow),
    theme: 'striped',
    headStyles: { fillColor: [15, 107, 60] },
    styles: { fontSize: 8 },
  })

  doc.save(`${filenamePrefix}.pdf`)
}
