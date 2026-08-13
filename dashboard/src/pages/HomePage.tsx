import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { ApiError, listScans } from '../api'
import { POLICIES, type ScanHistorySummary, type Sensitivity } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

const STAT_ICONS: Record<string, ReactNode> = {
  scans: (
    <path d="M11 4a7 7 0 1 0 4.6 12.24l3.58 3.58a1 1 0 0 0 1.42-1.42l-3.58-3.58A7 7 0 0 0 11 4Zm0 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10Z" />
  ),
  restricted: (
    <path d="M7 10V8a5 5 0 0 1 10 0v2h1a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h1Zm2 0h6V8a3 3 0 0 0-6 0v2Z" />
  ),
  confidential: (
    <path d="M12 4c5 0 8.5 5.5 9.4 7.3a1.4 1.4 0 0 1 0 1.4C20.5 14.5 17 20 12 20S3.5 14.5 2.6 12.7a1.4 1.4 0 0 1 0-1.4C3.5 9.5 7 4 12 4Zm0 3.5A4.5 4.5 0 1 0 12 16a4.5 4.5 0 0 0 0-8.5Zm0 2.2a2.3 2.3 0 1 1 0 4.6 2.3 2.3 0 0 1 0-4.6Z" />
  ),
  public: (
    <path d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm6.93 8h-3a15.6 15.6 0 0 0-1.2-5.44A7.02 7.02 0 0 1 18.93 11ZM12 5.08c.83 1.02 1.86 2.98 2.15 5.92H9.85c.29-2.94 1.32-4.9 2.15-5.92ZM9.85 13h4.3c-.29 2.94-1.32 4.9-2.15 5.92-.83-1.02-1.86-2.98-2.15-5.92ZM9.27 5.56A15.6 15.6 0 0 0 8.07 11h-3a7.02 7.02 0 0 1 4.2-5.44ZM5.07 13h3a15.6 15.6 0 0 0 1.2 5.44A7.02 7.02 0 0 1 5.07 13Zm9.66 5.44A15.6 15.6 0 0 0 15.93 13h3a7.02 7.02 0 0 1-4.2 5.44Z" />
  ),
}

function StatTile({
  label,
  value,
  tone,
  icon,
}: {
  label: string
  value: number
  tone?: Sensitivity
  icon: keyof typeof STAT_ICONS
}) {
  const color = tone ? `var(--tier-${tone})` : 'var(--accent)'
  return (
    <div
      className="flex items-center gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 shadow-sm"
      style={{ borderLeft: `3px solid ${color}` }}
    >
      <svg width="18" height="18" viewBox="0 0 24 24" fill={color} aria-hidden="true" className="shrink-0 opacity-90">
        {STAT_ICONS[icon]}
      </svg>
      <div className="flex flex-col gap-0.5">
        <span className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">{label}</span>
        <span className="text-2xl leading-none font-bold tabular-nums" style={{ color: tone ? color : 'var(--ink)' }}>
          {value}
        </span>
      </div>
    </div>
  )
}

function StatTileSkeleton() {
  return (
    <div className="flex items-center gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 shadow-sm">
      <div className="h-[18px] w-[18px] shrink-0 animate-pulse rounded bg-[var(--surface-sunken)]" />
      <div className="flex flex-col gap-1.5">
        <div className="h-2.5 w-14 animate-pulse rounded bg-[var(--surface-sunken)]" />
        <div className="h-6 w-10 animate-pulse rounded bg-[var(--surface-sunken)]" />
      </div>
    </div>
  )
}

