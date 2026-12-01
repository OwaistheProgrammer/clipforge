"""Technical quality checks (M8) of one finished clip: length, cut words, silence, loudness, black picture,
face in the crop, captions inside the safe zone.

Input times (plan, transcript, tracks) are source time; the rendered mp4 and the ASS are clip-relative
(0 = clip start). Suggested fixes (fix_s) are always source time.
"""

from __future__ import annotations

import re
from pathlib import Path

from .. import tools
from ..models import FormatPlan, PlannedClip, ProbeInfo, QcCheck, QcTech, Reframe, Tracks, Transcript, Word
from .reframe import crop_xy

VERSION = "2"

SILENT_LUFS = -69.9      # ebur128 reports -70 LUFS for digital silence
SPEECH_KEEP_S = 0.15     # keep this much room before / after speech when trimming silence
EDGE_EPS_S = 0.05        # a silence this close to the clip edge counts as leading / trailing


# --- media analysis ------------------------------------------------------------------------------------------

_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_SIL_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SIL_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")
_BLACK = re.compile(r"black_start:\s*(-?\d+(?:\.\d+)?)\s+black_end:\s*(-?\d+(?:\.\d+)?)")
_LUFS = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?|-?inf)\s*LUFS", re.M)
_PEAK = re.compile(r"^\s*Peak:\s*(-?\d+(?:\.\d+)?|-?inf)\s*dBFS", re.M)


def _num(s: str) -> float | None:
    return None if "inf" in s else float(s)


def parse_media_log(text: str, duration: float | None = None) -> dict:
    """Read blackdetect / silencedetect / ebur128 output from FFmpeg's stderr.
    duration None: taken from the input's "Duration:" line. lufs None = no sound (silent clip)."""
    if duration is None:
        m = _DURATION.search(text)
        duration = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    silences: list[tuple[float, float]] = []
    open_at: float | None = None
    for line in text.splitlines():
        if (m := _SIL_START.search(line)):
            open_at = max(0.0, float(m[1]))
        elif (m := _SIL_END.search(line)) and open_at is not None:
            silences.append((round(open_at, 3), round(min(float(m[1]), duration), 3)))
            open_at = None
    if open_at is not None and duration > open_at:   # still silent at the end
        silences.append((round(open_at, 3), round(duration, 3)))
    blacks = [(round(float(a), 3), round(min(float(b), duration), 3)) for a, b in _BLACK.findall(text)]
    summary = text[text.rfind("Summary:"):] if "Summary:" in text else ""
    lufs = peak = None
    if (m := _LUFS.search(summary)):
        lufs = _num(m[1])
        if lufs is not None and lufs <= SILENT_LUFS:
            lufs = None
    if (m := _PEAK.search(summary)):
        peak = _num(m[1])
    return {"duration": round(duration, 3), "lufs": lufs, "true_peak": peak, "silences": silences, "blacks": blacks}


def analyze_media(path: Path, silence_db: float = -45, black_pix_th: float = 0.10) -> dict:
    """One FFmpeg pass over a rendered clip: loudness, true peak, silences and black parts (clip-relative)."""
    proc = tools.run([tools._exe("ffmpeg"), "-hide_banner", "-nostats", "-loglevel", "info", "-i", str(path),
                      "-vf", f"blackdetect=d=0.1:pix_th={black_pix_th}",
                      "-af", f"silencedetect=n={silence_db}dB:d=0.3,ebur128=peak=true:framelog=verbose",
                      "-f", "null", "-"])
    return parse_media_log(proc.stderr.decode("utf-8", errors="replace"))


# --- checks (pure) -------------------------------------------------------------------------------------------

def check_length(start: float, end: float, min_s: float, max_s: float) -> QcCheck:
    n = round(end - start, 2)
    ok = min_s <= n <= max_s
    return QcCheck(name="length", passed=ok, value=n, limit=f"{min_s:g}-{max_s:g} s",
                   detail="" if ok else f"clip is {n:g} s long")


