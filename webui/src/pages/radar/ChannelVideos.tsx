// M20: all videos of one watched channel (newest first), with "Clips finden" and "In Teile" per video.
// Mount it with key={channel key}: a new channel starts fresh (tab "videos", no old pages).
// Dialog frame like NewJobDialog; cards like the home page's JobCard (thumbnail, title, badges).
import {useCallback, useEffect, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {AspectRatio} from '@astryxdesign/core/AspectRatio';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Center} from '@astryxdesign/core/Center';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Grid} from '@astryxdesign/core/Grid';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {Section} from '@astryxdesign/core/Section';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {FilmIcon, ScissorsIcon, SparklesIcon} from '@heroicons/react/24/outline';
import {errorText, getChannelVideos, queueRadarVideo, type ChannelVideo, type ChannelVideos as Page, type RadarChannel} from '../../lib/api';
import {fmtDuration} from '../../lib/format';
import {useQueue} from '../../lib/queue';
import {NewJobDialog} from '../NewJobDialog';

const styles = stylex.create({
  thumb: {width: '100%', height: '100%', objectFit: 'cover', display: 'block'},
  noThumb: {backgroundColor: 'var(--color-background-muted)'},
});

const TAB_LABEL: Record<string, string> = {
  videos: 'Videos',
  shorts: 'Shorts',
  streams: 'Livestreams',
  highlights: 'Highlights',
  uploads: 'Uploads',
};

function meta(v: ChannelVideo): string {
  const parts = [];
  if (v.duration) parts.push(fmtDuration(v.duration));
  if (v.views != null) parts.push(`${v.views.toLocaleString('de-CH')} Aufrufe`);
  if (v.published) parts.push(new Date(v.published * 1000).toLocaleDateString('de-CH'));
  return parts.join(' · ');
}

function VideoCard({v, busy, onClip, onParts}: {v: ChannelVideo; busy: boolean; onClip: () => void; onParts: () => void}) {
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
            <Text type="supporting" color="secondary" maxLines={1}>
              {meta(v)}
            </Text>
          </VStack>
          <HStack gap={1} wrap="wrap">
            {v.score != null && <Badge variant={v.score >= 75 ? 'success' : 'neutral'} label={`Trend ${Math.round(v.score)}`} />}
            {v.job && <Badge variant="info" label="Schon bearbeitet" />}
            {v.live && <Badge variant="red" label="Live" />}
          </HStack>
          <HStack gap={2} wrap="wrap">
            <Button label="Clips finden" size="sm" icon={<Icon icon={SparklesIcon} size="sm" />} isLoading={busy} onClick={onClip} />
            <Button label="In Teile" size="sm" variant="secondary" icon={<Icon icon={ScissorsIcon} size="sm" />} onClick={onParts} />
          </HStack>
        </VStack>
      </Section>
    </Card>
  );
}

export function ChannelVideos({channel, onClose}: {channel: RadarChannel | null; onClose: () => void}) {
  const showToast = useToast();
  const q = useQueue();
  const [tab, setTab] = useState('videos');
  const [pages, setPages] = useState<Page[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyUrl, setBusyUrl] = useState<string | null>(null);
  const [partsUrl, setPartsUrl] = useState<string | null>(null);

  const loadPage = useCallback(
    async (n: number) => {
      if (!channel) return;
      setLoading(true);
      setError(null);
      try {
        const p = await getChannelVideos(channel.key, tab, n);
        setPages(old => (n === 0 ? [p] : [...old, p]));
      } catch (e) {
        setError(errorText(e));
      } finally {
        setLoading(false);
      }
    },
    [channel, tab],
  );

  useEffect(() => {
    setPages([]);
    if (channel) void loadPage(0);
  }, [channel, tab, loadPage]);

  const clip = async (v: ChannelVideo) => {
    setBusyUrl(v.url);
    try {
      await queueRadarVideo(v.url);
      showToast({body: `Eingereiht: ${v.title || v.id}`});
      q.kick();
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setBusyUrl(null);
    }
  };

  const videos = pages.flatMap(p => p.videos);
  const last = pages[pages.length - 1];
  const tabs = last?.tabs || (channel?.platform === 'twitch' ? ['videos', 'highlights', 'uploads'] : ['videos', 'shorts', 'streams']);
  const name = last?.channel.name || channel?.name || channel?.key || '';

  return (
    <>
      <Dialog isOpen={!!channel} onOpenChange={o => !o && onClose()} width={960} maxHeight="90dvh">
        <Layout
          header={
            <DialogHeader
              title={`Alle Videos von ${name}`}
              subtitle="Neueste zuerst. «Clips finden» nimmt die Optionen des Radars, «In Teile» schneidet das ganze Video der Reihe nach."
              onOpenChange={o => !o && onClose()}
            />
          }
          content={
            <LayoutContent>
              <VStack gap={4}>
                <SegmentedControl label="Art" value={tab} onChange={v => setTab(v)} layout="fill">
                  {tabs.map(t => (
                    <SegmentedControlItem key={t} value={t} label={TAB_LABEL[t] || t} />
                  ))}
                </SegmentedControl>
                {error && (
                  <Banner
                    status="error"
                    title="Die Videos konnten nicht geladen werden."
                    description={error}
                    endContent={<Button label="Nochmals versuchen" size="sm" onClick={() => void loadPage(pages.length)} />}
                  />
                )}
                {videos.length === 0 && loading ? (
                  <Grid columns={{minWidth: 220, max: 3}} gap={4}>
                    {[0, 1, 2, 3, 4, 5].map(i => (
                      <Skeleton key={i} height="14rem" index={i} />
                    ))}
                  </Grid>
                ) : videos.length === 0 && !error ? (
                  <EmptyState isCompact title="Keine Videos" description="In dieser Art hat der Kanal nichts veröffentlicht." />
                ) : (
                  <Grid columns={{minWidth: 220, max: 3}} gap={4}>
                    {videos.map(v => (
                      <VideoCard
                        key={v.url}
                        v={v}
                        busy={busyUrl === v.url}
                        onClip={() => void clip(v)}
                        onParts={() => setPartsUrl(v.url)}
                      />
                    ))}
                  </Grid>
                )}
                {last?.more && (
                  <HStack hAlign="center">
                    <Button label="Mehr laden" isLoading={loading} onClick={() => void loadPage(pages.length)} />
                  </HStack>
                )}
              </VStack>
            </LayoutContent>
          }
        />
      </Dialog>
      <NewJobDialog isOpen={!!partsUrl} onOpenChange={o => !o && setPartsUrl(null)} initialSource={partsUrl || ''} initialMode="parts" />
    </>
  );
}
