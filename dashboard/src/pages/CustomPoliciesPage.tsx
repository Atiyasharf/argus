import { useEffect, useState } from 'react'
import { ApiError, createPolicy, deletePolicy, getDetectorTypes, listPolicies, updatePolicy } from '../api'
import type { CustomPolicy, Sensitivity } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'

const TIERS: Sensitivity[] = ['public', 'internal', 'confidential', 'restricted']
const UNSET = '__unset__'

const inputClass =
  'w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--ink)] outline-none focus:border-[var(--accent)]'

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-[var(--ink-muted)]">
      {label}
      {children}
    </label>
  )
}

// One <select> per detector type, defaulting to "leave unset" - only rows
// the user actually changes end up in the submitted tiers object, so a
// custom policy naturally stays partial (falls back to default.yaml for
// everything the user didn't touch) rather than needing every row filled.
function DetectorTierGrid({
  detectorTypes,
  values,
  onChange,
}: {
  detectorTypes: string[]
  values: Record<string, string>
  onChange: (detector: string, tier: string) => void
}) {
  return (
    <div className="grid max-h-80 grid-cols-1 gap-x-4 gap-y-2 overflow-y-auto rounded-lg border border-[var(--border)] bg-[var(--surface-sunken)] p-3 sm:grid-cols-2">
      {detectorTypes.map((detector) => (
        <div key={detector} className="flex items-center justify-between gap-2">
          <span className="truncate font-mono text-xs text-[var(--ink)]" title={detector}>
            {detector}
          </span>
          <select
            value={values[detector] ?? UNSET}
            onChange={(e) => onChange(detector, e.target.value)}
            className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-1.5 py-1 text-xs text-[var(--ink)]"
          >
            <option value={UNSET}>— default —</option>
            {TIERS.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </div>
      ))}
    </div>
  )
}

function tiersToValues(tiers: Partial<Record<string, Sensitivity>>): Record<string, string> {
  return Object.fromEntries(Object.entries(tiers).filter(([, v]) => v !== undefined)) as Record<string, string>
}

function valuesToTiers(values: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(values).filter(([, v]) => v !== UNSET))
}

function CreatePolicyForm({ detectorTypes, onCreated }: { detectorTypes: string[]; onCreated: () => void }) {
  const [name, setName] = useState('')
  const [values, setValues] = useState<Record<string, string>>({})
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!name.trim() || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      await createPolicy(name.trim(), valuesToTiers(values))
      setName('')
      setValues({})
      onCreated()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create the policy.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="flex flex-col gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm"
    >
      <Field label="Name">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="my-org-policy"
          className={`${inputClass} font-mono`}
        />
      </Field>

      <div className="flex flex-col gap-1.5">
        <p className="text-xs font-medium text-[var(--ink-muted)]">
          Detector tiers — leave a detector at "— default —" to keep whatever the built-in default policy
          says for it
        </p>
        <DetectorTierGrid
          detectorTypes={detectorTypes}
          values={values}
          onChange={(detector, tier) => setValues((v) => ({ ...v, [detector]: tier }))}
        />
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      <button
        type="submit"
        disabled={!name.trim() || submitting}
        className="self-start rounded-full bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white shadow-sm transition-all hover:-translate-y-px hover:opacity-90 hover:shadow disabled:opacity-50"
      >
        {submitting ? 'Creating…' : 'Create policy'}
      </button>
    </form>
  )
}

