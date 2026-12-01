// State of the clip editor: server data, draft with undo/redo, live ASS text, save, preview video ("plate") task.
// API: "Editor (M13)" in src/clipforge/web/API.md.
import {useCallback, useEffect, useMemo, useReducer, useRef, useState} from 'react';
import {useToast} from '@astryxdesign/core/Toast';
import {
  api,
  enc,
  errorText,
  type ApiError,
  type AssResponse,
  type ClipEdit,
  type EditorState,
  type EffectiveStyle,
  type SafeZone,
  type Task,
} from '../../lib/api';
import {isOpenState} from '../../lib/format';
import {useQueue} from '../../lib/queue';
import {canonEdit, editKey, emptyEdit, histReducer, type Hist} from './editorModel';

export interface Live {
  ass: string;
  fonts: Record<string, string>;
  fallback: string | null;
  capY: number | null;
  capDef: number | null;
  eff: EffectiveStyle;
  notes: string[];
  zone: SafeZone | null;
  assErr: string | null;
}

export interface Preset {
  style: EffectiveStyle;
  fonts: Record<string, string>;
}

const initHist = (): Hist => {
  const d = emptyEdit();
  return {draft: d, hist: [editKey(d)], hi: 0};
};

export function useEditorState(jobId: string, clipId: string) {
  const showToast = useToast();
  const q = useQueue();
  const [st, setSt] = useState<EditorState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [h, dispatch] = useReducer(histReducer, undefined, initHist);
  const [live, setLive] = useState<Live | null>(null);
  const [saving, setSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [plateTask, setPlateTask] = useState<Task | null>(null);
  const [presets, setPresets] = useState<Record<string, Preset>>({});

  const path = useCallback((tail: string) => `/api/jobs/${enc(jobId)}/clips/${enc(clipId)}/${tail}`, [jobId, clipId]);
  const draft = h.draft;
  const draftKey = editKey(draft);
  const saved = useMemo(() => canonEdit(st?.edit), [st]);
  const dirty = !!st && draftKey !== editKey(saved);

  const draftRef = useRef(draft);
  draftRef.current = draft;
  const stRef = useRef(st);
  stRef.current = st;
  const toastRef = useRef(showToast);
  toastRef.current = showToast;

  // ---------------------------------------------------------------- server data
  const assCtl = useRef({busy: false, again: false, timer: 0, assFor: ''});

  const apply = useCallback((s: EditorState) => {
    setSt(s);
    setLive({
      ass: s.ass,
      fonts: s.fonts || {},
      fallback: s.fallback_font,
      capY: s.caption_y ?? null,
      capDef: s.caption_y_default ?? null,
      eff: s.style,
      notes: s.notes || [],
      zone: s.safe_zone || null,
      assErr: null,
    });
    assCtl.current.assFor = editKey(s.edit);
  }, []);

  useEffect(() => {
    let alive = true;
    setSt(null);
    setError(null);
    setLive(null);
    api<EditorState>('GET', path('editor'))
      .then(s => {
        if (!alive) return;
        dispatch({type: 'init', edit: s.edit});
        apply(s);
      })
      .catch(e => alive && setError(errorText(e)));
    return () => {
      alive = false;
    };
  }, [path, apply]);

  /** Reload from the server and keep the draft (after times, preview, save). */
  const reload = useCallback(async () => {
    try {
      const s = await api<EditorState>('GET', path('editor'));
      apply(s);
      return s;
    } catch (e) {
      toastRef.current({type: 'error', body: errorText(e)});
      return null;
    }
  }, [path, apply]);

  // ---------------------------------------------------------------- live ASS (one request at a time, newest draft)
  const fetchRef = useRef<() => Promise<void>>(async () => {});
  const queueAss = useCallback(() => {
    const c = assCtl.current;
    if (c.busy) {
      c.again = true;
      return;
    }
    if (c.timer) return;
    c.timer = window.setTimeout(() => {
      c.timer = 0;
      fetchRef.current();
    }, 120);
  }, []);
  fetchRef.current = async () => {
    const c = assCtl.current;
    c.busy = true;
    const body = canonEdit(draftRef.current);
    const forKey = editKey(body);
    try {
      const r = await api<AssResponse>('POST', path('ass'), {edit: body});
      c.assFor = forKey;
      setLive(
        l =>
          l && {
            ...l,
            ass: r.ass,
            fonts: r.fonts || l.fonts,
            fallback: r.fallback_font || l.fallback,
            capY: 'caption_y' in r ? r.caption_y : l.capY,
            capDef: 'caption_y_default' in r ? r.caption_y_default : l.capDef,
            eff: r.style || l.eff,
            notes: r.notes || [],
            zone: 'safe_zone' in r ? r.safe_zone || null : l.zone,
            assErr: null,
          },
      );
    } catch (e) {
      setLive(l => l && {...l, assErr: errorText(e)});
    } finally {
      c.busy = false;
      if (c.again) {
        c.again = false;
        queueAss();
      }
    }
  };
  useEffect(() => {
    if (!st) return;
    if (assCtl.current.assFor !== draftKey) queueAss();
  }, [draftKey, st, queueAss]);
  useEffect(() => () => window.clearTimeout(assCtl.current.timer), []);

  // Style tiles: one ASS request per style without own settings gives the look of each style.
  const styleNames = st?.styles.join('|') || '';
  useEffect(() => {
    if (!styleNames) return;
    let alive = true;
    Promise.all(
      styleNames.split('|').map(async name => {
        try {
          const r = await api<AssResponse>('POST', path('ass'), {edit: {...canonEdit(draftRef.current), style: name, style_overrides: {}}});
          if (alive) setPresets(p => ({...p, [name]: {style: r.style, fonts: r.fonts || {}}}));
        } catch {
          /* the tile shows the name only */
        }
      }),
    );
    return () => {
      alive = false;
    };
  }, [styleNames, path]);

  // ---------------------------------------------------------------- draft + history
  const set = useCallback((mut: (d: ClipEdit) => void, opts: {commit?: boolean} = {}) => {
    dispatch({type: 'set', mut, commit: opts.commit !== false});
  }, []);
  const commit = useCallback(() => dispatch({type: 'commit'}), []);
  const undo = useCallback(() => dispatch({type: 'undo'}), []);
  const redo = useCallback(() => dispatch({type: 'redo'}), []);
  const resetAll = useCallback(() => {
    if (editKey(draftRef.current) === editKey(emptyEdit())) {
      toastRef.current({body: 'Es gelten schon die Standardwerte.'});
      return;
    }
    dispatch({type: 'set', mut: d => Object.assign(d, emptyEdit()), commit: true});
    toastRef.current({body: 'Auf Standard zurückgesetzt. Mit «Speichern» übernehmen.'});
  }, []);
  const discard = useCallback(() => dispatch({type: 'init', edit: stRef.current?.edit ?? null}), []);
  const canUndo = h.hi > 0 || draftKey !== h.hist[h.hi];
  const canRedo = h.hi < h.hist.length - 1;

  // ---------------------------------------------------------------- save
  const save = useCallback(async (): Promise<boolean> => {
    const cur = stRef.current;
    if (!cur || saving) return false;
    dispatch({type: 'commit'});
    setSaving(true);
    const body = canonEdit(draftRef.current);
    const key = editKey(body);
    try {
      const s = await api<EditorState>('PUT', path('edit'), cur.base ? {...body, base: cur.base} : body);
      apply(s);
      dispatch({type: 'adopt', edit: s.edit, ifKey: key});
      setJustSaved(true);
      toastRef.current({
        body:
          s.plate_fresh || !s.plate
            ? 'Gespeichert. Der Clip wird beim nächsten «Neu rendern» erstellt.'
            : 'Gespeichert. Für das neue Bild «Vorschau erstellen».',
      });
      setSaving(false);
      return true;
    } catch (e) {
      setSaving(false);
      const err = e as ApiError;
      toastRef.current({
        type: 'error',
        body: err.status === 409 ? `${errorText(e)} Bitte kurz warten und nochmals speichern.` : errorText(e),
      });
      return false;
    }
  }, [saving, path, apply]);

  // ---------------------------------------------------------------- preview video (plate task)
  const watch = useCallback((t: Pick<Task, 'task_id'> & Partial<Task>) => {
    setPlateTask({
      kind: 'plate',
      state: 'queued',
      step: null,
      job_id: null,
      clip_id: null,
      log: [],
      error: null,
      started: null,
      ended: null,
      ...t,
    } as Task);
  }, []);

  // A preview of this clip may already run (other tab, earlier visit).
  useEffect(() => {
    let alive = true;
    api<Task[]>('GET', '/api/tasks')
      .then(tasks => {
        const t = (tasks || []).find(x => x.kind === 'plate' && x.job_id === jobId && x.clip_id === clipId && isOpenState(x.state));
        if (alive && t) watch(t);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [jobId, clipId, watch]);

  const plateId = plateTask?.task_id;
  useEffect(() => {
    if (!plateId) return;
    let alive = true;
    let timer = 0;
    const tick = async () => {
      let next = 800;
      try {
        const t = await api<Task>('GET', `/api/tasks/${enc(plateId)}`);
        if (!alive) return;
        if (t.state === 'done') {
          await reload();
          if (!alive) return;
          setPlateTask(null);
          toastRef.current({body: 'Vorschau ist bereit.'});
          return;
        }
        if (t.state === 'failed') {
          setPlateTask(t);
          return;
        }
        if (t.state === 'cancelled') {
          setPlateTask(null);
          toastRef.current({body: 'Vorschau abgebrochen.'});
          return;
        }
        setPlateTask(t);
        next = t.state === 'queued' ? 1500 : 800;
      } catch (e) {
        if (!alive) return;
        if ((e as ApiError).status === 404) {
          setPlateTask(p => (p ? {...p, state: 'failed', error: 'Die Aufgabe ist nicht mehr bekannt (Server neu gestartet?).'} : p));
          return;
        }
      }
      timer = window.setTimeout(tick, next);
    };
    timer = window.setTimeout(tick, 400);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [plateId, reload]);

  const makePlate = useCallback(async () => {
    if (plateTask && isOpenState(plateTask.state)) return;
    if (dirty && !(await save())) return;
    try {
      const r = await api<{task_id: string}>('POST', path('plate'));
      watch({task_id: r.task_id, started: Date.now() / 1000});
      q.kick();
    } catch (e) {
      const err = e as ApiError;
      toastRef.current({
        type: 'error',
        body: err.status === 409 ? `${errorText(e)}. Die Vorschau geht, sobald sie fertig ist.` : errorText(e),
      });
    }
  }, [plateTask, dirty, save, path, watch, q]);

  const cancelPlate = useCallback(async () => {
    if (!plateTask || !isOpenState(plateTask.state)) return;
    const r = await q.cancel(plateTask);
    if (!r) return;
    if (r.state === 'cancelled') {
      setPlateTask(null);
      toastRef.current({body: 'Vorschau abgebrochen.'});
    } else setPlateTask(p => (p ? {...p, ...r} : p));
  }, [plateTask, q]);

  // Another task runs on this video: saving is refused then (the editor's own preview does not count).
  const running = q.data ? q.runningOn(jobId) : null;
  const own = !!running && running.kind === 'plate' && running.task_id === plateTask?.task_id;
  const busyBy = running && !own ? running : null;
  const busy = q.data ? !!busyBy : !!st?.busy;

  return {
    st,
    error,
    draft,
    draftKey,
    saved,
    dirty,
    live,
    set,
    commit,
    undo,
    redo,
    resetAll,
    discard,
    canUndo,
    canRedo,
    save,
    saving,
    justSaved,
    reload,
    plateTask,
    makePlate,
    cancelPlate,
    presets,
    busy,
    busyBy,
  };
}

export type EditorApi = ReturnType<typeof useEditorState>;
