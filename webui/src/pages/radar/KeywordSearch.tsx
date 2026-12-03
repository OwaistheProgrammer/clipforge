// Keyword search of the trend radar: videos, Shorts and VODs about a word from many channels, best trend first.
// A saved word is checked with the channels; its hits go into the queue like channel hits.
// Cards like ChannelVideos (thumbnail, title, badges, "Clips finden").
import {useEffect, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {AspectRatio} from '@astryxdesign/core/AspectRatio';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Center} from '@astryxdesign/core/Center';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Grid} from '@astryxdesign/core/Grid';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Link} from '@astryxdesign/core/Link';
import {Section} from '@astryxdesign/core/Section';
import {Selector} from '@astryxdesign/core/Selector';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {
  ArrowPathIcon,
  BookmarkIcon,
  FilmIcon,
  MagnifyingGlassIcon,
  SparklesIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import {
  errorText,
  getSocial,
  queueRadarVideo,
  socialLogin,
  socialLoginCancel,
  socialLogout,
  searchRadar,
  setRadar,
  type RadarKeyword,
  type RadarResult,
  type RadarSearch,
  type RadarType,
  type RadarView,
  type SocialView,
} from '../../lib/api';
import {fmtDuration} from '../../lib/format';
import {useQueue} from '../../lib/queue';

const styles = stylex.create({
  thumb: {width: '100%', height: '100%', objectFit: 'cover', display: 'block'},
  noThumb: {backgroundColor: 'var(--color-background-muted)'},
});

const TYPE_LABEL: Record<RadarType, string> = {video: 'Video', short: 'Short/Clip', vod: 'Live-VOD'};
const PLATFORM_LABEL: Record<string, string> = {youtube: 'YouTube', twitch: 'Twitch', tiktok: 'TikTok', instagram: 'Instagram'};
const PLATFORM_BADGE: Record<string, 'red' | 'purple' | 'neutral' | 'info'> = {youtube: 'red', twitch: 'purple', tiktok: 'neutral', instagram: 'info'};
// length filter: [min_s, max_s] (null = open)
const LENGTHS: Record<string, {label: string; min: number | null; max: number | null}> = {
  all: {label: 'Alle Längen', min: null, max: null},
  short: {label: 'Unter 1 min', min: null, max: 60},
  mid: {label: '1 bis 20 min', min: 60, max: 1200},
  long: {label: 'Über 20 min', min: 1200, max: null},
  clip: {label: 'Ab 4 min (zum Clippen)', min: 240, max: null},
};

const num = (n: number) => Math.round(n).toLocaleString('de-CH');

function ageText(h: number): string {
  if (h < 1) return 'vor weniger als 1 h';
  if (h < 48) return `vor ${Math.round(h)} h`;
  return `vor ${Math.round(h / 24)} Tagen`;
}

function lengthKey(min: number | null, max: number | null): string {
  const hit = Object.entries(LENGTHS).find(([, l]) => l.min === (min || null) && l.max === (max || null));
  return hit ? hit[0] : 'all';
}

function keywordText(k: RadarKeyword): string {
  const t = k.types.length ? k.types.map(x => TYPE_LABEL[x]).join(', ') : 'alle Arten';
  const l = LENGTHS[lengthKey(k.min_s, k.max_s)];
  return lengthKey(k.min_s, k.max_s) === 'all' ? t : `${t} · ${l.label}`;
}

const SORTS: Record<string, string> = {
  trend: 'Trend (beliebt gerade)',
  views: 'Meiste Aufrufe',
  vph: 'Aufrufe pro Stunde',
  likes: 'Meiste Likes',
  comments: 'Meiste Kommentare',
  newest: 'Neueste zuerst',
};
const PERIODS: Record<string, string> = {today: 'Letzte 24 h', week: 'Letzte 7 Tage', month: 'Letzte 30 Tage', year: 'Letztes Jahr'};
const MIN_VIEWS: Record<string, string> = {'0': 'Alle', '1000': 'ab 1000', '10000': 'ab 10 000', '100000': 'ab 100 000', '1000000': 'ab 1 Mio.'};
const ALL_TYPES = ['video', 'short', 'vod'];

interface Filters {
  types: string[];
  length: string;
  sort: string;
  period: string;
  minViews: string;
  platforms: string[]; // empty = all
}
const DEFAULT_FILTERS: Filters = {types: ALL_TYPES, length: 'all', sort: 'trend', period: 'week', minViews: '0', platforms: []};
const STORE = 'clipforge.radar.searchFilters';

function loadFilters(): Filters {
  try {
    const f = {...DEFAULT_FILTERS, ...JSON.parse(window.localStorage.getItem(STORE) || '{}')} as Filters;
    return {
      ...f,
      types: f.types?.length ? f.types : ALL_TYPES,
      sort: f.sort in SORTS ? f.sort : 'trend',
      period: f.period in PERIODS ? f.period : 'week',
      minViews: f.minViews in MIN_VIEWS ? f.minViews : '0',
      length: f.length in LENGTHS ? f.length : 'all',
      platforms: Array.isArray(f.platforms) ? f.platforms : [],
    };
  } catch {
    return DEFAULT_FILTERS;
  }
}

function ResultCard({v, minScore, busy, onClip}: {v: RadarResult; minScore: number; busy: boolean; onClip: () => void}) {
  const meta = [v.channel, `${num(v.views)} Aufrufe`, `${num(v.vph)}/h`];
  if (v.likes != null) meta.push(`${num(v.likes)} Likes`);
  if (v.comments != null) meta.push(`${num(v.comments)} Kommentare`);
  meta.push(ageText(v.age_h));
  if (v.duration) meta.push(fmtDuration(v.duration));
  const queued = v.status === 'queued';
  return (
    <Card padding={0}>
      <AspectRatio ratio={16 / 9}>
        {v.thumb ? (
          <img src={v.thumb} alt="" loading="lazy" {...stylex.props(styles.thumb)} />
        ) : (
          <Center xstyle={styles.noThumb}>
            <Icon icon={FilmIcon} size="lg" color="secondary" />
          </Center>
        )}
      </AspectRatio>
      <Section variant="transparent" padding={3}>
        <VStack gap={2}>
          <VStack gap={0.5}>
            <Link href={v.url} target="_blank" rel="noopener noreferrer">
              <Heading level={4} maxLines={2}>
                {v.title || v.id}
              </Heading>
            </Link>
            <Text type="supporting" color="secondary" maxLines={2}>
              {meta.join(' · ')}
            </Text>
          </VStack>
          <HStack gap={1} wrap="wrap">
            {v.score != null ? (
              <Badge variant={v.score >= minScore ? 'success' : 'neutral'} label={`Trend ${Math.round(v.score)}`} />
            ) : (
              <Badge variant="neutral" label="Trend ?" />
            )}
            <Badge variant={PLATFORM_BADGE[v.platform] || 'neutral'} label={PLATFORM_LABEL[v.platform] || v.platform} />
            <Badge variant="neutral" label={TYPE_LABEL[v.type]} />
            {queued && <Badge variant="success" label="Eingereiht" />}
          </HStack>
          <HStack gap={2}>
            <Button
              label={queued ? 'Nochmal clippen' : 'Clips finden'}
              variant={queued ? 'secondary' : undefined}
              size="sm"
              icon={<Icon icon={SparklesIcon} size="sm" />}
              isLoading={busy}
              onClick={onClip}
            />
          </HStack>
        </VStack>
      </Section>
    </Card>
  );
}

export function KeywordSearch({view, onView}: {view: RadarView; onView: (v: RadarView) => void}) {
  const showToast = useToast();
  const q = useQueue();
  const [input, setInput] = useState('');
  const [f, setF] = useState<Filters>(loadFilters);
  const {types, length} = f;
  const [res, setRes] = useState<RadarSearch | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [busyUrl, setBusyUrl] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [social, setSocial] = useState<SocialView | null>(view.social);
  const [loginBusy, setLoginBusy] = useState('');

  // while the login window is open: look every 3 s whether the login worked
  useEffect(() => {
    if (!social?.login_open) return;
    const t = window.setInterval(async () => {
      try {
        const s = await getSocial();
        setSocial(s);
        if (!s.login_open) {
          const p = s.platforms.find(x => x.key === social.login_open);
          if (p?.logged_in) showToast({body: `Bei ${p.name} eingeloggt. Die Suche nimmt ${p.name} jetzt mit.`});
          else if (p?.error) showToast({type: 'error', body: p.error});
        }
      } catch {
        // next try in 3 s
      }
    }, 3000);
    return () => window.clearInterval(t);
  }, [social?.login_open, showToast]);

  const login = async (key: string) => {
    setLoginBusy(key);
    try {
      setSocial(await socialLogin(key));
      showToast({body: 'Ein Browserfenster geht auf. Logge dich dort ein, danach schliesst es sich von selbst.'});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setLoginBusy('');
    }
  };

  const cancelLogin = async () => {
    try {
      setSocial(await socialLoginCancel());
      showToast({body: 'Login-Fenster geschlossen.'});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const logout = async (key: string) => {
    setLoginBusy(key);
    try {
      setSocial(await socialLogout(key));
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setLoginBusy('');
    }
  };

  const run = async (word: string, fl: Filters = f, fresh = false) => {
    const w = word.trim();
    if (!w || loading) return;
    setLoading(true);
    setError('');
    try {
      const l = LENGTHS[fl.length];
      // all three types = no filter
      setRes(
        await searchRadar({
          q: w,
          types: fl.types.length === 3 ? [] : fl.types,
          min_s: l.min,
          max_s: l.max,
          fresh,
          sort: fl.sort,
          period: fl.period,
          min_views: Number(fl.minViews) || null,
          platforms: fl.platforms,
        }),
      );
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoading(false);
    }
  };

  // a changed filter is remembered (this browser) and, with results on screen, searched again
  const change = (part: Partial<Filters>) => {
    const next = {...f, ...part};
    setF(next);
    try {
      window.localStorage.setItem(STORE, JSON.stringify(next));
    } catch {
      // private mode: not remembered
    }
    if (res) void run(res.q, next);
  };

  const open = (k: RadarKeyword) => {
    const next = {...f, types: k.types.length ? k.types : ALL_TYPES, length: lengthKey(k.min_s, k.max_s)};
    setInput(k.q);
    setF(next);
    void run(k.q, next);
  };

  const save = async () => {
    const w = (res?.q || input).trim();
    if (!w) return;
    setSaving(true);
    try {
      const l = LENGTHS[length];
      onView(await setRadar({add_keywords: [{q: w, types: (types.length === 3 ? [] : types) as RadarType[], min_s: l.min, max_s: l.max}]}));
      if (res) setRes({...res, saved: true});
      showToast({body: `«${w}» gespeichert. Der Radar prüft das Stichwort alle ${view.interval_min} min.`});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setSaving(false);
    }
  };

  const unsave = async (word: string) => {
    try {
      onView(await setRadar({remove_keywords: [word]}));
      if (res && res.q.toLowerCase() === word.toLowerCase()) setRes({...res, saved: false});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const clip = async (v: RadarResult) => {
    setBusyUrl(v.url);
    try {
      await queueRadarVideo(v.url, v);
      showToast({body: `Eingereiht: ${v.title || v.id}`});
      q.kick();
      setRes(r => (r ? {...r, results: r.results.map(x => (x.key === v.key ? {...x, status: 'queued'} : x))} : r));
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setBusyUrl(null);
    }
  };

  const loggedIn = new Set((social?.platforms || []).filter(p => p.logged_in).map(p => p.key));
  const free = (view.search_platforms || []).filter(p => !(social?.platforms || []).some(x => x.key === p && x.search) || loggedIn.has(p));
  const platforms = free.map(p => PLATFORM_LABEL[p] || p).join(', ');
  const errs = Object.entries(res?.errors || {});

  return (
    <VStack gap={3}>
      <Heading level={2}>Stichwort-Suche</Heading>
      <Card padding={4}>
        <VStack gap={4}>
          <HStack gap={2} vAlign="start" wrap="wrap">
            <StackItem size="fill">
              <TextInput
                label="Stichwort"
                isLabelHidden
                value={input}
                onChange={setInput}
                onEnter={() => void run(input)}
                placeholder="z. B. roblox, kinder, minecraft"
                isDisabled={loading}
              />
            </StackItem>
            <Button
              label="Suchen"
              icon={<Icon icon={MagnifyingGlassIcon} />}
              isLoading={loading}
              isDisabled={!input.trim()}
              onClick={() => void run(input)}
            />
          </HStack>
          <HStack gap={4} vAlign="end" wrap="wrap">
            <ToggleButtonGroup
              label="Art"
              type="multiple"
              value={types}
              onChange={v => change({types: v.length ? v : ALL_TYPES})}>
              <ToggleButton label="Videos" value="video" />
              <ToggleButton label="Shorts & Clips" value="short" />
              <ToggleButton label="Live-VODs" value="vod" />
            </ToggleButtonGroup>
            <Selector
              label="Länge"
              value={length}
              onChange={v => change({length: v || 'all'})}
              options={Object.entries(LENGTHS).map(([value, l]) => ({value, label: l.label}))}
            />
            <Selector
              label="Sortieren nach"
              value={f.sort}
              onChange={v => change({sort: v || 'trend'})}
              options={Object.entries(SORTS).map(([value, label]) => ({value, label}))}
            />
            <Selector
              label="Hochgeladen"
              value={f.period}
              onChange={v => change({period: v || 'week'})}
              options={Object.entries(PERIODS).map(([value, label]) => ({value, label}))}
            />
            <Selector
              label="Aufrufe"
              value={f.minViews}
              onChange={v => change({minViews: v || '0'})}
              options={Object.entries(MIN_VIEWS).map(([value, label]) => ({value, label}))}
            />
          </HStack>
          {free.length > 1 && (
            <ToggleButtonGroup
              label="Plattform"
              type="multiple"
              value={f.platforms.length ? f.platforms.filter(p => free.includes(p)) : free}
              onChange={v => change({platforms: v.length === free.length || !v.length ? [] : v})}>
              {free.map(p => (
                <ToggleButton key={p} label={PLATFORM_LABEL[p] || p} value={p} />
              ))}
            </ToggleButtonGroup>
          )}
          <Text type="supporting" color="secondary">
            {`Sucht Videos von vielen Kanälen auf ${platforms || 'YouTube, Twitch'}. Trend = Aufrufe pro Stunde im Vergleich mit den anderen Treffern. Likes und Kommentare kennen nur TikTok und Instagram. Deine Filter bleiben gespeichert.`}
          </Text>
          {social && social.platforms.some(p => p.search) && (
            <HStack gap={3} vAlign="center" wrap="wrap">
              <Text type="supporting" color="secondary">
                Nur mit Login:
              </Text>
              {social.platforms.filter(p => p.search).map(p => (
                <HStack key={p.key} gap={1} vAlign="center">
                  <Badge variant={p.logged_in ? 'success' : 'neutral'} label={p.logged_in ? `${p.name} eingeloggt` : p.name} />
                  {p.logged_in ? (
                    <Button label="Abmelden" size="sm" variant="ghost" isLoading={loginBusy === p.key} onClick={() => void logout(p.key)} />
                  ) : (
                    social.login_open === p.key ? (
                      <Button label="Fenster schliessen" size="sm" variant="secondary" onClick={() => void cancelLogin()} />
                    ) : (
                      <Button
                        label="Einloggen"
                        size="sm"
                        variant="secondary"
                        isLoading={loginBusy === p.key}
                        isDisabled={!!social.login_open}
                        onClick={() => void login(p.key)}
                      />
                    )
                  )}
                </HStack>
              ))}
              {social.login_open && (
                <Text type="supporting" color="secondary">
                  Logge dich im Edge-Fenster ein. Es schliesst sich danach von selbst. Mit X oder «Fenster schliessen» brichst du ab.
                </Text>
              )}
            </HStack>
          )}
          {view.keywords?.length ? (
            <VStack gap={2}>
              <Text weight="medium">Gespeicherte Stichwörter</Text>
              <HStack gap={2} wrap="wrap">
                {view.keywords.map(k => (
                  <HStack key={k.q} gap={0.5} vAlign="center">
                    <Button label={`${k.q} · ${keywordText(k)}`} size="sm" variant="secondary" onClick={() => open(k)} />
                    <IconButton
                      label={`«${k.q}» nicht mehr prüfen`}
                      tooltip="Nicht mehr prüfen"
                      size="sm"
                      variant="ghost"
                      icon={<Icon icon={XMarkIcon} size="sm" />}
                      onClick={() => void unsave(k.q)}
                    />
                    {k.error && (
                      <Text type="supporting" color="secondary">
                        {k.error}
                      </Text>
                    )}
                  </HStack>
                ))}
              </HStack>
            </VStack>
          ) : null}
        </VStack>
      </Card>

      {error && <Banner status="error" title="Die Suche hat nicht geklappt." description={error} />}
      {errs.map(([p, e]) => (
        <Banner key={p} status="warning" title={`${PLATFORM_LABEL[p] || p} hat nicht geantwortet.`} description={e} />
      ))}

      {loading && !res ? (
        <Grid columns={{minWidth: 220, max: 3}} gap={4}>
          {[0, 1, 2, 3, 4, 5].map(i => (
            <Skeleton key={i} height="14rem" index={i} />
          ))}
        </Grid>
      ) : res ? (
        <VStack gap={3}>
          <HStack gap={2} vAlign="center" wrap="wrap">
            <StackItem size="fill">
              <Text color="secondary">
                {`${res.results.length} Videos zu «${res.q}» von ${new Set(res.results.map(v => `${v.platform}:${v.channel}`)).size} Kanälen`}
              </Text>
            </StackItem>
            <Button
              label="Neu laden"
              size="sm"
              variant="ghost"
              icon={<Icon icon={ArrowPathIcon} size="sm" />}
              isLoading={loading}
              onClick={() => void run(res.q, f, true)}
            />
            {res.saved ? (
              <Button label="Stichwort nicht mehr prüfen" size="sm" variant="secondary" onClick={() => void unsave(res.q)} />
            ) : (
              <Button
                label="Stichwort speichern"
                size="sm"
                icon={<Icon icon={BookmarkIcon} size="sm" />}
                isLoading={saving}
                onClick={() => void save()}
              />
            )}
          </HStack>
          {res.results.length ? (
            <Grid columns={{minWidth: 220, max: 3}} gap={4}>
              {res.results.map(v => (
                <ResultCard key={v.key} v={v} minScore={res.min_score} busy={busyUrl === v.url} onClip={() => void clip(v)} />
              ))}
            </Grid>
          ) : (
            <Card padding={8}>
              <EmptyState
                icon={<Icon icon={MagnifyingGlassIcon} size="lg" color="secondary" />}
                title="Nichts gefunden."
                description="Probiere ein anderes Wort oder mehr Arten und Längen."
              />
            </Card>
          )}
        </VStack>
      ) : null}
    </VStack>
  );
}
