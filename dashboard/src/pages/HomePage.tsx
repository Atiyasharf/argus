import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, listScans } from '../api'
import { POLICIES, type PolicyName, type ScanHistorySummary, type Sensitivity } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

// Detector metadata, and each policy pack's actual tier per detector - kept
// in sync with policies/*.yaml by hand, since these are static facts about
// the product's shipped config rather than something to fetch per request.
// Deliberately NOT a single "the tier" per detector: different policy packs
// classify the same detector differently (e.g. NTN is confidential under
// `default` but restricted under `banking`/`government` and only internal
// under `telecom`), so showing one fixed value here would misrepresent how
// classification actually works - see policies/README.md.
const DETECTOR_ORDER = ['CNIC', 'IBAN_PK', 'PASSPORT', 'NTN', 'MRN', 'MOBILE_PK'] as const

const DETECTOR_DESCRIPTIONS: Record<(typeof DETECTOR_ORDER)[number], string> = {
  CNIC: 'National identity number, dashed or 13-digit',
  IBAN_PK: 'Bank account IBAN, checksum-verified',
  PASSPORT: 'Ordinary passport number (PA + 7 digits)',
  NTN: 'FBR business tax number',
  MRN: 'Medical record number, requires a nearby label',
  MOBILE_PK: 'Pakistani mobile number, all common formats',
}

const POLICY_TIERS: Record<PolicyName, Record<(typeof DETECTOR_ORDER)[number], Sensitivity>> = {
  default: { CNIC: 'restricted', IBAN_PK: 'restricted', PASSPORT: 'restricted', NTN: 'confidential', MRN: 'confidential', MOBILE_PK: 'internal' },
  banking: { CNIC: 'restricted', IBAN_PK: 'restricted', PASSPORT: 'restricted', NTN: 'restricted', MRN: 'confidential', MOBILE_PK: 'confidential' },
  telecom: { CNIC: 'restricted', IBAN_PK: 'restricted', PASSPORT: 'restricted', NTN: 'internal', MRN: 'confidential', MOBILE_PK: 'restricted' },
  government: { CNIC: 'restricted', IBAN_PK: 'restricted', PASSPORT: 'restricted', NTN: 'restricted', MRN: 'confidential', MOBILE_PK: 'internal' },
  healthcare: { CNIC: 'restricted', IBAN_PK: 'restricted', PASSPORT: 'restricted', NTN: 'confidential', MRN: 'restricted', MOBILE_PK: 'internal' },
}

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

function StatTile({ label, value, tone }: { label: string; value: number; tone?: Sensitivity }) {
  return (
    <div className="flex flex-col gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
      <span className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">{label}</span>
      <span
        className="text-2xl font-bold tabular-nums"
        style={{ color: tone ? `var(--tier-${tone})` : 'var(--ink)' }}
      >
        {value}
      </span>
    </div>
  )
}

