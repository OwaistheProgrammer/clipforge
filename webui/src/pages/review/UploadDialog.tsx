// «Posten»: check and change the post text of one clip, then ClipForge uploads it in the logged-in browser window.
// Nothing is posted before the click on «Jetzt posten». The link of the new post lands in «Gepostet».
import {useEffect, useRef, useState} from 'react';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {Spinner} from '@astryxdesign/core/Spinner';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {CheckCircleIcon, PaperAirplaneIcon} from '@heroicons/react/24/outline';
import {
  errorText,
  getUpload,
  getUploadTask,
  socialLogin,
  socialLoginCancel,
  uploadClip,
  type Clip,
  type Job,
  type Post,
  type UploadTarget,
  type UploadTask,
} from '../../lib/api';

const tagText = (tags: string[]) => tags.map(t => `#${t.replace(/^#+/, '')}`).join(' ');
const parseTags = (s: string) => s.split(/[\s,]+/).map(t => t.replace(/^#+/, '').trim()).filter(Boolean);

export function UploadDialog({
  job,
  clip,
  target,
  post,
  onClose,
  onPosted,
}: {
  job: Job;
  clip: Clip;
  target: string | null;
  post: {title: string; description: string; tags: string[]} | null;
  onClose: () => void;
  onPosted: (p: Post) => void;
}) {
  const showToast = useToast();
  const [info, setInfo] = useState<UploadTarget | null>(null);
  const [loginOpen, setLoginOpen] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [desc, setDesc] = useState('');
  const [tags, setTags] = useState('');
  const [task, setTask] = useState<UploadTask | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const posted = useRef<string | null>(null);

  // Fill the fields from the posting kit each time the dialog opens.
  useEffect(() => {
    if (!target) return;
    setTitle(post?.title || '');
    setDesc(post?.description || '');
    setTags(tagText(post?.tags || []));
    setTask(null);
    setErr(null);
    posted.current = null;
    let alive = true;
    getUpload()
      .then(v => {
        if (!alive) return;
        setInfo(v.targets.find(t => t.name === target) || null);
        setLoginOpen(v.login_open);
        if (v.running && v.running.job_id === job.job_id && v.running.clip_id === clip.clip_id && v.running.target === target)
          setTask(v.running);
      })
      .catch(e => setErr(errorText(e)));
    return () => {
      alive = false;
    };
  }, [target]); // eslint-disable-line react-hooks/exhaustive-deps

  // While the login window is open: look every 2 s whether the login worked.
  useEffect(() => {
    if (!loginOpen || !target) return;
    const t = window.setInterval(() => {
      getUpload()
        .then(v => {
          setInfo(v.targets.find(x => x.name === target) || null);
          setLoginOpen(v.login_open);
        })
        .catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(t);
  }, [loginOpen, target]);

  // While uploading: follow the steps.
  useEffect(() => {
    if (!task || task.status !== 'running') return;
    const t = window.setInterval(() => {
      getUploadTask(task.id)
        .then(next => {
          setTask(next);
          if (next.status === 'done' && posted.current !== next.id) {
            posted.current = next.id;
            if (next.post) onPosted(next.post);
            showToast({body: `${info?.label || 'Clip'}: online`});
          }
        })
        .catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(t);
  }, [task?.id, task?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const login = async () => {
    if (!info) return;
    try {
      const v = await socialLogin(info.network);
      setLoginOpen(v.login_open);
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const send = async () => {
    if (!target) return;
    setBusy(true);
    setErr(null);
    try {
      setTask(await uploadClip(job.job_id, clip.clip_id, {target, title, description: desc, tags: parseTags(tags)}));
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const running = task?.status === 'running';
  const done = task?.status === 'done';
  const net = info?.network_name || 'der Plattform';
  const close = () => {
    if (loginOpen) void socialLoginCancel().catch(() => undefined);
    onClose();
  };

  return (
    <Dialog isOpen={!!target} onOpenChange={o => !o && close()} width={620} maxHeight="90dvh">
      <Layout
        header={
          <DialogHeader
            title={`Posten auf ${info?.label || target || ''}`}
            subtitle={`«${clip.title}» geht direkt auf deinen ${net}-Kanal. Text prüfen, dann «Jetzt posten».`}
            onOpenChange={o => !o && close()}
          />
        }
        content={
          <LayoutContent>
            <VStack gap={4}>
              {info && !info.logged_in && (
                <Banner
                  status="info"
                  title={loginOpen ? 'Login-Fenster ist offen' : `Noch nicht bei ${net} eingeloggt`}
                  description={
                    loginOpen
                      ? 'Logge dich im Fenster ein. Es schliesst sich danach von selbst.'
                      : 'Einmal einloggen genügt. ClipForge sieht dein Passwort nie.'
                  }
                  endContent={
                    loginOpen ? (
                      <Spinner size="sm" aria-label="Wartet auf Login" />
                    ) : (
                      <Button label="Einloggen" size="sm" variant="primary" onClick={() => void login()} />
                    )
                  }
                />
              )}
              <TextInput
                label={info && !info.title ? 'Erste Zeile' : 'Titel'}
                description={info && !info.title ? `${net} hat nur ein Textfeld: erste Zeile, Text und Hashtags kommen zusammen hinein.` : undefined}
                value={title}
                onChange={setTitle}
                isDisabled={running || done}
              />
              <TextArea
                label={info && !info.title ? 'Text' : 'Beschreibung'}
                value={desc}
                onChange={setDesc}
                rows={5}
                isDisabled={running || done}
              />
              <TextInput
                label="Hashtags"
                description="Mit Leerzeichen getrennt, z. B. #roblox #fail"
                value={tags}
                onChange={setTags}
                isDisabled={running || done}
              />
              {err && <Banner status="error" title="Posten geht nicht." description={err} />}
              {task?.status === 'error' && (
                <Banner status="error" title="Posten hat nicht geklappt." description={task.error || ''} />
              )}
              {running && (
                <HStack gap={2} vAlign="center">
                  <Spinner size="sm" aria-label="Läuft" />
                  <Text>{task.step}</Text>
                </HStack>
              )}
              {done && (
                <HStack gap={2} vAlign="center">
                  <Icon icon={CheckCircleIcon} size="sm" color="success" />
                  <StackItem size="fill">
                    <VStack gap={1}>
                      <Text type="label">Online</Text>
                      {task.url && (
                        <Link href={task.url} target="_blank" rel="noopener noreferrer">
                          {task.url}
                        </Link>
                      )}
                      <Text type="supporting" color="secondary">
                        {task.error || 'Der Link steht jetzt unter «Gepostet». Die Zahlen kommen nach 1, 3 und 7 Tagen.'}
                      </Text>
                    </VStack>
                  </StackItem>
                </HStack>
              )}
            </VStack>
          </LayoutContent>
        }
        footer={
          <LayoutFooter>
            <HStack gap={2} hAlign="end" vAlign="center">
              <StackItem size="fill">
                <Text type="supporting" color="secondary">
                  {running ? 'Das Browser-Fenster nicht schliessen.' : done ? '' : 'Erst mit «Jetzt posten» geht der Clip online.'}
                </Text>
              </StackItem>
              <Button label={done ? 'Schliessen' : 'Abbrechen'} variant="secondary" onClick={close} isDisabled={running} />
              {!done && (
                <Button
                  label={task?.status === 'error' ? 'Nochmals posten' : 'Jetzt posten'}
                  variant="primary"
                  icon={<Icon icon={PaperAirplaneIcon} size="sm" />}
                  isLoading={busy || running}
                  isDisabled={!info?.logged_in || running || (!title.trim() && !desc.trim() && !tags.trim())}
                  onClick={() => void send()}
                />
              )}
            </HStack>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}
