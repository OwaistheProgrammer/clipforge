"""Command line: clipforge run <file-or-url> | queue add <...> | ui | clean --older-than <days> | fonts."""

from __future__ import annotations

from . import safe_console

import argparse
import shutil
import sys
import time

from .config import STYLES_DIR, load_settings


def _run_options(args) -> dict:
    from . import options

    return options.clean({"profile": args.profile, "clips": args.clips, "min_score": args.min_score,
                          "captions": args.captions, "style": args.style, "hook": args.hook, "series": args.series,
                          "variant": args.variant, "formats": args.format, "layout": args.layout, "zoom": args.zoom,
                          "burned_subs": args.burned_subs, "mode": args.mode, "language": args.language,
                          "platforms": args.platform})


def _cmd_run(args) -> int:
    from . import options, pipeline
    from .models import Results

    opts = _run_options(args)
    settings = options.settings_for(opts, args.data_dir)
    print(f"Profil: {settings.profile_name}")
    job_dir = pipeline.run(args.source, settings, cookies_from_browser=args.cookies_from_browser, force=args.new_job,
                           options=opts)
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    print(f"\n  {res.moments} Momente gefunden, {len(res.clips)} als Clip gerendert.")
    if res.overview:
        print(f"  Übersicht: {job_dir / res.overview}")
    print()
    for c in res.clips:
        print(f"  [{c.score:3d}] {c.duration_s:4.0f}s  {c.title}")
        print(f"         {job_dir / c.video}")
        for issue in c.platform_issues:
            print(f"         ! {issue}")
    if res.warnings:
        print(f"\n  {len(res.warnings)} Warnung(en), siehe {job_dir / 'results.json'}")
    return 0


def _cmd_clean(args) -> int:
    settings = load_settings(None, args.data_dir)
    limit = time.time() - args.older_than * 86400
    removed = 0
    if settings.jobs_dir.exists():
        for folder in settings.jobs_dir.iterdir():
            if folder.is_dir() and folder.stat().st_mtime < limit:
                shutil.rmtree(folder)
                removed += 1
    print(f"{removed} Job-Ordner geloescht (aelter als {args.older_than} Tage).")
    return 0


def _cmd_fonts(args) -> int:
    from . import fonts

    n = fonts.fetch()
    have = fonts.available()
    print(f"{n} Schrift(en) geladen, {len(have)} Schriftsysteme bereit: {', '.join(sorted(have))}")
    return 0


STATE = {"queued": "wartet", "running": "läuft", "done": "fertig", "failed": "Fehler", "cancelled": "abgebrochen"}


def _server(args):
    import httpx

    return httpx.Client(base_url=f"http://127.0.0.1:{args.port}", timeout=30)


def _call(args, method: str, url: str, **kw):
    import httpx

    try:
        with _server(args) as c:
            r = c.request(method, url, **kw)
    except httpx.ConnectError:
        raise SystemExit(f"Die Prüfliste läuft nicht (Port {args.port}). Zuerst starten: uv run clipforge ui")
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text
        raise SystemExit(f"FEHLER: {detail}")
    return r.json()


def _cmd_queue(args) -> int:
    """The review server's queue (M14): add videos, list, pause, cancel."""
    if args.action == "add":
        if not args.sources:
            raise SystemExit("Bitte mindestens einen Link oder Dateipfad angeben")
        from pathlib import Path

        from .stages import ingest
        srcs = [s if ingest.is_url(s) else str(Path(s).expanduser().resolve()) for s in args.sources]
        r = _call(args, "POST", "/api/jobs", json={"sources": srcs, "options": _run_options(args)})
        print(f"{len(r['task_ids'])} Video(s) eingereiht" +
              (f", {len(r['already_queued'])} warteten schon" if r["already_queued"] else "") + ".")
        args.action = "list"
    if args.action in ("pause", "resume"):
        _call(args, "POST", "/api/queue/pause", json={"paused": args.action == "pause"})
        args.action = "list"
    if args.action == "cancel":
        if not args.sources:
            raise SystemExit("Bitte die Aufgabe nennen, z. B.: clipforge queue cancel t3")
        for tid in args.sources:
            _call(args, "POST", f"/api/tasks/{tid}/cancel")
            print(f"{tid}: abgebrochen (eine laufende Aufgabe stoppt nach dem aktuellen Schritt).")
        args.action = "list"
    q = _call(args, "GET", "/api/queue")
    print("Warteschlange" + (" (pausiert)" if q["paused"] else "") + ":")
    if not q["tasks"]:
        print("  leer")
    for t in q["tasks"][:args.limit]:
        step = f"  [{t['step']}]" if t["state"] == "running" and t.get("step") else ""
        print(f"  {t['task_id']:>5}  {STATE.get(t['state'], t['state']):<11} {t['kind']:<7} {t.get('job_title') or t.get('label') or ''}{step}")
    return 0


