# ClipForge review UI – HTTP API (M10)

Server: `uv run clipforge ui` → http://127.0.0.1:8765 (local only). The page is the React app in `webui/`
(Astryx), built with `cd webui; npm run build` into `src/clipforge/web/static/` (committed, no CDN, works offline).
Every path that is not `/api`, `/media` or a file gets `index.html` (deep links); old `/v2/...` links redirect.
All JSON is UTF-8. Times are seconds in **source time** (float). Errors: HTTP 4xx/5xx with `{"detail": "German text"}`.

## Jobs
`GET /api/jobs` → list, newest first
```json
[{"job_id": "20261127-121305-865b6b", "title": "Video title", "source": "https://… or C:\\file.mp4",
  "created_at": "2026-11-27T12:13:05+01:00", "duration_s": 1834.2, "language": "de", "mode": "A",
  "clips": 5, "moments": 14, "pending": 3, "thumb": "/media/<job>/export/thumbs/cand_03.jpg" | null,
  "state": "done" | "selected" | "running" | "failed"}]
```
`pending` = clips with review status `proposed` or `needs_review` (still to look at).

`GET /api/jobs/{job_id}` → one job with everything the review page needs
```json
{"job_id": "…", "title": "…", "source": "…", "duration_s": 1834.2, "language": "de", "mode": "A",
 "heatmap": [{"start": 0, "end": 18.3, "value": 0.42}],       // may be empty (no heatmap)
 "options": {"style": "default", "formats": ["9x16"], "captions": true, "hook": true, "layout": "auto",
             "platforms": ["tiktok", "shorts"]},       // M11: chosen platforms (may be empty)
 "safe_zones": {"9x16": {"top": 0.1, "bottom": 0.2, "left": 0.0, "right": 0.12,
                         "platforms": ["TikTok", "YouTube Shorts"]}},   // covered share per side (strictest of
                                                                       // the chosen platforms with this format)
 "platforms": [Platform, ...],       // all presets (see /api/options)
 "options_known": true,              // false for old jobs: rerender uses today's defaults
 "dirty": false,                     // true when review changes are not rendered yet
 "busy": false,                      // a render/run task for this job is queued or running
 "clips": [Clip, …],                 // rendered/planned clips, best score first
 "moments": [Moment, …],             // moments without a clip (can be added)
 "warnings": ["…"],
 "kits": {"tiktok": "/media/<job>/export/kit_tiktok.zip?v=…"}}   // posting kit ZIP per platform
```
**Clip**
```json
{"clip_id": "c09", "candidate_id": "cand_09", "title": "Löwen jagen Elefanten?", "reason": "…", "score": 92,
 "start": 1633.885, "end": 1680.925,          // times of the rendered video (what you see)
 "ai_start": 1633.885, "ai_end": 1680.925,    // times the AI chose (for "zurücksetzen")
 "duration_s": 47.04,
 "review": "proposed" | "accepted" | "rejected" | "needs_review",
 "edited": false,                              // user changed times, title or words
 "rendered": true,                             // false: changes wait for "Neu rendern"
 "video": "/media/<job>/clips/c09/clip_9x16.mp4?v=<mtime>" | null,
 "videos": {"9x16": "/media/…"},
 "thumb": "/media/<job>/export/thumbs/cand_09.jpg" | null,
 "quality": {"status": "pass" | "needs_review", "total": 75, "parts": {"hook": 80, "…": 0},
             "issues": ["…"], "rounds": 1} | null,
 "series": {"id": "story_1", "part": 1, "parts": 3} | null,
 "platforms": {"tiktok": "/media/.../clip_9x16.mp4?v=..."},   // file per chosen platform
 "platform_issues": ["TikTok: Datei 300 MB, erlaubt sind 287 MB"],
 "posts": {"tiktok": {"title": "…", "description": "…", "tags": ["…"], "source": "llm" | "fallback"}},
 "covers": {"tiktok": "/media/<job>/export/posting/tiktok/01_x_cover.jpg?v=…"},   // posting kit, only when rendered
 "origin": "ai" | "user"}
```
**Moment** (not rendered)
```json
{"id": "cand_04", "title": "…", "reason": "…", "score": 61, "start": 812.3, "end": 851.0,
 "thumb": "/media/…" | null}
```