export default function HomePage() {
  const [scans, setScans] = useState<ScanHistorySummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    listScans({ limit: 200 })
      .then((rows) => {
        if (!cancelled) setScans(rows)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load recent activity.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  const total = scans?.length ?? 0
  const tierCounts = TIERS.reduce(
    (acc, tier) => {
      acc[tier] = scans?.filter((s) => s.classification === tier).length ?? 0
      return acc
    },
    {} as Record<Sensitivity, number>,
  )
  const recent = scans?.slice(0, 6) ?? []

  return (
    <div className="flex flex-col gap-10">
      <section className="flex flex-col gap-4">
        <div>
          <h1 className="text-3xl font-bold text-[var(--ink)]">Argus</h1>
          <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-[var(--ink-muted)]">
            Finds and classifies sensitive Pakistani data — CNIC, IBAN, NTN, mobile numbers, medical
            record numbers, and passport numbers — across pasted text, uploaded files, database tables,
            and S3-compatible storage.
          </p>
        </div>
        <div className="flex gap-3">
          <Link
            to="/scan"
            className="rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white transition-opacity hover:opacity-90"
          >
            New scan
          </Link>
          <Link
            to="/scans"
            className="rounded-md border border-[var(--border)] px-4 py-2 text-sm font-semibold text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)]"
          >
            View history
          </Link>
        </div>
      </section>

      {error && (
        <div className="rounded-md border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      <section className="flex flex-col gap-3">
        <div>
          <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
            At a glance
          </h2>
          {scans !== null && total > 0 && (
            <p className="mt-0.5 text-xs text-[var(--ink-faint)]">Based on the most recent {total} scans.</p>
          )}
        </div>

        {scans === null && !error && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}

        {scans !== null && total === 0 && (
          <p className="text-sm text-[var(--ink-faint)]">
            No scans recorded yet —{' '}
            <Link to="/scan" className="text-[var(--accent-ink)] hover:underline">
              run your first scan
            </Link>{' '}
            to see activity here.
          </p>
        )}

        {scans !== null && total > 0 && (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatTile label="Scans" value={total} />
              <StatTile label="Restricted" value={tierCounts.restricted} tone="restricted" />
              <StatTile label="Confidential" value={tierCounts.confidential} tone="confidential" />
              <StatTile label="Public" value={tierCounts.public} tone="public" />
            </div>

            <div className="flex h-3 w-full overflow-hidden rounded-full border border-[var(--border)]">
              {TIERS.map(
                (tier) =>
                  tierCounts[tier] > 0 && (
                    <div
                      key={tier}
                      style={{ width: `${(tierCounts[tier] / total) * 100}%`, backgroundColor: `var(--tier-${tier})` }}
                      title={`${tier}: ${tierCounts[tier]}`}
                    />
                  ),
              )}
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-1">
              {TIERS.map((tier) => (
                <span key={tier} className="flex items-center gap-1.5 text-xs text-[var(--ink-muted)]">
                  <span className="h-2 w-2 rounded-full" style={{ backgroundColor: `var(--tier-${tier})` }} />
                  {tier} ({tierCounts[tier]})
                </span>
              ))}
            </div>
          </>
        )}
      </section>

      {recent.length > 0 && (
        <section className="flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
              Recent activity
            </h2>
            <Link to="/scans" className="text-xs text-[var(--accent-ink)] hover:underline">
              View all →
            </Link>
          </div>
          <div className="overflow-x-auto rounded-lg border border-[var(--border)]">
            <table className="w-full min-w-[480px] border-collapse text-sm">
              <thead>
                <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                  <th className="px-3 py-2">When</th>
                  <th className="px-3 py-2">Type</th>
                  <th className="px-3 py-2">Matches</th>
                  <th className="px-3 py-2">Classification</th>
                </tr>
              </thead>
              <tbody>
                {recent.map((row) => (
                  <tr key={row.id} className="border-t border-[var(--border)] hover:bg-[var(--surface-sunken)]">
                    <td className="px-3 py-2">
                      <Link to={`/scans/${row.id}`} className="text-[var(--accent-ink)] hover:underline">
                        {new Date(row.created_at).toLocaleString()}
                      </Link>
                    </td>
                    <td className="px-3 py-2 font-mono text-xs">{row.scan_type}</td>
                    <td className="px-3 py-2 tabular-nums">{row.match_count}</td>
                    <td className="px-3 py-2">
                      <SensitivityBadge tier={row.classification} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="flex flex-col gap-3">
        <div>
          <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
            Start a scan with a policy pack
          </h2>
          <p className="mt-0.5 text-xs text-[var(--ink-faint)]">
            Each pack classifies the same data differently — pick one to jump straight into New scan with
            it pre-selected.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {POLICIES.map((p) => (
            <Link
              key={p}
              to={`/scan?policy=${p}`}
              className="rounded-full border border-[var(--border)] bg-[var(--surface)] px-3.5 py-1.5 text-sm font-medium text-[var(--ink)] transition-colors hover:border-[var(--accent)] hover:bg-[var(--accent-soft)] hover:text-[var(--accent-ink)]"
            >
              {capitalize(p)}
            </Link>
          ))}
        </div>
      </section>

      <section className="flex flex-col gap-3">
        <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
          What Argus detects, per policy pack
        </h2>
        <div className="overflow-x-auto rounded-lg border border-[var(--border)]">
          <table className="w-full min-w-[720px] border-collapse text-sm">
            <thead>
              <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                <th className="px-3 py-2">Detector</th>
                {POLICIES.map((p) => (
                  <th key={p} className="px-3 py-2">
                    <Link to={`/scan?policy=${p}`} className="hover:text-[var(--accent-ink)] hover:underline">
                      {p}
                    </Link>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {DETECTOR_ORDER.map((name) => (
                <tr key={name} className="border-t border-[var(--border)]">
                  <td className="px-3 py-2">
                    <div className="font-mono text-xs font-semibold text-[var(--ink)]">{name}</div>
                    <div className="mt-0.5 text-[11px] text-[var(--ink-faint)]">{DETECTOR_DESCRIPTIONS[name]}</div>
                  </td>
                  {POLICIES.map((p) => (
                    <td key={p} className="px-3 py-2">
                      <SensitivityBadge tier={POLICY_TIERS[p][name]} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-[var(--ink-faint)]">
          These are engineering-judgment defaults, not sourced from a Pakistani regulatory tiering scheme
          (none exists) — see <code className="text-[11px]">policies/README.md</code> for what each pack's
          tiers are and aren't grounded in.
        </p>
      </section>
    </div>
  )
}
