// Einstellungen: AI for the selection, transcription, general values, what this computer can do.
// Frame from the Astryx template "settings" (header, section nav at the start, sections as label | fields grid).
import {useCallback, useEffect, useRef, useState, type ReactNode} from 'react';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Divider} from '@astryxdesign/core/Divider';
import {Grid} from '@astryxdesign/core/Grid';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutHeader, LayoutPanel} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {List, ListItem} from '@astryxdesign/core/List';
import {MetadataList, MetadataListItem} from '@astryxdesign/core/MetadataList';
import {RadioList, RadioListItem} from '@astryxdesign/core/RadioList';
import {Selector} from '@astryxdesign/core/Selector';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Timer} from '@astryxdesign/core/Timer';
import {useToast} from '@astryxdesign/core/Toast';
import {
  ArrowPathIcon,
  ArrowTopRightOnSquareIcon,
  CheckIcon,
  KeyIcon,
  PlayIcon,
} from '@heroicons/react/24/outline';
import {api, ApiError, enc, errorText, type Provider, type SettingsData} from '../lib/api';
import {fmtSec} from '../lib/format';
import {
  ENCODER_DE,
  llmSummary,
  needsKey,
  needsServer,
  PROFILE_DE,
  PROVIDER_DE,
  provDesc,
  provName,
  STD_PROVIDER,
  WHISPER_DE,
} from '../lib/providers';
import {useDocumentTitle} from '../lib/router';

type Llm = {provider: string; model: string; base_url: string};
type ModelList = {state: 'loading' | 'ok' | 'err'; list: string[]; msg?: string};
type TestResult = {ok: boolean; message?: string; seconds?: number; llm?: string; key: string};

const SECTIONS: [string, string][] = [
  ['ki', 'KI für die Auswahl'],
  ['whisper', 'Transkription'],
  ['general', 'Allgemein'],
  ['computer', 'Computer'],
];

const OTHER_MODEL = '__other';

function SectionHead({title, text}: {title: string; text: string}) {
  return (
    <VStack gap={1}>
      <Heading level={3} accessibilityLevel={2}>
        {title}
      </Heading>
      <Text type="supporting" color="secondary">
        {text}
      </Text>
    </VStack>
  );
}

function badgesFor(p: {name: string; local?: boolean; key_env: string | null; key_set: boolean | null}): ReactNode {
  const out: ReactNode[] = [];
  const local = p.local ?? p.name === 'local';
  if (!p.name || local) out.push(<Badge key="where" variant="success" label="lokal · gratis" />);
  else if (p.name === 'custom') out.push(<Badge key="where" variant="neutral" label="eigener Server" />);
  else out.push(<Badge key="where" variant="info" label="Cloud · Schlüssel nötig" />);
  if (p.key_env && !local) {
    if (p.key_set) out.push(<Badge key="key" variant="success" label="Schlüssel ✓" />);
    else if (p.name !== 'custom') out.push(<Badge key="key" variant="warning" label="Schlüssel fehlt" />);
  }
  return (
    <HStack gap={1} wrap="wrap">
      {out}
    </HStack>
  );
}

