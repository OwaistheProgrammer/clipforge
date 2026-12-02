// Controls of the editor: "Untertitel" tab (style, size, height, colours, hook, cliffhanger) and "Bild" tab (layout, crop).
import {useEffect, useRef, useState, type ReactNode} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Grid} from '@astryxdesign/core/Grid';
import {Icon} from '@astryxdesign/core/Icon';
import {SelectableCard} from '@astryxdesign/core/SelectableCard';
import {Selector} from '@astryxdesign/core/Selector';
import {Slider} from '@astryxdesign/core/Slider';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, Stack, VStack} from '@astryxdesign/core/Stack';
import {Switch} from '@astryxdesign/core/Switch';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {ArrowUturnLeftIcon, InformationCircleIcon} from '@heroicons/react/24/outline';
import {api, enc, type StyleOverrides} from '../../lib/api';
import {clamp, LAYOUT_LABEL, STYLE_LABEL} from '../../lib/format';
import {LAYOUT_HINT, LAYOUT_SHORT, STYLE_ORDER} from './editorModel';
import type {EditorApi} from './useEditorState';

const styles = stylex.create({
  color: {
    width: 'var(--spacing-10)',
    height: 'var(--spacing-8)',
    padding: 0,
    borderWidth: 'var(--border-width)',
    borderStyle: 'solid',
    borderColor: 'var(--color-border)',
    borderRadius: 'var(--radius-element)',
    backgroundColor: 'transparent',
    cursor: 'pointer',
  },
  sample: {textAlign: 'center', lineHeight: 1.2, display: 'block'},
  tileBox: {minHeight: 'var(--spacing-12)'},
  frame: {
    position: 'relative',
    width: '100%',
    overflow: 'hidden',
    borderRadius: 'var(--radius-element)',
    backgroundColor: 'var(--color-overlay)',
    touchAction: 'pan-y',
  },
  frameOn: {cursor: 'ew-resize', touchAction: 'none'},
  frameVideo: {position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', display: 'block', pointerEvents: 'none'},
  win: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    borderStyle: 'solid',
    borderWidth: 'calc(var(--border-width) * 2)',
    borderColor: 'var(--color-on-dark)',
    boxShadow: '0 0 0 100vmax var(--color-overlay)',
    pointerEvents: 'none',
  },
  winAuto: {borderStyle: 'dashed'},
  frameMsg: {position: 'absolute', inset: 0, color: 'var(--color-on-dark)'},
});

// ---------------------------------------------------------------- helpers

const loadedFonts = new Set<string>();
/** Makes a caption font (served by the job) available to the page so style tiles can show it. */
function ensureFont(name: string, url: string | undefined) {
  const key = name.toLowerCase();
  if (!url || loadedFonts.has(key) || !('FontFace' in window)) return;
  loadedFonts.add(key);
  try {
    new FontFace(`cf-${key}`, `url("${url}")`)
      .load()
      .then(ff => document.fonts.add(ff))
      .catch(() => loadedFonts.delete(key));
  } catch {
    /* bad font */
  }
}

function Section({title, children}: {title: string; children: ReactNode}) {
  return (
    <VStack gap={3}>
      <Heading level={3}>{title}</Heading>
      {children}
    </VStack>
  );
}

function NumberSlider({
  label,
  value,
  min,
  max,
  step,
  format,
  isDisabled,
  onLive,
  onEnd,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  format: (v: number) => string;
  isDisabled?: boolean;
  onLive: (v: number) => void;
  onEnd: () => void;
}) {
  return (
    <Slider
      label={label}
      value={clamp(value, min, max)}
      min={min}
      max={max}
      step={step}
      valueDisplay="text"
      formatValue={format}
      isDisabled={isDisabled}
      onChange={(v: number | [number, number]) => onLive(v as number)}
      onChangeEnd={onEnd}
    />
  );
}

function ColorField({
  label,
  value,
  isDisabled,
  onLive,
  onEnd,
}: {
  label: string;
  value: string;
  isDisabled?: boolean;
  onLive: (v: string) => void;
  onEnd: () => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const endRef = useRef(onEnd);
  endRef.current = onEnd;
  // The browser's "change" event comes when the colour picker closes: that is one step in the history.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const on = () => endRef.current();
    el.addEventListener('change', on);
    return () => el.removeEventListener('change', on);
  }, []);
  return (
    <HStack gap={2} vAlign="center">
      <input
        ref={ref}
        type="color"
        aria-label={label}
        disabled={isDisabled}
        value={value.toLowerCase()}
        onChange={e => onLive(e.target.value.toUpperCase())}
        {...stylex.props(styles.color)}
      />
      <VStack gap={0}>
        <Text type="supporting">{label}</Text>
        <Text type="supporting" color="secondary" hasTabularNumbers>
          {value.toUpperCase()}
        </Text>
      </VStack>
    </HStack>
  );
}

