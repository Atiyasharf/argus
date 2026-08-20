import { useEffect, useMemo, useState } from 'react'
import { ApiError, createPattern, deletePattern, listPatterns, updatePattern } from '../api'
import type { CustomPattern, Sensitivity } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'

const TIERS: Sensitivity[] = ['public', 'internal', 'confidential', 'restricted']

const inputClass =
  'w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-[var(--ink-muted)]">
      {label}
      {children}
      {hint && <span className="text-[11px] font-normal text-[var(--ink-faint)]">{hint}</span>}
    </label>
  )
}

// The dashboard tests a pattern with the browser's own (JavaScript) regex
// engine, purely as an instant, no-round-trip preview - the actual pattern
// runs server-side under RE2 (see engine/detectors/custom.py), a
// deliberately stricter dialect that doesn't support lookahead/lookbehind
// or backreferences at all. A pattern using one of those could look like it
// matches fine here and then get rejected on save, which would be a
// confusing dead end - so this also flags that specific case up front,
// rather than just letting the live preview quietly lie about what RE2 will
// actually accept.
const RE2_UNSUPPORTED = /\(\?[=!<]|\\[1-9]/

function useRegexTest(pattern: string, testText: string) {
  return useMemo(() => {
    if (!pattern.trim()) return { matches: [] as string[], error: null as string | null, unsupported: false }
    const unsupported = RE2_UNSUPPORTED.test(pattern)
    if (!testText.trim()) return { matches: [], error: null, unsupported }
    try {
      const re = new RegExp(pattern, 'g')
      const matches = [...testText.matchAll(re)].map((m) => m[0])
      return { matches, error: null, unsupported }
    } catch (err) {
      return { matches: [], error: err instanceof Error ? err.message : 'Invalid pattern', unsupported }
    }
  }, [pattern, testText])
}

function RegexTester({ pattern, testText, onTestTextChange }: { pattern: string; testText: string; onTestTextChange: (v: string) => void }) {
  const { matches, error, unsupported } = useRegexTest(pattern, testText)
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface-sunken)] p-3">
      <Field label="Test text" hint="Paste a sample line here to see what this pattern matches, live">
        <textarea
          value={testText}
          onChange={(e) => onTestTextChange(e.target.value)}
          placeholder="Employee EMP-123456 started on Monday."
          rows={2}
          className={`${inputClass} resize-y font-mono`}
        />
      </Field>
      {pattern.trim() && testText.trim() && (
        <div className="text-xs">
          {error ? (
            <span className="text-[var(--tier-restricted)]">Not a valid pattern: {error}</span>
          ) : matches.length > 0 ? (
            <span className="text-[var(--conf-high)]">
              Matches: {matches.map((m, i) => (
                <code key={i} className="ml-1 rounded bg-[var(--accent-soft)] px-1 py-0.5 text-[var(--accent-ink)]">
                  {m}
                </code>
              ))}
            </span>
          ) : (
            <span className="text-[var(--ink-faint)]">No match in the test text.</span>
          )}
        </div>
      )}
      {unsupported && (
        <p className="text-[11px] text-[var(--tier-confidential)]">
          This pattern uses lookahead/lookbehind or a backreference — it may preview fine here, but the
          server (RE2) doesn't support these and will reject it on save. See the note below.
        </p>
      )}
    </div>
  )
}

function AddPatternForm({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState('')
  const [pattern, setPattern] = useState('')
  const [tier, setTier] = useState<Sensitivity>('confidential')
  const [testText, setTestText] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!name.trim() || !pattern.trim() || submitting) return
    setSubmitting(true)
    setFormError(null)
    try {
      await createPattern(name.trim(), pattern.trim(), tier)
      setName('')
      setPattern('')
      setTier('confidential')
      setTestText('')
      onAdded()
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : 'Could not create the pattern.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="flex flex-col gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm"
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_2fr_auto]">
        <Field label="Name" hint="Letters, digits, underscores">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="EMPLOYEE_ID"
            className={`${inputClass} font-mono`}
          />
        </Field>
        <Field label="Pattern (regex)" hint="No lookahead/lookbehind or backreferences — see note below">
          <input
            value={pattern}
            onChange={(e) => setPattern(e.target.value)}
            placeholder="EMP-\d{6}"
            className={`${inputClass} font-mono`}
          />
        </Field>
        <Field label="Sensitivity">
          <select
            value={tier}
            onChange={(e) => setTier(e.target.value as Sensitivity)}
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5 text-sm text-[var(--ink)]"
          >
            {TIERS.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </Field>
      </div>

      <RegexTester pattern={pattern} testText={testText} onTestTextChange={setTestText} />

      <p className="text-xs text-[var(--ink-faint)]">
        Patterns run under{' '}
        <a
          href="https://github.com/google/re2/wiki/Syntax"
          target="_blank"
          rel="noreferrer"
          className="text-[var(--accent-ink)] hover:underline"
        >
          RE2
        </a>
        , not the usual regex engine — this guarantees a pattern can never hang a scan (no catastrophic
        backtracking), at the cost of not supporting lookahead/lookbehind or backreferences. A plain
        pattern like <code className="text-[11px]">EMP-\d{'{'}6{'}'}</code> works the same as anywhere else.
      </p>

      {formError && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {formError}
        </div>
      )}

      <button
        type="submit"
        disabled={!name.trim() || !pattern.trim() || submitting}
        className="self-start rounded-full bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white shadow-sm transition-all hover:-translate-y-px hover:opacity-90 hover:shadow disabled:opacity-50"
      >
        {submitting ? 'Adding…' : 'Add pattern'}
      </button>
    </form>
  )
}

