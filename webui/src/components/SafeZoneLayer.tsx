// Safe-zone overlay: shaded bands over the edges that app buttons and texts cover, dashed border around the safe area.
// Put it inside a positioned box that has the size of the video.
import * as stylex from '@stylexjs/stylex';
import {Stack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import type {SafeZone} from '../lib/api';

const styles = stylex.create({
  layer: {position: 'absolute', inset: 0, pointerEvents: 'none', zIndex: 1},
  shade: {
    position: 'absolute',
    backgroundColor: 'var(--color-overlay)',
    opacity: 0.5,
  },
  box: {
    position: 'absolute',
    borderStyle: 'dashed',
    borderWidth: 'var(--border-width)',
    borderColor: 'var(--color-on-dark)',
    boxShadow: '0 0 0 var(--border-width) var(--color-overlay)',
  },
  label: {
    position: 'absolute',
    maxWidth: '70%',
    paddingInline: 'var(--spacing-2)',
    paddingBlock: 'var(--spacing-0-5)',
    borderRadius: 'var(--radius-full)',
    backgroundColor: 'var(--color-overlay)',
    color: 'var(--color-on-dark)',
  },
});

export const hasZone = (z: SafeZone | null | undefined): z is SafeZone =>
  !!z && (['top', 'bottom', 'left', 'right'] as const).some(k => (z[k] || 0) > 0.0001);

const pct = (v: number | undefined) => `${(v || 0) * 100}%`;

export function SafeZoneLayer({zone}: {zone: SafeZone}) {
  const labels = (zone.platforms || []).join(', ');
  return (
    <Stack xstyle={styles.layer} aria-hidden="true">
      <Stack xstyle={styles.shade} style={{top: 0, left: 0, right: 0, height: pct(zone.top)}} />
      <Stack xstyle={styles.shade} style={{bottom: 0, left: 0, right: 0, height: pct(zone.bottom)}} />
      <Stack xstyle={styles.shade} style={{top: pct(zone.top), bottom: pct(zone.bottom), left: 0, width: pct(zone.left)}} />
      <Stack xstyle={styles.shade} style={{top: pct(zone.top), bottom: pct(zone.bottom), right: 0, width: pct(zone.right)}} />
      <Stack
        xstyle={styles.box}
        style={{top: pct(zone.top), bottom: pct(zone.bottom), left: pct(zone.left), right: pct(zone.right)}}
      />
      <Stack xstyle={styles.label} style={{top: `calc(${pct(zone.top)} + var(--spacing-1-5))`, left: `calc(${pct(zone.left)} + var(--spacing-1-5))`}}>
        <Text type="supporting" color="inherit">
          {hasZone(zone) ? `Sicherer Bereich${labels ? ` · ${labels}` : ''}` : `${labels || 'Plattform'}: nichts verdeckt`}
        </Text>
      </Stack>
    </Stack>
  );
}
