// Start page: all videos (jobs). Frame from the Astryx template "library" (card grid with search and filter).
import {useCallback, useEffect, useMemo, useState} from 'react';
import {AspectRatio} from '@astryxdesign/core/AspectRatio';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Grid} from '@astryxdesign/core/Grid';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {Section} from '@astryxdesign/core/Section';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Timer} from '@astryxdesign/core/Timer';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {
  ArrowPathIcon,
  Cog6ToothIcon,
  FilmIcon,
  MagnifyingGlassIcon,
  PauseIcon,
  QueueListIcon,
} from '@heroicons/react/24/outline';
import {api, errorText, type JobSummary, type SettingsData} from '../lib/api';
import {humanStep, KIND_LABEL, shortLabel} from '../lib/format';
import {llmSummary, WHISPER_DE} from '../lib/providers';
import {useQueue} from '../lib/queue';
import {hrefQueue, hrefSettings, useDocumentTitle} from '../lib/router';
import {NewJobDialog} from './NewJobDialog';
import {JobCard} from './home/JobCard';
import {StartCard} from './home/StartCard';

type Filter = 'all' | 'open' | 'checked';

function SkeletonCard({i}: {i: number}) {
  return (
    <Card padding={0}>
      <AspectRatio ratio={16 / 9}>
        <Skeleton radius="none" index={i} />
      </AspectRatio>
      <Section variant="transparent" padding={4}>
        <VStack gap={2}>
          <Skeleton height="1.25rem" width="85%" index={i} />
          <Skeleton height="0.875rem" width="55%" index={i} />
          <Skeleton height="1.5rem" width="40%" index={i} />
        </VStack>
      </Section>
    </Card>
  );
}

/** Running / waiting tasks in one line, with a link to the queue. */
function QueueStrip() {
  const q = useQueue();
  const tasks = q.data?.tasks || [];
  const run = tasks.find(t => t.state === 'running');
  const waiting = tasks.filter(t => t.state === 'queued').length;
  const paused = !!q.data?.paused;
  if (!run && !waiting) return null;
  const more = waiting ? `${waiting} ${waiting === 1 ? 'wartet' : 'warten'}` : '';
  return (
    <Card padding={4}>
      <HStack gap={3} vAlign="center" wrap="wrap">
        {run ? <Spinner size="lg" aria-label="Läuft" /> : <Icon icon={paused ? PauseIcon : QueueListIcon} color="secondary" />}
        <StackItem size="fill">
          <VStack gap={0.5}>
            <HStack gap={2} vAlign="center" wrap="wrap">
              {run && <Badge variant="info" label={KIND_LABEL[run.kind] || run.kind} />}
              <Text weight="semibold" maxLines={1}>
                {run ? shortLabel(run) : paused ? `Pausiert – ${more}` : `${more} in der Warteschlange`}
              </Text>
            </HStack>
            <Text type="supporting" color="secondary" maxLines={1}>
              {run
                ? run.cancel
                  ? 'Wird abgebrochen …'
                  : humanStep(run)
                : paused
                  ? 'Nichts startet, bis du fortsetzt.'
                  : 'Startet gleich …'}
            </Text>
          </VStack>
        </StackItem>
        {run?.started ? <Timer startTime={run.started * 1000} /> : null}
        {run && more && <Badge variant={paused ? 'warning' : 'neutral'} label={paused ? `${more} · pausiert` : more} />}
        {paused && <Button label="Fortsetzen" size="sm" variant="primary" onClick={() => q.pause(false)} />}
        <Button label="Warteschlange" size="sm" icon={<Icon icon={QueueListIcon} size="sm" />} href={hrefQueue()} />
      </HStack>
    </Card>
  );
}

/** One quiet line: which AI is set ("KI: Ollama (lokal) · Ändern"). */
function SettingsLine() {
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    api<SettingsData>('GET', '/api/settings')
      .then(d => {
        const s = llmSummary(d);
        const tr = d.transcribe.provider !== 'local' ? (WHISPER_DE[d.transcribe.provider] || [d.transcribe.provider])[0] : null;
        setText(`KI: ${s.name} (${s.where})${tr ? ` · Ton: ${tr}` : ''}`);
      })
      .catch(() => setText(null));
  }, []);
  return (
    <HStack gap={2} vAlign="center">
      <Icon icon={Cog6ToothIcon} size="sm" color="secondary" />
      <Text type="supporting" color="secondary">
        {text ?? 'Einstellungen'}
      </Text>
      <Link href={hrefSettings()}>Ändern</Link>
    </HStack>
  );
}

