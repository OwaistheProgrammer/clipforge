"""Run all stages in order with caching. Each stage only reruns when its inputs changed."""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path

from . import options as run_options
from . import brand, gameplay, platforms, review, sources, storage, tightcut
from .config import ROOT, Settings
from .jobs import Job, file_key, json_key, make_cache_key
from .models import ClipQc, Candidates, Critiques, Plan, ProbeInfo, QcTech, SourceInfo, SourceRef, Transcript
from .stages import (asd, audio, boundaries, captions, cliffhanger, collection, cover, matte, critic, export, fetch_sections, ingest,
                     packaging, postcopy, probe, qc,
                     parts, quality, render, reframe, score, select, signals, speakers, subs, titles, track)
from .stages import transcribe as transcribe_stage
from .stages import transcribe_srt


def _style_key(name: str) -> str:
    return json_key(ROOT / "styles" / f"{name}.json")


def _ingest_mode_key(job, ref: SourceRef, mode_req: str, mb: dict) -> dict:
    """Extra ingest key parts for mode b. Mode a keeps the key from before M9 (old URL jobs stay cached):
    --mode b adds them; --mode a on a job that is in mode b adds {"mode": "a"} so it is downloaded whole."""
    if ref.kind == "file":
        return {}
    if mode_req == "b":
        return {"mode": "b", "max_height": mb.get("max_height", 1080)}
    if mode_req == "a" and job.path("source.json").exists():
        try:
            if job.load_model("source.json", SourceInfo).mode == "b":
                return {"mode": "a"}
        except ValueError:
            pass
    return {}


