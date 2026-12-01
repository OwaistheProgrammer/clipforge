// List of clips (filter: all / open / accepted / rejected / check) and the moments that are not clips yet.
import {useEffect, useRef} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Badge} from '@astryxdesign/core/Badge';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {List, ListItem} from '@astryxdesign/core/List';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {Text} from '@astryxdesign/core/Text';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {PlusIcon, TrophyIcon} from '@heroicons/react/24/outline';
import type {Clip, Job} from '../../lib/api';
import {fmtSec, fmtTime, isPending, needsCheck, REVIEW_LABEL} from '../../lib/format';
import {ScoreRing} from '../../components/ScoreRing';

export type ClipFilter = 'all' | 'pending' | 'accepted' | 'rejected' | 'check';

export function visibleClips(job: Job, f: ClipFilter): Clip[] {
  const cs = job.clips;
  if (f === 'pending') return cs.filter(isPending);
  if (f === 'accepted') return cs.filter(c => c.review === 'accepted');
  if (f === 'rejected') return cs.filter(c => c.review === 'rejected');
  if (f === 'check') return cs.filter(needsCheck);
  return cs;
}

const styles = stylex.create({
  thumb: {
    width: 'calc(var(--size-element-lg) * 1.1)',
    aspectRatio: '9 / 16',
    objectFit: 'cover',
    borderRadius: 'var(--radius-inner)',
    backgroundColor: 'var(--color-background-muted)',
    display: 'block',
    flexShrink: 0,
  },
});

function stateOf(c: Clip): {label: string; dot: 'success' | 'warning' | 'accent' | 'neutral'} {
  if (needsCheck(c) && isPending(c)) return {label: 'Bitte prüfen', dot: 'warning'};
  if (c.review === 'accepted') return {label: REVIEW_LABEL.accepted, dot: 'success'};
  if (c.review === 'rejected') return {label: REVIEW_LABEL.rejected, dot: 'neutral'};
  return {label: REVIEW_LABEL[c.review], dot: 'accent'};
}

