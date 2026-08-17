import type { Sensitivity } from '../types'
import DonutChart from './DonutChart'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export default function SensitivityMix({
  total,
  tierCounts,
  size = 112,
  thickness = 16,
}: {
  total: number
  tierCounts: Record<Sensitivity, number>
  size?: number
  thickness?: number
}) {
  const segments = TIERS.map((tier) => ({ value: tierCounts[tier], color: `var(--tier-${tier})`, label: capitalize(tier) }))
  return (
    <div className="flex flex-col gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm">
      <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">Sensitivity mix</h2>
      <div className="flex items-center gap-6">
        <DonutChart segments={segments} size={size} thickness={thickness} centerLabel={{ value: String(total), caption: 'scans' }} />
        <div className="flex flex-1 flex-col gap-2.5">
          {TIERS.map((tier) => (
            <div key={tier} className="flex items-center gap-2 text-sm text-[var(--ink-muted)]">
              <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: `var(--tier-${tier})` }} />
              <span className="flex-1">{capitalize(tier)}</span>
              <span className="font-mono text-[var(--ink)] tabular-nums">{tierCounts[tier]}</span>
              <span className="w-10 text-right text-[var(--ink-faint)]">
                {total > 0 ? Math.round((tierCounts[tier] / total) * 100) : 0}%
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
