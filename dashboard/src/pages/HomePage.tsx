import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, getScanStats, listScans } from '../api'
import { POLICIES, type ScanHistorySummary, type ScanStats, type Sensitivity } from '../types'
import SensitivityBadge from '../components/SensitivityBadge'
import SensitivityMix from '../components/SensitivityMix'
import ActiveScansPanel from '../components/ActiveScansPanel'
import ScheduledScanBanner from '../components/ScheduledScanBanner'
import { ACTIVE_STATUSES, useJobs } from '../hooks/useJobs'
import { useScheduledScanNotifications } from '../hooks/useScheduledScanNotifications'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

const eyebrow = 'text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase'
const card = 'rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-sm'

function StatCard({ label, value, tone, caption }: { label: string; value: number; tone?: Sensitivity; caption: string }) {
  return (
    <div className={`flex flex-col gap-1.5 p-5 ${card}`}>
      <span className={eyebrow}>{label}</span>
      <span
        className="text-3xl leading-none font-semibold tabular-nums"
        style={{ color: tone ? `var(--tier-${tone})` : 'var(--ink)' }}
      >
        {value}
      </span>
      <span className="text-xs text-[var(--ink-faint)]">{caption}</span>
    </div>
  )
}

function StatCardSkeleton() {
  return (
    <div className={`flex flex-col gap-2 p-5 ${card}`}>
      <div className="h-2.5 w-14 animate-pulse rounded bg-[var(--surface-sunken)]" />
      <div className="h-7 w-10 animate-pulse rounded bg-[var(--surface-sunken)]" />
      <div className="h-2.5 w-16 animate-pulse rounded bg-[var(--surface-sunken)]" />
    </div>
  )
}

function EmptyActivityState() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-[var(--border)] bg-[var(--surface)] px-6 py-14 text-center">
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

// Built-in packs only (not usePolicyOptions' full list) - Home's quick-links
// are meant to showcase the shipped packs, not surface every custom policy
// someone's created; New scan's own selector still lists custom ones.
function QuickStart() {
  return (
    <div className={`flex flex-col gap-3 p-5 ${card}`}>
      <div>
        <h2 className={eyebrow}>Start a scan</h2>
        <p className="mt-0.5 text-xs text-[var(--ink-faint)]">
          Pick a policy pack to jump into New scan with it pre-selected.
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        {POLICIES.map((p) => (
          <Link
            key={p}
            to={`/scan?policy=${p}`}
            className="flex items-center justify-between rounded-lg border border-[var(--border)] px-3.5 py-2.5 text-sm font-medium text-[var(--ink)] transition-colors hover:border-[var(--accent)] hover:bg-[var(--accent-soft)] hover:text-[var(--accent-ink)]"
          >
            {capitalize(p)}
            <span aria-hidden="true">→</span>
          </Link>
        ))}
      </div>
    </div>
  )
}

