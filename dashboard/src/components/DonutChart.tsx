interface DonutSegment {
  value: number
  color: string
  label: string
}

export default function DonutChart({
  segments,
  size = 128,
  thickness = 14,
  centerLabel,
}: {
  segments: DonutSegment[]
  size?: number
  thickness?: number
  centerLabel?: { value: string; caption: string }
}) {
  const total = segments.reduce((sum, s) => sum + s.value, 0)
  const radius = (size - thickness) / 2
  const cx = size / 2
  const cy = size / 2
  const circumference = 2 * Math.PI * radius

  let offset = 0

  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Classification distribution">
        <circle cx={cx} cy={cy} r={radius} fill="none" stroke="var(--surface-sunken)" strokeWidth={thickness} />
        {total > 0 &&
          segments
            .filter((s) => s.value > 0)
            .map((s) => {
              const length = (s.value / total) * circumference
              const el = (
                <circle
                  key={s.label}
                  cx={cx}
                  cy={cy}
                  r={radius}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={thickness}
                  strokeDasharray={`${length} ${circumference - length}`}
                  strokeDashoffset={-offset}
                  transform={`rotate(-90 ${cx} ${cy})`}
                >
                  <title>
                    {s.label}: {s.value}
                  </title>
                </circle>
              )
              offset += length
              return el
            })}
      </svg>
      {centerLabel && (
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-xl leading-none font-semibold tabular-nums text-[var(--ink)]">{centerLabel.value}</span>
          <span className="mt-1 text-[10px] font-medium tracking-wide text-[var(--ink-faint)] uppercase">
            {centerLabel.caption}
          </span>
        </div>
      )}
    </div>
  )
}
