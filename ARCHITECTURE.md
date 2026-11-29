# ARCHITECTURE.md – ClipForge

Stand: 2026-11-27, Entwurf zur Freigabe

## 1. Überblick

```
Eingabe (Datei/URL)
  │
  ▼
[ingest] → [probe] → [audio] → [transcribe] → [signals] → [select] → [boundaries]
                                                                         │
       ┌─────────────────────────────────────────────────────────────────┘
       ▼
[fetch_sections]* → [track] → [reframe] → [style] → [captions] → [render] → [qc] → [score] → [export]
  * nur Modus B
```

- **Kern:** Python-Paket `clipforge` mit einem Modul pro Stufe.
- **Bedienung:** CLI (`clipforge run ...`). Die Prüfliste (M10) ist eine eigene Weboberfläche mit FastAPI (`clipforge ui`), der Web-Editor kommt ab M13, Warteschlange und Backend ab M14. Alle Oberflächen rufen denselben Kern auf.
- **Zeitachse:** Alle JSON-Dateien rechnen in **Quellzeit** (Sekunden ab Anfang des Originalvideos). Erst `render` rechnet in Clip-Zeit oder Abschnittszeit um.
- **Daten:** Ein Ordner pro Job mit `manifest.json`, darin eine JSON-Datei pro Stufe.
- **Regel:** Eine Stufe liest nur Dateien aus dem Job-Ordner und schreibt nur ihre eigene Ausgabe. Es gibt keine versteckten globalen Zustände.

## 2. Technik-Stack
| Bereich | Wahl |
|---|---|
| Sprache | Python 3.12 (uv, eigenes venv) |
| Datenmodelle | Pydantic v2 (jede JSON-Datei hat ein Modell und `schema_version`) |
| Konfiguration | TOML (`config/*.toml`), Stile als JSON |
| Video | FFmpeg/ffprobe als externes Programm (nur Argumentlisten) |
| Download | yt-dlp als Python-Bibliothek + Deno |
| Transkript | faster-whisper (CPU) oder OpenVINO GenAI (GPU/NPU) hinter einer Schnittstelle |
| Gesichter | MediaPipe Face Detector, optional YuNet über OpenVINO |
| Szenen | PySceneDetect |
| LLM | OpenAI-kompatible HTTP-API (`base_url`, `model`, `api_key` aus der Konfiguration) |
| Tests | pytest |

## 3. Ordnerstruktur (Repo)
```
clipping/
├─ src/clipforge/
│  ├─ cli.py              # Einstieg: clipforge run / stage / clean / bench
│  ├─ config.py           # lädt config/*.toml + .env
│  ├─ models.py           # Pydantic-Modelle aller JSON-Dateien
│  ├─ jobs.py             # Job-Ordner, Manifest, Cache-Schlüssel
│  ├─ devices.py          # Gerätewahl CPU/GPU/NPU + Fallback
│  ├─ tools.py            # sichere Aufrufe von ffmpeg/ffprobe
│  ├─ llm/                # client.py (OpenAI-kompatibel), prompts.py
│  └─ stages/             # ingest.py, probe.py, audio.py, transcribe.py, signals.py,
│                         # select.py, boundaries.py, fetch_sections.py, track.py,
│                         # reframe.py, style.py, captions.py, render.py, qc.py,
│                         # score.py, export.py
├─ prompts/               # select_v1.md, score_v1.md, critic_v1.md (versioniert)
├─ config/                # default.toml, profiles.toml, platforms.toml, devices.toml
├─ styles/                # default.json, gaming.json, podcast.json
├─ assets/fonts/          # nur OFL-Schriften + Lizenzdateien
├─ tests/                 # Unit-Tests + kleine Testdateien
├─ benchmarks/            # Tempotest-Skripte
├─ eval/                  # golden_set.toml, evaluate.py
├─ data/                  # (gitignored) Standard-Datenordner, konfigurierbar
├─ SPEC.md  ARCHITECTURE.md  ROADMAP.md  RISKS.md  RESEARCH.md
├─ BENCHMARKS.md  CLAUDE.md  pyproject.toml  uv.lock  .env.example
```

## 4. Job-Ordner, Manifest und Cache
```
<data_dir>/jobs/<job_id>/
├─ manifest.json
├─ source/            # Originaldatei (CFR) oder Abschnitte sec_*.mp4 (Modus B)
├─ work/              # audio.wav (16 kHz mono), proxy.mp4 (720p, 5 fps, nur Modus A)
├─ source.json  probe.json  transcript.json  signals.json
├─ candidates.json  plan.json          # Listen für den ganzen Job
├─ clips/<clip_id>/   # alles pro Clip: tracks.json, reframe.json, style.json,
│                     # captions.ass, captions.srt, clip_9x16.mp4, qc.json, score.json
├─ corrections.jsonl
└─ logs/              # llm/*.json (jede Anfrage + Antwort), stage-Logs
```

