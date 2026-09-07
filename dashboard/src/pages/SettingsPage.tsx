import { useRef, useState } from 'react'
import { useOutletContext } from 'react-router'
import {
  ApiError,
  downloadBackup,
  downloadDatabaseBackup,
  getApiKey,
  restoreBackup,
  setApiKey,
  type BackupScope,
  type RestoreBackupResult,
} from '../api'
import { getIdleTimeoutMinutes, setIdleTimeoutMinutes, IDLE_TIMEOUT_OPTIONS_MINUTES } from '../hooks/useIdleLogout'
import { useTheme } from '../hooks/useTheme'
import type { AuthContext } from '../App'

type BackupKind = BackupScope | 'database'

const BACKUP_OPTIONS: Array<{ kind: BackupKind; label: string; description: string }> = [
  { kind: 'all', label: 'Full backup', description: 'Scans, custom patterns, custom policies, integrations, and scheduled scans (JSON).' },
  { kind: 'scans', label: 'Scan history', description: 'Every recorded scan (matches metadata only — never matched text).' },
  { kind: 'policies', label: 'Custom patterns & policies', description: 'Just your custom classifier patterns and custom policy packs.' },
  { kind: 'database', label: 'Full database dump', description: 'A restorable pg_dump of the whole database, for disaster recovery or moving hosts.' },
]

const cardClass = 'flex flex-col gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm'
const labelClass = 'text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase'
const inputClass =
  'w-full max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