def run(source: str, settings: Settings, cookies_from_browser: str | None = None,
        llm_fn: select.LlmFn | None = None, force: bool = False, log=print,
        heatmap: list[dict] | None = None, stop_after: str | None = None, title: str | None = None,
        options: dict | None = None, job_dir: Path | None = None) -> Path:
    """heatmap: known heatmap for a local file. stop_after="boundaries": only choose clips (no render),
    stop_after="signals": transcript and signals only (no LLM), stop_after="scores": like boundaries
    but without the titles LLM call (for evaluation).
    Audio-only sources always stop after boundaries.
    job_dir: run this existing job (review UI) instead of the newest job of the source.
    options: the run options (CLI flags or review UI), stored in the job so a rerender uses the same ones."""
    t_start = time.perf_counter()
    p, prof = settings.pipeline, settings.profile
    if ingest.is_url(source):
        ref = SourceRef(kind="url", value=source.strip(), platform=ingest.platform_of(source))
    else:
        ref = SourceRef(kind="file", value=str(Path(source).expanduser().resolve()))

    job = Job(Path(job_dir)) if job_dir else None if force else Job.find_existing(settings.jobs_dir, ref)
    if job is None:
        job = Job.create(settings.jobs_dir, ref, settings.profile_name)
    log(f"Job {job.manifest.job_id}  ({job.dir})")
    if options is not None:
        run_options.save(job, options, settings.profile_name, run_options.engines(settings))
    all_warnings: list[str] = []

    def stage(name, version, key, fn):
        rec = job.run_stage(name, version, key, fn, log)
        all_warnings.extend(rec.warnings)
        return rec

    # ingest: for files the key includes size+mtime, for URLs the URL itself
    # (mode a/b only matters for URLs: local file keys stay as before M9)
    mb = p.get("mode_b", {})
    mode_req = mb.get("mode", "auto")
    ing_key = file_key(Path(ref.value)) if ref.kind == "file" else ref.value
    url_mode = _ingest_mode_key(job, ref, mode_req, mb)
    ing_cache = make_cache_key("ingest", ingest.VERSION, src=ing_key, heat=heatmap or [], title=title, **url_mode)
    if mode_req == "auto" and ref.kind == "url" and not job.is_cached("ingest", ing_cache):
        for forced in ("b", "a"):            # an earlier --mode b / --mode a run: keep its download
            alt = make_cache_key("ingest", ingest.VERSION, src=ing_key, heat=heatmap or [], title=title,
                                 **_ingest_mode_key(job, ref, forced, mb))
            if job.is_cached("ingest", alt):
                ing_cache = alt
                break
    stage("ingest", ingest.VERSION, ing_cache,
          lambda: ingest.run(job, source, settings.devices["render"]["encoders"], cookies_from_browser,
                             settings.data_dir / "downloads", heatmap, title, mode_req,
                             prof.get("mode_b_above_minutes"), mb.get("max_height", 1080)))
    # the source was deleted after the copy to the storage folder (storage.clean): download it again
    storage.ensure_source(job, settings.data_dir / "downloads", cookies_from_browser, mb.get("max_height", 1080), log)
    storage.restore_clips(job, log)     # clips deleted after the copy: back from the storage folder (no re-render)
    src_info = job.load_model("source.json", SourceInfo)
    mode_b = src_info.mode == "b"
    if job.manifest.mode != ("B" if mode_b else "A"):
        job.manifest.mode = "B" if mode_b else "A"
        job.save_manifest()
    if mode_b:
        log("Modus B: nur Ton geladen, Video folgt in Abschnitten")
    video = Path(src_info.path)     # mode b: the audio-only file
    vkey = file_key(video)

    stage("probe", probe.VERSION, make_cache_key("probe", probe.VERSION, video=vkey,
                                                 heat=json_key(job.path("heatmap.json")),
                                                 **({"src": json_key(job.path("source.json"))} if mode_b else {})),
          lambda: probe.run(job))
    stage("audio", audio.VERSION, make_cache_key("audio", audio.VERSION, video=vkey), lambda: audio.run(job))
    storage.restore(job)       # a re-made audio.wav keeps its old cache identity (no new Whisper run)
    if subs_file := p["transcribe"].get("subs_file"):     # own subtitles instead of Whisper
        stage("transcribe", transcribe_srt.VERSION,
              make_cache_key("transcribe_srt", transcribe_srt.VERSION, subs=file_key(Path(subs_file)),
                             seg=p["segments"], lang=p["transcribe"].get("language")),
              lambda: transcribe_srt.run(job, Path(subs_file), p))
    else:
        stage("transcribe", transcribe_stage.VERSION,
              make_cache_key("transcribe", transcribe_stage.VERSION, audio=file_key(job.path("audio.wav")),
                             cfg=prof["transcribe"], seg=p["segments"], tr=p["transcribe"],
                             **({"cloud": prof["transcribe_cloud"]} if prof.get("transcribe_cloud") else {})),
              lambda: transcribe_stage.run(job, prof, settings.devices, p, log))
    # M21: gameplay or talk? Gameplay changes signals, selection and layout (a changed copy of the settings)
    content = gameplay.detect(src_info, job.load_model("transcript.json", Transcript),
                              job.load_model("probe.json", ProbeInfo).duration_s,
                              bool(job.load_model("probe.json", ProbeInfo).has_video or src_info.has_video), p)
    job.save_model("content.json", content)
    if content.kind == "gameplay":
        log(f"Gameplay erkannt ({content.why}){': Momente aus Ton und Bewegung' if content.silent else ''}")
        p = gameplay.adjust(p, content)
        settings = dataclasses.replace(settings, pipeline=p)
    stage("signals", signals.VERSION,
          make_cache_key("signals", signals.VERSION, probe=json_key(job.path("probe.json")),
                         audio=file_key(job.path("audio.wav")), transcript=json_key(job.path("transcript.json")),
                         ranker=file_key(ROOT / p["signals"]["ranker_model"])
                         if p["signals"].get("ranker_model") and (ROOT / p["signals"]["ranker_model"]).exists()
                         else None,
                         cfg={k: p["signals"].get(k) for k in ("use_heatmap", "heat_ignore_first_s", "audio_events",
                                                               "event_model", "event_classes", "ranker_model",
                                                               "ranker_ignore_first_s", "reaction", "reaction_peak")},
                         **({"motion": p["signals"].get("motion_fps", 2)} if p["signals"].get("motion") else {}),
                         twitch=p.get("twitch") if ref.kind == "url" and "twitch" in ref.value else None),
          lambda: signals.run(job, p, log))
    if stop_after == "signals":   # e.g. training data: transcript and signals only, no LLM
        log(f"stop after signals ({time.perf_counter() - t_start:.0f} s)")
        return job.dir
    if parts.enabled(p):          # M19: whole video / range in parts, no LLM selection
        stage("parts", parts.VERSION,
              make_cache_key("parts", parts.VERSION, probe=json_key(job.path("probe.json")),
                             source=json_key(job.path("source.json")),
                             cfg={k: p["parts"].get(k) for k in ("start_s", "end_s", "title")}),
              lambda: parts.run(job, p))
    else:
        stage("select", select.VERSION,
              make_cache_key("select", select.VERSION, transcript=json_key(job.path("transcript.json")),
                             llm=prof["llm"], prompt=select.prompt_hash(select.active_prompt(p)),
                             cfg=p["select"], clips=p["clips"],
                             marks={k: p["signals"][k] for k in ("use_heatmap", "hot_share", "warm_share")},
                             heat=json_key(job.path("probe.json")), heat_skip=p["signals"]["heat_ignore_first_s"],
                             source=json_key(job.path("source.json")), mocked=llm_fn is not None,
                             # stories only for select_v5+ prompts (older prompts keep their cache keys)
                             **({"series": {k: p["series"][k] for k in ("max_stories", "story_min_s", "story_max_s")}}
                                if "stories" in select.prompt_text(select.active_prompt(p)) else {})),
              lambda: select.run(job, settings, llm_fn, log))
    cands_file = parts.FILE if parts.enabled(p) else "candidates.json"     # parts: own file, the LLM picks stay
    stage("boundaries", boundaries.VERSION,
          make_cache_key("boundaries", boundaries.VERSION, cands=json_key(job.path(cands_file)),
                         sig=json_key(job.path("signals.json")), sig_cfg=p["signals"],
                         cfg=p["boundaries"], clips=p["clips"], scoring=p.get("scoring"), variants=p["variants"],
                         series=p["series"], **({"parts": p["parts"]} if parts.enabled(p) else {})),
          lambda: boundaries.run(job, p))
    if stop_after == "scores":    # evaluation: clip times and scores are final, titles do not matter
        log(f"stop after boundaries, no titles ({time.perf_counter() - t_start:.0f} s)")
        return job.dir
    stage("titles", titles.VERSION,
          make_cache_key("titles", titles.VERSION, boundaries=boundaries.VERSION,
                         cands=json_key(job.path(cands_file)), sig=json_key(job.path("signals.json")),
                         transcript=json_key(job.path("transcript.json")), source=json_key(job.path("source.json")),
                         sig_cfg=p["signals"], clips=p["clips"], prompt=select.prompt_hash(titles.prompt_name(p)),
                         llm=prof["llm"], lang=p["select"]["reason_language"], mocked=llm_fn is not None),
          lambda: titles.run(job, settings, llm_fn, log))
    titles.apply(job)
    if stop_after == "boundaries" or not job.load_model("probe.json", ProbeInfo).has_video:
        log(f"Auswahl fertig in {time.perf_counter() - t_start:.0f}s (ohne Rendern) -> {job.path('plan.json')}")
        return job.dir

    if any(c.series_id for c in job.load_model("plan.json", Plan).clips):     # story parts: teaser line at the end of each part (M12)
        cc = cliffhanger.cfg(p)
        stage("cliffhanger", cliffhanger.VERSION,
              make_cache_key("cliffhanger", cliffhanger.VERSION, plan=json_key(job.path("plan.json")),
                             transcript=json_key(job.path("transcript.json")), mode=cc["mode"],
                             chars=cc["max_chars"], llm=prof["llm"], mocked=llm_fn is not None,
                             prompt=select.prompt_hash(cc["prompt"]) if cc["mode"] == "llm" else ""),
              lambda: cliffhanger.run(job, settings, llm_fn, log))

    plan = job.load_model("plan.json", Plan)
    qc_on = p.get("qc", {}).get("enabled", True)
    if not qc_on and job.path(quality.FIXES).exists():
        job.path(quality.FIXES).unlink()     # our own file: without quality rounds the boundaries times count
    rev = review.load(job)     # one snapshot for the whole run (the review page may save meanwhile)
    # the person's decisions from the review UI (M10) on top of the plan; rejected clips are not rendered
    planned = [c for c in review.apply(plan.clips, rev) if c.status != "rejected"]
    clips = quality.apply_fixes(planned, quality.load_fixes(job))
    if mode_b:   # download the video around each clip (with a buffer), nothing twice
        stage("fetch_sections", fetch_sections.VERSION,
              make_cache_key("fetch_sections", fetch_sections.VERSION, url=src_info.url, fmt=src_info.format_id,
                             ranges=[(c.start, c.end) for c in clips],
                             cfg={k: mb.get(k) for k in ("pad_s", "max_height", "merge_gap_s", "cover_margin_s",
                                                         "match_before_s", "match_after_s", "match_seconds",
                                                         "min_match", "min_peak_margin")}),
              lambda: fetch_sections.run(job, settings, clips, cookies_from_browser, log))
    tkey = json_key(job.path("transcript.json"))
    all_warnings.extend(brand.missing(p))
    pg = packaging.cfg(p)
    if pg.get("enabled", True) and clips:     # headlines for the hook + highlight words (one LLM call)
        stage("packaging", packaging.VERSION,
              make_cache_key("packaging", packaging.VERSION, clips=[(c.clip_id, c.start, c.end, c.title) for c in clips],
                             cfg=pg, prompt=select.prompt_hash(pg.get("prompt", "package_v1")), llm=prof["llm"],
                             mocked=llm_fn is not None, transcript=tkey),
              lambda: packaging.run(job, settings, clips, llm_fn, log))
    if packaging.translate_to(p) and clips:   # translated captions
        stage("translate", packaging.VERSION,
              make_cache_key("translate", packaging.VERSION, target=packaging.translate_to(p),
                             clips=[(c.start, c.end) for c in clips], llm=prof["llm"], mocked=llm_fn is not None,
                             prompt=select.prompt_hash(pg.get("translate_prompt", "translate_v1")), transcript=tkey),
              lambda: packaging.translate(job, settings, clips, llm_fn, log))
    render_clip = clip_runner(job, settings, rev, stage, log, all_warnings, cookies_from_browser)
    zones = {f: z for f in p["output"]["formats"] if (z := platforms.safe_zone(p, f))}   # M11, for the qc key

    skipped: set[str] = set()
    for clip in clips:
        try:
            render_clip(clip)
        except sources.VideoUnavailable as e:   # mode b: the video for this clip could not be downloaded
            skipped.add(clip.clip_id)
            all_warnings.append(f"{clip.clip_id}: not rendered, {str(e)[:200]}")
            log(f"  [warn]  {clip.clip_id}: not rendered, {e}")

    if qc_on:
        fmt0 = p["output"]["formats"][0]
        tr = job.load_model("transcript.json", Transcript)
        cands = job.load_model("moments.json", Candidates)

        all_words = [w for s in tr.segments for w in s.words]

        def run_qc(clip):
            try:
                return qc.run(job, clip, p, fmt0)
            except Exception as e:   # a broken check must not stop the export of finished clips
                job.save_model(f"clips/{clip.clip_id}/qc_tech.json",
                               QcTech(clip_id=clip.clip_id, fmt=fmt0, start=clip.start, end=clip.end, checks=[]))
                return {"outputs": [f"clips/{clip.clip_id}/qc_tech.json"], "retry": True,
                        "warnings": [f"quality checks failed: {str(e)[:160]}"]}

        def check_clip(clip):
            cid = clip.clip_id
            stage(f"qc:{cid}", qc.VERSION,
                  make_cache_key("qc", qc.VERSION, win={"start": clip.start, "end": clip.end}, fmt=fmt0,
                                 video=file_key(job.path(f"clips/{cid}/clip_{fmt0}.mp4")),
                                 ass=json_key(job.path(f"clips/{cid}/captions_{fmt0}.ass")),
                                 cfg=p["qc"], cap=p.get("captions"), lengths=p["clips"],
                                 **({"safe": platforms.limits(p, fmt0)} if zones else {})),
                  lambda: run_qc(clip))
            return job.load_model(f"clips/{cid}/qc_tech.json", QcTech)

        def crit_key(clip, start, end, failed):
            return make_cache_key("critic_one", critic.VERSION, cfg=p.get("critic"), llm=prof["llm"],
                                  prompt=select.prompt_hash(critic.prompt_name(p)), transcript=tkey,
                                  lang=p["select"]["reason_language"], mocked=llm_fn is not None,
                                  lengths=p["clips"], pads=p["boundaries"], source=json_key(job.path("source.json")),
                                  clip=(clip.clip_id, round(start, 3), round(end, 3), clip.title, clip.part,
                                        clip.parts, sorted(failed)))

        def old_critique(clip, failed):
            """The critique of an earlier run for the same text, times and failed checks (a new look only)."""
            try:
                old = job.load_model(f"clips/{clip.clip_id}/qc.json", ClipQc)
            except Exception:   # noqa: BLE001 - missing or from an older version: ask the critic
                return None
            want = crit_key(clip, clip.start, clip.end, failed)
            for k, r in zip(old.critic_keys, old.rounds):
                if k == want and r.critic.verdict != "skipped":
                    return r.critic
            return None

        def critic_round(n, items):
            reused = {c.clip_id: cr for c, f in items if (cr := old_critique(c, quality.failed_names(f)))}
            items = [(c, f) for c, f in items if c.clip_id not in reused]
            for cid in reused:
                log(f"  [cache] critic {cid} (same text and times)")
            if not items:
                return reused
            name = f"qc/critic_r{n}.json"
            key = make_cache_key("critic", critic.VERSION, cfg=p.get("critic"), llm=prof["llm"],
                                 prompt=select.prompt_hash(critic.prompt_name(p)), transcript=tkey,
                                 lang=p["select"]["reason_language"], mocked=llm_fn is not None,
                                 lengths=p["clips"], pads=p["boundaries"], source=json_key(job.path("source.json")),
                                 clips=[(c.clip_id, c.start, c.end, c.title, c.part, c.parts, quality.failed_names(f))
                                        for c, f in items])

            def fn():
                got, warn = critic.run_round(job, settings, [(c, f, c.start, c.end) for c, f in items], llm_fn, log)
                b = p["boundaries"]
                dur = job.load_model("probe.json", ProbeInfo).duration_s
                now = {c.clip_id: c for c, _ in items}
                for cid, cr in got.items():   # critic times are sentence edges: same small pads as boundaries
                    if cr.start is not None and cr.end is not None and cid in now:
                        s, e = boundaries.padded(cr.start, cr.end, all_words, b["pad_before_s"], b["pad_after_s"], dur)
                        c = now[cid]          # an edge the critic kept stays exactly as it is (no second pad)
                        s = c.start if abs(cr.start - c.start) < 1e-3 else s
                        e = c.end if abs(cr.end - c.end) < 1e-3 else e
                        got[cid] = cr.model_copy(update={"start": s, "end": e})
                job.save_model(name, Critiques(items=got))
                skipped = bool(got) and all(c.verdict == "skipped" for c in got.values())
                return {"outputs": [name], "device": "CPU", "warnings": warn,
                        "retry": skipped and p.get("critic", {}).get("enabled", True)}
            stage(f"critic:r{n}", critic.VERSION, key, fn)
            return {**job.load_model(name, Critiques).items, **reused}

        def score_clip(clip, crit, checks):
            return score.clip_score(clip, crit, quality.candidate_of(cands, clip), checks,
                                    quality.words_in(tr, clip.start, clip.end), p["score"])

        def done_key(clip):
            return make_cache_key("quality", quality.VERSION, versions=(qc.VERSION, critic.VERSION, score.VERSION),
                                  win={"start": clip.start, "end": clip.end}, title=clip.title, fmt=fmt0,
                                  video=file_key(job.path(f"clips/{clip.clip_id}/clip_{fmt0}.mp4")),
                                  qc=p["qc"], critic=p.get("critic"), score=p["score"], clips=p["clips"],
                                  cap=p.get("captions"), llm=prof["llm"], mocked=llm_fn is not None,
                                  prompt=select.prompt_hash(critic.prompt_name(p)), transcript=tkey)

        quality.run_rounds(job, settings, [c for c in planned if c.clip_id not in skipped], render_clip,
                           check_clip, critic_round, score_clip, log, done_key, all_words,
                           job.load_model("probe.json", ProbeInfo).duration_s, crit_key)

    pk = p.get("package", {})
    if pk.get("enabled", True):      # posting kit: post texts per platform + cover per clip and format
        final = export.final_clips(job, qc_on, skipped, rev)
        names = postcopy.targets(p)
        stage("postcopy", postcopy.VERSION,
              make_cache_key("postcopy", postcopy.VERSION, clips=[(c.clip_id, c.start, c.end, c.title) for c in final],
                             names=names, cfg={k: v for k, v in pk.items() if not k.startswith("cover")},
                             prompt=select.prompt_hash(pk.get("prompt", "postcopy_v2")), llm=prof["llm"],
                             mocked=llm_fn is not None, transcript=tkey),
              lambda: postcopy.run(job, settings, final, llm_fn, log))
        lang = job.load_model("transcript.json", Transcript).language
        style = p["output"].get("style", "default")
        for c in final:
            for fmt in export.kit_formats(p, p["output"]["formats"]):
                video = job.path(f"clips/{c.clip_id}/clip_{fmt}.mp4")
                if not video.exists():
                    continue
                stage(f"cover:{c.clip_id}:{fmt}", cover.VERSION,
                      make_cache_key("cover", cover.VERSION, video=file_key(video), title=c.title, style=style,
                                     cfg={k: v for k, v in pk.items() if k.startswith("cover")}),
                      lambda c=c, fmt=fmt: cover.run(job.path(f"clips/{c.clip_id}"), fmt, c.title, style, pk, lang))

    if collection.enabled(p):      # best-of video: LLM picks clips + chapter titles, then one concat render
        cc = collection.cfg(p)
        final = export.final_clips(job, qc_on, skipped, rev)
        stage("collection", collection.VERSION,
              make_cache_key("collection", collection.VERSION,
                             clips=[(c.clip_id, c.start, c.end, c.title, c.score) for c in final],
                             cfg={k: v for k, v in cc.items() if not k.startswith("card")},
                             prompt=select.prompt_hash(cc.get("prompt", "collect_v1")), llm=prof["llm"],
                             mocked=llm_fn is not None, transcript=tkey),
              lambda: collection.choose(job, settings, final, llm_fn, log))
        lang = job.load_model("transcript.json", Transcript).language
        style = p["output"].get("style", "default")
        fmts = p["output"]["formats"] if cc.get("all_formats", False) else p["output"]["formats"][:1]
        for fmt in fmts:
            videos = {c.clip_id: file_key(v) for c in final if (v := job.path(f"clips/{c.clip_id}/clip_{fmt}.mp4")).exists()}
            stage(f"collection_render:{fmt}", collection.VERSION,
                  make_cache_key("collection_render", collection.VERSION, pick=collection.render_key(job),
                                 videos=videos, style=style, brand=brand.key(p), render=p["render"],
                                 cfg={k: v for k, v in cc.items() if k.startswith("card")}),
                  lambda fmt=fmt: collection.render(job, settings, final, fmt, lang))

    # export always reruns (cheap) so results.json reflects all warnings of this run
    job.run_stage("export", export.VERSION, f"run:{time.time()}", lambda: export.run(job, settings.profile_name, all_warnings, p["clips"]["render_min_score"],
                                     p["output"]["formats"], qc_on, skipped, rev, p), log)
    try:
        copied = export.copy_out(job, p, log)          # [storage] copy_to, e.g. Google Drive
    except OSError as e:
        copied = None
        log(f"WARNUNG: Kopie in die Ablage fehlgeschlagen: {e}")
    if copied is not None:     # the clips are safe there: free the disk ([storage] clean_after_copy)
        storage.clean(job, p, settings.data_dir, log, copied)
    log(f"Fertig in {time.perf_counter() - t_start:.0f}s -> {job.path('export')}")
    return job.dir


