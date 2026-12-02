// Prüfliste of one video. Frame from the Astryx template "settings" (header, list panel at the start, content).
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {DropdownMenu, type DropdownMenuOption} from '@astryxdesign/core/DropdownMenu';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Grid} from '@astryxdesign/core/Grid';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Kbd} from '@astryxdesign/core/Kbd';
import {Layout, LayoutContent, LayoutHeader, LayoutPanel} from '@astryxdesign/core/Layout';
import {MetadataList, MetadataListItem} from '@astryxdesign/core/MetadataList';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {
  ArrowDownTrayIcon,
  ArrowLeftIcon,
  ArrowPathIcon,
  ScissorsIcon,
  ArchiveBoxArrowDownIcon,
  CloudArrowUpIcon,
  FilmIcon,
  TrophyIcon,
  InformationCircleIcon,
  QuestionMarkCircleIcon,
  QueueListIcon,
} from '@heroicons/react/24/outline';
import {api, enc, errorText, type Clip, type Job, type Options, type Task} from '../lib/api';
import {fmtDuration, slug, isEndState, isOpenState, isPending, lsGet, lsSet, KIND_LABEL} from '../lib/format';
import {useQueue} from '../lib/queue';
import {hrefEditor, hrefJob, hrefQueue, hrefVideos, navigate, useDocumentTitle} from '../lib/router';
import {TaskCard} from '../components/TaskCard';
import {loadOptions, NewJobDialog} from './NewJobDialog';
import {ClipList, visibleClips, type ClipFilter} from './review/ClipList';
import {ClipDetails, Player, shownFormat} from './review/ClipStage';
import {CollectionCard} from './review/CollectionCard';
import {Timeline} from './review/Timeline';
import {TrimPanel} from './review/TrimPanel';

const isTyping = (el: EventTarget | null) => {
  const e = el as HTMLElement | null;
  return !!e && (e.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName));
};

const KEYS: [string, string][] = [
  ['J ↓', 'Nächster Clip'],
  ['K ↑', 'Vorheriger Clip'],
  ['A', 'Annehmen'],
  ['X R', 'Ablehnen'],
  ['U', 'Entscheid zurücknehmen'],
  ['Space', 'Abspielen / Pause'],
  ['E', 'Zeiten und Text bearbeiten'],
  ['T', 'Titel bearbeiten'],
  ['B', 'Clip im Editor bearbeiten'],
  ['S', 'Safe Zone der Plattform zeigen'],
  ['Esc', 'Schliessen / Abbrechen'],
  ['?', 'Diese Hilfe'],
];

function ReviewSkeleton() {
  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={4}>
          <Skeleton height="2rem" width="40%" />
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={4}>
            <Skeleton height="6rem" />
            <Grid columns={{minWidth: 300, max: 2}} gap={6}>
              <Skeleton height="28rem" />
              <VStack gap={3}>
                <Skeleton height="2rem" width="70%" />
                <Skeleton height="4rem" />
                <Skeleton height="3rem" />
              </VStack>
            </Grid>
          </VStack>
        </LayoutContent>
      }
    />
  );
}

