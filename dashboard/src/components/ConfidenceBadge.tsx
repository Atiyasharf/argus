import type { Confidence } from '../types'

const STYLES: Record<Confidence, string> = {
  high: 'text-[var(--conf-high)] bg-[var(--conf-high-soft)]',
  medium: 'text-[var(--conf-medium)] bg-[var(--conf-medium-soft)]',
  low: 'text-[var(--conf-low)] bg-[var(--conf-low-soft)]',
}

export default function ConfidenceBadge({ level }: { level: Confidence }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold tracking-wide uppercase ${STYLES[level]}`}
    >
      {level}
    </span>
  )
}
