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