export function ReviewPage({jobId, clipId}: {jobId: string; clipId: string | null}) {
  const showToast = useToast();
  const q = useQueue();
  const isNarrow = useMediaQuery('(max-width: 960px)');
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [opts, setOpts] = useState<Options | null>(null);
  const [filter, setFilter] = useState<ClipFilter>('all');
  const [titleEdit, setTitleEdit] = useState(false);
  const [trimOpen, setTrimOpen] = useState(false);
  const [trimDirty, setTrimDirty] = useState(false);
  const [autoplay, setAutoplay] = useState(() => lsGet('cf.autoplay') !== '0');
  const [interacted, setInteracted] = useState(false);
  const [help, setHelp] = useState(false);
  const [zoneOn, setZoneOn] = useState(() => lsGet('cf.safezone') === '1');
  const [shownTaskId, setShownTaskId] = useState<string | null>(null);
  const [copying, setCopying] = useState(false);
  const [partsOpen, setPartsOpen] = useState(false);
  const [rendering, setRendering] = useState(false);
  const [showBest, setShowBest] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const jobRef = useRef<Job | null>(null);
  const trimDirtyRef = useRef(false);
  trimDirtyRef.current = trimDirty;
  jobRef.current = job;

  useDocumentTitle(job ? `${job.title} – ClipForge` : 'Prüfliste – ClipForge');

  const setZone = useCallback((on: boolean) => {
    setZoneOn(on);
    lsSet('cf.safezone', on ? '1' : '0');
  }, []);

  const sel = job ? (clipId && job.clips.find(c => c.clip_id === clipId)?.clip_id) || null : null;
  const clip = job && sel ? job.clips.find(c => c.clip_id === sel) || null : null;

  const load = useCallback(
    async (quiet = false) => {
      try {
        const j = await api<Job>('GET', `/api/jobs/${enc(jobId)}`);
        setJob(j);
        setError(null);
        return j;
      } catch (e) {
        if (!quiet) setError(errorText(e));
        else showToast({type: 'error', body: errorText(e)});
        return null;
      }
    },
    [jobId, showToast],
  );

  useEffect(() => {
    load();
    loadOptions().then(setOpts);
  }, [load]);

  // No clip in the address (or an unknown one): pick the first open clip.
  useEffect(() => {
    if (!job || sel) return;
    const first = job.clips.find(isPending) || job.clips[0];
    if (first) navigate(hrefJob(jobId, first.clip_id), {replace: true});
  }, [job, sel, jobId]);

  // First user input allows auto-play (browsers block it before).
  useEffect(() => {
    const on = () => setInteracted(true);
    window.addEventListener('pointerdown', on, {once: true});
    window.addEventListener('keydown', on, {once: true});
    return () => {
      window.removeEventListener('pointerdown', on);
      window.removeEventListener('keydown', on);
    };
  }, []);

  // ---------------------------------------------------------------- task of this video (render / run)
  const openTask = q.openTaskFor(jobId);
  useEffect(() => {
    if (openTask && openTask.task_id !== shownTaskId) setShownTaskId(openTask.task_id);
  }, [openTask, shownTaskId]);
  const shownTask: Task | null = (shownTaskId && q.data?.tasks.find(t => t.task_id === shownTaskId)) || null;
  const lastState = useRef<string | null>(null);
  useEffect(() => {
    const st = shownTask?.state ?? null;
    const before = lastState.current;
    lastState.current = st;
    if (!shownTask || !before || !isOpenState(before) || !isEndState(st || '')) return;
    let hide = 0;
    if (st === 'done') {
      showToast({body: shownTask.kind === 'run' ? 'Video fertig verarbeitet.' : 'Fertig gerendert. Die neuen Videos sind geladen.'});
      load(true);
      hide = window.setTimeout(() => setShownTaskId(null), 5000);
    } else if (st === 'cancelled') {
      showToast({body: 'Abgebrochen. Fertige Clips bleiben erhalten.'});
      load(true);
      hide = window.setTimeout(() => setShownTaskId(null), 6000);
    } else {
      showToast({type: 'error', body: shownTask.error || 'Das Rendern ist fehlgeschlagen.'});
      load(true);
    }
    return () => window.clearTimeout(hide);
  }, [shownTask, load, showToast]);

  // A task starts or stops on this video (other tab, CLI): reload to sync the lock.
  const running = q.data ? q.runningOn(jobId) : null;
  const busy = q.data ? !!running : !!job?.busy;
  const busyKey = running?.task_id ?? '';
  const prevBusy = useRef<string | null>(null);
  useEffect(() => {
    if (prevBusy.current !== null && prevBusy.current !== busyKey) load(true);
    prevBusy.current = busyKey;
  }, [busyKey, load]);

  // ---------------------------------------------------------------- selection
  const select = useCallback(
    (id: string) => {
      setShowBest(false);
      if (id === sel) return;
      if (trimOpen && trimDirty && !window.confirm('Die geänderten Zeiten sind noch nicht gespeichert. Verwerfen?')) return;
      setTitleEdit(false);
      navigate(hrefJob(jobId, id), {replace: true});
    },
    [sel, trimOpen, trimDirty, jobId],
  );

  const step = useCallback(
    (dir: number) => {
      if (!job) return;
      const vis = visibleClips(job, filter);
      if (showBest) {
        if (dir > 0 && vis[0]) select(vis[0].clip_id);
        return;
      }
      if (!vis.length) return;
      const all = job.clips;
      const i = vis.findIndex(c => c.clip_id === sel);
      if (i === -1) {
        const pos = all.findIndex(c => c.clip_id === sel);
        const next = dir > 0 ? vis.find(c => all.indexOf(c) > pos) : [...vis].reverse().find(c => all.indexOf(c) < pos);
        if (next) select(next.clip_id);
        return;
      }
      const n = vis[Math.min(vis.length - 1, Math.max(0, i + dir))];
      if (n && n.clip_id !== sel) select(n.clip_id);
    },
    [job, filter, sel, select, showBest],
  );

  // ---------------------------------------------------------------- changes
  const replaceClip = (j: Job, updated: Clip): Job => {
    const clips = j.clips.map(c => (c.clip_id === updated.clip_id ? updated : c));
    return {...j, clips, dirty: j.dirty || clips.some(c => !c.rendered)};
  };

  const patchClip = useCallback(
    async (c: Clip, body: Record<string, unknown>, optimistic?: (x: Clip) => Clip): Promise<Clip | null> => {
      if (optimistic) setJob(j => (j ? replaceClip(j, optimistic({...c})) : j));
      try {
        const updated = await api<Clip>('PATCH', `/api/jobs/${enc(jobId)}/clips/${enc(c.clip_id)}`, body);
        setJob(j => (j ? replaceClip(j, updated) : j));
        return updated;
      } catch (e) {
        setJob(j => (j ? replaceClip(j, c) : j));
        showToast({type: 'error', body: errorText(e)});
        return null;
      }
    },
    [jobId, showToast],
  );

  const decide = useCallback(
    async (id: string, review: 'accepted' | 'rejected' | 'proposed', {advance = true, quiet = false} = {}) => {
      // Latest job (the undo button of a toast calls an older copy of this function).
      const job = jobRef.current;
      if (!job) return;
      const c = job.clips.find(x => x.clip_id === id);
      if (!c || c.review === review) return;
      const prev = c.review;
      let nxt: Clip | null = null;
      if (advance && review !== 'proposed') {
        const vis = visibleClips(job, filter);
        const pos = job.clips.findIndex(x => x.clip_id === id);
        const order = [...job.clips.slice(pos + 1), ...job.clips.slice(0, pos)];
        nxt = order.find(x => isPending(x) && vis.includes(x)) || null;
      }
      const p = patchClip(c, {review}, x => ({...x, review}));
      if (nxt) select(nxt.clip_id);
      const u = await p;
      if (!u || quiet) return;
      const label = {accepted: 'Angenommen', rejected: 'Abgelehnt', proposed: 'Entscheid zurückgenommen'}[review];
      const dismiss = showToast({
        body: `${label}: «${c.title}»`,
        uniqueID: 'decide',
        endContent:
          review !== 'proposed' ? (
            <Button
              label="Rückgängig"
              variant="ghost"
              size="sm"
              onClick={() => {
                dismiss();
                decide(id, prev === 'needs_review' ? 'proposed' : prev, {advance: false, quiet: true});
                navigate(hrefJob(jobId, id), {replace: true});
              }}
            />
          ) : undefined,
      });
    },
    [filter, patchClip, select, showToast, jobId],
  );

  // All checked: tell what comes next (once per change to "nothing pending").
  const pendingCount = job ? job.clips.filter(isPending).length : -1;
  const prevPending = useRef(pendingCount);
  useEffect(() => {
    if (prevPending.current > 0 && pendingCount === 0 && job) {
      showToast({
        body: job.dirty
          ? 'Alle Clips geprüft. Jetzt noch «Neu rendern».'
          : 'Alle Clips geprüft. Die angenommenen Clips kannst du jetzt herunterladen.',
      });
    }
    prevPending.current = pendingCount;
  }, [pendingCount, job, showToast]);

  const saveTitle = async (value: string) => {
    if (!clip) return;
    const title = value.trim();
    setTitleEdit(false);
    if (!title || title === clip.title) return;
    const u = await patchClip(clip, {title}, x => ({...x, title, edited: true, rendered: false}));
    if (u) showToast({body: 'Titel gespeichert.'});
  };

  const resetClip = async () => {
    if (!clip) return;
    const u = await patchClip(clip, {reset: true});
    if (u) showToast({body: 'KI-Version wiederhergestellt.'});
  };

  const addMoment = async (id: string) => {
    try {
      const c = await api<Clip>('POST', `/api/jobs/${enc(jobId)}/moments/${enc(id)}`);
      setJob(j =>
        j
          ? {
              ...j,
              dirty: true,
              moments: j.moments.filter(m => m.id !== id),
              clips: [...j.clips, c].sort((a, b) => (b.score ?? 0) - (a.score ?? 0)),
            }
          : j,
      );
      if (filter !== 'all' && filter !== 'accepted') setFilter('all');
      navigate(hrefJob(jobId, c.clip_id), {replace: true});
      showToast({body: 'Als Clip hinzugefügt. Er wird beim nächsten Rendern erstellt.'});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const startRender = async () => {
    setRendering(true);
    try {
      const r = await api<{task_id: string}>('POST', `/api/jobs/${enc(jobId)}/render`);
      setShownTaskId(r.task_id);
      lastState.current = null;
      q.kick();
      try {
        const t = await api<Task>('GET', `/api/tasks/${enc(r.task_id)}`);
        if (t.state === 'queued' && t.position) {
          const runOther = (q.data?.tasks || []).some(x => x.state === 'running');
          if (runOther || t.position > 1 || q.data?.paused) {
            showToast({body: `In der Warteschlange, Platz ${t.position}. Du kannst weiter prüfen.`});
          }
        }
      } catch {
        /* the card polls anyway */
      }
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
    setRendering(false);
  };

  // ---------------------------------------------------------------- keyboard
  const zoneOf = (c: Clip | null) => (job && c ? job.safe_zones?.[shownFormat(c)] || null : null);
  const toggleZone = () => {
    if (zoneOf(clip)) setZone(!zoneOn);
    else showToast({body: 'Keine Plattform mit Safe Zone gewählt.', uniqueID: 'nozone'});
  };
  const activeClip = showBest ? null : clip;
  const keyState = useRef({clip: activeClip, decide, step, busy, trimOpen, titleEdit, help, toggleZone});
  keyState.current = {clip: activeClip, decide, step, busy, trimOpen, titleEdit, help, toggleZone};
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const s = keyState.current;
      if (s.help || document.querySelector('dialog[open]')) return;
      if (e.key === 'Escape') {
        if (s.titleEdit) {
          setTitleEdit(false);
          return;
        }
        if (s.trimOpen && !isTyping(e.target)) setTrimOpen(false);
        return;
      }
      if (isTyping(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === '?') {
        e.preventDefault();
        setHelp(true);
        return;
      }
      const c = s.clip;
      const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      const onButton = (e.target as HTMLElement | null)?.closest?.('button, a, [role="button"]');
      switch (k) {
        case 'j':
        case 'ArrowDown':
          e.preventDefault();
          s.step(1);
          break;
        case 'k':
        case 'ArrowUp':
          e.preventDefault();
          s.step(-1);
          break;
        case 'a':
          if (c && !s.busy) {
            e.preventDefault();
            s.decide(c.clip_id, 'accepted');
          }
          break;
        case 'x':
        case 'r':
          if (c && !s.busy) {
            e.preventDefault();
            s.decide(c.clip_id, 'rejected');
          }
          break;
        case 'u':
          if (c && !s.busy && !isPending(c)) {
            e.preventDefault();
            s.decide(c.clip_id, 'proposed');
          }
          break;
        case 'e':
          if (c) {
            e.preventDefault();
            setTrimOpen(o => !o);
          }
          break;
        case 't':
          if (c && !s.busy) {
            e.preventDefault();
            setTitleEdit(true);
          }
          break;
        case 's':
          if (c) {
            e.preventDefault();
            s.toggleZone();
          }
          break;
        case 'b':
          if (c) {
            e.preventDefault();
            if (s.trimOpen && trimDirtyRef.current && !window.confirm('Die geänderten Zeiten sind noch nicht gespeichert. Verwerfen?')) break;
            navigate(hrefEditor(jobId, c.clip_id));
          }
          break;
        case ' ': {
          if (onButton) return;
          const v = videoRef.current;
          if (v) {
            e.preventDefault();
            if (v.paused) v.play().catch(() => {});
            else v.pause();
          }
          break;
        }
        default:
          break;
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [jobId]);

  // ---------------------------------------------------------------- render
  if (error) {
    return (
      <Layout
        content={
          <LayoutContent padding={6}>
            <Banner
              status="error"
              title="Dieses Video konnte nicht geöffnet werden."
              description={error}
              endContent={
                <HStack gap={2}>
                  <Button label="Nochmals versuchen" size="sm" onClick={() => load()} />
                  <Button label="Zur Übersicht" size="sm" variant="ghost" href={hrefVideos()} />
                </HStack>
              }
            />
          </LayoutContent>
        }
      />
    );
  }
  if (!job) return <ReviewSkeleton />;

  const platforms = job.platforms?.length ? job.platforms : opts?.platforms || [];
  const platformLabel = (n: string) => platforms.find(p => p.name === n)?.label || n;
  const minS = opts?.min_s ?? 20;
  const maxS = opts?.max_s ?? 60;
  const notRendered = job.clips.filter(c => !c.rendered && c.review !== 'rejected').length;
  const othersOpen = (q.data?.tasks || []).filter(x => isOpenState(x.state)).length;
  const clipTitle = (id: string) => job.clips.find(c => c.clip_id === id)?.title || null;
  const index = clip ? job.clips.indexOf(clip) : -1;

  const saveAs = (url: string, name: string) => {
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };
  const downloadItems: DropdownMenuOption[] = [];
  for (const [n, url] of Object.entries(job.kits || {})) {
    downloadItems.push({
      label: `${platformLabel(n)}-Paket (ZIP)`,
      description: 'Angenommene Clips mit Titelbild und Text',
      icon: <Icon icon={ArchiveBoxArrowDownIcon} size="sm" />,
      onClick: () => saveAs(url, `${slug(job.title)}_${n}.zip`),
    });
  }
  if (job.collection?.url) {
    const u = job.collection.url;
    downloadItems.push({label: 'Best-of-Video', icon: <Icon icon={TrophyIcon} size="sm" />, onClick: () => saveAs(u, `${slug(job.title)}_best-of.mp4`)});
  }
  if (clip?.video) {
    const u = clip.video;
    downloadItems.push({
      label: 'Aktueller Clip (Video)',
      icon: <Icon icon={FilmIcon} size="sm" />,
      onClick: () => saveAs(u, `${String(index + 1).padStart(2, '0')}_${slug(clip.title)}.mp4`),
    });
  }
  if (!downloadItems.length) downloadItems.push({label: 'Noch nichts zum Herunterladen', isDisabled: true});
  const st = job.storage;
  if (st?.configured) {
    const copied = st.copied_at ? new Date(st.copied_at * 1000).toLocaleString('de-CH', {dateStyle: 'short', timeStyle: 'short'}) : null;
    downloadItems.push({
      label: copying ? 'Wird kopiert …' : copied ? 'Nochmal in Google Drive kopieren' : 'In Google Drive kopieren',
      description: !st.ready
        ? 'Ablage-Ordner nicht gefunden. Läuft Google Drive?'
        : copied
          ? `Schon in der Ablage (${copied})`
          : 'Noch nicht in der Ablage',
      icon: <Icon icon={CloudArrowUpIcon} size="sm" />,
      isDisabled: copying || !st.ready || busy || !job.clips.some(c => c.rendered),
      onClick: async () => {
        setCopying(true);
        try {
          await api('POST', `/api/jobs/${enc(jobId)}/storage`);
          showToast({body: 'Clips in Google Drive kopiert. Drive lädt sie jetzt hoch.'});
          void load(true);
        } catch (e) {
          showToast({type: 'error', body: errorText(e)});
        } finally {
          setCopying(false);
        }
      },
    });
  }

  const list = (
    <ClipList
      job={job}
      filter={filter}
      onFilter={setFilter}
      selected={sel}
      onSelect={select}
      onAddMoment={addMoment}
      isBusy={busy}
      hasAutoScroll={!isNarrow}
      isBestSelected={showBest}
      onSelectBest={job.collection ? () => setShowBest(true) : undefined}
    />
  );

  let topCard = null;
  if (shownTask) {
    topCard = (
      <TaskCard
        task={shownTask}
        clipTitle={clipTitle}
        doneText={shownTask.kind === 'run' ? 'Video fertig' : 'Neu gerendert'}
        onClose={() => setShownTaskId(null)}
        hint={
          shownTask.state === 'queued'
            ? 'Du kannst weiter prüfen und ändern – was du bis zum Start änderst, wird mitgerendert.'
            : shownTask.state === 'running' && !shownTask.cancel
              ? 'Während des Renderns kannst du anschauen, aber nichts ändern.'
              : null
        }
      />
    );
  } else if (busy) {
    topCard = (
      <Banner
        status="info"
        icon={<Spinner size="sm" />}
        title={running ? `Für dieses Video läuft gerade: ${KIND_LABEL[running.kind] || running.kind}.` : 'Für dieses Video läuft gerade eine Aufgabe.'}
        description="Anschauen geht, Änderungen erst danach."
        endContent={<Button label="Warteschlange" size="sm" icon={<Icon icon={QueueListIcon} size="sm" />} href={hrefQueue()} />}
      />
    );
  } else if (job.dirty) {
    topCard = (
      <Banner
        status="warning"
        title="Änderungen noch nicht gerendert"
        description={[
          notRendered
            ? `${notRendered} ${notRendered === 1 ? 'Clip wartet' : 'Clips warten'}. Nur geänderte Clips werden neu erstellt.`
            : 'Nur geänderte Clips werden neu erstellt.',
          othersOpen
            ? `Es ${othersOpen === 1 ? 'ist schon 1 Aufgabe' : `sind schon ${othersOpen} Aufgaben`} in der Warteschlange – «Neu rendern» reiht sich dahinter ein.`
            : '',
          !job.options_known
            ? 'Hinweis: Für dieses ältere Video sind die ursprünglichen Einstellungen unbekannt, es gelten die heutigen Standardwerte.'
            : '',
        ]
          .filter(Boolean)
          .join(' ')}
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
  }

  return (
    <Layout
      height="fill"
      header={
        <LayoutHeader hasDivider padding={4}>
          <HStack gap={3} vAlign="center" wrap="wrap">
            <IconButton label="Zurück zu allen Videos" tooltip="Alle Videos" variant="ghost" icon={<Icon icon={ArrowLeftIcon} />} href={hrefVideos()} />
            <StackItem size="fill">
              <VStack gap={0.5}>
                <Heading level={1} maxLines={1}>
                  {job.title}
                </Heading>
                <HStack gap={2} vAlign="center" wrap="wrap">
                  <Text type="supporting" color="secondary">
                    {`${fmtDuration(job.duration_s)} · ${job.mode === 'B' ? 'Modus B' : 'Modus A'}${job.language ? ` · ${job.language.toUpperCase()}` : ''}`}
                  </Text>
                  {(job.options?.platforms || []).map(n => (
                    <Badge key={n} variant="info" label={platformLabel(n)} />
                  ))}
                  {job.options?.tight_cut && <Badge variant="info" label="Tight Cut" />}
                  {job.options?.brand && <Badge variant="info" label="Brand" />}
                  {job.options?.progress_bar && <Badge variant="info" label="Balken" />}
                  {job.options?.hook_style && job.options.hook_style !== 'box' && (
                    <Badge variant="info" label={`Hook: ${job.options.hook_style === 'card' ? 'Karte' : 'Impact'}`} />
                  )}
                  {job.options?.collection && <Badge variant="info" label="Best-of" />}
                  {job.content?.kind === 'gameplay' && (
                    <Badge variant="purple" label={job.content.silent ? 'Gameplay ohne Sprache' : 'Gameplay'} />
                  )}
                  {job.options?.parts ? <Badge variant="purple" label={`Teile à ${job.options.parts} s`} /> : null}
                  {job.options?.caption_lang ? <Badge variant="info" label={`Untertitel ${job.options.caption_lang.toUpperCase()}`} /> : null}
                </HStack>
              </VStack>
            </StackItem>
            <Button
              label="In Teile schneiden"
              size="sm"
              variant="secondary"
              tooltip="Ganzes Video oder einen Bereich der Reihe nach in Teile schneiden (Teil 1, Teil 2 …)"
              icon={<Icon icon={ScissorsIcon} size="sm" />}
              onClick={() => setPartsOpen(true)}
            />
            <NewJobDialog isOpen={partsOpen} onOpenChange={setPartsOpen} initialSource={job.source} initialMode="parts" />
            <DropdownMenu
              alignment="end"
              button={{label: 'Herunterladen', size: 'sm', icon: <Icon icon={ArrowDownTrayIcon} size="sm" />}}
              items={downloadItems}
            />
            <IconButton
              label="Tastenkürzel (?)"
              tooltip="Tastenkürzel (?)"
              variant="ghost"
              icon={<Icon icon={QuestionMarkCircleIcon} />}
              onClick={() => setHelp(true)}
            />
          </HStack>
        </LayoutHeader>
      }
      start={
        isNarrow ? undefined : (
          <LayoutPanel hasDivider width={360} padding={4} label="Clips">
            {list}
          </LayoutPanel>
        )
      }
      content={
        <LayoutContent role="main" padding={6}>
          <VStack gap={6}>
            {topCard}
            {job.warnings?.length > 0 && (
              <Collapsible
                defaultIsOpen={false}
                chevronPosition="start"
                trigger={
                  <HStack gap={2} vAlign="center">
                    <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
                    <Text type="supporting">{`${job.warnings.length} ${job.warnings.length === 1 ? 'Hinweis' : 'Hinweise'} vom Verarbeiten`}</Text>
                  </HStack>
                }>
                <VStack gap={1} paddingBlockStart={2}>
                  {job.warnings.map(w => (
                    <Text key={w} type="supporting" color="secondary">{`• ${w}`}</Text>
                  ))}
                </VStack>
              </Collapsible>
            )}
            <Card padding={4}>
              <Timeline job={job} selected={sel} onSelect={select} onAddMoment={addMoment} isBusy={busy} />
            </Card>

            {showBest && job.collection ? (
              <CollectionCard collection={job.collection} jobTitle={job.title} />
            ) : clip ? (
              <Grid columns={{minWidth: 300, max: 2}} gap={6}>
                <Player
                  clip={clip}
                  index={index}
                  total={job.clips.length}
                  onStep={step}
                  autoplay={autoplay}
                  onAutoplay={on => {
                    setAutoplay(on);
                    lsSet('cf.autoplay', on ? '1' : '0');
                  }}
                  videoRef={videoRef}
                  wantPlay={interacted}
                  zone={zoneOf(clip)}
                  isZoneOn={zoneOn}
                  onZone={setZone}
                />
                <ClipDetails
                  job={job}
                  clip={clip}
                  isBusy={busy}
                  titleEdit={titleEdit}
                  onTitleEdit={setTitleEdit}
                  onSaveTitle={saveTitle}
                  onDecide={r => decide(clip.clip_id, r)}
                  onReset={resetClip}
                  trimOpen={trimOpen}
                  onToggleTrim={() => setTrimOpen(o => !o)}
                  platformLabel={platformLabel}
                />
              </Grid>
            ) : (
              <Card padding={8}>
                <EmptyState
                  icon={<Icon icon={FilmIcon} size="lg" color="secondary" />}
                  title="Noch keine Clips"
                  description={
                    job.moments.length
                      ? 'In der Zeitleiste oben findest du weitere Momente. Klicke auf einen Punkt, um ihn als Clip hinzuzufügen.'
                      : 'Für dieses Video wurden keine Momente gefunden.'
                  }
                />
              </Card>
            )}

            {clip && !showBest && trimOpen && (
              <TrimPanel
                job={job}
                clip={clip}
                minS={minS}
                maxS={maxS}
                isBusy={busy}
                mainVideo={videoRef}
                onClose={() => {
                  if (trimDirty && !window.confirm('Die geänderten Zeiten sind noch nicht gespeichert. Verwerfen?')) return;
                  setTrimOpen(false);
                }}
                onDirtyChange={setTrimDirty}
                onSaveTimes={(start, end) => patchClip(clip, {start, end})}
                onWordsChanged={() => load(true)}
              />
            )}

            {isNarrow && <Card padding={4}>{list}</Card>}
          </VStack>

          <Dialog isOpen={help} onOpenChange={setHelp} width={440}>
            <Layout
              header={<DialogHeader title="Tastenkürzel" onOpenChange={setHelp} />}
              content={
                <LayoutContent>
                  <VStack gap={4}>
                    <MetadataList label={{position: 'start', width: 240}}>
                      {KEYS.map(([k, d]) => (
                        <MetadataListItem key={k} label={d}>
                          <HStack gap={1} vAlign="center">
                            {k.split(' ').map(x => (
                              <Kbd key={x} keys={x} />
                            ))}
                          </HStack>
                        </MetadataListItem>
                      ))}
                    </MetadataList>
                    <Text type="supporting" color="secondary">
                      In «Zeiten & Text»: Wort anklicken, dann «Start hier», «Ende hier» oder «Korrigieren».
                    </Text>
                  </VStack>
                </LayoutContent>
              }
            />
          </Dialog>
        </LayoutContent>
      }
    />
  );
}
