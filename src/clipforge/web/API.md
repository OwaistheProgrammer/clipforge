# ClipForge review UI – HTTP API (M10)

Server: `uv run clipforge ui` → http://127.0.0.1:8765 (local only). Static files from `src/clipforge/web/static/`
(`index.html`, `app.css`, `app.js`, no build step, no CDN, everything must work offline).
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
 "warnings": ["…"]}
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
{"task_id": "t3", "kind": "render" | "run", "job_id": "…", "state": "queued" | "running" | "done" | "failed",
 "step": "render:c09:9x16", "log": ["last 200 lines"], "error": null, "started": 1764400000.0, "ended": null}
```
`GET /api/tasks` → the same for all tasks of this server run (newest first).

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
              "platforms": []}}
```
