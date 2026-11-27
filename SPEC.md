# SPEC.md – ClipForge (Arbeitstitel)

Stand: 2026-11-27, Version 0.1 (Entwurf zur Freigabe)

## 1. Ziel
Ein kostenloses, lokal laufendes KI-Clipping-Tool für Windows. Aus langen Videos (Streams, Podcasts, Interviews, YouTube, eigene Aufnahmen) macht es automatisch kurze vertikale Clips mit Wort-für-Wort-Untertiteln, Reframing und Bewertung. Zuerst für dich, später als Produkt für andere.

**Leitprinzipien**
1. Lokal zuerst, Budget 0 CHF. Cloud nur optional und nach OK.
2. Jede Stufe ist ein eigenes Modul mit JSON-Ein- und -Ausgabe und Cache.
3. CPU funktioniert immer. Intel GPU/NPU wird genutzt, wo es messbar schneller und stabil ist.
4. Die KI schlägt vor, du entscheidest. Jede Korrektur wird gespeichert.
5. Keine Hindernisse: Jedes Video, das sich laden lässt, kann ohne Rückfragen oder Warnungen geclippt werden.

## 2. Nutzung (aus deinen Antworten)
- **Inhalte:** beliebige Videos (eigene und fremde), ohne Rechte-Abfragen oder Warnungen.
- **Videoarten:** alle (Gaming mit Facecam, eine Person, Podcast mit 2+ Personen, eigene Aufnahmen).
- **Sprachen:** alle, die Whisper erkennt. Die Untertitel kommen immer in der gesprochenen Sprache, ohne Übersetzung. Schweizerdeutsch wird als Hochdeutsch geschrieben (siehe RISKS.md R16).
- **Tempo/Qualität:** einstellbar über Profile `fast`, `balanced` und `quality`. Die Werte kommen aus BENCHMARKS.md.
- **Menge:** noch unklar, deshalb ist die Roadmap ausgewogen (Automatik und Prüfung abwechselnd).
- **Produktform:** offen. Der Kern ist so gebaut, dass er als Desktop-App oder hinter einer Web-App laufen kann.

## 3. Funktionen und Akzeptanzkriterien

Legende: **[M1]** = MVP, **[Mx]** = späterer Meilenstein (siehe ROADMAP.md).

### F1 Import
- [M1] Lokale Datei (MP4, MOV, MKV, WebM) oder YouTube-Link als Eingabe.
- [M1] Modus A: komplett laden (max. 1080p).
- [M9] Modus B: zuerst nur Metadaten und Audio laden und analysieren, danach nur die gewählten Abschnitte in voller Qualität. Dazu ein Puffer von 60 s vor und nach jeder Szene (konfigurierbar) und Nachladen bei Bedarf.
- [M9] Weitere Plattformen über yt-dlp: Twitch-VODs, Kick, X, Instagram, TikTok (wo yt-dlp sie unterstützt). Optional Browser-Cookies (`cookies_from_browser` in der Konfiguration) für Inhalte, auf die dein eigener Account Zugriff hat.
- **Akzeptanz M1:** `clipforge run <datei|url>` läuft für eine MP4 ohne Internet und für einen YouTube-Link durch. Ein zweiter Lauf verwendet den Cache und lädt nichts neu.

### F2 Transkript
- [M1] Wortzeiten, automatische Spracherkennung, faster-whisper CPU int8 mit `vad_filter=True` (gegen erfundenen Text bei Stille und Musik). Die Whisper-Segmente (bis ca. 30 s, oft über Satzgrenzen) werden in **Satz- bzw. Pausen-Einheiten** neu aufgeteilt und bekommen dann ihre IDs.
- [M3] Profile mit verschiedenen Modellgrössen und Gerätewahl (CPU/GPU/NPU) aus den Benchmarks. Sprache pro Job überschreibbar.
- [M18] Sprechererkennung.
- **Akzeptanz M1:** `transcript.json` enthält Satz-Einheiten mit IDs, Wörter mit Start, Ende und Wahrscheinlichkeit sowie die erkannte Sprache. Auf einem Testvideo mit von Hand markierten Wortzeiten liegen mindestens 90 % der Wortstarts innerhalb von 0.2 s.