function EditPolicyRow({
  policy,
  detectorTypes,
  onSaved,
  onCancel,
}: {
  policy: CustomPolicy
  detectorTypes: string[]
  onSaved: () => void
  onCancel: () => void
}) {
  const [name, setName] = useState(policy.name)
  const [values, setValues] = useState<Record<string, string>>(() => tiersToValues(policy.tiers))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSave() {
    if (!name.trim() || saving) return
    setSaving(true)
    setError(null)
    try {
      await updatePolicy(policy.id, { name: name.trim(), tiers: valuesToTiers(values) })
      onSaved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save the policy.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <tr className="border-t border-[var(--border)] bg-[var(--surface-sunken)]">
      <td colSpan={4} className="px-3 py-3">
        <div className="flex flex-col gap-3">
          <Field label="Name">
            <input value={name} onChange={(e) => setName(e.target.value)} className={`${inputClass} font-mono`} />
          </Field>

          <DetectorTierGrid
            detectorTypes={detectorTypes}
            values={values}
            onChange={(detector, tier) => setValues((v) => ({ ...v, [detector]: tier }))}
          />

          {error && (
            <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-3 py-2 text-xs text-[var(--tier-restricted)]">
              {error}
            </div>
          )}

          <div className="flex gap-2">
            <button
              type="button"
              onClick={handleSave}
              disabled={!name.trim() || saving}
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

export default function CustomPoliciesPage() {
  const [policies, setPolicies] = useState<CustomPolicy[] | null>(null)
  const [detectorTypes, setDetectorTypes] = useState<string[]>([])
  const [listError, setListError] = useState<string | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)

  function refresh() {
    listPolicies()
      .then((rows) => {
        setPolicies(rows)
        setListError(null)
      })
      .catch((err) => setListError(err instanceof ApiError ? err.message : 'Could not load custom policies.'))
  }

  useEffect(() => {
    refresh()
    getDetectorTypes()
      .then(setDetectorTypes)
      .catch(() => setDetectorTypes([]))
  }, [])

  async function handleDelete(p: CustomPolicy) {
    if (!window.confirm(`Delete policy "${p.name}"? This can't be undone.`)) return
    try {
      await deletePolicy(p.id)
      refresh()
    } catch (err) {
      setListError(err instanceof ApiError ? err.message : 'Could not delete the policy.')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">Custom Policy</h1>
        <p className="mt-1 max-w-2xl text-sm text-[var(--ink-muted)]">
          Build your own policy pack alongside the built-in ones (default, banking, telecom, government,
          healthcare) — pick a sensitivity tier for just the detector types you want to change, and every
          other type falls back to whatever the default policy says. Selectable on New scan and Scheduled
          scans as soon as it's created.
        </p>
      </div>

      <CreatePolicyForm detectorTypes={detectorTypes} onCreated={refresh} />

      {listError && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {listError}
        </div>
      )}

      {policies === null && !listError && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {policies !== null && policies.length === 0 && (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-[var(--border)] bg-[var(--surface)] px-6 py-10 text-center">
          <p className="text-sm font-medium text-[var(--ink)]">No custom policies yet</p>
          <p className="max-w-xs text-xs text-[var(--ink-faint)]">
            Create one above to start classifying scans with your own sensitivity tiers.
          </p>
        </div>
      )}

      {policies !== null && policies.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[var(--border)] shadow-sm">
          <table className="w-full min-w-[640px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2.5">Name</th>
                <th className="px-3 py-2.5">Overrides</th>
                <th className="px-3 py-2.5">Created</th>
                <th className="px-3 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {policies.map((p) =>
                editingId === p.id ? (
                  <EditPolicyRow
                    key={p.id}
                    policy={p}
                    detectorTypes={detectorTypes}
                    onSaved={() => {
                      setEditingId(null)
                      refresh()
                    }}
                    onCancel={() => setEditingId(null)}
                  />
                ) : (
                  <tr key={p.id} className="border-t border-[var(--border)] transition-colors hover:bg-[var(--surface-sunken)]">
                    <td className="px-3 py-2.5 font-mono text-xs font-semibold text-[var(--ink)]">{p.name}</td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap gap-1.5">
                        {Object.entries(p.tiers).length === 0 && (
                          <span className="text-xs text-[var(--ink-faint)]">None — same as default</span>
                        )}
                        {Object.entries(p.tiers).map(([detector, tier]) => (
                          <span key={detector} className="flex items-center gap-1 text-xs text-[var(--ink-muted)]">
                            <code className="text-[11px]">{detector}</code>
                            {tier && <SensitivityBadge tier={tier} />}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-[var(--ink-muted)]">{new Date(p.created_at).toLocaleString()}</td>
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
