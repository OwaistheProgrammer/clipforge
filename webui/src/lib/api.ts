// HTTP API of the review server (contract: src/clipforge/web/API.md).

export type Review = 'proposed' | 'accepted' | 'rejected' | 'needs_review';
export type TaskState = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
export type TaskKind = 'run' | 'render' | 'plate';

export interface Platform {
  name: string;
  label: string;
  format: string;
  max_s: number;
  safe: {top: number; bottom: number; left: number; right: number};
}

export interface RunOptions {
  style: string;
  formats: string[];
  captions: boolean;
  hook: boolean;
  layout: string;
  platforms: string[];
  tight_cut?: boolean;
  brand?: boolean;
  brand_logo?: boolean;
  brand_outro?: boolean;
  collection?: boolean;
  hook_style?: string;
  progress_bar?: boolean;
  caption_lang?: string;
  depth?: string;
  profile?: string;
  clips?: number;
  variant?: string;
  language?: string;
  series?: boolean;
  parts?: number;
  parts_from?: string;
  parts_to?: string;
  content?: string;
}

export interface Options {
  platforms: Platform[];
  styles: string[];
  formats: string[];
  layouts: string[];
  min_s: number;
  max_s: number;
  defaults: RunOptions;
  hook_styles?: string[];
  brand?: {logo: boolean; outro: boolean};
  depth_modes?: string[];
  depth_ready?: boolean;
  contents?: string[];
  parts_choices?: number[];
}

export interface JobSummary {
  job_id: string;
  title: string;
  source: string;
  created_at: string;
  duration_s: number;
  language: string;
  mode: string;
  clips: number;
  moments: number;
  pending: number;
  thumb: string | null;
  state: 'done' | 'selected' | 'running' | 'failed' | string;
}

export interface Quality {
  status: 'pass' | 'needs_review';
  total: number;
  parts: Record<string, number>;
  issues: string[];
  rounds: number;
}

export interface Clip {
  clip_id: string;
  candidate_id: string;
  title: string;
  reason: string;
  score: number;
  start: number;
  end: number;
  ai_start: number;
  ai_end: number;
  duration_s: number;
  review: Review;
  edited: boolean;
  rendered: boolean;
  video: string | null;
  videos: Record<string, string>;
  thumb: string | null;
  quality: Quality | null;
  series: {id: string; part: number; parts: number} | null;
  platforms: Record<string, string>;
  platform_issues: string[];
  posts: Record<string, Post>;
  covers: Record<string, string>;
  origin: 'ai' | 'user';
}

export interface Post {
  title: string;
  description: string;
  tags: string[];
  source: 'llm' | 'fallback' | string;
}

/** Share (0-1) of each side covered by the app's buttons and texts. */
export interface SafeZone {
  top: number;
  bottom: number;
  left: number;
  right: number;
  platforms?: string[];
}

export interface Moment {
  id: string;
  title: string;
  reason: string;
  score: number;
  start: number;
  end: number;
  thumb: string | null;
}

export interface Collection {
  title: string;
  video: string;
  videos: Record<string, string>;
  url: string | null;
  urls: Record<string, string | null>;
  duration_s: number;
  llm: boolean;
  chapters: {clip_id: string; title: string}[];
}

export interface Job {
  job_id: string;
  title: string;
  source: string;
  duration_s: number;
  language: string;
  mode: string;
  content?: {kind: 'talk' | 'gameplay'; silent: boolean; wpm: number; why: string} | null;
  heatmap: {start: number; end: number; value: number}[];
  options: Partial<RunOptions>;
  safe_zones: Record<string, SafeZone>;
  kits: Record<string, string>;
  platforms: Platform[];
  options_known: boolean;
  dirty: boolean;
  busy: boolean;
  collection: Collection | null;
  clips: Clip[];
  moments: Moment[];
  warnings: string[];
  storage?: StorageState;
}

/** Copy of the finished clips in the storage folder (e.g. Google Drive), config/local.toml [paths] copy_to. */
export interface StorageState {
  configured: boolean;
  ready: boolean;
  folder: string | null;
  copied_at: number | null;
}

export interface Word {
  start: number;
  end: number;
  w: string;
  orig: string | null;
}

export interface Task {
  task_id: string;
  kind: TaskKind;
  label?: string;
  state: TaskState;
  position?: number | null;
  step: string | null;
  job_id: string | null;
  job_title?: string | null;
  clip_id: string | null;
  log: string[];
  error: string | null;
  note?: string | null;
  cancel?: boolean;
  created?: number;
  started: number | null;
  ended: number | null;
}

export interface QueueData {
  paused: boolean;
  tasks: Task[];
}

export interface Provider {
  name: string;
  label: string;
  kind: string;
  local: boolean;
  key_env: string | null;
  key_set: boolean | null;
  key_url: string | null;
  model: string;
  base_url: string;
}

