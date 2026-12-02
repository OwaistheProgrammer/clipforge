// Formatting helpers and German labels (same wording as the old review page, static/app.js).
import type {Clip, Review, Task, TaskKind} from './api';

export function fmtTime(t: number | null | undefined): string {
  if (t === null || t === undefined || Number.isNaN(t)) return '–';
  t = Math.max(0, t);
  const hh = Math.floor(t / 3600);
  const mm = Math.floor((t % 3600) / 60);
  const ss = Math.floor(t % 60);
  const p = (n: number) => String(n).padStart(2, '0');
  return hh ? `${hh}:${p(mm)}:${p(ss)}` : `${mm}:${p(ss)}`;
}

export function fmtPrecise(t: number): string {
  const whole = Math.floor(t);
  const tenth = Math.floor((t - whole) * 10 + 1e-6);
  return `${fmtTime(whole)}.${tenth}`;
}

export const fmtSec = (s: number) => `${(Math.round(s * 10) / 10).toLocaleString('de-CH')} s`;

export function fmtDuration(s: number | null | undefined): string {
  if (!s) return '–';
  const m = Math.round(s / 60);
  if (m < 1) return `${Math.round(s)} s`;
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    const today = new Date();
    const time = d.toLocaleTimeString('de-CH', {hour: '2-digit', minute: '2-digit'});
    if (d.toDateString() === today.toDateString()) return `Heute, ${time}`;
    const y = new Date(today);
    y.setDate(y.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return `Gestern, ${time}`;
    return `${d.toLocaleDateString('de-CH', {day: 'numeric', month: 'short', year: 'numeric'})}, ${time}`;
  } catch {
    return iso;
  }
}

/** "3:07" or "1:02:03" for elapsed seconds. */
export function fmtClock(sec: number): string {
  return fmtTime(Math.round(Math.max(0, sec || 0)));
}

export function fmtBytes(b: number): string {
  if (b >= 1e9) return `${(b / 1e9).toLocaleString('de-CH', {maximumFractionDigits: b >= 1e11 ? 0 : 1})} GB`;
  if (b >= 1e6) return `${Math.round(b / 1e6).toLocaleString('de-CH')} MB`;
  return `${Math.max(0, Math.round(b / 1e3)).toLocaleString('de-CH')} KB`;
}
export const fmtPercent = (part: number, whole: number) =>
  whole > 0 ? `${((100 * part) / whole).toLocaleString('de-CH', {maximumFractionDigits: part / whole < 0.1 ? 1 : 0})} %` : '–';

export const fmtFormat = (f: string) => f.replace('x', ':');
export const fmtMaxLen = (s: number) => (s >= 120 ? `${Math.round(s / 60)} min` : `${s} s`);

export function slug(s: string): string {
  return (
    (s || 'clip')
      .normalize('NFKD')
      .replace(/[̀-ͯ]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 48) || 'clip'
  );
}

export const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
export const round3 = (v: number) => Math.round(v * 1000) / 1000;

export const REVIEW_LABEL: Record<Review, string> = {
  proposed: 'Offen',
  needs_review: 'Bitte prüfen',
  accepted: 'Angenommen',
  rejected: 'Abgelehnt',
};
export const STYLE_LABEL: Record<string, string> = {default: 'Standard', clean: 'Clean', pop: 'Pop', minimal: 'Minimal'};
export const CONTENT_LABEL: Record<string, string> = {auto: 'Automatisch', talk: 'Gespräch', gameplay: 'Gameplay'};

export const LAYOUT_LABEL: Record<string, string> = {
  auto: 'Automatisch',
  crop: 'Zuschneiden auf Gesicht',
  blur: 'Unscharfer Hintergrund',
  black: 'Schwarzer Rand',
  split: 'Geteilt (2 Personen)',
  facecam: 'Facecam oben',
};
export const FORMAT_LABEL: Record<string, string> = {
  '9x16': '9:16 Hochformat',
  '4x5': '4:5',
  '1x1': '1:1 Quadrat',
  '3x4': '3:4',
  '2x3': '2:3',
  '16x9': '16:9 Quer',
  '21x9': '21:9 Kino',
};
const PART_LABEL: Record<string, string> = {
  hook: 'Einstieg',
  payoff: 'Pointe',
  standalone: 'Verständlich allein',
  emotion: 'Emotion',
  captions: 'Untertitel',
  framing: 'Bildausschnitt',
  audio: 'Ton',
  flow: 'Fluss',
  length: 'Länge',
  faces: 'Gesichter',
  boundaries: 'Schnitt',
  pace_length: 'Tempo und Länge',
  audio_visual: 'Bild und Ton',
  trend: 'Trend',
};
export const partLabel = (k: string) =>
  PART_LABEL[k] || k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, ' ');