**manifest.json**
```json
{
  "schema_version": 1,
  "job_id": "20261127-1432-a1b2c3",
  "created_at": "2026-11-27T14:32:00+01:00",
  "source": {"kind": "url", "value": "https://www.youtube.com/watch?v=...", "platform": "youtube"},
  "profile": "balanced",
  "mode": "A",
  "stages": {
    "transcribe": {"status": "done", "version": "1", "cache_key": "sha256:...", "output": "transcript.json",
                   "device": "CPU", "duration_s": 312.4, "warnings": []}
  }
}
```

**Cache-Regel:** `cache_key = sha256(stufenname + stufenversion + eingabe-schlüssel + relevante parameter)`. Stimmt der Schlüssel im Manifest, wird die Stufe übersprungen.
- **Eingabe-Schlüssel der Quelle:** Grosse Videos werden nicht gehasht. Für Dateien gilt `pfad + grösse + änderungszeit`, für URLs `video_id + format_id`. Kleine JSON-Dateien werden normal gehasht.
- **Parameter im Schlüssel:** Whisper-Modell, `compute_type` und Gerät, LLM-Modell und `prompt_version`, Stil-Hash, Hash der Schriftdateien, FFmpeg-Version.
- **Pro Clip:** Die Clip-Stufen (track bis score) bilden ihren Schlüssel nur aus **ihrem eigenen Eintrag** in `plan.json` und ihren eigenen Dateien. Ändert sich ein Clip, wird nur er neu berechnet und gerendert.

**Aufräumen:** `clipforge clean` löscht `work/` und `source/` von Jobs, die älter als N Tage sind (konfigurierbar). JSON-Dateien und fertige Clips bleiben.

## 5. Stufen mit Ein- und Ausgaben

| Stufe | Eingabe | Ausgabe | Gerät |
|---|---|---|---|
| ingest | Pfad/URL | `source.json`, `source/` (VFR wird zu CFR umgewandelt) | – |
| probe | Quelle | `probe.json` (Dauer, fps, Auflösung, Spuren, yt-dlp-Info inkl. `heatmap`) | – |
| audio | Quelle | `work/audio.wav`, `work/proxy.mp4` (720p, 5 fps) | CPU |
| transcribe | audio.wav | `transcript.json` | CPU/GPU/NPU |
| signals | audio, proxy, probe | `signals.json` | CPU |
| select | transcript, signals | `candidates.json` | LLM |
| boundaries | candidates, transcript | `plan.json` | CPU |
| fetch_sections | plan (Modus B) | `source/sec_*.mp4` | – |
| track | proxy (A) oder Abschnitt (B), Clip-Eintrag | `clips/*/tracks.json` | CPU/GPU/NPU |
| reframe | tracks, Clip-Eintrag, Formate | `clips/*/reframe.json` | CPU |
| style | candidates, tracks, Stilvorlagen | `clips/*/style.json` | LLM (später) |
| captions | transcript, plan, style | `captions.ass`, `captions.srt` | CPU |
| render | Quelle, reframe, ass | `clip_<format>.mp4` | QSV/CPU |
| qc | Clip, alle JSONs | `qc.json` | CPU + LLM |
| score | transcript-Ausschnitt, signals | `score.json` | LLM |
| export | alles | `export/` + `results.json` | – |

**Modus B und die Zeitachse:** yt-dlp schneidet Abschnitte an Keyframes, deshalb beginnt ein Abschnitt oft etwas früher als gewünscht. Nach dem Download misst ffprobe den echten Start, und `source.json` speichert pro Abschnitt `{"file": "sec_01.mp4", "offset_s": 751.87, "duration_s": 160.2}`. Signale und Transkript stammen in Modus B aus dem Audio der ganzen Quelle, Gesichter aus dem Abschnitt. Zieht der Nutzer eine Grenze über den Puffer hinaus, lädt `fetch_sections` nach.

Die Beispiele zeigen den Endausbau. Felder, die erst später dazukommen, sind mit dem Meilenstein markiert.

**transcript.json** (Segmente = Satz-/Pausen-Einheiten, nicht die rohen Whisper-Segmente)
```json
{"schema_version": 1, "language": "de", "language_probability": 0.97,
 "model": "large-v3-turbo", "compute_type": "int8", "device": "CPU",
 "segments": [{"id": 0, "start": 0.00, "end": 4.20, "text": "Hallo zusammen ...",
   "words": [{"w": "Hallo", "start": 0.10, "end": 0.42, "p": 0.98}]}]}
```