### F3 Szenenauswahl
- [M1] Das LLM liest das nummerierte Transkript und wählt Segment-IDs. Bei Quellen bis 60 Min geschieht das in einem Aufruf, bei längeren Quellen in einfachen Blöcken ohne Ranking. **Auswahl und Score kommen in einem einzigen Aufruf.** Der Code rechnet die Zeiten. Pydantic-Validierung und Nachfrage bei ungültigem JSON. Als Modell dient das, was M0 als stabil und schnell genug misst (Reserve: Qwen3.5-9B).
- [M4] Signale: YouTube-Heatmap, Lautstärke, Lachen, Szenenwechsel. [M15] Twitch-Clips (`view_count`, `vod_offset`) und Chat-Spitzen.
- [M5] Überlappende Blöcke, gemeinsames Ranking mit Paarvergleichen, Rubrik mit Beispielen, versionierte Prompts.
- [M5] Pro Szene: **Kontextstart, Höhepunkt, Ende**, Begründung, Sicherheit (0–1) und bis zu 3 Varianten (kurz, mittel, lang).
- **Akzeptanz M1:** bis zu 3 Clips (genau 3 bei Quellen ab 10 Min) mit 20–60 s, ohne Überlappung, jeweils mit Titel, Begründung und Score.

### F4 Schnitt und Reframing
- [M1] Start und Ende rasten an Wortgrenzen ein (mit Satzgrenze, wenn sie innerhalb von 3 s liegt). Statischer Crop auf das **dominante Gesicht**: Gesichter werden zu Spuren gruppiert, und die längste Spur gewinnt (nicht der Median aller Gesichter, sonst landet der Crop bei zwei Personen zwischen ihnen). Ohne Gesicht wird die Bildmitte genommen. Gesichtsanalyse auf einem 720p-Proxy mit dem Full-Range-Modell, damit kleine Facecams erkannt werden.
- [M6] Tracking (Glättung + Totzone), Reset bei Szenenwechsel, dezenter Zoom beim Höhepunkt. Layouts: `face_center`, `facecam_top_gameplay_bottom`, `split_two`, `blur_background` (Fallback). Sprecherwechsel kommen in M18 (braucht Sprechererkennung).
- **Akzeptanz M1:** Ausgabe 1080×1920. Gemessen wird, indem im fertigen Clip erneut Gesichter erkannt werden: Bei Clips mit Gesicht liegt es in mindestens 90 % der Stichproben horizontal im mittleren Drittel. Hinweis: Aus 1080p-Quellen entsteht durch das Hochskalieren (Faktor 1.78) ein etwas weicheres Bild, was ok ist.

### F5 Untertitel
- [M1] ASS Wort für Wort (aktuelles Wort hervorgehoben), mit FFmpeg eingebrannt, eine Standardvorlage und eine Schrift mit OFL-Lizenz. Dazu ein SRT-Export.
- [M7] Stilvorlagen als JSON, Safe Zones pro Plattform, nicht über Gesichtern, hervorgehobene Schlüsselwörter, Hook-Text.
- [M1] `style.json` enthält in M1 nur die Felder, die wirklich gerendert werden (Schrift, Grösse, Farben, Position). Das volle Editor-Modell wächst mit M7 und M13.
- **Akzeptanz M1:** Die Untertitel nutzen die Wortzeiten aus F2 (gleiches Messverfahren) und liegen im gemeinsamen sicheren Bereich.

### F6 Viral Score
- [M1] Score 0–100 mit kurzer Begründung, im selben LLM-Aufruf wie die Auswahl (F3).
- [M8] Teilnoten: Hook (erste 3 s), Emotion, ohne Kontext verständlich, Pointe, Tempo und Länge, Trendbezug, Bild und Ton. Gewichte in der Konfiguration. [M17] Kalibrierung mit echten Zahlen.

### F7 Qualitätscheck
- [M8] Technische Prüfungen: Länge, kein Start oder Ende mitten im Wort, Stille, Lautheit (Ziel ca. −14 LUFS), Gesicht im Bild, Untertitel in der Safe Zone, schwarze Bilder. Dazu ein strenger LLM-Kritiker. Bei Mängeln höchstens 2 Korrekturrunden, sonst Status `needs_review`.

### F8 Teile
- [M12] Zu lange Clips werden an natürlichen Pausen geteilt, mit «Teil 1/2» und Cliffhanger.