export const needsCheck = (c: Clip) => c.review === 'needs_review' || c.quality?.status === 'needs_review';
export const isPending = (c: Clip) => c.review === 'proposed' || c.review === 'needs_review';

export const isOpenState = (s: string) => s === 'queued' || s === 'running';
export const isEndState = (s: string) => s === 'done' || s === 'failed' || s === 'cancelled';

export const KIND_LABEL: Record<TaskKind, string> = {run: 'Neues Video', render: 'Neu rendern', plate: 'Vorschau'};
export const KIND_RUN_TITLE: Record<TaskKind, string> = {
  run: 'Video wird verarbeitet',
  render: 'Clips werden neu gerendert',
  plate: 'Vorschau wird erstellt',
};

const STEP_LABEL: Record<string, string> = {
  ingest: 'Video wird geladen',
  download: 'Video wird heruntergeladen',
  probe: 'Video wird untersucht',
  audio: 'Ton wird vorbereitet',
  transcribe: 'Transkribieren (Whisper)',
  signals: 'Lachen und Reaktionen werden gesucht',
  select: 'KI wählt Momente',
  boundaries: 'Schnittpunkte werden gesetzt',
  titles: 'Titel werden geschrieben',
  cliffhanger: 'Teaser für den nächsten Teil',
  fetch_sections: 'Abschnitte werden geladen',
  sections: 'Abschnitte werden geladen',
  track: 'Gesichter werden verfolgt',
  reframe: 'Bildausschnitt wird berechnet',
  subs: 'Eingebrannte Untertitel werden geprüft',
  captions: 'Untertitel werden erstellt',
  render: 'Clips werden gerendert',
  plate: 'Vorschau wird erstellt',
  qc: 'Qualität wird geprüft',
  critic: 'KI-Kritiker schaut die Clips an',
  critic_one: 'KI-Kritiker schaut die Clips an',
  quality: 'Verbesserungsrunde',
  score: 'Noten werden berechnet',
  export: 'Export-Ordner wird erstellt',
};
// Steps that can take minutes (a cancel waits for them).
const SLOW_STEPS = new Set(['select', 'titles', 'critic', 'critic_one', 'cliffhanger', 'transcribe', 'download']);

export function humanStep(t: Pick<Task, 'step' | 'kind' | 'state'>, clipTitle?: (id: string) => string | null): string {
  const {step, kind, state} = t;
  if (!step) {
    if (state === 'queued') return 'Wartet in der Warteschlange';
    return kind === 'run' ? 'Wird vorbereitet …' : 'Startet …';
  }
  const parts = String(step).split(':');
  const clipName = (id: string) => {
    const title = clipTitle?.(id);
    return title ? `«${title}»` : id;
  };
  const base = STEP_LABEL[parts[0]] || step;
  if (parts.length >= 2) {
    if (parts[0] === 'render') return `Rendern Clip ${clipName(parts[1])}${parts[2] ? ` (${fmtFormat(parts[2])})` : ''}`;
    if (parts[0] === 'captions') return `Untertitel für Clip ${clipName(parts[1])}`;
    if (parts[0] === 'critic' && /^r\d+$/.test(parts[1])) return `${base} (Runde ${parts[1].slice(1)})`;
    if (STEP_LABEL[parts[0]] && /^c\d+/.test(parts[1])) return `${base} (Clip ${clipName(parts[1])})`;
    return `${base} – ${parts.slice(1).join(' ')}`;
  }
  return base;
}

/** What happens after "Abbrechen" on a running task. */
export function cancelNote(t: Pick<Task, 'step'>): string {
  const base = String(t.step || '').split(':')[0];
  const slow = SLOW_STEPS.has(base);
  return `Die Aufgabe stoppt nach dem aktuellen Schritt${
    slow ? ` («${STEP_LABEL[base] || base}»). Das kann einige Minuten dauern` : ''
  }. Fertige Schritte bleiben gespeichert.`;
}

export function shortLabel(t: Task): string {
  let s = String((t.kind === 'run' && t.job_title) || t.label || '').replace(/^Vorschau:\s*/, '');
  if (!s) s = KIND_LABEL[t.kind] || t.kind;
  if (t.kind === 'run' && !/^https?:/i.test(s)) s = s.split(/[\\/]/).pop() || s;
  return s.length > 70 ? `${s.slice(0, 67)}…` : s;
}

/** Links / paths from the text box: one per line, quotes removed, no doubles. */
export function parseSources(text: string): string[] {
  const out: string[] = [];
  for (const line of String(text || '').split(/\r?\n/)) {
    const v = line.trim().replace(/^"(.*)"$/, '$1').trim();
    if (v && !out.includes(v)) out.push(v);
  }
  return out;
}

export const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function lsGet(k: string): string | null {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
}
export function lsSet(k: string, v: string) {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* storage blocked */
  }
}
