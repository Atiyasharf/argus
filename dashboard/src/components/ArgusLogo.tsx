// The "Aperture" mark: a circle, an inset ring, a center dot, and two bars
// cutting through top/bottom - built from CSS-var colors so it automatically
// matches whatever surface it sits on in both light and dark mode.
export default function ArgusLogo({ size = 32, className }: { size?: number; className?: string }) {
  const ring = size * 0.145
  const dot = size * 0.3
  const bar = size * 0.086
  const barOffset = size * 0.215

  return (
    <div
      aria-hidden="true"
      className={className}
      style={{
        width: size,
        height: size,
        borderRadius: '9999px',
        background: 'var(--accent)',
        position: 'relative',
        overflow: 'hidden',
        flexShrink: 0,
      }}
    >
      <style>{`
        @keyframes argus-logo-eye {
          0%, 100% { transform: translateX(0); }
          10%, 40% { transform: translateX(-65%); }
          50% { transform: translateX(0); }
          60%, 90% { transform: translateX(65%); }
        }
        @media (prefers-reduced-motion: reduce) {
          .argus-logo-eye { animation: none !important; }
        }
      `}</style>
      <div style={{ position: 'absolute', inset: ring, borderRadius: '9999px', background: 'var(--surface)' }} />
      <div
        className="argus-logo-eye"
        style={{
          position: 'absolute',
          inset: 0,
          margin: 'auto',
          width: dot,
          height: dot,
          borderRadius: '9999px',
          background: 'var(--accent)',
          animation: 'argus-logo-eye 6s ease-in-out infinite',
        }}
      />
      <div style={{ position: 'absolute', left: 0, right: 0, top: barOffset, height: bar, background: 'var(--surface)' }} />
      <div
        style={{ position: 'absolute', left: 0, right: 0, bottom: barOffset, height: bar, background: 'var(--surface)' }}
      />
    </div>
  )
}