// ---------------------------------------------------------------- tab "Untertitel"

export function CaptionsPanel({ed}: {ed: EditorApi}) {
  const {st, live, draft} = ed;
  if (!st || !live) return null;
  const so = draft.style_overrides;
  const ev = <K extends keyof StyleOverrides>(k: K) => (so[k] !== undefined ? so[k] : live.eff[k]) as StyleOverrides[K];
  const capsOn = (draft.captions ?? st.run.captions) !== false;
  const hookOn = (draft.hook ?? st.run.hook) !== false;
  const curStyle = draft.style ?? st.run.style;
  const [lo, hi] = st.limits || [0.1, 0.95];
  const setOv = (k: keyof StyleOverrides, v: number | string | boolean, commit = false) =>
    ed.set(d => ((d.style_overrides as Record<string, unknown>)[k] = v), {commit});
  const hasOv = Object.keys(so).length > 0;
  const posY = so.position_y ?? live.capY ?? Number(ev('position_y')) ?? 0.68;
  const off = !capsOn;

  const names = [...st.styles].sort((a, b) => {
    const r = (n: string) => (STYLE_ORDER.indexOf(n) < 0 ? 99 : STYLE_ORDER.indexOf(n));
    return r(a) - r(b);
  });
  for (const n of names) {
    const p = ed.presets[n];
    if (p) ensureFont(p.style.font, p.fonts[p.style.font.toLowerCase()]);
  }

  const cf = st.cliff;
  const own = draft.cliff_text;
  const cliffOff = cf?.mode === 'off';
  const cliffOn = own !== '' && (!!own || !cliffOff);
  const secs = cf ? String(cf.seconds).replace('.', ',') : '';
  const tx = st.texts;
  const clean = (v: string, n: number) => v.replace(/\s+/g, ' ').trimStart().slice(0, n);
  const labelOn = draft.label_text !== '';
  const barOn = draft.progress_bar ?? tx?.progress_bar ?? false;
  const nextOn = draft.cliff_next !== '';

  return (
    <VStack gap={6}>
      <VStack gap={3}>
        <Switch
          label="Untertitel zeigen"
          value={capsOn}
          onChange={v => ed.set(d => (d.captions = v === st.run.captions ? null : v))}
        />
      </VStack>

      <Section title="Texte im Video">
        <Switch label="Hook-Text am Anfang" value={hookOn} onChange={v => ed.set(d => (d.hook = v === st.run.hook ? null : v))} />
        {hookOn && tx && (
          <TextInput
            label="Hook-Text"
            value={draft.hook_text ?? tx.hook}
            onChange={v => {
              const t = clean(v, 80);
              ed.set(d => (d.hook_text = t.trim() && t.trim() !== tx.hook ? t : null), {commit: false});
            }}
            onBlur={() => {
              ed.set(d => (d.hook_text = d.hook_text?.trim() || null), {commit: false});
              ed.commit();
            }}
          />
        )}
        {tx?.label && (
          <>
            <Switch
              label={`Teil-Etikett oben («${tx.label}»)`}
              value={labelOn}
              onChange={v => ed.set(d => (d.label_text = v ? null : ''))}
            />
            {labelOn && (
              <TextInput
                label="Etikett"
                value={draft.label_text ?? tx.label}
                onChange={v => {
                  const t = clean(v, 40);
                  ed.set(d => (d.label_text = t.trim() && t.trim() !== tx.label ? t : null), {commit: false});
                }}
                onBlur={() => {
                  ed.set(d => (d.label_text = d.label_text?.trim() || null), {commit: false});
                  ed.commit();
                }}
              />
            )}
          </>
        )}
        <Switch
          label="Fortschrittsbalken"
          value={barOn}
          onChange={v => ed.set(d => (d.progress_bar = v === (tx?.progress_bar ?? false) ? null : v))}
        />
      </Section>

      {cf && (
        <Section title="Cliffhanger am Ende">
          {!cliffOff && (
            <Switch label="Karte zeigen" value={cliffOn} onChange={v => ed.set(d => (d.cliff_text = v ? null : ''))} />
          )}
          <TextInput
            label="Text"
            value={own ? own : cf.auto || ''}
            isDisabled={own === ''}
            placeholder={cf.auto ? '' : 'Eigener Text (leer = nur die zweite Zeile)'}
            onChange={v => {
              const t = v.replace(/\s+/g, ' ').trim().slice(0, 80);
              ed.set(d => (d.cliff_text = t && t !== cf.auto ? t : null), {commit: false});
            }}
            onBlur={() => ed.commit()}
          />
          {cliffOn && (
            <>
              <Switch
                label="Zweite Zeile zeigen"
                value={nextOn}
                onChange={v => ed.set(d => (d.cliff_next = v ? null : ''))}
              />
              {nextOn && (
                <TextInput
                  label="Zweite Zeile"
                  value={draft.cliff_next ?? cf.next}
                  onChange={v => {
                    const t = clean(v, 40);
                    ed.set(d => (d.cliff_next = t.trim() && t.trim() !== cf.next ? t : null), {commit: false});
                  }}
                  onBlur={() => {
                    ed.set(d => (d.cliff_next = d.cliff_next?.trim() || null), {commit: false});
                    ed.commit();
                  }}
                />
              )}
            </>
          )}
          <Text type="supporting" color="secondary">
            {cliffOff
              ? `Automatisch aus. Mit eigenem Text erscheint die Karte in den letzten ${secs} s.`
              : `Zeigt die letzten ${secs} s.`}
          </Text>
        </Section>
      )}

      {off && (
        <HStack gap={2} vAlign="center">
          <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
          <Text type="supporting" color="secondary">
            Untertitel sind aus. Schalte sie ein, um den Stil zu ändern.
          </Text>
        </HStack>
      )}

      <Section title="Stil">
        <Grid columns={2} gap={2}>
          {names.map(n => {
            const p = ed.presets[n];
            const upper = p?.style.uppercase !== false;
            const words = upper ? ['SO', "GEHT'S"] : ['So', "geht's"];
            const ow = p?.style.outline ? Math.max(1, ((p.style.outline || 0) / (p.style.font_size || 110)) * 22 * 2) : 0;
            return (
              <SelectableCard
                key={n}
                label={`Stil ${STYLE_LABEL[n] || n}`}
                isSelected={n === curStyle}
                isDisabled={off}
                padding={3}
                onChange={() => {
                  if (n === curStyle) return;
                  ed.set(d => {
                    d.style = n === st.run.style ? null : n;
                    // A new look starts clean; only the chosen height stays.
                    const pos = d.style_overrides.position_y;
                    d.style_overrides = pos !== undefined ? {position_y: pos} : {};
                  });
                }}>
                <VStack gap={1} hAlign="center" vAlign="center" xstyle={styles.tileBox}>
                  {p ? (
                    <HStack gap={1} hAlign="center" aria-hidden="true">
                      {[
                        [words[0], p.style.primary],
                        [words[1], p.style.highlight],
                      ].map(([w, color]) => (
                        <Text
                          key={w}
                          xstyle={styles.sample}
                          style={{
                            fontFamily: `"cf-${p.style.font.toLowerCase()}", sans-serif`,
                            color,
                            WebkitTextStroke: ow ? `${ow.toFixed(1)}px ${p.style.outline_color}` : undefined,
                            paintOrder: 'stroke fill',
                          }}>
                          {w}
                        </Text>
                      ))}
                    </HStack>
                  ) : (
                    <Spinner size="sm" aria-label="Lädt" />
                  )}
                  <Text type="supporting" color="secondary">
                    {(STYLE_LABEL[n] || n) + (n === st.run.style ? ' · Lauf' : '')}
                  </Text>
                </VStack>
              </SelectableCard>
            );
          })}
        </Grid>
      </Section>

      <Section title="Grösse und Platz">
        <NumberSlider
          label="Schriftgrösse"
          value={Number(ev('font_size')) || 110}
          min={40}
          max={220}
          step={2}
          isDisabled={off}
          format={v => String(Math.round(v))}
          onLive={v => setOv('font_size', v)}
          onEnd={ed.commit}
        />
        <VStack gap={1}>
          <NumberSlider
            label="Höhe"
            value={posY}
            min={lo}
            max={hi}
            step={0.005}
            isDisabled={off}
            format={v => `${Math.round(v * 100)} % von oben`}
            onLive={v => setOv('position_y', v)}
            onEnd={ed.commit}
          />
          {so.position_y !== undefined && (
            <HStack>
              <Button
                label="Höhe wie im Stil"
                size="sm"
                variant="ghost"
                tooltip="Höhe wie im Stil vorgesehen"
                onClick={() => ed.set(d => delete d.style_overrides.position_y)}
              />
            </HStack>
          )}
        </VStack>
        <NumberSlider
          label="Wörter pro Zeile"
          value={Number(ev('words_per_line')) || 3}
          min={1}
          max={8}
          step={1}
          isDisabled={off}
          format={v => `${Math.round(v)} ${Math.round(v) === 1 ? 'Wort' : 'Wörter'}`}
          onLive={v => setOv('words_per_line', v)}
          onEnd={ed.commit}
        />
        <NumberSlider
          label="Rand"
          value={Number(ev('outline')) || 0}
          min={0}
          max={20}
          step={1}
          isDisabled={off}
          format={v => (v ? String(Math.round(v)) : 'kein Rand')}
          onLive={v => setOv('outline', v)}
          onEnd={ed.commit}
        />
      </Section>

      <Section title="Farben">
        <Grid columns={2} gap={3}>
          {(
            [
              ['primary', 'Text'],
              ['highlight', 'Aktuelles Wort'],
              ['keywords_color', 'Schlüsselwörter'],
              ['outline_color', 'Rand'],
            ] as const
          ).map(([k, label]) => (
            <ColorField
              key={k}
              label={label}
              value={String(ev(k) || '#000000')}
              isDisabled={off}
              onLive={v => setOv(k, v)}
              onEnd={ed.commit}
            />
          ))}
        </Grid>
        <Switch label="Grossbuchstaben" value={!!ev('uppercase')} isDisabled={off} onChange={v => setOv('uppercase', v, true)} />
      </Section>

      {hasOv && (
        <HStack>
          <Button
            label="Eigene Anpassungen entfernen"
            size="sm"
            variant="ghost"
            icon={<Icon icon={ArrowUturnLeftIcon} size="sm" />}
            onClick={() => ed.set(d => (d.style_overrides = {}))}
          />
        </HStack>
      )}
    </VStack>
  );
}

