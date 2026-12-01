// Clip editor: preview with live captions on the left, controls (tabs) on the right.
// Route /v2/job/<job>/<clip>/edit. Port of the old editor (static/app.js, "CLIP EDITOR (M13)").
import {useCallback, useEffect, useRef, useState} from 'react';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {Heading, Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {
  ArrowLeftIcon,
  ArrowPathIcon,
  ArrowUturnLeftIcon,
  ArrowUturnRightIcon,
  CheckIcon,
  QueueListIcon,
} from '@heroicons/react/24/outline';
import {api, enc, errorText, type Clip, type Job, type Options, type Task} from '../../lib/api';
import {FORMAT_LABEL, fmtFormat, fmtSec, fmtTime, isEndState, isOpenState, KIND_LABEL, lsGet, lsSet} from '../../lib/format';
import {useQueue} from '../../lib/queue';
import {hrefJob, hrefQueue, navigate, setNavGuard, useDocumentTitle} from '../../lib/router';
import {TaskCard} from '../../components/TaskCard';
import {loadOptions} from '../NewJobDialog';
import {TrimPanel} from '../review/TrimPanel';
import {CaptionPreview} from './CaptionPreview';
import {CaptionsPanel, PicturePanel} from './LookControls';
import {TemplatesPanel} from './TemplatesPanel';
import {useEditorState} from './useEditorState';

const TABS = [
  {id: 'captions', label: 'Untertitel'},
  {id: 'picture', label: 'Bild'},
  {id: 'trim', label: 'Zeiten & Text'},
  {id: 'templates', label: 'Vorlagen'},
];

const isTextEntry = (el: EventTarget | null) => {
  const e = el as HTMLElement | null;
  if (!e) return false;
  if (e.isContentEditable || e.tagName === 'TEXTAREA' || e.tagName === 'SELECT') return true;
  return e.tagName === 'INPUT' && !['range', 'checkbox', 'radio', 'color', 'button', 'submit'].includes((e as HTMLInputElement).type);
};

const LEAVE_TEXT = 'Deine Änderungen an diesem Clip sind noch nicht gespeichert. Trotzdem weg von hier?';

export function EditorPage({jobId, clipId}: {jobId: string; clipId: string}) {
  const showToast = useToast();
  const q = useQueue();
  const ed = useEditorState(jobId, clipId);
  const {st, live} = ed;
  const isNarrow = useMediaQuery('(max-width: 960px)');
  const [job, setJob] = useState<Job | null>(null);
  const [opts, setOpts] = useState<Options | null>(null);
  const [tab, setTab] = useState(() => {
    const t = lsGet('cf.edtab');
    return TABS.some(x => x.id === t) ? (t as string) : 'captions';
  });
  const [zoneOn, setZoneOn] = useState(() => lsGet('cf.safezone') === '1');
  const [trimDirty, setTrimDirty] = useState(false);
  const [rendering, setRendering] = useState(false);
  const [renderId, setRenderId] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const clip = st?.clip || null;
  useDocumentTitle(clip ? `Bearbeiten: ${clip.title} – ClipForge` : 'Editor – ClipForge');

  const loadJob = useCallback(async () => {
    try {
      setJob(await api<Job>('GET', `/api/jobs/${enc(jobId)}`));
    } catch {
      /* the trim tab shows its own error */
    }
  }, [jobId]);
  useEffect(() => {
    loadJob();
    loadOptions().then(setOpts);
  }, [loadJob]);

  const back = hrefJob(jobId, clipId);

  // ---------------------------------------------------------------- leaving with unsaved changes
  const unsaved = ed.dirty || trimDirty;
  const unsavedRef = useRef(unsaved);
  unsavedRef.current = unsaved;
  useEffect(() => setNavGuard(() => !unsavedRef.current || window.confirm(LEAVE_TEXT)), []);
  useEffect(() => {
    const on = (e: BeforeUnloadEvent) => {
      if (!unsavedRef.current) return;
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', on);
    return () => window.removeEventListener('beforeunload', on);
  }, []);

  // ---------------------------------------------------------------- render of this video
  const openTask = q.openTaskFor(jobId);
  useEffect(() => {
    if (openTask && openTask.kind !== 'plate' && openTask.task_id !== renderId) setRenderId(openTask.task_id);
  }, [openTask, renderId]);
  const renderTask: Task | null = (renderId && q.data?.tasks.find(t => t.task_id === renderId)) || null;
  const lastState = useRef<string | null>(null);
  const reloadRef = useRef(ed.reload);
  reloadRef.current = ed.reload;
  useEffect(() => {
    const s = renderTask?.state ?? null;
    const before = lastState.current;
    lastState.current = s;
    if (!renderTask || !before || !isOpenState(before) || !isEndState(s || '')) return;
    if (s === 'done') showToast({body: 'Fertig gerendert.'});
    else if (s === 'cancelled') showToast({body: 'Abgebrochen. Fertige Clips bleiben erhalten.'});
    else showToast({type: 'error', body: renderTask.error || 'Das Rendern ist fehlgeschlagen.'});
    reloadRef.current();
    loadJob();
    if (s !== 'failed') {
      const id = window.setTimeout(() => setRenderId(null), 5000);
      return () => window.clearTimeout(id);
    }
  }, [renderTask, loadJob, showToast]);

  const startRender = async () => {
    setRendering(true);
    try {
      if (ed.dirty && !(await ed.save())) {
        setRendering(false);
        return;
      }
      const r = await api<{task_id: string}>('POST', `/api/jobs/${enc(jobId)}/render`);
      setRenderId(r.task_id);
      lastState.current = null;
      q.kick();
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
    setRendering(false);
  };

  // ---------------------------------------------------------------- keyboard
  const setZone = useCallback((on: boolean) => {
    setZoneOn(on);
    lsSet('cf.safezone', on ? '1' : '0');
  }, []);
  const keyState = useRef({ed, zoneOn, setZone, back});
  keyState.current = {ed, zoneOn, setZone, back};
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const {ed, zoneOn, setZone, back} = keyState.current;
      if (document.querySelector('dialog[open]')) return;
      const text = isTextEntry(e.target);
      const mod = e.ctrlKey || e.metaKey;
      if (mod && !e.altKey) {
        const k = e.key.toLowerCase();
        if (k === 's') {
          e.preventDefault();
          if (ed.st) ed.save();
          return;
        }
        if (text || !ed.st) return;
        if (k === 'z' && !e.shiftKey) {
          e.preventDefault();
          ed.undo();
        } else if ((k === 'z' && e.shiftKey) || k === 'y') {
          e.preventDefault();
          ed.redo();
        }
        return;
      }
      if (e.key === 'Escape') {
        if (text) {
          (e.target as HTMLElement).blur();
          return;
        }
        e.preventDefault();
        navigate(back);
        return;
      }
      if (text || e.altKey || mod || !ed.st) return;
      const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      const t = e.target as HTMLElement | null;
      if (k === ' ') {
        if (t?.closest?.('button, a, [role="button"], [role="radio"], [role="switch"], [role="tab"], [role="slider"], input')) return;
        e.preventDefault();
        window.dispatchEvent(new Event('cf-editor-toggle-play'));
      } else if (k === 's') {
        e.preventDefault();
        if (ed.live?.zone) setZone(!zoneOn);
        else showToast({body: 'Keine Plattform mit Safe Zone gewählt.', uniqueID: 'nozone'});
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [showToast]);

  const changeTab = (t: string) => {
    setTab(t);
    lsSet('cf.edtab', t);
  };

  // ---------------------------------------------------------------- render
  if (ed.error) {
    return (
      <Layout
        content={
          <LayoutContent padding={6}>
            <Banner
              status="error"
              title="Der Editor konnte nicht geöffnet werden."
              description={ed.error}
              endContent={<Button label="Zur Liste" size="sm" href={back} icon={<Icon icon={ArrowLeftIcon} size="sm" />} />}
            />
          </LayoutContent>
        }
      />
    );
  }
  if (!st || !live || !clip) {
    return (
      <Layout
        header={
          <LayoutHeader hasDivider padding={4}>
            <Skeleton height="2rem" width="40%" />
          </LayoutHeader>
        }
        content={
          <LayoutContent padding={6}>
            <Grid columns={{minWidth: 300, max: 2}} gap={6}>
              <Skeleton height="28rem" />
              <VStack gap={3}>
                <Skeleton height="3rem" width="70%" />
                <Skeleton height="3rem" />
                <Skeleton height="3rem" />
              </VStack>
            </Grid>
          </LayoutContent>
        }
      />
    );
  }

  const minS = opts?.min_s ?? 20;
  const maxS = opts?.max_s ?? 60;
  const notRendered = !clip.rendered;
  const statusText = ed.saving
    ? 'Wird gespeichert …'
    : ed.dirty
      ? 'Nicht gespeichert'
      : notRendered
        ? 'Gespeichert · wartet auf «Neu rendern»'
        : 'Gespeichert';
  const statusColor = ed.saving ? 'accent' : ed.dirty ? 'warning' : 'success';
  const busyBanner = ed.busy && (
    <Banner
      status="info"
      icon={<Spinner size="sm" />}
      title={ed.busyBy ? `Für dieses Video läuft gerade: ${KIND_LABEL[ed.busyBy.kind] || ed.busyBy.kind}.` : 'Für dieses Video läuft gerade eine Aufgabe.'}
      description="Du kannst weiter einstellen; speichern geht erst danach."
      endContent={<Button label="Warteschlange" size="sm" icon={<Icon icon={QueueListIcon} size="sm" />} href={hrefQueue()} />}
    />
  );
  const savedBanner = !ed.busy && ed.justSaved && !ed.dirty && notRendered && !renderTask && (
    <Banner
      status="success"
      title="Gespeichert."
      description="Mit «Neu rendern» entsteht der fertige Clip."
      endContent={
        <Button
          label="Neu rendern"
          variant="primary"
          size="sm"
          icon={<Icon icon={ArrowPathIcon} size="sm" />}
          isLoading={rendering}
          onClick={startRender}
        />
      }
    />
  );

  return (
    <Layout
      height="fill"
      header={
        <LayoutHeader hasDivider padding={4}>
          <HStack gap={3} vAlign="center" wrap="wrap">
            <IconButton label="Zurück zur Clip-Liste" tooltip="Zur Liste (Esc)" variant="ghost" icon={<Icon icon={ArrowLeftIcon} />} href={back} />
            <StackItem size="fill">
              <VStack gap={0.5}>
                <Heading level={1} maxLines={1}>
                  {clip.title}
                </Heading>
                <Text type="supporting" color="secondary" hasTabularNumbers>
                  {`${fmtTime(clip.start)} – ${fmtTime(clip.end)} · ${fmtSec(clip.duration_s ?? clip.end - clip.start)} · ${FORMAT_LABEL[st.format] || fmtFormat(st.format)}`}
                </Text>
              </VStack>
            </StackItem>
            <HStack gap={1} vAlign="center">
              <IconButton
                label="Rückgängig (Ctrl+Z)"
                tooltip="Rückgängig (Ctrl+Z)"
                variant="ghost"
                isDisabled={!ed.canUndo}
                icon={<Icon icon={ArrowUturnLeftIcon} />}
                onClick={ed.undo}
              />
              <IconButton
                label="Wiederholen (Ctrl+Y)"
                tooltip="Wiederholen (Ctrl+Y)"
                variant="ghost"
                isDisabled={!ed.canRedo}
                icon={<Icon icon={ArrowUturnRightIcon} />}
                onClick={ed.redo}
              />
              <Button
                label="Zurücksetzen"
                variant="ghost"
                size="sm"
                tooltip="Alle Einstellungen dieses Clips auf die Standardwerte setzen"
                onClick={ed.resetAll}
              />
            </HStack>
            <HStack gap={2} vAlign="center">
              <StatusDot variant={statusColor} label={statusText} />
              <Text type="supporting" color="secondary">{statusText}</Text>
            </HStack>
            {ed.dirty && (
              <Button
                label="Verwerfen"
                variant="ghost"
                onClick={() => {
                  if (window.confirm('Alle nicht gespeicherten Änderungen verwerfen?')) ed.discard();
                }}
              />
            )}
            <Button
              label={rendering ? 'Neu rendern' : ed.dirty ? 'Speichern und neu rendern' : 'Neu rendern'}
              size="md"
              icon={<Icon icon={ArrowPathIcon} size="sm" />}
              isDisabled={(!ed.dirty && !notRendered) || ed.busy || (!!renderTask && isOpenState(renderTask.state))}
              isLoading={rendering}
              tooltip={!ed.dirty && !notRendered ? 'Alles ist schon gerendert' : 'Nur dieser Clip wird neu erstellt'}
              onClick={startRender}
            />
            <Button
              label="Speichern"
              variant="primary"
              icon={<Icon icon={CheckIcon} size="sm" />}
              isDisabled={!ed.dirty || ed.busy}
              isLoading={ed.saving}
              tooltip="Speichern (Ctrl+S)"
              onClick={() => ed.save()}
            />
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent role="main" padding={isNarrow ? 4 : 6}>
          <VStack gap={5}>
            {renderTask && (
              <TaskCard
                task={renderTask}
                clipTitle={() => clip.title}
                doneText="Neu gerendert"
                onClose={() => setRenderId(null)}
              />
            )}
            {busyBanner}
            {savedBanner}
            <Grid columns={{minWidth: 320, max: 2}} gap={6}>
              <CaptionPreview ed={ed} videoRef={videoRef} isZoneOn={zoneOn} onZone={setZone} />
              <Card padding={4}>
                <VStack gap={5}>
                  <TabList value={tab} onChange={changeTab} layout="fill" size="sm">
                    {TABS.map(t => (
                      <Tab key={t.id} value={t.id} label={t.label} />
                    ))}
                  </TabList>
                  {tab === 'captions' && <CaptionsPanel ed={ed} />}
                  {tab === 'picture' && <PicturePanel ed={ed} jobId={jobId} />}
                  {tab === 'trim' &&
                    (job ? (
                      <VStack gap={3}>
                        <Text type="supporting" color="secondary">
                          Zeiten und Wörter werden sofort gespeichert. Danach braucht es eine neue Vorschau.
                        </Text>
                        <TrimPanel
                          job={job}
                          clip={clip}
                          minS={minS}
                          maxS={maxS}
                          isBusy={ed.busy}
                          mainVideo={videoRef}
                          onClose={() => changeTab('captions')}
                          onDirtyChange={setTrimDirty}
                          onSaveTimes={async (start, end) => {
                            try {
                              const c = await api<Clip>('PATCH', `/api/jobs/${enc(jobId)}/clips/${enc(clipId)}`, {start, end});
                              await ed.reload();
                              loadJob();
                              return c;
                            } catch (e) {
                              showToast({type: 'error', body: errorText(e)});
                              return null;
                            }
                          }}
                          onWordsChanged={() => {
                            ed.reload();
                            loadJob();
                          }}
                        />
                      </VStack>
                    ) : (
                      <Skeleton height="12rem" />
                    ))}
                  {tab === 'templates' && <TemplatesPanel ed={ed} />}
                </VStack>
              </Card>
            </Grid>
          </VStack>
        </LayoutContent>
      }
    />
  );
}
