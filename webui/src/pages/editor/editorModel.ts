// Pure helpers of the clip editor: the edit (what the person set), its normal form and the history reducer.
import type {ClipEdit} from '../../lib/api';

export const emptyEdit = (): ClipEdit => ({
  style: null,
  style_overrides: {},
  layout: null,
  crop_x: null,
  hook: null,
  captions: null,
  cliff_text: null,
  hook_text: null,
  label_text: null,
  cliff_next: null,
  progress_bar: null,
});

/** Normalised copy of an edit (stable key order, no undefined). The server gets exactly this shape. */
export function canonEdit(e: Partial<ClipEdit> | null | undefined): ClipEdit {
  const src = e || {};
  const so = (src.style_overrides || {}) as Record<string, unknown>;
  const out = emptyEdit();
  out.style = src.style ?? null;
  out.layout = src.layout ?? null;
  out.crop_x = src.crop_x ?? null;
  out.hook = src.hook ?? null;
  out.captions = src.captions ?? null;
  out.cliff_text = src.cliff_text ?? null;
  out.hook_text = src.hook_text ?? null;
  out.label_text = src.label_text ?? null;
  out.cliff_next = src.cliff_next ?? null;
  out.progress_bar = src.progress_bar ?? null;
  const sorted: Record<string, unknown> = {};
  for (const k of Object.keys(so).sort()) if (so[k] !== null && so[k] !== undefined) sorted[k] = so[k];
  out.style_overrides = sorted as ClipEdit['style_overrides'];
  return out;
}

export const editKey = (e: Partial<ClipEdit> | null | undefined) => JSON.stringify(canonEdit(e));

// ---------------------------------------------------------------- history (undo / redo)

export interface Hist {
  draft: ClipEdit;
  hist: string[];
  hi: number;
}

export type HistAction =
  | {type: 'init'; edit: Partial<ClipEdit> | null}
  | {type: 'set'; mut: (d: ClipEdit) => void; commit: boolean}
  | {type: 'commit'}
  | {type: 'undo'}
  | {type: 'redo'}
  | {type: 'adopt'; edit: Partial<ClipEdit> | null; ifKey: string};

const MAX_HIST = 150;

function commitState(s: Hist): Hist {
  const k = editKey(s.draft);
  if (s.hist[s.hi] === k) return s;
  let hist = [...s.hist.slice(0, s.hi + 1), k];
  if (hist.length > MAX_HIST) hist = hist.slice(hist.length - MAX_HIST);
  return {...s, hist, hi: hist.length - 1};
}

export function histReducer(s: Hist, a: HistAction): Hist {
  switch (a.type) {
    case 'init': {
      const draft = canonEdit(a.edit);
      return {draft, hist: [editKey(draft)], hi: 0};
    }
    case 'set': {
      const d = canonEdit(s.draft);
      a.mut(d);
      const next = {...s, draft: canonEdit(d)};
      return a.commit ? commitState(next) : next;
    }
    case 'commit':
      return commitState(s);
    case 'undo': {
      const c = commitState(s);
      if (c.hi <= 0) return c;
      const hi = c.hi - 1;
      return {...c, hi, draft: canonEdit(JSON.parse(c.hist[hi]))};
    }
    case 'redo': {
      if (s.hi >= s.hist.length - 1) return s;
      const hi = s.hi + 1;
      return {...s, hi, draft: canonEdit(JSON.parse(s.hist[hi]))};
    }
    case 'adopt': {
      // After saving: take the server's normal form, unless the person changed something meanwhile.
      if (editKey(s.draft) !== a.ifKey) return s;
      const draft = canonEdit(a.edit);
      const hist = [...s.hist];
      hist[s.hi] = editKey(draft);
      return {...s, draft, hist};
    }
    default:
      return s;
  }
}

export const LAYOUT_HINT: Record<string, string> = {
  auto: 'ClipForge wählt je nach Gesichtern.',
  crop: 'Ausschnitt folgt dem Gesicht.',
  blur: 'Ganzes Bild, Rand unscharf.',
  black: 'Ganzes Bild, schwarzer Rand.',
  split: 'Zwei Personen übereinander.',
  facecam: 'Gesicht oben, Inhalt unten.',
};
export const LAYOUT_SHORT: Record<string, string> = {
  crop: 'Zuschnitt',
  blur: 'unscharfer Rand',
  black: 'schwarzer Rand',
  split: 'geteilt',
  facecam: 'Facecam',
};
export const STYLE_ORDER = ['default', 'clean', 'pop', 'minimal'];
