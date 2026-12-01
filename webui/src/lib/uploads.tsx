// Uploads of dropped/chosen video files: upload, then start a job for each file (default options).
import {createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {useToast} from '@astryxdesign/core/Toast';
import {api, errorText, uploadFile, UPLOAD_ACCEPT} from './api';
import {useQueue} from './queue';
import {hrefQueue, navigate} from './router';

export interface UploadItem {
  id: number;
  name: string;
  size: number;
  progress: number; // 0..1
  state: 'uploading' | 'starting' | 'done' | 'error';
  note?: string;
}

interface UploadApi {
  items: UploadItem[];
  addFiles: (files: File[]) => void;
  cancel: (id: number) => void;
  dismiss: (id: number) => void;
}

const Ctx = createContext<UploadApi | null>(null);

export function useUploads(): UploadApi {
  const c = useContext(Ctx);
  if (!c) throw new Error('useUploads outside UploadProvider');
  return c;
}

const ALLOWED = UPLOAD_ACCEPT.split(',');
export const isAllowedFile = (f: File) => ALLOWED.some(ext => f.name.toLowerCase().endsWith(ext));

const EXISTING_NOTE = 'War schon hochgeladen – starte direkt';

export function UploadProvider({children}: {children: ReactNode}) {
  const showToast = useToast();
  const q = useQueue();
  const [items, setItems] = useState<UploadItem[]>([]);
  const nextId = useRef(1);
  const aborts = useRef(new Map<number, AbortController>());

  const patch = useCallback((id: number, p: Partial<UploadItem>) => {
    setItems(list => list.map(it => (it.id === id ? {...it, ...p} : it)));
  }, []);
  const dismiss = useCallback((id: number) => setItems(list => list.filter(it => it.id !== id)), []);
  const cancel = useCallback(
    (id: number) => {
      aborts.current.get(id)?.abort();
      dismiss(id);
    },
    [dismiss],
  );

  const addFiles = useCallback(
    (files: File[]) => {
      for (const file of files) {
        const id = nextId.current++;
        const ctl = new AbortController();
        aborts.current.set(id, ctl);
        setItems(list => [...list, {id, name: file.name, size: file.size, progress: 0, state: 'uploading'}]);
        (async () => {
          try {
            const ans = await uploadFile(file, f => patch(id, {progress: f}), ctl.signal);
            patch(id, {progress: 1, state: 'starting', note: ans.existing ? EXISTING_NOTE : undefined});
            await api('POST', '/api/jobs', {sources: [ans.path], options: {}});
            patch(id, {state: 'done'});
            const dismissToast = showToast({
              body: ans.existing ? EXISTING_NOTE : 'In der Warteschlange',
              endContent: (
                <Button
                  label="Ansehen"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    dismissToast();
                    navigate(hrefQueue());
                  }}
                />
              ),
            });
            q.kick();
            setTimeout(() => dismiss(id), 4000);
          } catch (e) {
            if (ctl.signal.aborted) return;
            patch(id, {state: 'error', note: errorText(e)});
          } finally {
            aborts.current.delete(id);
          }
        })();
      }
    },
    [dismiss, patch, q, showToast],
  );

  const value = useMemo(() => ({items, addFiles, cancel, dismiss}), [items, addFiles, cancel, dismiss]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
