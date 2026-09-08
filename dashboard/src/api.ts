import type {
  AuditLogEntry,
  CustomPattern,
  CustomPolicy,
  DataMapEntry,
  FalsePositive,
  Integration,
  IntegrationCreated,
  JobStatusResult,
  JobSummary,
  PolicyPackInfo,
  ScanHistoryDetail,
  ScanHistorySummary,
  ScanResult,
  ScanStats,
  ScanType,
  ScheduledScan,
} from './types'
import { keycloak } from './keycloak'

const BASE = '/api'

// The API only enforces a key when the server has one configured (API_KEY
// env var) - see api/auth.py. Stored in localStorage rather than baked into
// the build so an operator can set/rotate it without rebuilding the
// container; this is a single shared key for the deployment, not a
// per-user secret, so browser-visible storage is an acceptable tradeoff for
// the simplicity it buys.
const API_KEY_STORAGE_KEY = 'argus_api_key'

export function getApiKey(): string {
  return localStorage.getItem(API_KEY_STORAGE_KEY) ?? ''
}

export function setApiKey(key: string): void {
  if (key) localStorage.setItem(API_KEY_STORAGE_KEY, key)
  else localStorage.removeItem(API_KEY_STORAGE_KEY)
}

export class ApiError extends Error {}

// Bypasses request()'s JSON/error-detail handling - /health never requires
// auth (api/auth.py exempts it) and a reachability check only needs a
// boolean, not parsed response bodies.
export async function checkHealth(): Promise<boolean> {
  try {
    const response = await fetch(`${BASE}/health`)
    return response.ok
  } catch {
    return false
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  const apiKey = getApiKey()
  if (apiKey) headers.set('X-API-Key', apiKey)
  if (keycloak.token) headers.set('Authorization', `Bearer ${keycloak.token}`)

  const response = await fetch(`${BASE}${path}`, { ...init, headers })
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

interface JobRef {
  job_id: string
}

export function submitFileScanAsync(file: File, policy: string): Promise<JobRef> {
  const formData = new FormData()
  formData.append('file', file)
  return request<JobRef>(`/scan/file/async?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    body: formData,
  })
}

export function submitDbScanAsync(
  params: { dsn: string; table: string; columns?: string[]; limit?: number },
  policy: string,
): Promise<JobRef> {
  return request<JobRef>(`/scan/db/async?policy=${encodeURIComponent(policy)}`, {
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

export function submitS3ScanAsync(bucket: string, key: string, policy: string): Promise<JobRef> {
  return request<JobRef>(`/scan/s3/async?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ bucket, key }),
  })
}

export function submitS3PrefixScan(
  bucket: string,
  prefix: string,
  maxObjects: number | undefined,
  policy: string,
): Promise<JobRef> {
  return request<JobRef>(`/scan/s3/prefix/async?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ bucket, prefix, max_objects: maxObjects }),
  })
}

export function submitDbDiscoverScan(
  dsn: string,
  maxTables: number | undefined,
  limit: number | undefined,
  policy: string,
): Promise<JobRef> {
  return request<JobRef>(`/scan/db/discover/async?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dsn, max_tables: maxTables, limit }),
  })
}

