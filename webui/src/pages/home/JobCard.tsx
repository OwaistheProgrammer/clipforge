// One video on the home page: thumbnail, short name, status and (while queued or running) progress.
import * as stylex from '@stylexjs/stylex';
import {AspectRatio} from '@astryxdesign/core/AspectRatio';
import {Badge} from '@astryxdesign/core/Badge';
import {Center} from '@astryxdesign/core/Center';
import {ClickableCard} from '@astryxdesign/core/ClickableCard';
import {Icon} from '@astryxdesign/core/Icon';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Section} from '@astryxdesign/core/Section';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {FilmIcon} from '@heroicons/react/24/outline';
import type {JobSummary, Task} from '../../lib/api';
import {fmtDate, fmtDuration, humanStep, plural} from '../../lib/format';
import {hrefJob} from '../../lib/router';
import {sourceName, stepPercent} from './jobName';

const styles = stylex.create({
  thumb: {width: '100%', height: '100%', objectFit: 'cover', display: 'block'},
  noThumb: {backgroundColor: 'var(--color-background-muted)'},
});

const STATE: Record<string, [string, 'success' | 'info' | 'error' | 'neutral']> = {
  done: ['Fertig', 'success'],
  selected: ['Auswahl bereit', 'info'],
  running: ['Läuft …', 'info'],
  failed: ['Fehlgeschlagen', 'error'],
};

export function JobCard({j, task}: {j: JobSummary; task: Task | null}) {
  const state = STATE[j.state] || [j.state, 'neutral'];
  const running = task?.state === 'running';
  const name = sourceName(j.source);
  const title = j.title || name || 'Ohne Titel';
  return (
    <ClickableCard label={`${title} öffnen`} href={hrefJob(j.job_id)} padding={0}>
      <AspectRatio ratio={16 / 9}>
        {j.thumb ? (
          <img src={j.thumb} alt="" loading="lazy" {...stylex.props(styles.thumb)} />
        ) : (
          <Center xstyle={styles.noThumb}>
            <Icon icon={FilmIcon} size="lg" color="secondary" />
          </Center>
        )}
      </AspectRatio>
      <Section variant="transparent" padding={4}>
        <VStack gap={2}>
          <VStack gap={0.5}>
            <Heading level={3} maxLines={2}>
              {title}
            </Heading>
            {j.title && name && (
              <Text type="supporting" color="secondary" maxLines={1}>
                {name}
              </Text>
            )}
          </VStack>
          <Text type="supporting" color="secondary">
            {[fmtDuration(j.duration_s), plural(j.clips, 'Clip', 'Clips'), fmtDate(j.created_at)].filter(Boolean).join(' · ')}
          </Text>
          {task && (
            <VStack gap={1}>
              {running ? (
                <ProgressBar label="Fortschritt" isLabelHidden value={stepPercent(task.step)} />
              ) : (
                <ProgressBar label="Wartet" isLabelHidden isIndeterminate variant="neutral" />
              )}
              <Text type="supporting" color="secondary" maxLines={1}>
                {running ? humanStep(task) : 'Wartet in der Warteschlange'}
              </Text>
            </VStack>
          )}
          <HStack gap={1} wrap="wrap">
            {j.pending > 0 && <Badge variant="warning" label={`${j.pending} offen`} />}
            {j.pending === 0 && j.clips > 0 && <Badge variant="success" label="Alles geprüft" />}
            <Badge variant={state[1]} label={state[0]} />
            {j.mode === 'B' && <Badge label="Modus B" />}
          </HStack>
        </VStack>
      </Section>
    </ClickableCard>
  );
}
