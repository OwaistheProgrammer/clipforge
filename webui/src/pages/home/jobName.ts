// Short display names for videos: file name for paths, "domain · video" for links.
export function sourceName(source: string): string {
  const s = String(source || '').trim();
  if (!s) return '';
  if (/^https?:\/\//i.test(s)) {
    try {
      const u = new URL(s);
      const host = u.hostname.replace(/^(www|m)\./, '');
      const v = u.searchParams.get('v') || u.pathname.split('/').filter(Boolean).pop() || '';
      return v ? `${host} · ${v.slice(0, 24)}` : host;
    } catch {
      return s;
    }
  }
  return s.split(/[\\/]/).filter(Boolean).pop() || s;
}

// Rough progress (0-100) of a run by pipeline step, so the card bar moves.
const ORDER = [
  'ingest', 'download', 'fetch_sections', 'sections', 'probe', 'audio', 'transcribe', 'signals', 'select',
  'boundaries', 'titles', 'cliffhanger', 'track', 'reframe', 'subs', 'captions', 'render', 'qc', 'critic',
  'quality', 'score', 'export',
];
export function stepPercent(step: string | null | undefined): number {
  if (!step) return 3;
  const i = ORDER.indexOf(String(step).split(':')[0]);
  return i < 0 ? 5 : Math.min(95, Math.round(((i + 0.5) / ORDER.length) * 100));
}
