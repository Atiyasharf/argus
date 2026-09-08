export type Confidence = 'low' | 'medium' | 'high'
export type Sensitivity = 'public' | 'internal' | 'confidential' | 'restricted'
export type ScanType = 'text' | 'file' | 'db' | 'db_discover' | 's3' | 's3_prefix' | 'folder' | 'folder_upload' | 'archive'
export type ScanMode = 'sync' | 'async'

export const POLICIES = ['default', 'banking', 'telecom', 'government', 'healthcare', 'eu-gdpr', 'uae-pdpl'] as const
export type PolicyName = (typeof POLICIES)[number]

/** GET /policies/packs - every shipped policies/*.yaml pack (Pakistani +
 * international samples), for the Standards page. `tiers` is the pack's
 * full detector_type -> sensitivity mapping, the same shape a custom
 * policy's `tiers` field already has. */
export interface PolicyPackInfo {
  name: string
  description: string
  tiers: Record<string, Sensitivity>
}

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
  /** Set only for db_discover matches - which table (or MongoDB collection)
   * this match came from, since a whole-database scan covers many at once. */
  table?: string
  /** Set only for folder matches - which file (relative to LOCAL_SCAN_ROOT)
   * this match came from, since a folder scan covers many files at once. */
  path?: string
}

/** A source item the scan couldn't cover - `key` for an S3 object
 * (s3_prefix), `table` for a database table/collection (db_discover), `path`
 * for a file under a scanned folder. Never more than one on the same entry. */
export interface SkippedObject {
  key?: string
  table?: string
  path?: string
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
  /** db_discover only - every table (or collection) actually scanned. */
  scanned_tables?: string[]
  /** folder only - the requested subpath (relative to LOCAL_SCAN_ROOT; "" means the whole root). */
  path?: string
  /** folder only - every file (relative to LOCAL_SCAN_ROOT) actually scanned. */
  scanned_paths?: string[]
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
  table?: string
  path?: string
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
  /** Keycloak login (email) if a token authenticated POST /scan, "api-key" for
   * the shared-key path, or null - either not yet migrated to require_role,
   * or an older row from before this column existed. */
  triggered_by: string | null
}

export interface ScanHistoryDetail extends ScanHistorySummary {
  matches: HistoryMatch[]
}

export interface TierCounts {
  restricted: number
  confidential: number
  internal: number
  public: number
}

/** One row per GET /data-map entry - a distinct source (a file, a database
 * table, an S3 object, or a file under a scanned local folder), not a scan.
 * `classification` is the *highest* tier ever observed for this source
 * across every scan that touched it, not just the most recent one - see
 * api/history.py's data_map() for why. A `db`/`db_discover` table named
 * "customers" and an `s3`/`s3_prefix` object at the same bucket+key both
 * merge into one row regardless of which scan type found them; two
 * *different* databases each having a table with the same name are
 * indistinguishable here (no DSN is ever persisted) and will also merge -
 * a known, accepted limitation, not a bug. `folder_upload` (browser folder
 * upload) and `archive` (a scanned .zip/.tar/.gz/.7z) both share `file`'s
 * source_kind rather than getting their own - an uploaded/in-archive file's
 * relative path is just as ephemeral an identity as a plain uploaded file's
 * name already is. */
export interface DataMapEntry {
  source_kind: 'file' | 'db_table' | 's3_object' | 'folder_file'
  source_key: string
  classification: Sensitivity
  last_scanned_at: string
  scan_count: number
  latest_scan_id: string
}

/** Aggregate counts from GET /scans/stats - computed server-side (COUNT(*)),
 * not derived from a fetched, 200-row-capped listScans() page. The top-level
 * fields are per-*scan* counts - each scan counted once, under its single
 * highest-tier match (engine/policy's overall_tier), so a 500-record file
 * with one restricted hit counts entirely as restricted there even if it
 * also has hundreds of lower-tier matches. `match_totals` counts individual
 * *matches* instead, regardless of which scan they came from or what that
 * scan's own rollup was - a different question, not a more-detailed version
 * of the same one. */
export interface ScanStats extends TierCounts {
  total: number
  match_totals: TierCounts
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

/** A third-party API key (api/integrations.py) - a third party (e.g. an
 * email server) authenticates its own calls to /scan* with this instead of
 * the shared X-API-Key, so scan_history.triggered_by can attribute a scan to
 * this integration by name, and it can be revoked independently without
 * rotating the shared key. `api_key` is populated by the API only once, on
 * creation - it's never stored server-side and never returned again. */
export interface Integration {
  id: string
  name: string
  created_at: string
  last_used_at: string | null
  revoked: boolean
}

/** A user-authored policy pack (api/custom_policies.py), alongside the
 * built-in packs in `POLICIES` below. `tiers` is a *partial*
 * detector-type -> sensitivity map - any detector type left out falls back
 * to the "default" pack's own tier for it, not to "restricted"; this is
 * what lets someone start from the baseline and only override what they
 * actually care about instead of filling in every detector type. */
export interface CustomPolicy {
  id: string
  name: string
  tiers: Partial<Record<string, Sensitivity>>
  created_at: string
}

export interface IntegrationCreated extends Integration {
  api_key: string
}

/** A recurring scan config (api/schedules.py) - fires on `interval_minutes`
 * via a Celery Beat poll, showing up as a normal job/history row each time
 * (see last_job_id). `config` holds the non-secret per-type fields (bucket/
 * key, bucket/prefix/max_objects, table/columns/limit); a db schedule's DSN
 * and a file schedule's uploaded bytes are never returned by the API - the
 * dashboard only ever writes them once, at creation. `last_run_status` means
 * "did the enqueue succeed", not "did the scan succeed" - check last_job_id
 * on the Jobs/History pages for the actual outcome. */
export type ScheduleScanType = 'db' | 'db_discover' | 's3' | 's3_prefix' | 'file' | 'folder'

/** A match flagged as a false positive (POST /false-positives) - structural
 * metadata only, same "no raw value" rule as HistoryMatch above. `match_index`
 * is the flagged match's position within its scan's `matches` array - the
 * only stable way to name a specific match, since matches carry no id. */
export interface FalsePositive {
  id: string
  scan_id: string
  match_index: number
  detector_type: string
  confidence: Confidence
  flagged_by: string | null
  created_at: string
}

/** GET /audit-log (api/audit.py, admin-only) - one row per admin write
 * action (pattern/policy/integration create-update-delete, backup download/
 * restore). `details` is deliberately small context only (a name, a scope,
 * a count) - never a pattern's regex or a policy's full tier map. */
export interface AuditLogEntry {
  id: string
  action: string
  resource_type: string
  resource_id: string | null
  actor: string | null
  details: Record<string, unknown>
  created_at: string
}

export interface ScheduledScan {
  id: string
  scan_type: ScheduleScanType
  policy: string
  interval_minutes: number
  enabled: boolean
  config: Record<string, unknown>
  filename: string | null
  last_run_at: string | null
  last_run_status: 'enqueued' | 'error' | null
  last_run_error: string | null
  last_job_id: string | null
  next_run_at: string
  created_at: string
}
