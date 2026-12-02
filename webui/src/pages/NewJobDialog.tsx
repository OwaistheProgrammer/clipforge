// "Neues Video": one or several links / file paths plus the run options (POST /api/jobs).
// Frame from the Astryx block "DialogFormDialog".
import {useEffect, useRef, useState, type KeyboardEvent} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {CheckboxList, CheckboxListItem} from '@astryxdesign/core/CheckboxList';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Grid} from '@astryxdesign/core/Grid';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {Selector} from '@astryxdesign/core/Selector';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Switch} from '@astryxdesign/core/Switch';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {TextArea} from '@astryxdesign/core/TextArea';
import {useToast} from '@astryxdesign/core/Toast';
import {InformationCircleIcon, SparklesIcon} from '@heroicons/react/24/outline';
import {api, errorText, type Options} from '../lib/api';
import {CONTENT_LABEL, fmtFormat, fmtMaxLen, FORMAT_LABEL, LAYOUT_LABEL, parseSources, STYLE_LABEL} from '../lib/format';
import {useQueue} from '../lib/queue';
import {hrefQueue, navigate} from '../lib/router';
type Section = 'basics' | 'look' | 'extras';
export type Mode = 'moments' | 'parts';
const DEPTH_LABEL: Record<string, string> = {
  off: 'Aus',
  blur: 'Hintergrund weich',
  title: 'Titel hinter Person',
  both: 'Beides',
};
const PROFILE_LABEL: Record<string, string> = {'': 'Standard', fast: 'Schnell', balanced: 'Ausgewogen', quality: 'Qualität'};
const VARIANT_LABEL: Record<string, string> = {'': 'Standard', short: 'Kurz', medium: 'Mittel', long: 'Lang'};
const HOOK_STYLE_LABEL: Record<string, string> = {box: 'Box', card: 'Karte', impact: 'Impact'};

const FALLBACK: Options = {
  platforms: [],
  styles: ['default'],
  formats: ['9x16'],
  layouts: ['auto'],
  min_s: 20,
  max_s: 60,
  defaults: {style: 'default', formats: ['9x16'], captions: true, hook: true, layout: 'auto', platforms: []},
};

let optionsCache: Options | null = null;
export async function loadOptions(): Promise<Options> {
  if (optionsCache) return optionsCache;
  try {
    const o = await api<Options>('GET', '/api/options');
    o.defaults = {...FALLBACK.defaults, ...(o.defaults || {})};
    o.platforms = o.platforms || [];
    optionsCache = o;
  } catch {
    return FALLBACK;
  }
  return optionsCache;
}

