# RISKS.md – Pre-Mortem

Stand: 2026-11-27. Die Leitfrage lautet: «Es ist Ende 2027, und ClipForge ist gescheitert. Warum?»
Bewertung: W = Wahrscheinlichkeit, A = Auswirkung (H hoch, M mittel, N niedrig).

## 1. Projekt und Vorgehen

| # | Risiko | W | A | Gegenmassnahme | Frühwarnzeichen |
|---|---|---|---|---|---|
| R1 | **Zu viel auf einmal.** Der Endausbau hat 13 Bereiche, und das Projekt wird nie «fertig». | H | H | Strikter MVP (nur M1), kleine Meilensteine von höchstens ca. 1 Woche, Nichtziele in SPEC.md und kein Feature ohne Akzeptanzkriterium. | Ein Meilenstein dauert länger als 2 Wochen. |
| R2 | **Code wird für dich unverständlich.** Du bist Einsteiger und kannst ihn später nicht pflegen. | M | H | Einfache Struktur (eine Datei pro Stufe), Pydantic-Modelle als «Wörterbuch» der Daten, Tests, kleine Commits und CLAUDE.md aktuell halten. | Du kannst nicht mehr sagen, was eine Stufe macht. |
| R3 | **Überengineering.** Cache, Manifest und Plugins werden zum Selbstzweck. | M | M | Cache = Hash der Eingaben + Parameter + Stufenversion, mehr nicht. Keine Plugin-Systeme vor dem 2. echten Anwendungsfall. | Mehr Infrastruktur- als Feature-Code. |
| R4 | **Schlechte Clip-Auswahl.** Das Tool liefert langweilige Clips und ist damit wertlos. | H | H | Golden Set und Evaluationsskript ab M2, mehrere Signale, Paarvergleiche, Korrekturen loggen. Jede Änderung an Prompts wird gemessen. | Du verwirfst die meisten Vorschläge. |
| R5 | **Falsche Messgrösse.** Überlappung mit Heatmap und Twitch-Clips ist nicht dasselbe wie Viralität. | M | M | Mehrere Metriken (Heatmap-Treffer, Twitch-Clip-Treffer, deine Bewertung 1–5) und später echte Zahlen (M17). | Score steigt, aber deine Bewertung nicht. |

## 2. Hardware und Laufzeit

| # | Risiko | W | A | Gegenmassnahme | Frühwarnzeichen |
|---|---|---|---|---|---|
| R6 | **RAM reicht nicht.** Qwen3.6-35B-A3B in Q4 braucht laut Unsloth ca. 22 GB. Die iGPU teilt sich die 32 GB mit Windows (ca. 6–8 GB) und Whisper. | H | H | Whisper und LLM strikt nacheinander, Modell nach jeder Stufe entladen, kleine Kontextfenster (Blöcke), 9B-Reservemodell. Messen im Tempotest. | Auslagerungsdatei wächst, Tempo bricht ein. |
| R7 | **Intel GPU/NPU-Pfade instabil.** Für Lunar Lake und Arrow Lake gibt es Berichte über Abstürze und Müll-Ausgabe mit Vulkan in llama.cpp/Ollama. Für Panther Lake (dein Chip) gibt es kaum Erfahrungswerte. | H | M | CPU ist immer der Fallback. Gerätewahl pro Stufe aus BENCHMARKS.md, automatischer Rückfall bei Fehlern und Plausibilitätsprüfung der Ausgabe (z.B. gültiges JSON, Wortrate). Treiberversion in BENCHMARKS.md notieren. | Unterschiedliche Ergebnisse auf GPU und CPU. |
| R8 | **Python 3.14 ist zu neu.** Nicht alle KI-Pakete (ctranslate2, openvino) haben schon Wheels dafür. | H | M | Projektumgebung mit uv und **Python 3.12** in einem eigenen venv. Deine globale Installation bleibt unberührt. | `pip install` will kompilieren. |
| R9 | **Laptop drosselt** (Hitze, Akku), und die Tempotests sind verfälscht. | M | M | Tests nur am Netzteil, Windows-Energiemodus notieren, je 3 Durchläufe, Median. Analyse in kleiner Auflösung mit wenigen Bildern pro Sekunde. | Grosse Streuung zwischen den Läufen. |
| R10 | **Quick Sync fehlt im FFmpeg-Build** oder liefert schlechte Qualität. | M | M | Beim Start `ffmpeg -encoders` prüfen. Reihenfolge: `h264_qsv` → `libopenh264` → `libx264` (nur zum Entwickeln). | Rendern dauert länger als das Video. |
| R11 | **Speicher voll.** Ein 8-h-Stream in 1080p hat 20–30 GB. | M | M | Modus B (nur Abschnitte laden), automatisches Aufräumen, Datenordner konfigurierbar (externe SSD), Warnung unter 50 GB frei. | Weniger als 50 GB frei. |
| R28 | **Variable Bildrate** (OBS, Handy) führt zu Versatz zwischen Bild und Ton. | M | M | Beim Import auf konstante Bildrate umwandeln (ingest). | Untertitel driften gegen Ende. |
| R29 | **Windows-Pfade** mit Umlauten, Leerzeichen oder über 260 Zeichen brechen FFmpeg-Filter. | M | M | Eigene kurze Dateinamen, FFmpeg mit relativem `cwd`, Testfall mit Umlaut-Pfad. | Fehler im `subtitles`-Filter. |

