# Ideen aus GitHub-Clip-Repos

Stand: 2026-11-30. Das ist eine Ideenliste, kein Auftrag. Gebaut wird erst, wenn der Nutzer ClipForge mehr nutzt und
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
