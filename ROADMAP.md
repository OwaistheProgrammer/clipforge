# ROADMAP.md – ClipForge

Stand: 2026-11-28. Jeder Meilenstein ist klein (Ziel: höchstens ca. 1 Woche) und endet mit Tests, Demo, Git-Commit, Aktualisierung von CLAUDE.md/ROADMAP.md und einer kurzen Selbstkritik.

Status: ⬜ offen · 🔄 in Arbeit · ✅ fertig

## Phase 0 – Planung
- ✅ **P0 Dokumente:** RISKS, RESEARCH, SPEC, ARCHITECTURE, ROADMAP, CLAUDE. Freigegeben am 2026-11-27.

## Phase 1 – Durchstich
- ✅ **M0 Setup + Tempotests** (2026-11-27, Ergebnisse in BENCHMARKS.md). Installation nach deinem OK: uv, Python 3.12, FFmpeg, Deno, yt-dlp, LLM-Laufzeit, Intel-Treiber prüfen. Dazu Git-Repo und Grundgerüst. Tempotests: Download, Whisper-Grössen (CPU/GPU/NPU), Gesichtserkennung (CPU/GPU/NPU), LLM-Laufzeiten (LM Studio, llama.cpp, Ollama, OpenVINO), Encoder. *Fertig, wenn BENCHMARKS.md die Standardwerte pro Profil festlegt.*
- ✅ **M1 MVP** (2026-11-27: läuft mit lokaler MP4 / Testvideo k9LRyn0sMGQ, 3 Clips in 7 min; Tests grün. 2026-11-28: voller Lauf direkt mit YouTube-Link in 433 s, 9 Momente, 3 Clips; die anderen Testvideos sind im Golden Set. Zusätzlich fertig: Erkennung eingebrannter Untertitel per OCR mit keep/crop/cover/delogo.) `clipforge run <datei|youtube-url>` erzeugt bis zu 3 Clips (1080×1920, 20–60 s) mit Wort-für-Wort-Untertiteln (ASS + SRT), statischem Crop auf die dominante Gesichtsspur und `results.json` (Titel, Begründung, Score). Bewusst einfach: ein LLM-Aufruf für Auswahl und Score, Modus A, keine Signale, minimale `style.json`. Zuerst kommt der Weg über die lokale Datei, danach der YouTube-Link. *Fertig, wenn es mit deinen 4 Testvideos und einer lokalen MP4 läuft und der End-to-End-Test (mit Mock-LLM) grün ist.*
- 🔄 **M2 Golden Set + Evaluation.** (2026-11-27: 14 Videos in `eval/golden.toml` geladen, Heatmaps gespeichert, `eval/evaluate.py` misst Heatmap-Treffer. Erster Gesamtlauf (select_v2, 11 Videos mit Heatmap): norm 0.41, Trefferquote 0.33. Zufällige 40-s-Clips: norm 0.43, Trefferquote 0.31. Die reine Text-Auswahl ist auf der Heatmap also noch nicht besser als Zufall. Golden Set auf 48 Videos erweitert (34 nur als Ton, alle ≤ 45 min), Zufall wird bei jedem Lauf mitgerechnet, `--select-only` misst ohne Rendern. Ergebnisse in BENCHMARKS.md 5c. Offen: Bewertung durch den Nutzer für Videos ohne Heatmap.) 10–15 kurze Videos (Podcast, Stream, YouTube, eigene Aufnahme, DE/EN/Mundart), Referenzen (Heatmap-Spitzen, Twitch-Clips, deine Bewertung). `eval/evaluate.py` misst die Trefferquote. *Fertig, wenn ein Lauf eine Kennzahl ausgibt, die wir vergleichen können.*