function EditPatternRow({ p, onSaved, onCancel }: { p: CustomPattern; onSaved: () => void; onCancel: () => void }) {
  const [name, setName] = useState(p.name)
  const [pattern, setPattern] = useState(p.pattern)
  const [tier, setTier] = useState<Sensitivity>(p.tier)
  const [testText, setTestText] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSave() {
    if (!name.trim() || !pattern.trim() || saving) return
    setSaving(true)
    setError(null)
    try {
      await updatePattern(p.id, { name: name.trim(), pattern: pattern.trim(), tier })
      onSaved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save the pattern.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <tr className="border-t border-[var(--border)] bg-[var(--surface-sunken)]">
      <td colSpan={5} className="px-3 py-3">
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_2fr_auto]">
            <Field label="Name">
              <input value={name} onChange={(e) => setName(e.target.value)} className={`${inputClass} font-mono`} />
            </Field>
            <Field label="Pattern (regex)">
              <input
                value={pattern}
                onChange={(e) => setPattern(e.target.value)}
                className={`${inputClass} font-mono`}
              />
            </Field>
            <Field label="Sensitivity">
              <select
                value={tier}
                onChange={(e) => setTier(e.target.value as Sensitivity)}
                className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5 text-sm text-[var(--ink)]"
              >
                {TIERS.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          <RegexTester pattern={pattern} testText={testText} onTestTextChange={setTestText} />

          {error && (
            <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-3 py-2 text-xs text-[var(--tier-restricted)]">
              {error}
            </div>
          )}

          <div className="flex gap-2">
            <button
              type="button"
              onClick={handleSave}
              disabled={!name.trim() || !pattern.trim() || saving}
              className="rounded-full bg-[var(--accent)] px-3 py-1.5 text-sm font-semibold text-white shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              {saving ? 'Saving…' : 'Save'}
            </button>
            <button
              type="button"
              onClick={onCancel}
              className="rounded-full border border-[var(--border)] px-3 py-1.5 text-sm font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface)]"
            >
              Cancel
            </button>
          </div>
        </div>
      </td>
    </tr>
  )
}

export default function CustomPatternsPage() {
  const [patterns, setPatterns] = useState<CustomPattern[] | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)

  function refresh() {
    listPatterns()
      .then((rows) => {
        setPatterns(rows)
        setListError(null)
      })
      .catch((err) => setListError(err instanceof ApiError ? err.message : 'Could not load the custom classifier.'))
  }

  useEffect(refresh, [])

  async function handleToggle(p: CustomPattern) {
    try {
      await updatePattern(p.id, { enabled: !p.enabled })
      refresh()
    } catch (err) {
      setListError(err instanceof ApiError ? err.message : 'Could not update the pattern.')
    }
  }

  async function handleDelete(p: CustomPattern) {
    if (!window.confirm(`Delete pattern "${p.name}"? This can't be undone.`)) return
    try {
      await deletePattern(p.id)
      refresh()
    } catch (err) {
      setListError(err instanceof ApiError ? err.message : 'Could not delete the pattern.')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">Custom Classifier</h1>
        <p className="mt-1 max-w-2xl text-sm text-[var(--ink-muted)]">
          Add a regex pattern for data specific to your organization — an employee ID format, an internal
          account number, anything the built-in detectors don't cover. Every enabled pattern here is
          applied to every scan from now on, alongside the built-in detectors.
        </p>
      </div>

      <AddPatternForm onAdded={refresh} />

      {listError && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {listError}
        </div>
      )}

      {patterns === null && !listError && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {patterns !== null && patterns.length === 0 && (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-[var(--border)] bg-[var(--surface)] px-6 py-10 text-center">
          <p className="text-sm font-medium text-[var(--ink)]">No custom classifier rules yet</p>
          <p className="max-w-xs text-xs text-[var(--ink-faint)]">
            Add one above to start detecting data specific to your organization.
          </p>
        </div>
      )}

      {patterns !== null && patterns.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[var(--border)] shadow-sm">
          <table className="w-full min-w-[640px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2.5">Name</th>
                <th className="px-3 py-2.5">Pattern</th>
                <th className="px-3 py-2.5">Sensitivity</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {patterns.map((p) =>
                editingId === p.id ? (
                  <EditPatternRow
                    key={p.id}
                    p={p}
                    onSaved={() => {
                      setEditingId(null)
                      refresh()
                    }}
                    onCancel={() => setEditingId(null)}
                  />
                ) : (
                  <tr key={p.id} className="border-t border-[var(--border)] transition-colors hover:bg-[var(--surface-sunken)]">
                    <td className="px-3 py-2.5 font-mono text-xs font-semibold text-[var(--ink)]">{p.name}</td>
                    <td className="px-3 py-2.5 font-mono text-xs text-[var(--ink-muted)]">{p.pattern}</td>
                    <td className="px-3 py-2.5">
                      <SensitivityBadge tier={p.tier} />
                    </td>
                    <td className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => handleToggle(p)}
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-wide uppercase transition-colors ${
                          p.enabled
                            ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)] hover:opacity-80'
                            : 'bg-[var(--surface-sunken)] text-[var(--ink-faint)] hover:opacity-80'
                        }`}
                      >
                        {p.enabled ? 'Enabled' : 'Disabled'}
                      </button>
                    </td>
                    <td className="px-3 py-2.5 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => setEditingId(p.id)}
                        className="text-xs text-[var(--accent-ink)] hover:underline"
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(p)}
                        className="ml-3 text-xs text-[var(--tier-restricted)] hover:underline"
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