export function ClipList({
  job,
  filter,
  onFilter,
  selected,
  onSelect,
  onAddMoment,
  isBusy,
  hasAutoScroll = true,
  isBestSelected = false,
  onSelectBest,
}: {
  job: Job;
  filter: ClipFilter;
  onFilter: (f: ClipFilter) => void;
  selected: string | null;
  onSelect: (id: string) => void;
  onAddMoment: (id: string) => void;
  isBusy: boolean;
  /** Scroll the selected row into view (only where the list scrolls on its own, not on a phone). */
  hasAutoScroll?: boolean;
  /** The best-of entry is shown in the main area. */
  isBestSelected?: boolean;
  /** Set when the video has a best-of: adds the special first entry. */
  onSelectBest?: () => void;
}) {
  const cs = job.clips;
  const counts = {
    all: cs.length,
    pending: cs.filter(isPending).length,
    accepted: cs.filter(c => c.review === 'accepted').length,
    rejected: cs.filter(c => c.review === 'rejected').length,
    check: cs.filter(needsCheck).length,
  };
  const vis = visibleClips(job, filter);
  const listRef = useRef<HTMLElement>(null);

  // Keep the selected row in view (scrolls only the list).
  useEffect(() => {
    if (!hasAutoScroll) return;
    const row = listRef.current?.querySelector('[aria-current="true"]');
    row?.scrollIntoView({block: 'nearest'});
  }, [selected, filter, hasAutoScroll]);

  const moments = [...job.moments].sort((a, b) => (b.score ?? 0) - (a.score ?? 0));

  return (
    <VStack gap={3}>
      <HStack gap={2} vAlign="center">
        <StackItem size="fill">
          <Text weight="semibold">{counts.pending ? `${counts.pending} offen` : 'Alles geprüft'}</Text>
          <Text color="secondary">{` · ${counts.accepted} angenommen`}</Text>
        </StackItem>
        <Text type="supporting" color="secondary">{`${cs.length} Clips`}</Text>
      </HStack>
      <HStack wrap="wrap">
        <ToggleButtonGroup label="Filter" value={filter} onChange={v => onFilter(((v as ClipFilter) || 'all'))} size="sm">
          <ToggleButton label={`Alle ${counts.all}`} value="all" />
          <ToggleButton label={`Offen ${counts.pending}`} value="pending" />
          <ToggleButton label={`Angenommen ${counts.accepted}`} value="accepted" />
          <ToggleButton label={`Abgelehnt ${counts.rejected}`} value="rejected" />
          {counts.check > 0 && <ToggleButton label={`Bitte prüfen ${counts.check}`} value="check" />}
        </ToggleButtonGroup>
      </HStack>
      <VStack ref={listRef} gap={2}>
        {job.collection && onSelectBest && (
          <List density="compact" edge="flush">
            <ListItem
              itemKey="__best_of__"
              isSelected={isBestSelected}
              onClick={onSelectBest}
              startContent={<Icon icon={TrophyIcon} color="accent" />}
              label={<Text weight="medium">{`Best-of · ${job.collection.chapters.length} Kapitel`}</Text>}
              description={job.collection.url ? `Zusammenschnitt · ${fmtTime(job.collection.duration_s)}` : 'Video fehlt – neu rendern'}
              endContent={<Badge variant="info" label="Best-of" />}
            />
          </List>
        )}
        {vis.length ? (
          <List density="compact" edge="flush" header={<Text type="label">Clips</Text>}>
            {vis.map(c => {
              const st = stateOf(c);
              const rank = cs.indexOf(c) + 1;
              return (
                <ListItem
                  key={c.clip_id}
                  itemKey={c.clip_id}
                  isSelected={!isBestSelected && c.clip_id === selected}
                  onClick={() => onSelect(c.clip_id)}
                  align="start"
                  startContent={c.thumb ? <img src={c.thumb} alt="" loading="lazy" {...stylex.props(styles.thumb)} /> : undefined}
                  label={<Text maxLines={2} weight="medium">{c.title}</Text>}
                  description={
                    <HStack gap={1} vAlign="center" wrap="wrap">
                      <StatusDot variant={st.dot} label={st.label} />
                      <Text type="supporting" color="secondary" hasTabularNumbers>
                        {[
                          st.label,
                          fmtSec(c.duration_s ?? c.end - c.start),
                          c.series ? `Teil ${c.series.part}/${c.series.parts}` : null,
                          !c.rendered ? 'neu' : null,
                          `Rang ${rank}`,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </Text>
                    </HStack>
                  }
                  endContent={<ScoreRing score={c.score} />}
                />
              );
            })}
          </List>
        ) : (
          <EmptyState
            isCompact
            title={cs.length ? 'Keine Clips in dieser Ansicht' : 'Noch keine Clips'}
            description={cs.length ? 'Wähle oben einen anderen Filter.' : 'Füge unten oder in der Zeitleiste einen Moment hinzu.'}
          />
        )}
      </VStack>
      {moments.length > 0 && (
        <Collapsible defaultIsOpen={false} chevronPosition="end" trigger={<Text type="label">{`Weitere Momente (${moments.length})`}</Text>}>
          <List density="compact" edge="flush">
            {moments.map(m => (
              <ListItem
                key={m.id}
                startContent={<ScoreRing score={m.score} />}
                label={<Text maxLines={2}>{m.title}</Text>}
                description={`${fmtTime(m.start)} · ${fmtSec(m.end - m.start)}`}
                endContent={
                  <IconButton
                    label={`«${m.title}» als Clip hinzufügen`}
                    tooltip="Als Clip hinzufügen"
                    size="sm"
                    variant="ghost"
                    isDisabled={isBusy}
                    icon={<Icon icon={PlusIcon} size="sm" />}
                    onClick={() => onAddMoment(m.id)}
                  />
                }
              />
            ))}
          </List>
        </Collapsible>
      )}
    </VStack>
  );
}
