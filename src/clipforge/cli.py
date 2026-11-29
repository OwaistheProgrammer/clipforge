"""Command line: clipforge run <file-or-url> | clipforge clean --older-than <days>."""

from __future__ import annotations

from . import safe_console

import argparse
import shutil
import sys
import time

from .config import STYLES_DIR, load_settings


def _cmd_run(args) -> int:
    from . import pipeline
    from .models import Results

    settings = load_settings(args.profile, args.data_dir)
    if args.clips:
        settings.pipeline["clips"]["render_max"] = args.clips
    if args.min_score is not None:
        settings.pipeline["clips"]["render_min_score"] = args.min_score
    if args.captions is not None:
        settings.pipeline["output"]["captions"] = args.captions == "on"
    if args.style:
        settings.pipeline["output"]["style"] = args.style
    if args.hook is not None:
        settings.pipeline["output"]["hook"] = args.hook == "on"
    if args.series is not None:
        settings.pipeline["series"]["enabled"] = args.series == "on"
    if args.variant:
        settings.pipeline["variants"]["render"] = args.variant
    if args.format:
        names = [f.strip() for f in args.format.split(",") if f.strip()]
        unknown = [f for f in names if f not in settings.pipeline["format_sizes"]]
        if unknown:
            raise ValueError(f"unknown format {unknown}, choose from {list(settings.pipeline['format_sizes'])}")
        settings.pipeline["output"]["formats"] = names
    if args.layout:
        settings.pipeline["output"]["layout"] = args.layout
    if args.zoom:
        settings.pipeline["layout"]["blur_zoom"] = args.zoom
    if args.burned_subs:
        settings.pipeline["burned_subs"]["action"] = args.burned_subs
    if args.mode:
        settings.pipeline.setdefault("mode_b", {})["mode"] = args.mode
    if args.language:
        from .stages.transcribe import check_language

        settings.pipeline["transcribe"]["language"] = check_language(args.language)
    print(f"Profil: {settings.profile_name}")
    job_dir = pipeline.run(args.source, settings, cookies_from_browser=args.cookies_from_browser, force=args.new_job)
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    print(f"\n  {res.moments} Momente gefunden, {len(res.clips)} als Clip gerendert.")
    if res.overview:
        print(f"  Übersicht: {job_dir / res.overview}")
    print()
    for c in res.clips:
        print(f"  [{c.score:3d}] {c.duration_s:4.0f}s  {c.title}")
        print(f"         {job_dir / c.video}")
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


def main(argv: list[str] | None = None) -> int:
    safe_console()
    ap = argparse.ArgumentParser(prog="clipforge", description="Local AI clipping tool")
    ap.add_argument("--data-dir", default=None, help="work folder (default: data/ or CLIPFORGE_DATA_DIR)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="make short clips from a file or URL")
    r.add_argument("source", help="video file path or URL")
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
    r.add_argument("--cookies-from-browser", default=None, help="e.g. chrome, edge, firefox (for own logins)")
    r.add_argument("--new-job", action="store_true", help="start a fresh job instead of reusing the cache")
    r.set_defaults(func=_cmd_run)

    c = sub.add_parser("clean", help="delete old job folders")
    c.add_argument("--older-than", type=int, default=14, help="days")
    c.set_defaults(func=_cmd_clean)

    f = sub.add_parser("fonts", help="download caption fonts for other scripts (Chinese, Arabic, Thai, ...)")
    f.set_defaults(func=_cmd_fonts)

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