## Phase 2 – Jede Stufe besser
- ✅ **M3 Transkript:** (2026-11-28: Sprache wird an 5 Stellen geprüft, die Mehrheit gewinnt (vorher entschieden die ersten 30 s), `--language de` setzt sie fest. Wörter ohne Leerzeichen für Chinesisch/Japanisch/Thai, Bindestrich-Wörter wieder ganz („Stand-up“). Untertitel-Schriften für 24 Schriftsysteme (Noto, `clipforge fonts`). Mundart-Test `eval/dialect.py`: Turbo versteht Schweizerdeutsch inhaltlich sehr gut (Nutzer korrigierte 2 Wörter), small deutlich schlechter (BENCHMARKS.md 2b). Profile und Gerätewahl gab es schon seit M1.) Profile, Gerätewahl, Spracherkennung über mehrere Fenster, Mundart-Test.
- 🔄 **M4 Signale:** (2026-11-27: Stufe `signals` mit YouTube-Heatmap und Ton-Ereignissen per YAMNet: Lachen, Applaus, Rufe, Musik. Mit Heatmap: norm 0.57 statt 0.34. Ohne Heatmap zählt Lachen: 0.39 statt 0.34. Lautstärke allein hilft nicht. 2026-11-28: Szenenwechsel und Bewegung gemessen, zusätzlich zum Lachen kein sicherer Gewinn, darum nicht eingebaut. Offen: Twitch-Chat-Signale in M15.) Heatmap, Lautstärke, Lachen, Szenenwechsel. Gewichte in der Konfiguration.
- ✅ **M5 Szenenauswahl:** (2026-11-28 fertig. Prompt select_v2 mit 8-s-Blöcken (−34 % Zeit), Anzahl Clips nach Score-Schwelle, Übersichtsseite `overview.html`, Titel für ergänzte Momente (Stufe `titles`). Ranker (LightGBM) gemessen: in der ganzen Pipeline kein Gewinn, Gewicht 0. select_v4 ist Standard: Start, Höhepunkt und Ende plus Rubrik (Hook, Auflösung, verständlich allein, Emotion); daraus 3 Längen (kurz/mittel/lang, `--variant`). Messung auf 45 Videos: gleich gut wie v3, Rubrik-Mischung und Längen bringen nichts Messbares (BENCHMARKS.md 5c). Bewusst nicht gebaut: Paarvergleiche (würden die LLM-Zeit verdoppeln, Text-LLM ist ohnehin nahe am Zufall). Ehrlich: ohne Heatmap ist die Auswahl nur wenig besser als Zufall, Lachen hilft etwas.) Blöcke, Kontextstart/Höhepunkt/Ende, Varianten, Rubrik. Messung auf dem Golden Set.
- ✅ **M6 Reframing:** (2026-11-28 fertig, an echten Videos geprüft: Klopp/Müller-Interview, Bloomberg-Runde, Strassen-Interview, CS-Stream, TV-Sendung und 2 selbst gebaute Testvideos für Facecam und 2 Personen.) Mitfahrender Ausschnitt mit Totzone, Glättung, Tempo-Grenze und Sprung bei Schnitten. Zoom (1.12×) beim Höhepunkt, den die KI nennt. Layouts `split` (genau 2 Personen nebeneinander, links oben; Entscheid des Nutzers: bei 3+ Personen kein Split) und `facecam` (Webcam oben, Spiel unten), erkannt über Gesichts-Orte statt einzelner Spuren. Dazu auto/crop/blur/black aus M1. Alle Werte in `[layout]`.
- ✅ **M7 Untertitel:** (2026-11-28 fertig, am echten Müller-Interview geprüft.) 4 Stile in `styles/` (default, clean, pop, minimal; `--style`), Hook-Text = Clip-Titel oben für 3 s (`--hook on|off`), Schlüsselwörter farbig (Zahlen, Titelwörter, lange Wörter, ohne LLM-Zeit), «Pop» für das aktuelle Wort, Kasten hinter dem Text. Untertitel weichen Gesichtern aus (Augen und Mund zählen dreifach), bleiben in der gemeinsamen Safe Zone (14–80 % der Höhe) und unter Etikett/Hook. Safe Zones pro Plattform einzeln: mit M11.
- ✅ **M8 Score + QC:** (2026-11-29 fertig.) Stufe `qc` (8 technische Prüfungen), Kritiker `critic_v1` (Teilnoten, Hinweise, «reject» → Bitte prüfen), max. 2 Korrekturrunden für technische Fehler, Teilnoten in der Übersicht. Kritiker darf Zeiten nicht verschieben (`move_times = false`): gemessen ohne Gewinn (v1 0.441→0.441, v2 0.480→0.479, `eval/critic_eval.py`).
- ⬜ **M9 Modus B + mehr Quellen:** Metadaten und Audio zuerst, Abschnitte mit Puffer, Nachladen. Twitch, Kick, X, Instagram, TikTok über yt-dlp.

## Phase 3 – Kontrolle und Export
- ⬜ **M10 Prüfliste (Gradio):** Vorschläge ansehen, annehmen/ablehnen, Start/Ende verschieben, Text korrigieren, nur geänderte Clips neu rendern, Korrekturen loggen.
- 🔄 **M11 Multi-Format-Export:** (Teil fertig 2026-11-27: 7 Formate in `config/formats.toml`, `--format 9x16,1x1`.) 4:5, 1:1, 16:9, Plattform-Presets (offiziell geprüft), Vorschau mit Safe Zones.
- 🔄 **M12 Teile:** (2026-11-28 vorgezogen, mit `--series on`: das LLM nennt 1–2 längere Geschichten (75–180 s), sie werden an Satzgrenzen in Teile von 25–55 s geschnitten, bevorzugt nach einer Frage oder Pause, mit Etikett «Teil 1/3» in der Sprache des Videos. Offen: echter Cliffhanger-Text, Messung ob Teile gut ankommen.) Splitten an Pausen, «Teil 1/2», Cliffhanger.

## Phase 4 – Editor und Backend
- ⬜ **M13 Web-Editor:** Zeitleiste, Drag and Drop, libass-Vorschau = Export, Rückgängig/Wiederholen, Vorlagen.
- ⬜ **M14 FastAPI + Warteschlange.**

## Phase 5 – Wachstum
- ⬜ **M15 Twitch-Signale:** Helix-Clips, Chat-Spitzen.
- ⬜ **M16 Trend Radar:** Watchlist, YouTube Data API, Twitch API, Trend Score, LLM-Kategorien, Auto-Pipeline. Weitere Plattformen mit Gratis-API prüfen.
- ⬜ **M17 Selbstlernen:** echte Zahlen erfassen, Gewichte kalibrieren, Korrekturen → Prompts/Voreinstellungen.
- ⬜ **M18 Sprechererkennung:** pyannote community-1, Perspektivenwechsel zwischen Sprechern im Reframing.

## Danach – Folgeprojekt (eigenes Projekt, erst nach ClipForge)
- **Automatischer Video-Editor** für eigene Videos (YouTube, TikTok, Reels): automatischer Schnitt (Pausen, Füllwörter, Versprecher), Effekte, Bilder/B-Roll, Designs, Sounds und Musik. Wiederverwenden aus ClipForge: Transkript mit Wortzeiten, Render-Pipeline, ASS-Untertitel, Stile als JSON, Reframing, LLM-Anbindung.

Die Reihenfolge von Phase 3 bis 5 kann sich ändern, sobald klar ist, wie viele Clips du postest (viele → M15/M16 früher, wenige → M10/M13 früher).
