// Overview of the whole video: heatmap (most watched), clips as bars, other moments as dots.
import {useRef, useState, type RefObject} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {Popover} from '@astryxdesign/core/Popover';
import {HStack, Stack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {Tooltip} from '@astryxdesign/core/Tooltip';
import {Heading, Text} from '@astryxdesign/core/Text';
import {PlusIcon} from '@heroicons/react/24/outline';
import type {Job, Moment, Review} from '../../lib/api';
import {clamp, fmtSec, fmtTime, needsCheck, isPending, REVIEW_LABEL} from '../../lib/format';
import {ScoreRing} from '../../components/ScoreRing';

const styles = stylex.create({
  track: {
    position: 'relative',
    height: 'calc(var(--size-element-lg) * 1.6)',
    borderRadius: 'var(--radius-element)',
    backgroundColor: 'var(--color-background-muted)',
    overflow: 'hidden',
  },
  heat: {position: 'absolute', inset: 0, width: '100%', height: '100%', pointerEvents: 'none'},
  area: {fill: 'var(--color-accent-muted)'},
  line: {fill: 'none', stroke: 'var(--color-accent)', strokeWidth: 1.5, vectorEffect: 'non-scaling-stroke'},
  clip: {
    position: 'absolute',
    bottom: 'var(--spacing-1)',
    height: '45%',
    minWidth: 'var(--spacing-1-5)',
    padding: 0,
    borderWidth: 0,
    borderRadius: 'var(--radius-inner)',
    cursor: 'pointer',
    outlineOffset: 'var(--focus-outline-offset)',
    transitionProperty: 'height, box-shadow',
    transitionDuration: 'var(--duration-fast)',
  },
  accepted: {backgroundColor: 'var(--color-success)'},
  proposed: {backgroundColor: 'var(--color-accent)', opacity: 0.6},
  needs: {backgroundColor: 'var(--color-warning)'},
  rejected: {backgroundColor: 'var(--color-icon-secondary)', opacity: 0.4},
  selected: {
    height: '88%',
    opacity: 1,
    zIndex: 1,
    boxShadow:
      '0 0 0 calc(var(--border-width) * 2) var(--color-background-surface), 0 0 0 calc(var(--border-width) * 4) var(--color-text-primary)',
  },
  moment: {
    position: 'absolute',
    top: 'var(--spacing-1-5)',
    width: 'var(--spacing-3)',
    height: 'var(--spacing-3)',
    marginInlineStart: 'calc(var(--spacing-3) / -2)',
    padding: 0,
    borderRadius: 'var(--radius-full)',
    borderStyle: 'solid',
    borderWidth: 'calc(var(--border-width) * 2)',
    borderColor: 'var(--color-icon-secondary)',
    backgroundColor: 'var(--color-background-surface)',
    cursor: 'pointer',
  },
  momentOpen: {borderColor: 'var(--color-accent)', backgroundColor: 'var(--color-accent)'},
});

function heatPath(job: Job, dur: number): {area: string; line: string} | null {
  const hm = job.heatmap || [];
  if (!hm.length) return null;
  const max = Math.max(...hm.map(p => p.value), 0.0001);
  const pts = hm.map(p => [((p.start + p.end) / 2 / dur) * 1000, 100 - (p.value / max) * 92]);
  let d = `M0 100 L0 ${pts[0][1].toFixed(1)} `;
  for (const [x, y] of pts) d += `L${x.toFixed(1)} ${y.toFixed(1)} `;
  d += `L1000 ${pts[pts.length - 1][1].toFixed(1)} L1000 100 Z`;
  return {area: d, line: 'M' + pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(' L')};
}

export function Timeline({
  job,
  selected,
  onSelect,
  onAddMoment,
  isBusy,
}: {
  job: Job;
  selected: string | null;
  onSelect: (id: string) => void;
  onAddMoment: (id: string) => void;
  isBusy: boolean;
}) {
  const dur = job.duration_s || Math.max(1, ...job.clips.map(c => c.end), ...job.moments.map(m => m.end));
  const pct = (t: number) => `${clamp((t / dur) * 100, 0, 100)}%`;
  const heat = heatPath(job, dur);
  const [pop, setPop] = useState<Moment | null>(null);
  const anchor = useRef<HTMLElement | null>(null);
  const tone = (st: Review, needs: boolean) =>
    st === 'accepted' ? styles.accepted : st === 'rejected' ? styles.rejected : needs ? styles.needs : styles.proposed;

  return (
    <VStack gap={2}>
      <HStack gap={3} vAlign="center" wrap="wrap">
        <StackItem size="fill">
          <Heading level={2}>Ganzes Video</Heading>
        </StackItem>
        <HStack gap={3} wrap="wrap" aria-hidden="true">
          {heat && <Text type="supporting" color="secondary">Kurve = meistgesehen</Text>}
          <HStack gap={1} vAlign="center">
            <StatusDot variant="success" label="Angenommen" />
            <Text type="supporting" color="secondary">Angenommen</Text>
          </HStack>
          <HStack gap={1} vAlign="center">
            <StatusDot variant="accent" label="Offen" />
            <Text type="supporting" color="secondary">Offen</Text>
          </HStack>
          <HStack gap={1} vAlign="center">
            <StatusDot variant="warning" label="Bitte prüfen" />
            <Text type="supporting" color="secondary">Bitte prüfen</Text>
          </HStack>
          <HStack gap={1} vAlign="center">
            <StatusDot variant="neutral" label="Abgelehnt" />
            <Text type="supporting" color="secondary">Abgelehnt</Text>
          </HStack>
          {job.moments.length > 0 && <Text type="supporting" color="secondary">○ Weitere Momente</Text>}
        </HStack>
      </HStack>
      <Stack as="section" aria-label="Zeitleiste des ganzen Videos" xstyle={styles.track}>
        {heat && (
          <svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true" {...stylex.props(styles.heat)}>
            <path d={heat.area} {...stylex.props(styles.area)} />
            <path d={heat.line} {...stylex.props(styles.line)} />
          </svg>
        )}
        {job.moments.map(m => (
          <button
            key={m.id}
            type="button"
            title={`${m.title} · ${fmtTime(m.start)}`}
            aria-label={`Weiterer Moment: ${m.title}, ${fmtTime(m.start)}, Score ${m.score}`}
            aria-haspopup="dialog"
            aria-expanded={pop?.id === m.id}
            onClick={e => {
              anchor.current = e.currentTarget;
              setPop(p => (p?.id === m.id ? null : m));
            }}
            style={{left: pct((m.start + m.end) / 2)}}
            {...stylex.props(styles.moment, pop?.id === m.id && styles.momentOpen)}
          />
        ))}
        {job.clips.map(c => (
          <Tooltip
            key={c.clip_id}
            hasHoverIndication={false}
            content={`${c.title} · ${fmtTime(c.start)}–${fmtTime(c.end)} · ${REVIEW_LABEL[c.review]}`}>
            <button
              type="button"
              aria-label={`Clip ${c.title}, ${fmtTime(c.start)}, ${REVIEW_LABEL[c.review]}`}
              aria-current={c.clip_id === selected ? 'true' : undefined}
              onClick={() => onSelect(c.clip_id)}
              style={{left: pct(c.start), width: `${((c.end - c.start) / dur) * 100}%`}}
              {...stylex.props(styles.clip, tone(c.review, needsCheck(c) && isPending(c)), c.clip_id === selected && styles.selected)}
            />
          </Tooltip>
        ))}
      </Stack>
      <HStack hAlign="between" aria-hidden="true">
        {[0, 0.25, 0.5, 0.75, 1].map(f => (
          <Text key={f} type="supporting" color="secondary" hasTabularNumbers>
            {fmtTime(f * dur)}
          </Text>
        ))}
      </HStack>
      <Popover
        anchorRef={anchor as RefObject<HTMLElement>}
        isOpen={!!pop}
        onOpenChange={o => !o && setPop(null)}
        label={pop ? `Moment ${pop.title}` : 'Moment'}
        width={320}
        content={
          pop ? (
            <VStack gap={3}>
              <HStack gap={3} vAlign="start">
                <ScoreRing score={pop.score} />
                <StackItem size="fill">
                  <VStack gap={0.5}>
                    <Text weight="semibold">{pop.title}</Text>
                    <Text type="supporting" color="secondary" hasTabularNumbers>
                      {`${fmtTime(pop.start)} – ${fmtTime(pop.end)} · ${fmtSec(pop.end - pop.start)}`}
                    </Text>
                  </VStack>
                </StackItem>
              </HStack>
              {pop.reason && <Text type="supporting">{pop.reason}</Text>}
              <HStack gap={2}>
                <Button
                  label="Als Clip hinzufügen"
                  variant="primary"
                  size="sm"
                  icon={<Icon icon={PlusIcon} size="sm" />}
                  isDisabled={isBusy}
                  onClick={() => {
                    const id = pop.id;
                    setPop(null);
                    onAddMoment(id);
                  }}
                />
                <Button label="Schliessen" variant="ghost" size="sm" onClick={() => setPop(null)} />
              </HStack>
            </VStack>
          ) : (
            <Text>–</Text>
          )
        }
      />
    </VStack>
  );
}
