# ClipForge with AI assistants (MCP)

Claude Desktop, Claude Code, Cursor, VS Code and other MCP apps can drive ClipForge. You talk to the assistant, and
it queues videos, watches progress, reads the clips and accepts, rejects or renames them for you.

> **Deutsch, kurz:**
> 1. Zuerst ClipForge installieren und einrichten (siehe [ANLEITUNG.md](ANLEITUNG.md), Schritte 1 bis 4).
> 2. Unten den Block für dein Programm in dessen Einstellungen kopieren und den Pfad zum ClipForge-Ordner anpassen.
> 3. Das Programm neu starten.
> 4. Dann z. B. schreiben: «Mach TikTok-Clips aus https://youtu.be/… und sag mir, welche gut sind.»

## How it works

- `uv run clipforge mcp` is a small MCP server. The assistant starts it by itself.
- The server talks to the review server (`clipforge ui`, port 8765). If the review server is not running, it starts
  it in the background.
- The assistant and the review page share one queue, so only one heavy task runs at a time. You see everything on
  the review page too.
- The AI that picks the clips is the one you chose in `clipforge setup`, not the assistant. The assistant only
  calls the tools. It never sees your keys.

## Tools

| Tool | What it does |
|---|---|
| `add_videos` | queue links or file paths. Options: profile, clips, platforms, variant, series, captions, hook, style, language |
| `queue_status` | what runs, what waits, what finished |
| `list_jobs` | videos already processed |
| `get_clips` | clips of one video: title, reason, score, times, quality check, video links |
| `review_clip` | accept, reject or rename a clip |
| `render_job` | render the changes again (only the changed clips) |
| `cancel_task` | cancel a waiting or running task |
| `open_review_page` | link to the review page (for trimming, the editor and downloads) |
| `get_settings` | which AI and which Whisper are set (never keys) |

## Setup

In every example, replace `C:\\Tools\\ClipForge` with the folder where ClipForge is. If the app cannot find `uv`,
use its full path. To find it, run `where.exe uv` on Windows or `which uv` on macOS.

### Claude Desktop

Open Settings → Developer → Edit Config (the file `claude_desktop_config.json`) and add:

```json
{
  "mcpServers": {
    "clipforge": {
      "command": "uv",
      "args": ["--directory", "C:\\Tools\\ClipForge", "run", "clipforge", "mcp"]
    }
  }
}
```

Restart Claude Desktop. ClipForge then appears in the tools menu.

### Claude Code

```powershell
claude mcp add clipforge -- uv --directory C:\Tools\ClipForge run clipforge mcp
```

### Cursor, VS Code, Windsurf and others

Most apps use the same `mcpServers` block as Claude Desktop. In Cursor, it goes in `.cursor/mcp.json` in your
project or in `~/.cursor/mcp.json`. In VS Code, it goes in `.vscode/mcp.json` under the key `servers`.

### Over HTTP (apps that connect to a URL)

```powershell
uv run clipforge mcp --http
```

This serves MCP at `http://127.0.0.1:8770/mcp` (streamable HTTP), only on this computer. Use `--http-port` to
change the port. Web apps such as ChatGPT connectors or claude.ai need a public HTTPS address. ClipForge does not
provide one, because the review server and your files stay on your computer.

## Options

| Option | Meaning |
|---|---|
| `--port 8765` | port of the review server |
| `--no-start` | do not start the review server; give an error if it is not running |
| `--data-dir D:\ClipForge-data` | data folder (put it before `mcp`: `clipforge --data-dir D:\x mcp`) |

## Good prompts

- "Make clips for TikTok and Shorts from <link>. Tell me when they are done and which three are best."
- "Show me the clips of the last video. Reject everything under score 60 and render again."
- "Queue these five links with the fast profile, as series where it fits."
- "Rename clip c02 to something shorter and open the review page."

## Problems

| Problem | Fix |
|---|---|
| The tool says the review page is not running | start `uv run clipforge ui` by hand once and look at the error |
| `uv` not found | put the full path of `uv.exe` in `"command"` |
| Nothing happens after `add_videos` | the queue may be paused: `queue_status` shows it, and the review page can resume it |
| The assistant waits a long time | normal: a 20-minute video takes 5 to 10 minutes. Ask it to check `queue_status` later |