### F9 Trend Radar (später)
- [M16] Watchlist, YouTube Data API und Twitch API, Trend Score (Aufrufe pro Stunde, Engagement, Ausreisser gegenüber dem Kanal-Median), Kategorisierung durch das LLM und automatischer Lauf der Top-Videos.

### F10 Selbstlernen (später)
- [M17] Echte Zahlen erfassen (zuerst manuell oder per CSV), Gewichte kalibrieren. Korrekturen (KI gegen dich) verbessern Prompts und Voreinstellungen.

### F11 Export
- [M1] 9:16, 1080×1920, MP4, H.264, AAC, 30 fps (oder Quell-fps, falls ≤ 30).
- [M11] Optional 4:5, 1:1 und 16:9. Tracking nur einmal, Ausschnitt pro Format. Plattform-Presets in `config/platforms.toml` (Safe Zones, Maximallänge, Quelle, Datum). Vorschau mit eingeblendeten Safe Zones.

### F12 Editor (Datenmodell ab M1, Oberfläche ab M13)
- Alle Stile als JSON im 1080×1920-Raster, nie fest im Code. Jedes Feld kennt `ai_value` und `user_value`.
- «Auf KI-Vorschlag zurücksetzen», «Auf alle Clips anwenden», Rückgängig/Wiederholen, eigene Vorlagen, häufige Änderungen werden zur neuen Voreinstellung.
- Vorschau und Export nutzen dieselbe ASS-Datei, dieselben Schriften und dieselbe Renderlogik (libass).

### F13 Prüfliste und Grenzen
- [M10] Liste aller Vorschläge: ansehen, annehmen, ablehnen, anpassen.
- [M13] Zeitleiste über das ganze Quellvideo, Grenzen per Ziehen (auch über den KI-Vorschlag hinaus), «Ende +5 s», «bis Satzende», Klick auf ein Wort setzt Start oder Ende. Einrasten an Wort- und Satzgrenzen.
- Nach jeder Anpassung werden Untertitel und Reframing neu berechnet, und nur dieser Clip wird neu gerendert.
- Korrekturen landen in `corrections.jsonl` (Trainingsdaten).

## 4. Nichtziele (vorerst)
- Kein Live-Clipping während eines Streams.
- Keine Übersetzung oder Synchronisation.
- Kein automatisches Posten auf Plattformen.
- Keine Mehrbenutzer-Web-App und keine Konten (nur vorbereitet über FastAPI in M14).
- Kein NVIDIA/CUDA-Pfad (der Code bleibt aber hardware-neutral, damit er später ergänzt werden kann).
- Kein Knacken von DRM-Kopierschutz oder Paywalls (Inhalte mit eigenem Login gehen über Cookies).
- Keine generierten Inhalte (B-Roll, KI-Stimmen, KI-Avatare).
- Mac/Linux werden nicht aktiv unterstützt, aber auch nicht verbaut (Pfade über `pathlib`).

## 5. Qualitätsziele
- **Tempo:** Das Ziel pro Profil wird erst nach den Messungen in M0 in BENCHMARKS.md festgelegt. Als grober Wunsch gilt für `balanced`: 1 h Quelle in höchstens 30 Min bis zu den fertigen Clips.
- **Robustheit:** Fällt eine optionale Stufe aus (Heatmap, GPU), läuft der Job weiter und notiert eine Warnung im Manifest.
- **Reproduzierbarkeit:** gleiche Eingabe + gleiche Einstellungen = gleiche Ausgabe (bis auf LLM-Rauschen, Temperatur niedrig).
- **Tests:** Jede Stufe hat Unit-Tests mit kleinen Testdateien. Ein End-to-End-Test läuft mit einem 2-Minuten-Video und einer **festen LLM-Antwort (Mock)**, damit er reproduzierbar ist. Ein zweiter, langsamer Test nutzt das echte LLM und läuft nur auf Wunsch.
- **Robuste Eingaben:** Videos mit variabler Bildrate (OBS, Handy) werden zuerst auf konstante Bildrate gebracht. Pfade mit Umlauten und langen Namen müssen funktionieren.

## 6. Auswahl von Bibliotheken und Modellen
- Gewählt wird nach Qualität, Tempo und Stabilität auf deinem Laptop. Es gibt keine Lizenz-Einschränkungen.
- Eigene und importierte Dateien funktionieren immer, ganz ohne Internet.
- API-Schlüssel (Twitch, YouTube Data API, Cloud-LLM) liegen in `.env`.