export function NewJobDialog({
  isOpen,
  onOpenChange,
  initialSource = '',
  initialMode = 'moments',
}: {
  isOpen: boolean;
  onOpenChange: (o: boolean) => void;
  initialSource?: string;
  initialMode?: Mode;
}) {
  const showToast = useToast();
  const q = useQueue();
  const [o, setO] = useState<Options | null>(optionsCache);
  const [src, setSrc] = useState('');
  const [style, setStyle] = useState('default');
  const [layout, setLayout] = useState('auto');
  const [formats, setFormats] = useState<string[]>(['9x16']);
  const [platforms, setPlatforms] = useState<string[]>([]);
  const [captions, setCaptions] = useState(true);
  const [hook, setHook] = useState(true);
  const [tight, setTight] = useState(false);
  const [hookStyle, setHookStyle] = useState('box');
  const [progress, setProgress] = useState(false);
  const [collection, setCollection] = useState(false);
  const [brandOn, setBrandOn] = useState(false);
  const [brandLogo, setBrandLogo] = useState(true);
  const [brandOutro, setBrandOutro] = useState(true);
  const [capLang, setCapLang] = useState('');
  const [depth, setDepth] = useState('off');
  const [content, setContent] = useState('auto');
  const [profile, setProfile] = useState('');
  const [variant, setVariant] = useState('');
  const [clipsN, setClipsN] = useState('');
  const [lang, setLang] = useState('');
  const [series, setSeries] = useState(false);
  const [mode, setMode] = useState<Mode>(initialMode);
  const [partLen, setPartLen] = useState('60');
  const [partFrom, setPartFrom] = useState('');
  const [partTo, setPartTo] = useState('');
  const [section, setSection] = useState<Section>('basics');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const filled = useRef(false);

  useEffect(() => {
    if (isOpen && initialSource) setSrc(initialSource);
    if (isOpen) setMode(initialMode);
  }, [isOpen, initialSource, initialMode]);

  useEffect(() => {
    if (!isOpen) return;
    loadOptions().then(opts => {
      if (!filled.current) {
        filled.current = true;
        const d = opts.defaults;
        setStyle(d.style);
        setLayout(d.layout);
        setFormats(d.formats);
        setPlatforms(d.platforms || []);
        setCaptions(d.captions);
        setHook(d.hook);
        setTight(!!d.tight_cut);
        setBrandOn(!!d.brand);
        setCollection(!!d.collection);
        setHookStyle(d.hook_style || 'box');
        setProgress(!!d.progress_bar);
        setDepth(d.depth || 'off');
        setContent('auto');
      }
      setO(opts);
    });
  }, [isOpen]);

  const sources = parseSources(src);
  const n = sources.length;
  const tooMany = n > 50;
  const hasLogo = !!o?.brand?.logo;
  const hasOutro = !!o?.brand?.outro;
  const platformNames = (o?.platforms || []).filter(p => platforms.includes(p.name)).map(p => p.label);
  const clipsNum = Math.max(0, Math.min(50, parseInt(clipsN, 10) || 0));
  const dd = o?.defaults;
  const changed: string[] = [];
  if (platformNames.length) changed.push(platformNames.join(', '));
  else if (formats.join() !== (dd?.formats || ['9x16']).join()) changed.push(formats.map(fmtFormat).join(', '));
  if (style !== (dd?.style || 'default')) changed.push(STYLE_LABEL[style] || style);
  if (layout !== (dd?.layout || 'auto')) changed.push(LAYOUT_LABEL[layout] || layout);
  if (!captions) changed.push('Ohne Untertitel');
  if (!hook) changed.push('Ohne Hook');
  if (hook && hookStyle !== (dd?.hook_style || 'box')) changed.push(`Hook ${HOOK_STYLE_LABEL[hookStyle] || hookStyle}`);
  if (progress !== !!dd?.progress_bar) changed.push(progress ? 'Fortschrittsbalken' : 'Ohne Fortschrittsbalken');
  if (tight !== !!dd?.tight_cut) changed.push(tight ? 'Tight Cut' : 'Ohne Tight Cut');
  if (collection !== !!dd?.collection) changed.push(collection ? 'Best-of' : 'Ohne Best-of');
  if (brandOn !== !!dd?.brand) changed.push(brandOn ? 'Brand' : 'Ohne Brand');
  if (depth !== (dd?.depth || 'off')) changed.push('Tiefen-Look');
  if (content !== 'auto') changed.push(CONTENT_LABEL[content] || content);
  if (capLang.trim()) changed.push(`Übersetzt: ${capLang.trim().toLowerCase()}`);
  if (profile) changed.push(PROFILE_LABEL[profile] || profile);
  if (clipsNum && mode === 'moments') changed.push(clipsNum + ' Clips');
  if (variant && mode === 'moments') changed.push(VARIANT_LABEL[variant] || variant);
  if (lang.trim()) changed.push('Sprache ' + lang.trim().toLowerCase());
  if (series && mode === 'moments') changed.push('Serie');
  if (mode === 'parts') changed.unshift(`Teile à ${partLen} s`);
  const timeOk = (t: string) => !t.trim() || /^\d+(:\d{1,2}){0,2}$/.test(t.trim());
  const partsErr = mode === 'parts' && (!timeOk(partFrom) || !timeOk(partTo)) ? 'Zeit als Sekunden oder m:ss, z. B. 2:30' : null;
  const summary = changed.length ? changed.join(' · ') : 'Standard-Einstellungen';

  const submit = async () => {
    if (partsErr) {
      setErr(partsErr);
      return;
    }
    if (!n) {
      setErr('Bitte zuerst einen Link oder Dateipfad einfügen.');
      return;
    }
    if (tooMany) {
      setErr('Höchstens 50 Videos auf einmal.');
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const busyBefore = q.counts.running + q.counts.waiting > 0;
      const r = await api<{task_id?: string; task_ids?: string[]; already_queued?: string[]}>('POST', '/api/jobs', {
        sources,
        options: {
          style,
          formats: formats.length ? formats : ['9x16'],
          captions,
          hook,
          layout,
          platforms,
          ...(tight !== !!o?.defaults.tight_cut ? {tight_cut: tight} : {}),
          ...(hookStyle !== (o?.defaults.hook_style || 'box') ? {hook_style: hookStyle} : {}),
          ...(progress !== !!o?.defaults.progress_bar ? {progress_bar: progress} : {}),
          ...(collection !== !!o?.defaults.collection ? {collection} : {}),
          ...(brandOn !== !!o?.defaults.brand ? {brand: brandOn} : {}),
          ...(brandOn && hasLogo && !brandLogo ? {brand_logo: false} : {}),
          ...(brandOn && hasOutro && !brandOutro ? {brand_outro: false} : {}),
          ...(depth !== (o?.defaults.depth || 'off') ? {depth} : {}),
          ...(content !== 'auto' ? {content} : {}),
          ...(profile ? {profile} : {}),
          ...(variant && mode === 'moments' ? {variant} : {}),
          ...(clipsNum && mode === 'moments' ? {clips: clipsNum} : {}),
          ...(lang.trim() ? {language: lang.trim().toLowerCase()} : {}),
          ...(series && mode === 'moments' ? {series: true} : {}),
          ...(mode === 'parts'
            ? {
                parts: parseInt(partLen, 10) || 60,
                ...(partFrom.trim() ? {parts_from: partFrom.trim()} : {}),
                ...(partTo.trim() ? {parts_to: partTo.trim()} : {}),
              }
            : {}),
          ...(capLang.trim() ? {caption_lang: capLang.trim().toLowerCase()} : {}),
        },
      });
      const added = (r.task_ids || (r.task_id ? [r.task_id] : [])).length;
      const again = (r.already_queued || []).length;
      let msg: string;
      if (!added) msg = again === 1 ? 'Dieses Video wartet schon in der Warteschlange.' : 'Diese Videos warten schon in der Warteschlange.';
      else if (added === 1 && !again)
        msg = busyBefore
          ? '1 Video eingereiht. Es startet, wenn die Aufgaben davor fertig sind.'
          : 'Gestartet. Das dauert je nach Länge einige Minuten.';
      else msg = `${added} ${added === 1 ? 'Video' : 'Videos'} eingereiht${again ? ` · ${again} ${again === 1 ? 'wartete' : 'warteten'} schon` : ''}.`;
      const dismiss = showToast({
        body: msg,
        endContent: (
          <Button
            label="Ansehen"
            variant="ghost"
            size="sm"
            onClick={() => {
              dismiss();
              navigate(hrefQueue());
            }}
          />
        ),
      });
      setSrc('');
      onOpenChange(false);
      q.kick();
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const onKey = (e: KeyboardEvent<HTMLFormElement>) => {
    // Enter in the text box sends (like the old page); Shift+Enter makes a new line.
    if ((e.target as HTMLElement).tagName === 'TEXTAREA' && e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  const opts = o || FALLBACK;
  const depthReady = !!opts.depth_ready;
  return (
    <Dialog isOpen={isOpen} onOpenChange={onOpenChange} purpose="form" width={640} maxHeight="90dvh">
      <Layout
        header={
          <DialogHeader
            title="Neues Video"
            subtitle={
              mode === 'parts'
                ? 'ClipForge schneidet das Video der Reihe nach in Teile. Läuft schon etwas, kommt das Video in die Warteschlange.'
                : 'ClipForge findet die besten Momente und schneidet sie als Clips. Läuft schon etwas, kommt das Video in die Warteschlange.'
            }
            onOpenChange={onOpenChange}
          />
        }
        content={
          <LayoutContent>
            <VStack gap={5}>
              <form
                onKeyDown={onKey}
                onSubmit={e => {
                  e.preventDefault();
                  submit();
                }}>
              <TextArea
                label="Links oder Dateipfade"
                description="Ein Link oder Pfad pro Zeile (Shift+Enter für eine neue Zeile). YouTube, Twitch, Kick, X, Instagram, TikTok oder eine Datei wie C:\Videos\folge.mp4."
                placeholder="https://www.youtube.com/watch?v=…"
                value={src}
                onChange={v => {
                  setSrc(v);
                  setErr(null);
                }}
                rows={3}
                hasSpellCheck={false}
                hasAutoFocus
                status={
                  err
                    ? {type: 'error', message: err}
                    : tooMany
                      ? {type: 'error', message: 'Höchstens 50 Videos auf einmal.'}
                      : undefined
                }
              />
              </form>
              {n > 1 && !tooMany && (
                <HStack gap={2} vAlign="center">
                  <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
                  <Text type="supporting" color="secondary">
                    {`${n} Videos werden nacheinander verarbeitet.`}
                  </Text>
                </HStack>
              )}
              <SegmentedControl label="Was soll entstehen?" value={mode} onChange={v => setMode(v as Mode)} layout="fill">
                <SegmentedControlItem value="moments" label="Beste Momente" />
                <SegmentedControlItem value="parts" label="Ganzes Video in Teilen" />
              </SegmentedControl>
              <VStack gap={3}>
                <VStack gap={0.5}>
                  <Text weight="semibold">Optionen</Text>
                  <Text type="supporting" color="secondary" maxLines={2}>
                    {summary}
                  </Text>
                </VStack>
                <SegmentedControl label="Bereich" value={section} onChange={v => setSection(v as Section)} layout="fill">
                  <SegmentedControlItem value="basics" label="Grundlagen" />
                  <SegmentedControlItem value="look" label="Aussehen" />
                  <SegmentedControlItem value="extras" label="Extras" />
                </SegmentedControl>
                {section === 'basics' && (
                  <VStack gap={5}>
                    {mode === 'parts' && (
                      <VStack gap={2}>
                        <Grid columns={{minWidth: 160, max: 3}} gap={4}>
                          <Selector
                            label="Länge pro Teil"
                            value={partLen}
                            onChange={v => setPartLen(v || '60')}
                            options={(opts.parts_choices || [30, 60, 90, 180]).map(c => ({value: String(c), label: `${c} s`}))}
                          />
                          <TextInput label="Von" placeholder="Anfang" value={partFrom} onChange={v => setPartFrom(v.slice(0, 8))} />
                          <TextInput label="Bis" placeholder="Ende" value={partTo} onChange={v => setPartTo(v.slice(0, 8))} />
                        </Grid>
                        <Text type="supporting" color="secondary">
                          {'Schneidet das Video der Reihe nach in gleich lange Teile (Teil 1, Teil 2 …), immer am Satzende. Von/Bis als m:ss, leer = ganzes Video.'}
                        </Text>
                      </VStack>
                    )}
                    <Grid columns={{minWidth: 220, max: 2}} gap={4}>
                      <Selector
                        label="Profil"
                        value={profile}
                        onChange={v => setProfile(v || '')}
                        options={Object.entries(PROFILE_LABEL).map(([value, label]) => ({value, label}))}
                      />
                      {mode === 'moments' && (
                        <Selector
                          label="Länge"
                          value={variant}
                          onChange={v => setVariant(v || '')}
                          options={Object.entries(VARIANT_LABEL).map(([value, label]) => ({value, label}))}
                        />
                      )}
                      {mode === 'moments' && (
                        <TextInput
                          label="Anzahl Clips"
                          placeholder="automatisch"
                          value={clipsN}
                          onChange={v => setClipsN(v.replace(/\D/g, '').slice(0, 2))}
                        />
                      )}
                      <TextInput
                        label="Sprache"
                        placeholder="automatisch"
                        value={lang}
                        onChange={v => setLang(v.slice(0, 8))}
                      />
                    </Grid>
                    {opts.platforms.length > 0 && (
                      <CheckboxList
                        label="Plattformen"
                        description="Die Formate ergeben sich aus den gewählten Plattformen. Untertitel und Hook bleiben in deren Safe Zone (weg von Buttons und Beschriftungen)."
                        value={platforms}
                        onChange={setPlatforms}
                        density="compact">
                        <Grid columns={{minWidth: 200, max: 3}} gap={1}>
                          {opts.platforms.map(p => (
                            <CheckboxListItem
                              key={p.name}
                              value={p.name}
                              label={p.label}
                              description={`${fmtFormat(p.format)} · bis ${fmtMaxLen(p.max_s)}`}
                            />
                          ))}
                        </Grid>
                      </CheckboxList>
                    )}
                    <CheckboxList label="Formate" value={formats} onChange={setFormats} density="compact">
                      <Grid columns={{minWidth: 160, max: 4}} gap={1}>
                        {opts.formats.map(f => (
                          <CheckboxListItem key={f} value={f} label={FORMAT_LABEL[f] || fmtFormat(f)} />
                        ))}
                      </Grid>
                    </CheckboxList>
                  </VStack>
                )}
                {section === 'look' && (
                  <VStack gap={5}>
                    <Switch label="Untertitel" description="Wörter im Bild einblenden" value={captions} onChange={setCaptions} />
                    <Grid columns={{minWidth: 220, max: 2}} gap={4}>
                      <Selector
                        label="Stil der Untertitel"
                        value={style}
                        onChange={v => setStyle(v || 'default')}
                        options={opts.styles.map(s => ({value: s, label: STYLE_LABEL[s] || s}))}
                      />
                      <Selector
                        label="Bildaufteilung"
                        value={layout}
                        onChange={v => setLayout(v || 'auto')}
                        options={opts.layouts.map(s => ({value: s, label: LAYOUT_LABEL[s] || s}))}
                      />
                      <Selector
                        label="Inhalt"
                        description="Gameplay: Action und Reaktionen zählen, Facecam oben, Spiel unten"
                        value={content}
                        onChange={v => setContent(v || 'auto')}
                        options={(opts.contents || ['auto', 'talk', 'gameplay']).map(s => ({value: s, label: CONTENT_LABEL[s] || s}))}
                      />
                    </Grid>
                    <Grid columns={{minWidth: 220, max: 2}} gap={4}>
                      <Switch label="Hook-Text oben" value={hook} onChange={setHook} />
                      <Selector
                        label="Hook-Look"
                        value={hookStyle}
                        isDisabled={!hook}
                        onChange={v => setHookStyle(v || 'box')}
                        options={(opts.hook_styles || ['box', 'card', 'impact']).map(s => ({value: s, label: HOOK_STYLE_LABEL[s] || s}))}
                      />
                    </Grid>
                    <Switch
                      label="Fortschrittsbalken"
                      description="Dünner Balken, der sich über den Clip füllt"
                      value={progress}
                      onChange={setProgress}
                    />
                    <TextInput
                      label="Untertitel übersetzen"
                      description="Sprachcode wie en oder fr. Leer lassen für die Originalsprache."
                      placeholder="z. B. en"
                      value={capLang}
                      onChange={v => setCapLang(v.slice(0, 8))}
                    />
                  </VStack>
                )}
                {section === 'extras' && (
                  <VStack gap={5}>
                    <Switch
                      label="Pausen herausschneiden (Tight Cut)"
                      description="Schneidet Pausen ab 0.7 s heraus"
                      value={tight}
                      onChange={setTight}
                    />
                    <Switch
                      label="Best-of-Video"
                      description="Zusätzlich ein Video aus allen Clips mit Kapitelkarten"
                      value={collection}
                      onChange={setCollection}
                    />
                    <Switch
                      label="Logo und Outro (Brand)"
                      description={
                        hasLogo || hasOutro
                          ? 'Setzt dein Logo ins Bild und hängt das Outro an'
                          : 'In config/pipeline.toml unter [brand] Logo/Outro eintragen'
                      }
                      value={brandOn && (hasLogo || hasOutro)}
                      isDisabled={!hasLogo && !hasOutro}
                      onChange={setBrandOn}
                    />
                    {brandOn && (hasLogo || hasOutro) && (
                      <HStack gap={6} wrap="wrap" paddingInlineStart={6}>
                        {hasLogo && <Switch label="Logo" value={brandLogo} onChange={setBrandLogo} />}
                        {hasOutro && <Switch label="Outro" value={brandOutro} onChange={setBrandOutro} />}
                      </HStack>
                    )}
                    {mode === 'moments' && (
                      <Switch
                        label="Serien (Teil 1/3 …)"
                        description="Teilt eine Geschichte in mehrere Teile"
                        value={series}
                        onChange={setSeries}
                      />
                    )}
                    <Selector
                      label="Tiefen-Look"
                      description={depthReady ? 'Person wird vom Hintergrund getrennt.' : 'Modell fehlt – einmal `clipforge models` ausführen'}
                      value={depthReady ? depth : 'off'}
                      isDisabled={!depthReady}
                      onChange={v => setDepth(v || 'off')}
                      options={(opts.depth_modes || ['off', 'blur', 'title', 'both']).map(m => ({value: m, label: DEPTH_LABEL[m] || m}))}
                    />
                  </VStack>
                )}
              </VStack>
            </VStack>
          </LayoutContent>
        }
        footer={
          <LayoutFooter>
            <HStack gap={2} hAlign="end" vAlign="center">
              <StackItem size="fill">
                <Text type="supporting" color="secondary">
                  {n === 0 ? 'Noch nichts eingefügt.' : n === 1 ? '1 Video' : `${n} Videos`}
                </Text>
              </StackItem>
              <Button label="Abbrechen" variant="secondary" onClick={() => onOpenChange(false)} />
              <Button
                label={n > 1 ? `${n} Videos einreihen` : mode === 'parts' ? 'In Teile schneiden' : 'Clips finden'}
                variant="primary"
                icon={<Icon icon={SparklesIcon} />}
                isLoading={busy}
                isDisabled={tooMany}
                onClick={submit}
              />
            </HStack>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}
