import type { Confidence, Sensitivity } from '../types'
import ConfidenceBadge from './ConfidenceBadge'
import SensitivityBadge from './SensitivityBadge'

interface MatchLike {
  type: string
  start: number
  end: number
  confidence: Confidence
  sensitivity: Sensitivity
  text?: string
  column?: string
  row?: number
  key?: string
  table?: string
  path?: string
}

function locationOf(m: MatchLike): string {
  if (m.table !== undefined) return `${m.table} · ${m.column ?? '—'} · row ${m.row}`
  if (m.column !== undefined) return `${m.column} · row ${m.row}`
  if (m.path !== undefined) return m.path
  return m.key ?? '—'
}

export default function MatchesTable({ matches }: { matches: MatchLike[] }) {
  if (matches.length === 0) {
    return <p className="text-sm text-[var(--ink-faint)]">No matches.</p>
  }

  const hasText = matches.some((m) => m.text !== undefined)
  const hasLocation = matches.some(
    (m) => m.column !== undefined || m.key !== undefined || m.table !== undefined || m.path !== undefined,
  )

  return (
    <div className="overflow-x-auto rounded-xl border border-[var(--border)]">
      <table className="w-full min-w-[560px] border-collapse text-sm">
        <thead>
          <tr className="bg-[var(--surface-sunken)] text-left text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
            <th className="px-3 py-2">Type</th>
            {hasText && <th className="px-3 py-2">Value</th>}
            <th className="px-3 py-2">Span</th>
            {hasLocation && <th className="px-3 py-2">Location</th>}
            <th className="px-3 py-2">Confidence</th>
            <th className="px-3 py-2">Sensitivity</th>
          </tr>
        </thead>
        <tbody>
          {matches.map((m, i) => (
            <tr key={i} className="border-t border-[var(--border)]">
              <td className="px-3 py-2 font-semibold">{m.type}</td>
              {hasText && <td className="px-3 py-2 font-mono text-xs">{m.text ?? '—'}</td>}
              <td className="px-3 py-2 font-mono text-xs text-[var(--ink-muted)]">
                {m.start}–{m.end}
              </td>
              {hasLocation && <td className="px-3 py-2 text-xs text-[var(--ink-muted)]">{locationOf(m)}</td>}
              <td className="px-3 py-2">
                <ConfidenceBadge level={m.confidence} />
              </td>
              <td className="px-3 py-2">
                <SensitivityBadge tier={m.sensitivity} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
