// German names for AI providers, transcription and hardware (the presets in config/llm.toml carry English labels).
import type {Provider, SettingsData} from './api';

export const PROVIDER_DE: Record<string, [string, string]> = {
  '': ['Standard', 'Ollama auf diesem Computer, mit den Werten aus profiles.toml (wie bisher).'],
  ollama: ['Ollama', 'Läuft auf diesem Computer. Das Standard-Modell braucht ca. 24 GB RAM.'],
  lmstudio: ['LM Studio', 'Lokales Programm mit eigenem Server. Dort zuerst ein Modell laden.'],
  llamacpp: ['llama.cpp-Server', 'Lokaler Server für GGUF-Modelle.'],
  vllm: ['vLLM', 'Auf diesem Computer oder einem eigenen Server.'],
  openai: ['OpenAI', 'ChatGPT-Modelle. Kostenpflichtig.'],
  openrouter: ['OpenRouter', 'Viele Modelle mit einem einzigen Schlüssel.'],
  groq: ['Groq', 'Sehr schnelle Open-Source-Modelle. Gratis-Stufe.'],
  anthropic: ['Claude (Anthropic)', 'Sehr gute Auswahl. Kostenpflichtig.'],
  gemini: ['Gemini (Google)', 'Gute Modelle mit Gratis-Stufe.'],
  custom: ['Anderer Server', 'Jeder Server, der wie OpenAI antwortet.'],
};

export const WHISPER_DE: Record<string, [string, string]> = {
  local: ['Lokal', 'Whisper auf diesem Computer. Gratis, der Ton bleibt hier.'],
  groq: ['Groq Whisper', 'Sehr schnell. Gratis-Stufe.'],
  openai: ['OpenAI Whisper', 'Kostenpflichtig.'],
};

export const ENCODER_DE: Record<string, string> = {
  h264_qsv: 'Intel Quick Sync',
  hevc_qsv: 'Intel Quick Sync (HEVC)',
  av1_qsv: 'Intel Quick Sync (AV1)',
  h264_nvenc: 'NVIDIA NVENC',
  hevc_nvenc: 'NVIDIA NVENC (HEVC)',
  h264_amf: 'AMD AMF',
  hevc_amf: 'AMD AMF (HEVC)',
  h264_mf: 'Windows Media Foundation',
  h264_videotoolbox: 'Apple VideoToolbox',
  libx264: 'CPU (x264)',
};

export const PROFILE_DE: [string, string][] = [
  ['', 'Standard'],
  ['fast', 'Schnell'],
  ['balanced', 'Ausgewogen'],
  ['quality', 'Beste Qualität'],
];

export const STD_PROVIDER: Provider = {
  name: '',
  label: 'Standard',
  kind: 'ollama',
  local: true,
  key_env: null,
  key_set: null,
  key_url: null,
  model: '',
  base_url: '',
};

export const provName = (p: Provider) => (PROVIDER_DE[p.name] || [p.label || p.name])[0];
export const provDesc = (p: Provider) => (PROVIDER_DE[p.name] || ['', ''])[1];
export const needsServer = (p: Provider | null | undefined) => !!p && (p.name === 'custom' || (p.kind === 'openai' && p.local));
export const needsKey = (p: Provider | null | undefined) => !!p && !!p.key_env && !p.local;

/** Short "which AI" text, e.g. "Claude (Anthropic)", "Cloud". */
export function llmSummary(d: SettingsData): {name: string; where: string; model?: string} {
  const p = (d.llm.provider && d.providers.find(x => x.name === d.llm.provider)) || STD_PROVIDER;
  if (!p.name) return {name: 'Ollama', where: 'lokal'};
  return {name: provName(p), where: p.local ? 'lokal' : 'Cloud', model: d.llm.model || p.model};
}
