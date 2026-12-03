"""Command line: clipforge run <file-or-url> | queue add <...> | ui | clean --older-than <days> | fonts."""

from __future__ import annotations

from . import safe_console

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

from .config import STYLES_DIR, load_settings


def _run_options(args) -> dict:
    from . import options

    return options.clean({"profile": args.profile, "clips": args.clips, "min_score": args.min_score,
                          "captions": args.captions, "style": args.style, "hook": args.hook, "series": args.series,
                          "variant": args.variant, "formats": args.format, "layout": args.layout, "zoom": args.zoom,
                          "burned_subs": args.burned_subs, "mode": args.mode, "language": args.language,
                          "platforms": args.platform,
                          "tight_cut": args.tight_cut, "caption_lang": args.caption_lang,
                          "brand": args.brand, "subs": args.subs, "collection": args.collection,
                          "hook_style": args.hook_style, "progress_bar": args.progress_bar,
                          "depth": args.depth, "parts": args.parts, "parts_from": args.parts_from,
                          "parts_to": args.parts_to, "content": args.content})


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
    if args.sources:
        return _clean_sources(settings)
    if args.archive or args.unarchive:
        return _archive(settings, back=args.unarchive)
    limit = time.time() - args.older_than * 86400
    removed = 0
    if settings.jobs_dir.exists():
        for folder in settings.jobs_dir.iterdir():
            if folder.is_dir() and folder.stat().st_mtime < limit:
                shutil.rmtree(folder)
                removed += 1
    print(f"{removed} Job-Ordner geloescht (aelter als {args.older_than} Tage).")
    return 0


def _archive(settings, back: bool = False) -> int:
    """clean --archive: big files of the golden set and measurement folders to [storage] archive_to (e.g. Google
    Drive), small files stay. clean --unarchive: copy them back (before a new measurement)."""
    from . import storage

    st = settings.pipeline.get("storage", {})
    target = Path(str(st.get("archive_to") or "").strip()).expanduser()
    if not str(st.get("archive_to") or "").strip():
        print("Kein Archiv-Ordner: in config/local.toml unter [paths] archive_to = \"G:/Meine Ablage/...\" eintragen.")
        return 1
    if not target.parent.is_dir():
        print(f"Archiv-Ordner nicht erreichbar: {target}. Läuft Google Drive?")
        return 1
    if back:
        n = storage.unarchive(settings.data_dir, target, print)
        print(f"Zusammen {n / 1e9:.1f} GB zurückgeholt.")
    else:
        n = storage.archive(settings.data_dir, target, st.get("archive_folders", []),
                            st.get("archive_min_mb", 5), print)
        print(f"Zusammen {n / 1e9:.1f} GB ins Archiv verschoben: {target}")
    return 0


def _clean_sources(settings) -> int:
    """clean --sources: older jobs like new ones. Clips once (hard links, no ZIPs), a slim copy in the storage
    folder, then the source video and audio.wav deleted (downloaded again when the job is rendered again)."""
    from . import storage
    from .jobs import Job
    from .stages import export

    p = settings.pipeline
    target = str(p.get("storage", {}).get("copy_to") or "").strip()
    total = 0
    for folder in sorted(settings.jobs_dir.iterdir()) if settings.jobs_dir.exists() else []:
        if not (folder / "results.json").exists():
            continue                      # not finished: leave it alone
        job = Job(folder)
        freed = storage.slim_export(job)
        copied = export.copy_out(job, p, print) if target else None
        if copied is not None:
            freed += storage.clean(job, {**p, "storage": {**p["storage"], "clean_after_copy": True}},
                                   settings.data_dir, print, copied)
        print(f"{folder.name}: {freed / 1e6:.0f} MB frei")
        total += freed
    if target:
        drive = storage.slim_storage(Path(target).expanduser())
        print(f"Ablage {target}: {drive / 1e6:.0f} MB doppelte Videos und ZIPs entfernt")
        total += drive
    print(f"Zusammen {total / 1e9:.1f} GB frei.")
    return 0


