# CLAUDE.md – Regeln für ClipForge

## Zusammenarbeit
- Mit dem Nutzer Deutsch sprechen, kurz und einfach. Der Nutzer ist Python-Einsteiger. Rolle: Senior Engineer und Projektleiter.
- Code, Kommentare, Dateinamen, Commit-Messages: Englisch.
- Jeden Befehl in einem Satz erklären, bevor er läuft.
- **Vorher fragen:** grosse Downloads (KI-Modelle), Installationen, Löschungen, Cloud-APIs mit Kosten.
- Keine Hinweise oder Warnungen zu Urheberrecht, Nutzungsbedingungen oder Lizenzen, weder im Chat noch im Tool (Anweisung des Nutzers vom 2026-11-27).
- Arbeitsmodus: Claude baut, der Nutzer testet und entscheidet.
- Bei Fehlern: zuerst Hypothesen nennen, dann eine Änderung nach der anderen testen.
- Pro Meilenstein: planen → umsetzen → Tests schreiben und ausführen → Ergebnis zeigen → Git-Commit → CLAUDE.md und ROADMAP.md aktualisieren → kurze Selbstkritik.

## Technische Regeln
- Python 3.12 im uv-venv (nicht das globale Python 3.14).
- Jede Stufe in `src/clipforge/stages/<name>.py`, JSON-Ein-/Ausgabe mit Pydantic-Modell aus `models.py`, Cache über `jobs.py`. Nichts doppelt berechnen.
- Externe Programme nur mit Argumentlisten, nie `shell=True`, nie Shell-Strings mit URLs.
- Schlüssel nur in `.env`. `.env`, `data/`, Modelle und Videos nie ins Git.
- Keine Stile, Plattformwerte oder Gewichte fest im Code: immer `config/` oder `styles/`.
- Prompts nur in `prompts/<name>_v<n>.md`. Jede Änderung ergibt eine neue Version und wird auf dem Golden Set gemessen.
- LLM wählt Segment-IDs, der Code rechnet Zeiten. LLM-Ausgabe immer validieren.
- Whisper und LLM nie gleichzeitig laden.
- CPU muss immer funktionieren, GPU/NPU nur laut BENCHMARKS.md.
- Bibliotheken und Modelle nach Qualität, Tempo und Stabilität wählen.
- ASS-Zeiten clip-relativ, alle JSON-Zeiten in Quellzeit, FFmpeg mit `cwd` = Clip-Ordner (siehe ARCHITECTURE.md, Kapitel 8).
- Lokale Dateien müssen immer ohne Internet funktionieren.

## Befehle (gelten ab M0)
```powershell
uv sync                                   # install dependencies
uv run clipforge run <file-or-url>        # full pipeline
uv run clipforge run <src> --profile fast # choose profile
uv run clipforge run <src> --platform tiktok,shorts  # formats + safe zones of these platforms
uv run clipforge clean --older-than 14    # remove work files
uv run clipforge fonts                    # download caption fonts for other scripts (once, ~30 MB)
uv run clipforge setup                    # choose AI provider, cloud Whisper, profile, data folder; keys to .env (--check)
uv run clipforge models                   # download missing model files (faces, laughter, OpenVINO Whisper) (--check)
uv run clipforge mcp                      # MCP server for Claude Desktop/Code, Cursor (--http: 127.0.0.1:8770/mcp)
uv run clipforge ui                       # review page in the browser (http://127.0.0.1:8765)
uv run clipforge queue add <links...>     # add videos to the review page's queue (also: list, pause, resume, cancel t3)
uv run clipforge radar add @name twitch.tv/name  # trend radar: watch channels, hits are queued (also: list, check, remove, on, off)
uv run pytest                             # tests
uv run python benchmarks/bench_whisper.py --help   # speed tests (also bench_faces, bench_render, bench_llm)
uv run python benchmarks/compare_whisper.py --help # transcript quality vs reference
uv run python eval/evaluate.py            # golden set evaluation
uv run python eval/dialect.py score       # Swiss German word error rate (after texts in eval/dialect/ are checked)
```

## Ordnerstruktur
Siehe ARCHITECTURE.md, Kapitel 3. Kurz: `src/clipforge/` (Kern), `prompts/`, `config/`, `styles/`, `assets/fonts/`, `tests/`, `benchmarks/`, `eval/`, `data/` (gitignored).

