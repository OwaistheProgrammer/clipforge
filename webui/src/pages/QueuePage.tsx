// Warteschlange: running task, waiting tasks (order can be changed) and finished tasks.
// Frame from the Astryx template "library" (header with divider, padded content, stacked sections).
import {useEffect, useState} from 'react';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {List, ListItem} from '@astryxdesign/core/List';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Timer} from '@astryxdesign/core/Timer';
import {
  ArrowDownIcon,
  ArrowPathIcon,
  ArrowUpIcon,
  ArrowUturnUpIcon,
  PauseIcon,
  PlayIcon,
  QueueListIcon,
  TrashIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import type {Task} from '../lib/api';
import {fmtClock, fmtDate, humanStep, KIND_LABEL, shortLabel} from '../lib/format';
import {useQueue} from '../lib/queue';
import {hrefJob, useDocumentTitle} from '../lib/router';
import {CancelDialog, TaskLog} from '../components/TaskCard';

const STATE_DE: Record<string, {label: string; dot: 'success' | 'error' | 'neutral'}> = {
  done: {label: 'Fertig', dot: 'success'},
  failed: {label: 'Fehler', dot: 'error'},
  cancelled: {label: 'Abgebrochen', dot: 'neutral'},
};

function took(t: Task): string | null {
  if (!t.started || !t.ended) return null;
  return fmtClock(t.ended - t.started);
}

function whenText(sec: number | null | undefined): string {
  if (!sec) return '';
  return fmtDate(new Date(sec * 1000).toISOString());
}

function RunningCard({task}: {task: Task}) {
  const [confirm, setConfirm] = useState(false);
  const last = task.log?.length ? task.log[task.log.length - 1] : null;
  return (
    <Card padding={5}>
      <VStack gap={4}>
        <HStack gap={3} vAlign="start" wrap="wrap">
          <Spinner size="md" />
          <StackItem size="fill">
            <VStack gap={0.5}>
              <HStack gap={2} vAlign="center" wrap="wrap">
                <Text weight="semibold" maxLines={1}>
                  {shortLabel(task)}
                </Text>
                <Badge variant="info" label={KIND_LABEL[task.kind] || task.kind} />
              </HStack>
              <Text color="secondary">{task.cancel ? 'Wird abgebrochen …' : humanStep(task)}</Text>
            </VStack>
          </StackItem>
          {task.started && (
            <Text color="secondary" hasTabularNumbers>
              <Timer startTime={task.started * 1000} />
            </Text>
          )}
        </HStack>
        <ProgressBar isIndeterminate isLabelHidden label={`${shortLabel(task)} läuft`} />
        {last && (
          <Text type="supporting" color="secondary" maxLines={1}>
            {last}
          </Text>
        )}
        <HStack gap={2} wrap="wrap">
          {task.job_id && <Button label="Öffnen" size="sm" href={hrefJob(task.job_id)} />}
          <Button
            label={task.cancel ? 'Wird abgebrochen' : 'Abbrechen'}
            size="sm"
            variant="ghost"
            icon={<Icon icon={XMarkIcon} size="sm" />}
            isDisabled={!!task.cancel}
            onClick={() => setConfirm(true)}
          />
        </HStack>
        <Collapsible defaultIsOpen={false} chevronPosition="start" trigger={<Text type="supporting">Ganzes Protokoll</Text>}>
          <TaskLog task={task} />
        </Collapsible>
      </VStack>
      <CancelDialog task={task} isOpen={confirm} onOpenChange={setConfirm} />
    </Card>
  );
}

export function QueuePage() {
  const q = useQueue();
  const [showAll, setShowAll] = useState(false);
  const [clearAsk, setClearAsk] = useState(false);
  const [cancelAsk, setCancelAsk] = useState<Task | null>(null);
  useDocumentTitle('Warteschlange – ClipForge');

  useEffect(() => {
    q.setWatching(true);
    return () => q.setWatching(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const tasks = q.data?.tasks || [];
  const running = tasks.filter(t => t.state === 'running');
  const waiting = tasks.filter(t => t.state === 'queued').sort((a, b) => (a.position ?? 0) - (b.position ?? 0));
  const finished = tasks
    .filter(t => t.state === 'done' || t.state === 'failed' || t.state === 'cancelled')
    .sort((a, b) => (b.ended ?? 0) - (a.ended ?? 0));
  const shownFinished = showAll ? finished : finished.slice(0, 15);
  const paused = !!q.data?.paused;

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <HStack gap={4} vAlign="center" wrap="wrap">
            <StackItem size="fill">
              <VStack gap={1}>
                <Heading level={1}>Warteschlange</Heading>
                <Text color="secondary">Aufgaben laufen nacheinander. Die Reihenfolge der wartenden kannst du ändern.</Text>
              </VStack>
            </StackItem>
            {q.data && (
              <Button
                label={paused ? 'Fortsetzen' : 'Pausieren'}
                variant={paused ? 'primary' : 'secondary'}
                icon={<Icon icon={paused ? PlayIcon : PauseIcon} />}
                onClick={() => q.pause(!paused)}
              />
            )}
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent role="main" padding={6}>
          <VStack gap={8}>
            {q.error && <Banner status="error" title="Die Warteschlange ist nicht erreichbar." description={q.error} />}
            {paused && (
              <Banner
                status="warning"
                title="Pausiert"
                description={
                  running.length
                    ? 'Die laufende Aufgabe wird noch fertig, danach startet nichts Neues.'
                    : 'Es startet nichts Neues, bis du fortsetzt.'
                }
                endContent={<Button label="Fortsetzen" size="sm" onClick={() => q.pause(false)} />}
              />
            )}

            {!q.data && !q.error ? (
              <VStack gap={4}>
                <Skeleton height="10rem" />
                <Skeleton height="6rem" />
              </VStack>
            ) : !tasks.length ? (
              <Card padding={8}>
                <EmptyState
                  icon={<Icon icon={QueueListIcon} size="lg" color="secondary" />}
                  title="Die Warteschlange ist leer"
                  description="Neue Videos und «Neu rendern» erscheinen hier und laufen nacheinander."
                />
              </Card>
            ) : (
              <>
                <VStack gap={3}>
                  <Heading level={2}>Läuft gerade</Heading>
                  {running.length ? (
                    running.map(t => <RunningCard key={t.task_id} task={t} />)
                  ) : (
                    <Text color="secondary">{waiting.length && !paused ? 'Startet gleich …' : 'Nichts läuft.'}</Text>
                  )}
                </VStack>

                <VStack gap={3}>
                  <Heading level={2}>{`Wartet (${waiting.length})`}</Heading>
                  {waiting.length ? (
                    <Card padding={0}>
                      <List density="balanced">
                        {waiting.map((t, i) => (
                          <ListItem
                            key={t.task_id}
                            startContent={
                              <Text weight="semibold" color="secondary" hasTabularNumbers>
                                {`${i + 1}.`}
                              </Text>
                            }
                            label={<Text maxLines={1}>{shortLabel(t)}</Text>}
                            description={[KIND_LABEL[t.kind] || t.kind, t.created ? `seit ${whenText(t.created)}` : ''].filter(Boolean).join(' · ')}
                            endContent={
                              <HStack gap={1}>
                                {t.job_id && <Button label="Öffnen" size="sm" variant="ghost" href={hrefJob(t.job_id)} />}
                                <IconButton
                                  label="Ganz nach oben"
                                  tooltip="Ganz nach oben"
                                  size="sm"
                                  variant="ghost"
                                  isDisabled={i === 0}
                                  icon={<Icon icon={ArrowUturnUpIcon} size="sm" />}
                                  onClick={() => q.move(t, 'top')}
                                />
                                <IconButton
                                  label="Nach oben"
                                  tooltip="Nach oben"
                                  size="sm"
                                  variant="ghost"
                                  isDisabled={i === 0}
                                  icon={<Icon icon={ArrowUpIcon} size="sm" />}
                                  onClick={() => q.move(t, 'up')}
                                />
                                <IconButton
                                  label="Nach unten"
                                  tooltip="Nach unten"
                                  size="sm"
                                  variant="ghost"
                                  isDisabled={i === waiting.length - 1}
                                  icon={<Icon icon={ArrowDownIcon} size="sm" />}
                                  onClick={() => q.move(t, 'down')}
                                />
                                <IconButton
                                  label="Aus der Warteschlange nehmen"
                                  tooltip="Aus der Warteschlange nehmen"
                                  size="sm"
                                  variant="ghost"
                                  icon={<Icon icon={XMarkIcon} size="sm" />}
                                  onClick={() => setCancelAsk(t)}
                                />
                              </HStack>
                            }
                          />
                        ))}
                      </List>
                    </Card>
                  ) : (
                    <Text color="secondary">Keine wartenden Aufgaben.</Text>
                  )}
                </VStack>

                <VStack gap={3}>
                  <HStack gap={3} vAlign="center">
                    <StackItem size="fill">
                      <Heading level={2}>{`Erledigt (${finished.length})`}</Heading>
                    </StackItem>
                    {finished.length > 0 && (
                      <Button
                        label="Erledigte entfernen"
                        size="sm"
                        variant="ghost"
                        icon={<Icon icon={TrashIcon} size="sm" />}
                        onClick={() => setClearAsk(true)}
                      />
                    )}
                  </HStack>
                  {finished.length ? (
                    <Card padding={0}>
                      <List density="balanced">
                        {shownFinished.map(t => {
                          const st = STATE_DE[t.state] || STATE_DE.cancelled;
                          const d = took(t);
                          return (
                            <ListItem
                              key={t.task_id}
                              startContent={<StatusDot variant={st.dot} label={st.label} />}
                              label={<Text maxLines={1}>{shortLabel(t)}</Text>}
                              description={
                                <VStack gap={0.5}>
                                  <Text type="supporting" color="secondary" hasTabularNumbers>
                                    {[st.label, KIND_LABEL[t.kind] || t.kind, d ? `Dauer ${d}` : '', whenText(t.ended)]
                                      .filter(Boolean)
                                      .join(' · ')}
                                  </Text>
                                  {t.state === 'failed' && t.error && (
                                    <Text type="supporting" weight="medium" maxLines={3}>
                                      {`Fehler: ${t.error}`}
                                    </Text>
                                  )}
                                  {t.note && (
                                    <Text type="supporting" color="secondary" maxLines={2}>
                                      {t.note}
                                    </Text>
                                  )}
                                </VStack>
                              }
                              endContent={
                                <HStack gap={1}>
                                  {t.job_id && t.state === 'done' && (
                                    <Button label={t.kind === 'run' ? 'Clips prüfen' : 'Öffnen'} size="sm" variant="ghost" href={hrefJob(t.job_id)} />
                                  )}
                                  {t.state !== 'done' && (
                                    <IconButton
                                      label="Nochmals versuchen"
                                      tooltip="Nochmals versuchen"
                                      size="sm"
                                      variant="ghost"
                                      icon={<Icon icon={ArrowPathIcon} size="sm" />}
                                      onClick={() => q.retry(t)}
                                    />
                                  )}
                                  <IconButton
                                    label="Aus der Liste entfernen"
                                    tooltip="Aus der Liste entfernen"
                                    size="sm"
                                    variant="ghost"
                                    icon={<Icon icon={TrashIcon} size="sm" />}
                                    onClick={() => q.remove(t)}
                                  />
                                </HStack>
                              }
                            />
                          );
                        })}
                      </List>
                    </Card>
                  ) : (
                    <Text color="secondary">Noch nichts erledigt.</Text>
                  )}
                  {finished.length > 15 && (
                    <HStack>
                      <Button
                        label={showAll ? 'Weniger zeigen' : `Alle ${finished.length} zeigen`}
                        size="sm"
                        variant="ghost"
                        onClick={() => setShowAll(s => !s)}
                      />
                    </HStack>
                  )}
                  <Text type="supporting" color="secondary">
                    Entfernen löscht nur den Eintrag in dieser Liste, nicht das Video oder seine Clips.
                  </Text>
                </VStack>
              </>
            )}
          </VStack>

          <AlertDialog
            isOpen={clearAsk}
            onOpenChange={setClearAsk}
            title="Erledigte Einträge entfernen?"
            description="Nur die Liste wird kürzer. Videos und Clips bleiben erhalten."
            actionLabel="Entfernen"
            cancelLabel="Behalten"
            onAction={() => {
              setClearAsk(false);
              q.clear();
            }}
          />
          <AlertDialog
            isOpen={!!cancelAsk}
            onOpenChange={o => !o && setCancelAsk(null)}
            title="Aus der Warteschlange nehmen?"
            description={cancelAsk ? `«${shortLabel(cancelAsk)}» startet dann nicht. Du kannst die Aufgabe später nochmals einreihen.` : ''}
            actionLabel="Herausnehmen"
            cancelLabel="Behalten"
            onAction={() => {
              const t = cancelAsk;
              setCancelAsk(null);
              if (t) q.cancel(t);
            }}
          />
        </LayoutContent>
      }
    />
  );
}
