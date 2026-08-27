import { useState } from 'react'
import { useOutletContext } from 'react-router'
import { getApiKey, setApiKey } from '../api'
import { getIdleTimeoutMinutes, setIdleTimeoutMinutes, IDLE_TIMEOUT_OPTIONS_MINUTES } from '../hooks/useIdleLogout'
import { useTheme } from '../hooks/useTheme'
import type { AuthContext } from '../App'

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
    </div>
  )
}
