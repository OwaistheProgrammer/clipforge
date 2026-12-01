// Best-of video built from all clips: player, chapter list and download.
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Icon} from '@astryxdesign/core/Icon';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {ArrowDownTrayIcon} from '@heroicons/react/24/outline';
import * as stylex from '@stylexjs/stylex';
import type {Collection} from '../../lib/api';
import {fmtTime, slug} from '../../lib/format';

const styles = stylex.create({
  video: {
    width: '100%',
    maxHeight: 'min(70dvh, 44rem)',
    borderRadius: 'var(--radius-container)',
    backgroundColor: 'var(--color-overlay)',
    display: 'block',
  },
});

export function CollectionCard({collection, jobTitle}: {collection: Collection; jobTitle: string}) {
  const n = collection.chapters.length;
  return (
    <Card padding={4}>
      <VStack gap={3}>
        <VStack gap={0.5}>
          <Heading level={2}>{collection.title}</Heading>
          <Text type="supporting" color="secondary">
            {`Best-of · ${n} Kapitel · ${fmtTime(collection.duration_s)}`}
          </Text>
        </VStack>
        {collection.url ? (
          <video
            key={collection.url}
            src={collection.url}
            controls
            preload="metadata"
            playsInline
            aria-label={`Best-of-Video: ${collection.title}`}
            {...stylex.props(styles.video)}
          />
        ) : (
          <Text color="secondary">Video fehlt – neu rendern</Text>
        )}
        {n > 0 && (
          <VStack gap={1}>
            <Text type="label">Kapitel</Text>
            {collection.chapters.map((c, i) => (
              <Text key={c.clip_id} type="supporting">{`${i + 1}. ${c.title}`}</Text>
            ))}
          </VStack>
        )}
        {collection.url && (
          <HStack gap={2}>
            <Button
              label="Herunterladen"
              size="sm"
              icon={<Icon icon={ArrowDownTrayIcon} size="sm" />}
              href={collection.url}
              {...({download: `${slug(jobTitle)}_best-of.mp4`} as object)}
            />
          </HStack>
        )}
      </VStack>
    </Card>
  );
}