export default function SettingsPage() {
  const { email, isAdmin } = useOutletContext<AuthContext>()
  const [apiKey, setApiKeyState] = useState(() => getApiKey())
  const [apiKeySaved, setApiKeySaved] = useState(false)
  const [idleMinutes, setIdleMinutesState] = useState(() => getIdleTimeoutMinutes())
  const [theme, setTheme] = useTheme()
  const [downloading, setDownloading] = useState<BackupKind | null>(null)
  const [backupError, setBackupError] = useState<string | null>(null)
  const [restoring, setRestoring] = useState(false)
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const [restoreResult, setRestoreResult] = useState<RestoreBackupResult | null>(null)
  const restoreFileInputRef = useRef<HTMLInputElement>(null)

  function handleApiKeyChange(e: React.ChangeEvent<HTMLInputElement>) {
    setApiKeyState(e.target.value)
    setApiKey(e.target.value)
    setApiKeySaved(true)
    setTimeout(() => setApiKeySaved(false), 1500)
  }

  function handleIdleMinutesChange(e: React.ChangeEvent<HTMLSelectElement>) {
    const minutes = Number(e.target.value)
    setIdleMinutesState(minutes)
    setIdleTimeoutMinutes(minutes)
  }

  async function handleBackup(kind: BackupKind) {
    setDownloading(kind)
    setBackupError(null)
    try {
      if (kind === 'database') await downloadDatabaseBackup()
      else await downloadBackup(kind)
    } catch (err) {
      setBackupError(err instanceof ApiError ? err.message : 'Could not generate the backup.')
    } finally {
      setDownloading(null)
    }
  }

  async function handleRestoreFileSelected(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = '' // allow re-selecting the same file after a retry
    if (!file) return
    setRestoring(true)
    setRestoreError(null)
    setRestoreResult(null)
    try {
      setRestoreResult(await restoreBackup(file))
    } catch (err) {
      setRestoreError(err instanceof ApiError ? err.message : 'Could not restore from this backup.')
    } finally {
      setRestoring(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">Settings</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">Account, access, and dashboard preferences.</p>
      </div>

      <div className={cardClass}>
        <span className={labelClass}>Account</span>
        <div className="flex items-center justify-between gap-4">
          <div>
            <p className="text-sm font-medium text-[var(--ink)]">{email ?? 'Not signed in'}</p>
            <p className="mt-0.5 text-xs text-[var(--ink-faint)]">Signed in via Keycloak</p>
          </div>
          <span
            className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-wide uppercase ${
              isAdmin
                ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)]'
                : 'bg-[var(--surface-sunken)] text-[var(--ink-muted)]'
            }`}
          >
            {isAdmin ? 'Admin' : 'Viewer'}
          </span>
        </div>
      </div>

      <div className={cardClass}>
        <span className={labelClass}>API key</span>
        <p className="text-xs text-[var(--ink-faint)]">
          Only needed if the server has <code>API_KEY</code> configured — sent as <code>X-API-Key</code> on
          every request from this browser.
        </p>
        <div className="flex items-center gap-3">
          <input
            type="password"
            value={apiKey}
            onChange={handleApiKeyChange}
            autoComplete="off"
            placeholder="only if the server requires one"
            className={inputClass}
          />
          {apiKeySaved && <span className="text-xs font-medium text-[var(--accent-ink)]">Saved</span>}
        </div>
      </div>

      <div className={cardClass}>
        <span className={labelClass}>Session</span>
        <label className="flex flex-col gap-1.5 text-sm text-[var(--ink)]">
          Sign out after inactivity
          <select
            value={idleMinutes}
            onChange={handleIdleMinutesChange}
            className="w-fit rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]"
          >
            {IDLE_TIMEOUT_OPTIONS_MINUTES.map((minutes) => (
              <option key={minutes} value={minutes}>
                {minutes} minutes
              </option>
            ))}
          </select>
        </label>
        <p className="text-xs text-[var(--ink-faint)]">Takes effect immediately, including for the current session.</p>
      </div>

      <div className={cardClass}>
        <span className={labelClass}>Appearance</span>
        <div className="flex w-fit overflow-hidden rounded-lg border border-[var(--border)]">
          {(['light', 'dark'] as const).map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => setTheme(option)}
              className={`px-4 py-1.5 text-sm font-medium capitalize transition-colors ${
                theme === option
                  ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)]'
                  : 'text-[var(--ink-muted)] hover:bg-[var(--surface-sunken)]'
              }`}
            >
              {option}
            </button>
          ))}
        </div>
      </div>

      {isAdmin && (
        <div className={cardClass}>
          <span className={labelClass}>Backup</span>
          <p className="text-xs text-[var(--ink-faint)]">
            Download a JSON snapshot to keep offline. Secrets (API keys, DB credentials) are never included —
            restoring a schedule or integration from a backup still needs those re-entered by hand.
          </p>
          <div className="flex flex-col gap-2">
            {BACKUP_OPTIONS.map(({ kind, label, description }) => (
              <div
                key={kind}
                className="flex items-center justify-between gap-4 rounded-lg border border-[var(--border)] px-3 py-2.5"
              >
                <div>
                  <p className="text-sm font-medium text-[var(--ink)]">{label}</p>
                  <p className="mt-0.5 text-xs text-[var(--ink-faint)]">{description}</p>
                </div>
                <button
                  type="button"
                  onClick={() => handleBackup(kind)}
                  disabled={downloading !== null}
                  className="shrink-0 rounded-full border border-[var(--border)] px-3 py-1.5 text-xs font-semibold text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)] disabled:opacity-50"
                >
                  {downloading === kind ? 'Preparing…' : 'Download'}
                </button>
              </div>
            ))}
          </div>
          {backupError && <p className="text-xs text-[var(--tier-restricted)]">{backupError}</p>}
        </div>
      )}

      {isAdmin && (
        <div className={cardClass}>
          <span className={labelClass}>Restore</span>
          <p className="text-xs text-[var(--ink-faint)]">
            Upload a JSON backup to restore custom patterns and custom policies. Additive only — an entry
            whose name already exists here is skipped, never overwritten, so this is always safe to re-run.
            Scans, schedules, and integrations aren't part of this (schedules/integrations lose their real
            secrets on export, and scan history is an audit trail, not something to replay back in).
          </p>
          <div>
            <input
              ref={restoreFileInputRef}
              type="file"
              accept="application/json,.json"
              onChange={handleRestoreFileSelected}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => restoreFileInputRef.current?.click()}
              disabled={restoring}
              className="rounded-full border border-[var(--border)] px-3 py-1.5 text-xs font-semibold text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)] disabled:opacity-50"
            >
              {restoring ? 'Restoring…' : 'Upload backup file'}
            </button>
          </div>
          {restoreError && <p className="text-xs text-[var(--tier-restricted)]">{restoreError}</p>}
          {restoreResult && (
            <div className="flex flex-col gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface-sunken)] px-3 py-2.5 text-xs text-[var(--ink-muted)]">
              <p>
                Patterns: <span className="font-semibold text-[var(--ink)]">{restoreResult.patterns.created} created</span>,{' '}
                {restoreResult.patterns.skipped} already existed
              </p>
              <p>
                Policies: <span className="font-semibold text-[var(--ink)]">{restoreResult.policies.created} created</span>,{' '}
                {restoreResult.policies.skipped} already existed
              </p>
              {[...restoreResult.patterns.errors, ...restoreResult.policies.errors].map((err, i) => (
                <p key={i} className="text-[var(--tier-restricted)]">
                  {err}
                </p>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