export default function HomePage() {
  // Two separate fetches on purpose: `stats` gives real aggregate counts
  // (COUNT(*) server-side, via GET /scans/stats) for the stat cards and
  // Sensitivity mix, while `scans` is just enough rows to populate the
  // "Recent activity" table. listScans caps `limit` at 200 server-side -
  // deriving the total/tier breakdown from that fetched list's length used
  // to silently stop growing and skew once real history passed 200 rows.
  const [scans, setScans] = useState<ScanHistorySummary[] | null>(null)
  const [stats, setStats] = useState<ScanStats | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    Promise.all([listScans({ limit: 10 }), getScanStats()])
      .then(([rows, scanStats]) => {
        if (!cancelled) {
          setScans(rows)
          setStats(scanStats)
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load recent activity.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  const total = stats?.total ?? 0
  const tierCounts = TIERS.reduce(
    (acc, tier) => {
      acc[tier] = stats?.[tier] ?? 0
      return acc
    },
    {} as Record<Sensitivity, number>,
  )
  const recent = scans?.slice(0, 6) ?? []
  const { jobs } = useJobs(50)
  const { notifications: scheduledNotifications, markSeen } = useScheduledScanNotifications(5)
  const unseenScheduled = (scheduledNotifications ?? []).filter((n) => !n.seen)
  const seenScheduled = (scheduledNotifications ?? []).filter((n) => n.seen)
  const hasJobsPanel =
    (jobs ?? []).some((j) => ACTIVE_STATUSES.has(j.status) || j.status === 'failure' || j.result?.error) ||
    seenScheduled.length > 0

  return (
    <div className="flex flex-col gap-8">
      {/* Above everything, including the loading skeleton below - a completed
          scheduled scan needs to be the first thing noticed on landing here,
          not buried inside a panel that might not even be visible yet. */}
      <ScheduledScanBanner notifications={unseenScheduled} onDismiss={markSeen} />

      <section className="flex flex-wrap items-end justify-between gap-5">
        <div className="flex max-w-xl flex-col gap-2">
          <span className={eyebrow}>Overview</span>
          <h1 className="text-3xl font-bold tracking-tight text-[var(--ink)]">Argus</h1>
          <p className="text-[15px] leading-relaxed text-[var(--ink-muted)]">
            {scans !== null && total > 0
              ? `${total} scan${total === 1 ? '' : 's'} recorded${
                  tierCounts.restricted > 0 ? ` · ${tierCounts.restricted} held restricted data` : ''
                }.`
              : 'Finds and classifies sensitive Pakistani data — CNIC, IBAN, NTN, mobile numbers, medical record numbers, and passport numbers — across pasted text, uploaded files, database tables, and S3-compatible storage.'}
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
        <div className="rounded-lg border border-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)] px-4 py-3 text-sm text-[var(--tier-restricted)]">
          {error}
        </div>
      )}

      {scans === null && !error && (
        <div className="flex flex-col gap-5">
          <div className="grid grid-cols-2 gap-5 sm:grid-cols-3 lg:grid-cols-5">
            {[0, 1, 2, 3, 4].map((i) => (
              <StatCardSkeleton key={i} />
            ))}
          </div>
          <StatCardSkeleton />
        </div>
      )}
      {scans !== null && total === 0 && <EmptyActivityState />}

      {scans !== null && total > 0 && (
        <>
          <div className="grid grid-cols-2 items-start gap-5 sm:grid-cols-3 lg:grid-cols-5">
            <StatCard label="Total classified" value={total} caption="files scanned" />
            <StatCard
              label="Restricted"
              value={tierCounts.restricted}
              tone="restricted"
              caption={`${Math.round((tierCounts.restricted / total) * 100)}% of scans`}
            />
            <StatCard
              label="Confidential"
              value={tierCounts.confidential}
              tone="confidential"
              caption={`${Math.round((tierCounts.confidential / total) * 100)}% of scans`}
            />
            <StatCard
              label="Internal"
              value={tierCounts.internal}
              tone="internal"
              caption={`${Math.round((tierCounts.internal / total) * 100)}% of scans`}
            />
            <StatCard
              label="Public"
              value={tierCounts.public}
              tone="public"
              caption={`${Math.round((tierCounts.public / total) * 100)}% of scans`}
            />
          </div>

          <SensitivityMix total={total} tierCounts={tierCounts} />

          {stats && (
            <section className="flex flex-col gap-3">
              <div>
                <h2 className={eyebrow}>Data points found</h2>
                <p className="mt-0.5 text-xs text-[var(--ink-faint)]">
                  Individual matches across every scan, by their own tier — not scan counts above. A scan's
                  own classification is only its single highest-tier match, so a large file with one
                  restricted item counts entirely as restricted there even if it also holds hundreds of
                  lower-tier matches; this counts each of those matches separately instead.
                </p>
              </div>
              <div className="grid grid-cols-2 items-start gap-5 sm:grid-cols-4">
                <StatCard label="Restricted" value={stats.match_totals.restricted} tone="restricted" caption="matches" />
                <StatCard label="Confidential" value={stats.match_totals.confidential} tone="confidential" caption="matches" />
                <StatCard label="Internal" value={stats.match_totals.internal} tone="internal" caption="matches" />
                <StatCard label="Public" value={stats.match_totals.public} tone="public" caption="matches" />
              </div>
            </section>
          )}

          <div className={`grid grid-cols-1 items-start gap-5 ${hasJobsPanel ? 'lg:grid-cols-2' : ''}`}>
            {hasJobsPanel && <ActiveScansPanel jobs={jobs ?? []} scheduledNotifications={seenScheduled} />}

            <section className="flex flex-col gap-3">
              <div className="flex items-center justify-between">
                <h2 className={eyebrow}>Recent activity</h2>
                <Link to="/scans" className="text-xs font-medium text-[var(--accent-ink)] hover:underline">
                  View all →
                </Link>
              </div>
              <div className={`overflow-x-auto ${card}`}>
                <table className="w-full min-w-[480px] border-collapse text-sm">
                  <thead>
                    <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                      <th className="px-4 py-2.5">When</th>
                      <th className="px-4 py-2.5">Type</th>
                      <th className="px-4 py-2.5">Matches</th>
                      <th className="px-4 py-2.5">Classification</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recent.map((row) => (
                      <tr
                        key={row.id}
                        className="border-t border-[var(--border)] transition-colors hover:bg-[var(--surface-sunken)]"
                      >
                        <td className="px-4 py-3">
                          <Link to={`/scans/${row.id}`} className="text-[var(--accent-ink)] hover:underline">
                            {new Date(row.created_at).toLocaleString()}
                          </Link>
                        </td>
                        <td className="px-4 py-3 font-mono text-xs">{row.scan_type}</td>
                        <td className="px-4 py-3 tabular-nums">{row.match_count}</td>
                        <td className="px-4 py-3">
                          <SensitivityBadge tier={row.classification} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>

          <QuickStart />
        </>
      )}

      {scans !== null && total === 0 && !error && (
        <section className="flex flex-col gap-3">
          <div>
            <h2 className={eyebrow}>Start a scan with a policy pack</h2>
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
      )}
    </div>
  )
}
