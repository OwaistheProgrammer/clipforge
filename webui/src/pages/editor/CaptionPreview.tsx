// Preview of the editor: clean preview video ("plate") with live captions drawn by libass (JASSUB) on top,
// drag handle for the caption height, safe-zone overlay and the messages about the preview video.
import {useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type KeyboardEvent as ReactKeyboardEvent, type RefObject} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Center} from '@astryxdesign/core/Center';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Kbd} from '@astryxdesign/core/Kbd';
import {Slider} from '@astryxdesign/core/Slider';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, Stack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {ToggleButton} from '@astryxdesign/core/ToggleButton';
import {
  ArrowPathIcon,
  ArrowsUpDownIcon,
  ExclamationTriangleIcon,
  FilmIcon,
  InformationCircleIcon,
  PauseIcon,
  PlayIcon,
  QueueListIcon,
  SpeakerWaveIcon,
  SpeakerXMarkIcon,
  Square2StackIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import {SafeZoneLayer} from '../../components/SafeZoneLayer';
import {clamp, fmtPrecise, fmtTime, humanStep, isOpenState, lsGet, lsSet, round3} from '../../lib/format';
import {useNow} from '../../lib/queue';
import {hrefQueue} from '../../lib/router';
import type {EditorApi} from './useEditorState';

const JASSUB_DIR = '/vendor/jassub/';

type JassubCtor = new (opts: Record<string, unknown>) => {setTrack: (ass: string) => void; resize: () => void; destroy: () => void};
let jassubLoad: Promise<JassubCtor> | null = null;
function loadJassub(): Promise<JassubCtor> {
  if (!jassubLoad) {
    const url = `${JASSUB_DIR}jassub.es.js`;
    jassubLoad = import(/* @vite-ignore */ url)
      .then(m => m.default as JassubCtor)
      .catch(e => {
        jassubLoad = null;
        throw e;
      });
  }
  return jassubLoad;
}

const styles = stylex.create({
  screen: {
    position: 'relative',
    marginInline: 'auto',
    overflow: 'hidden',
    borderRadius: 'var(--radius-container)',
    backgroundColor: 'var(--color-overlay)',
    touchAction: 'pan-y',
  },
  media: {position: 'absolute', inset: 0},
  video: {position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'contain', display: 'block', cursor: 'pointer'},
  poster: {position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', display: 'block', opacity: 0.5},
  fill: {position: 'absolute', inset: 0},
  guides: {position: 'absolute', inset: 0, pointerEvents: 'none', zIndex: 3},
  off: {position: 'absolute', insetInline: 0, backgroundColor: 'var(--color-overlay)', opacity: 0.45},
  snapLine: {
    position: 'absolute',
    insetInline: 0,
    height: 0,
    borderBlockStartStyle: 'solid',
    borderBlockStartWidth: 'calc(var(--border-width) * 2)',
    borderBlockStartColor: 'var(--color-warning)',
  },
  pill: {
    position: 'absolute',
    insetInlineEnd: 'var(--spacing-2)',
    paddingInline: 'var(--spacing-2)',
    paddingBlock: 'var(--spacing-0-5)',
    borderRadius: 'var(--radius-full)',
    backgroundColor: 'var(--color-overlay)',
    color: 'var(--color-on-dark)',
  },
  pillStart: {
    position: 'absolute',
    insetInlineStart: 'var(--spacing-2)',
    paddingInline: 'var(--spacing-2)',
    paddingBlock: 'var(--spacing-0-5)',
    borderRadius: 'var(--radius-full)',
    backgroundColor: 'var(--color-overlay)',
    color: 'var(--color-on-dark)',
  },
  handle: {
    position: 'absolute',
    insetInline: '4%',
    transform: 'translateY(-50%)',
    zIndex: 4,
    borderRadius: 'var(--radius-element)',
    borderStyle: 'dashed',
    borderWidth: 'var(--border-width)',
    borderColor: {default: 'transparent', ':hover': 'var(--color-on-dark)', ':focus-visible': 'var(--color-on-dark)'},
    cursor: 'ns-resize',
    touchAction: 'none',
    outline: 'none',
  },
  handleOn: {borderColor: 'var(--color-on-dark)', backgroundColor: 'var(--color-tint-hover)'},
  handleHidden: {display: 'none'},
  messageLayer: {position: 'absolute', inset: 0, zIndex: 5, backgroundColor: 'var(--color-overlay)'},
});

export function CaptionPreview({
  ed,
  videoRef,
  isZoneOn,
  onZone,
}: {
  ed: EditorApi;
  videoRef: RefObject<HTMLVideoElement | null>;
  isZoneOn: boolean;
  onZone: (on: boolean) => void;
}) {
  const {st, live, draft, saved, plateTask} = ed;
  const [videoEl, setVideoEl] = useState<HTMLVideoElement | null>(null);
  const [videoErr, setVideoErr] = useState(false);
  const [subErr, setSubErr] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [snap, setSnap] = useState<{v: number; label: string} | null>(null);
  const [tp, setTp] = useState({cur: 0, dur: 0, paused: true, muted: lsGet('cf.edmute') === '1'});
  const screenRef = useRef<HTMLElement | null>(null);
  const lastTime = useRef<number | null>(null);
  const rendererRef = useRef<InstanceType<JassubCtor> | null>(null);
  const assRef = useRef('');
  assRef.current = live?.ass || '';
  const plate = st?.plate || null;
  const fontsKey = JSON.stringify(live?.fonts || {});
  const fallback = live?.fallback || null;
  const capsOn = (draft.captions ?? st?.run.captions) !== false;
  const task = plateTask;
  const open = !!task && isOpenState(task.state);
  const now = useNow(!!task && task.state === 'running');

  useEffect(() => {
    setVideoErr(false);
  }, [plate]);

  // Video events -> transport state.
  useEffect(() => {
    const v = videoEl;
    if (!v) return;
    const sync = () =>
      setTp({cur: v.currentTime, dur: v.duration && isFinite(v.duration) ? v.duration : 0, paused: v.paused || v.ended, muted: v.muted});
    const meta = () => {
      const dur = v.duration || 0;
      const t = lastTime.current;
      v.currentTime = t !== null ? Math.min(t, Math.max(0, dur - 0.05)) : Math.min(0.6, dur / 2);
      sync();
    };
    v.muted = lsGet('cf.edmute') === '1';
    const keep = () => {
      lastTime.current = v.currentTime;
      sync();
    };
    const evts = ['play', 'pause', 'durationchange', 'volumechange', 'ended'];
    v.addEventListener('loadedmetadata', meta, {once: true});
    v.addEventListener('timeupdate', keep);
    for (const e of evts) v.addEventListener(e, sync);
    return () => {
      v.removeEventListener('loadedmetadata', meta);
      v.removeEventListener('timeupdate', keep);
      for (const e of evts) v.removeEventListener(e, sync);
    };
  }, [videoEl]);

  // JASSUB renderer: new one per video element and per font set.
  useEffect(() => {
    if (!videoEl) return;
    let dead = false;
    let r: InstanceType<JassubCtor> | null = null;
    loadJassub()
      .then(J => {
        if (dead) return;
        try {
          r = new J({
            video: videoEl,
            subContent: assRef.current || '[Script Info]\n',
            workerUrl: `${JASSUB_DIR}jassub-worker.js`,
            wasmUrl: `${JASSUB_DIR}jassub-worker.wasm`,
            modernWasmUrl: `${JASSUB_DIR}jassub-worker-modern.wasm`,
            availableFonts: {...JSON.parse(fontsKey), 'liberation sans': `${JASSUB_DIR}default.woff2`},
            fallbackFont: fallback || 'liberation sans',
          });
          rendererRef.current = r;
          setSubErr(false);
        } catch {
          setSubErr(true);
        }
      })
      .catch(() => !dead && setSubErr(true));
    return () => {
      dead = true;
      rendererRef.current = null;
      try {
        r?.destroy();
      } catch {
        /* already gone */
      }
    };
  }, [videoEl, fontsKey, fallback]);

  useEffect(() => {
    const r = rendererRef.current;
    if (!r || !live) return;
    try {
      r.setTrack(live.ass);
      r.resize();
    } catch {
      /* renderer busy */
    }
  }, [live?.ass]); // eslint-disable-line react-hooks/exhaustive-deps

  const togglePlay = () => {
    const v = videoEl;
    if (!v) return;
    if (v.paused) {
      if (v.ended) v.currentTime = 0;
      v.play().catch(() => {});
    } else v.pause();
  };
  // Space (from the page) plays and stops.
  useEffect(() => {
    const on = () => togglePlay();
    window.addEventListener('cf-editor-toggle-play', on);
    return () => window.removeEventListener('cf-editor-toggle-play', on);
  });

  if (!st || !live) return null;
  const [lo, hi] = st.limits || [0.1, 0.95];
  const ratio = st.width / st.height;
  const maxH = 'min(70dvh, 44rem)';

  // ---- caption height
  const own = draft.style_overrides.position_y;
  const capY = own ?? live.capY ?? live.eff.position_y ?? 0.68;
  const fs = Number(draft.style_overrides.font_size ?? live.eff.font_size) || 110;
  const band = clamp((fs * 1.45) / (st.height || 1920), 0.045, 0.3);
  const snapTo = (v0: number) => {
    let v = clamp(v0, lo, hi);
    const targets = [{v: 0.5, label: 'Mitte'}];
    const def = live.capDef;
    if (typeof def === 'number' && Math.abs(def - 0.5) > 0.02) targets.push({v: def, label: 'Standard'});
    let hit: {v: number; label: string} | null = null;
    for (const t of targets) {
      if (Math.abs(v - t.v) < 0.013) {
        v = t.v;
        hit = t;
      }
    }
    setSnap(hit);
    return hit ? round3(v) : Math.round(v * 200) / 200;
  };
  const onDown = (e: ReactPointerEvent<HTMLElement>) => {
    if (e.button !== 0 || !screenRef.current) return;
    e.preventDefault();
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    el.focus({preventScroll: true});
    const rect = screenRef.current.getBoundingClientRect();
    const y0 = e.clientY;
    const v0 = capY;
    setDragging(true);
    const move = (ev: PointerEvent) => {
      const v = snapTo(v0 + (ev.clientY - y0) / rect.height);
      ed.set(d => (d.style_overrides.position_y = v), {commit: false});
    };
    const up = () => {
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
      setDragging(false);
      setSnap(null);
      ed.commit();
    };
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
  };
  const onKey = (e: ReactKeyboardEvent<HTMLElement>) => {
    const step = e.shiftKey ? 0.05 : 0.01;
    let v: number | null = null;
    if (e.key === 'ArrowUp') v = capY - step;
    else if (e.key === 'ArrowDown') v = capY + step;
    else if (e.key === 'Home') v = lo;
    else if (e.key === 'End') v = hi;
    if (v === null) return;
    e.preventDefault();
    e.stopPropagation();
    const val = round3(clamp(v, lo, hi));
    ed.set(d => (d.style_overrides.position_y = val));
  };

  // ---- notices about the preview video
  const picDirty = draft.layout !== saved.layout || draft.crop_x !== saved.crop_x;
  const elapsed = task?.state === 'running' ? Math.max(0, Math.round(now - (task.started || now))) : 0;
  let overlay: React.ReactNode = null;
  if (open && task) {
    overlay =
      task.state === 'queued' ? (
        <VStack gap={2} hAlign="center">
          <Icon icon={QueueListIcon} size="lg" color="secondary" />
          <Text weight="semibold">{task.position ? `In der Warteschlange, Platz ${task.position}` : 'In der Warteschlange'}</Text>
          <HStack gap={2}>
            <Button label="Ansehen" size="sm" icon={<Icon icon={QueueListIcon} size="sm" />} href={hrefQueue()} />
            <Button label="Abbrechen" size="sm" icon={<Icon icon={XMarkIcon} size="sm" />} onClick={ed.cancelPlate} />
          </HStack>
        </VStack>
      ) : (
        <VStack gap={2} hAlign="center">
          <Spinner size="lg" aria-label="Läuft" />
          <Text weight="semibold">{task.cancel ? 'Wird abgebrochen …' : 'Vorschau wird erstellt …'}</Text>
          <Text type="supporting" color="secondary" hasTabularNumbers>{`${humanStep(task)} · ${elapsed} s`}</Text>
          {!task.cancel && <Button label="Abbrechen" size="sm" icon={<Icon icon={XMarkIcon} size="sm" />} onClick={ed.cancelPlate} />}
        </VStack>
      );
  } else if (task && task.state === 'failed') {
    overlay = (
      <VStack gap={2} hAlign="center">
        <Icon icon={ExclamationTriangleIcon} size="lg" color="warning" />
        <Text weight="semibold">Die Vorschau konnte nicht erstellt werden.</Text>
        <Text type="supporting" color="secondary">{task.error || 'Unbekannter Fehler'}</Text>
        <Button label="Nochmals versuchen" variant="primary" size="sm" icon={<Icon icon={ArrowPathIcon} size="sm" />} onClick={ed.makePlate} />
      </VStack>
    );
  } else if (!plate) {
    overlay = (
      <VStack gap={2} hAlign="center">
        <Icon icon={FilmIcon} size="lg" color="secondary" />
        <Text weight="semibold">Noch keine Vorschau</Text>
        <Text type="supporting" color="secondary">Einmal erstellen – danach siehst du jede Änderung sofort mit Untertiteln.</Text>
        <Button
          label={ed.dirty ? 'Speichern und Vorschau erstellen' : 'Vorschau erstellen'}
          variant="primary"
          icon={<Icon icon={ArrowPathIcon} size="sm" />}
          isDisabled={ed.busy}
          onClick={ed.makePlate}
        />
      </VStack>
    );
  }

  const zone = live.zone;
  const noPlateNotice = !overlay && plate;
  let banner: React.ReactNode = null;
  if (noPlateNotice) {
    if (videoErr) {
      banner = (
        <Banner
          status="warning"
          title="Vorschau lässt sich nicht abspielen."
          endContent={<Button label="Neu erstellen" size="sm" onClick={ed.makePlate} isDisabled={ed.busy} />}
        />
      );
    } else if (!st.plate_fresh) {
      banner = (
        <Banner
          status="warning"
          title="Vorschau veraltet"
          description="Bild oder Zeiten wurden geändert."
          endContent={
            <Button
              label={ed.dirty ? 'Speichern + erstellen' : 'Vorschau erstellen'}
              variant="primary"
              size="sm"
              icon={<Icon icon={ArrowPathIcon} size="sm" />}
              isDisabled={ed.busy}
              onClick={ed.makePlate}
            />
          }
        />
      );
    } else if (picDirty) {
      banner = (
        <Banner
          status="info"
          title="Neues Bild noch nicht sichtbar"
          description="Erst speichern, dann neue Vorschau."
          endContent={<Button label="Speichern + erstellen" variant="primary" size="sm" isDisabled={ed.busy} onClick={ed.makePlate} />}
        />
      );
    }
  }

  return (
    <VStack gap={3}>
      <Stack
        ref={screenRef}
        xstyle={styles.screen}
        style={{aspectRatio: String(ratio), width: `min(100%, calc(${maxH} * ${ratio}))`}}>
        <Stack xstyle={styles.media}>
          {plate ? (
            <video
              key={plate}
              ref={el => {
                videoRef.current = el;
                setVideoEl(el);
              }}
              src={plate}
              preload="auto"
              playsInline
              aria-label="Vorschau des Clips mit Untertiteln"
              onClick={togglePlay}
              onError={() => setVideoErr(true)}
              {...stylex.props(styles.video)}
            />
          ) : st.clip.thumb ? (
            <img src={st.clip.thumb} alt="" {...stylex.props(styles.poster)} />
          ) : null}
        </Stack>
        {zone && isZoneOn && <SafeZoneLayer zone={zone} />}
        {dragging && (
          <Stack xstyle={styles.guides} aria-hidden="true">
            <Stack xstyle={styles.off} style={{top: 0, height: `${lo * 100}%`}} />
            <Stack xstyle={styles.off} style={{top: `${hi * 100}%`, bottom: 0}} />
            <Stack xstyle={styles.pillStart} style={{top: `calc(${lo * 100}% + var(--spacing-1))`}}>
              <Text type="supporting" color="inherit">Bereich für Untertitel</Text>
            </Stack>
            {snap && (
              <Stack xstyle={styles.snapLine} style={{top: `${snap.v * 100}%`}}>
                <Stack xstyle={styles.pill} style={{top: 'calc(var(--spacing-3) * -1)'}}>
                  <Text type="supporting" color="inherit">{snap.label}</Text>
                </Stack>
              </Stack>
            )}
          </Stack>
        )}
        {capsOn && plate && !overlay && (
          <Stack
            xstyle={[styles.handle, dragging && styles.handleOn]}
            style={{top: `${capY * 100}%`, height: `${band * 100}%`}}
            role="slider"
            tabIndex={0}
            aria-orientation="vertical"
            aria-label="Höhe der Untertitel. Ziehen oder Pfeiltasten."
            aria-valuemin={Math.round(lo * 100)}
            aria-valuemax={Math.round(hi * 100)}
            aria-valuenow={Math.round(capY * 100)}
            aria-valuetext={`${Math.round(capY * 100)} % von oben`}
            onPointerDown={onDown}
            onKeyDown={onKey}
          />
        )}
        {overlay && (
          <Center xstyle={styles.messageLayer} padding={4}>
            <Card padding={4} elevation="med">
              {overlay}
            </Card>
          </Center>
        )}
      </Stack>

      <HStack gap={2} vAlign="center">
        <IconButton
          label={tp.paused ? 'Abspielen (Leertaste)' : 'Pause (Leertaste)'}
          tooltip={tp.paused ? 'Abspielen (Leertaste)' : 'Pause (Leertaste)'}
          size="sm"
          variant="ghost"
          isDisabled={!videoEl}
          icon={<Icon icon={tp.paused ? PlayIcon : PauseIcon} size="sm" />}
          onClick={togglePlay}
        />
        <StackItem size="fill">
          <Slider
            label="Position im Clip"
            isLabelHidden
            valueDisplay="none"
            min={0}
            max={Math.max(0.1, tp.dur || st.clip.duration_s || 0.1)}
            step={0.01}
            value={clamp(tp.cur, 0, Math.max(0.1, tp.dur || st.clip.duration_s || 0.1))}
            isDisabled={!videoEl}
            onChange={(v: number | [number, number]) => {
              if (videoEl) videoEl.currentTime = v as number;
            }}
          />
        </StackItem>
        <Text type="supporting" color="secondary" hasTabularNumbers>{`${fmtPrecise(tp.cur)} / ${fmtTime(tp.dur)}`}</Text>
        <IconButton
          label={tp.muted ? 'Ton einschalten' : 'Ton ausschalten'}
          tooltip={tp.muted ? 'Ton einschalten' : 'Ton ausschalten'}
          size="sm"
          variant="ghost"
          isDisabled={!videoEl}
          icon={<Icon icon={tp.muted ? SpeakerXMarkIcon : SpeakerWaveIcon} size="sm" />}
          onClick={() => {
            if (!videoEl) return;
            videoEl.muted = !videoEl.muted;
            lsSet('cf.edmute', videoEl.muted ? '1' : '0');
          }}
        />
      </HStack>

      <HStack gap={3} vAlign="center" wrap="wrap">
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
        <HStack gap={1} vAlign="center">
          <Icon icon={ArrowsUpDownIcon} size="sm" color="secondary" />
          <Text type="supporting" color="secondary">Untertitel im Bild ziehen</Text>
        </HStack>
      </HStack>

      {banner}
      {subErr && (
        <Banner status="warning" title="Die Live-Untertitel konnten nicht starten." description="Bitte die Seite neu laden." />
      )}
      {live.assErr && <Banner status="warning" title="Untertitel-Vorschau" description={live.assErr} />}
      {live.notes.map(n => (
        <HStack key={n} gap={2} vAlign="start">
          <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
          <Text type="supporting" color="secondary">{n}</Text>
        </HStack>
      ))}
    </VStack>
  );
}