## Transcript
`GET /api/jobs/{job_id}/words?start=1620&end=1700` → words in the range (with the user's corrections)
```json
{"words": [{"start": 1633.9, "end": 1634.2, "w": "Löwen", "orig": "Lowen" | null}],
 "sentences": [1633.9, 1641.2]}       // start times of sentences (good cut points)
```

## Review changes (saved at once, nothing is rendered yet)
`PATCH /api/jobs/{job_id}/clips/{clip_id}` body (all fields optional):
```json
{"review": "accepted" | "rejected" | "proposed", "start": 1630.2, "end": 1682.0, "title": "Neuer Titel",
 "reset": true}          // reset: back to the AI times and title
```
→ the updated Clip. `review: "proposed"` on a clip the quality check flagged comes back as "needs_review".
Start/end are snapped out of words (a start moves to the word start, an end to the
word end) and must give a length between `min_s` and `max_s` (else 422 with a German message).

`POST /api/jobs/{job_id}/words` body `{"edits": [{"start": 1633.9, "w": "Löwen"}]}` →
`{"changed": 1, "dirty": true, "stale": ["c09"]}` (stale = clips that must be rendered again)
(`w: ""` removes the word from the captions, `w` = original text undoes the edit).
Corrections count for every clip of this job.

`POST /api/jobs/{job_id}/moments/{moment_id}` → new Clip (origin "user", review "accepted", not rendered).

## Rendering and new jobs (background tasks, one at a time)
`POST /api/jobs/{job_id}/render` → `{"task_id": "t3"}`: renders only clips whose times, title or words changed
(everything else comes from the cache), then rebuilds the export folder.
`POST /api/jobs` body `{"source": "https://… or C:\\path\\video.mp4", "options": {…same keys as options…}}`
(`platforms: ["tiktok", "reels"]` adds their formats to `formats`)
→ `{"task_id": "t4", "job_id": null}` (job id appears in the task once known).
`GET /api/tasks/{task_id}` →
```json
{"task_id": "t3", "kind": "render" | "run" | "plate", "clip_id": null | "c01", "job_id": "…", "state": "queued" | "running" | "done" | "failed",
 "step": "render:c09:9x16", "log": ["last 200 lines"], "error": null, "started": 1764400000.0, "ended": null}
```
`GET /api/tasks` → the same for all tasks of this server run (newest first).

`POST /api/jobs/{job_id}/storage` → the job's `storage` state: copies `export/` to the storage folder now
(`[storage] copy_to`, set as `[paths] copy_to` in config/local.toml), replacing an older copy. 409 when no folder is
set, the folder is missing (Drive not running), the job is rendering, nothing is rendered yet or a copy is running.
`GET /api/jobs/{job_id}` has `storage`: `{configured, ready, folder, copied_at}` (looked up every `state_cache_s`).
After a copy the source video and audio.wav are deleted (`[storage] clean_after_copy`, `storage.py`); a new render downloads the source again.

`GET /api/jobs/{job_id}/kits/{platform}.zip` → the posting kit of one platform, zipped on download from `export/posting/<platform>/` (not kept). `kits` in `GET /api/jobs/{job_id}` points there (older jobs: the stored ZIP under `/media/`).
With `[storage] clean_clips_after_copy` the clip videos are deleted after the copy too; `/media/...` and the kit ZIP then use the storage copy (`storage.remote`, cleaned.json), 404 when the storage folder is not there.

`GET /api/storage/usage[?fresh=true]` → `{measured_at, seconds, locations: [{id, label, kind: local|cloud, path, bytes, files, note, disk, ready?, parts: [{label, path, bytes, files}]}], disks: [{root, kind, total, used, free, clipforge}], total_local, total_cloud}` (usage.py, kept `[usage] cache_s`; cloud disks: `total` from `[usage] storage_quota_gb`, else null).
`POST /api/storage/open` `{path}` → opens one of the measured folders in the file explorer (404 for any other path).

Run options (M19): `parts` (seconds per part, the whole video in order instead of moments), `parts_from`, `parts_to`
Run options (M21): `content` = `auto` | `talk` | `gameplay`. `GET /api/jobs/{id}` has `content` (`{kind, silent, wpm, why}` from content.json, null before the transcript); `GET /api/options` has `contents`.
(seconds or `m:ss`). `GET /api/options` has `parts_choices`. Job clips from parts have `series.id = "parts"`.

## Upload (drag & drop)
`POST /api/upload?name=<file name>&size=<bytes>`, raw file as body (`application/octet-stream`), only from this computer
and this page → `{"path", "name", "size", "existing"}`. The file lands in `<data>/uploads/` (same name + size = no second
copy, `existing: true`; same name, other file = "name (2).mp4"). Then start it with `POST /api/jobs` and `source = path`.
415 wrong type, 413 too big (`[upload] max_gb`, default 20), 400 cut off. Types: video and audio files.

## Files
`GET /media/{job_id}/{path}` → a file inside the job folder (video with HTTP range support, images).
`GET /api/jobs/{job_id}/preview?start=…&end=…` → `{"url": "/api/jobs/<job>/preview/file?start=…&end=…", "offset": 0.0}` or 404:
the source video to preview new times before rendering (`video.currentTime = start - offset`). Mode B only
has downloaded sections, outside them 404.

`GET /api/options` → choices for the new-job form:
```json
{"platforms": [{"name": "tiktok", "label": "TikTok", "format": "9x16", "max_s": 600,
                "safe": {"top": 0.1, "bottom": 0.2, "left": 0.0, "right": 0.12}}],
 "styles": ["default", "clean", "pop", "minimal"], "formats": ["9x16", "4x5", "1x1", …],
 "layouts": ["auto", "crop", "blur", "black", "split", "facecam"], "min_s": 20, "max_s": 60,
 "defaults": {"style": "default", "formats": ["9x16"], "captions": true, "hook": true, "layout": "auto",
              "platforms": [], "tight_cut": false}}   // options of POST /api/jobs also take "tight_cut": true|false
```

## Editor (M13): one clip, live captions
The editor shows a clean video of the clip (`plate`: same picture as the export, no captions, half size) and
draws the captions on top with libass in the browser (JASSUB 1.8.8 in `webui/public/vendor/jassub/`, served at `/vendor/jassub/`, works offline).
The ASS text comes from the same Python code as the export, so the preview is the export.

`GET /api/jobs/{job_id}/clips/{clip_id}/editor` →
```json
{"clip": {…Clip as above…},
 "edit": {"style": null, "style_overrides": {}, "layout": null, "crop_x": null, "hook": null, "captions": null},
 "style": {"name": "default", "font": "Anton", "font_size": 110, "position_y": 0.68, "outline": 7,
           "words_per_line": 3, "primary": "#FFFFFF", "highlight": "#FFE135", "outline_color": "#000000",
           "uppercase": true, "keywords_color": "#7CFC5A"},
 "styles": ["clean", "default", "minimal", "pop"], "layouts": ["auto", "crop", "blur", "black", "split", "facecam"],
 "run": {"style": "default", "layout": "auto", "hook": true, "captions": true},
 "format": "9x16", "width": 1080, "height": 1920,
 "safe_zone": {"top": 0.12, …, "platforms": ["TikTok"]} | null, "limits": [0.14, 0.8],
 "plate": "/media/<job>/clips/c01/plate_9x16.mp4?v=…" | null, "plate_fresh": true,
 "ass": "[Script Info]…", "notes": [], "fonts": {"anton": "/media/<job>/fonts/Anton-Regular.ttf?v=…"},
 "fallback_font": "anton", "caption_y": 0.58, "caption_y_default": 0.58, "resolved_layout": "blur" | null, "layout_note": "…" | null,
 "cliff": {"auto": "Watch him get speechless", "next": "Teil 2 folgt", "mode": "llm", "seconds": 2.5} | null,
 "busy": false}
```
`caption_y` = caption centre (share of the height) the ASS really uses; `caption_y_default` = the same without the
person's `position_y` (layout, burned subtitles and safe zone count). `resolved_layout` = what the last reframe chose
(`auto` → crop / blur / split …; for the plate as saved), null before the first plate/render. `layout_note` (German):
why a chosen split/facecam did not fit this clip (then `resolved_layout` is the layout used instead). A split clip
may switch to crop/blur in shots where only one person is visible (`split_ranges`/`alt` in reframe.json).
`notes` are German.
`cliff` (story parts that have a next part, M12): the end card. `auto` = the LLM's teaser line ("" when none),
`next` = the second line; `edit.cliff_text` = the person's own line (null = auto, "" = no card, max 80 characters).
Own texts in the video (ClipEdit, null = automatic): `hook_text` (max 80), `label_text` (the "Part 1/3" label, "" = none, max 40), `cliff_next` (second line of the end card, "" = none, max 40), `progress_bar` (true/false). The editor state has `texts: {hook, label, progress_bar}` = what the video shows without own texts.
`edit` = what the person set for this clip (null / {} = as the run options say). `style` = the effective values.
`plate_fresh` false: the plate is missing or was made for other times / layout / crop → `POST …/plate`.
ASS times are clip-relative: `video.currentTime` 0 = clip start. `limits` = caption area (top, bottom) as height 0-1.

`POST /api/jobs/{job_id}/clips/{clip_id}/ass` body `{"edit": {…like edit…}}` → `{"ass", "notes", "style", "fonts",
"fallback_font", "safe_zone", "caption_y", "caption_y_default"}` for unsaved settings (live preview, nothing stored). Use it while dragging
sliders, then `renderer.setTrack(ass)`.

`PUT /api/jobs/{job_id}/clips/{clip_id}/edit` body = the whole edit → editor state as GET; 422 for bad values, 409 while
the job renders. Allowed `style_overrides`: `font_size` 40-220, `position_y` 0.1-0.95 (caption centre, share of the
height; wins over the layout's height), `outline` 0-20, `words_per_line` 1-8, `primary` / `highlight` /
`outline_color` / `keywords_color` as `#RRGGBB`, `uppercase` bool. `layout` one of `layouts`, `crop_x` 0-1
(fixed horizontal centre of the crop instead of following the face), `hook`, `captions` bool.
After saving, `clip.rendered` is false until the next `POST /api/jobs/{job_id}/render`.

`POST /api/jobs/{job_id}/clips/{clip_id}/plate` → `{"task_id"}` (kind "plate", a few seconds): renders the plate with
the saved times and picture settings.

## Templates (saved looks)
`GET /api/templates` → `[{"id": "mein-stil", "name": "Mein Stil", "edit": {…without crop_x…}}]`
`POST /api/templates` body `{"name": "Mein Stil", "edit": {…}}` → the template (same name = overwrite).
`DELETE /api/templates/{id}`. Stored in `<data>/templates/<id>.json`.

## Queue (M14)
One task runs at a time; the queue is kept in `<data>/queue.json` and survives a server restart (a task that was
running is queued again first; its finished stages come from the cache). Editor previews (`plate`) go before other
waiting tasks. Edits are refused (409) only while a task *runs* on the job; a waiting render reads them when it starts
(a task starts only between two edits). One server per data folder (`queue.lock`; a second one stops with a message).
Settings: `[queue] keep_finished`, `log_lines` in `config/pipeline.toml`.

`POST /api/jobs` body `{"sources": ["https://…", "C:\video.mp4"], "options": {…}}` (or several lines in `source`)
→ `{"task_id": "t5", "task_ids": ["t5", "t6"], "already_queued": ["t2"], "job_id": null}`; at most 50 at once,
a source already waiting with the same options is not added twice. `POST /api/jobs/{job_id}/render` returns the waiting render if there is one;
render returns `{"task_id": "t7", "queued": true}`; render and `…/plate` are also queued while another task runs on the job (they start after it).

`GET /api/queue` →
```json
{"paused": false, "tasks": [{"task_id": "t5", "kind": "run" | "render" | "plate", "label": "https://…",
  "state": "running" | "queued" | "done" | "failed" | "cancelled", "position": 1 | null, "step": "transcribe",
  "job_id": "…" | null, "job_title": "video title" | null, "clip_id": null, "log": ["last line"], "error": null, "note": "Nach Neustart fortgesetzt",
  "cancel": false, "created": 1764400000.0, "started": null, "ended": null}]}
```
Order: running, then waiting (position 1 = next), then finished (newest first, the last 100 are kept).
`POST /api/tasks/{id}/cancel` → the task (a waiting one is cancelled at once, a running one gets `cancel: true` and stops
after its current step, e.g. after the LLM answer). `POST /api/tasks/{id}/move` body `{"to": "up" | "down" | "top" |
"bottom"}` → the queue (waiting tasks only, else 409). `DELETE /api/tasks/{id}` (finished only). `POST /api/queue/clear`
→ `{"removed": n}` (finished tasks). `POST /api/tasks/{id}/retry` → a new waiting task with the same work (failed or
cancelled tasks only, else 409; returns the waiting one if the same work waits already). `GET /api/tasks/{id}` → the
task with its full log and `paused` (of the queue). `GET /api/tasks` → all tasks with full logs, newest first. `POST /api/queue/pause` body `{"paused": true | false}` (no body = pause) → the queue (a running task
finishes, the next one waits).

CLI (talks to the running server): `clipforge queue add <links or files> [run options]`, `clipforge queue list`,
`clipforge queue pause | resume`, `clipforge queue cancel t3`.

## Settings (M14b)
The same as `clipforge setup`: choices go to `config/local.toml` (not in git), keys only to `.env`. Key values
are never sent back, only whether a key is set. Changing requests are accepted only from this computer, only as
JSON and not from another website (Origin check): 403 / 415 / 422 otherwise.

`GET /api/settings` →
```json
{"llm": {"provider": "anthropic" | "", "model": "claude-opus-5-5", "base_url": ""},
 "transcribe": {"provider": "local" | "groq" | "openai", "model": ""},
 "profile": "" | "fast" | "balanced" | "quality", "data_dir": "", "data_dir_running": "C:\…\data",
 "restart_needed": false, "local_file": "…\config\local.toml", "local_exists": true,
 "providers": [{"name": "gemini", "label": "Gemini (Google, free tier)", "kind": "gemini", "local": false,
                "key_env": "GEMINI_API_KEY", "key_set": true, "key_url": "https://…", "model": "", "base_url": "…"}],
 "whisper": [{"name": "local", "label": "Lokal (Standard, gratis)", "key_env": null, "key_set": null},
             {"name": "groq", "label": "…", "key_env": "GROQ_API_KEY", "key_set": false, "key_url": "…", "model": "…"}],
 "hardware": {"cpu_cores": 8, "ram_gb": 31.6, "ffmpeg": true, "encoders": ["h264_qsv", "libx264"],
              "openvino": ["CPU", "GPU", "NPU"], "nvidia": false, "fonts_extra": 24},
 "advice": ["…"]}
```
`llm.provider` "" = the shared default (Ollama from `profiles.toml`). `restart_needed`: a new data folder counts
after `clipforge ui` is started again.

`POST /api/settings` body (any part) `{"llm": {"provider", "model", "base_url"?}, "transcribe": {"provider"},
"profile": "", "data_dir": ""}` → the settings (as GET). An empty `llm.provider`, `transcribe.provider: "local"`,
`profile: ""` or `data_dir: ""` removes that setting. New tasks use the new settings; jobs made before keep the
AI and transcription they were made with (stored in their `options.json`), so a rerender never redoes them.

`POST /api/settings/key` body `{"name": "GEMINI_API_KEY", "value": "…"}` → `{"name", "key_set"}`; only the key
names of the providers; empty value removes the key.

`GET /api/settings/models?provider=gemini&base_url=` → `{"models": ["…"]}` (free: only the list; 424 with a
message if the provider cannot be reached or the key is missing). It sends the stored key to the provider, so
it is refused from other websites too (Origin / `Sec-Fetch-Site` check, 403). `base_url` counts only for local
servers and `custom`; a cloud provider's key only ever goes to its own address.

Run options (`POST /api/jobs`) never choose the AI or the cloud Whisper: that is a setting of this computer.

`POST /api/settings/test` body `{"llm": {"provider", "model", "base_url"?}}` (or `{}` = the saved choice) →
`{"ok": true, "message": "OK", "seconds": 2.1, "llm": "gemini gemini-x"}`. One tiny call (a fraction of a cent with
paid providers); 409 while a task runs (a local model and Whisper never share the RAM). Can take a minute with a
local model (it loads first).

## Watch folders
`GET /api/watch` → `{"enabled": true, "folders": [{"path": "C:\…\OBS", "exists": true}], "options": {…}, "queued": 3}`
`POST /api/watch` with any of `{"folders": ["…"], "enabled": true, "options": {…run options…}}` → same view
(422 when a folder does not exist). New video files there are queued once their size has not changed for
`[watch] stable_s` seconds; files that were there when the folder was added are not queued. CLI: `clipforge watch add|remove|list|on|off`.

### Trend radar (M16)

`GET /api/radar` → `{"enabled", "auto_queue", "min_score", "interval_min", "max_per_day", "queued_today", "last_check",
"options", "channels": [{"platform": "youtube|twitch", "key", "url", "name", "error"}], "hits": [{"key", "platform",
"channel", "id", "url", "title", "views", "score", "age_h", "duration", "found", "status": "new|queued|skipped|error",
"note", "category", "task_id"}]}` (hits newest first).
`POST /api/radar` with any of `{"add": ["@name", "twitch.tv/name"], "remove": ["key or link"], "enabled": true,
"options": {…run options…}}` → same view; 422 for a channel that is not found.
`POST /api/radar/check` → checks all channels now, view + `{"found": n}`. `POST /api/radar/queue` `{"key"}` queues one hit
by hand (404 if unknown). Trend score: 50 = usual views for the channel at this age, 75 = 2x, 100 = 4x or more.
CLI: `clipforge radar add|remove|list|check|on|off|search|keyword|unkeyword`.


`GET /api/radar/videos?channel=<key>&tab=videos&page=0` (M20) → `{channel, tab, tabs, page, videos, more}`: all videos of a
watched channel, newest first (`tabs`: videos/shorts/streams on YouTube, videos/highlights/uploads on Twitch). Each video:
`id, title, url, duration, views, published, thumb, short, live, score, status, job` (`job`: a job of this link exists).
`POST /api/radar/videos/queue` `{url, video?}` → `{task_id}`: clip it with the radar's run options (with `video`, a search
result, it is also kept in `hits` as queued).

Keyword search: `GET /api/radar/search?q=roblox&types=video,short,vod&min_s=&max_s=&platforms=youtube,twitch&fresh=false
&sort=trend|views|vph|likes|comments|newest&min_views=&period=today|week|month|year`
→ `{q, types, min_s, max_s, platforms, sort, min_views, period, results, total, errors: {platform: text}, searched_at, saved, min_score}`.
Each result: `key, platform, id, url, title, channel, channel_url, views, vph (views per hour), duration, published,
age_h, thumb, type (video|short|vod), likes, comments (TikTok/Instagram only, else null), score (trend 0-100 against the other results of the same type, or null), status`.
Best trend first, at most `[radar] search_per_channel` per channel, only `[radar] search_period` (cached
`search_cache_min` minutes). YouTube (videos, Shorts, past livestreams) and Twitch (VODs, clips of a matching category),
no key; TikTok/Instagram after a login (below).
Saved keywords are checked with the channels: `POST /api/radar` `{"add_keywords": [{"q", "types", "min_s", "max_s"}],
"remove_keywords": ["q"]}`; the view has `keywords` (with `error`), `search_platforms` and `new_videos` (every young video
of the watched channels with its score, `[radar] show_all_new`; hits are only the ones with score ≥ `min_score`).
Keyword hits carry `keyword` and `type`.
TikTok and Instagram are searched only after a login: `POST /api/social/{tiktok|instagram}/login` opens a browser window
on this computer (Playwright with the installed Edge/Chrome, own profile in `<data>/browser`, `[social]`); the user logs
in there, the window closes by itself once the login cookie is there. `GET /api/social` → `{login_open, platforms:
[{key, name, logged_in, since, error}]}` (also in the radar view as `social`), `POST /api/social/{p}/logout`. `POST /api/social/login/cancel` closes the login window (also its popups); the X
of the window ends the login as well. A search then
loads the network's own search page without a window and reads the results it loads (type `short`).

### Posted clips and self-learning (M17)

`GET /api/posts?job=<id>` → `{"posts": [{"id", "job_id", "clip_id", "candidate_id", "platform", "url", "added",
"stats": [{"t", "day", "mark", "views", "likes", "comments", "manual"}], "error"}], "stats_days": [1, 3, 7]}`.
`POST /api/posts` `{"job_id", "clip_id", "url"}` → the post (422 bad link or link of another clip, 404 unknown clip).
`DELETE /api/posts/{id}`. `POST /api/posts/{id}/stats` `{"views", "likes"?, "comments"?}` numbers typed in by hand.
`POST /api/posts/{id}/refresh` fetches the numbers now (yt-dlp metadata, no download). The server fetches due posts
every `[learn] poll_min` minutes after the `stats_days` days.

### Posten (upload a clip to the person's own channel)

Runs in the logged-in browser profile of `[social]` (YouTube login: `POST /api/social/youtube/login`); settings in
`[upload]` of config/pipeline.toml. Starts only from the click on «Jetzt posten».
`GET /api/upload` → `{"targets": [{"name": "shorts|tiktok|reels", "label", "network", "network_name", "logged_in",
"title"}], "running": task|null, "login_open"}` (`title`: the network has a separate title field, YouTube only).
`POST /api/jobs/{job}/clips/{clip}/upload` `{"target", "title", "description", "tags": [...]}` → task
`{"id", "job_id", "clip_id", "target", "network", "status": "running|done|error", "step", "url", "error", "post",
"started", "finished"}` (403 not logged in, 404 unknown clip/target or no video, 409 another upload runs, 422 no text).
`GET /api/upload/{id}` → the task. When done, the link is saved as a post (`post`, see `/api/posts`).

`GET /api/learn` → `{"info": {"labels", "liked", "not_liked", "jobs", "posts", "posts_with_views", "trims", "edits",
"min_labels", "min_jobs"}, "suggestions": [{"key": "signals.weight", "current", "proposed", "title", "why", "metric",
"is_applied"}], "applied": {"<key>": {"value", "default"}}}`. Suggestions are computed against the shared settings
(config/pipeline.toml) from review.json of all jobs and posts.json.
`POST /api/learn/apply` `{"keys": [...]}` writes them to config/local.toml `[learned]` (laid over the pipeline settings
for new runs, never for eval/benchmarks). `POST /api/learn/reset` `{"keys"?: [...]}` removes them (no keys: all).
CLI: `clipforge learn [apply|reset] [keys]`.

`POST /api/shutdown` `{force?}` → `{ok, folder, start, start_anywhere}` (how to start again) and stops the server (the menu's "ClipForge beenden" button). A running task: 409 with its name; `force: true` stops anyway (the task continues at its last stage on the next start). 501 when the app was not started by `clipforge ui`.
