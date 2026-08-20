import { useEffect, useState } from 'react'
import { ApiError, createIntegration, listIntegrations, revokeIntegration } from '../api'
import type { Integration, IntegrationCreated } from '../types'

const inputClass =
  'w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

function NewKeyBanner({ created, onDismiss }: { created: IntegrationCreated; onDismiss: () => void }) {
  const [copied, setCopied] = useState(false)

  async function handleCopy() {
    await navigator.clipboard.writeText(created.api_key)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="flex flex-col gap-3 rounded-xl border border-[var(--accent)] bg-[var(--accent-soft)] p-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-sm font-semibold text-[var(--ink)]">"{created.name}" created</p>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            Copy this key now — it won't be shown again. Give it to the third party as its <code>X-API-Key</code>.
          </p>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          className="shrink-0 text-xs font-medium text-[var(--ink-faint)] hover:text-[var(--ink)]"
        >
          Dismiss
        </button>
      </div>
      <div className="flex items-center gap-2">
        <code className="flex-1 overflow-x-auto rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs whitespace-nowrap text-[var(--ink)]">
          {created.api_key}
        </code>
        <button
          type="button"
          onClick={handleCopy}
          className="shrink-0 rounded-full bg-[var(--accent)] px-3 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90"
        >
          {copied ? 'Copied!' : 'Copy'}
        </button>
      </div>
    </div>
  )
}

export default function IntegrationsPage() {
  const [integrations, setIntegrations] = useState<Integration[] | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [created, setCreated] = useState<IntegrationCreated | null>(null)

  function refresh() {
    listIntegrations()
      .then((rows) => {
        setIntegrations(rows)
        setListError(null)
      })
      .catch((err) => setListError(err instanceof ApiError ? err.message : 'Could not load integrations.'))
  }

  useEffect(refresh, [])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!name.trim() || submitting) return
    setSubmitting(true)
    setFormError(null)
    try {
      const result = await createIntegration(name.trim())
      setCreated(result)
      setName('')
      refresh()
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : 'Could not create the integration.')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleRevoke(integration: Integration) {
    if (!window.confirm(`Revoke "${integration.name}"? Its key will stop working immediately.`)) return
    try {
      await revokeIntegration(integration.id)
      refresh()
    } catch (err) {
      setListError(err instanceof ApiError ? err.message : 'Could not revoke the integration.')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">Integrations</h1>
        <p className="mt-1 max-w-2xl text-sm text-[var(--ink-muted)]">
          Let a third-party system (an email server, a CI pipeline, anything that can call an API) classify
          its own data through Argus. Each integration gets its own key — call the scan endpoints with it as
          <code className="mx-1 text-xs">X-API-Key</code>
          instead of the shared key, and revoke it independently at any time without affecting anyone else.
        </p>
      </div>

      {created && <NewKeyBanner created={created} onDismiss={() => setCreated(null)} />}

      <form
        onSubmit={handleSubmit}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm"
      >
        <label className="flex flex-1 flex-col gap-1 text-xs font-medium text-[var(--ink-muted)]">
          Name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Email server integration"
            className={inputClass}
          />
        </label>
        <button
          type="submit"
          disabled={!name.trim() || submitting}
          className="rounded-full bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          {submitting ? 'Generating…' : 'Generate key'}
        </button>
      </form>

      {formError && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {formError}
        </div>
      )}

      {listError && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {listError}
        </div>
      )}

      {integrations === null && !listError && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {integrations !== null && integrations.length === 0 && (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-[var(--border)] bg-[var(--surface)] px-6 py-10 text-center">
          <p className="text-sm font-medium text-[var(--ink)]">No integrations yet</p>
          <p className="max-w-xs text-xs text-[var(--ink-faint)]">
            Generate a key above to let a third-party system classify its own data through Argus.
          </p>
        </div>
      )}

      {integrations !== null && integrations.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[var(--border)] shadow-sm">
          <table className="w-full min-w-[640px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2.5">Name</th>
                <th className="px-3 py-2.5">Created</th>
                <th className="px-3 py-2.5">Last used</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {integrations.map((i) => (
                <tr key={i.id} className="border-t border-[var(--border)] transition-colors hover:bg-[var(--surface-sunken)]">
                  <td className="px-3 py-2.5 font-medium text-[var(--ink)]">{i.name}</td>
                  <td className="px-3 py-2.5 text-[var(--ink-muted)]">{new Date(i.created_at).toLocaleString()}</td>
                  <td className="px-3 py-2.5 text-[var(--ink-muted)]">
                    {i.last_used_at ? new Date(i.last_used_at).toLocaleString() : 'Never'}
                  </td>
                  <td className="px-3 py-2.5">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-wide uppercase ${
                        i.revoked
                          ? 'bg-[var(--tier-restricted-soft)] text-[var(--tier-restricted)]'
                          : 'bg-[var(--accent-soft)] text-[var(--accent-ink)]'
                      }`}
                    >
                      {i.revoked ? 'Revoked' : 'Active'}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-right whitespace-nowrap">
                    {!i.revoked && (
                      <button
                        type="button"
                        onClick={() => handleRevoke(i)}
                        className="text-xs text-[var(--tier-restricted)] hover:underline"
                      >
                        Revoke
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
