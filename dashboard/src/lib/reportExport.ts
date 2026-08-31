import type { Confidence, ScanHistorySummary, Sensitivity } from '../types'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export interface ReportMatch {
  type: string
  text?: string
  start: number
  end: number
  confidence: Confidence
  sensitivity: Sensitivity
  column?: string
  row?: number
  key?: string
  table?: string
  path?: string
}

export interface SingleScanReport {
  id: string
  scanType: string
  mode: string
  policy: string
  classification: Sensitivity
  source: Record<string, unknown>
  createdAt?: string
  matches: ReportMatch[]
}

export function describeReportSource(source: Record<string, unknown>): string {
  if (typeof source.filename === 'string') return source.filename
  if (typeof source.bucket === 'string' && typeof source.key === 'string') return `s3://${source.bucket}/${source.key}`
  if (typeof source.bucket === 'string' && typeof source.prefix === 'string') return `s3://${source.bucket}/${source.prefix}*`
  if (Array.isArray(source.scanned_tables)) return `${source.scanned_tables.length} table(s) (whole-database discovery)`
  if (Array.isArray(source.scanned_paths)) return `${source.scanned_paths.length} file(s) (folder: ${source.path || '/'})`
  if (typeof source.table === 'string') return String(source.table)
  return '—'
}

function matchLocation(m: ReportMatch): string {
  if (m.table !== undefined) return `${m.table} · ${m.column ?? '—'} · row ${m.row}`
  if (m.column !== undefined) return `${m.column} · row ${m.row}`
  if (m.path !== undefined) return m.path
  if (m.key !== undefined) return m.key
  return '—'
}

function matchDetailRow(m: ReportMatch): string[] {
  return [m.type, m.text ?? '—', `${m.start}–${m.end}`, matchLocation(m), m.confidence, m.sensitivity]
}

const MATCH_HEAD = ['Type', 'Value', 'Span', 'Location', 'Confidence', 'Sensitivity']

function tierCountsOfMatches(matches: ReportMatch[]): Record<Sensitivity, number> {
  return TIERS.reduce(
    (acc, tier) => {
      acc[tier] = matches.filter((m) => m.sensitivity === tier).length
      return acc
    },
    {} as Record<Sensitivity, number>,
  )
}

export function exportSingleScanCsv(scan: SingleScanReport, filenamePrefix = 'argus-scan-report') {
  const tierCounts = tierCountsOfMatches(scan.matches)

  let csv = 'Scan report\r\n'
  csv += csvRow(['Scan ID', scan.id])
  csv += csvRow(['Type', scan.scanType])
  csv += csvRow(['Mode', scan.mode])
  csv += csvRow(['Policy', scan.policy])
  csv += csvRow(['Source', describeReportSource(scan.source)])
  csv += csvRow(['Classification', capitalize(scan.classification)])
  if (scan.createdAt) csv += csvRow(['Date', new Date(scan.createdAt).toLocaleString()])
  csv += csvRow(['Total matches', String(scan.matches.length)])
  csv += '\r\n'

  csv += 'Matches by sensitivity\r\n'
  csv += csvRow(['Tier', 'Count'])
  for (const tier of TIERS) csv += csvRow([capitalize(tier), String(tierCounts[tier])])
  csv += '\r\n'

  csv += 'Matches\r\n'
  csv += csvRow(MATCH_HEAD)
  for (const m of scan.matches) csv += csvRow(matchDetailRow(m))

  triggerDownload(`${filenamePrefix}.csv`, new Blob([csv], { type: 'text/csv;charset=utf-8;' }))
}

// Lazy-loaded for the same reason as exportScansPdf below - jsPDF's transitive
// deps only need to be downloaded by visitors who actually export a PDF.
export async function exportSingleScanPdf(scan: SingleScanReport, filenamePrefix = 'argus-scan-report') {
  const [{ jsPDF }, { default: autoTable }] = await Promise.all([import('jspdf'), import('jspdf-autotable')])

  const tierCounts = tierCountsOfMatches(scan.matches)

  const doc = new jsPDF()
  doc.setFontSize(16)
  doc.text('Argus — Scan Report', 14, 18)
  doc.setFontSize(10)
  doc.setTextColor(120)
  doc.text(
    `${scan.createdAt ? new Date(scan.createdAt).toLocaleString() : new Date().toLocaleString()} · ${describeReportSource(scan.source)}`,
    14,
    25,
  )
  doc.setTextColor(0)

  autoTable(doc, {
    startY: 32,
    body: [
      ['Scan ID', scan.id],
      ['Type', scan.scanType],
      ['Mode', scan.mode],
      ['Policy', scan.policy],
      ['Classification', capitalize(scan.classification)],
      ...TIERS.filter((t) => tierCounts[t] > 0).map((t) => [`${capitalize(t)} matches`, String(tierCounts[t])]),
      ['Total matches', String(scan.matches.length)],
    ],
    theme: 'plain',
    styles: { fontSize: 9 },
  })

  const summaryY = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY

  autoTable(doc, {
    startY: summaryY + 8,
    head: [MATCH_HEAD],
    body: scan.matches.map(matchDetailRow),
    theme: 'striped',
    headStyles: { fillColor: [15, 107, 60] },
    styles: { fontSize: 8 },
  })

  doc.save(`${filenamePrefix}.pdf`)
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