def clip_runner(job, settings: Settings, rev, stage, log, warnings: list[str], cookies_from_browser=None):
    """render_clip(clip, plate=False): track, burned subs, reframe, captions and render of one clip, all cached.
    The settings of the clip are the run settings plus its editor settings (review.json, M13).
    plate=True: only the editor's clean video of the first format (no captions, no caption files)."""
    p, prof = settings.pipeline, settings.profile
    tkey = json_key(job.path("transcript.json"))
    tr = job.load_model("transcript.json", Transcript)
    tr_words = review.all_words(tr)
    lang = tr.language

    def render_clip(clip, plate: bool = False):
        cid = clip.clip_id
        cp = review.clip_settings(p, clip.edit)        # p itself when the clip has no editor settings
        if cp is not p and cp["output"]["style"] != p["output"]["style"] and cp["output"]["style"] not in review.styles():
            warnings.append(f"{cid}: style '{cp['output']['style']}' no longer exists, using '{p['output']['style']}'")
            cp["output"]["style"] = p["output"]["style"]
        style = captions.style_for(cp)
        fonts_dir = captions.ensure_job_fonts(job, cp["output"]["style"])
        caption_y = style.get("position_y", 0.68)
        script_fonts = sorted(style["script_fonts"].items())
        over = cp["output"].get("style_overrides") or {}
        # platform safe zones per format (M11); without platforms the keys stay as before
        zones = {f: z for f in cp["output"]["formats"] if (z := platforms.safe_zone(cp, f))}
        log(f" clip {cid}: {clip.start:.1f}-{clip.end:.1f}s ({clip.end - clip.start:.0f}s) score {clip.score} - {clip.title}")
        win = {"start": clip.start, "end": clip.end}
        warnings.extend(fetch_sections.ensure(job, settings, clip, cookies_from_browser, log))  # mode b: load more
        vkey = sources.video_key(job, clip.start, clip.end)     # mode a: the whole file, as before
        stage(f"track:{cid}", track.VERSION,
              make_cache_key("track", track.VERSION, video=vkey, win=win, faces=prof["faces"], cfg=cp["faces"]),
              lambda: track.run(job, clip, settings))
        bs_cfg = {k: v for k, v in cp["burned_subs"].items() if k not in ("action", "blur")}
        stage(f"subs:{cid}", subs.VERSION,
              make_cache_key("subs", subs.VERSION, video=vkey, win=win, transcript=tkey, cfg=bs_cfg),
              lambda: subs.run(job, clip, cp))
        stage(f"speakers:{cid}", speakers.VERSION,          # M18: who talks when (only with 2+ people)
              make_cache_key("speakers", speakers.VERSION, video=vkey, win=win, cfg=cp.get("speakers", {}),
                             tracks=json_key(job.path(f"clips/{cid}/tracks.json")),
                             models=(speakers.available(cp), asd.available(cp))),
              lambda: speakers.run(job, clip, cp))
        stage(f"reframe:{cid}", reframe.VERSION,
              make_cache_key("reframe", reframe.VERSION, tracks=json_key(job.path(f"clips/{cid}/tracks.json")),
                             speakers=json_key(job.path(f"clips/{cid}/speakers.json")),
                             subs=json_key(job.path(f"clips/{cid}/burned_subs.json")),
                             action=cp["burned_subs"]["action"], out=cp["output"], layout=cp["layout"],
                             sizes={f: cp["format_sizes"][f] for f in cp["output"]["formats"]},
                             caption_y=caption_y, peak=clip.peak),
              lambda: reframe.run(job, clip, cp, caption_y))
        formats = cp["output"]["formats"]
        if plate:      # the editor draws the captions itself (libass in the browser): no caption stage
            fmt = formats[0]
            stage(f"plate:{cid}", render.VERSION,
                  make_cache_key("plate", render.VERSION, video=vkey, win=win, fmt=fmt,
                                 reframe=json_key(job.path(f"clips/{cid}/reframe.json")),
                                 subs=json_key(job.path(f"clips/{cid}/burned_subs.json")),
                                 blur=cp["burned_subs"]["blur"], layout=cp["layout"],
                                 prof=prof["render"], cfg=cp["render"], enc=settings.devices["render"]),
                  lambda: render.run(job, clip, settings, fonts_dir, fmt, plate=True, pipeline=cp))
            return
        edits = review.edits_in(rev, clip.start, clip.end, tr_words)
        stage(f"captions:{cid}", captions.VERSION,
              make_cache_key("captions", captions.VERSION, transcript=tkey, win=win, style=_style_key(cp["output"]["style"]),
                             reframe=json_key(job.path(f"clips/{cid}/reframe.json")),
                             fonts=fonts_dir is not None, script_fonts=script_fonts,
                             label=captions.part_label(cp, lang, clip), burn=cp["output"].get("captions", True),
                             hook=captions.hook_text(cp, clip), title=clip.title, cap_cfg=cp.get("captions"),
                             **({"depth": {"mode": matte.mode(cp), "th": matte.cfg(cp).get("title_hook")}}
                                if matte.mode(cp) in ("title", "both") else {}),
                             **({"pack": pk.model_dump()} if (pk := packaging.pack_for(job, clip))
                                and packaging.cfg(cp).get("enabled", True) else {}),
                             **({"tl": packaging.translate_to(cp),
                                 "tl_key": json_key(job.path(packaging.TRANSLATIONS))}
                                if packaging.translate_to(cp) and job.path(packaging.TRANSLATIONS).exists() else {}),
                             tracks=json_key(job.path(f"clips/{cid}/tracks.json")),
                             **({"words": edits} if edits else {}),
                             **({"over": over} if over else {}),                      # editor style settings
                             **({"cliff": card, "cliff_s": cliffhanger.cfg(cp)["duration_s"]}
                                if (card := cliffhanger.card(job, cp, clip, lang, rev)) else {}),   # M12 end card
                             **({"safe": zones, "safe_v": 2} if zones else {})),   # safe_v: zone layout code
              lambda: captions.run(job, clip, cp, rev))
        cut_list = tightcut.cuts(tr_words, clip.start, clip.end, tightcut.cfg(cp))   # pauses to drop
        tightcut.save(job.path(f"clips/{cid}"), cut_list)
        dmode = matte.mode(cp)
        dcfg = {k: v for k, v in matte.cfg(cp).items() if k not in ("mode", "title_hook")}
        for fmt in formats:
            if dmode != "off":       # depth look: person cut-out of the framed picture
                stage(f"matte:{cid}:{fmt}", matte.VERSION,
                      make_cache_key("matte", matte.VERSION, video=vkey, win=win, fmt=fmt,
                                     reframe=json_key(job.path(f"clips/{cid}/reframe.json")),
                                     subs=json_key(job.path(f"clips/{cid}/burned_subs.json")),
                                     blur=cp["burned_subs"]["blur"], layout=cp["layout"],
                                     model=file_key(matte.model_file(cp)) if matte.available(cp) else None,
                                     cfg={k: v for k, v in dcfg.items() if not k.startswith("blur")}),
                      lambda fmt=fmt: matte.run(job, clip, settings, fmt, cp))
            dk = {}
            if dmode != "off" and (mf := job.path(f"clips/{cid}/matte_{fmt}.mkv")).exists():
                back = job.path(f"clips/{cid}/{matte.back_ass(fmt)}")
                dk = {"depth": {"mode": dmode, "cfg": dcfg, "matte": file_key(mf),
                                "back": json_key(back) if back.exists() else None}}
            stage(f"render:{cid}:{fmt}", render.VERSION,
                  make_cache_key("render", render.VERSION, video=vkey, win=win, fmt=fmt,
                                 reframe=json_key(job.path(f"clips/{cid}/reframe.json")),
                                 ass=json_key(job.path(f"clips/{cid}/captions_{fmt}.ass")),
                                 subs=json_key(job.path(f"clips/{cid}/burned_subs.json")),
                                 blur=cp["burned_subs"]["blur"], layout=cp["layout"],
                                 prof=prof["render"], cfg=cp["render"], enc=settings.devices["render"],
                                 **({"cuts": cut_list} if cut_list else {}),
                                 **({"brand": bk} if (bk := brand.key(cp)) else {}), **dk),
                  lambda fmt=fmt: render.run(job, clip, settings, fonts_dir, fmt, pipeline=cp))

    return render_clip


