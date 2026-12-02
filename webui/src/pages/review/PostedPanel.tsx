// "Gepostet": links of posted clips; ClipForge fetches the numbers after 1, 3 and 7 days (or you type them in).
import {useCallback, useEffect, useState} from 'react';
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Link} from '@astryxdesign/core/Link';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {TrashIcon} from '@heroicons/react/24/outline';
import {
  addPost,
  deletePost,
  errorText,
  getPosts,
  refreshPost,
  setPostStats,
  type Post,
} from '../../lib/api';

const PLATFORM: Record<string, string> = {
  youtube: 'YouTube',
  tiktok: 'TikTok',
  instagram: 'Instagram',
  x: 'X',
  twitch: 'Twitch',
  kick: 'Kick',
};

/** Posts of one job (one GET when the review page opens) with a setter to merge changed posts. */
export function usePosts(jobId: string) {
  const [posts, setPosts] = useState<Post[]>([]);
  const [days, setDays] = useState<number[]>([1, 3, 7]);
  useEffect(() => {
    let alive = true;
    getPosts(jobId)
      .then(r => {
        if (!alive) return;
        setPosts(r.posts);
        if (r.stats_days?.length) setDays(r.stats_days);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [jobId]);
  const upsert = useCallback(
    (p: Post) => setPosts(list => (list.some(x => x.id === p.id) ? list.map(x => (x.id === p.id ? p : x)) : [...list, p])),
    [],
  );
  const remove = useCallback((id: string) => setPosts(list => list.filter(x => x.id !== id)), []);
  return {posts, days, upsert, remove};
}

const num = (n: number) => n.toLocaleString('de-CH');
const shortUrl = (u: string) => {
  const s = u.replace(/^https?:\/\/(www\.)?/, '');
  return s.length > 40 ? `${s.slice(0, 39)}…` : s;
};

function statsText(p: Post): string {
  const s = p.stats[p.stats.length - 1];
  if (!s || s.views === null) return 'Noch keine Zahlen';
  const parts = [`${num(s.views)} Aufrufe`];
  if (s.likes !== null && s.likes !== undefined) parts.push(`${num(s.likes)} Likes`);
  if (s.comments !== null && s.comments !== undefined) parts.push(`${num(s.comments)} Kommentare`);
  parts.push(`Tag ${s.day}`);
  return parts.join(' · ');
}

function PostRow({post, onChange, onRemove}: {post: Post; onChange: (p: Post) => void; onRemove: (id: string) => void}) {
  const showToast = useToast();
  const [loading, setLoading] = useState(false);
  const [manual, setManual] = useState(false);
  const [views, setViews] = useState('');
  const [likes, setLikes] = useState('');
  const [comments, setComments] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const refresh = async () => {
    setLoading(true);
    try {
      onChange(await refreshPost(post.id));
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setLoading(false);
    }
  };

  const toInt = (v: string) => (v.trim() === '' ? undefined : Number(v.replace(/['\s]/g, '')));
  const save = async () => {
    const v = toInt(views);
    const l = toInt(likes);
    const c = toInt(comments);
    if (v === undefined || [v, l, c].some(x => x !== undefined && (!Number.isFinite(x) || x < 0))) {
      setError('Bitte Aufrufe als Zahl eintragen.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      onChange(await setPostStats(post.id, {views: v, likes: l, comments: c}));
      setManual(false);
      setViews('');
      setLikes('');
      setComments('');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    try {
      await deletePost(post.id);
      onRemove(post.id);
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  return (
    <VStack gap={2}>
      <HStack gap={2} vAlign="center" wrap="wrap">
        <Badge variant="neutral" label={PLATFORM[post.platform] || post.platform} />
        <StackItem size="fill">
          <Link href={post.url} target="_blank" rel="noopener noreferrer">
            {shortUrl(post.url)}
          </Link>
        </StackItem>
        <IconButton
          label="Entfernen"
          tooltip="Entfernen"
          size="sm"
          variant="ghost"
          icon={<Icon icon={TrashIcon} size="sm" />}
          onClick={() => void remove()}
        />
      </HStack>
      <Text type="supporting" color="secondary">
        {statsText(post)}
      </Text>
      {post.error && (
        <Text type="supporting" weight="medium">
          {`Zahlen nicht abrufbar: ${post.error} – bitte von Hand eintragen`}
        </Text>
      )}
      <HStack gap={2} wrap="wrap">
        <Button label="Jetzt holen" size="sm" variant="secondary" isLoading={loading} onClick={() => void refresh()} />
        <Button
          label="Zahlen eintragen"
          size="sm"
          variant="ghost"
          onClick={() => {
            setManual(m => !m);
            setError('');
          }}
        />
      </HStack>
      {manual && (
        <VStack gap={2}>
          <HStack gap={2} vAlign="start" wrap="wrap">
            <StackItem size="fill">
              <TextInput label="Aufrufe" value={views} onChange={setViews} isRequired inputMode="numeric" />
            </StackItem>
            <StackItem size="fill">
              <TextInput label="Likes" value={likes} onChange={setLikes} inputMode="numeric" />
            </StackItem>
            <StackItem size="fill">
              <TextInput label="Kommentare" value={comments} onChange={setComments} inputMode="numeric" />
            </StackItem>
          </HStack>
          {error && (
            <Text type="supporting" weight="medium">
              {error}
            </Text>
          )}
          <HStack gap={2}>
            <Button label="Speichern" size="sm" isLoading={saving} onClick={() => void save()} />
          </HStack>
        </VStack>
      )}
    </VStack>
  );
}

export function PostedPanel({
  jobId,
  clipId,
  store,
}: {
  jobId: string;
  clipId: string;
  store: ReturnType<typeof usePosts>;
}) {
  const [url, setUrl] = useState('');
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState('');
  const mine = store.posts.filter(p => p.clip_id === clipId);

  const add = async () => {
    const v = url.trim();
    if (!v || adding) return;
    setAdding(true);
    setError('');
    try {
      store.upsert(await addPost(jobId, clipId, v));
      setUrl('');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setAdding(false);
    }
  };

  return (
    <Card padding={4} variant="muted">
      <VStack gap={4}>
        <Text type="supporting" color="secondary">
          {`Link deines Posts einfügen. ClipForge holt die Aufrufe nach ${store.days.join(', ')} Tagen und lernt daraus.`}
        </Text>
        <HStack gap={2} vAlign="start" wrap="wrap">
          <StackItem size="fill">
            <TextInput
              label="Link des Posts"
              isLabelHidden
              value={url}
              onChange={v => {
                setUrl(v);
                if (error) setError('');
              }}
              onEnter={() => void add()}
              placeholder="https://…"
              isDisabled={adding}
              status={error ? {type: 'error', message: error} : undefined}
            />
          </StackItem>
          <Button label="Hinzufügen" isLoading={adding} isDisabled={!url.trim()} onClick={() => void add()} />
        </HStack>
        {mine.map(p => (
          <PostRow key={p.id} post={p} onChange={store.upsert} onRemove={store.remove} />
        ))}
      </VStack>
    </Card>
  );
}