def _cmd_fonts(args) -> int:
    from . import fonts

    n = fonts.fetch()
    have = fonts.available()
    print(f"{n} Schrift(en) geladen, {len(have)} Schriftsysteme bereit: {', '.join(sorted(have))}")
    return 0


def _cmd_models(args) -> int:
    """Download the model files that are not in git (M14b). Existing files are skipped."""
    from . import model_files as mf

    if args.check:
        for m in mf.status():
            print(f"  {'ok    ' if m['present'] else 'fehlt '} {m['label']} (ca. {m['mb']} MB)")
        return 1 if mf.missing_needed() else 0
    whisper = args.whisper
    if whisper == "auto":
        whisper = "turbo" if mf.has_intel_gpu() else "none"
        if whisper == "none":
            print("Keine Intel-Grafik: Whisper läuft mit faster-whisper auf der CPU (lädt sein Modell beim ersten Lauf).")
    names = {"none": [], "small": ["small"], "turbo": ["turbo"], "all": ["small", "turbo"]}[whisper]
    loaded = mf.fetch(names)
    print(f"Fertig: {len(loaded)} geladen." if loaded else "Fertig: alles war schon da.")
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


def _cmd_watch(args) -> int:
    """Watch folders: new recordings there are queued on the review page (it must be running)."""
    from pathlib import Path

    from .config import load_settings
    from .web.watch import Watcher

    settings = load_settings(None, args.data_dir)
    w = Watcher(Path(settings.data_dir), lambda s, o: "", settings.pipeline.get("watch"))
    now = w.load()
    try:
        if args.action == "add":
            w.set(folders=now["folders"] + [str(Path(f).expanduser().resolve()) for f in args.folders])
        elif args.action == "remove":
            drop = {str(Path(f).expanduser().resolve()) for f in args.folders}
            w.set(folders=[f for f in now["folders"] if f not in drop])
        elif args.action in ("on", "off"):
            w.set(enabled=args.action == "on")
    except ValueError as e:
        raise SystemExit(str(e))
    v = w.view()
    print(f"Ordner beobachten: {'an' if v['enabled'] else 'aus'}")
    for f in v["folders"]:
        print(f"  {f['path']}" + ("" if f["exists"] else "  (nicht gefunden)"))
    if not v["folders"]:
        print("  (kein Ordner) – hinzufügen: clipforge watch add <ordner>")
    print("Neue Videos werden eingereiht, solange die Prüfliste läuft (clipforge ui).")
    return 0