## Aktueller Stand
- 2026-11-27: Phase 0 und M0 fertig. Dokumente freigegeben, Tools installiert, Tempotests in BENCHMARKS.md, Standardwerte in `config/profiles.toml` und `config/devices.toml`. Nächster Schritt: M1 MVP.
- 2026-11-27: M1 fast fertig. Pipeline läuft end to end (ingest → probe → audio → transcribe → select → boundaries → track → reframe → captions → render → export). Testvideo 18 min: 418 s total (Whisper GPU 72 s, LLM 323 s, Render 3–4 s/Clip). 16 Unit-Tests + E2E-Test (Mock-LLM) grün. Offen für M1: 3 weitere Testvideos (Nutzer will sie später laden) und ein Lauf direkt mit YouTube-Link. Ausgabe: `data/jobs/<job-id>/export/`.
- 2026-11-27: Eingebrannte Untertitel (R31): Stufe `subs` liest 8 Bilder pro Clip mit RapidOCR (CPU, 7–13 s/Clip) und vergleicht mit dem Transkript. Einstellung `[burned_subs] action` in `config/pipeline.toml` oder `--burned-subs`: keep | crop | cover | delogo | ignore. Standard ist `crop` (Wahl des Nutzers 2026-11-27).
- Entscheid (2026-11-27, Nutzer überlässt den besten Weg): Golden-Set-Quellvideos und data/eval lokal behalten (ca. 3.4 GB, für vergleichbare Messungen und Cache). data/jobs, data/demo_burned_subs, data/demo_layouts wurden am 2026-11-28 mit OK des Nutzers gelöscht (0.67 GB). Später alles auf Google Drive verschieben. 2026-11-30 mit OK gelöscht (2.7 GB): kaputter Download in data/golden/_dl, fertige Clips in data/eval, data/modeb_run und data/demo_*.
- Golden-Set-Regel (Nutzer 2026-11-27): Videos höchstens 45 Minuten.
- 2026-12-02: Google Drive für Desktop installiert (Nutzer angemeldet, Laufwerk `G:`). Fertige Clips gehen nach jedem Lauf nach `G:/Meine Ablage/ClipForge` (`config/local.toml` `[paths] copy_to`, `export.copy_out`). Später: Golden Set und alte Videos dorthin verschieben (nur mit OK).
- 2026-11-27: Auswahl mit Prompt `select_v2` (8-s-Blöcke, 232 s statt 351 s). Anzahl Clips automatisch: alle Momente mit Score ≥ 70 werden gerendert (max. 10, mind. der beste), alle Momente stehen in `export/overview.html`. Formate in `config/formats.toml` (`--format 9x16,1x1,...`), Layouts `--layout auto|crop|blur|black` (Standard auto: ein klares Gesicht → crop, sonst blur). Golden Set (14 Videos) mit `eval/fetch.py` geladen, Messung mit `eval/evaluate.py`.
- 2026-11-27: M2-Messung `eval/results/20261127-1336_v2.json`: norm 0.407, Treffer 0.327, Zufall 0.427/0.306 (`uv run python eval/random_baseline.py`). Whisper läuft jetzt im Worker-Prozess `stages/ov_worker.py`; stürzt OpenVINO bei einem Stück ab (Wortzeiten-Bug, z. B. Comedy-Applaus), macht faster-whisper dieses Stück.
- 2026-11-27: Grosse Messung (44 Videos, BENCHMARKS.md 5c): select_v3 mit Heatmap norm 0.574 (Zufall 0.345); select_v2 nur Text 0.343 (= Zufall); mit Lachen (YAMNet, `[signals] weight_no_heat = 1.2`) 0.391. Mit Heatmap zählt nur die Heatmap (`events_with_heat = false`). 2026-11-28: select_v3 ist Standard (ohne Heatmap 0.393 mit Lachen, gleich wie v2; nur Text 0.376 statt 0.343). Achtung: der Stufen-Cache hat pro Job nur einen Platz, ein neuer Prompt-Lauf überschreibt die alten LLM-Ergebnisse.
- 2026-11-28: M1 fertig: Lauf direkt mit YouTube-Link (k9LRyn0sMGQ) in 433 s, 3 Clips. Von Signalen ergänzte Momente bekommen seit 2026-11-28 Titel und Begründung von der Stufe `titles` (ein kurzer LLM-Aufruf, ca. 47 s, Prompt `title_v1`).
- 2026-11-28: Szenenwechsel/Bewegung gemessen (BENCHMARKS.md 5c): zusätzlich zu Lachen kein sicherer Gewinn, nicht eingebaut. 360p-Bilddateien der Ton-Videos in `data/golden/*.motion.mp4` (0.96 GB).
- 2026-11-28 M3 begonnen: Sprach-Abstimmung über 5 Stellen (`[transcribe] language`, `language_windows`, CLI `--language`), `src/clipforge/text.py` verbindet Wörter (CJK ohne Leerzeichen, Bindestrich-Teile angehängt). Mundart: 4 Stücke in `data/dialect/*.mp3`, Texte zum Korrigieren in `eval/dialect/*.txt` (Hochdeutsch, dann `status: checked`). Whisper ist bei Mundart unsicher: gleiches Stück allein vs. im Video 35 % andere Wörter.
- 2026-11-28: Untertitel in 24 Schriftsystemen: Noto-Schriften (Black) laut `config/fonts.toml` in `assets/fonts/noto/` (gitignored, `clipforge fonts`). Schrift pro Zeile nach Zeichen (`text.script_of`), sonst Anton. Getestet mit 10 Sprachen inkl. Arabisch/Hebräisch (RTL): `data/demo_scripts/tiles.png`. Nicht-lateinische Schriften wirken etwas kleiner als Anton.
- 2026-11-28 Plan Auswahl-Modell (Nutzer-OK): LightGBM installieren, multilingual-e5-small + HuBERT-base als ONNX, Ton von 300–500 Heatmap-Videos in `data/train/`. Abmachung: Nach Training und Auswertung den Ton in `data/train/` löschen (Nutzer hat das schon erlaubt), Transkripte und Merkmale behalten. Golden Set nicht löschen.
- 2026-11-28 Ranker fertig gemessen: `eval/ranker.py fetch|prepare|train|clean-audio`, Modell `models/ranker/cheap_v1.txt` (nur günstige Merkmale; e5/HuBERT überlernen). Fenster +0.035 gegen Lachen, ganze Pipeline 0.406 gegen 0.402 (Rauschen) → Gewicht `ranker = 0.0`. Trainings-Ton gelöscht. `stop_after="scores"` lässt bei `evaluate.py --select-only` die Titel weg.
- 2026-11-28: M5 und M6 fertig. Standard-Prompt `select_v4` (Höhepunkt + Rubrik, 3 Längen `--variant short|medium|long`); Serien mit `--series on` (Prompt `select_v5`, Teile mit «Teil 1/3»); Untertitel an/aus mit `--captions on|off`. Reframing: mitfahrender Ausschnitt, Zoom beim Höhepunkt, Layouts `split` (genau 2 Personen) und `facecam`, erkannt über Gesichts-Orte (`reframe.spots`). Testvideos für Layouts in `data/demo_layouts/`. Messläufe und Tests: `--data-dir data/eval` nutzt den Cache der Golden-Set-Messung. Danach M7 fertig: Stile `--style default|clean|pop|minimal`, Hook-Text `--hook on|off`, farbige Schlüsselwörter, Untertitel weichen Gesichtern aus (`[captions]` in `config/pipeline.toml`). Nächster Schritt: M8 Score + QC.
- 2026-11-29: M8 fertig. Prüfungen `stages/qc.py`, Kritiker `stages/critic.py` (+ca. 60–95 s pro Lauf), Runden `stages/quality.py`, Teilnoten `stages/score.py`, `[qc]`/`[critic]`/`[score]` in `config/pipeline.toml`. Messung Kritiker: `eval/critic_eval.py` (Ergebnisse `eval/results/*_critic_*.json`). Nächster Schritt: M9.
- 2026-11-29: M9 fertig. Modus B (`--mode auto|a|b`, `[mode_b]` in `config/pipeline.toml`): nur Ton + Abschnitte (`source/sec_NN.mp4`, `sections.json`), alle Video-Leser über `sources.source_for`. Plattformen: youtube, twitch, kick, x, instagram, tiktok (`ingest.platform_of`, nach Host). Offen: Abschnitte laden langsam (57 MB in 189 s), yt-dlp wählt AV1, Twitch/Kick-Abschnitte ungetestet, `curl_cffi` für Kick/TikTok nicht installiert. Nächster Schritt: M10 Prüfliste (Weboberfläche, mit Design-Subagent).
- 2026-11-29: M10 fertig. Prüfliste im Browser: `uv run clipforge ui` (FastAPI, Seite in `src/clipforge/web/static/`, API in `src/clipforge/web/API.md`). Entscheide in `review.json` pro Job (über plan.json, wie qc/fixes.json; gilt nur für gleiche KI-Zeiten), Wortkorrekturen dort auch, Optionen des letzten Laufs in `options.json`. Neu rendern = normale Pipeline mit `job_dir`, Cache rendert nur Geänderte (Titel ändern: 58 s, davon Kritiker 56 s). Jede Korrektur in `data/corrections.jsonl` (für M17). Während Rendern sind Änderungen gesperrt (409). Nächster Schritt: M11 Multi-Format-Export fertigstellen oder M13 Web-Editor.
- 2026-11-29: M11 fertig. Plattform-Vorgaben in `config/platforms.toml` (`--platform`, `src/clipforge/platforms.py`): Formate der Plattformen zuerst (Prüfung nutzt das erste Format), strengste Safe Zone pro Format für Untertitel, Hook, Etikett und QC; ohne Plattform alles byte-gleich wie vorher. Prüfliste mit Safe-Zone-Overlay (S) und Downloads pro Plattform. Nächster Schritt: M13 Web-Editor (oder M12 Rest: Cliffhanger-Text).
- 2026-11-29: M13 fertig. Editor pro Clip in der Prüfliste (Taste B, Route `#/job/<job>/<clip>/edit`): Einstellungen als `ClipEdit` in `review.json`, angewendet mit `review.clip_settings`, ein Clip läuft über `pipeline.clip_runner`; sauberes Vorschau-Video `plate_<fmt>.mp4` (`pipeline.plate`), Untertitel live mit JASSUB (`web/static/vendor/jassub/`), ASS aus `captions.build` (Vorschau = Export). Vorlagen in `data/templates/`, Grenzen in `[editor]`. Nächster Schritt: M12 Rest (Cliffhanger-Text) oder M14.
- 2026-11-29: M12 fertig. Cliffhanger-Karte am Ende jedes Teils ausser dem letzten: Stufe `stages/cliffhanger.py` (Prompt `cliffhanger_v1`, `cliffhangers.json` pro Geschichte und Teil, Texte bleiben stabil), Karte in `captions.build_ass` (Stil `cliffhanger`, sonst Hook-Stil), Einstellungen in `[series]`. Editor: `ClipEdit.cliff_text`. Nächster Schritt: M14 FastAPI + Warteschlange.
- 2026-11-29: M14 fertig. Warteschlange `web/queue.py` (`data/queue.json`, `[queue]` in `config/pipeline.toml`): Aufgaben run/render/plate nacheinander, Abbrechen über `Cancelled(BaseException)` in `log()`, Neustart setzt fort, ein Server pro Datenordner (`queue.lock`), Aufgaben starten nur zwischen zwei Änderungen (edit_lock). API: `/api/queue`, `/api/tasks/{id}/cancel|move|retry`, `/api/queue/pause|clear`. Nächster Schritt: M15 Twitch-Signale.
- 2026-11-29: M14b fertig. Für andere nutzbar: KI-Anbieter frei wählbar (`llm.py`, `config/llm.toml`, Wahl in `config/local.toml`, Keys nur `.env`), Cloud-Whisper optional (`stages/transcribe_cloud.py`), Seite Einstellungen in der Prüfliste (`#/settings`), MCP-Server (`mcp_server.py`), `clipforge models` (`config/models.toml`). Gleiche Wahl wie das Profil ändert keine Cache-Schlüssel; eval/benchmarks laden `use_local=False`. Anleitung in `README.md` und `docs/`. Nächster Schritt: M15 Twitch-Signale, dann M18, M16, M17.
- 2026-11-30: Split-Fix. Von Hand gewähltes `split` braucht nur 20 % Sichtbarkeit pro Person (`split_chosen_min_share`), bei 3+ Personen die zwei häufigsten. Split pro Abschnitt: geteilt nur, solange beide zu sehen sind, sonst crop/blur (`split_ranges`, `alt` in reframe.json, `[layout] split_*`). Passt Split nicht, zeigt der Editor den Grund (`layout_note`). Ideen aus GitHub-Repos: `docs/IDEEN_GITHUB.md` (noch nicht freigegeben).
- 2026-12-01: Neue Oberfläche mit Astryx (React, `webui/`, gebaut nach `web/static_v2/`, Adresse `/v2`), alte Seite bleibt bis alles drin ist. Phase 1 fertig (Videos, Prüfliste mit Zeitleiste, Warteschlange, Einstellungen); bauen: `cd webui; npm run build` (Node in `C:\Program Files\nodejs`). AutoClip-Funktionen werden übernommen. A1 Posting-Paket fertig: `stages/postcopy.py`, `stages/cover.py`, Kits in `export.write_kits`, Einstellungen `[package]`.
- 2026-12-02: Alte Prüfliste gelöscht (Wunsch des Nutzers). Die Astryx-Seite läuft jetzt unter `/` (gebaut nach `web/static/`, `/v2/...` leitet weiter), JASSUB liegt in `webui/public/vendor/`. Tiefen-Look `--depth blur|title|both` (`stages/matte.py`, Modell PP-HumanSeg via `clipforge models`). UI überarbeitet: Startfeld auf der Startseite, Optionen in Reitern, ein Download-Menü, Best-of in der Clip-Liste.
- 2026-12-02: Phase 2 der neuen Oberfläche fertig (Editor unter `/v2`, Safe-Zone-Overlay, Posting-Texte, neue Schalter). AutoClip-Übernahme (ROADMAP A1–A4): Posting-Paket, Lautheit, aktiver Sprecher, Tight Cut (`--tight-cut`), Packaging + Übersetzung (`--caption-lang`), Brand (`--brand`, Logo/Outro einzeln), Ordner beobachten (`clipforge watch`), eigene Untertitel (`--subs`), Reaktions-Signal (gemessen, Gewicht 0), Best-of (`--collection on`, `stages/collection.py`, Prompt `collect_v1`), Hook-Looks (`--hook-style box|card|impact`), Fortschrittsbalken (`--progress-bar on`). Offen und nur mit OK des Nutzers: Depth-Look (Download PP-HumanSeg 5.9 MB), Stil-Kloner (Vision-Modell), Upload-Post (Konto nötig).
- 2026-12-02: M15 fertig. Twitch-VODs: Chat-Spitzen und Zuschauer-Clips als Signale (`src/clipforge/twitch.py`, `[twitch]`, Gewichte `chat` 0.5/`clips` 1.0, Messung `eval/twitch_eval.py`: 0.16 statt Zufall 0.08). M16 fertig: Trend-Radar (`src/clipforge/radar.py`, `data/radar.json`, `[radar]`, Seite `/radar`, API in `web/API.md`), ohne Keys, Treffer ohne Tageslimit in die Warteschlange. Idee des Nutzers: PP-HumanSeg als Hilfe fürs Reframing, wenn kein Gesicht sichtbar ist. Nächster Schritt: M17 oder M18.
- Bekannte Schwächen: Text-LLM allein nicht besser als Zufall (Lachen hilft etwas, Heatmap viel); LLM-Auswahl dauert ca. 4 min (RAM fast voll), Gesichter nur YuNet auf CPU per OpenCV (NPU später), bei `keep` werden breite Original-Untertitel vom 9:16-Ausschnitt seitlich abgeschnitten, echtes KI-Inpainting fehlt (delogo verschmiert nur).
- System: Windows 11, Core Ultra 7 355 (8 Kerne), Intel Graphics (Treiber 32.0.101.9175), Intel NPU (32.0.100.4841), 32 GB RAM. Installiert: uv 0.13.10 (Python 3.12.16 im `.venv`), FFmpeg 9.1 (gyan, mit h264_qsv), Deno 2.9.8, yt-dlp 2026.11.23, Ollama 0.40.18 (Modelle `qwen3.6:35b-a3b` für ClipForge und `huihui_ai/qwen3.6-abliterated:35b-a3b` zum Chatten), RapidOCR 1.4.4, LM Studio (gleiches Modell per Hardlink), Intel Driver & Support Assistant.
- Wichtige Befunde: Whisper auf GPU (OpenVINO) am schnellsten, NPU stürzt mit Wortzeiten ab. LLM nur auf CPU (Ollama). RAM ist der Engpass.
- Modelle: `models/ov/` (OpenVINO-Whisper), `models/faces/` (YuNet, BlazeFace), faster-whisper im Hugging-Face-Cache. Testvideo in `data/bench/`.
- Testvideos des Nutzers: youtube.com/watch?v=h-S9JUaXAD8, …=Ra6sNe8s2Hc, …=k9LRyn0sMGQ, …=qSyo5d-dVzA