## 3. Quellen und Daten

| # | Risiko | W | A | Gegenmassnahme | Frühwarnzeichen |
|---|---|---|---|---|---|
| R12 | **yt-dlp bricht** (YouTube-Änderungen, Deno-Pflicht seit 2025.11, Fehler 403, PO-Token, Sperren). | H | M | yt-dlp regelmässig aktualisieren (`clipforge update-tools`), Deno ≥ 2.3 installieren, Browser-Cookies als Option. Lokale Dateien funktionieren immer. Das Golden Set liegt lokal, Tests brauchen kein Internet. | Warnungen zu «n challenge», 403 oder fehlenden Formaten. |
| R13 | **Heatmap fehlt oft.** «Most Replayed» gibt es nur bei Videos mit genug Aufrufen. | H | N | Die Heatmap ist ein optionales Signal. Fehlt sie, werden die Gewichte der anderen Signale neu verteilt. | – |
| R14 | **Kick hat keine offizielle Clips/VOD-API.** Es gibt eine öffentliche API, aber Clips und VODs sind dort nicht dokumentiert. | H | N | Kick über yt-dlp. Inoffizielle Endpunkte nur als optionales Signal, weil sie jederzeit brechen können. | Kick-Signal fehlt plötzlich. |
| R15 | **Twitch-Chat-Wiedergabe** ist nicht offiziell abrufbar. | M | N | Chat-Signal optional über TwitchDownloader-CLI. | – |

## 4. Sprache und Transkript

| # | Risiko | W | A | Gegenmassnahme | Frühwarnzeichen |
|---|---|---|---|---|---|
| R16 | **Schweizerdeutsch** wird schlecht erkannt, und Whisper schreibt es als Hochdeutsch. | H | M | Testvideos mit Mundart im Golden Set. Spezialmodelle vergleichen (Flix-AI/flix-swissgerman-full, Flurin17/whisper-large-v3-turbo-swiss-german). Untertitel auf Hochdeutsch, bei Bedarf Hinweis «unsichere Erkennung». | Viele Wörter mit niedriger Wahrscheinlichkeit. |
| R17 | **Falsche Spracherkennung** bei Musik-Intro oder Sprachmix. | M | M | Sprache in mehreren Fenstern erkennen und per Mehrheit entscheiden. Manuell überschreibbar pro Job. | Untertitel in der falschen Sprache. |
| R18 | **Ungenaue Wortzeiten.** Untertitel laufen auseinander, Schnitt mitten im Wort. large-v3-turbo hat schwächere Wortzeiten und erfindet Text bei Stille oder Musik. | M | H | `vad_filter=True`, Grenzen auf Wortränder einrasten plus kleiner Puffer, QC-Prüfung «kein Start mitten im Wort». Wortzeiten schon in M1 gegen ein von Hand markiertes Video messen. Später optional Forced Alignment. | Untertitel kommen sichtbar zu früh oder zu spät. |

## 5. Bild und Rendern

| # | Risiko | W | A | Gegenmassnahme | Frühwarnzeichen |
|---|---|---|---|---|---|
| R19 | **Reframing ruckelt** oder folgt der falschen Person (Zuschauer, Poster, Gameplay-Figuren). Kleine Facecams werden auf zu kleinen Proxys nicht erkannt. | H | M | Proxy in 720p, Full-Range-Gesichtsmodell, dominante Gesichtsspur statt Median, Glättung + Totzone, Tracker-Reset bei Szenenwechsel, Gesicht nur behalten, wenn es über mehrere Bilder stabil ist. Fallback: unscharfer Hintergrund. Layout pro Clip änderbar. | Kamera «zittert». |
| R20 | **Vorschau ≠ Export** im Editor. | M | H | Eine einzige Quelle: ASS-Datei + dieselben Schriftdateien. Im Browser libass über WebAssembly (z.B. JASSUB, zu prüfen), beim Export libass in FFmpeg. Vergleichstest per Screenshot. | Abweichende Zeilenumbrüche. |
| R31 | **Quelle hat eigene eingebrannte Untertitel** (im Tempotest gefunden). Unsere Untertitel überdecken sie oder doppeln den Text. | M | M | Texterkennung im Bild (z.B. Bereich mit konstantem Text unten) in M7. Dann eigene Untertitel höher setzen oder den Bereich wegschneiden, QC-Prüfung «Text überlappt». | Zwei Untertitel-Ebenen im Clip. |
| R21 | **Plattformvorgaben ändern sich** (Safe Zones, Maximallänge). Quellen widersprechen sich schon heute. | H | N | Werte in `config/platforms.toml` mit Quelle und Datum. Gemeinsamer sicherer Bereich als konservative Schnittmenge. Vorschau mit Overlay. | – |

