import { useState } from 'react'
import { useNavigate } from 'react-router'
import { ApiError, login, register, setApiKey } from '../api'
import ArgusLogo from '../components/ArgusLogo'

const inputClass =
  'w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1.5 text-xs font-semibold text-[var(--ink-muted)]">
      {label}
      {children}
    </label>
  )
}

// One component, not two routes: it presents as a dark split-screen brand
// panel + form (the "Sentinel" design direction) or a light centered card
// feel (the "Vault" direction) purely through the app's existing var(--...)
// theme tokens - the same mechanism every other page already uses via
// data-theme/prefers-color-scheme (see index.css) - not by branching on the
// theme in this component. The mockup's "Workspace" selector and "Forgot
// password?" link are deliberately not built: workspaces are a future,
// separate multi-tenancy phase, and password reset needs email-sending
// infrastructure this project doesn't have - both disclosed cuts, not
// oversights.
export default function LoginPage() {
  const navigate = useNavigate()
  const [mode, setMode] = useState<'sign-in' | 'create-account' | 'api-key'>('sign-in')

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [rememberMe, setRememberMe] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [apiKeyInput, setApiKeyInput] = useState('')

  async function handleSignIn(e: React.FormEvent) {
    e.preventDefault()
    if (!email.trim() || !password || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      await login(email.trim(), password, rememberMe)
      navigate('/')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not sign in.')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleCreateAccount(e: React.FormEvent) {
    e.preventDefault()
    if (!email.trim() || !password || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      await register(email.trim(), password)
      await login(email.trim(), password, rememberMe)
      navigate('/')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create the account.')
    } finally {
      setSubmitting(false)
    }
  }

  function handleUseApiKey(e: React.FormEvent) {
    e.preventDefault()
    if (!apiKeyInput.trim()) return
    setApiKey(apiKeyInput.trim())
    navigate('/')
  }

  return (
    <div className="flex min-h-full flex-col md:flex-row">
      <div className="relative flex flex-col justify-between gap-10 overflow-hidden bg-[var(--surface-sunken)] px-10 py-10 md:w-[42%] md:px-14">
        <style>{`
          @keyframes argus-login-sweep {
            0% { transform: translateY(-100%); }
            100% { transform: translateY(400%); }
          }
          @media (prefers-reduced-motion: reduce) {
            .argus-login-sweep { animation: none !important; }
          }
        `}</style>
        <div
          aria-hidden="true"
          className="argus-login-sweep pointer-events-none absolute inset-x-0 top-0 h-32"
          style={{
            background: 'linear-gradient(180deg, color-mix(in srgb, var(--accent) 16%, transparent), transparent)',
            animation: 'argus-login-sweep 6s linear infinite',
          }}
        />

        <div className="relative z-10 flex items-center gap-3">
          <ArgusLogo size={38} />
          <span className="font-mono text-base font-bold tracking-[0.16em] text-[var(--ink)]">ARGUS</span>
        </div>
        <h1 className="relative z-10 max-w-sm text-3xl leading-tight font-semibold tracking-tight text-[var(--ink)]">
          Find sensitive data before someone else does.
        </h1>
        <p className="relative z-10 max-w-sm text-sm text-[var(--ink-faint)]">
          Scans text, files, databases, and cloud storage for CNIC, IBAN, NTN, and other sensitive Pakistani
          data, and classifies what it finds.
        </p>
      </div>

      <div className="flex flex-1 items-center justify-center px-6 py-14">
        <div className="w-full max-w-sm rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-8 shadow-sm">
          {mode !== 'api-key' ? (
            <form onSubmit={mode === 'sign-in' ? handleSignIn : handleCreateAccount} className="flex flex-col gap-5">
              <h2 className="text-xl font-semibold text-[var(--ink)]">
                {mode === 'sign-in' ? 'Sign in to Argus' : 'Create your Argus account'}
              </h2>

              <Field label="Email">
                <input
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.pk"
                  className={inputClass}
                />
              </Field>

              <Field label="Password">
                <div className="flex items-center gap-2">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    autoComplete={mode === 'sign-in' ? 'current-password' : 'new-password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••••"
                    className={inputClass}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    className="shrink-0 text-xs font-medium text-[var(--ink-faint)] hover:text-[var(--ink-muted)]"
                  >
                    {showPassword ? 'Hide' : 'Show'}
                  </button>
                </div>
              </Field>

              <label className="flex items-center gap-2 text-xs text-[var(--ink-muted)]">
                <input type="checkbox" checked={rememberMe} onChange={(e) => setRememberMe(e.target.checked)} />
                Keep me signed in on this device
              </label>

              {error && (
                <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-3 py-2 text-xs text-[var(--tier-restricted)]">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={!email.trim() || !password || submitting}
                className="rounded-full bg-[var(--accent)] px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                {submitting ? 'Please wait…' : mode === 'sign-in' ? 'Sign in' : 'Create account'}
              </button>

              <button
                type="button"
                onClick={() => {
                  setMode(mode === 'sign-in' ? 'create-account' : 'sign-in')
                  setError(null)
                }}
                className="text-xs font-medium text-[var(--accent-ink)] hover:underline"
              >
                {mode === 'sign-in' ? 'Need an account? Create one' : 'Already have an account? Sign in'}
              </button>

              <div className="flex items-center gap-3">
                <span className="h-px flex-1 bg-[var(--border)]" />
                <span className="text-[11px] tracking-wide text-[var(--ink-faint)] uppercase">or</span>
                <span className="h-px flex-1 bg-[var(--border)]" />
              </div>

              <button
                type="button"
                onClick={() => {
                  setMode('api-key')
                  setError(null)
                }}
                className="rounded-full border border-[var(--border)] px-4 py-2.5 text-sm font-semibold text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)]"
              >
                Continue with an API key
              </button>
            </form>
          ) : (
            <form onSubmit={handleUseApiKey} className="flex flex-col gap-5">
              <h2 className="text-xl font-semibold text-[var(--ink)]">Continue with an API key</h2>
              <p className="text-xs text-[var(--ink-faint)]">
                If the server was set up with a shared API key instead of individual accounts, paste it here.
              </p>
              <Field label="API key">
                <input
                  type="password"
                  autoComplete="off"
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder="paste the shared API key"
                  className={inputClass}
                />
              </Field>
              <button
                type="submit"
                disabled={!apiKeyInput.trim()}
                className="rounded-full bg-[var(--accent)] px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                Continue
              </button>
              <button
                type="button"
                onClick={() => setMode('sign-in')}
                className="text-xs font-medium text-[var(--accent-ink)] hover:underline"
              >
                ← Back to sign in
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}
