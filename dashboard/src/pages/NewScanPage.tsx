import { useState } from 'react'
import { Link } from 'react-router'
import { ApiError, submitFileScan, submitTextScan } from '../api'
import { POLICIES, type PolicyName, type ScanResult } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import MatchesTable from '../components/MatchesTable'

type Mode = 'text' | 'file'

export default function NewScanPage() {
  const [mode, setMode] = useState<Mode>('text')
  const [policy, setPolicy] = useState<PolicyName>('default')
  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ScanResult | null>(null)

  const canSubmit = mode === 'text' ? text.trim().length > 0 : file !== null

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!canSubmit || submitting) return
    setSubmitting(true)
    setError(null)
    setResult(null)
    try {
      const scan = mode === 'text' ? await submitTextScan(text, policy) : await submitFileScan(file!, policy)
      setResult(scan)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong submitting the scan.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">New scan</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">
          Scan pasted text or an uploaded file for Pakistan-specific PII. DB and S3 scanning are
          API-only for now — see <code>docs/architecture.md</code>.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        <div className="flex items-center gap-4">
          <div className="flex rounded-md border border-[var(--border)] p-0.5">
            {(['text', 'file'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`rounded px-3 py-1 text-sm font-medium capitalize transition-colors ${
                  mode === m ? 'bg-[var(--accent)] text-white' : 'text-[var(--ink-muted)]'
                }`}
              >
                {m}
              </button>
            ))}
          </div>

          <label className="ml-auto flex items-center gap-2 text-sm text-[var(--ink-muted)]">
            Policy
            <select
              value={policy}
              onChange={(e) => setPolicy(e.target.value as PolicyName)}
              className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-sm text-[var(--ink)]"
            >
              {POLICIES.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
        </div>

        {mode === 'text' ? (
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste text to scan…"
            rows={8}
            className="w-full resize-y rounded-md border border-[var(--border)] bg-[var(--surface)] p-3 font-mono text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]"
          />
        ) : (
          <input
            type="file"
            accept=".txt,.csv"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm text-[var(--ink-muted)] file:mr-3 file:rounded-md file:border-0 file:bg-[var(--accent-soft)] file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-[var(--accent-ink)]"
          />
        )}

        <button
          type="submit"
          disabled={!canSubmit || submitting}
          className="self-start rounded-md bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white transition-opacity disabled:opacity-50"
        >
          {submitting ? 'Scanning…' : 'Scan'}
        </button>
      </form>

      {error && (
        <div className="rounded-md border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {result && (
        <div className="flex flex-col gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
          <div className="flex items-center gap-3">
            <SensitivityBadge tier={result.classification} />
            <span className="text-sm text-[var(--ink-muted)]">
              {result.matches.length} match{result.matches.length === 1 ? '' : 'es'} · policy{' '}
              <code>{result.policy}</code>
            </span>
            <Link to={`/scans/${result.scan_id}`} className="ml-auto text-sm text-[var(--accent-ink)] hover:underline">
              View in history →
            </Link>
          </div>
          <MatchesTable matches={result.matches} />
        </div>
      )}
    </div>
  )
}
