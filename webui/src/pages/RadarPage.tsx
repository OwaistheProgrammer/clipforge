// Trend-Radar: watched channels, trend hits and the switch for automatic queueing.
// Page frame like QueuePage (header with divider, padded content, stacked sections).
import {useCallback, useEffect, useRef, useState} from 'react';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {List, ListItem} from '@astryxdesign/core/List';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Switch} from '@astryxdesign/core/Switch';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {ArrowPathIcon, FilmIcon, SignalIcon, TrashIcon} from '@heroicons/react/24/outline';
import {
  checkRadar,
  errorText,
  getRadar,
  queueRadarHit,
  setRadar,
  type RadarChannel,
  type RadarHit,
  type RadarView,
} from '../lib/api';
import {fmtDuration, plural} from '../lib/format';
import {useDocumentTitle} from '../lib/router';
import {ScoreRing} from '../components/ScoreRing';
import {ChannelVideos} from './radar/ChannelVideos';

const PLATFORM_LABEL: Record<string, string> = {youtube: 'YouTube', twitch: 'Twitch'};
const STATUS: Record<RadarHit['status'], {label: string; variant: 'info' | 'success' | 'neutral' | 'error'}> = {
  new: {label: 'Neu', variant: 'info'},
  queued: {label: 'Eingereiht', variant: 'success'},
  skipped: {label: 'Übersprungen', variant: 'neutral'},
  error: {label: 'Fehler', variant: 'error'},
};

function ago(sec: number | null): string {
  if (!sec) return 'noch nie';
  const m = Math.max(0, Math.round((Date.now() / 1000 - sec) / 60));
  if (m < 1) return 'gerade eben';
  if (m < 60) return `vor ${m} min`;
  const h = Math.round(m / 60);
  return h < 48 ? `vor ${h} h` : `vor ${Math.round(h / 24)} Tagen`;
}

function ageText(h: number): string {
  if (h < 1) return 'vor weniger als 1 h';
  if (h < 48) return `vor ${Math.round(h)} h`;
  return `vor ${Math.round(h / 24)} Tagen`;
}

const fmtViews = (n: number) => `${(n || 0).toLocaleString('de-CH')} Aufrufe`;

