# ClipForge – Anleitung

ClipForge macht aus langen Videos kurze Hochformat-Clips mit Untertiteln. Alles läuft auf deinem Computer.
Die KI, die die besten Stellen aussucht, kannst du frei wählen: gratis und lokal oder mit deinem eigenen API-Key.

English version: [GUIDE.md](GUIDE.md)

## 1. Was du brauchst

| | Minimum | Gut |
|---|---|---|
| System | Windows 10/11 (macOS und Linux gehen auch, sind aber weniger getestet) | Windows 11 |
| RAM | 16 GB (dann eine Cloud-KI wählen) | 32 GB (für die lokale Standard-KI) |
| Grafik | keine (alles läuft auch auf der CPU) | Intel-Grafik (Whisper und Rendern sind schneller) |
| Speicher | 10 GB frei | 50 GB frei (Videos sind gross) |

## 2. Installation

1. **Programme installieren.** Öffne PowerShell und führe diesen Befehl aus:
   ```powershell
   winget install astral-sh.uv Gyan.FFmpeg DenoLand.Deno
   ```
   - uv installiert Python und die Pakete.
   - FFmpeg schneidet die Videos.
   - Deno braucht yt-dlp für YouTube-Links.

   Danach PowerShell schliessen und neu öffnen.
2. **Projekt holen.** Kopiere den ClipForge-Ordner auf deinen Computer. Öffne PowerShell in diesem Ordner
   (im Explorer: Rechtsklick → «Im Terminal öffnen») und führe aus:
   ```powershell
   uv sync
   ```
   Das lädt Python 3.12 und alle Pakete in den Ordner `.venv` (ca. 1 GB).
3. **Modelle laden.** Dieser Befehl lädt die Erkennung von Gesichtern und Lachen (5 MB). Wenn du eine Intel-Grafik
   hast, lädt er auch Whisper für die Grafik (790 MB):
   ```powershell
   uv run clipforge models
   ```
   `uv run clipforge models --check` zeigt, was da ist und was fehlt.
4. **KI wählen.** Der Assistent fragt dich Schritt für Schritt (siehe Kapitel 3):
   ```powershell
   uv run clipforge setup
   ```