export interface WhisperChoice {
  name: string;
  label: string;
  key_env: string | null;
  key_set: boolean | null;
  key_url?: string | null;
  model?: string;
}

export interface SettingsData {
  llm: {provider: string; model: string; base_url: string};
  transcribe: {provider: string; model: string};
  profile: string;
  data_dir: string;
  data_dir_running: string;
  restart_needed: boolean;
  local_file: string;
  local_exists: boolean;
  providers: Provider[];
  whisper: WhisperChoice[];
  hardware: {
    cpu_cores?: number;
    ram_gb?: number;
    ffmpeg?: boolean;
    encoders?: string[];
    openvino?: string[];
    nvidia?: boolean;
    fonts_extra?: number;
  };
  advice: string[];
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function api<T = unknown>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: body !== undefined ? {'Content-Type': 'application/json'} : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError('Keine Verbindung zum ClipForge-Server. Läuft «clipforge ui» noch?', 0);
  }
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    let msg: unknown = (data as {detail?: unknown} | null)?.detail;
    if (Array.isArray(msg)) {
      msg = msg.map(d => (d as {msg?: string}).msg || JSON.stringify(d)).join(' · ');
    }
    if (!msg) {
      msg = res.status === 404 ? 'Nicht gefunden.' : `Unerwarteter Fehler (${res.status}).`;
    }
    throw new ApiError(String(msg), res.status);
  }
  return data as T;
}

export const enc = encodeURIComponent;

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// ---------------------------------------------------------------- editor (M13)

export interface StyleOverrides {
  font_size?: number;
  position_y?: number;
  outline?: number;
  words_per_line?: number;
  primary?: string;
  highlight?: string;
  outline_color?: string;
  keywords_color?: string;
  uppercase?: boolean;
}

/** What the person set for one clip (null / missing = as the run options say). Sent as is by PUT. */
export interface ClipEdit {
  style: string | null;
  style_overrides: StyleOverrides;
  layout: string | null;
  crop_x: number | null;
  hook: boolean | null;
  captions: boolean | null;
  cliff_text: string | null;
  hook_text: string | null;
  label_text: string | null;
  cliff_next: string | null;
  progress_bar: boolean | null;
}

export interface EffectiveStyle extends StyleOverrides {
  name: string;
  font: string;
}

export interface EditorState {
  clip: Clip;
  edit: Partial<ClipEdit> | null;
  base?: unknown;
  style: EffectiveStyle;
  styles: string[];
  layouts: string[];
  run: {style: string; layout: string; hook: boolean; captions: boolean};
  format: string;
  width: number;
  height: number;
  safe_zone: SafeZone | null;
  limits: [number, number];
  plate: string | null;
  plate_fresh: boolean;
  ass: string;
  notes: string[];
  fonts: Record<string, string>;
  fallback_font: string | null;
  caption_y: number | null;
  caption_y_default: number | null;
  resolved_layout: string | null;
  layout_note: string | null;
  cliff: {auto: string; next: string; mode: string; seconds: number} | null;
  texts?: {hook: string; label: string | null; progress_bar: boolean};
  busy: boolean;
}

export interface AssResponse {
  ass: string;
  notes: string[];
  style: EffectiveStyle;
  fonts: Record<string, string>;
  fallback_font: string | null;
  safe_zone: SafeZone | null;
  caption_y: number | null;
  caption_y_default: number | null;
}

export interface Template {
  id: string;
  name: string;
  edit: Partial<ClipEdit>;
}

// ---------------------------------------------------------------- upload

export interface UploadAnswer {
  path: string;
  name: string;
  size: number;
  existing: boolean;
}

export const UPLOAD_ACCEPT = '.mp4,.mkv,.mov,.webm,.avi,.flv,.ts,.m4v,.mp3,.wav,.m4a';
export const UPLOAD_HINT = 'MP4, MKV, MOV, WEBM, AVI, FLV, TS, M4V, MP3, WAV, M4A';

// Upload with progress (fetch cannot report upload progress). Abort with the signal.
export function uploadFile(
  file: File,
  onProgress: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<UploadAnswer> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `/api/upload?name=${enc(file.name)}&size=${file.size}`);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = e => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let data: {detail?: unknown} | null = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        data = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && data) {
        resolve(data as unknown as UploadAnswer);
        return;
      }
      const d = data?.detail;
      const msg = typeof d === 'string' && d ? d : `Hochladen fehlgeschlagen (${xhr.status}).`;
      reject(new ApiError(msg, xhr.status));
    };
    xhr.onerror = () => reject(new ApiError('Keine Verbindung zum ClipForge-Server.', 0));
    xhr.onabort = () => reject(new ApiError('Abgebrochen.', -1));
    if (signal) {
      if (signal.aborted) {
        reject(new ApiError('Abgebrochen.', -1));
        return;
      }
      signal.addEventListener('abort', () => xhr.abort(), {once: true});
    }
    xhr.send(file);
  });
}

