# BENCHMARKS.md – Tempotests und Standardwerte

Stand: 2026-11-27. Laptop: HP OmniBook 5 Flip 14, Core Ultra 7 355 (8 Kerne), Intel Graphics (4 Xe3), Intel NPU, 32 GB RAM, Windows 11, am Netzteil.
Treiber: Grafik 32.0.101.9175 (Nov. 2026), NPU 32.0.100.4841 (Juli 2026). Software: OpenVINO 2026.4.1, faster-whisper 1.2.1 (CTranslate2 4.9.1), Ollama 0.40.18, LM Studio (llama.cpp), FFmpeg 9.1 (gyan.dev full), yt-dlp 2026.11.23, Deno 2.9.8, Python 3.12.16.
Testmaterial: YouTube k9LRyn0sMGQ (18:28 Min, Englisch, 1080p). Rohdaten in `benchmarks/results/` (nicht im Git), Skripte in `benchmarks/`.

## 1. Download (yt-dlp, YouTube)
| Test | Zeit | Grösse | Rate |
|---|---|---|---|
| Ganzes Video 1080p (Modus A) | 237 s | 297 MB | 1.3 MB/s |
| Nur Tonspur, ganzes Video (Modus B, Schritt 1) | 10.7 s | 17 MB | 1.6 MB/s |
| Ein 2-Min-Abschnitt 1080p (Modus B, Schritt 2) | 59 s | 26 MB | – |

→ Bei kurzen Videos lohnt sich Modus B nicht, bei Streams über ca. 1 h deutlich. **Standard: Modus A bis 45 Min Quelle, darüber Modus B.**
Keine der 4 Testvideos hatte eine Heatmap (R13 bestätigt).

## 2. Whisper (5 Min Audio, Englisch)
RTF = Rechenzeit ÷ Audiolänge (kleiner = schneller). WER und Zeitabweichung gegenüber faster-whisper large-v3-turbo (Beam 5, VAD) als Referenz.

| Engine | Modell | Gerät | RTF | 1 h Audio in | WER | Wortzeit Median / 90 % | RAM |
|---|---|---|---|---|---|---|---|
| faster-whisper | small | CPU | 0.340 | 20 Min | 13.5 % | 0.02 / 0.22 s | 0.7 GB |
| faster-whisper | large-v3-turbo | CPU | 0.363 | 22 Min | Referenz | Referenz | 1.7 GB |
| OpenVINO | small int8 | CPU | 0.114 | 7 Min | 15.1 % | 0.02 / 0.22 s | 1.2 GB |
| OpenVINO | large-v3-turbo int8 | CPU | 0.229 | 14 Min | 9.6 % | 0.01 / 0.20 s | 2.3 GB |
| OpenVINO | small int8 | GPU | 0.055 | 3.3 Min | 15.7 % | 0.02 / 0.22 s | 1.6 GB |
| **OpenVINO** | **large-v3-turbo int8** | **GPU** | **0.039** | **2.3 Min** | **9.5 %** | **0.01 / 0.20 s** | 2.0 GB |
| OpenVINO | small int8 | NPU | 0.033 | 2 Min | 15.0 % | – (keine Wortzeiten) | 1.4 GB |
| OpenVINO | large-v3-turbo int8 | NPU | 0.038 | 2.3 Min | 12.6 % | – (keine Wortzeiten) | 3.0 GB |

Befunde:
- **GPU gewinnt.** Sie ist ca. 9× schneller als die beste CPU-Variante, mit Wortzeiten, und lädt in ca. 6 s.
- **NPU:** Wortzeiten lassen den Prozess abstürzen (Exit-Code 4). Ohne Wortzeiten ist die NPU nicht schneller als die GPU, und das Kompilieren dauert sehr lange (small 55 s, turbo 258 s). Deshalb wird die NPU für Whisper nicht genutzt.
- **Beam Search** wird von OpenVINO-Whisper nicht unterstützt (Sampler-Fehler), also nur greedy.
- **Achtung:** OpenVINO hat einen leisen Satz mit 27 Wörtern ausgelassen, den faster-whisper (mit VAD) erkannt hat. Die übrigen Abweichungen sind meist Schreibvarianten (gonna/going to, Slang).
- faster-whisper braucht Audio als Array (der Dateipfad-Weg scheitert an PyAV). Die Pipeline liefert ohnehin eine 16-kHz-WAV.

