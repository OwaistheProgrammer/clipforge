# RESEARCH.md – Bestehende Projekte und Bibliotheken

Stand: 2026-11-27. Quellen: GitHub-Repos, PyPI, Release Notes und Websuche. Alles mit «zu prüfen» wird vor der Installation nochmals kontrolliert.

## 1. Bestehende Open-Source-Projekte

| Projekt | Lizenz | Stand | Stack | Bewertung |
|---|---|---|---|---|
| [OpenShorts](https://github.com/mutonby/openshorts) | MIT | aktiv, ca. 10k Sterne | faster-whisper, Gemini oder OpenAI-kompatibles LLM, MediaPipe + YOLOv8, PySceneDetect, FastAPI, React | Gute Vorlage für den Aufbau |
| [ClippedAI](https://github.com/Shaarav4795/ClippedAI) | CC BY-NC 4.0 | letzte Codeänderung März 2026 | clipsai, Whisper, pyannote, Groq | Schwach, nur Ideen |
| [clipsai](https://github.com/ClipsAI/clipsai) (Basis von ClippedAI) | MIT | seit Jan. 2024 nicht gepflegt | WhisperX, pyannote | Veraltet |
| [OpenClipper](https://github.com/GrepCut/OpenClipper) | MIT (Modelle haben eigene Lizenzen) | 2026, klein (ca. 70 Sterne) | Tauri/Rust + React, Whisper/Parakeet über sherpa-onnx (DirectML), YuNet, YOLOX, MoveNet, ByteTrack | Beste Ideen fürs Reframing |
| [SupoClip](https://github.com/FujiwaraChoki/supoclip) (zusätzlich geprüft) | eigene Source License (Nov. 2026) | aktiv | FastAPI, Next.js, AssemblyAI, Gemini/GPT/Ollama | Nur Ideen |

### Was wir übernehmen (als Ideen, der Code wird selbst geschrieben)
- **OpenShorts:** Layout-Modi pro Szene (TRACK = Gesicht verfolgen, GENERAL = unscharfer Hintergrund, SPLIT = zwei Sprecher, SCREENCAST). LLM über eine konfigurierbare OpenAI-kompatible URL. Wortzeiten von faster-whisper. Hook-Overlays.
- **OpenClipper:** Ein Gesicht gilt nur, wenn ein zweites Signal es bestätigt (filtert Poster und Puppen). Tracker-Reset bei Szenenwechsel. Layouts pro Format. Prüfsummen für Modelldateien. Clip-Grenzen als Wort-Indizes statt Sekunden, was gut zu unserer Idee mit den Segment-IDs passt.
- **SupoClip:** Teilnoten (Hook, Engagement, Wert, Teilbarkeit) und eine Feedbackschleife mit echten Zahlen (entspricht unserem M17).
- **ClippedAI:** Transkript-Cache. Der Score dort ist nur eine einfache Heuristik (Wortdichte, Schlagwörter), deshalb wird er nicht übernommen.

### Was wir besser machen
1. **Ohne NVIDIA und ohne Docker:** nativ auf Windows mit Intel GPU/NPU (OpenVINO), CPU als Fallback.
2. **Ohne Pflicht-Cloud:** Das LLM läuft lokal (OpenShorts braucht Gemini für Teile, SupoClip AssemblyAI).
3. **Mehrere Signale statt nur Transkript:** Heatmap, Twitch-Clips, Chat, Lautstärke/Lachen, Szenenwechsel.
4. **Kontext-Grenzen:** Kontextstart, Höhepunkt und Ende mit Begründung und Varianten (kurz, mittel, lang). Kein anderes Projekt macht das so.
5. **Modus B:** Nur die gewählten Abschnitte laden.
6. **Messbar:** Golden Set und Evaluation ab M2.
7. **Stile als Daten** mit identischer Vorschau und Export.

## 2. Bibliotheken und Werkzeuge

| Baustein | Wahl | Version / Stand | Lizenz | Windows | Notizen |
|---|---|---|---|---|---|
| Python | **3.12 über uv** | 3.14.8 ist global installiert | PSF | ja | 3.14 ist zu neu für einige KI-Wheels, deshalb ein eigenes venv. |
| Paketmanager | uv | zu prüfen | MIT/Apache | ja (winget) | Schnell, sperrt Versionen in `uv.lock`. |
| Download | yt-dlp + Deno + yt-dlp-ejs | yt-dlp 2026.x | Unlicense | ja | Seit 2025.11.12 braucht YouTube eine JS-Runtime. Deno ≥ 2.3 (Standard und empfohlen). Die pip-Installation braucht `yt-dlp-ejs` separat. |
| Video | FFmpeg (BtbN-Build, GPL-Variante mit x264) | 8.x | – | ja | Enthält libvpl (= `h264_qsv`), libx264 und libopenh264. Nach der Installation mit `ffmpeg -encoders` bestätigen. |
| Transkript (Basis) | faster-whisper, CPU int8 | 1.2.1 | MIT | ja | Modelle large-v3-turbo / small (MIT). |
| Transkript (Intel) | OpenVINO GenAI WhisperPipeline | OpenVINO 2026.x | Apache-2.0 | ja | Wortzeiten auf CPU/GPU/NPU seit 2026.0. Die NPU unterstützt laut Treiber-Notes Panther Lake. |
| Schweizerdeutsch | **Flix-AI/flix-swissgerman-full** und **-lora** (arXiv 2606.07608, Basis whisper-large-v3), Reserve ss0ffii/whisper-small-german-swiss | 2026 | Apache-2.0 | – | Dazu Flurin17/whisper-large-v3-turbo-swiss-german als weiterer Kandidat im Vergleich. |
| Sprechererkennung (später) | pyannote speaker-diarization-community-1 | 2026 | CC-BY-4.0 (gated, HF-Token) | CPU ok | Namensnennung nötig. |
| Gesichter | MediaPipe Face Detector (Tasks API) | 0.10.35 | Apache-2.0 (Modell BlazeFace ebenfalls Apache-2.0, Quelle sekundär) | ja, Python 3.9–3.14 | Alternativen: YuNet (opencv_zoo) über ONNX/OpenVINO oder ein YOLO-Personendetektor für schwierige Facecams. |
| Szenen | PySceneDetect | 0.7.3 (08.11.2026) | BSD-3 | ja | Paket `scenedetect` oder `scenedetect-headless`. |
| LLM-Hauptkandidat | Qwen3.6-35B-A3B | April 2026 | Apache-2.0 | – | GGUF ca. 22 GB (Q4). Für OpenVINO gibt es INT4 seit 2026.2. Speculative Decoding (DFlash) auf Panther Lake laut Intel-Blog bis 2.2× schneller. |
| LLM-Reserve | Qwen3.5-9B (es gibt kein neueres Qwen in 8–9B) | 2026 | Apache-2.0 ✔ | – | JSON-Ausgabe erzwingt die Laufzeit (JSON-Schema-Modus), nicht das Modell. Alternativ Qwen3.6-27B dense (Apache), aber langsamer. |
| LLM-Referenz | Kimi K3.1 Pro (Moonshot), 2.8T Parameter | Nov. 2026, offene Gewichte | «Kimi K3.1 Pro License» = angepasste MIT ✔, kommerziell erlaubt (Pflichten erst ab 100 Mio. Nutzern bzw. 20 Mio. USD Umsatz) | Cloud | **Keine Gratis-API:** mind. 1 USD Aufladung, ca. 2 USD / 10 USD pro Mio. Tokens. Lokal unmöglich (zu gross). **Nur nach deinem OK.** |
| LLM-Laufzeit | Kandidaten: Ollama, LM Studio (Vulkan), llama.cpp-Server (Vulkan oder OpenVINO-Backend), OpenVINO GenAI | 2026 | MIT bzw. Apache (LM Studio: proprietär, gratis) | ja | Ollama hat einen offiziellen Tag `qwen3.6:35b-a3b` (23 GB, Text funktioniert) ✔. Vulkan auf Intel-iGPUs ist laut Berichten teils instabil. Seit 2026 ist OpenVINO ein offizielles llama.cpp-Backend. |
| UI (zuerst) | Gradio | 6.x (≥ 6.7 wegen CVE-2026-28414 auf Windows) | Apache-2.0 | ja | Für Prüfliste und einfache Vorschau. |
| UI (Editor) | eigene Web-Oberfläche + FastAPI | später | – | – | Gradio reicht nicht für Zeitleiste und Drag and Drop. Untertitel-Vorschau mit JASSUB (**MIT** ✔) auf libass (**ISC** ✔), also dieselbe Engine wie beim Export. |
| Validierung | Pydantic v2 | aktuell | MIT | ja | – |
| Twitch | Helix API «Get Clips» | offiziell, gratis | – | – | Liefert `view_count` und `vod_offset` ✔ (null, wenn das VOD weg ist), max. ca. 1000 Clips pro Abfrage, 800 Anfragen/Min. |
| Twitch-Chat | TwitchDownloader CLI | aktiv | **MIT** ✔ | ja | `chatdownload --id <vod>` als JSON. Inoffizieller Weg, deshalb im Produkt optional. |
| Kick | offizielle Public API (seit 2025) | – | – | – | Clips und VODs sind nicht dokumentiert, deshalb nur yt-dlp. |

## 3. Plattformvorgaben (Startwerte, vor M11 offiziell prüfen)
- Gemeinsamer sicherer Bereich, oft genannt: **900×1400 px zentriert** in 1080×1920. Werte pro App laut Ratgebern: TikTok 900×1492, Reels 996×1400 (andere Quelle: 220 px oben, 420 px unten frei), Shorts 984×1500. Die Quellen widersprechen sich, deshalb gelten die Werte nur als Konfiguration mit Datum.
- Maximallänge beim Upload: **YouTube Shorts 3 Min** (offiziell ✔, seit 15.10.2024). Instagram Reels ca. 20 Min und TikTok ca. 60 Min laut Drittquellen (offizielle Seiten nicht lesbar, für M11 erneut prüfen). Für die Reichweite sind kürzere Clips trotzdem sinnvoll: Unser Standard bleibt 20–60 s.

## 4. Quellen
- Projekte: github.com/mutonby/openshorts, github.com/Shaarav4795/ClippedAI, github.com/ClipsAI/clipsai, github.com/GrepCut/OpenClipper, github.com/FujiwaraChoki/supoclip
- yt-dlp/EJS: github.com/yt-dlp/yt-dlp/issues/15012, pypi.org/project/yt-dlp-ejs
- OpenVINO: github.com/openvinotoolkit/openvino/releases/tag/2026.0.0, docs.openvino.ai/releasenotes, huggingface.co/blog/ofirzaf/intel-dflash-ptl
- Qwen3.6: huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF, unsloth.ai/docs/models/qwen3.6
- Kimi: letsdatascience.com (K3.1 Pro API), aicybr.com (Pricing/Open Weights)
- Ollama/Vulkan: github.com/ggml-org/llama.cpp/issues/18946, raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/docs/backend/OPENVINO.md
- MediaPipe: pypi.org/project/mediapipe, ai.google.dev/edge/mediapipe/solutions/vision/face_detector/python
- PySceneDetect: scenedetect.com/changelog
- FFmpeg: github.com/BtbN/FFmpeg-Builds
- pyannote: huggingface.co/pyannote/speaker-diarization-community-1
- Schweizerdeutsch: huggingface.co/Flurin17/whisper-large-v3-turbo-swiss-german, arxiv.org/html/2606.07608
- Gradio: osv.dev/vulnerability/CVE-2026-28414
- Safe Zones: adaptlypost.com/blog/social-media-safe-zones-2026-complete-guide, reap.video/blog/short-form-video-safe-zones
- Twitch: dev.twitch.tv/docs/api/clips, discuss.dev.twitch.tv (Limit 1000 Clips)
- Kick: raw.githubusercontent.com/KickEngineering/KickDevDocs/main/README.md