// ---------------------------------------------------------------- tab "Bild"

export function PicturePanel({ed, jobId}: {ed: EditorApi; jobId: string}) {
  const {st, draft, saved} = ed;
  if (!st) return null;
  const run = st.run.layout;
  const lay = draft.layout ?? run;
  const resolved = st.resolved_layout;
  const picDirty = draft.layout !== saved.layout || draft.crop_x !== saved.crop_x;
  const missed = !picDirty && !!st.layout_note && ['split', 'facecam'].includes(lay) && resolved !== lay;
  const showCrop = lay === 'crop' || (lay === 'auto' && resolved === 'crop');
  const cropX = draft.crop_x;
  const lastCrop = useRef<number | null>(null);

  const options = st.layouts.map(n => ({
    value: n,
    label:
      n === 'auto' && resolved && resolved !== 'auto'
        ? `Automatisch (${LAYOUT_SHORT[resolved] || resolved})`
        : (LAYOUT_LABEL[n] || n) + (n === run ? ' · Lauf' : ''),
    description: LAYOUT_HINT[n] || '',
  }));

  return (
    <VStack gap={5}>
      {picDirty ? (
        <Banner status="warning" title="Noch nicht in der Vorschau" description="Erst «Speichern», dann «Vorschau erstellen»." />
      ) : missed ? (
        <Banner
          status="warning"
          title="Diese Aufteilung passt hier nicht"
          description={`«${LAYOUT_LABEL[lay] || lay}» passt bei diesem Clip nicht: ${st.layout_note} Die Vorschau zeigt darum «${LAYOUT_SHORT[resolved || ''] || resolved}».`}
        />
      ) : (
        <HStack gap={2} vAlign="center">
          <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
          <Text type="supporting" color="secondary">
            Bildänderungen brauchen eine neue Vorschau (dauert ein paar Sekunden).
          </Text>
        </HStack>
      )}

      <Section title="Bildaufteilung">
        <Selector
          label="Bildaufteilung"
          isLabelHidden
          options={options}
          value={lay}
          onChange={v => {
            if (!v) return;
            ed.set(d => {
              d.layout = v === run ? null : v;
              if (!['auto', 'crop'].includes(d.layout ?? run)) d.crop_x = null; // no crop: no position
            });
          }}
        />
        {st.layout_note && !missed && !picDirty && ['split', 'facecam'].includes(lay) && (
          <Text type="supporting" color="secondary">{st.layout_note}</Text>
        )}
      </Section>

      {showCrop && (
        <Section title="Ausschnitt">
          {lay === 'auto' && (
            <Text type="supporting" color="secondary">
              «Automatisch» hat Zuschneiden gewählt. Eine feste Position gilt, solange es dabei bleibt.
            </Text>
          )}
          <Switch
            label="Automatisch dem Gesicht folgen"
            value={cropX === null}
            onChange={on =>
              ed.set(d => {
                if (on) {
                  lastCrop.current = d.crop_x ?? lastCrop.current;
                  d.crop_x = null;
                } else d.crop_x = lastCrop.current ?? 0.5;
              })
            }
          />
          <CropFrame ed={ed} jobId={jobId} />
          <Slider
            label="Position links – rechts"
            value={cropX ?? 0.5}
            min={0}
            max={1}
            step={0.01}
            isDisabled={cropX === null}
            valueDisplay="text"
            formatValue={v =>
              cropX === null
                ? 'folgt dem Gesicht'
                : v < 0.45
                  ? `${Math.round(v * 100)} % · eher links`
                  : v > 0.55
                    ? `${Math.round(v * 100)} % · eher rechts`
                    : `${Math.round(v * 100)} % · Mitte`
            }
            onChange={(v: number | [number, number]) => ed.set(d => (d.crop_x = v as number), {commit: false})}
            onChangeEnd={ed.commit}
          />
        </Section>
      )}
    </VStack>
  );
}