def _all_words(words) -> list[Word]:
    """Accept a Transcript, a list of segments or a flat list of words."""
    if isinstance(words, Transcript):
        return [w for s in words.segments for w in s.words]
    out = []
    for x in words:
        if hasattr(x, "words"):
            out.extend(x.words)
        else:
            out.append(x)
    return out


def check_word_cuts(words, start: float, end: float, tol: float) -> list[QcCheck]:
    """start_mid_word / end_mid_word: a word sticks out over the boundary by more than tol on both sides.
    Fix: start moves back to that word's start, end moves on to that word's end."""
    ws = _all_words(words)
    out = []
    for name, t, fix in (("start_mid_word", start, "extend_start"), ("end_mid_word", end, "extend_end")):
        hit = next((w for w in ws if w.start < t - tol and w.end > t + tol), None)
        if hit is None:
            out.append(QcCheck(name=name, passed=True, limit=f"<= {tol:g} s"))
            continue
        cut = round(min(t - hit.start, hit.end - t), 3)
        out.append(QcCheck(name=name, passed=False, value=cut, limit=f"<= {tol:g} s",
                           detail=f"cuts the word '{hit.w}' ({hit.start:.2f}-{hit.end:.2f})", fix=fix,
                           fix_s=round(hit.start if name == "start_mid_word" else hit.end, 3)))
    return out


def check_silence(silences: list[tuple[float, float]], duration: float, max_silence_s: float,
                  edge_silence_s: float, clip_start: float) -> QcCheck:
    """silence: no inner silence longer than max_silence_s, no silence at the start/end longer than
    edge_silence_s. Leading/trailing silence gets a trim fix in source time (keeping a little room)."""
    limit = f"inner <= {max_silence_s:g} s, edges <= {edge_silence_s:g} s"
    if any(a <= EDGE_EPS_S and b >= duration - EDGE_EPS_S for a, b in silences):
        return QcCheck(name="silence", passed=False, value=round(duration, 2), limit=limit, detail="silent clip")
    problems, fixes, longest = [], [], 0.0
    for a, b in silences:
        n = b - a
        if a <= EDGE_EPS_S and n > edge_silence_s:
            problems.append(f"{n:.1f} s silence at the start")
            fixes.append((n, "trim_start", clip_start + b - SPEECH_KEEP_S))
        elif b >= duration - EDGE_EPS_S and n > edge_silence_s:
            problems.append(f"{n:.1f} s silence at the end")
            fixes.append((n, "trim_end", clip_start + a + SPEECH_KEEP_S))
        elif EDGE_EPS_S < a and b < duration - EDGE_EPS_S and n > max_silence_s:
            problems.append(f"{n:.1f} s silence at {a:.1f} s")
        else:
            continue
        longest = max(longest, n)
    if not problems:
        top = max((b - a for a, b in silences), default=0.0)
        return QcCheck(name="silence", passed=True, value=round(top, 2), limit=limit)
    fix = max(fixes) if fixes else None    # one fix per round: the longest edge silence
    return QcCheck(name="silence", passed=False, value=round(longest, 2), limit=limit, detail="; ".join(problems),
                   fix=fix[1] if fix else None, fix_s=round(fix[2], 3) if fix else None)


def check_loudness(lufs: float | None, target: float, tol: float) -> QcCheck:
    limit = f"{target:g} +-{tol:g} LUFS"
    if lufs is None:
        return QcCheck(name="loudness", passed=False, limit=limit, detail="no sound")
    ok = abs(lufs - target) <= tol
    return QcCheck(name="loudness", passed=ok, value=round(lufs, 1), limit=limit,
                   detail="" if ok else ("too quiet" if lufs < target else "too loud"))


def check_true_peak(peak: float | None, max_db: float) -> QcCheck:
    limit = f"<= {max_db:g} dBTP"
    if peak is None:            # silent clip: the loudness check already reports it
        return QcCheck(name="true_peak", passed=True, limit=limit)
    ok = peak <= max_db
    return QcCheck(name="true_peak", passed=ok, value=round(peak, 1), limit=limit, detail="" if ok else "peaks too loud")