## 6. Kosten

| # | Risiko | W | A | Gegenmassnahme | Frühwarnzeichen |
|---|---|---|---|---|---|
| R24 | **Cloud-LLM kostet oder gibt Daten weiter.** Die Kimi-K3.1-Pro-API hat kein Gratiskontingent (mind. 1 USD Aufladung), und die Bedingungen von Drittanbietern (ModelScope) sind unklar. | M | N | Cloud nur für Vergleichstests und nur nach deinem OK. Kostenlimit im Code, Schlüssel nur in `.env`. | – |

## 7. LLM

| # | Risiko | W | A | Gegenmassnahme | Frühwarnzeichen |
|---|---|---|---|---|---|
| R25 | **LLM-Laufzeit macht Probleme.** Unsloth meldet Probleme bei Community-GGUFs von Qwen3.6 in Ollama, es gibt aber einen offiziellen Ollama-Tag `qwen3.6:35b-a3b`. | N | M | Eine Schnittstelle für alle Laufzeiten: OpenAI-kompatible HTTP-API (LM Studio, llama.cpp-Server, Ollama, OpenVINO). Im Tempotest mehrere Laufzeiten vergleichen. | Ladefehler. |
| R26 | **Ungültiges JSON oder erfundene Zeiten.** Der «Thinking»-Modus von Qwen stört das JSON, und ein zu kleines `num_ctx` schneidet das Transkript stillschweigend ab. | M | M | Das LLM wählt nur Segment-IDs, der Code rechnet die Zeiten. Thinking aus, `num_ctx` explizit setzen, `prompt_tokens` prüfen. Pydantic-Validierung, bis zu 2 Nachfragen, sonst Fallback auf Signal-Ranking. JSON-Schema-Modus der Laufzeit nutzen. | Hohe Nachfragequote. |
| R30 | **LLM-Server läuft nicht** oder das Modell ist nicht geladen. Der Job bricht erst nach dem langen Transkript ab. | M | N | Vorabprüfung beim Start, vor der ersten teuren Stufe. | – |
| R27 | **Lange Videos sprengen den Kontext** (10-h-Stream ≈ 100k Wörter). | H | M | Überlappende Blöcke (z.B. 10 Min, 1 Min Überlappung), Vorfilter über Signale, danach gemeinsames Ranking. | – |

## Ungeprüfte Annahmen (werden im Tempotest oder in M1/M2 geprüft)

1. Qwen3.6-35B-A3B läuft auf 32 GB mit brauchbarem Tempo (Ziel > 10 Tokens/s) **und** nachdem Whisper entladen ist.
2. OpenVINO-Whisper auf GPU oder NPU ist schneller als faster-whisper auf der CPU, **bei gleicher Qualität** und mit Wortzeiten (laut Release Notes seit OpenVINO 2026.0 vorhanden).
3. Die NPU bringt für Whisper oder Gesichtserkennung einen echten Vorteil und nicht nur Stromersparnis.
4. MediaPipe findet Gesichter in Facecams (klein, Ecke, Gaming-Licht) zuverlässig genug.
5. `h264_qsv` ist im gewählten FFmpeg-Build vorhanden und läuft auf deinem Chip.
6. yt-dlp lädt bei Modus B Abschnitte schnell und genau genug (Keyframes, HLS bei Twitch).
7. Ein lokales LLM wählt Szenen fast so gut wie ein starkes Cloud-Modell.
8. Die Heatmap-Überlappung ist ein brauchbarer Ersatz für «gute Szene».
9. Eine Wortzeit-Genauigkeit von ±0.2 s reicht für Wort-für-Wort-Untertitel.
10. Der statische Crop auf die dominante Gesichtsspur reicht für ein brauchbares MVP, auch bei Podcasts mit 2 Personen.