export function submitFolderScan(path: string, maxFiles: number | undefined, policy: string): Promise<JobRef> {
  return request<JobRef>(`/scan/folder/async?policy=${encodeURIComponent(policy)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path, max_files: maxFiles }),
  })
}

// The browser-upload alternative to submitFolderScan - no server-side
// LOCAL_SCAN_ROOT needed. `files` comes straight from a
// <input webkitdirectory multiple> selection; each File's own
// webkitRelativePath (e.g. "myfolder/sub/file.txt") is passed as the
// multipart filename so the server sees the same relative path the browser
// showed the user, not just a flat list of basenames.
export function submitFolderUploadScan(files: File[], maxFiles: number | undefined, policy: string): Promise<JobRef> {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file, file.webkitRelativePath || file.name)
  }
  const params = new URLSearchParams({ policy })
  if (maxFiles) params.set('max_files', String(maxFiles))
  return request<JobRef>(`/scan/folder-upload/async?${params.toString()}`, {
    method: 'POST',
    body: formData,
  })
}

// Scans every file inside an uploaded archive (.zip/.tar/.tar.gz/.tgz/.gz/.7z)
// - a single-file upload, unlike submitFolderUploadScan's multi-file one.
export function submitArchiveScan(file: File, maxFiles: number | undefined, policy: string): Promise<JobRef> {
  const formData = new FormData()
  formData.append('file', file)
  const params = new URLSearchParams({ policy })
  if (maxFiles) params.set('max_files', String(maxFiles))
  return request<JobRef>(`/scan/archive/async?${params.toString()}`, {
    method: 'POST',
    body: formData,
  })
}

export function getJob(jobId: string): Promise<JobStatusResult> {
  return request<JobStatusResult>(`/jobs/${encodeURIComponent(jobId)}`)
}

export function listJobs(limit = 50): Promise<JobSummary[]> {
  return request<{ jobs: JobSummary[] }>(`/jobs?limit=${limit}`).then((body) => body.jobs)
}

export function retryJob(jobId: string): Promise<{ job_id: string; retried_from: string }> {
  return request<{ job_id: string; retried_from: string }>(`/jobs/${encodeURIComponent(jobId)}/retry`, {
    method: 'POST',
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

// Aggregate counts (COUNT(*) server-side), not derived from listScans - that
// endpoint caps `limit` at 200, so a total/tier-breakdown built from a
// fetched page's length would stop growing and skew once real scan history
// passed 200 rows.
export function getScanStats(): Promise<ScanStats> {
  return request<ScanStats>('/scans/stats')
}

export function getDataMap(limit = 200): Promise<DataMapEntry[]> {
  return request<{ sources: DataMapEntry[] }>(`/data-map?limit=${limit}`).then((body) => body.sources)
}

export function deleteScan(id: string): Promise<{ deleted: boolean; id: string }> {
  return request<{ deleted: boolean; id: string }>(`/scans/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function flagFalsePositive(scanId: string, matchIndex: number): Promise<FalsePositive> {
  return request<FalsePositive>('/false-positives', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scan_id: scanId, match_index: matchIndex }),
  })
}

export function listFalsePositives(limit = 50): Promise<FalsePositive[]> {
  return request<{ false_positives: FalsePositive[] }>(`/false-positives?limit=${limit}`).then(
    (body) => body.false_positives,
  )
}

export function listAuditLog(limit = 50): Promise<AuditLogEntry[]> {
  return request<{ entries: AuditLogEntry[] }>(`/audit-log?limit=${limit}`).then((body) => body.entries)
}

export function listPatterns(): Promise<CustomPattern[]> {
  return request<{ patterns: CustomPattern[] }>('/patterns').then((body) => body.patterns)
}

export function createPattern(name: string, pattern: string, tier: string): Promise<CustomPattern> {
  return request<CustomPattern>('/patterns', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, pattern, tier }),
  })
}

export function updatePattern(
  id: string,
  updates: { name?: string; pattern?: string; tier?: string; enabled?: boolean },
): Promise<CustomPattern> {
  return request<CustomPattern>(`/patterns/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  })
}

export function deletePattern(id: string): Promise<{ deleted: boolean; id: string }> {
  return request<{ deleted: boolean; id: string }>(`/patterns/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function listSchedules(): Promise<ScheduledScan[]> {
  return request<{ schedules: ScheduledScan[] }>('/schedules').then((body) => body.schedules)
}

export function createSchedule(params: {
  scanType: 'db' | 'db_discover' | 's3' | 's3_prefix' | 'folder'
  policy: string
  intervalMinutes: number
  bucket?: string
  key?: string
  prefix?: string
  maxObjects?: number
  dsn?: string
  table?: string
  columns?: string[]
  limit?: number
  maxTables?: number
  path?: string
  maxFiles?: number
}): Promise<ScheduledScan> {
  return request<ScheduledScan>('/schedules', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      scan_type: params.scanType,
      policy: params.policy,
      interval_minutes: params.intervalMinutes,
      bucket: params.bucket,
      key: params.key,
      prefix: params.prefix,
      max_objects: params.maxObjects,
      dsn: params.dsn,
      table: params.table,
      columns: params.columns && params.columns.length > 0 ? params.columns : undefined,
      limit: params.limit,
      max_tables: params.maxTables,
      path: params.path,
      max_files: params.maxFiles,
    }),
  })
}

