// The selected clip: video on the left, title, decision, downloads, reason and quality on the right.
import {useEffect, useRef, useState, type RefObject} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Center} from '@astryxdesign/core/Center';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {Grid} from '@astryxdesign/core/Grid';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Kbd} from '@astryxdesign/core/Kbd';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {HStack, Stack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Switch} from '@astryxdesign/core/Switch';
import {ToggleButton} from '@astryxdesign/core/ToggleButton';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {
  ArrowDownTrayIcon,
  ArrowPathIcon,
  ArrowUturnLeftIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  ExclamationTriangleIcon,
  InformationCircleIcon,
  LinkIcon,
  MegaphoneIcon,
  PencilSquareIcon,
  ScissorsIcon,
  Square2StackIcon,
  SparklesIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import type {Clip, Job, SafeZone} from '../../lib/api';
import {
  clamp,
  fmtFormat,
  fmtPrecise,
  fmtSec,
  fmtTime,
  isPending,
  needsCheck,
  partLabel,
  REVIEW_LABEL,
  slug,
} from '../../lib/format';
import {hrefEditor} from '../../lib/router';
import {SafeZoneLayer} from '../../components/SafeZoneLayer';
import {ScoreRing} from '../../components/ScoreRing';
import {PostingPanel} from './PostingPanel';
import {PostedPanel, usePosts} from './PostedPanel';

const styles = stylex.create({
  player: {
    position: 'relative',
    width: '100%',
    maxHeight: 'min(78dvh, 48rem)',
    marginInline: 'auto',
    overflow: 'hidden',
    borderRadius: 'var(--radius-container)',
    backgroundColor: 'var(--color-overlay)',
  },
  media: {
    position: 'absolute',
    inset: 0,
    width: '100%',
    height: '100%',
    objectFit: 'contain',
    display: 'block',
  },
  dim: {opacity: 0.55},
  pill: {
    paddingInline: 'var(--spacing-3)',
    paddingBlock: 'var(--spacing-1-5)',
    borderRadius: 'var(--radius-full)',
    backgroundColor: 'var(--color-background-popover)',
    color: 'var(--color-text-primary)',
    boxShadow: 'var(--shadow-med)',
  },
  overlay: {position: 'absolute', inset: 0},
  playerCol: {maxWidth: '100%'},
});

function ratioOf(fmt: string): number {
  const [w, h] = fmt.split('x').map(Number);
  return w && h ? w / h : 9 / 16;
}

function firstCover(c: Clip): string | null {
  return Object.values(c.covers || {}).find(Boolean) || null;
}

export function shownFormat(c: Clip): string {
  const e = Object.entries(c.videos || {}).find(([, u]) => u === c.video);
  return e ? e[0] : Object.keys(c.videos || {})[0] || '9x16';
}

export function Player({
  clip,
  index,
  total,
  onStep,
  autoplay,
  onAutoplay,
  videoRef,
  wantPlay,
  zone,
  isZoneOn,
  onZone,
}: {
  clip: Clip;
  index: number;
  total: number;
  onStep: (d: number) => void;
  autoplay: boolean;
  onAutoplay: (on: boolean) => void;
  videoRef: RefObject<HTMLVideoElement | null>;
  wantPlay: boolean;
  /** Safe zone of the shown format (null: none chosen). */
  zone: SafeZone | null;
  isZoneOn: boolean;
  onZone: (on: boolean) => void;
}) {
  const [failed, setFailed] = useState(false);
  const ratio = ratioOf(shownFormat(clip));
  useEffect(() => setFailed(false), [clip.video]);
  useEffect(() => {
    const v = videoRef.current;
    if (v && autoplay && wantPlay) v.play().catch(() => {});
  }, [clip.clip_id, clip.video, autoplay, wantPlay, videoRef]);

  return (
    <VStack gap={2} xstyle={styles.playerCol}>
      <Stack xstyle={styles.player} style={{aspectRatio: String(ratio), width: `min(100%, calc(min(78dvh, 48rem) * ${ratio}))`}}>
        {clip.video ? (
          <video
            key={clip.video}
            ref={videoRef}
            src={clip.video}
            poster={firstCover(clip) || clip.thumb || undefined}
            controls
            preload="metadata"
            playsInline
            aria-label={`Clip-Video: ${clip.title}`}
            onError={() => setFailed(true)}
            {...stylex.props(styles.media)}
          />
        ) : firstCover(clip) || clip.thumb ? (
          <img src={firstCover(clip) || clip.thumb || ''} alt="" {...stylex.props(styles.media, styles.dim)} />
        ) : null}
        {zone && isZoneOn && <SafeZoneLayer zone={zone} />}
        {(!clip.video || failed) && (
          <Center xstyle={styles.overlay} padding={4}>
            <HStack gap={2} vAlign="center" xstyle={styles.pill}>
              <Icon icon={failed ? ExclamationTriangleIcon : ArrowPathIcon} size="sm" />
              <Text type="supporting">{failed ? 'Video konnte nicht geladen werden' : 'Wird beim nächsten Rendern erstellt'}</Text>
            </HStack>
          </Center>
        )}
      </Stack>
      <HStack gap={2} vAlign="center" hAlign="between" wrap="wrap">
        <HStack gap={3} vAlign="center" wrap="wrap">
          <Switch label="Auto-Play" size="sm" value={autoplay} onChange={onAutoplay} />
          <ToggleButton
            label="Safe Zone"
            size="sm"
            isPressed={!!zone && isZoneOn}
            onPressedChange={onZone}
            isDisabled={!zone}
            tooltip={zone ? 'Zeigt, was Buttons und Text der Plattform verdecken (S)' : 'Keine Plattform mit Safe Zone gewählt'}
            icon={<Icon icon={Square2StackIcon} size="sm" />}>
            Safe Zone <Kbd keys="S" />
          </ToggleButton>
        </HStack>
        <HStack gap={1} vAlign="center">
          <IconButton label="Vorheriger Clip (K)" tooltip="Vorheriger Clip (K)" size="sm" variant="ghost" icon={<Icon icon={ChevronLeftIcon} size="sm" />} onClick={() => onStep(-1)} />
          <Text type="supporting" color="secondary" hasTabularNumbers>{`${index + 1} / ${total}`}</Text>
          <IconButton label="Nächster Clip (J)" tooltip="Nächster Clip (J)" size="sm" variant="ghost" icon={<Icon icon={ChevronRightIcon} size="sm" />} onClick={() => onStep(1)} />
        </HStack>
      </HStack>
    </VStack>
  );
}

export function ClipDetails({
  job,
  clip: c,
  isBusy,
  titleEdit,
  onTitleEdit,
  onSaveTitle,
  onDecide,
  onReset,
  trimOpen,
  onToggleTrim,
  platformLabel,
}: {
  job: Job;
  clip: Clip;
  isBusy: boolean;
  titleEdit: boolean;
  onTitleEdit: (on: boolean) => void;
  onSaveTitle: (t: string) => void;
  onDecide: (review: 'accepted' | 'rejected' | 'proposed') => void;
  onReset: () => void;
  trimOpen: boolean;
  onToggleTrim: () => void;
  platformLabel: (n: string) => string;
}) {
  const isNarrow = useMediaQuery('(max-width: 960px)');
  const postStore = usePosts(job.job_id);
  const [draft, setDraft] = useState(c.title);
  const inputWrap = useRef<HTMLElement>(null);
  useEffect(() => {
    setDraft(c.title);
    if (titleEdit) {
      requestAnimationFrame(() => {
        const inp = inputWrap.current?.querySelector('input');
        inp?.focus();
        inp?.select();
      });
    }
  }, [titleEdit, c.clip_id, c.title]);

  const pending = isPending(c);
  const check = needsCheck(c) && pending;
  const changedTimes = Math.abs(c.start - c.ai_start) > 0.01 || Math.abs(c.end - c.ai_end) > 0.01;
  const q = c.quality;

  const plats = Object.entries(c.platforms || {});
  const platUrls = new Set(plats.map(([, u]) => u));
  const vids = Object.entries(c.videos || {}).filter(([, u]) => !platUrls.has(u));
  const rank = job.clips.indexOf(c) + 1;
  const base = `${String(rank).padStart(2, '0')}_${slug(c.title)}`;

  return (
    <VStack gap={5}>
      <HStack gap={4} vAlign="start">
        <StackItem size="fill">
          <VStack gap={2}>
            <HStack gap={1} wrap="wrap">
              {check ? (
                <Badge variant="warning" icon={<Icon icon={ExclamationTriangleIcon} size="xsm" />} label="Bitte prüfen" />
              ) : (
                <Badge
                  variant={c.review === 'accepted' ? 'success' : c.review === 'rejected' ? 'neutral' : 'info'}
                  label={REVIEW_LABEL[c.review]}
                />
              )}
              {c.series && <Badge variant="purple" label={`Teil ${c.series.part}/${c.series.parts}`} />}
              {c.origin === 'user' && <Badge label="Von dir hinzugefügt" />}
              {c.edited && <Badge label="Bearbeitet" />}
              {!c.rendered && <Badge variant="warning" label={c.video ? 'Änderung noch nicht gerendert' : 'Noch nicht gerendert'} />}
            </HStack>
            {titleEdit ? (
              <form
                onSubmit={e => {
                  e.preventDefault();
                  onSaveTitle(draft);
                }}>
                <HStack gap={2} vAlign="end" wrap="wrap" ref={inputWrap}>
                  <StackItem size="fill">
                    <TextInput
                      label="Titel"
                      value={draft}
                      onChange={setDraft}
                      onKeyDown={e => {
                        if (e.key === 'Escape') {
                          e.preventDefault();
                          e.stopPropagation();
                          onTitleEdit(false);
                        }
                      }}
                    />
                  </StackItem>
                  <Button label="Speichern" variant="primary" type="submit" />
                  <Button label="Abbrechen" variant="ghost" onClick={() => onTitleEdit(false)} />
                </HStack>
              </form>
            ) : (
              <HStack gap={1} vAlign="center">
                <Heading level={2}>{c.title}</Heading>
                <IconButton
                  label="Titel bearbeiten (T)"
                  tooltip="Titel bearbeiten (T)"
                  size="sm"
                  variant="ghost"
                  isDisabled={isBusy}
                  icon={<Icon icon={PencilSquareIcon} size="sm" />}
                  onClick={() => onTitleEdit(true)}
                />
              </HStack>
            )}
            <Text type="supporting" color="secondary" hasTabularNumbers>
              {(changedTimes ? `${fmtPrecise(c.start)} – ${fmtPrecise(c.end)}` : `${fmtTime(c.start)} – ${fmtTime(c.end)}`) +
                ` · ${fmtSec(c.duration_s ?? c.end - c.start)}` +
                (changedTimes ? ` · KI-Vorschlag: ${fmtPrecise(c.ai_start)} – ${fmtPrecise(c.ai_end)}` : '')}
            </Text>
          </VStack>
        </StackItem>
        <ScoreRing score={c.score} size="lg" />
      </HStack>

      <VStack gap={3}>
        <Grid columns={2} gap={2}>
          <Button
            label={c.review === 'accepted' ? 'Angenommen' : 'Annehmen'}
            variant="primary"
            size="lg"
            icon={<Icon icon={CheckIcon} />}
            isDisabled={isBusy}
            tooltip="Annehmen (A)"
            aria-pressed={c.review === 'accepted'}
            onClick={() => onDecide(c.review === 'accepted' ? 'proposed' : 'accepted')}>
            {c.review === 'accepted' ? 'Angenommen' : 'Annehmen'} <Kbd keys="A" />
          </Button>
          <Button
            label={c.review === 'rejected' ? 'Abgelehnt' : 'Ablehnen'}
            variant={c.review === 'rejected' ? 'destructive' : 'secondary'}
            size="lg"
            icon={<Icon icon={XMarkIcon} />}
            isDisabled={isBusy}
            tooltip="Ablehnen (X)"
            aria-pressed={c.review === 'rejected'}
            onClick={() => onDecide(c.review === 'rejected' ? 'proposed' : 'rejected')}>
            {c.review === 'rejected' ? 'Abgelehnt' : 'Ablehnen'} <Kbd keys="X" />
          </Button>
        </Grid>
        <HStack gap={2} wrap="wrap">
          <Button
            label="Im Editor öffnen"
            size="sm"
            icon={<Icon icon={PencilSquareIcon} size="sm" />}
            href={hrefEditor(job.job_id, c.clip_id)}
            tooltip="Untertitel, Bild und Zeiten mit Live-Vorschau (Taste B)"
          />
          <Button
            label={trimOpen ? 'Zeiten & Text schliessen' : 'Zeiten & Text'}
            size="sm"
            icon={<Icon icon={ScissorsIcon} size="sm" />}
            aria-expanded={trimOpen}
            tooltip="Start, Ende und Wörter bearbeiten (E)"
            onClick={onToggleTrim}
          />
          {!pending && (
            <Button
              label="Zurücksetzen"
              size="sm"
              variant="ghost"
              icon={<Icon icon={ArrowUturnLeftIcon} size="sm" />}
              tooltip="Entscheid zurücknehmen (U)"
              isDisabled={isBusy}
              onClick={() => onDecide('proposed')}
            />
          )}
          {c.edited && (
            <Button
              label="KI-Version wiederherstellen"
              size="sm"
              variant="ghost"
              icon={<Icon icon={ArrowPathIcon} size="sm" />}
              tooltip="Zeiten und Titel der KI wiederherstellen"
              isDisabled={isBusy}
              onClick={onReset}
            />
          )}
        </HStack>
      </VStack>

      {c.review === 'accepted' &&
        (vids.length || plats.length ? (
          <VStack gap={2}>
            <Text type="label">Herunterladen</Text>
            <HStack gap={2} wrap="wrap">
              {plats.map(([n, url]) => (
                <Button
                  key={n}
                  label={platformLabel(n)}
                  size="sm"
                  icon={<Icon icon={ArrowDownTrayIcon} size="sm" />}
                  href={url}
                  tooltip={`Datei für ${platformLabel(n)}`}
                  {...({download: `${base}_${n}.mp4`} as object)}
                />
              ))}
              {vids.map(([f, url]) => (
                <Button
                  key={f}
                  label={fmtFormat(f)}
                  size="sm"
                  icon={<Icon icon={ArrowDownTrayIcon} size="sm" />}
                  href={url}
                  {...({download: `${base}_${f}.mp4`} as object)}
                />
              ))}
            </HStack>
            {!c.rendered && (
              <Text type="supporting" color="secondary">
                Alte Version – bitte zuerst neu rendern.
              </Text>
            )}
          </VStack>
        ) : (
          <HStack gap={2} vAlign="center">
            <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
            <Text type="supporting" color="secondary">
              Download erscheint nach dem Rendern.
            </Text>
          </HStack>
        ))}

      <Collapsible
        key={isNarrow ? 'narrow' : 'wide'}
        defaultIsOpen={!isNarrow}
        chevronPosition="end"
        trigger={
          <HStack gap={2} vAlign="center">
            <Icon icon={MegaphoneIcon} size="sm" color="accent" />
            <Text type="label">Posting-Texte</Text>
          </HStack>
        }>
        <VStack paddingBlockStart={3}>
          <PostingPanel job={job} clip={c} platformLabel={platformLabel} onPosted={postStore.upsert} />
        </VStack>
      </Collapsible>

      <Collapsible
        defaultIsOpen={false}
        chevronPosition="end"
        trigger={
          <HStack gap={2} vAlign="center">
            <Icon icon={LinkIcon} size="sm" color="accent" />
            <Text type="label">Gepostet</Text>
          </HStack>
        }>
        <VStack paddingBlockStart={3}>
          <PostedPanel jobId={job.job_id} clipId={c.clip_id} store={postStore} />
        </VStack>
      </Collapsible>

      {c.platform_issues?.length > 0 && (
        <Banner status="warning" title="Passt nicht ganz zur Plattform" description={c.platform_issues.join(' · ')} />
      )}

      {c.reason && (
        <VStack gap={1}>
          <HStack gap={1} vAlign="center">
            <Icon icon={SparklesIcon} size="sm" color="accent" />
            <Text type="label">Warum die KI diesen Moment gewählt hat</Text>
          </HStack>
          <Text>{c.reason}</Text>
        </VStack>
      )}

      {q && (
        <Card padding={4} variant={q.status === 'needs_review' ? 'yellow' : 'muted'}>
          <VStack gap={3}>
            <HStack gap={2} vAlign="center">
              <Icon
                icon={q.status === 'needs_review' ? ExclamationTriangleIcon : CheckIcon}
                size="sm"
                color={q.status === 'needs_review' ? 'warning' : 'success'}
              />
              <StackItem size="fill">
                <Text weight="semibold">{q.status === 'needs_review' ? 'Bitte prüfen' : 'Qualitätsprüfung bestanden'}</Text>
              </StackItem>
              <Text type="supporting" hasTabularNumbers>{`Qualität ${Math.round(q.total)}/100`}</Text>
            </HStack>
            {q.issues?.length > 0 && (
              <VStack gap={1}>
                {q.issues.map(x => (
                  <Text key={x} type="supporting">{`• ${x}`}</Text>
                ))}
              </VStack>
            )}
            {Object.keys(q.parts || {}).length > 0 && (
              <Grid columns={{minWidth: 180, max: 3}} gap={3}>
                {Object.entries(q.parts).map(([k, v]) => (
                  <ProgressBar
                    key={k}
                    label={partLabel(k)}
                    value={clamp(v, 0, 100)}
                    hasValueLabel
                    formatValueLabel={val => String(Math.round(val))}
                    variant={v >= 70 ? 'success' : v >= 50 ? 'warning' : 'error'}
                  />
                ))}
              </Grid>
            )}
            {q.rounds > 1 && (
              <Text type="supporting" color="secondary">{`${q.rounds} Verbesserungsrunden`}</Text>
            )}
          </VStack>
        </Card>
      )}

      {c.video && !c.rendered && (
        <HStack gap={2} vAlign="center">
          <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
          <Text type="supporting" color="secondary">
            Das Video zeigt noch die alte Version. Deine Änderungen erscheinen nach «Neu rendern».
          </Text>
        </HStack>
      )}
    </VStack>
  );
}
