// Round 0-100 score (AI score of a clip or moment).
import * as stylex from '@stylexjs/stylex';

const styles = stylex.create({
  ring: {flexShrink: 0, display: 'block'},
  sm: {width: 'var(--size-element-md)', height: 'var(--size-element-md)'},
  lg: {width: 'calc(var(--size-element-lg) * 1.5)', height: 'calc(var(--size-element-lg) * 1.5)'},
  track: {stroke: 'var(--color-track)'},
  high: {stroke: 'var(--color-success)'},
  mid: {stroke: 'var(--color-warning)'},
  low: {stroke: 'var(--color-icon-secondary)'},
  text: {
    fill: 'var(--color-text-primary)',
    fontFamily: 'inherit',
    fontWeight: 'var(--font-weight-semibold)',
    fontVariantNumeric: 'tabular-nums',
  },
});

export function ScoreRing({score, size = 'sm', label = 'KI-Score'}: {score: number; size?: 'sm' | 'lg'; label?: string}) {
  const s = Math.round(score ?? 0);
  const r = 15.5;
  const c = 2 * Math.PI * r;
  const tone = s >= 80 ? styles.high : s >= 60 ? styles.mid : styles.low;
  return (
    <svg
      viewBox="0 0 36 36"
      role="img"
      aria-label={`${label} ${s} von 100`}
      {...stylex.props(styles.ring, size === 'lg' ? styles.lg : styles.sm)}>
      <title>{`${label} ${s} von 100`}</title>
      <circle cx="18" cy="18" r={r} fill="none" strokeWidth="3" {...stylex.props(styles.track)} />
      <circle
        cx="18"
        cy="18"
        r={r}
        fill="none"
        strokeWidth="3"
        strokeLinecap="round"
        strokeDasharray={`${(c * Math.max(0, Math.min(100, s))) / 100} ${c}`}
        transform="rotate(-90 18 18)"
        {...stylex.props(tone)}
      />
      <text x="18" y="18" textAnchor="middle" dominantBaseline="central" fontSize={s >= 100 ? 11 : 12} {...stylex.props(styles.text)}>
        {s}
      </text>
    </svg>
  );
}