5. **Starten:**
   ```powershell
   uv run clipforge ui
   ```
   Der Browser öffnet die Prüfliste (http://127.0.0.1:8765). Füge bei «Neues Video» einen Link oder einen
   Dateipfad ein und starte. Ein 20-Minuten-Video dauert etwa 5 bis 10 Minuten.
   Beenden: Knopf **«ClipForge beenden»** unten im Menü (oder Ctrl+C im Fenster). Danach zeigt die Seite, wie du
   wieder startest, auch aus einem anderen Ordner: `uv run --directory "<ClipForge-Ordner>" clipforge ui`.

Optional: Für Untertitel in Chinesisch, Arabisch, Hindi, Thai usw. lädst du einmal die passenden Schriften
mit `uv run clipforge fonts` (ca. 30 MB).

## 3. Welche KI soll ich wählen?

Die KI liest das Transkript, findet die besten Momente und schreibt Titel. Du wählst sie mit `uv run clipforge setup`
oder auf der Seite **Einstellungen** in der Prüfliste.

| Deine Lage | Empfehlung | Kosten |
|---|---|---|
| 32 GB RAM, keine Kosten, alles privat | **Ollama** mit `qwen3.6:35b-a3b` ([ollama.com](https://ollama.com), dann `ollama pull qwen3.6:35b-a3b`, ca. 24 GB) | gratis, ca. 4 Min. pro Video |
| Du nutzt schon LM Studio, llama.cpp oder vLLM | den passenden Eintrag wählen, Server starten, Modell aus der Liste nehmen | gratis |
| Wenig RAM oder ein langsamer PC | **Gemini** oder **Groq** (beide mit Gratis-Stufe) | gratis bis klein |
| Beste Titel und Begründungen | **Claude** (`claude-opus-5-5`) oder ein grosses OpenAI-Modell | bezahlt nach Textmenge. Ein Video schickt das Transkript und einige kurze Aufrufe. Den genauen Betrag siehst du auf der Verbrauchsseite des Anbieters |
| Viele Modelle mit einem Key ausprobieren | **OpenRouter** | je nach Modell |
| Eigener Server (Firma, Cloud-GPU) | **Anderer OpenAI-kompatibler Server**: Adresse (`https://…/v1`) und Modell eintragen | je nach Server |

So kommst du zu einem Key: Der Assistent zeigt dir die Seite des Anbieters. Dort meldest du dich an, erstellst einen
Key und fügst ihn im Assistenten ein. Der Key landet nur in der Datei `.env` in deinem Projektordner.

**Ehrlich gemessen:** Ohne weitere Hinweise wählt eine KI nur nach dem Text nicht viel besser als der Zufall.
Viel besser wird die Auswahl durch:
- **YouTube-Links mit «Meistgesehen»-Kurve:** ClipForge nutzt diese Daten automatisch. Mit Abstand am wirksamsten.
- **Twitch-VODs (`twitch.tv/videos/…`):** ClipForge liest den Chat (wo er explodiert) und die Clips der Zuschauer.
  Ohne Konto und ohne Key, Einstellungen unter `[twitch]` in `config/pipeline.toml`.
- **Lachen und Applaus im Ton:** die Datei aus `clipforge models`.
- **Deine Entscheide in der Prüfliste:** Du nimmst an, lehnst ab und kürzt. Die Prüfliste zeigt immer alle
  gefundenen Momente, nicht nur die fertigen Clips.

Eine teure KI macht vor allem die Titel und Begründungen besser, die Treffer weniger.

## 4. Transkription (Whisper)

| Wahl | Wann | Kosten |
|---|---|---|
| **Lokal** (Standard) | immer möglich. Mit Intel-Grafik schnell (18 Min. Video in ca. 1 Min.), sonst auf der CPU langsamer | gratis |
| **Groq Whisper** | ohne passende Grafik, wenn es schnell gehen soll | Gratis-Stufe |
| **OpenAI Whisper** | wenn du schon einen OpenAI-Key hast | bezahlt |

Wenn die Cloud-Transkription scheitert (Key falsch, kein Internet), macht ClipForge automatisch lokal weiter.
Eine NVIDIA-Grafik wird für Whisper noch nicht genutzt. Dort ist Groq oft schneller.

## 5. Profile

| Profil | Wofür |
|---|---|
| `fast` | schnell ausprobieren (kleineres Whisper) |
| `balanced` | Standard: gute Qualität, gute Zeit |
| `quality` | genaueste Transkription (CPU, langsamer), beste Bildqualität |

Wähle das Profil in den Einstellungen als Standard oder pro Video (`--profile fast`).

## 6. So arbeitest du am besten

1. **Videos sammeln:** Füge mehrere Links in der Prüfliste ein oder nutze `uv run clipforge queue add <link1> <link2>`.
   Sie laufen nacheinander. Du kannst sie verschieben, pausieren und abbrechen.
2. **Plattform wählen:** z. B. TikTok und Shorts. Dann stimmen Format und Safe Zones: Untertitel und Titel
   liegen nicht unter den Knöpfen der App. In der Vorschau zeigt die Taste **S** die Safe Zone.
3. **Prüfen:** Pro Clip siehst du Score, Begründung und Qualitätsprüfung.
   - Annehmen oder ablehnen.
   - Den Titel ändern.
   - Start und Ende verschieben.
   - Falsche Wörter im Untertitel korrigieren.
4. **Editor (Taste B):** Stil, Grösse, Farbe und Position der Untertitel ändern, ebenso Layout und Zoom. Unter «Texte im Video» schaltest du jeden Text an oder aus und schreibst ihn um: Hook-Text am Anfang, Teil-Etikett («Teil 1/16»), Fortschrittsbalken, Cliffhanger-Karte und ihre zweite Zeile («Teil 2 folgt»).
   Die Vorschau zeigt genau das, was später exportiert wird. Gute Einstellungen speicherst du als Vorlage.
5. **Neu rendern:** Es werden nur die geänderten Clips neu gemacht.
6. **Posting-Paket:** Pro Plattform gibt es `export/kit_<plattform>.zip` mit Video, Cover-Bild und Text
   (Titel, Beschreibung, Hashtags). Ohne gewählte Plattform: TikTok, Shorts und Reels.
7. **Herunterladen:** Die Dateien gibt es pro Clip oder pro Plattform. Sie liegen auch im Ordner
   `data/jobs/<job>/export/`.

Nützliche Optionen (in der Prüfliste beim Hinzufügen oder im Terminal bei `clipforge run`):

| Option | Bedeutung |
|---|---|
| `--variant short\|medium\|long` | kurze (ca. 25 s), normale oder lange Clips (ca. 55 s) |
| `--series on` | längere Geschichten in Teile schneiden («Teil 1/3») mit Cliffhanger am Ende |
| `--parts 60` | das ganze Video der Reihe nach in gleich lange Teile von ca. 60 s schneiden (Teil 1, Teil 2 …), ohne KI-Auswahl; `--parts-from 2:30 --parts-to 12:00` nur ein Bereich. In der Prüfliste: «Neues Video» → «Ganzes Video in Teilen» oder auf der Seite eines Videos «In Teile schneiden» |
| `--content gameplay` | Spiele-Video (Roblox, Minecraft …): Action, Reaktionen und Bewegung zählen, Webcam oben und Spiel unten. `auto` (Standard) erkennt es selbst am Titel oder an fehlender Sprache, `talk` schaltet es aus. In der Prüfliste: Reiter «Aussehen» → «Inhalt» |
| `--layout auto\|crop\|blur\|black\|split\|facecam` | Bildaufteilung. `split` für zwei Personen, `facecam` für Gaming |
| `--style default\|clean\|pop\|minimal` | Aussehen der Untertitel |
| `--hook on\|off` | Titel oben in den ersten Sekunden |
| `--hook-style box\|card\|impact` | Aussehen des Titels: Box (wie der Stil), weisse Karte, oder gross und farbig mit Sprung |
| `--depth blur\|title\|both` | Tiefen-Look: Hintergrund hinter der Person weich (`blur`) oder grosser Titel hinter der Person (`title`, am besten mit Layout crop). Braucht einmal `clipforge models` (6 MB) |
\| `--progress-bar on` \| dünner Balken, der sich über den Clip füllt (am Rand der Safe Zone) |
| `--collection on` | zusätzlich ein Best-of-Video aus den Clips, mit Kapitelkarten (`export/best_of.mp4`) |
| `--captions off` | ohne Untertitel |
| `--brand on` | dein Logo und Outro (Dateien in `[brand]` von `config/pipeline.toml` eintragen, z. B. `data/brand/logo.png`). Einzeln abwählbar mit `logo_on`/`outro_on` |
| `--caption-lang en` | Untertitel übersetzt in diese Sprache |
| `--tight-cut on` | lange Pausen zwischen den Wörtern herausschneiden (schneller Schnitt) |
| `--language de` | Sprache fest vorgeben (sonst automatisch) |
| `--burned-subs crop\|cover\|keep` | was mit Untertiteln geschieht, die schon im Video sind |
| `--clips 5` | höchstens so viele fertige Clips |
| `--cookies-from-browser chrome` | für Videos, die eine Anmeldung brauchen |
| `--subs datei.srt` | eigene Untertitel (.srt/.vtt) statt Whisper verwenden, am besten mit `--language de` |

**Drag & Drop:** Zieh ein Video (oder mehrere) einfach in die Prüfliste im Browser. Es wird nach `data/uploads/` kopiert
und kommt sofort in die Warteschlange. Die Kopie kannst du später mit dem Ordner löschen, wenn die Clips fertig sind.

**Ordner beobachten** (z. B. für OBS-Aufnahmen): `uv run python -m clipforge watch add "C:\Pfad\zu\OBS"`.
Solange die Prüfliste läuft, kommen neue Aufnahmen dort automatisch in die Warteschlange, sobald die Datei
fertig geschrieben ist. `watch list` zeigt die Ordner, `watch off` pausiert.

**Eigene Standardwerte:** In `config/local.toml` unter `[pipeline]` überschreibst du einzelne Werte aus
`config/pipeline.toml` nur für dich, z. B. so viele Clips wie möglich:
```toml
[pipeline]
"clips.moments_per_10min" = 12
"clips.max_moments" = 40
"clips.render_min_score" = 0
"clips.render_max" = 40
```
Messungen (eval) nutzen diese Werte nie.

**Selbstlernen:** Füge in der Prüfliste beim Clip unter «Gepostet» den Link deines Posts ein (YouTube Shorts, TikTok,
Instagram). ClipForge holt die Aufrufe nach 1, 3 und 7 Tagen (ohne Konto). Sperrt eine Plattform das, trägst du die
Zahlen von Hand ein. Die Seite «Gelernt» (oder `uv run clipforge learn`) zeigt, was ClipForge aus deinen Entscheiden
und den Zahlen ableitet: wie stark Signale zählen, ab welchem Score gerendert wird, Länge, Layout, Stil, Hook.
Nichts ändert sich von selbst: «Übernehmen» schreibt den Wert in `config/local.toml` unter `[learned]`,
«Zurücksetzen» nimmt ihn wieder weg. Score-Vorschläge kommen erst ab 30 Clips aus 3 Videos.

**Wer spricht (zwei oder mehr Personen):** ClipForge hört die Stimmen und ordnet jede Stimme einem Gesicht zu. Der
Ausschnitt springt dann zu der Person, die gerade spricht, auch bei `auto` (statt des unscharfen ganzen Bildes). Dafür
braucht es die Sprecher-Modelle aus `uv run clipforge models` (32 MB). Ohne sie folgt der Ausschnitt wie bisher dem
Mund, der sich bewegt. Einstellungen in `[speakers]` in `config/pipeline.toml` (`enabled = false` schaltet es aus).

**Ablage (z. B. Google Drive):** Mit Google Drive für Desktop erscheint dein Drive als Laufwerk `G:`. Trag in
`config/local.toml` ein:
```toml
[paths]
copy_to = "G:/Meine Ablage/ClipForge"
```
Nach jedem Lauf kopiert ClipForge den fertigen Ordner `export/` dorthin (`<Datum>_<Titel>_<Job>`), Drive lädt ihn hoch.
Wird ein Video neu gerendert, ersetzt die Kopie die alte. Fehlt das Laufwerk, läuft alles normal weiter, nur ohne Kopie.
Lief Drive beim Lauf nicht, kopierst du später in der Prüfliste über das Download-Menü: **In Google Drive kopieren**
(der Eintrag zeigt auch, ob und wann schon kopiert wurde).

**Platz sparen:** In der Ablage liegt jeder Clip nur einmal (die Posting-Ordner haben dort nur Titelbild und Text, keine ZIPs). Nach der Kopie löscht ClipForge auf dem PC das heruntergeladene Quellvideo und den Ton (`[storage] clean_after_copy = true`). Auch die fertigen Clips werden auf dem PC gelöscht (`[storage] clean_clips_after_copy = true`): sie liegen dann nur noch in der Ablage, und die Prüfliste spielt sie von dort ab (Google Drive muss laufen). Renderst du das Video später neu, holt ClipForge die Clips aus der Ablage zurück und lädt die Quelle wieder herunter; Whisper, die KI-Auswahl und unveränderte Clips laufen nicht nochmals. Die ZIP-Pakete der Prüfliste entstehen erst beim Herunterladen. Alte Jobs räumst du einmal so auf: `uv run clipforge clean --sources`.

**Archiv:** Testvideos und Messläufe (Golden Set, `data/eval`, `data/bench`, `data/train`) verschiebst du mit `uv run clipforge clean --archive` in den Ordner aus `config/local.toml` `[paths] archive_to` (z. B. Google Drive). Kleine Dateien bleiben. Vor einer neuen Messung holst du sie mit `uv run clipforge clean --unarchive` zurück.

**Speicher-Seite:** Im Menü unter **Speicher** siehst du, wo ClipForge Dateien ablegt (Arbeitsordner, Google Drive, Modelle, Sprach-KI, Programm), wie viele GB jeder Ort belegt und wie viel Prozent der Festplatte. «Ordner öffnen» zeigt den Ordner im Explorer. Für Prozente beim Google-Speicher trägst du seine Grösse in `config/local.toml` ein: unter `[pipeline]` die Zeile `"usage.storage_quota_gb" = 15`.

**Trend-Radar** (Kanäle beobachten): auf der Seite «Trend-Radar» oder mit
`uv run clipforge radar add @kanal twitch.tv/name`. Alle 30 Minuten schaut ClipForge die neuesten Videos dieser
Kanäle an. Läuft ein Video viel besser als sonst bei diesem Kanal (Trend-Score ab 75, also etwa doppelt so viele
Aufrufe wie üblich im gleichen Alter), kommt es von selbst in die Warteschlange (ohne Tageslimit, ausser du setzt `max_per_day`).
Kein Konto und kein Key nötig. `radar check` prüft sofort, `radar list` zeigt Kanäle und Treffer, `radar off` pausiert.
Einstellungen (Score, Limit, Länge, Wörter, KI-Kategorien) unter `[radar]` in `config/pipeline.toml`.
Mit **Alle Videos** neben einem Kanal siehst du alle seine Videos (auch Shorts und Livestreams bzw. Twitch-Highlights),
neueste zuerst. Pro Video: **Clips finden** oder **In Teile** (ganzes Video der Reihe nach in Teile schneiden).

## 7. Mit einem KI-Assistenten steuern (MCP)

Claude Desktop, Claude Code, Cursor und andere Programme können ClipForge über MCP bedienen. Du schreibst dann
z. B.: «Mach Clips aus diesem Link für TikTok und sag mir, welche gut sind.» Wie du das einrichtest, steht in
[MCP.md](MCP.md).

## 8. Datenschutz

- **Lokale KI und lokales Whisper:** Nichts verlässt deinen Computer, ausser dem Download des Videos.
- **Cloud-KI:** Der Anbieter bekommt den Text des Transkripts, aber nicht das Video.
- **Cloud-Whisper:** Der Anbieter bekommt die Tonspur.
- **Keys** stehen nur in `.env`, deine Wahl nur in `config/local.toml`. Beide Dateien kommen nie ins Git.
  Wenn du `config/local.toml` löschst, gelten wieder die Standardwerte.

## 9. Häufige Probleme

| Meldung | Lösung |
|---|---|
| `Ollama is not reachable` | Ollama-App starten (Symbol unten rechts) |
| `Ollama model '…' not installed` | `ollama pull <modell>` ausführen, oder in `setup` ein anderes Modell wählen |
| `key rejected (401)` | Key falsch oder abgelaufen: `uv run clipforge setup` und neu eingeben |
| `rate limit or credit used up (429)` | Gratis-Stufe aufgebraucht oder zu schnell. Kurz warten oder Guthaben aufladen. ClipForge versucht es selbst 3-mal |
| `face model missing` | `uv run clipforge models` |
| YouTube-Link scheitert | yt-dlp aktualisieren: `uv lock --upgrade-package yt-dlp` und dann `uv sync`. Deno muss installiert sein |
| Video braucht Anmeldung | `--cookies-from-browser chrome` (oder edge, firefox) |
| PC wird sehr langsam | Die lokale KI braucht viel RAM. Andere Programme schliessen oder eine Cloud-KI wählen |
| `Failed to spawn: clipforge` / «Anwendungssteuerungsrichtlinie hat diese Datei blockiert» | Windows blockiert die Startdatei `clipforge.exe`. Stattdessen über Python starten: `uv run python -m clipforge ui` (geht mit jedem Befehl, z. B. `uv run python -m clipforge run <link>`) |
| Port 8765 belegt | `uv run clipforge ui --port 8766` |
| Was ist eingestellt? | `uv run clipforge setup --check` (mit `--test` ein kurzer Testaufruf an die KI) |

## 10. Wo liegt was?

| Ort | Inhalt |
|---|---|
| `data/jobs/<job>/export/` | fertige Clips und `overview.html` mit allen Momenten |
| `data/queue.json` | Warteschlange |
| `.env` | deine Keys |
| `config/local.toml` | deine Wahl (KI, Whisper, Profil, Datenordner) |
| `config/*.toml`, `styles/` | alle Standardwerte. Du kannst sie ändern, sie gelten aber für alle |

Alte Arbeitsordner löschst du mit `uv run clipforge clean --older-than 14`. Nur Quellvideos, Ton und doppelte Clips (die Jobs bleiben): `uv run clipforge clean --sources`.