export function RadarPage() {
  const showToast = useToast();
  const [openChannel, setOpenChannel] = useState<RadarChannel | null>(null);
  const [view, setView] = useState<RadarView | null>(null);
  const [error, setError] = useState('');
  const [input, setInput] = useState('');
  const [addError, setAddError] = useState('');
  const [adding, setAdding] = useState(false);
  const [checking, setChecking] = useState(false);
  const [busyKey, setBusyKey] = useState('');
  const busy = useRef(false); // no background refresh while a change is on its way
  useDocumentTitle('Trend-Radar – ClipForge');

  const load = useCallback(async () => {
    if (busy.current) return;
    try {
      setView(await getRadar());
      setError('');
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 30000);
    return () => window.clearInterval(t);
  }, [load]);

  const change = async (body: Parameters<typeof setRadar>[0]) => {
    busy.current = true;
    try {
      setView(await setRadar(body));
    } finally {
      busy.current = false;
    }
  };

  const add = async () => {
    const v = input.trim();
    if (!v || adding) return;
    setAdding(true);
    setAddError('');
    try {
      await change({add: [v]});
      setInput('');
    } catch (e) {
      setAddError(errorText(e));
    } finally {
      setAdding(false);
    }
  };

  const remove = async (key: string) => {
    try {
      await change({remove: [key]});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const toggle = async (enabled: boolean) => {
    try {
      await change({enabled});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const check = async () => {
    setChecking(true);
    busy.current = true;
    try {
      const r = await checkRadar();
      setView(r);
      showToast({body: plural(r.found, 'neuer Treffer', 'neue Treffer')});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      busy.current = false;
      setChecking(false);
    }
  };

  const makeClip = async (h: RadarHit) => {
    setBusyKey(h.key);
    try {
      await queueRadarHit(h.key);
      showToast({body: 'In der Warteschlange.'});
      await load();
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setBusyKey('');
    }
  };

  const channels = view?.channels || [];
  const hits = view?.hits || [];

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <VStack gap={4}>
            <VStack gap={1}>
              <Heading level={1}>Trend-Radar</Heading>
              <Text color="secondary">
                Beobachtet YouTube- und Twitch-Kanäle. Läuft ein neues Video viel besser als sonst, kommt es von selbst in die Warteschlange.
              </Text>
            </VStack>
            {view && (
              <HStack gap={4} vAlign="center" wrap="wrap">
                <Switch label="Radar an" value={view.enabled} onChange={v => void toggle(v)} />
                <StackItem size="fill">
                  <Text type="supporting" color="secondary">
                    {`Alle ${view.interval_min} min · Treffer ab Score ${view.min_score} · heute ${view.queued_today}${view.max_per_day ? `/${view.max_per_day}` : ''} eingereiht · zuletzt geprüft ${ago(view.last_check)}`}
                  </Text>
                </StackItem>
                <Button
                  label="Jetzt prüfen"
                  icon={<Icon icon={ArrowPathIcon} />}
                  isLoading={checking}
                  onClick={() => void check()}
                />
              </HStack>
            )}
          </VStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent role="main" padding={6}>
          <VStack gap={8}>
            {error && <Banner status="error" title="Der Radar ist nicht erreichbar." description={error} />}
            {!view && !error ? (
              <VStack gap={4}>
                <Skeleton height="8rem" />
                <Skeleton height="10rem" />
              </VStack>
            ) : view ? (
              <>
                <VStack gap={3}>
                  <Heading level={2}>{`Kanäle (${channels.length})`}</Heading>
                  <Card padding={4}>
                    <VStack gap={4}>
                      <HStack gap={2} vAlign="start" wrap="wrap">
                        <StackItem size="fill">
                          <TextInput
                            label="Kanal hinzufügen"
                            isLabelHidden
                            value={input}
                            onChange={v => {
                              setInput(v);
                              if (addError) setAddError('');
                            }}
                            onEnter={() => void add()}
                            placeholder="@kanal, youtube.com/@kanal oder twitch.tv/name"
                            isDisabled={adding}
                            isLoading={adding}
                            status={addError ? {type: 'error', message: addError} : undefined}
                          />
                        </StackItem>
                        <Button label="Hinzufügen" isLoading={adding} isDisabled={!input.trim()} onClick={() => void add()} />
                      </HStack>
                      {channels.length ? (
                        <List density="balanced">
                          {channels.map(c => (
                            <ListItem
                              key={c.key}
                              startContent={
                                <Badge variant={c.platform === 'twitch' ? 'purple' : 'red'} label={PLATFORM_LABEL[c.platform] || c.platform} />
                              }
                              label={
                                <Link href={c.url} target="_blank" rel="noopener noreferrer">
                                  {c.name || c.key}
                                </Link>
                              }
                              description={
                                c.error ? (
                                  <Text type="supporting" weight="medium">
                                    {c.error}
                                  </Text>
                                ) : undefined
                              }
                              endContent={
                                <HStack gap={1} vAlign="center">
                                <Button
                                  label="Alle Videos"
                                  size="sm"
                                  variant="secondary"
                                  icon={<Icon icon={FilmIcon} size="sm" />}
                                  onClick={() => setOpenChannel(c)}
                                />
                                <IconButton
                                  label="Entfernen"
                                  tooltip="Entfernen"
                                  size="sm"
                                  variant="ghost"
                                  icon={<Icon icon={TrashIcon} size="sm" />}
                                  onClick={() => void remove(c.key)}
                                />
                                </HStack>
                              }
                            />
                          ))}
                        </List>
                      ) : (
                        <Text color="secondary">Noch kein Kanal. Füge einen YouTube- oder Twitch-Kanal hinzu.</Text>
                      )}
                    </VStack>
                  </Card>
                </VStack>

                <VStack gap={3}>
                  <Heading level={2}>{`Treffer (${hits.length})`}</Heading>
                  {hits.length ? (
                    <Card padding={0}>
                      <List density="balanced">
                        {hits.map(h => {
                          const st = STATUS[h.status] || STATUS.new;
                          const meta = [
                            `${h.channel} · ${PLATFORM_LABEL[h.platform] || h.platform}`,
                            fmtViews(h.views),
                            ageText(h.age_h),
                            h.duration ? fmtDuration(h.duration) : '',
                          ].filter(Boolean);
                          return (
                            <ListItem
                              key={h.key}
                              startContent={<ScoreRing score={h.score} label="Trend-Score" />}
                              label={
                                <Link href={h.url} target="_blank" rel="noopener noreferrer">
                                  {h.title}
                                </Link>
                              }
                              description={
                                <VStack gap={1}>
                                  <Text type="supporting" color="secondary">
                                    {meta.join(' · ')}
                                  </Text>
                                  <HStack gap={2} vAlign="center" wrap="wrap">
                                    <Badge variant={st.variant} label={st.label} />
                                    {h.category && <Badge variant="neutral" label={h.category} />}
                                    {h.note && (h.status === 'skipped' || h.status === 'error') && (
                                      <Text type="supporting" color="secondary">
                                        {h.note}
                                      </Text>
                                    )}
                                  </HStack>
                                </VStack>
                              }
                              endContent={
                                <Button
                                    label={h.status === 'new' || h.status === 'skipped' ? 'Clip machen' : 'Nochmal clippen'}
                                    variant={h.status === 'new' || h.status === 'skipped' ? undefined : 'secondary'}
                                    size="sm"
                                    isLoading={busyKey === h.key}
                                    isDisabled={!!busyKey && busyKey !== h.key}
                                    onClick={() => void makeClip(h)}
                                  />
                              }
                            />
                          );
                        })}
                      </List>
                    </Card>
                  ) : (
                    <Card padding={8}>
                      <EmptyState
                        icon={<Icon icon={SignalIcon} size="lg" color="secondary" />}
                        title="Noch keine Treffer."
                        description={`Der Radar prüft die Kanäle alle ${view.interval_min} Minuten.`}
                      />
                    </Card>
                  )}
                </VStack>
              </>
            ) : null}
          </VStack>
          <ChannelVideos key={openChannel?.key || 'none'} channel={openChannel} onClose={() => setOpenChannel(null)} />
        </LayoutContent>
      }
    />
  );
}
