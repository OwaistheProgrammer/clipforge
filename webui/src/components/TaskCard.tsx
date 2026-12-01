// Progress card of one task (a run or render of the open video). Also the log viewer used by the queue page.
import {useEffect, useRef, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {Icon} from '@astryxdesign/core/Icon';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {Timer} from '@astryxdesign/core/Timer';
import {
  CheckCircleIcon,
  ExclamationTriangleIcon,
  InformationCircleIcon,
  QueueListIcon,
  StopCircleIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import {api, enc, type Task} from '../lib/api';
import {cancelNote, fmtClock, humanStep, isEndState, KIND_RUN_TITLE} from '../lib/format';
import {hrefQueue} from '../lib/router';
import {useQueue} from '../lib/queue';

const styles = stylex.create({
  log: {
    margin: 0,
    maxHeight: '16rem',
    overflow: 'auto',
    padding: 'var(--spacing-3)',
    borderRadius: 'var(--radius-element)',
    backgroundColor: 'var(--color-background-muted)',
    color: 'var(--color-text-secondary)',
    fontFamily: 'var(--font-family-code)',
    fontSize: 'var(--text-code-size)',
    lineHeight: 'var(--text-code-leading)',
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word',
  },
});

/** Full log of a task (fetched while shown; live while the task runs). */
export function TaskLog({task, lines}: {task: Task; lines?: string[]}) {
  const [log, setLog] = useState<string[] | null>(lines ?? null);
  const ref = useRef<HTMLPreElement>(null);
  const running = !isEndState(task.state);
  useEffect(() => {
    if (lines) {
      setLog(lines);
      return;
    }
    let stop = false;
    let timer: number | undefined;
    const load = async () => {
      try {
        const full = await api<Task>('GET', `/api/tasks/${enc(task.task_id)}`);
        if (!stop) setLog(full.log || []);
        if (!stop && !isEndState(full.state)) timer = window.setTimeout(load, 1500);
      } catch {
        if (!stop) setLog(l => l ?? []);
      }
    };
    load();
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [task.task_id, running, lines]);
  useEffect(() => {
    const el = ref.current;
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 48) el.scrollTop = el.scrollHeight;
  }, [log]);
  return (
    <pre ref={ref} {...stylex.props(styles.log)} tabIndex={0} aria-label="Protokoll">
      {log === null ? 'Wird geladen …' : log.slice(-200).join('\n') || 'Noch keine Einträge.'}
    </pre>
  );
}

export function CancelDialog({task, isOpen, onOpenChange}: {task: Task; isOpen: boolean; onOpenChange: (o: boolean) => void}) {
  const q = useQueue();
  return (
    <AlertDialog
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      title="Aufgabe abbrechen?"
      description={cancelNote(task)}
      actionLabel="Ja, abbrechen"
      cancelLabel="Weiterlaufen lassen"
      onAction={() => {
        onOpenChange(false);
        q.cancel(task);
      }}
    />
  );
}

interface Props {
  task: Task;
  clipTitle?: (id: string) => string | null;
  doneText?: string;
  hint?: string | null;
  onClose?: () => void;
}

export function TaskCard({task: t, clipTitle, doneText = 'Fertig', hint, onClose}: Props) {
  const q = useQueue();
  const [confirm, setConfirm] = useState(false);
  const running = t.state === 'running';
  const queued = t.state === 'queued';
  const open = running || queued;
  const paused = !!q.data?.paused;
  const runningOther = (q.data?.tasks || []).some(x => x.state === 'running' && x.task_id !== t.task_id);

  let icon;
  let title: string;
  let step: string;
  if (queued) {
    icon = <Icon icon={QueueListIcon} color="secondary" />;
    title = t.position ? `In der Warteschlange, Platz ${t.position}` : 'In der Warteschlange';
    step = paused
      ? 'Die Warteschlange ist pausiert. Mit «Fortsetzen» geht es weiter.'
      : t.position === 1
        ? runningOther
          ? 'Startet, sobald die laufende Aufgabe fertig ist.'
          : 'Startet gleich …'
        : t.position && t.position > 1
          ? `Vorher ${t.position - 1 === 1 ? 'kommt noch 1 Aufgabe' : `kommen noch ${t.position - 1} Aufgaben`}.`
          : 'Wartet auf den Start …';
  } else if (running) {
    icon = <Spinner size="lg" aria-label="Läuft" />;
    title = KIND_RUN_TITLE[t.kind] || 'Läuft …';
    step = t.cancel ? 'Wird abgebrochen – stoppt nach dem aktuellen Schritt …' : humanStep(t, clipTitle);
  } else if (t.state === 'cancelled') {
    icon = <Icon icon={StopCircleIcon} color="secondary" />;
    title = 'Abgebrochen';
    step = 'Bereits fertige Schritte bleiben gespeichert.';
  } else if (t.state === 'done') {
    icon = <Icon icon={CheckCircleIcon} color="success" />;
    title = doneText;
    step = 'Alles fertig.';
  } else {
    icon = <Icon icon={ExclamationTriangleIcon} color="error" />;
    title = 'Das hat leider nicht geklappt';
    step = t.error || 'Unbekannter Fehler';
  }

  return (
    <Card padding={4}>
      <VStack gap={3}>
        <HStack gap={3} vAlign="center" wrap="wrap">
          {icon}
          <StackItem size="fill">
            <VStack gap={0.5}>
              <Text weight="semibold">{title}</Text>
              <Text type="supporting" color="secondary" maxLines={2}>
                {step}
              </Text>
            </VStack>
          </StackItem>
          {running && t.started ? (
            <Timer startTime={t.started * 1000} />
          ) : !queued && t.started && t.ended ? (
            <Text type="supporting" color="secondary" hasTabularNumbers>
              {fmtClock(t.ended - t.started)}
            </Text>
          ) : null}
          <HStack gap={2}>
            {open && <Button label="Warteschlange" variant="ghost" size="sm" icon={<Icon icon={QueueListIcon} size="sm" />} href={hrefQueue()} />}
            {open && !t.cancel && (
              <Button
                label="Abbrechen"
                size="sm"
                icon={<Icon icon={XMarkIcon} size="sm" />}
                onClick={() => (running ? setConfirm(true) : q.cancel(t))}
              />
            )}
            {!open && onClose && (
              <Button label="Schliessen" variant="ghost" size="sm" isIconOnly icon={<Icon icon={XMarkIcon} size="sm" />} onClick={onClose} />
            )}
          </HStack>
        </HStack>
        {open && (
          <ProgressBar
            label={title}
            isLabelHidden
            isIndeterminate={running}
            value={0}
            variant={queued ? 'neutral' : 'accent'}
          />
        )}
        {hint && open && (
          <HStack gap={2} vAlign="center">
            <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
            <Text type="supporting" color="secondary">
              {hint}
            </Text>
          </HStack>
        )}
        {!queued && (
          <Collapsible defaultIsOpen={false} trigger={<Text type="supporting">Protokoll</Text>} chevronPosition="start">
            <TaskLog task={t} />
          </Collapsible>
        )}
      </VStack>
      {running && <CancelDialog task={t} isOpen={confirm} onOpenChange={setConfirm} />}
    </Card>
  );
}
