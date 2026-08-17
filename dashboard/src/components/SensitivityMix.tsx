import type { Sensitivity } from '../types'

const TIERS: Sensitivity[] = ['restricted', 'confidential', 'internal', 'public']

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export default function SensitivityMix({
  total,
  tierCounts,
}: {
  total: number
  tierCounts: Record<Sensitivity, number>
}) {
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm">
      <h2 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">Sensitivity mix</h2>

      <div className="flex h-3 gap-0.5 overflow-hidden rounded-full bg-[var(--surface-sunken)]">
        {TIERS.map((tier) => (
          <div
            key={tier}
            style={{
              width: total > 0 ? `${(tierCounts[tier] / total) * 100}%` : 0,
              background: `var(--tier-${tier})`,
            }}
          />
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-[var(--ink-muted)]">
        {TIERS.map((tier) => (
          <span key={tier} className="flex items-center gap-1.5">
            <span className="h-2 w-2 shrink-0 rounded-[2px]" style={{ background: `var(--tier-${tier})` }} />
            {capitalize(tier)}
            <b className="font-mono font-semibold text-[var(--ink)] tabular-nums">{tierCounts[tier]}</b>
          </span>
        ))}
      </div>
    </div>
  )
}