def _cmd_radar(args) -> int:
    """Trend radar: channels in <data>/radar.json. check scores now; queueing happens in the review page (clipforge ui)."""
    import time
    from pathlib import Path

    from .config import load_settings
    from .radar import Radar

    settings = load_settings(None, args.data_dir)
    from .social import Social
    r = Radar(Path(settings.data_dir), None, settings.pipeline.get("radar"), settings=settings,
              social=Social(Path(settings.data_dir), settings.pipeline.get("social")))
    try:
        if args.action == "add":
            if not args.channels:
                raise SystemExit("Bitte einen Kanal angeben, z. B.: clipforge radar add @MrBeast twitch.tv/xqc")
            r.add_channels(args.channels)
        elif args.action == "remove":
            r.remove_channels(args.channels)
        elif args.action in ("on", "off"):
            r.set(enabled=args.action == "on")
        elif args.action == "check":
            found = r.check(force=True)
            print(f"{len(found)} neue(r) Treffer.")
        elif args.action in ("search", "keyword", "unkeyword"):
            q = " ".join(args.channels)
            if not q:
                raise SystemExit("Bitte ein Stichwort angeben, z. B.: clipforge radar search roblox")
            types = [t for t in (args.type or "").split(",") if t]
            if args.action == "keyword":
                r.add_keywords([{"q": q, "types": types, "min_s": args.min_s, "max_s": args.max_s}])
            elif args.action == "unkeyword":
                r.remove_keywords([q])
            else:
                res = r.search(q, types, args.min_s, args.max_s)
                for p, err in res["errors"].items():
                    print(f"  {p}: FEHLER {err}")
                print(f"{len(res['results'])} Videos zu «{res['q']}» (von {res['total']}), bester Trend zuerst:")
                for v in res["results"][:40]:
                    sc = f"{v['score']:>5.0f}" if v["score"] is not None else "    -"
                    print(f"  {sc}  {v['type']:<5} {v['vph']:>8}/h  {v['channel'][:20]:<20} {v['title'][:50]}  {v['url']}")
                return 0
    except ValueError as e:
        raise SystemExit(str(e))
    v = r.view()
    print(f"Trend-Radar: {'an' if v['enabled'] else 'aus'}, alle {v['interval_min']} min, Treffer ab Score "
          f"{v['min_score']}, max. {v['max_per_day']} pro Tag eingereiht")
    for c in v["channels"]:
        print(f"  {c['platform']:>7}  {c.get('name') or c['key']}" + (f"  FEHLER: {c['error']}" if c.get("error") else ""))
    if not v["channels"]:
        print("  (kein Kanal) – hinzufügen: clipforge radar add @kanal twitch.tv/name")
    for k in v["keywords"]:
        print(f"  Stichwort «{k['q']}» {','.join(k['types']) or 'alle Arten'}"
              + (f"  FEHLER: {k['error']}" if k.get("error") else ""))
    for h in v["hits"][:15]:
        when = time.strftime("%d.%m. %H:%M", time.localtime(h["found"]))
        print(f"  {h['score']:>5.0f}  {when}  {h['status']:<8} {h['channel']}: {h['title'][:60]}"
              + (f"  ({h['note']})" if h.get("note") else ""))
    print("Treffer werden eingereiht, solange die Prüfliste läuft (clipforge ui).")
    return 0


def _cmd_learn(args) -> int:
    """Show what ClipForge learned; apply or undo suggestions (config/local.toml [learned])."""
    from pathlib import Path

    from . import learn
    from .config import load_local, load_settings

    settings = load_settings(None, args.data_dir)
    shared = load_settings(None, args.data_dir, use_local=False).pipeline

    def show():
        return learn.view(Path(settings.data_dir), shared, load_local())
    v = show()
    if args.action == "apply":
        try:
            learn.apply(v["suggestions"], args.keys or [x["key"] for x in v["suggestions"]])
        except ValueError as e:
            raise SystemExit(str(e))
        v = show()
    elif args.action == "reset":
        learn.reset(args.keys or None)
        v = show()
    i = v["info"]
    print(f"Daten: {i['labels']} Clips mit Entscheid oder Zahlen ({i['liked']} gemocht, {i['not_liked']} nicht) "
          f"aus {i['jobs']} Videos, {i['posts']} Posts ({i['posts_with_views']} mit Zahlen), "
          f"{i['trims']} eigene Zeiten, {i['edits']} Editor-Änderungen.")
    if i["labels"] < i["min_labels"]:
        print(f"Für Score-Vorschläge braucht es mindestens {i['min_labels']} Clips aus {i['min_jobs']} Videos.")
    for sug in v["suggestions"]:
        mark = "AKTIV  " if sug["is_applied"] else "Vorschlag"
        print(f"  {mark} {sug['key']}: {sug['current']} -> {sug['proposed']}  {sug['title']}. {sug['why']}")
    if not v["suggestions"]:
        print("  Noch keine Vorschläge.")
    for k, a in v["applied"].items():
        print(f"  angewendet: {k} = {a['value']} (Standard {a['default']})")
    if v["suggestions"] and args.action == "show":
        print("Übernehmen: clipforge learn apply [schlüssel]   Rückgängig: clipforge learn reset")
    return 0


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