function RecentActivitySkeleton() {
  return (
    <div className="overflow-hidden rounded-xl border border-[var(--border)]">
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
          {[0, 1, 2].map((i) => (
            <tr key={i} className="border-t border-[var(--border)]">
              <td className="px-3 py-2.5">
                <div className="h-3.5 w-32 animate-pulse rounded bg-[var(--surface-sunken)]" />
              </td>
              <td className="px-3 py-2.5">
                <div className="h-3.5 w-16 animate-pulse rounded bg-[var(--surface-sunken)]" />
              </td>
              <td className="px-3 py-2.5">
                <div className="h-3.5 w-6 animate-pulse rounded bg-[var(--surface-sunken)]" />
              </td>
              <td className="px-3 py-2.5">
                <div className="h-5 w-20 animate-pulse rounded-full bg-[var(--surface-sunken)]" />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function EmptyActivityState() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-[var(--border)] bg-[var(--surface)] px-6 py-12 text-center">
      <svg
        width="36"
        height="36"
        viewBox="0 0 24 24"
        fill="none"
        stroke="var(--ink-faint)"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <rect x="4" y="3" width="13" height="18" rx="1.5" />
        <path d="M8 8h5M8 12h5M8 16h2" />
        <circle cx="17.5" cy="17.5" r="3.5" />
        <path d="m20.5 20.5 2 2" />
      </svg>
      <div>
        <p className="text-sm font-medium text-[var(--ink)]">No scans yet</p>
        <p className="mt-1 max-w-xs text-xs text-[var(--ink-faint)]">
          Run your first scan to see activity and classification stats here.
        </p>
      </div>
      <Link
        to="/scan"
        className="rounded-full bg-[var(--accent)] px-4 py-1.5 text-sm font-semibold text-white transition-opacity hover:opacity-90"
      >
        Run your first scan
      </Link>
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
            className="rounded-full bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white shadow-sm transition-all hover:-translate-y-px hover:opacity-90 hover:shadow"
          >
            New scan
          </Link>
          <Link
            to="/scans"
            className="rounded-full border border-[var(--border)] px-4 py-2 text-sm font-semibold text-[var(--ink)] transition-colors hover:bg-[var(--surface-sunken)]"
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

        {scans === null && !error && (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {[0, 1, 2, 3].map((i) => (
                <StatTileSkeleton key={i} />
              ))}
            </div>
            <div className="h-3 w-full animate-pulse rounded-full bg-[var(--surface-sunken)]" />
          </>
        )}

        {scans !== null && total === 0 && <EmptyActivityState />}

        {scans !== null && total > 0 && (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatTile label="Scans" value={total} icon="scans" />
              <StatTile label="Restricted" value={tierCounts.restricted} tone="restricted" icon="restricted" />
              <StatTile label="Confidential" value={tierCounts.confidential} tone="confidential" icon="confidential" />
              <StatTile label="Public" value={tierCounts.public} tone="public" icon="public" />
            </div>

            <div className="flex h-2.5 w-full overflow-hidden rounded-full border border-[var(--border)] shadow-sm">
              {TIERS.map(
                (tier) =>
                  tierCounts[tier] > 0 && (
                    <div
                      key={tier}
                      className="transition-[width] duration-300"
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
                  {capitalize(tier)} ({tierCounts[tier]})
                </span>
              ))}
            </div>
          </>
        )}
      </section>

      {(scans === null || recent.length > 0) && !error && (
        <section className="flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
              Recent activity
            </h2>
            <Link to="/scans" className="text-xs text-[var(--accent-ink)] hover:underline">
              View all →
            </Link>
          </div>

          {scans === null && <RecentActivitySkeleton />}

          {scans !== null && (
            <div className="overflow-x-auto rounded-lg border border-[var(--border)] shadow-sm">
              <table className="w-full min-w-[480px] border-collapse text-sm">
                <thead>
                  <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                    <th className="px-3 py-2.5">When</th>
                    <th className="px-3 py-2.5">Type</th>
                    <th className="px-3 py-2.5">Matches</th>
                    <th className="px-3 py-2.5">Classification</th>
                  </tr>
                </thead>
                <tbody>
                  {recent.map((row) => (
                    <tr
                      key={row.id}
                      className="border-t border-[var(--border)] transition-colors hover:bg-[var(--surface-sunken)]"
                    >
                      <td className="px-3 py-2.5">
                        <Link to={`/scans/${row.id}`} className="text-[var(--accent-ink)] hover:underline">
                          {new Date(row.created_at).toLocaleString()}
                        </Link>
                      </td>
                      <td className="px-3 py-2.5 font-mono text-xs">{row.scan_type}</td>
                      <td className="px-3 py-2.5 tabular-nums">{row.match_count}</td>
                      <td className="px-3 py-2.5">
                        <SensitivityBadge tier={row.classification} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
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
              className="rounded-full border border-[var(--border)] bg-[var(--surface)] px-3.5 py-1.5 text-sm font-medium text-[var(--ink)] shadow-sm transition-all hover:-translate-y-px hover:border-[var(--accent)] hover:bg-[var(--accent-soft)] hover:text-[var(--accent-ink)] hover:shadow"
            >
              {capitalize(p)}
            </Link>
          ))}
        </div>
      </section>
    </div>
  )
}
