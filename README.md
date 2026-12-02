# ClipForge

Turn long videos into short vertical clips with captions. It runs on your own computer. You can use free local AI
or your own API key (Claude, OpenAI, Gemini, Groq, OpenRouter, any OpenAI-compatible server). An MCP server lets
Claude Desktop, Claude Code, Cursor and others drive it.

- Input: a file, or a link from YouTube, Twitch, Kick, TikTok, X or Instagram.
- What it does: transcribes the video, picks the best moments, follows faces to make a 9:16 crop and burns in
  animated captions.
- Output: finished MP4 files for TikTok, Shorts, Reels and more.
- Review: check and fix clips in the browser on your own computer.

**Full guide:** [English](docs/GUIDE.md) · [Deutsch](docs/ANLEITUNG.md) · AI assistants: [docs/MCP.md](docs/MCP.md)

## Install in 5 steps (Windows; macOS/Linux work the same way, see the guide)

1. **Tools:** install [uv](https://docs.astral.sh/uv/) and FFmpeg. Install [Deno](https://deno.com) too, which
   yt-dlp needs for YouTube links.
   ```powershell
   winget install astral-sh.uv Gyan.FFmpeg DenoLand.Deno
   ```
2. **Project:** copy the ClipForge folder to your computer, open a terminal in it and run:
   ```powershell
   uv sync
   ```
   This installs Python 3.12 and all packages into `.venv` (about 1 GB).
3. **Models:** face detection, laughter detection and Whisper for Intel graphics.
   ```powershell
   uv run clipforge models
   ```
   The download is 5 MB, plus 790 MB with an Intel GPU. Without one, Whisper runs on the CPU and loads its model
   on the first run.
4. **AI:** choose the AI that picks the clips. Your key is stored only in `.env` on your computer.
   ```powershell
   uv run clipforge setup
   ```
   You can choose free and local (Ollama, LM Studio, llama.cpp, vLLM) or use your own API key.
5. **Go:**
   ```powershell
   uv run clipforge ui
   ```
   This opens the review page at http://127.0.0.1:8765. Paste a link, wait, then review and download. You can also
   run it from the terminal: `uv run clipforge run <file-or-link>`.

## Commands

| Command | What it does |
|---|---|
| `uv run clipforge setup` | choose the AI, transcription, profile and data folder; store keys (`--check` only shows them) |
| `uv run clipforge models` | download missing model files (`--check` lists them) |
| `uv run clipforge ui` | review page in the browser: queue, accept/reject, trim, editor, downloads, settings |
| `uv run clipforge run <src>` | the whole pipeline in the terminal (`--profile fast`, `--platform tiktok,shorts`, `--help`) |
| `uv run clipforge queue add <links...>` | add videos to the review page's queue (also: list, pause, resume, cancel) |
| `uv run clipforge mcp` | MCP server for AI assistants (see [docs/MCP.md](docs/MCP.md)) |
| `uv run clipforge fonts` | caption fonts for Chinese, Arabic, Hindi, Thai and more (about 30 MB, once) |
| `uv run clipforge clean --older-than 14` | delete old work folders |
| `uv run clipforge clean --sources` | keep the jobs, delete source videos, sound and duplicate clips |
| `uv run clipforge clean --archive` | move big test files to `[paths] archive_to` (`--unarchive`: back) |
| `uv run pytest` | tests |

## Privacy

With local AI and local Whisper, nothing leaves your computer except the video download itself. With a cloud AI,
the transcript text is sent to that provider. With cloud Whisper, the audio is sent. The video is never uploaded.
Keys are stored only in `.env`, and config choices only in `config/local.toml`. Both are kept out of git.

## For developers

- How it is built: [ARCHITECTURE.md](ARCHITECTURE.md)
- Plan: [ROADMAP.md](ROADMAP.md)
- Speed measurements: [BENCHMARKS.md](BENCHMARKS.md)
- Review page API: [src/clipforge/web/API.md](src/clipforge/web/API.md)