def clip_of(job, clip_id: str, rev=None):
    """The clip as the next run renders it (plan + review decisions + quality fixes); None if unknown.
    A rejected clip is returned too (the editor may still change it)."""
    plan = job.load_model("plan.json", Plan)
    rev = rev if rev is not None else review.load(job)
    planned = review.apply(plan.clips, rev)
    qc_on = job.path(quality.FIXES).exists()
    clips = quality.apply_fixes(planned, quality.load_fixes(job)) if qc_on else planned
    return next((c for c in clips if c.clip_id == clip_id), None)


def plate(job_dir: Path, clip_id: str, settings: Settings, log=print) -> Path:
    """The editor's clean preview video of one clip (M13): plate_<fmt>.mp4 in the clip folder."""
    job = Job(Path(job_dir))
    rev = review.load(job)
    clip = clip_of(job, clip_id, rev)
    if clip is None:
        raise ValueError(f"unknown clip {clip_id}")
    warnings: list[str] = []
    storage.ensure_source(job, settings.data_dir / "downloads", None,
                          settings.pipeline.get("mode_b", {}).get("max_height", 1080), log)
    runner = clip_runner(job, settings, rev, lambda n, v, k, fn: job.run_stage(n, v, k, fn, log), log, warnings)
    runner(clip, plate=True)
    fmt = review.clip_settings(settings.pipeline, clip.edit)["output"]["formats"][0]
    return job.path(f"clips/{clip_id}/plate_{fmt}.mp4")