/** Source frame with the crop window; drag the window to place the crop. */
function CropFrame({ed, jobId}: {ed: EditorApi; jobId: string}) {
  const {st, draft} = ed;
  const [src, setSrc] = useState<{url: string; at: number} | null>(null);
  const [msg, setMsg] = useState<string | null>('loading');
  const [aspect, setAspect] = useState<number | null>(null);
  const frameRef = useRef<HTMLElement | null>(null);
  const clip = st?.clip;
  const cs = clip?.start;
  const ce = clip?.end;

  useEffect(() => {
    if (cs === undefined || ce === undefined) return;
    let alive = true;
    const at = cs + Math.min(3, (ce - cs) / 3);
    api<{url: string; offset: number}>('GET', `/api/jobs/${enc(jobId)}/preview?start=${at.toFixed(2)}&end=${Math.min(ce, at + 2).toFixed(2)}`)
      .then(p => alive && setSrc({url: p.url, at: Math.max(0, at - (p.offset || 0))}))
      .catch(e => alive && setMsg((e as {status?: number}).status === 404 ? 'Bild hier nicht verfügbar (nur Ton geladen). Der Regler funktioniert trotzdem.' : String((e as Error).message)));
    return () => {
      alive = false;
    };
  }, [jobId, cs, ce]);

  if (!st) return null;
  const ww = aspect ? clamp(st.width / st.height / aspect, 0.05, 1) : 0.32;
  const v = draft.crop_x;
  const c = clamp(v ?? 0.5, ww / 2, 1 - ww / 2);

  const onDown = (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0 || v === null || !aspect) return;
    e.preventDefault();
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    const rect = el.getBoundingClientRect();
    const setX = (ev: {clientX: number}) => {
      const x = clamp((ev.clientX - rect.left) / rect.width, ww / 2, 1 - ww / 2);
      ed.set(d => (d.crop_x = Math.round(x * 100) / 100), {commit: false});
    };
    setX(e);
    const up = () => {
      el.removeEventListener('pointermove', setX);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
      ed.commit();
    };
    el.addEventListener('pointermove', setX);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
  };

  return (
    <Stack
      ref={frameRef}
      xstyle={[styles.frame, v !== null && !!aspect && styles.frameOn]}
      style={{aspectRatio: String(aspect || 16 / 9)}}
      aria-hidden="true"
      onPointerDown={onDown}>
      {src && (
        <video
          src={src.url}
          muted
          preload="auto"
          playsInline
          tabIndex={-1}
          onLoadedMetadata={e => {
            const el = e.currentTarget;
            setAspect(el.videoWidth && el.videoHeight ? el.videoWidth / el.videoHeight : 16 / 9);
            el.currentTime = src.at;
            setMsg(null);
          }}
          onError={() => setMsg('Bild konnte nicht geladen werden.')}
          {...stylex.props(styles.frameVideo)}
        />
      )}
      {aspect && <Stack xstyle={[styles.win, v === null && styles.winAuto]} style={{width: `${ww * 100}%`, left: `${(c - ww / 2) * 100}%`}} />}
      {msg && (
        <Stack xstyle={styles.frameMsg} vAlign="center" hAlign="center" padding={3}>
          {msg === 'loading' ? <Spinner size="sm" aria-label="Lädt" /> : <Text type="supporting" color="inherit">{msg}</Text>}
        </Stack>
      )}
    </Stack>
  );
}