def check_black(blacks: list[tuple[float, float]], max_black_s: float) -> QcCheck:
    total = round(sum(b - a for a, b in blacks), 2)
    ok = total <= max_black_s
    return QcCheck(name="black_frames", passed=ok, value=total, limit=f"<= {max_black_s:g} s",
                   detail="" if ok else ", ".join(f"{a:.1f}-{b:.1f} s" for a, b in blacks))


def crop_x_at(fp: FormatPlan, src_w: int, src_h: int, tc: float) -> float:
    """Left edge of the crop at clip time tc, piecewise linear like the render expression."""
    xs = [(k.t, crop_xy(fp, src_w, src_h, k)[0]) for k in fp.keyframes]
    if tc <= xs[0][0]:
        return xs[0][1]
    for (t0, x0), (t1, x1) in zip(xs, xs[1:]):
        if tc < t1:
            return x0 + (x1 - x0) * (tc - t0) / (t1 - t0) if t1 > t0 else x1
    return xs[-1][1]


def check_face_in_frame(tracks: Tracks | None, fp: FormatPlan, src_w: int, src_h: int, clip_start: float,
                        min_share: float, clip_end: float | None = None) -> QcCheck:
    """face_in_frame (crop layouts only): share of samples with the main face whose face centre is inside
    the shown crop. Main face = dominant track, else the biggest face of each sample."""
    limit = f">= {min_share:g}"
    if fp.layout not in ("face_center", "center") or fp.panels or not fp.keyframes:
        return QcCheck(name="face_in_frame", passed=True, limit=limit, detail="not a crop layout")
    y0 = crop_xy(fp, src_w, src_h, fp.keyframes[0])[1]
    seen = inside = 0
    for s in (tracks.samples if tracks else []):
        if s.t < clip_start - 1e-3 or (clip_end is not None and s.t > clip_end + 1e-3):
            continue
        if tracks.dominant_track_id is not None:
            faces = [f for f in s.faces if f.track_id == tracks.dominant_track_id]
        else:
            faces = s.faces
        if not faces:
            continue
        f = max(faces, key=lambda f: f.w * f.h)
        seen += 1
        cx, cy = (f.x + f.w / 2) * src_w, (f.y + f.h / 2) * src_h
        x0 = crop_x_at(fp, src_w, src_h, s.t - clip_start)
        if x0 <= cx <= x0 + fp.crop_w and y0 <= cy <= y0 + fp.crop_h:
            inside += 1
    if not seen:
        return QcCheck(name="face_in_frame", passed=True, limit=limit, detail="no faces")
    share = round(inside / seen, 3)
    ok = share >= min_share
    return QcCheck(name="face_in_frame", passed=ok, value=share, limit=limit,
                   detail="" if ok else f"main face outside the picture in {seen - inside} of {seen} samples")


def _ass_rows(text: str, section: str) -> list[dict]:
    """Rows of an ASS section as dicts keyed by its Format line (the last field keeps commas)."""
    rows, fields, inside = [], None, False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            inside = s.lower() == section.lower()
            continue
        if not inside or ":" not in s:
            continue
        kind, rest = s.split(":", 1)
        if kind == "Format":
            fields = [x.strip() for x in rest.split(",")]
        elif fields:
            vals = [x.strip() for x in rest.split(",", len(fields) - 1)]
            rows.append({"_kind": kind, **dict(zip(fields, vals))})
    return rows


