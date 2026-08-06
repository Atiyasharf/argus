import type { Sensitivity } from '../types'

const STYLES: Record<Sensitivity, string> = {
  public: 'text-[var(--tier-public)] bg-[var(--tier-public-soft)]',
  internal: 'text-[var(--tier-internal)] bg-[var(--tier-internal-soft)]',
  confidential: 'text-[var(--tier-confidential)] bg-[var(--tier-confidential-soft)]',
  restricted: 'text-[var(--tier-restricted)] bg-[var(--tier-restricted-soft)]',
}

export default function SensitivityBadge({ tier }: { tier: Sensitivity }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold tracking-wide uppercase ${STYLES[tier]}`}
    >
      {tier}
    </span>
  )
}
