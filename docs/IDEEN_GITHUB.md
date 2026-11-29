# Ideen aus GitHub-Clip-Repos

Stand: 2026-11-30 (Teil 2: Markt und Nutzer weiter unten). Das ist eine Ideenliste, kein Auftrag. Gebaut wird erst, wenn der Nutzer ClipForge mehr nutzt und
eine Idee freigibt. Jede Idee wird dann wie bisher gemessen (Golden Set, BENCHMARKS.md), bevor sie Standard wird.
Fremder Code wird nicht kopiert. Wir übernehmen nur die Idee und bauen sie sauber als Stufe in ClipForge ein.

## 1. Die angeschauten Repos

| Repo | Sterne | Zuletzt aktiv | Kurz |
|---|---:|---|---|
| [zhouxiaoka/autoclip](https://github.com/zhouxiaoka/autoclip) | 18 615 | 2026-11 | Desktop-App, Live-Aufnahmen (OBS, Twitch, Kick), 36 Vorlagen, «Stil klonen», MCP, eigene Studie dazu, was Aufrufe bringt |
| [mutonby/openshorts](https://github.com/mutonby/openshorts) | 10 080 | 2026-11 | Docker und Cloud-Version mit Abo, Split-Layout mit Untertiteln auf der Naht, Editor, Auto-Posting |
| [Anil-matcha/AI-Youtube-Shorts-Generator](https://github.com/Anil-matcha/AI-Youtube-Shorts-Generator) | 6 636 | 2026-11 | einfaches CLI, Viral-Rubrik, lange Videos in überlappenden Stücken, Duplikate entfernen |
| [FujiwaraChoki/supoclip](https://github.com/FujiwaraChoki/supoclip) | 4 321 | 2026-11 | Web-App und iOS-App, Twitch/Kick, Rückmeldung der Aufrufe steuert die Auswahl |
| [ClipsAI/clipsai](https://github.com/ClipsAI/clipsai) | 704 | 2024-01 (still) | Python-Bibliothek: Themen-Abschnitte mit TextTiling, Ausschnitt folgt dem Sprecher (Mundbewegung und Sprecher-Erkennung) |
| [artbyjazi/autoclip](https://github.com/artbyjazi/autoclip) | 610 | 2026-08 | lokal mit Ollama, sehr ähnlich wie ClipForge, `doctor`-Befehl |
| [NaufalRizqullah/opensource-clipping](https://github.com/NaufalRizqullah/opensource-clipping) | 570 | 2026-11 | Kamera-Wechsel zum Sprecher, Musik mit Ducking, B-Roll, Mehrfach-Hook am Anfang |
| [xixihhhh/hotclip](https://github.com/xixihhhh/hotclip) | 531 | 2026-11 | Live-Clips (Danmaku-Chat), Gesichtsausdruck als Signal, Fachwort-Liste, Lernen aus Aufrufen, A/B-Tests |

**ClipsAI** ist seit Januar 2024 still. Die Ideen darin sind gut, als Bibliothek nehmen wir sie aber nicht: Sie ist alt und
braucht Pyannote mit Hugging-Face-Token und WhisperX.

## 2. Was ClipForge schon hat (gleich gut oder besser)

- Auswahl mit KI und Score, Hook, Begründung, Rubrik, 3 Längen → alle Repos
- Mitfahrender Ausschnitt, Layouts split, facecam und blur → OpenShorts, opensource-clipping
- Wort-genaue Untertitel, Stile, farbige Schlüsselwörter, 24 Schriftsysteme → überall, bei uns breiter
- Editor mit Live-Vorschau, Warteschlange, Fortsetzen nach Neustart → OpenShorts, HotClip
- KI-Anbieter frei wählbar, alles lokal möglich, MCP-Server → AutoClip, OpenShorts, SupoClip
- Lachen und Heatmap als Signal, gemessen auf dem Golden Set → **das hat keins der Repos**. Dort wird kaum gemessen.
- Kritiker und Qualitätsrunden, Serien mit Cliffhanger, eingebrannte Untertitel erkennen → selten oder fehlt
- Lautheit (loudnorm) und VAD bei Whisper → vorhanden

## 3. Ideen, nach Nutzen sortiert

Aufwand: S = klein (unter einem Tag), M = mittel, L = gross.

| # | Idee | Woher | Passt zu | Aufwand | Warum |
|---|---|---|---|---|---|
| **I1** | **Anfang mit Gesicht oder Aktion:** Die ersten ~1.5 s eines Clips sollen ein Gesicht oder eine sichtbare Aktion zeigen. Startpunkt leicht verschieben oder Score abziehen | AutoClip-Studie (158 Clips, im gleichen Kanal verglichen) | `boundaries`, `qc`, `score` | S | Die Studie zeigt: Das entscheidet sich schon bei der Wahl des Startpunkts, nicht im Schnitt. Wir haben Gesichter schon (YuNet) |
| **I2** | **Ausschnitt folgt dem Sprecher:** Wer gerade spricht, erkannt an der Mundbewegung plus Sprecher-Erkennung. Bei 2+ Personen zur sprechenden Person schneiden | ClipsAI, opensource-clipping, HotClip | **M18** Sprecher-Erkennung, `reframe` | M | Grösster sichtbarer Gewinn bei Podcasts und Interviews |
| **I3** | **Chat-Signal mit Spam-Schutz:** zählen, *wie viele verschiedene* Leute schreiben (nicht wie viele Nachrichten), Emotes und «LOL/KEKW» gewichten. Erst wenn Chat, Lachen und Lautstärke **gleichzeitig** ausschlagen, gilt es als starker Moment | HotClip | **M15** Twitch-Signale | M | Ein einzelnes Signal täuscht oft (Musik ist laut, Spam füllt den Chat) |
| **I4** | **Gesichtsausdruck als Signal:** kleines ONNX-Modell (FER+, wenige MB) findet Lachen, Staunen und Aufregung im Bild | HotClip | `signals` | S–M | Läuft auf den Gesichtern, die `track` schon findet. Hilft bei Videos ohne Heatmap. Zuerst auf dem Golden Set messen |
| **I5** | **Fachwort-Liste:** Namen und Marken einmal korrigieren, dann gilt das für alle Videos (Whisper-Prompt plus Ersetzen nach dem Transkript) | HotClip | `transcribe`, Prüfliste (Wortkorrekturen gibt es schon pro Job) | S | Wir haben die Korrekturen schon in `review.json` und `corrections.jsonl`. Sie müssten nur global gelten |
| **I6** | **Lernen aus echten Aufrufen:** Aufrufe und Likes der geposteten Clips importieren (CSV oder API), mit den Merkmalen des Clips abgleichen, Gewichte anpassen | SupoClip, HotClip (mit A/B-Tests) | **M17** Selbstlernen | M–L | Der einzige Weg zu «besser als Zufall» ohne Heatmap. Braucht eigene Clips mit Aufrufen |
| **I7** | **Ordner beobachten / OBS:** Eine fertige Aufnahme (OBS, Twitch-VOD) im Ordner startet den Lauf automatisch | AutoClip, HotClip | Live-Clipping-Idee, Warteschlange (M14) | S–M | Ein einfacher erster Schritt zu Live-Clips, ganz ohne Streaming-Technik |
| **I8** | **Vorhandene Untertitel nutzen:** Hat ein YouTube-Video gute Untertitel (keine automatischen), Whisper überspringen | AutoClip (1h43 in 7.5 min) | `ingest`, `transcribe` | S | Spart Zeit. Wortzeiten wären dann geschätzt, darum nur als Option |
| **I9** | **Füllwörter und Pausen schneiden:** «ähm», lange Pausen und Atmer im Clip wegschneiden (Jump Cuts) | HotClip, opensource-clipping | neue Stufe zwischen `boundaries` und `render` | M | Clips wirken schneller. Untertitel-Zeiten müssen mitwandern |
| **I10** | **Musik mit Ducking:** leise Hintergrundmusik aus einem eigenen Ordner, wird beim Sprechen automatisch leiser (FFmpeg sidechain) | opensource-clipping | `render`, `styles/` | S | Einfach, gehört aber ins Stil-Profil und ist standardmässig aus |
| **I11** | **Stil von einem Beispiel-Clip übernehmen:** Ein Clip, der gefällt, wird hineingezogen, die KI liest Schrift, Farben und Position heraus und macht daraus ein eigenes `styles/<name>.toml` | AutoClip «Style Cloner» | M7 Stile | M | Nett für Nutzer ohne Design-Wissen. Braucht ein Bild-Modell |
| **I12** | **Podcast nur mit Ton:** reines Audio wird zum Video mit Wellenform und grossen Zitaten | HotClip | `reframe`/`render` | S–M | Öffnet ClipForge für reine Podcasts |
| **I13** | **Split mit Untertiteln auf der Naht:** Bei zwei Personen übereinander stehen die Untertitel genau auf der Trennlinie und verdecken niemanden | OpenShorts | `captions` (Layout `split`) | S | Kleiner Feinschliff am vorhandenen Split-Layout |
| **I14** | **Score relativ im Lauf:** Scores nach Rang innerhalb des Videos neu verteilen, damit «85» immer gleich viel heisst | HotClip | `score` | S | Weniger Schwankung zwischen Läufen und Prompts |
| **I15** | **Auto-Posting und Zeitplan:** Clips direkt auf TikTok, YouTube und Instagram posten oder planen | OpenShorts, SupoClip, opensource-clipping | ganz am Schluss | L | Braucht Freigaben der Plattformen und eigene Konten. Darum zuletzt |

**Nicht übernehmen:**
- KI-Schauspieler, KI-Voice-over, Synchronisation und Stock-B-Roll: weg vom Kern (gute Clips aus echten Videos).
- Repos, die sich als «Vollversion» kommerzieller Tools ausgeben (z. B. `opusclip-business`): nicht anschauen, nichts laden.

## 4. Vorschlag für später

Die Ideen passen gut zur vereinbarten Reihenfolge:

1. **Sofort klein und billig** (wenn wieder gearbeitet wird): I1, I5, I13, I14.
2. **M15 Twitch:** I3 und I7 dazunehmen.
3. **M18 Sprecher:** I2 dazunehmen.
4. **Signale ausbauen:** I4 messen. Nur übernehmen, wenn es auf dem Golden Set besser als Lachen allein ist.
5. **M17 Selbstlernen:** I6 (braucht echte Aufrufzahlen der eigenen Clips).
6. Danach nach Wunsch: I8–I12, ganz am Schluss I15.

---

# Teil 2: Markt und Nutzer (Recherche 2026-11-30)

Angeschaut: die kommerziellen Tools (OpusClip, Vizard, Klap, Submagic, Munch, Eklipse, StreamLadder), Bewertungen
(Trustpilot, G2, Capterra, Test-Blogs) und weitere Repos (z. B. [Clips Kitty](https://github.com/ColinGPT9/clips-studio),
763 Sterne, und [Clip-Anything](https://github.com/SamurAIGPT/Clip-Anything), 323 Sterne).
Vorsicht: Viele Vergleiche stammen von Anbietern selbst. Preise und Prozentzahlen widersprechen sich zwischen den Quellen.

## 5. Was die kommerziellen Tools gut machen

| Tool | Preis (ca., Monat) | Stärke |
|---|---|---|
| OpusClip | ab $15 | gilt als beste Auswahl, Viral-Score, «ReframeAnything» folgt auch bewegten Personen, Planen und Posten |
| Vizard | ab $14.50 (Jahr) bis $29 | sehr lange Videos, schnell, gute Untertitel |
| Klap | ab $14 (Jahr) bis $29 | sehr einfach, pro Clip bezahlt |
| Submagic | ab $19 | beste Untertitel und Effekte, aber kein Zuschnitt, Video-Länge begrenzt |
| Munch | ca. $38–49 | Marketing, Trend-Daten |
| Eklipse | – | Twitch: Kill-Feed, Chat-Tempo, Lautstärke-Spitzen |

## 6. Was die Nutzer wollen und worüber sie klagen

| # | Wunsch / Klage (wie oft) | Quelle | ClipForge heute |
|---|---|---|---|
| N1 | **Clip beginnt oder endet mitten im Satz.** Vizard nennt das selbst die häufigste Klage. (sehr oft) | Vizard-Blog, Bewertungen | gut: Stufe `boundaries` schneidet an Satzgrenzen, Kritiker prüft. Auf dem Golden Set messen, wie oft es trotzdem passiert |
| N2 | **Bei 2+ Personen ist die falsche Person im Bild.** Häufigste Klage bei Podcasts. Wer nicht in die Kamera schaut, wird verloren. (sehr oft) | Tests OpusClip vs. Vizard | teilweise: split pro Abschnitt (neu), folgen. Fehlt: wer *spricht* (I2, M18) |
| N3 | **Die KI verpasst die besten Momente.** Man muss nachkontrollieren. (oft) | G2, GetApp, Substack | Heatmap gut, ohne Heatmap schwach. Prüfliste ist da. Lernen aus Aufrufen (I6, M17) |
| N4 | **Fehler in den Untertiteln**, vor allem bei mehreren Sprechern. (oft) | Trustpilot, Tests | Wortkorrektur im Editor ist da. Fachwort-Liste fehlt (I5) |
| N5 | **Credits, Limits, Wasserzeichen, Projekte laufen nach 3 Tagen ab.** (oft) | Preis-Seiten, Trustpilot | **Vorteil ClipForge:** lokal, keine Limits |
| N6 | **Langsam, fehlgeschlagene Projekte, Qualität schwankt.** (oft) | Trustpilot OpusClip | Warteschlange mit Fortsetzen. Tempo okay (ca. 7 min für 18 min Video) |
| N7 | **Alle Clips sehen gleich aus** («template fatigue»). (manchmal) | Test-Blogs | 4 Stile. Mehr Stile und Stil-Kopie (I11) |
| N8 | **Untertitel-Position passt nicht nach Layout-Wechsel.** (Vizard) | Test-Blog | **gelöst:** Untertitel weichen Gesichtern aus, Naht bei split |
| N9 | **Streamer:** Clips aus 6–8-Stunden-VODs, Chat-Tempo plus Lautstärke. «Just Chatting» ist am schwersten. (oft) | Eklipse, Choppity | Modus B lädt nur Abschnitte. Chat fehlt (M15, I3) |
| N10 | **Podcaster:** richtige Sprecher-Namen, reiner Ton (RSS), ganzes Transkript | Podcast-Rankings | Transkript ist da. Sprecher (M18), Ton-Podcast (I12) fehlen |
| N11 | **Direkt posten und planen** | fast alle Tools | fehlt (I15) |
| N12 | **Alles auf dem eigenen PC, nichts hochladen** (Open-Source-Nutzer) | Repos | **Vorteil ClipForge** |

## 7. Was andere haben und ClipForge noch nicht (neue Ideen)

| # | Idee | Wer hat es | Aufwand | Nutzen |
|---|---|---|---|---|
| **I16** | **Suche mit eigenem Wunsch** («Clip Anything»): Du schreibst «alle Stellen, wo sie über Geld reden» oder «die lustigsten Fails». Die Auswahl sucht genau danach | OpusClip ClipAnything, Clip-Anything, Clips Kitty «Ask» | S–M | hoch: einfach (ein Feld plus Prompt-Variante), passt zu `select` |
| **I17** | **Titel, Beschreibung und Hashtags pro Plattform** zum Kopieren (heute gibt es nur Titel) | Clips Kitty, opensource-clipping, OpenShorts | S | hoch: spart Arbeit bei jedem Post |
| **I18** | **Vorschaubild (Cover)**: gutes Standbild mit grossem Titel | AutoClip, OpenShorts, HotClip | S | mittel |
| **I19** | **Marke:** Logo oder Wasserzeichen, Intro/Outro-Karte pro Profil | Clips Kitty, opensource-clipping, OpusClip | S | mittel: wichtig für Kanäle mit Marke |
| **I20** | **Mit Worten nachbessern** («Clip 2 später anfangen, Untertitel grösser»), die KI ändert die Einstellungen | Clips Kitty «AI edit chat» | M | mittel: geht teilweise schon über MCP mit Claude |
| **I21** | **Ersteller-Profil:** lernt pro Kanal, welche Themen und Titel passen | Clips Kitty, SupoClip | M | passt zu M17 |
| **I22** | **Lange Fassung:** 16:9-Highlight-Video aus mehreren Momenten (Best-of, Stream-Zusammenfassung) | Clips Kitty, Twitch «Recaps» | M | mittel: für YouTube-Hauptkanal |
| **I23** | **Export in Schnittprogramme** (DaVinci Resolve / Premiere als XML oder EDL), um dort weiterzuarbeiten | Profi-Wunsch, selten angeboten | S–M | für Leute mit Editor |
| **I24** | **Untertitel übersetzen:** Clip auf Deutsch, Untertitel auf Englisch (oder umgekehrt) | OpusClip, Vizard, Clips Kitty | M | mittel: mehr Reichweite. Wir haben 24 Schriften schon |
| **I25** | **Sport-Modus:** Tore und Körbe über die Spielstand-Anzeige erkennen | Clips Kitty | L | nur wenn du Sport clippst |
| **I26** | **Reaktions-Videos:** Webcam oben, das angeschaute Video unten | Clips Kitty | S | facecam-Layout gibt es schon fast |

**Nicht übernehmen:** KI-Schauspieler, KI-Stimmen und Synchronisation (weg vom Kern), Handy-App, Team-Arbeitsplätze (erst mit Web-App, siehe WEBAPP.md).

## 8. Was ClipForge besser macht als die meisten

- läuft lokal, ohne Credits, Limits und Wasserzeichen (N5, N12)
- misst die Auswahl auf einem Golden Set. Das macht keiner der Konkurrenten öffentlich.
- Heatmap und Lachen als Signale, Kritiker-Runde, Serien mit Cliffhanger
- Untertitel weichen Gesichtern und Safe Zones aus (N8), 24 Schriftsysteme
- eingebrannte Original-Untertitel werden erkannt und entfernt
- KI frei wählbar (lokal oder Cloud), MCP-Server

## 9. Empfohlene Reihenfolge für später (wenn du ClipForge mehr nutzt)

1. **Kleine Gewinne:** I17 (Hashtags und Beschreibung), I16 (Suche mit eigenem Wunsch), I1 (Anfang mit Gesicht), I5 (Fachwort-Liste)
2. **M15 Twitch** mit I3 und I7, dann **M18 Sprecher** mit I2 (löst N2, die häufigste Klage)
3. **Aussehen:** I19 (Marke), I18 (Cover), I13, mehr Stile (N7)
4. **M17 Lernen** mit I6 und I21
5. Rest nach Bedarf: I22, I24, I23, I9, I12, ganz am Schluss Posten (I15)

---

# Teil 3: Wünsche des Nutzers (2026-11-30)

| # | Idee | Heute | Was neu dazukommt | Aufwand |
|---|---|---|---|---|
| **I27** | **Interaktive Video-Zeitleiste im Editor:** genau sehen, wo im ganzen Video der Clip liegt, und ihn selbst verschieben, verlängern oder kürzen | Die Prüfliste hat oben eine Zeitleiste des ganzen Videos (Clips als Balken, Heatmap, weitere Momente). Start und Ende lassen sich ändern, aber nicht direkt in einer Zeitleiste ziehen | Im Editor eine Zeitleiste mit Zoom: links und rechts **Griffe zum Ziehen** (Start/Ende), Wellenform des Tons, kleine Vorschaubilder, die Wörter des Transkripts darunter (Klick auf ein Wort = Schnitt dort), Heatmap und Lachen als Kurve, KI-Vorschlag als Schatten zum Vergleichen, Abspielen ab jeder Stelle, Tastatur (Pfeile = ±0.1 s), Einrasten an Wort- und Satzgrenzen. Speichern geht über `review.json` (wie heute die Zeiten) | M–L |
| **I28** | **ClipForge mit dem KI-Video-Editor verbinden** (Folgeprojekt, siehe ROADMAP «Danach»): wenn der Editor fertig ist, ein Programm statt zwei | Der KI-Editor ist noch nicht gebaut | Knopf «Im Editor öffnen» pro Clip (Clip mit Transkript, Untertiteln, Stil und Zuschnitt als Projekt übergeben). Umgekehrt im Editor «Clips finden» mit der ClipForge-Pipeline. Gleiche Bausteine teilen: Transkript mit Wortzeiten, ASS-Untertitel, Stile, Reframing, LLM-Anbindung, Warteschlange. Ein gemeinsames Projektformat (JSON), damit nichts doppelt berechnet wird. Am Schluss eine Oberfläche mit zwei Bereichen: «Clips» und «Bearbeiten» | L |

**Reihenfolge:** I27 passt gut zu den kleinen Gewinnen, weil es die Prüfliste direkt besser macht. I28 kommt erst, wenn der KI-Editor existiert.

| # | Idee | Heute | Was neu dazukommt | Aufwand |
|---|---|---|---|---|
| **I29** | **Drag and Drop in der Prüfliste** | Neue Videos nur mit getipptem Dateipfad oder Link im Dialog «Neues Video» | Videos (auch mehrere) oder Links aus dem Browser auf die Seite ziehen → landen in der Warteschlange. Datei wird in Stücken nach `data/uploads/` hochgeladen (mit Fortschrittsbalken, Abbrechen), nur Videoformate, gleicher Schutz «nur von diesem Computer». Später im Editor: Logo, Musik oder Untertitel-Datei hineinziehen | S–M |
| **I30** | **Jedes Video clippen können** (Nutzer will das wirklich) | yt-dlp mit festen Einstellungen. Bekannt offen: `curl_cffi` fehlt (Kick, TikTok), Twitch/Kick-Abschnitte ungetestet | Eine Kette von Umwegen, die der Reihe nach probiert wird, und eine klare Meldung, welcher Schritt geklappt hat: 1) yt-dlp automatisch aktualisieren; 2) Browser-Imitation (`curl_cffi`); 3) Cookies aus deinem eigenen Browser (Videos, die du selbst sehen kannst: Altersgrenze, Mitglieder, private Links); 4) andere Formate und Clients von yt-dlp; 5) Proxy/VPN für Ländersperren; 6) Datei hochladen (I29); 7) **letzter Weg: Bildschirmaufnahme** des abgespielten Videos (FFmpeg nimmt Fenster und Ton auf), geht bei fast allem, was im Browser läuft. Nicht dabei: Entschlüsseln von DRM-Streams (z. B. Netflix) | M |