**signals.json** (ab M4, Zeitraster 1 s, Werte 0–1, `null` = nicht verfügbar)
```json
{"schema_version": 1, "step_s": 1.0,
 "heatmap": {"available": true, "values": [0.1, 0.12]},
 "loudness": [0.3, 0.5], "laughter": [0.0, 0.8],
 "scene_cuts": [12.4, 57.9],
 "chat_rate": null,
 "twitch_clips": [{"vod_offset": 3600, "duration": 30, "view_count": 1520}]}
```

**candidates.json** (das LLM liefert nur Segment-IDs, der Code ergänzt die Zeiten. In M1 nur `start_seg`/`end_seg`, `title`, `reason`, `score`. Kontext/Höhepunkt/Varianten ab M5)
```json
{"schema_version": 1, "prompt_version": "select_v1", "model": "qwen3.6-35b-a3b",
 "candidates": [{"id": "c1", "title": "Er verliert alles in 3 Sekunden",
   "context_start_seg": 41, "peak_seg": 44, "end_seg": 47,
   "variants": {"short": [43, 46], "medium": [41, 47], "long": [38, 49]},
   "reason": "Klare Frage am Anfang, überraschende Antwort, Lachen danach.",
   "confidence": 0.72, "signal_score": 0.64}]}
```

**plan.json** (exakte Zeiten nach dem Einrasten)
```json
{"schema_version": 1, "clips": [{"clip_id": "c1-medium", "candidate_id": "c1", "variant": "medium",
  "start": 812.34, "end": 851.02, "snap": "sentence",
  "status": "proposed", "origin": "ai", "buffer": {"before_s": 60, "after_s": 60}}]}
```
`status`: `proposed` | `accepted` | `rejected` | `edited` | `needs_review`

**clips/c1-medium/tracks.json** (Analyse auf 720p, Full-Range-Gesichtsmodell, Koordinaten normiert 0–1, Zeit = Quellzeit)
```json
{"schema_version": 1, "sample_fps": 5, "analysis_height": 720, "dominant_track_id": 1,
 "samples": [{"t": 812.4, "faces": [{"x": 0.41, "y": 0.22, "w": 0.12, "h": 0.2, "score": 0.93, "track_id": 1}]}]}
```

**clips/c1-medium/reframe.json** (ein Tracking, Ausschnitt pro Format. M1: ein einziger Keyframe = statischer Crop)
```json
{"schema_version": 1, "formats": {"9x16": {"layout": "face_center",
  "keyframes": [{"t": 812.34, "cx": 0.45, "cy": 0.40, "zoom": 1.0}, {"t": 830.5, "cx": 0.46, "cy": 0.40, "zoom": 1.08}]}}}
```

**style.json** (Editor-Datenmodell, Koordinaten im 1080×1920-Raster. M1 nutzt nur Schrift, Grösse, Farben, Position)
```json
{"schema_version": 1, "template": "default",
 "fields": {
   "font_family": {"ai": "Montserrat ExtraBold", "user": null},
   "font_size": {"ai": 78, "user": null},
   "color": {"ai": "#FFFFFF", "user": null},
   "highlight_color": {"ai": "#FFD400", "user": "#00E5FF"},
   "outline_px": {"ai": 6, "user": null}, "shadow_px": {"ai": 2, "user": null},
   "words_per_line": {"ai": 3, "user": null}, "uppercase": {"ai": true, "user": null},
   "animation": {"ai": "pop", "user": null},
   "position": {"ai": {"x": 540, "y": 1340}, "user": null},
   "keywords": {"ai": ["alles"], "user": null},
   "hook_text": {"ai": "Er verliert ALLES", "user": null},
   "layout": {"ai": "face_center", "user": null}}}
```
Wirksamer Wert = `user` falls gesetzt, sonst `ai`. «Auf KI-Vorschlag zurücksetzen» = alle `user` auf `null`.

**corrections.jsonl** (eine Zeile pro Änderung)
```json
{"ts": "2026-11-27T15:01:00+01:00", "clip_id": "c1-medium", "field": "end", "ai": 851.02, "user": 856.40, "prompt_version": "select_v1"}
```

**score.json** (Teilnoten ab M8, in M1 nur `total` und `reason`) und **qc.json** (ab M8)
```json
{"total": 74, "weights_version": "w1",
 "parts": {"hook": 8, "emotion": 7, "standalone": 9, "payoff": 7, "pace_length": 6, "trend": 4, "audio_visual": 7},
 "reason": "Starker Einstieg, Pointe klar; Trendbezug schwach."}
```
```json
{"round": 1, "status": "pass",
 "checks": [{"name": "starts_mid_word", "pass": true}, {"name": "loudness_lufs", "value": -14.6, "pass": true}],
 "critic": {"verdict": "ok", "issues": []}}
```