### 2b. Mundart und Hochdeutsch (2026-11-28, `eval/dialect.py score`, 4 Stücke à 30 s)
Wortfehlerrate (WER, tiefer ist besser) gegen Texte, die der Nutzer geprüft hat. Achtung: Die Texte sind Whispers eigene Ausgabe im ganzen Video, vom Nutzer nur durchgesehen, noch nicht Wort für Wort korrigiert. Die Zahlen messen also vor allem, wie stabil das Modell ist.

| Modell | Mittel | Hochdeutsch (2) | Schweizerdeutsch (2) |
|---|---|---|---|
| OpenVINO large-v3-turbo, GPU (balanced) | **0.19** | 0.12 | 0.27 |
| faster-whisper large-v3-turbo, CPU (quality) | 0.19 | 0.16 | 0.22 |
| OpenVINO small, GPU (fast) | 0.37 | 0.34 | 0.41 |

(Stand nach der Korrektur durch den Nutzer: im Mundart-Text nur 2 Wörter falsch („Eis“ statt „esse“). Der Nutzer findet die Mundart-Erkennung inhaltlich sehr gut. Die hohen WER-Werte kommen also vor allem daher, dass dasselbe Modell ein Stück allein anders schreibt als im ganzen Video, nicht von falsch verstandenem Inhalt.)

Befunde: Mundart hat etwa doppelt so viele Fehler wie Hochdeutsch. Das Profil `quality` ist nicht besser als `balanced`, nur langsamer. `small` (Profil `fast`) macht fast doppelt so viele Fehler.

## 3. Gesichtserkennung (300 Bilder, 720p, 5 Bilder/s)
| Engine | Gerät | ms/Bild | Bilder mit Gesicht |
|---|---|---|---|
| MediaPipe BlazeFace short-range | CPU | 2.6 | 183 |
| YuNet (OpenVINO) | CPU | 15.4 | (Zählfehler im Testskript) |
| YuNet (OpenVINO) | GPU | 9.6 | 291 |
| YuNet (OpenVINO) | NPU | 8.6 | 291 |

→ Alle Varianten sind schnell genug (ein 60-s-Clip unter 5 s). YuNet findet deutlich mehr Gesichter (MediaPipe short-range ist für nahe Gesichter gedacht). YuNet braucht Eingaben in Vielfachen von 32 (720 → 736 auffüllen). **Standard: YuNet auf der NPU** (entlastet die GPU, die für Whisper/Rendern frei bleibt), Fallback GPU → CPU. Die Trefferqualität wird in M1 mit echten Boxen geprüft.

## 4. Rendern (45-s-Clip, 1080p → 1080×1920, Crop + Scale + ASS + loudnorm)
| Encoder | Zeit | Tempo | Grösse |
|---|---|---|---|
| **h264_qsv** (Quick Sync, global_quality 23) | **4.3 s** | **10.6× Echtzeit** | 20 MB |
| libx264 veryfast, CRF 21 | 8.1 s | 5.6× | 25 MB |
| libx264 medium, CRF 21 | 19.3 s | 2.3× | 27 MB |

→ **Standard: h264_qsv**, Fallback libx264 veryfast. Ausgabe geprüft: 1080×1920, H.264, AAC 48 kHz, Untertitel sichtbar. Gefunden: Das Quellvideo hat eigene eingebrannte Untertitel (→ RISKS.md R31).

## 5. LLM (Qwen3.6-35B-A3B Q4_K_M, Auswahl von 3 Clips als JSON)
| Laufzeit | Gerät | Prompt | Transkript lesen | Antwort | Gesamt | Freier RAM min. | JSON |
|---|---|---|---|---|---|---|---|
| **Ollama** | **CPU** | 1'520 Tok. | **70 Tok/s** | **14.8 Tok/s** | **63 s** (inkl. 25 s Laden) | 0.2 GB | ✔ 3 Clips |
| Ollama | CPU | 5'810 Tok. | 57 Tok/s | 11.9 Tok/s | 146 s | 1.0 GB | ✔ 3 Clips |
| Ollama | GPU (Standard) | 1'520 Tok. | 51 Tok/s | 14.2 Tok/s | 70 s | 0.8 GB | ✔ |
| Ollama | GPU (Standard) | 5'810 Tok. | 50 Tok/s | 10.6 Tok/s | 166 s | 1.0 GB | ✔ |
| Ollama + `OLLAMA_IGPU_ENABLE=1` | GPU, alle Schichten | – | – | – | Fehler 500 | – | ✘ |
| Ollama + `OLLAMA_IGPU_ENABLE=1` | GPU, 20 Schichten | 1'520 Tok. | 19 Tok/s | 9.9 Tok/s | 163 s | 0.0 GB | ✔ |
| LM Studio | CPU | 1'520 Tok. | – | – | > 10 Min, abgebrochen | – | – |

