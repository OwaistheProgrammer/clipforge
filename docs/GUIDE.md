# ClipForge – Guide

ClipForge turns long videos into short vertical clips with captions. Everything runs on your computer. You choose
the AI that picks the best moments: free and local, or with your own API key.

Deutsche Version: [ANLEITUNG.md](ANLEITUNG.md)

## 1. What you need

| | Minimum | Good |
|---|---|---|
| System | Windows 10/11 (macOS and Linux work too, less tested) | Windows 11 |
| RAM | 16 GB (then choose a cloud AI) | 32 GB (for the default local AI) |
| Graphics | none (everything also runs on the CPU) | Intel graphics (Whisper and rendering are faster) |
| Disk | 10 GB free | 50 GB free (videos are large) |

## 2. Install

1. **Install the tools.** Open PowerShell and run:
   ```powershell
   winget install astral-sh.uv Gyan.FFmpeg DenoLand.Deno
   ```
   - uv installs Python and the packages.
   - FFmpeg cuts the videos.
   - Deno is needed by yt-dlp for YouTube links.

   Close PowerShell and open it again. On macOS, use `brew install uv ffmpeg deno`.
2. **Get the project.** Copy the ClipForge folder to your computer and open a terminal in it. Then run:
   ```powershell
   uv sync
   ```
   This installs Python 3.12 and all packages into `.venv` (about 1 GB).
3. **Get the models.** This downloads face and laughter detection (5 MB). With Intel graphics it also downloads
   Whisper for the GPU (790 MB):
   ```powershell
   uv run clipforge models
   ```
   To see what is there and what is missing, run `uv run clipforge models --check`.
4. **Choose the AI.** The assistant asks you step by step (see section 3):
   ```powershell
   uv run clipforge setup
   ```
