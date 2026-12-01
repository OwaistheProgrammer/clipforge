// "Zeiten & Text": set start/end on a word, nudge by 0.5 s, correct words (POST words), preview in the source video.
import {useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Center} from '@astryxdesign/core/Center';
import {Grid} from '@astryxdesign/core/Grid';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Popover} from '@astryxdesign/core/Popover';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, Stack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {
  ArrowUturnLeftIcon,
  CheckIcon,
  PlayIcon,
  SparklesIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import {api, enc, errorText, type Clip, type Job, type Word} from '../../lib/api';
import {clamp, fmtPrecise, fmtSec, round3} from '../../lib/format';

const PAD = 20; // seconds of transcript before/after the clip
const NUDGE = 0.5;

const styles = stylex.create({
  preview: {
    position: 'relative',
    width: '100%',
    aspectRatio: '16 / 9',
    overflow: 'hidden',
    borderRadius: 'var(--radius-element)',
    backgroundColor: 'var(--color-background-inverted)',
  },
  video: {position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'contain', display: 'block'},
  previewMsg: {position: 'absolute', inset: 0, color: 'var(--color-on-dark)', textAlign: 'center'},
  transcript: {
    maxHeight: '22rem',
    overflowY: 'auto',
    padding: 'var(--spacing-3)',
    borderRadius: 'var(--radius-element)',
    backgroundColor: 'var(--color-background-muted)',
    lineHeight: 2,
  },
  word: {
    display: 'inline',
    font: 'inherit',
    color: 'var(--color-text-primary)',
    backgroundColor: 'transparent',
    borderWidth: 0,
    paddingInline: 'var(--spacing-0-5)',
    marginInline: 0,
    borderRadius: 'var(--radius-inner)',
    cursor: 'pointer',
    ':hover': {backgroundColor: {default: null, '@media (hover: hover)': 'var(--color-tint-hover)'}},
  },
  inClip: {backgroundColor: 'var(--color-accent-muted)', borderRadius: 0},
  first: {
    borderStartStartRadius: 'var(--radius-inner)',
    borderEndStartRadius: 'var(--radius-inner)',
    boxShadow: 'inset calc(var(--border-width) * 3) 0 0 var(--color-accent)',
  },
  last: {
    borderStartEndRadius: 'var(--radius-inner)',
    borderEndEndRadius: 'var(--radius-inner)',
    boxShadow: 'inset calc(var(--border-width) * -3) 0 0 var(--color-accent)',
  },
  firstLast: {boxShadow: 'inset calc(var(--border-width) * 3) 0 0 var(--color-accent), inset calc(var(--border-width) * -3) 0 0 var(--color-accent)'},
  fixed: {
    textDecorationLine: 'underline',
    textDecorationStyle: 'dotted',
    textDecorationColor: 'var(--color-success)',
    textUnderlineOffset: '0.25em',
  },
  removed: {textDecorationLine: 'line-through', color: 'var(--color-text-secondary)'},
  playing: {backgroundColor: 'var(--color-warning-muted)'},
  open: {outlineStyle: 'solid', outlineWidth: 'var(--focus-outline-width)', outlineColor: 'var(--focus-outline-color)'},
});

interface Props {
  job: Job;
  clip: Clip;
  minS: number;
  maxS: number;
  isBusy: boolean;
  onSaveTimes: (start: number, end: number) => Promise<Clip | null>;
  onWordsChanged: () => void;
  onClose: () => void;
  onDirtyChange: (dirty: boolean) => void;
  mainVideo: RefObject<HTMLVideoElement | null>;
}

export function TrimPanel({job, clip: c, minS, maxS, isBusy, onSaveTimes, onWordsChanged, onClose, onDirtyChange, mainVideo}: Props) {
  const showToast = useToast();
  const dur = job.duration_s || c.end + PAD;
  const [start, setStart] = useState(c.start);
  const [end, setEnd] = useState(c.end);
  const [range, setRange] = useState({from: Math.max(0, c.start - PAD), to: Math.min(dur, c.end + PAD)});
  const [words, setWords] = useState<Word[] | null>(null);
  const [sentences, setSentences] = useState<Set<number>>(new Set());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{url: string; offset: number} | null>(null);
  const [previewState, setPreviewState] = useState<'loading' | 'ok' | 'none' | 'error'>('loading');
  const [previewMsg, setPreviewMsg] = useState<string | null>(null);
  const [playingIdx, setPlayingIdx] = useState(-1);
  const [pop, setPop] = useState<number | null>(null);
  const [fix, setFix] = useState('');
  const [saving, setSaving] = useState(false);
  const anchor = useRef<HTMLElement | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const boxRef = useRef<HTMLElement>(null);
  const stopAt = useRef<number | null>(null);
  const scrolled = useRef(false);

  // Another clip: start over.
  useEffect(() => {
    setStart(c.start);
    setEnd(c.end);
    setRange({from: Math.max(0, c.start - PAD), to: Math.min(dur, c.end + PAD)});
    setWords(null);
    setPop(null);
    scrolled.current = false;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.clip_id]);
  // Saved times came back (snapped to words).
  useEffect(() => {
    setStart(c.start);
    setEnd(c.end);
  }, [c.start, c.end]);

  const dirty = Math.abs(start - c.start) > 0.001 || Math.abs(end - c.end) > 0.001;
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);

  const loadWords = useCallback(async () => {
    setLoading(true);
    try {
      const r = await api<{words: Word[]; sentences: number[]}>(
        'GET',
        `/api/jobs/${enc(job.job_id)}/words?start=${range.from.toFixed(2)}&end=${range.to.toFixed(2)}`,
      );
      setWords(r.words || []);
      setSentences(new Set((r.sentences || []).map(round3)));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
    setLoading(false);
  }, [job.job_id, range.from, range.to]);

  useEffect(() => {
    loadWords();
  }, [loadWords]);

  const loadPreview = useCallback(
    async (at: number) => {
      try {
        const e = Math.max(end, at + 1);
        const p = await api<{url: string; offset: number}>(
          'GET',
          `/api/jobs/${enc(job.job_id)}/preview?start=${at.toFixed(2)}&end=${e.toFixed(2)}`,
        );
        setPreview(p);
        setPreviewState('ok');
        setPreviewMsg(null);
        return p;
      } catch (err) {
        setPreview(null);
        setPreviewState((err as {status?: number}).status === 404 ? 'none' : 'error');
        setPreviewMsg(errorText(err));
        return null;
      }
    },
    [job.job_id, end],
  );

  useEffect(() => {
    setPreviewState('loading');
    loadPreview(c.start).then(p => {
      const v = videoRef.current;
      if (p && v) {
        const go = () => {
          v.currentTime = Math.max(0, c.start - (p.offset || 0));
        };
        if (v.readyState >= 1) go();
        else v.addEventListener('loadedmetadata', go, {once: true});
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.clip_id]);

  const extend = (side: -1 | 1) =>
    setRange(r => (side < 0 ? {...r, from: Math.max(0, r.from - PAD)} : {...r, to: Math.min(dur, r.to + PAD)}));

  const nudge = (which: 'start' | 'end', d: number) => {
    if (which === 'start') {
      const v = round3(clamp(start + d, 0, dur));
      if (v >= end - 1) return;
      setStart(v);
      if (v < range.from + 2 && range.from > 0) extend(-1);
    } else {
      const v = round3(clamp(end + d, 0, dur));
      if (v <= start + 1) return;
      setEnd(v);
      if (v > range.to - 2 && range.to < dur) extend(1);
    }
  };

  const setEdge = (which: 'start' | 'end', w: Word) => {
    if (which === 'start') {
      if (w.start >= end - 1) {
        showToast({type: 'error', body: 'Der Start muss vor dem Ende liegen.'});
        return;
      }
      setStart(w.start);
    } else {
      if (w.end <= start + 1) {
        showToast({type: 'error', body: 'Das Ende muss nach dem Start liegen.'});
        return;
      }
      setEnd(w.end);
    }
  };

  const play = async (from?: number) => {
    const s = typeof from === 'number' ? from : start;
    // Ask again with the start we play from (mode B: another section may hold it).
    const p = await loadPreview(s);
    const v = videoRef.current;
    if (!p || !v) return;
    stopAt.current = end;
    const go = () => {
      v.currentTime = Math.max(0, s - (p.offset || 0));
      v.play().catch(() => {});
    };
    if (v.readyState >= 1 && v.currentSrc.endsWith(p.url)) go();
    else v.addEventListener('loadedmetadata', go, {once: true});
    mainVideo.current?.pause();
  };

  const onTime = () => {
    const v = videoRef.current;
    if (!v || !preview || !words) return;
    const src = v.currentTime + (preview.offset || 0);
    if (stopAt.current && src >= stopAt.current) {
      v.pause();
      stopAt.current = null;
    }
    let idx = -1;
    for (let i = 0; i < words.length; i++) {
      if (words[i].start <= src + 0.02) idx = i;
      else break;
    }
    setPlayingIdx(idx >= 0 && src <= words[idx].end + 0.6 ? idx : -1);
  };

  const fixWord = async (i: number, value: string) => {
    if (!words) return;
    const w = words[i];
    setPop(null);
    if (value === w.w) return;
    const original = w.orig ?? w.w;
    const before = words;
    setWords(words.map((x, k) => (k === i ? {...x, w: value, orig: value === original ? null : original} : x)));
    try {
      await api('POST', `/api/jobs/${enc(job.job_id)}/words`, {edits: [{start: w.start, w: value}]});
      showToast({
        body: value === original ? 'Original wiederhergestellt.' : value === '' ? 'Wort aus den Untertiteln entfernt.' : `Korrigiert: «${value}»`,
      });
      onWordsChanged();
    } catch (e) {
      setWords(before);
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const save = async () => {
    setSaving(true);
    const u = await onSaveTimes(round3(start), round3(end));
    setSaving(false);
    if (u) showToast({body: 'Zeiten gespeichert. Sie gelten ab dem nächsten Rendern.'});
  };

  // Indices of the words inside the clip.
  const [firstIn, lastIn] = useMemo(() => {
    let f = -1;
    let l = -1;
    (words || []).forEach((w, i) => {
      if (w.start >= start - 0.01 && w.end <= end + 0.01) {
        if (f < 0) f = i;
        l = i;
      }
    });
    return [f, l];
  }, [words, start, end]);

  // First load: scroll to the clip start.
  useEffect(() => {
    if (scrolled.current || !words?.length) return;
    const el = boxRef.current?.querySelector<HTMLElement>(`[data-i="${firstIn}"]`);
    if (el && boxRef.current) {
      boxRef.current.scrollTop = Math.max(0, el.offsetTop - boxRef.current.offsetTop - 60);
      scrolled.current = true;
    }
  }, [words, firstIn]);

  const len = end - start;
  const bad = len < minS || len > maxS;
  const aiDiff =
    (Math.abs(start - c.ai_start) > 0.001 || Math.abs(end - c.ai_end) > 0.001) &&
    (Math.abs(c.start - c.ai_start) > 0.001 || Math.abs(c.end - c.ai_end) > 0.001);

  const delta = (a: number, b: number) => {
    const d = Math.round((a - b) * 10) / 10;
    return Math.abs(d) < 0.05 ? '' : ` ${d > 0 ? '+' : '−'}${fmtSec(Math.abs(d))}`;
  };

  const edge = (label: string, which: 'start' | 'end') => {
    const val = which === 'start' ? start : end;
    const saved = which === 'start' ? c.start : c.end;
    const changed = Math.abs(val - saved) > 0.001;
    return (
      <VStack gap={1}>
        <Text type="label">{label}</Text>
        <HStack gap={1} vAlign="center">
          <Text type="large" weight="semibold" hasTabularNumbers color={changed ? 'accent' : 'primary'}>
            {fmtPrecise(val)}
          </Text>
          <Text type="supporting" color="secondary">
            {delta(val, saved)}
          </Text>
        </HStack>
        <HStack gap={1}>
          <Button label={`−0,5 s`} size="sm" aria-label={`${label} ${NUDGE} Sekunden früher`} onClick={() => nudge(which, -NUDGE)} />
          <Button label={`+0,5 s`} size="sm" aria-label={`${label} ${NUDGE} Sekunden später`} onClick={() => nudge(which, NUDGE)} />
        </HStack>
      </VStack>
    );
  };

  const popWord = pop !== null && words ? words[pop] : null;

  return (
    <Card padding={5}>
      <VStack gap={4}>
        <HStack gap={3} vAlign="center">
          <StackItem size="fill">
            <VStack gap={0.5}>
              <Heading level={2}>Zeiten und Text bearbeiten</Heading>
              <Text type="supporting" color="secondary">
                {`«${c.title}» – Wort anklicken, um den Start oder das Ende zu setzen oder es zu korrigieren.`}
              </Text>
            </VStack>
          </StackItem>
          <IconButton label="Schliessen (Esc)" tooltip="Schliessen (Esc)" variant="ghost" icon={<Icon icon={XMarkIcon} />} onClick={onClose} />
        </HStack>

        <Grid columns={{minWidth: 300, max: 2}} gap={5}>
          <VStack gap={4}>
            <Stack xstyle={styles.preview}>
              {preview && (
                <video
                  ref={videoRef}
                  src={preview.url}
                  controls
                  preload="auto"
                  playsInline
                  aria-label="Vorschau aus dem Originalvideo"
                  onTimeUpdate={onTime}
                  {...stylex.props(styles.video)}
                />
              )}
              {previewState === 'loading' && !preview && (
                <Center xstyle={styles.previewMsg}>
                  <Spinner shade="onMedia" />
                </Center>
              )}
              {(previewState === 'none' || previewState === 'error') && (
                <Center xstyle={styles.previewMsg} padding={4}>
                  <VStack gap={1}>
                    <Text weight="semibold" color="inherit">
                      Vorschau hier nicht möglich
                    </Text>
                    <Text type="supporting" color="inherit">
                      {previewState === 'none'
                        ? 'Bei diesem Video ist an dieser Stelle nur der Ton geladen (Modus B). Deine neuen Zeiten werden trotzdem gespeichert und beim Rendern verwendet.'
                        : previewMsg || 'Das Quellvideo konnte nicht geladen werden.'}
                    </Text>
                  </VStack>
                </Center>
              )}
            </Stack>
            <Grid columns={2} gap={4}>
              {edge('Start', 'start')}
              {edge('Ende', 'end')}
            </Grid>
            <ProgressBar
              label={`Länge ${fmtSec(len)}`}
              value={clamp(len, 0, maxS)}
              max={maxS}
              hasValueLabel
              formatValueLabel={() =>
                bad ? (len < minS ? `Zu kurz – mindestens ${minS} s` : `Zu lang – höchstens ${maxS} s`) : `erlaubt ${minS}–${maxS} s`
              }
              variant={bad ? 'error' : 'success'}
              marks={[{value: minS, label: `Minimum ${minS} s`}]}
            />
            <HStack gap={2} wrap="wrap" hAlign="between">
              <Button
                label="Vorschau"
                icon={<Icon icon={PlayIcon} />}
                isDisabled={previewState === 'none'}
                onClick={() => play()}
              />
              <Button
                label="Zeiten speichern"
                variant="primary"
                icon={<Icon icon={CheckIcon} />}
                isDisabled={!dirty || bad || isBusy}
                isLoading={saving}
                onClick={save}
              />
            </HStack>
            {(dirty || aiDiff) && (
              <HStack gap={2} wrap="wrap">
                {dirty && (
                  <Button
                    label="Änderung verwerfen"
                    size="sm"
                    variant="ghost"
                    icon={<Icon icon={ArrowUturnLeftIcon} size="sm" />}
                    onClick={() => {
                      setStart(c.start);
                      setEnd(c.end);
                    }}
                  />
                )}
                {aiDiff && (
                  <Button
                    label="KI-Zeiten einsetzen"
                    size="sm"
                    variant="ghost"
                    icon={<Icon icon={SparklesIcon} size="sm" />}
                    tooltip={`KI-Zeiten: ${fmtPrecise(c.ai_start)} – ${fmtPrecise(c.ai_end)}`}
                    onClick={() => {
                      setStart(c.ai_start);
                      setEnd(c.ai_end);
                    }}
                  />
                )}
              </HStack>
            )}
          </VStack>

          <VStack gap={2}>
            <Text type="supporting" color="secondary">
              Hervorgehoben = im Clip · gepunktet unterstrichen = korrigiert · senkrechter Strich = Satzanfang (guter Schnittpunkt)
            </Text>
            {error ? (
              <Banner
                status="error"
                title="Das Transkript konnte nicht geladen werden."
                description={error}
                endContent={<Button label="Nochmals versuchen" size="sm" onClick={loadWords} />}
              />
            ) : words === null ? (
              <VStack gap={3}>
                {[90, 100, 80, 95, 60].map((w, i) => (
                  <Skeleton key={i} height="0.9rem" width={`${w}%`} index={i} />
                ))}
              </VStack>
            ) : words.length === 0 ? (
              <Text color="secondary">In diesem Bereich wurde nichts gesprochen.</Text>
            ) : (
              <Stack
                ref={boxRef}
                xstyle={styles.transcript}
                role="group"
                aria-label="Transkript – Wort anklicken für Start, Ende oder Korrektur">
                {range.from > 0 && (
                  <HStack hAlign="center" paddingBlockEnd={2}>
                    <Button label={`Früheren Text laden (${PAD} s)`} size="sm" variant="ghost" isDisabled={loading} onClick={() => extend(-1)} />
                  </HStack>
                )}
                <Text as="p">
                  {words.map((w, i) => {
                    const prevEnd = i > 0 ? words[i - 1].end : null;
                    const inside = firstIn >= 0 && i >= firstIn && i <= lastIn;
                    const removed = w.w === '' && !!w.orig;
                    return (
                      <WordPiece
                        key={`${w.start}-${i}`}
                        gap={prevEnd !== null && w.start - prevEnd >= 1.5 ? Math.round(w.start - prevEnd) : 0}
                        sentence={i > 0 && sentences.has(round3(w.start))}>
                        <button
                          type="button"
                          data-i={i}
                          title={`${fmtPrecise(w.start)}${w.orig ? ` · vorher: «${w.orig}»` : ''}`}
                          aria-label={`${removed ? `${w.orig} (entfernt)` : w.w}, ${fmtPrecise(w.start)}${inside ? ', im Clip' : ''}${w.orig ? ', korrigiert' : ''}`}
                          aria-haspopup="dialog"
                          aria-expanded={pop === i}
                          onClick={e => {
                            anchor.current = e.currentTarget;
                            setFix(removed ? '' : w.w);
                            setPop(pop === i ? null : i);
                          }}
                          {...stylex.props(
                            styles.word,
                            inside && styles.inClip,
                            inside && i === firstIn && i === lastIn ? styles.firstLast : inside && i === firstIn ? styles.first : inside && i === lastIn && styles.last,
                            w.orig != null && styles.fixed,
                            removed && styles.removed,
                            i === playingIdx && styles.playing,
                            pop === i && styles.open,
                          )}>
                          {removed ? w.orig : w.w}
                        </button>
                      </WordPiece>
                    );
                  })}
                </Text>
                {range.to < dur && (
                  <HStack hAlign="center" paddingBlockStart={2}>
                    <Button label={`Späteren Text laden (${PAD} s)`} size="sm" variant="ghost" isDisabled={loading} onClick={() => extend(1)} />
                  </HStack>
                )}
              </Stack>
            )}
          </VStack>
        </Grid>
      </VStack>

      <Popover
        anchorRef={anchor as RefObject<HTMLElement>}
        isOpen={popWord !== null}
        onOpenChange={o => {
          if (!o) {
            setPop(null);
            anchor.current?.focus();
          }
        }}
        label={popWord ? `Wort «${popWord.w || popWord.orig}»` : 'Wort'}
        width={300}
        content={
          popWord ? (
            <VStack gap={3}>
              <VStack gap={0.5}>
                <Text type="large" weight="semibold">
                  {popWord.w === '' && popWord.orig ? '(entfernt)' : popWord.w}
                </Text>
                <Text type="supporting" color="secondary" hasTabularNumbers>
                  {`${fmtPrecise(popWord.start)}${popWord.orig ? ` · Original: «${popWord.orig}»` : ''}`}
                </Text>
              </VStack>
              <Grid columns={2} gap={2}>
                <Button
                  label="Start hier"
                  size="sm"
                  onClick={() => {
                    setPop(null);
                    setEdge('start', popWord);
                  }}
                />
                <Button
                  label="Ende hier"
                  size="sm"
                  onClick={() => {
                    setPop(null);
                    setEdge('end', popWord);
                  }}
                />
              </Grid>
              <Button
                label="Ab hier anhören"
                size="sm"
                variant="ghost"
                icon={<Icon icon={PlayIcon} size="sm" />}
                isDisabled={previewState === 'none'}
                onClick={() => {
                  setPop(null);
                  play(popWord.start);
                }}
              />
              <form
                onSubmit={e => {
                  e.preventDefault();
                  fixWord(pop!, fix.trim());
                }}>
                <HStack gap={2} vAlign="end">
                  <StackItem size="fill">
                    <TextInput
                      label="Richtige Schreibweise"
                      size="sm"
                      value={fix}
                      onChange={setFix}
                      placeholder="leer = aus Untertiteln entfernen"
                      isDisabled={isBusy}
                    />
                  </StackItem>
                  <Button label="Korrigieren" size="sm" variant="primary" type="submit" isDisabled={isBusy} />
                </HStack>
              </form>
              {popWord.orig && (
                <Button
                  label="Original wiederherstellen"
                  size="sm"
                  variant="ghost"
                  icon={<Icon icon={ArrowUturnLeftIcon} size="sm" />}
                  isDisabled={isBusy}
                  onClick={() => fixWord(pop!, popWord.orig!)}
                />
              )}
            </VStack>
          ) : (
            <Text>–</Text>
          )
        }
      />
    </Card>
  );
}

/** A word with what goes before it: a pause marker or a sentence start. */
function WordPiece({gap, sentence, children}: {gap: number; sentence: boolean; children: ReactNode}) {
  return (
    <>
      {gap > 0 && (
        <Text type="supporting" color="secondary" aria-hidden="true">
          {` · ${gap} s Pause · `}
        </Text>
      )}
      {sentence && <Text aria-hidden="true">{' │ '}</Text>}
      {children}{' '}
    </>
  );
}