def check_caption_safe_zone(ass_text: str, out_h: int, safe_top: float, safe_bottom: float,
                            line_height: float = 1.3, slack: float = 0.01) -> QcCheck:
    """captions_safe_zone: share of caption lines (Dialogue layer 0) whose box (font size * line_height,
    placed by alignment and MarginV) leaves the safe zone safe_top..safe_bottom (0-1 of out_h)."""
    limit = f"{safe_top:g}-{safe_bottom:g} of the height"
    styles = {r["Name"]: r for r in _ass_rows(ass_text, "[V4+ Styles]") if r["_kind"] == "Style"}
    lines = [r for r in _ass_rows(ass_text, "[Events]") if r["_kind"] == "Dialogue" and r.get("Layer") == "0"]
    if not lines:
        return QcCheck(name="captions_safe_zone", passed=True, limit=limit, detail="no captions")
    lo, hi = (safe_top - slack) * out_h, (safe_bottom + slack) * out_h
    outside = 0
    for ln in lines:
        st = styles.get(ln.get("Style", "Default")) or styles.get("Default") or {}
        fs = float(st.get("Fontsize", 0) or 0)
        align = int(st.get("Alignment", 2) or 2)
        mv = int(float(ln.get("MarginV", 0) or 0)) or int(float(st.get("MarginV", 0) or 0))
        if align <= 3:      # bottom anchored (as margin_for_center): centre half a font size above the margin
            centre = out_h - mv - fs / 2
        elif align >= 7:    # top anchored
            centre = mv + fs / 2
        else:
            centre = out_h / 2
        half = fs * line_height / 2
        if centre - half < lo or centre + half > hi:
            outside += 1
    share = round(outside / len(lines), 3)
    return QcCheck(name="captions_safe_zone", passed=outside == 0, value=share, limit=limit,
                   detail=f"{outside} of {len(lines)} caption events outside" if outside else "")


# --- stage ---------------------------------------------------------------------------------------------------

def run(job, clip: PlannedClip, pipeline: dict, fmt: str) -> dict:
    cfg, cc, cl = pipeline.get("qc", {}), pipeline.get("captions", {}), pipeline["clips"]
    base = f"clips/{clip.clip_id}"
    video = job.path(f"{base}/clip_{fmt}.mp4")
    if not video.exists():
        raise FileNotFoundError(f"rendered clip missing: {video}")
    media = analyze_media(video, cfg.get("silence_db", -45), cfg.get("black_pix_th", 0.10))
    tr = job.load_model("transcript.json", Transcript)
    probe = job.load_model("probe.json", ProbeInfo)
    fp = job.load_model(f"{base}/reframe.json", Reframe).formats[fmt]
    tracks = job.load_model(f"{base}/tracks.json", Tracks) if job.path(f"{base}/tracks.json").exists() else None
    ass_path = job.path(f"{base}/captions_{fmt}.ass")

    checks = [check_length(clip.start, clip.end, cl["min_s"], cl["max_s"])]
    checks += check_word_cuts(tr, clip.start, clip.end, cfg.get("mid_word_tolerance_s", 0.08))
    checks.append(check_silence(media["silences"], media["duration"] or clip.end - clip.start,
                                cfg.get("max_silence_s", 2.5), cfg.get("edge_silence_s", 1.0), clip.start))
    checks.append(check_loudness(media["lufs"], cfg.get("target_lufs", -14.0), cfg.get("lufs_tolerance", 2.0)))
    checks.append(check_true_peak(media["true_peak"], cfg.get("max_true_peak", -1.0)))
    checks.append(check_black(media["blacks"], cfg.get("max_black_s", 0.5)))
    checks.append(check_face_in_frame(tracks, fp, probe.width, probe.height, clip.start,
                                      cfg.get("min_face_share", 0.6), clip.end))
    if ass_path.exists() and fp.add_captions:
        from ..platforms import limits

        safe_top, safe_bottom = limits(pipeline, fmt)     # platform safe zone when platforms are chosen
        checks.append(check_caption_safe_zone(ass_path.read_text(encoding="utf-8"), fp.out_h, safe_top, safe_bottom,
                                              cc.get("line_height", 1.3)))
    else:
        checks.append(QcCheck(name="captions_safe_zone", passed=True, detail="no captions"))
    job.save_model(f"{base}/qc_tech.json",
                   QcTech(clip_id=clip.clip_id, fmt=fmt, start=clip.start, end=clip.end, checks=checks))
    failed = [c.name for c in checks if not c.passed]
    return {"outputs": [f"{base}/qc_tech.json"], "warnings": [],
            "notes": [f"{fmt}: failed {', '.join(failed)}"] if failed else []}