export function VideosPage() {
  useDocumentTitle('Videos – ClipForge');
  const q = useQueue();
  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [dialog, setDialog] = useState(false);
  const [prefill, setPrefill] = useState('');
  const anyOpen = (q.data?.tasks || []).some(t => t.state === 'running' || t.state === 'queued');

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      setJobs(await api<JobSummary[]>('GET', '/api/jobs'));
      setError(null);
    } catch (e) {
      if (!quiet) setError(errorText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);
  // A new job folder or a finished run: reload quietly.
  useEffect(() => {
    if (q.jobsVersion) load(true);
  }, [q.jobsVersion, load]);

  // Refresh the list every 3 s while something runs (progress, new clip counts).
  useEffect(() => {
    if (!anyOpen) return;
    const id = window.setInterval(() => load(true), 3000);
    return () => window.clearInterval(id);
  }, [anyOpen, load]);

  const shown = useMemo(() => {
    let list = jobs || [];
    if (filter === 'open') list = list.filter(j => j.pending > 0);
    if (filter === 'checked') list = list.filter(j => j.pending === 0 && j.clips > 0);
    const s = search.trim().toLowerCase();
    if (s) list = list.filter(j => `${j.title} ${j.source}`.toLowerCase().includes(s));
    return list;
  }, [jobs, filter, search]);

  const openCount = (jobs || []).filter(j => j.pending > 0).length;

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <HStack gap={3} vAlign="center" wrap="wrap">
            <StackItem size="fill">
              <VStack gap={1}>
                <Heading level={1}>Deine Videos</Heading>
                <Text color="secondary">Starte ein neues Video oder prüfe die Clip-Vorschläge.</Text>
              </VStack>
            </StackItem>
            <Button
              label="Aktualisieren"
              variant="ghost"
              isIconOnly
              tooltip="Liste neu laden"
              icon={<Icon icon={ArrowPathIcon} />}
              isLoading={loading && !!jobs}
              onClick={() => load()}
            />
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent role="main" padding={6}>
          <VStack gap={6}>
            <StartCard
              onMoreOptions={t => {
                setPrefill(t);
                setDialog(true);
              }}
            />
            <QueueStrip />
            <VStack gap={4}>
              <TextInput
                label="Suchen"
                isLabelHidden
                placeholder="Nach Titel oder Link suchen …"
                value={search}
                onChange={setSearch}
                startIcon={MagnifyingGlassIcon}
                hasClear
                size="lg"
              />
              <HStack gap={4} vAlign="center" wrap="wrap">
                <StackItem size="fill">
                  <ToggleButtonGroup label="Filter" value={filter} onChange={v => setFilter(((v as Filter) || 'all'))}>
                    <ToggleButton label="Alle" value="all" />
                    <ToggleButton label={`Offen (${openCount})`} value="open" />
                    <ToggleButton label="Geprüft" value="checked" />
                  </ToggleButtonGroup>
                </StackItem>
                <SettingsLine />
              </HStack>
            </VStack>

            {error ? (
              <Banner
                status="error"
                title="Die Liste konnte nicht geladen werden."
                description={error}
                endContent={<Button label="Nochmals versuchen" size="sm" onClick={() => load()} />}
              />
            ) : jobs === null ? (
              <Grid columns={{minWidth: 260, max: 4}} gap={4}>
                {[0, 1, 2, 3].map(i => (
                  <SkeletonCard key={i} i={i} />
                ))}
              </Grid>
            ) : jobs.length === 0 ? (
              <EmptyState
                icon={<Icon icon={FilmIcon} size="lg" color="secondary" />}
                title="Noch keine Videos – füge oben einen Link ein"
                description="ClipForge sucht die besten Momente und schneidet sie als Hochformat-Clips."
              />
            ) : shown.length === 0 ? (
              <EmptyState
                isCompact
                title="Keine Videos in dieser Ansicht"
                description="Ändere die Suche oder wähle einen anderen Filter."
                actions={
                  <Button
                    label="Alle zeigen"
                    size="sm"
                    onClick={() => {
                      setSearch('');
                      setFilter('all');
                    }}
                  />
                }
              />
            ) : (
              <Grid columns={{minWidth: 260, max: 4}} gap={4}>
                {shown.map(j => (
                  <JobCard key={j.job_id} j={j} task={q.openTaskFor(j.job_id)} />
                ))}
              </Grid>
            )}
          </VStack>
          <NewJobDialog isOpen={dialog} onOpenChange={setDialog} initialSource={prefill} />
        </LayoutContent>
      }
    />
  );
}