// ---------------------------------------------------------------- trend radar

export interface RadarChannel {
  platform: 'youtube' | 'twitch';
  key: string;
  url: string;
  name?: string;
  channel_id?: string;
  error?: string | null;
}

export interface RadarHit {
  key: string;
  platform: string;
  channel: string;
  channel_key: string;
  id: string;
  url: string;
  title: string;
  views: number;
  score: number | null;
  age_h: number;
  published: number;
  duration: number | null;
  found: number;
  status: 'new' | 'queued' | 'skipped' | 'error';
  note: string | null;
  category: string | null;
  task_id?: string;
  keyword?: string;
  type?: RadarType;
}

export type RadarType = 'video' | 'short' | 'vod';

export interface RadarKeyword {
  q: string;
  types: RadarType[];
  min_s: number | null;
  max_s: number | null;
  error?: string | null;
}

export interface RadarNewVideo {
  key: string;
  platform: string;
  channel: string;
  channel_key: string;
  id: string;
  url: string;
  title: string;
  views: number;
  score: number | null;
  age_h: number;
  duration: number | null;
  short: boolean;
}

export interface RadarResult {
  key: string;
  platform: string;
  id: string;
  url: string;
  title: string;
  channel: string;
  channel_url: string | null;
  views: number;
  vph: number;
  likes?: number | null;
  comments?: number | null;
  duration: number | null;
  published: number;
  age_h: number;
  thumb: string | null;
  type: RadarType;
  score: number | null;
  status: string | null;
}

export interface RadarSearch {
  q: string;
  types: RadarType[];
  min_s: number | null;
  max_s: number | null;
  platforms: string[];
  results: RadarResult[];
  total: number;
  errors: Record<string, string>;
  searched_at: number;
  saved: boolean;
  min_score: number;
}

export interface SocialView {
  login_open: string | null;
  platforms: {key: string; name: string; logged_in: boolean; search: boolean; since: number | null; error: string | null}[];
}

export const getSocial = () => api<SocialView>('GET', '/api/social');
export const socialLogin = (platform: string) => api<SocialView>('POST', `/api/social/${encodeURIComponent(platform)}/login`, {});
export const socialLoginCancel = () => api<SocialView>('POST', '/api/social/login/cancel', {});
export const socialLogout = (platform: string) => api<SocialView>('POST', `/api/social/${encodeURIComponent(platform)}/logout`, {});

// «Posten»: upload a clip in the logged-in browser window (only after the person's click)
export interface UploadTarget {
  name: string;
  label: string;
  network: string;
  network_name: string;
  logged_in: boolean;
  title: boolean;
}
export interface UploadTask {
  id: string;
  job_id: string;
  clip_id: string;
  target: string;
  network: string;
  status: 'running' | 'done' | 'error';
  step: string;
  url: string | null;
  error: string | null;
  post: Post | null;
}
export interface UploadView {
  targets: UploadTarget[];
  running: UploadTask | null;
  login_open: string | null;
}
export const getUpload = () => api<UploadView>('GET', '/api/upload');
export const getUploadTask = (id: string) => api<UploadTask>('GET', `/api/upload/${encodeURIComponent(id)}`);
export const uploadClip = (jobId: string, clipId: string, body: {target: string; title: string; description: string; tags: string[]}) =>
  api<UploadTask>('POST', `/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/upload`, body);

export interface RadarView {
  enabled: boolean;
  auto_queue: boolean;
  min_score: number;
  interval_min: number;
  max_per_day: number;
  queued_today: number;
  last_check: number | null;
  options: Record<string, unknown>;
  channels: RadarChannel[];
  hits: RadarHit[];
  keywords: RadarKeyword[];
  search_platforms: string[];
  social: SocialView | null;
  new_videos: RadarNewVideo[];
}

export const getRadar = () => api<RadarView>('GET', '/api/radar');
export const setRadar = (body: {
  add?: string[];
  remove?: string[];
  enabled?: boolean;
  add_keywords?: Omit<RadarKeyword, 'error'>[];
  remove_keywords?: string[];
}) =>
  api<RadarView>('POST', '/api/radar', body);
export const checkRadar = () => api<RadarView & {found: number}>('POST', '/api/radar/check', {});
export const queueRadarHit = (key: string) => api<RadarHit>('POST', '/api/radar/queue', {key});

export interface ChannelVideo {
  id: string;
  title: string;
  url: string;
  duration: number | null;
  views: number | null;
  published: number | null;
  thumb: string | null;
  short: boolean;
  live: boolean;
  score: number | null;
  status: string | null;
  job: boolean;
}