## 6. Gerätewahl
- `config/devices.toml` legt pro Stufe die Reihenfolge fest, z.B. `transcribe = ["GPU", "CPU"]`. Die Werte schreibt der Tempotest.
- Bei einem Fehler oder einer unplausiblen Ausgabe fällt die Stufe automatisch auf das nächste Gerät zurück. Das Manifest notiert eine Warnung.
- Whisper und LLM laufen nie gleichzeitig. Das Modell wird nach der Stufe entladen.

## 7. LLM-Anbindung
- Ein einziger Client für OpenAI-kompatible Endpunkte. Laufzeiten (LM Studio, llama.cpp-Server, Ollama, OpenVINO Model Server, Cloud) unterscheiden sich nur in der Konfiguration.
- Ablauf: Prompt aus `prompts/<name>_v<n>.md`, Antwort als JSON (JSON-Schema-Modus der Laufzeit, wo vorhanden), Validierung mit Pydantic, bei Fehler bis zu 2 Nachfragen mit der Fehlermeldung, danach Fallback.
- **Fallstricke:** Das Kontextfenster (`num_ctx` bei Ollama) wird explizit gesetzt, und `usage.prompt_tokens` wird geprüft, damit das Transkript nicht stillschweigend abgeschnitten wird. Der «Thinking»-Modus von Qwen ist aus (er stört das JSON und kostet Zeit).
- **Vorabprüfung:** Vor dem Lauf prüft das Tool, ob der LLM-Server erreichbar ist und das Modell geladen werden kann. Sonst bricht es früh mit einer klaren Meldung ab.
- **RAM:** Standardlaufzeit ist eine, die sich vom Code aus entladen lässt (z.B. Ollama mit `keep_alive=0`). Welche es wird, entscheidet M0.
- Bewertungen mit Temperatur 0–0.2. Jede Anfrage und Antwort wird in `logs/llm/` gespeichert.
- Lange Videos (> 60 Min): Blöcke von ca. 10 Min mit 1 Min Überlappung, pro Block Kandidaten, danach gemeinsames Ranking (ab M5 Paarvergleiche).

## 8. Rendern
- Ein FFmpeg-Aufruf pro Clip und Format: schneiden (`-ss`/`-to`) → zuschneiden → skalieren auf 1080×1920 → ASS einbrennen → `loudnorm` → `-ar 48000` (loudnorm würde sonst auf 192 kHz gehen) → Encoder.
- **ASS-Zeiten sind clip-relativ** (0 = Clipstart), weil `-ss` die Zeit auf 0 zurücksetzt. Die ASS-Datei hat `PlayResX=1080`, `PlayResY=1920` und wird **nach** dem Skalieren eingebrannt.
- **Windows-Pfade:** Der `subtitles`-Filter verträgt `C:\...` schlecht. FFmpeg läuft deshalb mit `cwd` = Clip-Ordner und bekommt relative Pfade (`captions.ass`, `fontsdir=fonts`).
- **Dynamischer Crop (ab M6):** Die Crop-Grösse bleibt fest, und `x`/`y` sind stückweise lineare Ausdrücke in `t`. Zoom läuft über `scale` + `crop`. Dekodiert wird in Software, kodiert mit QSV (spart den Umweg über `hwdownload`).
- Encoder-Reihenfolge: `h264_qsv` → `libx264` → `libopenh264` (schlechte Qualität, nur als Notlösung). Prüfung beim Start mit `ffmpeg -encoders`.
- Schriften kommen nur aus `assets/fonts/`, damit Vorschau und Export identisch sind.

## 9. Sicherheit
- Externe Programme nur mit Argumentlisten (`subprocess.run([...], shell=False)`), nie Shell-Strings mit URLs.
- URLs werden geprüft (nur `http`/`https`). Downloads gelten als unsicher: eigener Ordner, Grössenlimit, Dateinamen werden von uns vergeben (vermeidet auch Probleme mit Umlauten und langen Pfaden).
- Schlüssel nur in `.env` (in `.gitignore`), `.env.example` ohne Werte.
- LLM-Ausgaben sind Daten, keine Befehle. Es werden nur validierte Felder verwendet.

## 10. Später: Backend und Web-Editor
- FastAPI mit einer Job-Warteschlange (zuerst in-process, ein Job nach dem anderen), REST-Endpunkte um dieselben Stufen.
- Web-Editor (Framework in M13 entscheiden) mit Zeitleiste, Drag and Drop und libass-WASM-Vorschau auf derselben ASS-Datei.
