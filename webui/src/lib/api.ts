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
}

export interface Options {
  platforms: Platform[];
  styles: string[];
  formats: string[];
  layouts: string[];
  min_s: number;
  max_s: number;
  defaults: RunOptions;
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
  origin: 'ai' | 'user';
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

export interface Job {
  job_id: string;
  title: string;
  source: string;
  duration_s: number;
  language: string;
  mode: string;
  heatmap: {start: number; end: number; value: number}[];
  options: Partial<RunOptions>;
  safe_zones: Record<string, unknown>;
  platforms: Platform[];
  options_known: boolean;
  dirty: boolean;
  busy: boolean;
  clips: Clip[];
  moments: Moment[];
  warnings: string[];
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