def _cmd_ui(args) -> int:
    from .web import server

    server.serve(args.data_dir, args.host, args.port, open_browser=not args.no_browser)
    return 0


def _add_run_options(r) -> None:
    """Options of a run (clipforge run and clipforge queue add)."""
    r.add_argument("--profile", choices=["fast", "balanced", "quality"], default=None)
    r.add_argument("--clips", type=int, default=None, help="at most this many finished clips (default from config)")
    r.add_argument("--style", choices=sorted(x.stem for x in STYLES_DIR.glob("*.json")), default=None,
                   help="caption style from styles/ (default from config/pipeline.toml)")
    r.add_argument("--hook", choices=["on", "off"], default=None,
                   help="show the clip title at the top for the first seconds")
    r.add_argument("--series", choices=["on", "off"], default=None,
                   help="also find longer stories and cut them into parts (Part 1/3 ...)")
    r.add_argument("--captions", choices=["on", "off"], default=None,
                   help="burn captions into the clips (on) or not (off); default from config/pipeline.toml")
    r.add_argument("--variant", choices=["short", "medium", "long"], default=None,
                   help="clip length: short (~25 s), medium (as chosen by the AI) or long (~55 s, more context)")
    r.add_argument("--min-score", type=int, default=None, help="render moments with at least this score (0-100)")
    r.add_argument("--format", default=None,
                   help="output sizes, comma separated: 9x16,4x5,1x1,3x4,2x3,16x9,21x9 (default from config)")
    r.add_argument("--platform", default=None,
                   help="target platforms, comma separated: tiktok,shorts,reels,... (config/platforms.toml); "
                        "sets the formats and keeps captions inside their safe zones")
    r.add_argument("--layout", choices=["auto", "crop", "blur", "black", "split", "facecam"], default=None,
                   help="crop: fill and follow the face; blur: whole video on a blurred copy; black: black bars; "
                        "split: two speakers stacked; facecam: webcam on top, game below")
    r.add_argument("--zoom", type=float, default=None, help="blur/black: zoom in from the sides, e.g. 1.3")
    r.add_argument("--burned-subs", choices=["keep", "crop", "cover", "delogo", "ignore"], default=None,
                   help="what to do when the video already has subtitles in the picture (default from config)")
    r.add_argument("--mode", choices=["auto", "a", "b"], default=None,
                   help="a: download the whole video; b: sound first, then only the chosen parts (long links); "
                        "auto: b for links longer than mode_b_above_minutes (config/profiles.toml)")
    r.add_argument("--language", default=None, help="spoken language, e.g. de, en (default: auto)")


def main(argv: list[str] | None = None) -> int:
    safe_console()
    ap = argparse.ArgumentParser(prog="clipforge", description="Local AI clipping tool")
    ap.add_argument("--data-dir", default=None, help="work folder (default: data/ or CLIPFORGE_DATA_DIR)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="make short clips from a file or URL")
    r.add_argument("source", help="video file path or URL")
    _add_run_options(r)
    r.add_argument("--cookies-from-browser", default=None, help="e.g. chrome, edge, firefox (for own logins)")
    r.add_argument("--new-job", action="store_true", help="start a fresh job instead of reusing the cache")
    r.set_defaults(func=_cmd_run)

    c = sub.add_parser("clean", help="delete old job folders")
    c.add_argument("--older-than", type=int, default=14, help="days")
    c.set_defaults(func=_cmd_clean)

    f = sub.add_parser("fonts", help="download caption fonts for other scripts (Chinese, Arabic, Thai, ...)")
    f.set_defaults(func=_cmd_fonts)

    q = sub.add_parser("queue", help="queue of the review page: add videos, list, pause, cancel (M14)")
    q.add_argument("action", choices=["add", "list", "pause", "resume", "cancel"])
    q.add_argument("sources", nargs="*", help="add: files or links; cancel: task ids like t3")
    q.add_argument("--port", type=int, default=8765)
    q.add_argument("--limit", type=int, default=20, help="list: show at most this many tasks")
    _add_run_options(q)
    q.set_defaults(func=_cmd_queue)

    u = sub.add_parser("ui", help="open the review page in the browser (accept, trim, correct, render again)")
    u.add_argument("--port", type=int, default=8765)
    u.add_argument("--host", default="127.0.0.1", help="127.0.0.1 = only this computer")
    u.add_argument("--no-browser", action="store_true", help="do not open the browser")
    u.set_defaults(func=_cmd_ui)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("abgebrochen")
        return 130
    except Exception as e:  # noqa: BLE001 - show a short message to the user, not a traceback
        print(f"FEHLER: {type(e).__name__}: {e}", file=sys.stderr)
        if "--debug" in sys.argv or __import__("os").environ.get("CLIPFORGE_DEBUG"):
            raise
        return 1


if __name__ == "__main__":
    sys.exit(main())
