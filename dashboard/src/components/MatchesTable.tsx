import { useState } from 'react'
import type { Confidence, Sensitivity } from '../types'
import { ApiError, flagFalsePositive } from '../api'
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

type FlagState = 'idle' | 'flagging' | 'flagged' | 'error'

// scanId is the match's own scan_history row id (see api/history.py) - every
// scan, sync or async, records one. Without it a match can't be flagged
// (there's no other stable identity for "this row" to send to
// POST /false-positives), so the button is simply omitted.
function FlagButton({ scanId, matchIndex }: { scanId: string; matchIndex: number }) {
  const [state, setState] = useState<FlagState>('idle')

  async function handleClick() {
    setState('flagging')
    try {
      await flagFalsePositive(scanId, matchIndex)
      setState('flagged')
    } catch (err) {
      setState('error')
      console.error(err instanceof ApiError ? err.message : 'Could not flag this match.')
    }
  }

  if (state === 'flagged') {
    return <span className="text-xs font-medium text-[var(--ink-faint)]">Flagged</span>
  }

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={state === 'flagging'}
      className="rounded-full border border-[var(--border)] px-2.5 py-1 text-xs font-medium text-[var(--ink-muted)] transition-colors hover:border-[var(--tier-confidential)] hover:text-[var(--tier-confidential)] disabled:cursor-not-allowed disabled:opacity-50"
    >
      {state === 'flagging' ? 'Flagging…' : state === 'error' ? 'Retry flag' : 'Mark as false positive'}
    </button>
  )
}

export default function MatchesTable({ matches, scanId }: { matches: MatchLike[]; scanId?: string }) {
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
            {scanId && <th className="px-3 py-2" />}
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
              {scanId && (
                <td className="px-3 py-2">
                  <FlagButton scanId={scanId} matchIndex={i} />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