Befunde:
- Ollama ignoriert die Intel-iGPU standardmässig («dropping integrated GPU»). Die «GPU»-Zeilen ohne Schalter liefen also auch auf der CPU.
- Mit iGPU passt das 22-GB-Modell nicht in den Grafik-Anteil des RAM, und Teil-Offload ist langsamer. **Das MoE-Modell läuft auf der CPU am besten.**
- **RAM ist der Engpass:** Bis auf 0.2 GB frei. Deshalb gilt: Whisper und LLM nie gleichzeitig, `keep_alive=0`, während eines Jobs keine grossen Programme offen.
- LM Studio (gleiche GGUF-Datei per Hardlink) war um ein Vielfaches langsamer. Vermutlich wegen Denk-Modus oder JSON-Grammatik, nicht weiter untersucht.
- Qualität: Gültiges JSON 4/4. Die gewählten Clips waren aber oft nur 1–2 Sätze lang. Der Prompt muss in M1 die Länge (20–60 s) erzwingen, zusätzlich prüft der Code.
- Hochrechnung 1 h Quelle (ca. 15'000 Tokens): ca. 4–5 Min.

### 5b. Echte Auswahl im Pipeline-Lauf (18-Min-Video, 2026-11-27, `benchmarks/bench_select.py`)
| Variante | Prompt | Transkript lesen | Antwort | Gesamt | Freier RAM min. | Momente |
|---|---|---|---|---|---|---|
| select_v1, jeder Satz einzeln | 10'778 Tok. | 39 Tok/s | 5.8 Tok/s | 351 s | 0.7 GB | 3 |
| select_v1, `num_thread=4` | 10'778 Tok. | 35 Tok/s | 5.6 Tok/s | 394 s | 0.8 GB | 3 |
| **select_v2, Blöcke à 8 s** | **5'172 Tok.** | **42 Tok/s** | **9.1 Tok/s** | **232 s** (−34 %) | 1.2 GB | **9** |

Befunde:
- Die Satz-Liste mit IDs und Zeiten kostet viele Tokens (2.2 Zeichen pro Token). Blöcke à 8 s halbieren den Prompt.
- Weniger Threads bringen nichts. Ein kleineres `num_ctx` brachte keinen messbaren Gewinn.
- Mit v2 liefert das LLM auch schwächere Momente mit tiefem Score, dadurch entsteht die Übersicht.

### 5c. Auswahl-Qualität auf dem grossen Golden Set (44 Videos mit Heatmap, 2026-11-27)
Kennzahl `norm` (0–1): mittlere Heatmap im Clip geteilt durch das beste 40-s-Fenster. Zufall = Clips gleicher Länge an zufälliger Stelle.

| Variante | norm | Zufall | Trefferquote | Datei |
|---|---|---|---|---|
| select_v2, nur Text | 0.343 | 0.345 | 0.30 | `eval/results/20261127-2209_v2_big.json` |
| select_v2 + Lachen (Gewicht 1.2) | **0.391** | 0.345 | 0.36 | `…2217_v2_laugh_default.json` |
| select_v3, nur Text | 0.376 | 0.346 | 0.35 | `…20261128-0104_v3_noheat_nolaugh.json` |
| **select_v3 + Lachen (Standard ohne Heatmap)** | **0.393** | 0.346 | 0.37 | `…20261128-0103_v3_noheat_laugh.json` |
| select_v3 + Heatmap (Gewicht 0.4) | **0.574** | 0.345 | 0.67 | `…1920_v3_heat.json` |

Einzelne Ton-Signale (Top-5-Fenster, ohne LLM, gegen Zufall): Lachen +0.063 ± 0.038, Rufe +0.044, Applaus +0.018, Musik ±0. Lachen-Gewicht: 1.0 → +0.031, 0.8 → +0.037, **1.2 → +0.048**, 2.0 → +0.035 (gepaart gegen v2, 31 von 44 Videos besser). Mehr Füll-Clips (5 statt 3) bringen nichts.

Bild-Signale (2026-11-28, 45 Videos, Bild 4 fps in 64×36, Top-5-Fenster gegen Zufall): Szenenwechsel +0.049 ± 0.040, Bewegung +0.039 ± 0.045, wenig Schnitte −0.049. Zusammen mit Lachen: Lachen + 0.5 × Schnitte nur +0.016 ± 0.025 über Lachen allein, also nicht sicher. **Entscheid:** nicht eingebaut (kostet Dekodierzeit, kein sicherer Gewinn). Bilddateien in 360p für die Ton-Videos: `uv run python eval/fetch.py --motion` (`data/golden/<id>.motion.mp4`, 0.96 GB).

Trainiertes Auswahl-Modell (Ranker, 2026-11-28): LightGBM (LambdaRank) auf 150 Heatmap-Videos, 40-s-Fenster alle 5 s, günstige Merkmale aus Ton-Ereignissen und Transkript (`eval/ranker.py`, Modell `models/ranker/cheap_v1.txt`). Fenster-Test auf dem Golden Set (Top-5-Fenster ohne LLM): Ranker 0.447 gegen Lachen 0.412, gepaart +0.035 ± 0.027, 27 von 45 Videos besser. Text-Vektoren (e5-small) und HuBERT-Ton-Vektoren lernen mit 150 Videos nur Rauschen (auch mit PCA 8), darum nicht benutzt. Ganze Pipeline (select_v3 ohne Heatmap, 45 Videos, gepaart gegen Lachen):

| Gewichte | norm | gepaart | besser / schlechter |
|---|---|---|---|
| Lachen 1.2 (Standard) | **0.402** | – | – |
| nur Ranker 1.0 | 0.391 | −0.011 ± 0.014 | 21 / 24 |
| Ranker 1.0 + Lachen 1.0 | 0.406 | +0.004 ± 0.015 | 24 / 20 |
| Ranker 2.0 + Lachen 0.5 | 0.399 | −0.003 ± 0.014 | 23 / 22 |
| nur Ranker, Signal-Gewicht 2.0 | 0.393 | −0.010 ± 0.015 | 22 / 22 |

**Entscheid:** In der ganzen Pipeline kein messbarer Gewinn (alles im Rauschen). Der Ranker bleibt eingebaut, aber mit Gewicht 0 (`[signals.weights] ranker`). Vermutung: LLM-Auswahl und Clip-Grenzen verwischen den kleinen Vorteil der Fenster-Wertung. Nächster Versuch wären deutlich mehr Trainingsvideos (500+). Ergebnisse: `eval/results/20261128-1324_*.json`.

Prompt select_v4 (2026-11-28, 45 Videos ohne Heatmap, mit Lachen, gepaart gegen select_v3 = 0.402; Bereich = 95-%-Bootstrap): v4 sagt zusätzlich Höhepunkt (`peak_seg`) und Rubrik (Hook, Auflösung, verständlich allein, Emotion, je 0–10).

| Lauf | norm | gepaart (95 %) | Trefferquote gepaart | besser / schlechter |
|---|---|---|---|---|
| v4, mittlere Länge (Standard) | 0.400 | −0.002 (−0.024 … +0.019) | −0.012 | 21 / 16 |
| v4, Rubrik-Mischung 0.5 | 0.401 | −0.002 (−0.023 … +0.020) | −0.011 | 20 / 18 |
| v4, nur Rubrik (1.0) | 0.397 | −0.006 (−0.026 … +0.013) | −0.028 | 20 / 19 |
| v4, kurze Variante (25 s) | 0.401 | −0.002 (−0.025 … +0.021) | −0.072 | 21 / 19 |
| v4, lange Variante (55 s) | 0.397 | −0.006 (−0.029 … +0.016) | +0.011 | 21 / 20 |

LLM-Zeit: v3 Median 179 s, v4 198 s (+11 %). **Entscheid:** v4 wird Standard: gleich gut wie v3, liefert aber Höhepunkt (für den Zoom) und die drei Längen. Rubrik-Mischung bleibt 0, gerendert wird die mittlere Variante. Ergebnisse: `eval/results/20261128-1646_v4*.json`.

### 5d. LLM-Kritiker (M8, 2026-11-29, `eval/critic_eval.py`, Videos mit Heatmap)
Der Kritiker sieht die fertig geplanten Clips mit 6 Sätzen davor und danach und darf Start/Ende auf andere Sätze legen. Gemessen wird gleich wie in 5c (norm = mittlere Heatmap im Clip gegen das beste 40-s-Fenster).

| Lauf | Videos | norm vorher → nachher | Treffer vorher → nachher | gültige Korrekturen | besser / schlechter | LLM pro Video |
|---|---|---|---|---|---|---|
| critic_v1 | 20 | 0.441 → 0.441 | 0.373 → 0.358 | 29 von 65 | 15 / 14 | 92 s |
| critic_v2 (Richtung zuerst) | 10 | 0.480 → 0.479 | 0.29 → 0.31 | 21 von 37 | 7 / 11 | 102 s |

Ein erster v2-Lauf (20 Videos) hatte 0 gültige Korrekturen: `start_seg`/`end_seg` waren im Schema optional, Ollama liess sie weg (behoben: Pflichtfeld, `null` erlaubt). v1 widerspricht sich oft («endet zu früh», kürzt aber das Ende).
**Entscheid:** Der Kritiker verschiebt keine Zeiten (`[critic] move_times = false`). Er gibt Teilnoten und Hinweise, «reject» → Status «Bitte prüfen». Standard bleibt `critic_v1` (deutsche Hinweise; v2 schrieb Englisch). Technische Fehler (Stille am Rand, Wort angeschnitten) werden weiter automatisch korrigiert. Ergebnisse: `eval/results/20261129-*_critic_*.json`.

### 5e. Reaktions-Signal (AutoClip-Idee, 2026-12-01, `eval/reaction_eval.py`, 45 Videos mit Heatmap)
Lautheits-Sprünge (nächste 2 s gegen Median der 16 s davor), 5 Fenster à 40 s pro Video:

| Methode | norm | gegen Zufall (95 %) |
|---|---|---|
| Zufall | 0.350 | – |
| Lachen | 0.418 | +0.067 (±0.030) |
| Reaktion | 0.357 | +0.006 (±0.029) |
| Lachen + 0.5 × Reaktion | 0.409 | +0.058 (±0.028) |

Ergebnis: Reaktion allein ist Zufall und macht Lachen schlechter. Wird berechnet und gespeichert (`signals.json`),
Gewicht `reaction = 0.0`. Für Gaming/Streams (M15) neu messen.

### 1b. Modus B (M9, 2026-11-29, YouTube k9LRyn0sMGQ, 18.5 Min, 1080p)
| Schritt | Modus B | Modus A |
|---|---|---|
| Metadaten | 2.7 s | – |
| Ton allein | 15 MB in ca. 10 s | – |
| Video | 1 Abschnitt 432–788 s: 57 MB in 189 s | ganzes Video 311 MB |
| Ganzer Lauf (mit LLM) | 623 s, 2 Clips | 433 s (M1, 3 Clips) |
| Zweiter Lauf | 6 s, nichts neu geladen | – |

Zeitversatz der Abschnitte: Ton-Abgleich mit `audio.wav` ergab 300.500 s bei gewünschten 300.5 s (Korrelation 1.00) und 432.32 bei 432.3. Abschnitte laden langsam (ca. 0.3 MB/s, YouTube drosselt Abschnitte); bei 10 Clips ca. 10–15 Min. Modus B lohnt sich darum vor allem bei langen Streams (Speicher, R11), nicht für Tempo.

## 6. Festgelegte Standardwerte
Siehe `config/profiles.toml` und `config/devices.toml`.

| Stufe | `fast` | `balanced` (Standard) | `quality` |
|---|---|---|---|
| Transkript | OpenVINO small, GPU | OpenVINO large-v3-turbo, GPU | faster-whisper large-v3-turbo, CPU, Beam 5, VAD |
| Gesichter | YuNet NPU, 3 Bilder/s | YuNet NPU, 5 Bilder/s | YuNet NPU, 10 Bilder/s |
| LLM | Ollama qwen3.6:35b-a3b, CPU | gleich | gleich |
| Rendern | h264_qsv, Qualität 25 | h264_qsv, Qualität 23 | h264_qsv, Qualität 20 |
| Modus | A bis 45 Min, sonst B | gleich | gleich |

**Hochrechnung `balanced` für 1 h Quelle (ohne Download):** Transkript ca. 2.5 Min + LLM ca. 5 Min + Gesichter < 1 Min + Rendern von 3 Clips ca. 20 s = **ca. 9 Min**. Das Ziel aus SPEC (≤ 30 Min) ist damit erfüllt.

## 7. Offene Punkte
- Wortzeiten gegen ein von Hand markiertes Video messen (M1-Akzeptanz).
- Deutsch und Schweizerdeutsch messen (M2/M3, Golden Set).
- Kleineres LLM als `fast`-Option (Qwen3.5-9B) wurde nicht geladen, bei Bedarf nachholen.
- OpenVINO GenAI als LLM-Laufzeit (INT4) nicht getestet: Es bräuchte einen weiteren Download (ca. 18 GB).
- Ob die NPU-Wortzeiten mit einem späteren OpenVINO-Release funktionieren, nach Updates erneut testen.
