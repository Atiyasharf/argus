import { useEffect, useState } from 'react'
import { ApiError, listPolicyPacks } from '../api'
import type { PolicyPackInfo } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'

const PAKISTANI_PACKS = new Set(['default', 'banking', 'telecom', 'government', 'healthcare'])

function groupLabel(name: string): 'Pakistan' | 'International' {
  return PAKISTANI_PACKS.has(name) ? 'Pakistan' : 'International'
}

function PackCard({ pack }: { pack: PolicyPackInfo }) {
  const detectorNames = Object.keys(pack.tiers).sort()
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-mono text-sm font-bold text-[var(--ink)]">{pack.name}</h3>
        <span className="rounded-full bg-[var(--surface-sunken)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-faint)]">
          ?policy={pack.name}
        </span>
      </div>
      <p className="text-sm leading-relaxed whitespace-pre-line text-[var(--ink-muted)]">{pack.description}</p>
      <details className="group">
        <summary className="cursor-pointer text-xs font-semibold text-[var(--accent-ink)] hover:underline">
          Show full classification table ({detectorNames.length} detectors)
        </summary>
        <div className="mt-3 overflow-x-auto rounded-lg border border-[var(--border)]">
          <table className="w-full min-w-[360px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2">Detector</th>
                <th className="px-3 py-2">Tier</th>
              </tr>
            </thead>
            <tbody>
              {detectorNames.map((name) => (
                <tr key={name} className="border-t border-[var(--border)]">
                  <td className="px-3 py-2 font-mono text-xs">{name}</td>
                  <td className="px-3 py-2">
                    <SensitivityBadge tier={pack.tiers[name]} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}

// Plain, read-only reference: what policy packs exist and how each one
// classifies data - the same information policies/README.md and
// policies/STANDARDS.md document in the repo, surfaced here so it's visible
// without reading Python/YAML source on GitHub.
export default function StandardsPage() {
  const [packs, setPacks] = useState<PolicyPackInfo[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    listPolicyPacks()
      .then((data) => {
        if (!cancelled) setPacks(data)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load policy packs.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  const groups: Array<'Pakistan' | 'International'> = ['Pakistan', 'International']

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-[var(--ink)]">Standards</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">
          Every policy pack Argus ships with, and how each one classifies data. Select any of these
          via <code>?policy=&lt;name&gt;</code> on a scan, or from the policy dropdown on New scan.
          Community contributions adding your own country/region are welcome — see{' '}
          <code>policies/CONTRIBUTING.md</code> in the repo.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {!error && packs === null && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

      {packs !== null &&
        groups.map((group) => {
          const groupPacks = packs.filter((p) => groupLabel(p.name) === group)
          if (groupPacks.length === 0) return null
          return (
            <section key={group} className="flex flex-col gap-3">
              <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                {group === 'Pakistan' ? 'Pakistan' : 'International samples'}
              </h2>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {groupPacks.map((pack) => (
                  <PackCard key={pack.name} pack={pack} />
                ))}
              </div>
            </section>
          )
        })}
    </div>
  )
}