export interface ChannelVideos {
  channel: {key: string; name: string; platform: string; url: string};
  tab: string;
  tabs: string[];
  page: number;
  videos: ChannelVideo[];
  more: boolean;
}

export const getChannelVideos = (channel: string, tab: string, page: number) =>
  api<ChannelVideos>('GET', `/api/radar/videos?channel=${encodeURIComponent(channel)}&tab=${encodeURIComponent(tab)}&page=${page}`);
export const queueRadarVideo = (url: string, video?: RadarResult) =>
  api<{task_id: string}>('POST', '/api/radar/videos/queue', video ? {url, video} : {url});
export const searchRadar = (p: {
  q: string;
  types: string[];
  min_s?: number | null;
  max_s?: number | null;
  fresh?: boolean;
  sort?: string;
  period?: string;
  min_views?: number | null;
  platforms?: string[];
}) => {
  const qs = new URLSearchParams({q: p.q, types: p.types.join(',')});
  if (p.sort) qs.set('sort', p.sort);
  if (p.period) qs.set('period', p.period);
  if (p.min_views) qs.set('min_views', String(p.min_views));
  if (p.platforms?.length) qs.set('platforms', p.platforms.join(','));
  if (p.min_s) qs.set('min_s', String(p.min_s));
  if (p.max_s) qs.set('max_s', String(p.max_s));
  if (p.fresh) qs.set('fresh', 'true');
  return api<RadarSearch>('GET', `/api/radar/search?${qs}`);
};

// ---------------------------------------------------------------- posted clips (M17)

export interface PostStat {
  t: number;
  day: number;
  mark?: number | null;
  views: number | null;
  likes: number | null;
  comments: number | null;
  manual: boolean;
}

export interface Post {
  id: string;
  job_id: string;
  clip_id: string;
  candidate_id: string | null;
  platform: 'youtube' | 'tiktok' | 'instagram' | 'x' | 'twitch' | 'kick';
  url: string;
  added: number;
  stats: PostStat[];
  error: string | null;
}

export const getPosts = (jobId: string) =>
  api<{posts: Post[]; stats_days: number[]}>('GET', `/api/posts?job=${encodeURIComponent(jobId)}`);
export const addPost = (jobId: string, clipId: string, url: string) =>
  api<Post>('POST', '/api/posts', {job_id: jobId, clip_id: clipId, url});
export const deletePost = (id: string) => api<{ok: boolean}>('DELETE', `/api/posts/${encodeURIComponent(id)}`);
export const setPostStats = (id: string, stats: {views: number; likes?: number; comments?: number}) =>
  api<Post>('POST', `/api/posts/${encodeURIComponent(id)}/stats`, stats);
export const refreshPost = (id: string) => api<Post>('POST', `/api/posts/${encodeURIComponent(id)}/refresh`, {});

// ---------------------------------------------------------------- self-learning

export interface LearnInfo {
  labels: number;
  liked: number;
  not_liked: number;
  jobs: number;
  posts: number;
  posts_with_views: number;
  trims: number;
  edits: number;
  min_labels: number;
  min_jobs: number;
}

export interface LearnSuggestion {
  key: string;
  current: unknown;
  proposed: unknown;
  title: string;
  why: string;
  metric: Record<string, unknown>;
  is_applied: boolean;
}

export interface LearnView {
  info: LearnInfo;
  suggestions: LearnSuggestion[];
  applied: Record<string, {value: unknown; default: unknown}>;
  created: number;
}

export type StorageDisk = {
  root: string;
  kind: 'local' | 'cloud';
  total: number | null;
  used: number | null;
  free: number | null;
  clipforge: number;
};
export type StorageLocation = {
  id: string;
  label: string;
  kind: 'local' | 'cloud';
  path: string;
  bytes: number;
  files: number;
  note: string;
  disk: string | null;
  ready?: boolean;
  parts: {label: string; path: string; bytes: number; files: number}[];
};
export type StorageUsage = {
  measured_at: number;
  seconds: number;
  locations: StorageLocation[];
  disks: StorageDisk[];
  total_local: number;
  total_cloud: number;
};
export const getStorageUsage = (fresh = false) =>
  api<StorageUsage>('GET', `/api/storage/usage${fresh ? '?fresh=true' : ''}`);
export const openStorageFolder = (path: string) => api<{ok: boolean}>('POST', '/api/storage/open', {path});

export const getLearn = () => api<LearnView>('GET', '/api/learn');
export const applyLearn = (keys: string[]) => api<LearnView>('POST', '/api/learn/apply', {keys});
export const resetLearn = (keys?: string[]) => api<LearnView>('POST', '/api/learn/reset', keys ? {keys} : {});