5. **Start:**
   ```powershell
   uv run clipforge ui
   ```
   The browser opens the review page (http://127.0.0.1:8765). Under "Neues Video" (new video), paste a link or a
   file path and start. A 20-minute video takes about 5 to 10 minutes.
   To stop: the **"ClipForge beenden"** button at the bottom of the menu (or Ctrl+C in the window). The page then
   shows how to start again, also from another folder: `uv run --directory "<ClipForge folder>" clipforge ui`.

Optional: for captions in Chinese, Arabic, Hindi, Thai and other scripts, run `uv run clipforge fonts` once (about
30 MB).

The review page itself is in German for now.

## 3. Which AI should I choose?

The AI reads the transcript, finds the best moments and writes titles. Choose it with `uv run clipforge setup`, or
on the settings page of the review UI.

| Your situation | Recommendation | Cost |
|---|---|---|
| 32 GB RAM, no cost, fully private | **Ollama** with `qwen3.6:35b-a3b` ([ollama.com](https://ollama.com), then `ollama pull qwen3.6:35b-a3b`, about 24 GB) | free, about 4 min per video |
| You already use LM Studio, llama.cpp or vLLM | pick that entry, start the server, take a model from the list | free |
| Little RAM or a slow computer | **Gemini** or **Groq** (both have a free tier) | free to small |
| Best titles and reasons | **Claude** (`claude-opus-5-5`) or a large OpenAI model | paid by amount of text: one video sends the transcript and a few short calls. See the exact amount on the provider's usage page |
| Try many models with one key | **OpenRouter** | depends on the model |
| Your own server (company, cloud GPU) | **Other OpenAI-compatible server**: enter the address (`https://…/v1`) and the model | depends on the server |

To get a key, the setup shows you the provider's page. Sign in there, create a key and paste it into the setup.
The key is stored only in `.env` in your project folder.

**Measured honestly:** with nothing but the transcript, an AI picks moments only a little better than chance.
These help much more:
- **YouTube links with a "most replayed" curve.** ClipForge uses it automatically, and it is by far the strongest
  signal.
- **Twitch VODs (`twitch.tv/videos/...`).** ClipForge reads where the chat explodes and where viewers made clips.
  No account or key needed; settings in `[twitch]` in `config/pipeline.toml`.
- **Laughter and applause in the sound.** The model comes from `clipforge models`.
- **Your own decisions on the review page:** accept, reject and trim. The review page always lists every moment it
  found, not only the rendered clips.

A more expensive AI mostly improves the titles and reasons, not the hits.

## 4. Transcription (Whisper)

| Choice | When | Cost |
|---|---|---|
| **Local** (default) | always works. Fast with Intel graphics (an 18-min video in about 1 min), slower on the CPU | free |
| **Groq Whisper** | no suitable graphics and you want it fast | free tier |
| **OpenAI Whisper** | you already have an OpenAI key | paid |

If cloud transcription fails (wrong key, no internet), ClipForge goes on with local Whisper by itself. NVIDIA
graphics are not used for Whisper yet, so Groq is often faster there.

## 5. Profiles

| Profile | For |
|---|---|
| `fast` | quick tries (smaller Whisper) |
| `balanced` | default: good quality, good time |
| `quality` | most exact transcript (CPU, slower), best picture quality |

Set the default in the settings, or choose one per video with `--profile fast`.

## 6. How to work best

1. **Collect videos.** Paste several links on the review page, or run
   `uv run clipforge queue add <link1> <link2>`. They run one after the other. You can move, pause or cancel them.
2. **Choose platforms**, for example TikTok and Shorts. Formats and safe zones then match, so captions and titles
   do not sit under the app's buttons. In the preview, the **S** key shows the safe zone.
3. **Review.** Each clip shows a score, the reason it was chosen and the quality check. For each clip you can:
   - accept or reject it;
   - rename it;
   - move its start and end;
   - fix wrong caption words.
4. **Editor (B key).** You can change:
   - caption style, size, colour and position;
   - layout and zoom;
   - every text in the video, on/off or own wording (under "Texte im Video"): hook text, part label ("Part 1/16"), progress bar, cliffhanger card and its second line ("Part 2 coming up").

   The preview shows exactly what will be exported. Save good settings as a template.
5. **Render again.** Only the clips you changed are made again.
6. **Download** per clip or per platform. The files are also in `data/jobs/<job>/export/`.

Useful options (on the review page when adding a video, or in the terminal with `clipforge run`):

| Option | Meaning |
|---|---|
| `--variant short\|medium\|long` | short (~25 s), normal or long clips (~55 s) |
| `--series on` | cut longer stories into parts ("Part 1/3") with a cliffhanger at the end |
| `--parts 60` | cut the whole video in order into parts of about 60 s (Part 1, Part 2 ...), no AI selection; `--parts-from 2:30 --parts-to 12:00` for a range. Review page: "Neues Video" → "Ganzes Video in Teilen", or "In Teile schneiden" on a video's page |
| `--content gameplay` | game video (Roblox, Minecraft ...): action, reactions and motion count, webcam on top and game below. `auto` (default) detects it from the title or missing speech, `talk` turns it off. Review page: tab "Aussehen" → "Inhalt" |
| `--layout auto\|crop\|blur\|black\|split\|facecam` | picture layout. Use `split` for two people and `facecam` for gaming |
| `--style default\|clean\|pop\|minimal` | caption look |
| `--hook on\|off` | title at the top for the first seconds |
| `--captions off` | no captions |
| `--language en` | fix the spoken language (default: automatic) |
| `--burned-subs crop\|cover\|keep` | what to do with subtitles already in the video |
| `--clips 5` | at most this many finished clips |
| `--cookies-from-browser chrome` | for videos that need a login |

**Own defaults:** in `config/local.toml` under `[pipeline]` you override single values of `config/pipeline.toml`
just for you, e.g. `"clips.render_min_score" = 0` and `"clips.render_max" = 40` for as many clips as possible
(plus `"clips.moments_per_10min" = 12`, `"clips.max_moments" = 40`). Measurements (eval) never use them.

**Self-learning:** in the review page, paste the link of your post under "Gepostet" for a clip (YouTube Shorts,
TikTok, Instagram). ClipForge fetches the views after 1, 3 and 7 days (no account). If a platform blocks that, type
the numbers in. The "Gelernt" page (or `uv run clipforge learn`) shows what ClipForge derives from your decisions and
the numbers: how much signals count, from which score clips are rendered, length, layout, style, hook. Nothing changes
by itself: "Übernehmen" writes the value to `config/local.toml` under `[learned]`, "Zurücksetzen" removes it. Score
suggestions need at least 30 clips from 3 videos.

**Who speaks (two or more people):** ClipForge listens to the voices and matches each voice to a face. The crop then
jumps to whoever talks, also in `auto` (instead of the blurred full picture). It needs the speaker models from
`uv run clipforge models` (32 MB); without them the crop follows the moving mouth as before. Settings in `[speakers]`
in `config/pipeline.toml` (`enabled = false` turns it off).

**Storage (e.g. Google Drive):** with Google Drive for desktop your Drive shows up as drive `G:`. Add to
`config/local.toml`: `[paths]` `copy_to = "G:/My Drive/ClipForge"`. After every run ClipForge copies the finished
`export/` folder there (`<date>_<title>_<job>`) and Drive uploads it. A new render replaces the old copy. If the folder
is missing, everything runs as usual, just without the copy. If Drive was not running, copy later from the review
page's download menu: **Copy to Google Drive** (it also shows whether and when the clips were copied).

**Saving space:** the storage folder gets every clip once (posting folders there hold only cover and text, no ZIPs). After the copy ClipForge deletes the downloaded source video and the sound on your PC (`[storage] clean_after_copy = true`). The finished clips are deleted on your PC too (`[storage] clean_clips_after_copy = true`): they are only in the storage folder then, and the review page plays them from there (Google Drive must be running). A later render copies the clips back and downloads the source again; Whisper, the AI selection and unchanged clips do not run again. The review page's ZIP kits are made when downloaded. Tidy up older jobs once with `uv run clipforge clean --sources`.

**Archive:** move test videos and measurement runs (golden set, `data/eval`, `data/bench`, `data/train`) with `uv run clipforge clean --archive` to the folder in `config/local.toml` `[paths] archive_to` (e.g. Google Drive). Small files stay. Before a new measurement, copy them back with `uv run clipforge clean --unarchive`.

**Storage page:** **Storage** (Speicher) in the menu shows where ClipForge keeps files (work folder, Google Drive, models, language AI, program), how many GB each place takes and the percent of the disk. "Open folder" shows it in the file explorer. For percent of the Google storage, put its size in `config/local.toml`: under `[pipeline]` the line `"usage.storage_quota_gb" = 15`.

**Trend radar** (watch channels): use the "Trend-Radar" page, or `uv run clipforge radar add @channel twitch.tv/name`.
Every 30 minutes ClipForge looks at the newest videos of these channels. When one runs much better than usual for that
channel (trend score 75 or more, about twice the usual views at the same age), it is queued by itself (no daily limit unless you set `max_per_day`).
No account or key needed. `radar check` checks now, `radar list` shows channels and hits, `radar off` pauses.
Settings (score, limit, length, words, AI categories) are in `[radar]` in `config/pipeline.toml`.
**Alle Videos** next to a channel lists all its videos (also Shorts and live streams, or Twitch highlights), newest
first. Per video: **Clips finden** (find clips) or **In Teile** (cut the whole video into parts in order).

## 7. Drive it with an AI assistant (MCP)

Claude Desktop, Claude Code, Cursor and other apps can use ClipForge through MCP. Then you can just write, for
example: "Make TikTok clips from this link and tell me which ones are good." Setup: [MCP.md](MCP.md).

## 8. Privacy

- **Local AI and local Whisper:** nothing leaves your computer except the video download.
- **Cloud AI:** the provider gets the transcript text, never the video.
- **Cloud Whisper:** the provider gets the audio track.
- **Keys and choices:** keys are only in `.env`, and your choices are only in `config/local.toml`. Neither goes
  into git. If you delete `config/local.toml`, the defaults apply again.

## 9. Common problems

| Message | Fix |
|---|---|
| `Ollama is not reachable` | start the Ollama app |
| `Ollama model '…' not installed` | run `ollama pull <model>`, or pick another model in `setup` |
| `key rejected (401)` | the key is wrong or expired: run `uv run clipforge setup` and enter it again |
| `rate limit or credit used up (429)` | the free tier is used up or the calls are too fast: wait, or add credit. ClipForge already retries 3 times |
| `face model missing` | `uv run clipforge models` |
| a YouTube link fails | update yt-dlp: `uv lock --upgrade-package yt-dlp`, then `uv sync`. Deno must be installed |
| the video needs a login | `--cookies-from-browser chrome` (or edge, firefox) |
| the computer gets very slow | the local AI needs a lot of RAM: close other apps or choose a cloud AI |
| port 8765 is in use | `uv run clipforge ui --port 8766` |
| what is set up? | `uv run clipforge setup --check` (add `--test` for one tiny test call to the AI) |

## 10. Where things are

| Place | Content |
|---|---|
| `data/jobs/<job>/export/` | finished clips and `overview.html` with all moments |
| `data/queue.json` | the queue |
| `.env` | your keys |
| `config/local.toml` | your choices (AI, Whisper, profile, data folder) |
| `config/*.toml`, `styles/` | all defaults. You can change them, but they apply to everyone |

To delete old work folders, run `uv run clipforge clean --older-than 14`. Only source videos, sound and duplicate clips (jobs stay): `uv run clipforge clean --sources`.