def _ask(question: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    got = input(f"{question}{hint}: ").strip()
    return got or default


def _pick(title: str, items: list[tuple[str, str]], default: str) -> str:
    """Numbered choice; returns the name. items: (name, label)."""
    print(f"\n{title}")
    for i, (name, label) in enumerate(items, 1):
        mark = "  <- jetzt" if name == default else ""
        print(f"  {i:>2}. {label}{mark}")
    while True:
        got = _ask("Nummer (Enter = behalten)", "")
        if not got:
            return default
        if got.isdigit() and 1 <= int(got) <= len(items):
            return items[int(got) - 1][0]
        print("  Bitte eine Nummer aus der Liste.")


def _ask_key(env: str, url: str | None) -> None:
    import getpass

    from . import setup_wizard as sw
    if sw.has_key(env):
        if _ask(f"  Schlüssel {env} ist gesetzt. Ersetzen? (j/N)", "n").lower() not in ("j", "ja", "y", "yes"):
            return
    if url:
        print(f"  Schlüssel holen: {url}")
    key = getpass.getpass(f"  {env} einfügen (Eingabe bleibt unsichtbar, Enter = überspringen): ").strip()
    if key:
        sw.save_key(env, key)
        print(f"  gespeichert in .env ({env})")


def _print_status(sw) -> None:
    hw = sw.hardware()
    st = sw.status()
    print("Computer:")
    print(f"  {hw['cpu_cores']} Kerne, {hw['ram_gb']} GB RAM, FFmpeg: {'ja' if hw['ffmpeg'] else 'FEHLT'}")
    print(f"  Video-Encoder: {', '.join(hw['encoders']) or '-'}   OpenVINO: {', '.join(hw['openvino']) or '-'}"
          f"   NVIDIA: {'ja' if hw['nvidia'] else 'nein'}")
    for tip in sw.advice(hw):
        print(f"  Tipp: {tip}")
    from . import model_files
    miss = model_files.missing_needed()
    if miss:
        print("  Modelle fehlen: " + ", ".join(m["label"] for m in miss) + "  →  uv run clipforge models")
    llm = st["llm"]
    print("Einstellungen" + (f" ({st['local_file']})" if st["local_exists"] else " (Standard, keine eigene Datei)") + ":")
    print(f"  KI: {llm['provider'] or 'ollama (Standard)'} {llm['model']}".rstrip())
    print(f"  Transkription: {st['transcribe']['provider']}")
    if st["profile"]:
        print(f"  Profil: {st['profile']}")
    if st["data_dir"]:
        print(f"  Datenordner: {st['data_dir']}")
    keys = [(p["key_env"], p["key_set"]) for p in st["providers"] + st["whisper"] if p.get("key_env")]
    seen = {}
    for k, v in keys:
        seen[k] = v
    print("  Schlüssel in .env: " + ", ".join(f"{k} {'✓' if v else '-'}" for k, v in sorted(seen.items())))


def _cmd_setup(args) -> int:
    """Set up ClipForge for this computer (M14b): LLM, transcription, keys, data folder."""
    from . import llm as llm_mod
    from . import setup_wizard as sw
    from .config import load_settings

    load_settings()                    # reads .env, so existing keys count
    _print_status(sw)
    if args.check:
        if args.test:
            r = sw.test_llm()
            print(f"Test {r['llm']}: {'OK' if r['ok'] else 'FEHLER: ' + r['message']} ({r['seconds']} s)")
        return 0
    st = sw.status()
    print("\nEinrichtung. Enter übernimmt jeweils den Vorschlag in [Klammern]. Ctrl+C bricht ab, nichts wird halb gespeichert.")
    provs = st["providers"]
    cur = st["llm"]["provider"] or "ollama"
    name = _pick("1) Welche KI wählt die Clips aus?", [(p["name"], p["label"]) for p in provs], cur)
    prov = next(p for p in provs if p["name"] == name)
    base_url = st["llm"]["base_url"] if name == cur else ""
    if prov["kind"] == "openai" and (name == "custom" or prov["local"]):
        base_url = _ask("  Server-Adresse", base_url or prov["base_url"])
        if base_url == prov["base_url"]:
            base_url = ""
    choice = {"provider": name, **({"base_url": base_url} if base_url else {})}
    if prov.get("key_env") and not llm_mod.resolve(choice)["local"]:      # a server on this computer: no key
        _ask_key(prov["key_env"], prov.get("key_url"))
    model = st["llm"]["model"] if name == cur else ""
    try:
        models = llm_mod.list_models(choice, os.environ.get("OLLAMA_URL"))
    except llm_mod.LlmUnavailable as e:
        models = []
        print(f"  (Modell-Liste nicht verfügbar: {e})")
    if models:
        show = models[:40]
        print("  Modelle: " + ", ".join(show) + (f" … (+{len(models) - 40})" if len(models) > 40 else ""))
    model = _ask("  Modell", model or prov["model"] or (models[0] if models else ""))
    choice["model"] = model
    if _ask("  Verbindung jetzt testen? Bei Bezahl-Anbietern kostet das einen Bruchteil eines Rappens (J/n)",
            "j").lower() in ("j", "ja", "y", "yes"):
        r = sw.test_llm({"llm": choice})
        print(f"  Test: {'OK' if r['ok'] else 'FEHLER: ' + r['message']} ({r['seconds']} s)")
    wh = st["whisper"]
    tname = _pick("2) Wer schreibt das Transkript (Whisper)?", [(w["name"], w["label"]) for w in wh],
                  st["transcribe"]["provider"])
    w = next(x for x in wh if x["name"] == tname)
    if w.get("key_env"):
        _ask_key(w["key_env"], w.get("key_url"))
    prof = _pick("3) Standard-Profil", [("", "wie in profiles.toml (balanced)"), ("fast", "fast: schnell"),
                                        ("balanced", "balanced: ausgewogen"), ("quality", "quality: beste Qualität, langsam")],
                 st["profile"])
    data_dir = _ask("4) Datenordner für Videos und Clips (Enter = Standard: data/ im Projekt)", st["data_dir"])
    change = sw.check_choice({"llm": choice, "transcribe": {"provider": tname}, "profile": prof, "data_dir": data_dir})
    sw.save(change)
    print(f"\nGespeichert: {sw.local_path()}")
    print("Fertig. Starten mit:  uv run clipforge ui   (Prüfliste im Browser)  oder  uv run clipforge run <Link>")
    return 0


def _cmd_mcp(args) -> int:
    """MCP server for AI assistants (M14b); stdout belongs to the MCP protocol: print nothing here."""
    from . import mcp_server

    mcp_server.main(port=args.port, http=args.http, http_port=args.http_port, start_ui=not args.no_start,
                    data_dir=args.data_dir)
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
    r.add_argument("--hook-style", choices=["box", "card", "impact"], default=None,
                   help="hook look: box (the caption style's own), card (white card), impact (big, jumps in)")
    r.add_argument("--depth", choices=["off", "blur", "title", "both"], default=None,
                   help="depth look: blur = soft background behind the person, title = hook behind the person")
    r.add_argument("--progress-bar", choices=["on", "off"], default=None,
                   help="thin bar that fills over the clip")
    r.add_argument("--subs", default=None,
                   help="your own subtitle file (.srt/.vtt) instead of Whisper (also set --language)")
    r.add_argument("--brand", choices=["on", "off"], default=None,
                   help="your logo and outro from [brand] in config/pipeline.toml (default off)")
    r.add_argument("--caption-lang", default=None,
                   help="translate the captions into this language, e.g. en (off = original language)")
    r.add_argument("--tight-cut", choices=["on", "off"], default=None,
                   help="cut long pauses between words out of the clips (jump-cut feel)")
    r.add_argument("--collection", choices=["on", "off"], default=None,
                   help="also make one best-of video from the finished clips (chapter cards between them)")
    r.add_argument("--content", choices=["auto", "talk", "gameplay"], default=None,
                   help="gameplay: game video (Roblox, Minecraft ...): moments from sound and motion, facecam on top; "
                        "talk: always as speech; auto (default): a game word in the title or very little speech")
    r.add_argument("--parts", default=None, metavar="SECONDS",
                   help="cut the whole video (or --parts-from/--parts-to) into parts of about this length, in order "
                        "(Part 1/N ...), instead of picking moments; e.g. --parts 60")
    r.add_argument("--parts-from", default=None, metavar="TIME", help="parts start here (seconds or m:ss)")
    r.add_argument("--parts-to", default=None, metavar="TIME", help="parts end here (seconds or m:ss)")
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
    c.add_argument("--sources", action="store_true",
                   help="instead: keep the jobs, delete duplicate clips, ZIPs, source videos and audio.wav "
                        "(after a copy to the storage folder; the source is downloaded again for a new render)")
    c.add_argument("--archive", action="store_true",
                   help="instead: move the big files of the golden set and measurement folders to "
                        "[paths] archive_to (e.g. Google Drive)")
    c.add_argument("--unarchive", action="store_true", help="instead: copy the archived files back")
    c.set_defaults(func=_cmd_clean)

    f = sub.add_parser("fonts", help="download caption fonts for other scripts (Chinese, Arabic, Thai, ...)")
    f.set_defaults(func=_cmd_fonts)

    mo = sub.add_parser("models", help="download the model files (faces, laughter, Whisper for Intel GPU) (M14b)")
    mo.add_argument("--whisper", choices=["auto", "none", "small", "turbo", "all"], default="auto",
                    help="OpenVINO Whisper for Intel graphics (auto: turbo if an Intel GPU is found)")
    mo.add_argument("--check", action="store_true", help="only show what is there and what is missing")
    mo.set_defaults(func=_cmd_models)

    wa = sub.add_parser("watch", help="watch folders (e.g. OBS recordings): new videos are queued automatically")
    wa.add_argument("action", choices=["list", "add", "remove", "on", "off"])
    wa.add_argument("folders", nargs="*")
    wa.set_defaults(func=_cmd_watch)
    ra = sub.add_parser("radar", help="trend radar (M16): watch YouTube/Twitch channels, queue videos that run "
                                       "much better than usual")
    ra.add_argument("action", choices=["list", "add", "remove", "check", "on", "off", "search", "keyword",
                                       "unkeyword"])
    ra.add_argument("channels", nargs="*", help="@name, a YouTube channel link, twitch.tv/name or twitch:name; "
                                                 "search/keyword/unkeyword: a word, e.g. roblox")
    ra.add_argument("--type", help="search/keyword: video,short,vod (default: all)")
    ra.add_argument("--min-s", type=float, help="search/keyword: shortest length in seconds")
    ra.add_argument("--max-s", type=float, help="search/keyword: longest length in seconds")
    ra.set_defaults(func=_cmd_radar)
    le = sub.add_parser("learn", help="self-learning (M17): suggestions from your decisions and posted clips")
    le.add_argument("action", nargs="?", default="show", choices=["show", "apply", "reset"])
    le.add_argument("keys", nargs="*", help="apply/reset: e.g. signals.weight (apply without keys: all)")
    le.set_defaults(func=_cmd_learn)

    q = sub.add_parser("queue", help="queue of the review page: add videos, list, pause, cancel (M14)")
    q.add_argument("action", choices=["add", "list", "pause", "resume", "cancel"])
    q.add_argument("sources", nargs="*", help="add: files or links; cancel: task ids like t3")
    q.add_argument("--port", type=int, default=8765)
    q.add_argument("--limit", type=int, default=20, help="list: show at most this many tasks")
    _add_run_options(q)
    q.set_defaults(func=_cmd_queue)

    st = sub.add_parser("setup", help="set up this computer: AI provider, transcription, keys (M14b)")
    st.add_argument("--check", action="store_true", help="only show the computer and the current settings")
    st.add_argument("--test", action="store_true", help="with --check: one tiny test call to the chosen AI")
    st.set_defaults(func=_cmd_setup)

    m = sub.add_parser("mcp", help="MCP server: let Claude Desktop, Cursor & co. drive ClipForge (M14b)")
    m.add_argument("--port", type=int, default=8765, help="port of the review server (started if needed)")
    m.add_argument("--http", action="store_true", help="streamable HTTP instead of stdio")
    m.add_argument("--http-port", type=int, default=8770)
    m.add_argument("--no-start", action="store_true", help="do not start the review server automatically")
    m.set_defaults(func=_cmd_mcp)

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