/** Key field (LLM and Whisper share it; one key name can serve both, e.g. GROQ_API_KEY). Never shows a stored key. */
function KeyField({
  entry,
  isOptional,
  onSaved,
}: {
  entry: {key_env: string | null; key_set: boolean | null; key_url?: string | null};
  isOptional?: boolean;
  onSaved: (name: string, set: boolean) => void;
}) {
  const showToast = useToast();
  const name = entry.key_env || '';
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [askRemove, setAskRemove] = useState(false);

  const save = async (v: string) => {
    setBusy(true);
    try {
      const r = await api<{name: string; key_set: boolean}>('POST', '/api/settings/key', {name, value: v});
      onSaved(name, !!r.key_set);
      setValue('');
      showToast({body: v ? 'Schlüssel gespeichert.' : 'Schlüssel entfernt.'});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
    setBusy(false);
  };

  return (
    <VStack gap={2}>
      <form
        onSubmit={e => {
          e.preventDefault();
          if (value.trim()) save(value.trim());
        }}>
        <HStack gap={2} vAlign="end" wrap="wrap">
          <StackItem size="fill">
            <TextInput
              type="password"
              label={isOptional ? 'API-Schlüssel (nur falls dein Server einen braucht)' : `API-Schlüssel (${name})`}
              value={value}
              onChange={setValue}
              autoComplete="new-password"
              placeholder={entry.key_set ? 'Neuen Schlüssel einfügen (ersetzt den alten)' : 'Schlüssel hier einfügen'}
            />
          </StackItem>
          <Button
            type="submit"
            label="Schlüssel speichern"
            icon={<Icon icon={KeyIcon} size="sm" />}
            isLoading={busy}
            isDisabled={!value.trim()}
          />
        </HStack>
      </form>
      <HStack gap={3} vAlign="center" wrap="wrap">
        <HStack gap={1} vAlign="center">
          <StatusDot
            variant={entry.key_set ? 'success' : isOptional ? 'neutral' : 'warning'}
            label={entry.key_set ? 'gespeichert' : 'fehlt'}
          />
          <Text type="supporting">{`Schlüssel: ${entry.key_set ? 'gespeichert' : isOptional ? 'kein Schlüssel' : 'fehlt noch'}`}</Text>
        </HStack>
        {entry.key_url && (
          <Link href={entry.key_url} target="_blank" rel="noopener noreferrer">
            <HStack gap={1} vAlign="center">
              <Text type="supporting">Schlüssel holen</Text>
              <Icon icon={ArrowTopRightOnSquareIcon} size="sm" />
            </HStack>
          </Link>
        )}
        {entry.key_set && <Button label="Entfernen" size="sm" variant="ghost" onClick={() => setAskRemove(true)} />}
      </HStack>
      <Text type="supporting" color="secondary">
        Der Schlüssel kommt in die Datei .env und wird nie wieder angezeigt.
      </Text>
      <AlertDialog
        isOpen={askRemove}
        onOpenChange={setAskRemove}
        title="Schlüssel entfernen?"
        description={`${name} wird aus der Datei .env entfernt.`}
        actionLabel="Entfernen"
        cancelLabel="Behalten"
        onAction={() => {
          setAskRemove(false);
          save('');
        }}
      />
    </VStack>
  );
}

export function SettingsPage() {
  const showToast = useToast();
  const isNarrow = useMediaQuery('(max-width: 768px)');
  useDocumentTitle('Einstellungen – ClipForge');
  const [data, setData] = useState<SettingsData | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [section, setSection] = useState('ki');

  const [llm, setLlm] = useState<Llm>({provider: '', model: '', base_url: ''});
  const [models, setModels] = useState<Record<string, ModelList>>({});
  const [modelText, setModelText] = useState(false);
  const [testing, setTesting] = useState<number | null>(null);
  const [test, setTest] = useState<TestResult | null>(null);
  const [busyLlm, setBusyLlm] = useState(false);

  const [tr, setTr] = useState('local');
  const [busyTr, setBusyTr] = useState(false);

  const [profile, setProfile] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [genErr, setGenErr] = useState<string | null>(null);
  const [busyGen, setBusyGen] = useState(false);

  const fromData = (d: SettingsData, drafts = false) => {
    setData(d);
    if (!drafts) {
      setLlm({provider: d.llm.provider || '', model: d.llm.model || '', base_url: d.llm.base_url || ''});
      setTr(d.transcribe.provider || 'local');
      setProfile(d.profile || '');
      setDataDir(d.data_dir || '');
    }
  };

  const load = useCallback(async () => {
    setLoadErr(null);
    try {
      fromData(await api<SettingsData>('GET', '/api/settings'));
    } catch (e) {
      setLoadErr(errorText(e));
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const prov = (name: string): Provider | null => (name ? data?.providers.find(p => p.name === name) || null : STD_PROVIDER);
  const p = prov(llm.provider) || STD_PROVIDER;
  const effBase = needsServer(p) ? llm.base_url || p.base_url || '' : '';
  const modelsKey = `${llm.provider}|${effBase}`;
  const llmKey = JSON.stringify([llm.provider, llm.model, effBase]);
  const saved = data?.llm;
  const llmDirty =
    !!saved &&
    (llm.provider !== (saved.provider || '') ||
      (!!llm.provider && llm.model !== (saved.model || '')) ||
      (needsServer(p) && llm.base_url !== (saved.base_url || '')));

  const loadModels = useCallback(
    async (quiet = false) => {
      const key = modelsKey;
      setModels(m => ({...m, [key]: {state: 'loading', list: []}}));
      try {
        const r = await api<{models: string[]}>(
          'GET',
          `/api/settings/models?provider=${enc(llm.provider)}&base_url=${enc(effBase)}`,
        );
        const list = [...new Set(r.models || [])];
        setModels(m => ({...m, [key]: {state: 'ok', list}}));
        if (!quiet && !list.length) showToast({type: 'error', body: 'Keine Modelle gefunden. Du kannst den Namen selbst eintippen.'});
      } catch (e) {
        const status = e instanceof ApiError ? e.status : 0;
        setModels(m => ({
          ...m,
          [key]: {state: 'err', list: [], msg: status === 424 || status === 422 ? errorText(e) : `Liste nicht erreichbar: ${errorText(e)}`},
        }));
      }
    },
    [modelsKey, llm.provider, effBase, showToast],
  );

  // Free list for local providers and for cloud ones with a key (no cost).
  const autoKey = useRef('');
  useEffect(() => {
    if (!data || !llm.provider || models[modelsKey] || autoKey.current === modelsKey) return;
    const pr = prov(llm.provider);
    if (!pr) return;
    if ((pr.local || pr.key_set) && (!needsServer(pr) || effBase)) {
      autoKey.current = modelsKey;
      loadModels(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, llm.provider, modelsKey]);

  const pickLlm = (name: string) => {
    const np = prov(name);
    const same = (saved?.provider || '') === name;
    setLlm({
      provider: name,
      model: name ? (same && saved?.model) || np?.model || '' : '',
      base_url: name ? (same && saved?.base_url) || np?.base_url || '' : '',
    });
    setModelText(false);
    setTest(null);
  };

  const markKey = (name: string, set: boolean) => {
    setData(d =>
      d
        ? {
            ...d,
            providers: d.providers.map(x => (x.key_env === name ? {...x, key_set: set} : x)),
            whisper: d.whisper.map(x => (x.key_env === name ? {...x, key_set: set} : x)),
          }
        : d,
    );
    // The list of a provider depends on its key: load again.
    setModels(m => Object.fromEntries(Object.entries(m).filter(([k]) => prov(k.split('|')[0])?.key_env !== name)));
    autoKey.current = '';
  };

  const llmProblem = (): string | null => {
    if (!llm.provider) return null;
    if (needsServer(p) && !effBase) return 'Bitte die Server-Adresse eintragen.';
    if (needsServer(p) && !/^https?:\/\/\S+$/.test(effBase)) return 'Die Server-Adresse muss mit http:// oder https:// beginnen.';
    if (!llm.model) return 'Bitte ein Modell wählen oder eintippen.';
    return null;
  };

  const llmBody = () => {
    if (!llm.provider) return {};
    const out: Record<string, string> = {provider: llm.provider, model: llm.model};
    if (needsServer(p)) out.base_url = llm.base_url;
    return out;
  };

  const testLlm = async () => {
    const bad = llmProblem();
    if (bad) {
      showToast({type: 'error', body: bad});
      return;
    }
    const key = llmKey;
    setTesting(Date.now());
    setTest(null);
    try {
      // "Standard" is Ollama; {} would test the saved choice instead.
      const r = await api<Omit<TestResult, 'key'>>('POST', '/api/settings/test', {llm: llm.provider ? llmBody() : {provider: 'ollama'}});
      setTest({...r, key});
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      setTest({ok: false, key, message: status === 409 ? 'Gerade läuft eine Aufgabe. Teste nochmals, sobald sie fertig ist.' : errorText(e)});
    }
    setTesting(null);
  };

  const saveLlm = async () => {
    const bad = llmProblem();
    if (bad) {
      showToast({type: 'error', body: bad});
      return;
    }
    setBusyLlm(true);
    try {
      const r = await api<SettingsData>('POST', '/api/settings', {llm: llmBody()});
      fromData(r, true);
      showToast({body: `Gespeichert. Neue Videos nutzen jetzt ${llmSummary(r).name}.`});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
    setBusyLlm(false);
  };

  const saveTr = async () => {
    setBusyTr(true);
    try {
      const r = await api<SettingsData>('POST', '/api/settings', {transcribe: {provider: tr}});
      fromData(r, true);
      showToast({body: tr === 'local' ? 'Gespeichert. Die Transkription läuft lokal.' : 'Gespeichert. Neue Videos nutzen die Cloud-Transkription.'});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
    setBusyTr(false);
  };

  const saveGen = async () => {
    setBusyGen(true);
    setGenErr(null);
    try {
      const r = await api<SettingsData>('POST', '/api/settings', {profile, data_dir: dataDir.trim()});
      fromData(r, true);
      setDataDir(r.data_dir || '');
      showToast({body: r.restart_needed ? 'Gespeichert. Der neue Datenordner gilt nach einem Neustart.' : 'Gespeichert.'});
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) setGenErr(e.message);
      else showToast({type: 'error', body: errorText(e)});
    }
    setBusyGen(false);
  };

  const goSection = (id: string) => {
    setSection(id);
    document.getElementById(`set-${id}`)?.scrollIntoView({behavior: 'smooth', block: 'start'});
  };

  // ---------------------------------------------------------------- parts
  const modelField = () => {
    const m = models[modelsKey];
    const list = m?.state === 'ok' ? m.list : [];
    const loading = m?.state === 'loading';
    const useList = list.length > 0 && !modelText;
    let hint = p.model ? `Vorschlag: ${p.model}. «Modelle laden» zeigt, was es gibt.` : '«Modelle laden» zeigt, was es gibt, oder Namen eintippen.';
    if (loading) hint = 'Liste wird geladen …';
    else if (m?.state === 'ok') hint = list.length ? `${list.length} ${list.length === 1 ? 'Modell' : 'Modelle'} gefunden.` : 'Keine Modelle gefunden.';
    const opts = [...list];
    if (llm.model && !opts.includes(llm.model)) opts.unshift(llm.model);
    return (
      <VStack gap={2}>
        <HStack gap={2} vAlign="end" wrap="wrap">
          <StackItem size="fill">
            {useList ? (
              <Selector
                label="Modell"
                description={hint}
                value={llm.model || undefined}
                placeholder="Bitte wählen …"
                hasSearch={opts.length > 8}
                options={[
                  ...opts.map(x => ({value: x, label: x === p.model ? `${x} (Vorschlag)` : x})),
                  {value: OTHER_MODEL, label: 'Anderes Modell eintippen …'},
                ]}
                onChange={v => {
                  if (v === OTHER_MODEL) setModelText(true);
                  else setLlm(l => ({...l, model: v || ''}));
                }}
              />
            ) : (
              <TextInput
                label="Modell"
                description={hint}
                value={llm.model}
                onChange={v => setLlm(l => ({...l, model: v.trim()}))}
                placeholder={p.model || 'Modellname, z. B. aus der Liste des Anbieters'}
                autoComplete="off"
              />
            )}
          </StackItem>
          <Button
            label={m?.state === 'ok' ? 'Neu laden' : 'Modelle laden'}
            icon={<Icon icon={ArrowPathIcon} size="sm" />}
            isLoading={loading}
            onClick={() => loadModels()}
          />
        </HStack>
        {m?.state === 'err' && (
          <Banner status="warning" title="Liste nicht erreichbar. Du kannst den Namen auch selbst eintippen." description={m.msg} />
        )}
        {!useList && list.length > 0 && (
          <HStack>
            <Button label="Aus der Liste wählen" size="sm" variant="ghost" onClick={() => setModelText(false)} />
          </HStack>
        )}
      </VStack>
    );
  };

  const llmSection = (d: SettingsData) => {
    const locals = [STD_PROVIDER, ...d.providers.filter(x => x.local)];
    const clouds = d.providers.filter(x => !x.local);
    const now = llmSummary(d);
    const item = (x: Provider) => (
      <RadioListItem
        key={x.name || 'std'}
        value={x.name || 'std'}
        align="first-line"
        label={
          <HStack gap={2} vAlign="center" wrap="wrap">
            <Text weight="medium">{x.name ? provName(x) : 'Standard (Ollama)'}</Text>
            {(saved?.provider || '') === x.name && <Badge variant="neutral" label="aktiv" />}
          </HStack>
        }
        description={
          <VStack gap={1}>
            <Text type="supporting" color="secondary">
              {x.name ? provDesc(x) : PROVIDER_DE[''][1]}
            </Text>
            {badgesFor(x)}
          </VStack>
        }
      />
    );
    const testCost =
      p.local || !p.name
        ? 'Ein kurzer Test. Ein lokales Modell lädt zuerst, das kann eine Minute dauern.'
        : 'Ein kurzer Test-Aufruf. Bei bezahlten Anbietern kostet er einen Bruchteil eines Rappens.';
    const shownTest = test && test.key === llmKey ? test : null;
    return (
      <Grid columns={{minWidth: 320, max: 3}} gap={10}>
        <VStack gap={3} id="set-ki">
          <SectionHead title="KI für die Auswahl" text="Sie liest das Transkript, wählt die besten Momente und schreibt Titel." />
          <Text type="supporting">
            {`Jetzt gespeichert: ${now.name} (${now.where})${now.model ? ` · ${now.model}` : ''}`}
          </Text>
        </VStack>
        <VStack gap={6}>
          <RadioList label="Auf diesem Computer" value={llm.provider || 'std'} onChange={v => pickLlm(v === 'std' ? '' : v)}>
            {locals.map(item)}
          </RadioList>
          <RadioList label="In der Cloud" value={llm.provider || 'std'} onChange={v => pickLlm(v === 'std' ? '' : v)}>
            {clouds.map(item)}
          </RadioList>
        </VStack>
        <VStack gap={4}>
          <Heading level={4} accessibilityLevel={3}>
            {p.name ? provName(p) : 'Standard'}
          </Heading>
          {!p.name ? (
            <Text type="supporting" color="secondary">
              Nutzt Ollama auf diesem Computer mit dem Modell aus config/profiles.toml. Gratis, nichts verlässt den Computer.
            </Text>
          ) : (
            <>
              {needsKey(p) && <KeyField entry={p} isOptional={p.name === 'custom'} onSaved={markKey} />}
              {needsServer(p) && (
                <TextInput
                  type="url"
                  label="Server-Adresse"
                  description={p.local ? 'Wo der Server läuft. Meist passt der Vorschlag.' : 'Adresse mit http:// oder https://, meistens mit /v1 am Ende.'}
                  value={llm.base_url}
                  onChange={v => setLlm(l => ({...l, base_url: v.trim()}))}
                  placeholder={p.base_url || 'http://127.0.0.1:8080/v1'}
                  autoComplete="off"
                />
              )}
              {modelField()}
            </>
          )}
          <HStack gap={2} vAlign="center" wrap="wrap">
            <Button
              label={testing ? 'Teste …' : 'Verbindung testen'}
              icon={<Icon icon={PlayIcon} size="sm" />}
              isLoading={!!testing}
              onClick={testLlm}
            />
            <StackItem size="fill">
              <HStack hAlign="end" gap={2} vAlign="center">
                {llmDirty && <Badge variant="warning" label="Nicht gespeichert" />}
                <Button
                  label="Speichern"
                  variant="primary"
                  icon={<Icon icon={CheckIcon} size="sm" />}
                  isLoading={busyLlm}
                  isDisabled={!llmDirty}
                  onClick={saveLlm}
                />
              </HStack>
            </StackItem>
          </HStack>
          <Text type="supporting" color="secondary">
            {testCost}
          </Text>
          <VStack aria-live="polite">
            {testing ? (
              <HStack gap={2} vAlign="center">
                <Spinner size="sm" />
                <Text type="supporting">Warte auf Antwort …</Text>
                <Text type="supporting" hasTabularNumbers>
                  <Timer startTime={testing} />
                </Text>
              </HStack>
            ) : shownTest ? (
              <Banner
                status={shownTest.ok ? 'success' : 'error'}
                title={
                  shownTest.ok
                    ? `Verbindung OK${shownTest.seconds !== undefined ? ` · ${fmtSec(shownTest.seconds)}` : ''}${shownTest.llm ? ` · ${shownTest.llm}` : ''}`
                    : 'Test fehlgeschlagen'
                }
                description={!shownTest.ok || (shownTest.message && shownTest.message !== 'OK') ? shownTest.message : undefined}
              />
            ) : null}
          </VStack>
        </VStack>
      </Grid>
    );
  };

  const whisperSection = (d: SettingsData) => {
    const cur = d.whisper.find(w => w.name === tr) || d.whisper[0];
    const dirty = tr !== (d.transcribe.provider || 'local');
    return (
      <Grid columns={{minWidth: 320, max: 3}} gap={10}>
        <VStack id="set-whisper">
          <SectionHead title="Transkription (Whisper)" text="Macht aus dem Ton Text mit genauen Wortzeiten." />
        </VStack>
        <VStack gap={3}>
          <RadioList label="Art der Transkription" isLabelHidden value={tr} onChange={setTr}>
            {d.whisper.map(w => (
              <RadioListItem
                key={w.name}
                value={w.name}
                align="first-line"
                label={
                  <HStack gap={2} vAlign="center" wrap="wrap">
                    <Text weight="medium">{(WHISPER_DE[w.name] || [w.label])[0]}</Text>
                    {d.transcribe.provider === w.name && <Badge variant="neutral" label="aktiv" />}
                  </HStack>
                }
                description={
                  <VStack gap={1}>
                    <Text type="supporting" color="secondary">
                      {(WHISPER_DE[w.name] || ['', ''])[1]}
                    </Text>
                    {badgesFor({...w, local: w.name === 'local'})}
                  </VStack>
                }
              />
            ))}
          </RadioList>
          <Text type="supporting" color="secondary">
            Cloud ist schneller auf schwachen Computern, dafür wird der Ton hochgeladen. Klappt die Cloud nicht, macht es die lokale Transkription.
          </Text>
        </VStack>
        <VStack gap={4}>
          {cur?.key_env ? (
            <>
              <KeyField entry={cur} onSaved={markKey} />
              {!cur.key_set && <Banner status="warning" title="Ohne Schlüssel nimmt ClipForge die lokale Transkription." />}
            </>
          ) : (
            <Text type="supporting" color="secondary">
              Lokal braucht keinen Schlüssel.
            </Text>
          )}
          <HStack hAlign="end" gap={2} vAlign="center">
            {dirty && <Badge variant="warning" label="Nicht gespeichert" />}
            <Button
              label="Speichern"
              variant="primary"
              icon={<Icon icon={CheckIcon} size="sm" />}
              isLoading={busyTr}
              isDisabled={!dirty}
              onClick={saveTr}
            />
          </HStack>
        </VStack>
      </Grid>
    );
  };

  const generalSection = (d: SettingsData) => {
    const dirty = profile !== (d.profile || '') || dataDir.trim() !== (d.data_dir || '');
    return (
      <Grid columns={{minWidth: 320, max: 3}} gap={10}>
        <VStack id="set-general">
          <SectionHead title="Allgemein" text="Grundwerte für neue Videos." />
        </VStack>
        <VStack gap={4}>
          <Selector
            label="Standard-Profil"
            description="Schnell = kürzere Wartezeit, Beste Qualität = genauer, dauert länger."
            value={profile || 'std'}
            options={PROFILE_DE.map(([v, t]) => ({value: v || 'std', label: t}))}
            onChange={v => setProfile(!v || v === 'std' ? '' : v)}
          />
          <form
            onSubmit={e => {
              e.preventDefault();
              if (dirty) saveGen();
            }}>
            <TextInput
              label="Datenordner"
              description={`Jetzt in Gebrauch: ${d.data_dir_running}`}
              value={dataDir}
              onChange={v => {
                setDataDir(v);
                setGenErr(null);
              }}
              placeholder="Leer = Standard (Ordner data im Projekt)"
              autoComplete="off"
              status={genErr ? {type: 'error', message: genErr} : undefined}
            />
          </form>
          {d.restart_needed && <Banner status="warning" title="Neuer Datenordner gilt nach einem Neustart von «clipforge ui»." />}
        </VStack>
        <VStack gap={4}>
          <HStack hAlign="end" gap={2} vAlign="center">
            {dirty && <Badge variant="warning" label="Nicht gespeichert" />}
            <Button
              label="Speichern"
              variant="primary"
              icon={<Icon icon={CheckIcon} size="sm" />}
              isLoading={busyGen}
              isDisabled={!dirty}
              onClick={saveGen}
            />
          </HStack>
        </VStack>
      </Grid>
    );
  };

  const computerSection = (d: SettingsData) => {
    const hw = d.hardware || {};
    const encs = (hw.encoders || []).map(e => ENCODER_DE[e] || e);
    // FFmpeg lists what it was built with; keep only what this computer can likely use.
    const fast = (hw.encoders || []).filter(e => e !== 'libx264' && !/_amf$/.test(e) && (hw.nvidia || !/_nvenc$/.test(e)));
    const ov = (hw.openvino || []).map(x => ({CPU: 'CPU', GPU: 'Grafik (GPU)', NPU: 'NPU'})[x.split('.')[0]] || x);
    const fact = (label: string, value: string, state?: 'ok' | 'warn' | 'bad') => (
      <MetadataListItem key={label} label={label}>
        <HStack gap={2} vAlign="center">
          {state && <StatusDot variant={state === 'ok' ? 'success' : state === 'warn' ? 'warning' : 'error'} label={state} />}
          <Text>{value}</Text>
        </HStack>
      </MetadataListItem>
    );
    const tips = d.advice || [];
    return (
      <Grid columns={{minWidth: 320, max: 3}} gap={10}>
        <VStack id="set-computer">
          <SectionHead title="Computer" text="Was ClipForge auf diesem Computer gefunden hat." />
        </VStack>
        <MetadataList label={{position: 'start', width: 180}}>
          {fact('Prozessor', `${hw.cpu_cores ?? '?'} Kerne`)}
          {fact(
            'Arbeitsspeicher',
            `${(hw.ram_gb ?? 0).toLocaleString('de-CH', {maximumFractionDigits: 1})} GB`,
            (hw.ram_gb ?? 0) < 24 ? 'warn' : undefined,
          )}
          {fact('FFmpeg', hw.ffmpeg ? 'bereit' : 'fehlt', hw.ffmpeg ? 'ok' : 'bad')}
          {fact(
            'Video-Beschleunigung',
            fast.length ? fast.map(e => ENCODER_DE[e] || e).join(', ') : encs.length ? 'nur CPU' : 'keine',
            fast.length ? 'ok' : undefined,
          )}
          {fact('Whisper-Beschleuniger', ov.length ? ov.join(' · ') : 'keine', ov.some(x => x !== 'CPU') ? 'ok' : undefined)}
          {fact('NVIDIA', hw.nvidia ? 'gefunden' : 'keine')}
          {hw.fonts_extra !== undefined &&
            fact('Schriften', hw.fonts_extra ? `${hw.fonts_extra} Schriftsysteme` : 'nur Grundschrift', hw.fonts_extra ? 'ok' : undefined)}
        </MetadataList>
        <VStack gap={2}>
          {tips.length ? (
            tips.map(t => <Banner key={t} status="warning" title={t} />)
          ) : (
            <Banner status="success" title="Alles bereit. Keine Tipps für diesen Computer." />
          )}
        </VStack>
      </Grid>
    );
  };

  // ---------------------------------------------------------------- page
  let body: ReactNode;
  if (loadErr) {
    body = (
      <Banner
        status="error"
        title="Die Einstellungen konnten nicht geladen werden."
        description={loadErr}
        endContent={<Button label="Nochmals versuchen" size="sm" onClick={load} />}
      />
    );
  } else if (!data) {
    body = (
      <VStack gap={6}>
        {[0, 1, 2].map(i => (
          <Grid key={i} columns={{minWidth: 320, max: 3}} gap={10}>
            <Skeleton height="3rem" />
            <Skeleton height="12rem" />
            <Skeleton height="6rem" />
          </Grid>
        ))}
      </VStack>
    );
  } else {
    body = (
      <VStack gap={8}>
        {llmSection(data)}
        <Divider />
        {whisperSection(data)}
        <Divider />
        {generalSection(data)}
        <Divider />
        {computerSection(data)}
        <Divider />
        <VStack gap={2}>
          <Text type="supporting" color="secondary">
            Bereits fertige Videos behalten die KI, mit der sie gemacht wurden. Neue Einstellungen gelten für neue Aufgaben.
          </Text>
          <Text type="supporting" color="secondary">
            {`Einstellungen liegen in ${data.local_file}${data.local_exists ? '' : ' (noch nicht angelegt)'}. Schlüssel liegen in der Datei .env und werden nie wieder angezeigt.`}
          </Text>
        </VStack>
      </VStack>
    );
  }

  return (
    <Layout
      height="fill"
      contentWidth={1440}
      header={
        <LayoutHeader hasDivider>
          <VStack gap={1}>
            <Heading level={1}>Einstellungen</Heading>
            <Text color="secondary">Welche KI die Clips auswählt, wie der Ton zu Text wird und wo ClipForge arbeitet.</Text>
          </VStack>
        </LayoutHeader>
      }
      start={
        isNarrow ? undefined : (
          <LayoutPanel hasDivider={false} width={260} padding={2}>
            <List density="balanced">
              {SECTIONS.map(([id, label]) => (
                <ListItem key={id} label={label} isSelected={id === section} onClick={() => goSection(id)} />
              ))}
            </List>
          </LayoutPanel>
        )
      }
      content={
        <LayoutContent role="main" padding={4}>
          <VStack gap={4}>
            {isNarrow && (
              <VStack hAlign="center">
                <TabList value={section} onChange={goSection}>
                  {SECTIONS.map(([id, label]) => (
                    <Tab key={id} value={id} label={label} />
                  ))}
                </TabList>
              </VStack>
            )}
            {body}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
