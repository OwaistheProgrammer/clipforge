// Posting kit of one clip: per platform a cover, title, description and tags with copy buttons.
import {useEffect, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Icon} from '@astryxdesign/core/Icon';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {HStack, Stack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {useToast} from '@astryxdesign/core/Toast';
import {ClipboardDocumentIcon, InformationCircleIcon, MegaphoneIcon, PaperAirplaneIcon} from '@heroicons/react/24/outline';
import {getUpload, type Clip, type Job, type Post} from '../../lib/api';
import {UploadDialog} from './UploadDialog';

const styles = stylex.create({
  cover: {
    width: '7rem',
    flexShrink: 0,
    aspectRatio: '9 / 16',
    overflow: 'hidden',
    borderRadius: 'var(--radius-element)',
    backgroundColor: 'var(--color-background-muted)',
  },
  coverImg: {width: '100%', height: '100%', objectFit: 'cover', display: 'block'},
  text: {whiteSpace: 'pre-wrap', overflowWrap: 'anywhere'},
});

const tagText = (t: string) => `#${t.replace(/^#+/, '')}`;

export function PostingPanel({
  job,
  clip,
  platformLabel,
  onPosted,
}: {
  job: Job;
  clip: Clip;
  platformLabel: (n: string) => string;
  onPosted?: (p: Post) => void;
}) {
  const showToast = useToast();
  const [targets, setTargets] = useState<string[]>([]);
  const [uploadTo, setUploadTo] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    getUpload()
      .then(v => alive && setTargets(v.targets.map(t => t.name)))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  const posts = clip.posts || {};
  const names = Object.keys(posts).sort((a, b) => {
    const order = job.options?.platforms || [];
    const ia = order.indexOf(a);
    const ib = order.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  const [sel, setSel] = useState<string>(names[0] || '');
  useEffect(() => {
    if (!names.includes(sel)) setSel(names[0] || '');
  }, [names.join('|'), sel]); // eslint-disable-line react-hooks/exhaustive-deps

  const copy = async (text: string) => {
    let ok = false;
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      // Older or restricted browsers: copy through a temporary text field.
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try {
        ok = document.execCommand('copy');
      } catch {
        ok = false;
      }
      ta.remove();
    }
    if (ok) showToast({body: 'Kopiert', uniqueID: 'copied'});
    else showToast({type: 'error', body: 'Kopieren hat nicht geklappt. Bitte den Text von Hand markieren.'});
  };

  if (!names.length) {
    return (
      <HStack gap={2} vAlign="center">
        <Icon icon={InformationCircleIcon} size="sm" color="secondary" />
        <Text type="supporting" color="secondary">
          Noch kein Posting-Paket – nach dem Rendern verfügbar.
        </Text>
      </HStack>
    );
  }

  const p = posts[sel] || posts[names[0]];
  const cover = clip.covers?.[sel];
  const tags = (p.tags || []).map(tagText);
  const all = [p.title, p.description, tags.join(' ')].filter(Boolean).join('\n\n');

  const field = (label: string, text: string, body: React.ReactNode) => (
    <VStack gap={1}>
      <HStack gap={2} vAlign="center" hAlign="between">
        <Text type="label">{label}</Text>
        <Button
          label="Kopieren"
          size="sm"
          variant="ghost"
          icon={<Icon icon={ClipboardDocumentIcon} size="sm" />}
          isDisabled={!text}
          tooltip={`${label} kopieren`}
          onClick={() => copy(text)}
        />
      </HStack>
      {body}
    </VStack>
  );

  return (
    <Card padding={4} variant="muted">
      <VStack gap={4}>
        <HStack gap={2} vAlign="center" wrap="wrap">
          <Icon icon={MegaphoneIcon} size="sm" color="accent" />
          <StackItem size="fill">
            <Text type="label">Posting-Paket</Text>
          </StackItem>
          {p.source === 'fallback' && <Badge variant="warning" label="Ohne KI erstellt" />}
        </HStack>
        {names.length > 1 && (
          <SegmentedControl label="Plattform" value={sel} onChange={setSel} size="sm">
            {names.map(n => (
              <SegmentedControlItem key={n} value={n} label={platformLabel(n)} />
            ))}
          </SegmentedControl>
        )}
        <HStack gap={4} vAlign="start">
          {cover && (
            <Stack xstyle={styles.cover}>
              <img src={cover} alt={`Titelbild für ${platformLabel(sel)}`} {...stylex.props(styles.coverImg)} />
            </Stack>
          )}
          <StackItem size="fill">
            <VStack gap={3}>
              {field('Titel', p.title, <Text xstyle={styles.text}>{p.title || '–'}</Text>)}
              {field('Beschreibung', p.description, <Text xstyle={styles.text}>{p.description || '–'}</Text>)}
              {field(
                'Tags',
                tags.join(' '),
                tags.length ? (
                  <HStack gap={1} wrap="wrap">
                    {tags.map(t => (
                      <Token key={t} label={t} size="sm" />
                    ))}
                  </HStack>
                ) : (
                  <Text>–</Text>
                ),
              )}
            </VStack>
          </StackItem>
        </HStack>
        <HStack gap={2} wrap="wrap">
          <Button
            label="Alles kopieren"
            variant="primary"
            size="sm"
            icon={<Icon icon={ClipboardDocumentIcon} size="sm" />}
            isDisabled={!all}
            onClick={() => copy(all)}
          />
          {targets.includes(sel) && clip.rendered && (
            <Button
              label={`Posten auf ${platformLabel(sel)}`}
              size="sm"
              icon={<Icon icon={PaperAirplaneIcon} size="sm" />}
              tooltip="Text prüfen, dann lädt ClipForge den Clip auf deinen Kanal"
              onClick={() => setUploadTo(sel)}
            />
          )}
        </HStack>
      </VStack>
      <UploadDialog
        job={job}
        clip={clip}
        target={uploadTo}
        post={uploadTo ? posts[uploadTo] || null : null}
        onClose={() => setUploadTo(null)}
        onPosted={p => onPosted?.(p)}
      />
    </Card>
  );
}
