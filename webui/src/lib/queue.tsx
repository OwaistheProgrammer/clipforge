// Queue state for the whole app: polls GET /api/queue (faster while something runs or the queue page is
// open), tells about finished videos with a toast and offers the queue actions.
import {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {useToast} from '@astryxdesign/core/Toast';
import {api, enc, errorText, type QueueData, type Task} from './api';
import {isEndState, isOpenState, shortLabel} from './format';
import {hrefJob, hrefQueue, navigate} from './router';

interface QueueApi {
  data: QueueData | null;
  error: string | null;
  /** Grows when the list of jobs may have changed (a new job folder, a finished run). */
  jobsVersion: number;
  kick: () => void;
  setWatching: (on: boolean) => void;
  runningOn: (jobId: string) => Task | null;
  openTaskFor: (jobId: string) => Task | null;
  counts: {running: number; waiting: number; done: number};
  pause: (paused: boolean) => Promise<void>;
  move: (t: Task, to: 'up' | 'down' | 'top' | 'bottom') => Promise<void>;
  cancel: (t: Task) => Promise<Task | null>;
  retry: (t: Task) => Promise<void>;
  remove: (t: Task) => Promise<void>;
  clear: () => Promise<void>;
}

const Ctx = createContext<QueueApi | null>(null);

export function useQueue(): QueueApi {
  const q = useContext(Ctx);
  if (!q) throw new Error('useQueue outside QueueProvider');
  return q;
}

export function QueueProvider({children}: {children: ReactNode}) {
  const showToast = useToast();
  const [data, setData] = useState<QueueData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobsVersion, setJobsVersion] = useState(0);
  const timer = useRef<number | undefined>(undefined);
  const busy = useRef(false);
  const prev = useRef<Map<string, Task> | null>(null);
  const watching = useRef(0);
  const dataRef = useRef<QueueData | null>(null);

  const toastRef = useRef(showToast);
  toastRef.current = showToast;

  const onData = useCallback((d: QueueData) => {
    const before = prev.current;
    let reload = false;
    if (before) {
      for (const t of d.tasks) {
        const old = before.get(t.task_id);
        if (!old) continue;
        if (t.kind === 'run' && t.job_id && !old.job_id) reload = true;
        if (!isOpenState(old.state) || !isEndState(t.state)) continue;
        if (t.kind === 'run') {
          reload = true;
          if (t.state === 'done') {
            const dismiss = toastRef.current({
              body: `Video fertig: ${shortLabel(t)}`,
              autoHideDuration: 9000,
              endContent: t.job_id ? (
                <Button
                  label="Clips prüfen"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    dismiss();
                    navigate(hrefJob(t.job_id!));
                  }}
                />
              ) : undefined,
            });
          } else if (t.state === 'failed') {
            const dismiss = toastRef.current({
              type: 'error',
              body: `Video konnte nicht verarbeitet werden: ${shortLabel(t)}`,
              endContent: (
                <Button
                  label="Details"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    dismiss();
                    navigate(hrefQueue());
                  }}
                />
              ),
            });
          }
        }
      }
    }
    prev.current = new Map(d.tasks.map(t => [t.task_id, t]));
    dataRef.current = d;
    setData(d);
    if (reload) setJobsVersion(v => v + 1);
  }, []);

  const poll = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (busy.current) {
      timer.current = window.setTimeout(poll, 400);
      return;
    }
    busy.current = true;
    let failed = false;
    try {
      onData(await api<QueueData>('GET', '/api/queue'));
      setError(null);
    } catch (e) {
      failed = true;
      setError(errorText(e));
    } finally {
      busy.current = false;
    }
    const tasks = dataRef.current?.tasks || [];
    const running = tasks.some(t => t.state === 'running');
    const waiting = tasks.some(t => t.state === 'queued');
    let ms = 10000;
    if (watching.current > 0 || running) ms = 1500;
    else if (waiting) ms = dataRef.current?.paused ? 5000 : 2000;
    if (failed) ms = 5000;
    if (document.hidden) ms = Math.max(ms, 8000);
    timer.current = window.setTimeout(poll, ms);
  }, [onData]);

  const kick = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(poll, 60);
  }, [poll]);

  useEffect(() => {
    poll();
    const vis = () => {
      if (!document.hidden) kick();
    };
    document.addEventListener('visibilitychange', vis);
    return () => {
      window.clearTimeout(timer.current);
      document.removeEventListener('visibilitychange', vis);
    };
  }, [poll, kick]);

  const setWatching = useCallback(
    (on: boolean) => {
      watching.current = Math.max(0, watching.current + (on ? 1 : -1));
      if (on) kick();
    },
    [kick],
  );

  const fail = useCallback((e: unknown) => {
    toastRef.current({type: 'error', body: errorText(e)});
  }, []);

  const value = useMemo<QueueApi>(() => {
    const tasks = data?.tasks || [];
    return {
      data,
      error,
      jobsVersion,
      kick,
      setWatching,
      counts: {
        running: tasks.filter(t => t.state === 'running').length,
        waiting: tasks.filter(t => t.state === 'queued').length,
        done: tasks.filter(t => isEndState(t.state)).length,
      },
      runningOn: jobId => tasks.find(t => t.state === 'running' && t.job_id === jobId) || null,
      openTaskFor: jobId =>
        tasks.find(
          t => t.job_id === jobId && (t.kind === 'render' || t.kind === 'run') && t.state === 'running',
        ) ||
        tasks.find(t => t.job_id === jobId && (t.kind === 'render' || t.kind === 'run') && t.state === 'queued') ||
        null,
      pause: async paused => {
        try {
          const d = await api<QueueData>('POST', '/api/queue/pause', {paused});
          const running = d.tasks.some(t => t.state === 'running');
          toastRef.current({
            body: paused
              ? running
                ? 'Pausiert. Die laufende Aufgabe wird noch fertig.'
                : 'Pausiert. Nichts Neues startet.'
              : 'Fortgesetzt.',
          });
          onData(d);
        } catch (e) {
          fail(e);
        }
      },
      move: async (t, to) => {
        try {
          onData(await api<QueueData>('POST', `/api/tasks/${enc(t.task_id)}/move`, {to}));
        } catch (e) {
          fail(e);
          kick();
        }
      },
      cancel: async t => {
        try {
          const r = await api<Task>('POST', `/api/tasks/${enc(t.task_id)}/cancel`);
          toastRef.current({
            body:
              r.state === 'cancelled'
                ? 'Aus der Warteschlange genommen.'
                : 'Wird abgebrochen. Die Aufgabe stoppt nach dem aktuellen Schritt.',
          });
          kick();
          return r;
        } catch (e) {
          fail(e);
          kick();
          return null;
        }
      },
      retry: async t => {
        try {
          await api('POST', `/api/tasks/${enc(t.task_id)}/retry`);
          toastRef.current({body: 'Wieder eingereiht.'});
        } catch (e) {
          fail(e);
        }
        kick();
      },
      remove: async t => {
        try {
          await api('DELETE', `/api/tasks/${enc(t.task_id)}`);
        } catch (e) {
          fail(e);
        }
        kick();
      },
      clear: async () => {
        try {
          const r = await api<{removed: number}>('POST', '/api/queue/clear');
          toastRef.current({
            body: r.removed ? `${r.removed} ${r.removed === 1 ? 'Eintrag' : 'Einträge'} entfernt.` : 'Nichts zu entfernen.',
          });
        } catch (e) {
          fail(e);
        }
        kick();
      },
    };
  }, [data, error, jobsVersion, kick, setWatching, onData, fail]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** Re-render every second (elapsed clocks). */
export function useNow(active = true): number {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(id);
  }, [active]);
  return now;
}
