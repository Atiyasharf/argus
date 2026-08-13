export type Confidence = 'low' | 'medium' | 'high'
export type Sensitivity = 'public' | 'internal' | 'confidential' | 'restricted'
export type ScanType = 'text' | 'file' | 'db' | 's3' | 's3_prefix'
export type ScanMode = 'sync' | 'async'

export const POLICIES = ['default', 'banking', 'telecom', 'government', 'healthcare'] as const
export type PolicyName = (typeof POLICIES)[number]

export interface Match {
  type: string
  text: string
  start: number
  end: number
  confidence: Confidence
  sensitivity: Sensitivity
  column?: string
  row?: number
  key?: string
}

export interface SkippedObject {
  key: string
  reason: string
}

export interface ScanResult {
  scan_id: string
  policy: string
  classification: Sensitivity
  matches: Match[]
  filename?: string
  table?: string
  columns?: string[]
  rows_scanned?: number
  bucket?: string
  key?: string
  prefix?: string
  scanned_keys?: string[]
  skipped?: SkippedObject[]
  truncated?: boolean
}

/** The `result` field is only meaningful once `status` is "success" or
 * "failure" - while "pending"/"started" it's null. A "success" status means
 * the background task *ran to completion*, not that the scan found nothing
 * wrong - a task that caught an expected error (bad DSN, missing S3 key, ...)
 * still reports success with an `error` key inside `result`. */
export interface JobStatusResult {
  job_id: string
  status: string
  result: (ScanResult & { error?: string }) | { error: string } | null
}

/** Matches as persisted in scan history never carry the matched value itself -
 * only structural metadata - so this type deliberately has no `text` field. */
export interface HistoryMatch {
  type: string
  start: number
  end: number
  confidence: Confidence
  sensitivity: Sensitivity
  column?: string
  row?: number
  key?: string
}

export interface ScanHistorySummary {
  id: string
  scan_type: ScanType
  mode: ScanMode
  policy: string
  classification: Sensitivity
  match_count: number
  source: Record<string, unknown>
  created_at: string
}

export interface ScanHistoryDetail extends ScanHistorySummary {
  matches: HistoryMatch[]
}

/** A trimmed job status, as listed alongside every other submitted job - carries
 * classification/match_count on success, or an error string, but never the full
 * matches array (see GET /jobs in api/main.py). */
export interface JobSummary {
  job_id: string
  scan_type: ScanType
  policy: string
  source: Record<string, unknown>
  submitted_at: string
  status: string
  result: { classification?: Sensitivity; match_count?: number; error?: string } | null
  /** Set only when this job came from POST /jobs/{id}/retry - the job it replayed. */
  retried_from?: string | null
}

/** A user-defined regex detector (engine/detectors/custom.py), stored
 * server-side and applied to every future scan alongside the built-in
 * detectors. `pattern` runs under RE2 (not JavaScript's regex engine, not
 * Python's `re`) - guaranteed linear-time matching, but no lookahead/
 * lookbehind or backreferences, since those are exactly what makes a regex
 * vulnerable to catastrophic slowdown. */
export interface CustomPattern {
  id: string
  name: string
  pattern: string
  tier: Sensitivity
  enabled: boolean
  created_at: string
}
