import type { ReactNode } from 'react'
import type { Sensitivity } from '../types'
import { describeReportSource, type ReportMatch } from '../lib/reportExport'
import DonutChart from './DonutChart'
import SensitivityBadge from './SensitivityBadge'
import SingleScanExportButtons from './SingleScanExportButtons'
import MatchesTable from './MatchesTable'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export default function ScanReportView({
  id,
  scanType,
  mode,
  policy,
  classification,
  source,
  createdAt,
  triggeredBy,
  matches,
  filenamePrefix = 'argus-scan-report',
  extra,
}: {
  id: string
  scanType: string
  mode: string
  policy: string
  classification: Sensitivity
  source: Record<string, unknown>
  createdAt?: string
  triggeredBy?: string | null
  matches: ReportMatch[]
  filenamePrefix?: string
  extra?: ReactNode
}) {
  const total = matches.length
  const tierCounts = TIERS.reduce(
    (acc, tier) => {
      acc[tier] = matches.filter((m) => m.sensitivity === tier).length
      return acc
    },
    {} as Record<Sensitivity, number>,
  )
  const segments = TIERS.map((tier) => ({ value: tierCounts[tier], color: `var(--tier-${tier})`, label: capitalize(tier) }))

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <SensitivityBadge tier={classification} />
              <span className="font-mono text-xs text-[var(--ink-faint)]">{id}</span>
            </div>
            <p className="text-sm text-[var(--ink-muted)]">
              {scanType} · {mode} · policy <code>{policy}</code> · {describeReportSource(source)}
              {createdAt && <> · {new Date(createdAt).toLocaleString()}</>}
              {triggeredBy && <> · triggered by {triggeredBy}</>}
            </p>
          </div>
          <SingleScanExportButtons
            scan={{ id, scanType, mode, policy, classification, source, createdAt, matches }}
            filenamePrefix={filenamePrefix}
          />
        </div>

        {total > 0 && (
          <div className="flex flex-wrap items-center gap-6 border-t border-[var(--border)] pt-4">
            <DonutChart
              segments={segments}
              size={96}
              thickness={14}
              centerLabel={{ value: String(total), caption: total === 1 ? 'match' : 'matches' }}
            />
            <div className="flex flex-1 flex-wrap gap-x-6 gap-y-2">
              {TIERS.filter((tier) => tierCounts[tier] > 0).map((tier) => (
                <div key={tier} className="flex items-center gap-2 text-sm text-[var(--ink-muted)]">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: `var(--tier-${tier})` }} />
                  {capitalize(tier)}
                  <span className="font-mono text-[var(--ink)] tabular-nums">{tierCounts[tier]}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {extra}

      <div>
        <p className="mb-2 text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
          Matches ({total})
        </p>
        <MatchesTable matches={matches} scanId={id} />
      </div>
    </div>
  )
}