export function createFileSchedule(file: File, policy: string, intervalMinutes: number): Promise<ScheduledScan> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('policy', policy)
  formData.append('interval_minutes', String(intervalMinutes))
  return request<ScheduledScan>('/schedules/file', { method: 'POST', body: formData })
}

export function updateSchedule(
  id: string,
  updates: { enabled?: boolean; interval_minutes?: number },
): Promise<ScheduledScan> {
  return request<ScheduledScan>(`/schedules/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  })
}

export function deleteSchedule(id: string): Promise<{ deleted: boolean; id: string }> {
  return request<{ deleted: boolean; id: string }>(`/schedules/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function createIntegration(name: string): Promise<IntegrationCreated> {
  return request<IntegrationCreated>('/integrations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
}

export function listIntegrations(): Promise<Integration[]> {
  return request<{ integrations: Integration[] }>('/integrations').then((body) => body.integrations)
}

export function revokeIntegration(id: string): Promise<{ revoked: boolean; id: string }> {
  return request<{ revoked: boolean; id: string }>(`/integrations/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function createPolicy(name: string, tiers: Record<string, string>): Promise<CustomPolicy> {
  return request<CustomPolicy>('/policies', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, tiers }),
  })
}

export function listPolicies(): Promise<CustomPolicy[]> {
  return request<{ policies: CustomPolicy[] }>('/policies').then((body) => body.policies)
}

export function updatePolicy(
  id: string,
  updates: { name?: string; tiers?: Record<string, string> },
): Promise<CustomPolicy> {
  return request<CustomPolicy>(`/policies/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  })
}

export function deletePolicy(id: string): Promise<{ deleted: boolean; id: string }> {
  return request<{ deleted: boolean; id: string }>(`/policies/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function getDetectorTypes(): Promise<string[]> {
  return request<{ detector_types: string[] }>('/policies/detector-types').then((body) => body.detector_types)
}

export function listPolicyPacks(): Promise<PolicyPackInfo[]> {
  return request<{ packs: PolicyPackInfo[] }>('/policies/packs').then((body) => body.packs)
}

export type BackupScope = 'all' | 'scans' | 'policies'

// Triggers a browser download rather than returning the JSON to the caller -
// request() already parses+returns response bodies, but a backup's only use
// is being saved to disk, and reusing request() would need callers to
// separately turn the result back into a Blob and an <a download> click
// anyway. Filename mirrors what the server would set via Content-Disposition
// (not read back here - fetch requires a CORS-exposed header for that, not
// worth adding for a same-origin download).
export async function downloadBackup(scope: BackupScope): Promise<void> {
  const data = await request<Record<string, unknown>>(`/backup?scope=${scope}`)
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `argus-backup-${scope}-${new Date().toISOString().slice(0, 10)}.json`
  link.click()
  URL.revokeObjectURL(url)
}

// A real pg_dump (gzip-compressed SQL), not JSON - bypasses request() (which
// always parses the body as JSON) and reads the response as a Blob instead.
export async function downloadDatabaseBackup(): Promise<void> {
  const headers = new Headers()
  const apiKey = getApiKey()
  if (apiKey) headers.set('X-API-Key', apiKey)
  if (keycloak.token) headers.set('Authorization', `Bearer ${keycloak.token}`)

  const response = await fetch(`${BASE}/backup/database`, { headers })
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

  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `argus-db-backup-${new Date().toISOString().slice(0, 10)}.sql.gz`
  link.click()
  URL.revokeObjectURL(url)
}

export interface RestoreItemResult {
  created: number
  skipped: number
  errors: string[]
}

export interface RestoreBackupResult {
  patterns: RestoreItemResult
  policies: RestoreItemResult
}

// Restores only custom patterns/policies from a previously downloaded JSON
// backup - see api/backup.py's import_backup for why scans/schedules/
// integrations aren't part of this (audit trail, and secrets that never
// made it into the export, respectively).
export function restoreBackup(file: File): Promise<RestoreBackupResult> {
  const formData = new FormData()
  formData.append('file', file)
  return request<RestoreBackupResult>('/backup/restore', { method: 'POST', body: formData })
}
