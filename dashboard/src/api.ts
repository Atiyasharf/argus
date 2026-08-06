import type { ScanHistoryDetail, ScanHistorySummary, ScanResult, ScanType } from './types'

const BASE = '/api'

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, init)
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const body = await response.json()
      if (typeof body?.detail === 'string') detail = body.detail
    } catch {
      // response wasn't JSON - fall back to the status line above
    }
    throw new ApiError(detail)
  }
  return response.json() as Promise<T>
}

export function submitTextScan(text: string, policy: string): Promise<ScanResult> {
  return request<ScanResult>(`/scan?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  })
}

export function submitFileScan(file: File, policy: string): Promise<ScanResult> {
  const formData = new FormData()
  formData.append('file', file)
  return request<ScanResult>(`/scan/file?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    body: formData,
  })
}

export function submitDbScan(
  params: { dsn: string; table: string; columns?: string[]; limit?: number },
  policy: string,
): Promise<ScanResult> {
  return request<ScanResult>(`/scan/db?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      dsn: params.dsn,
      table: params.table,
      columns: params.columns && params.columns.length > 0 ? params.columns : undefined,
      limit: params.limit,
    }),
  })
}

export function submitS3Scan(bucket: string, key: string, policy: string): Promise<ScanResult> {
  return request<ScanResult>(`/scan/s3?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ bucket, key }),
  })
}

export function listScans(options: { limit?: number; scanType?: ScanType | 'all' } = {}): Promise<ScanHistorySummary[]> {
  const params = new URLSearchParams()
  params.set('limit', String(options.limit ?? 50))
  if (options.scanType && options.scanType !== 'all') params.set('scan_type', options.scanType)
  return request<{ scans: ScanHistorySummary[] }>(`/scans?${params.toString()}`).then((body) => body.scans)
}

export function getScan(id: string): Promise<ScanHistoryDetail> {
  return request<ScanHistoryDetail>(`/scans/${encodeURIComponent(id)}`)
}
