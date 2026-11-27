"""Export: copy finished clips with readable names and write results.json."""

from __future__ import annotations

import re
import shutil
import unicodedata

from ..models import ClipResult, Plan, Reframe, Results, SourceInfo, Transcript

VERSION = "1"


def slug(text: str, max_len: int = 40) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    return (t[:max_len].rstrip("-")) or "clip"


def run(job, profile_name: str, warnings: list[str]) -> dict:
    plan = job.load_model("plan.json", Plan)
    src = job.load_model("source.json", SourceInfo)
    tr = job.load_model("transcript.json", Transcript)
    out_dir = job.path("export")
    out_dir.mkdir(exist_ok=True)
    results, outputs = [], ["results.json"]
    ranked = sorted(plan.clips, key=lambda c: c.score, reverse=True)
    for rank, c in enumerate(ranked, 1):
        folder = job.path(f"clips/{c.clip_id}")
        base = f"{rank:02d}_{slug(c.title)}"
        shutil.copy2(folder / "clip.mp4", out_dir / f"{base}.mp4")
        shutil.copy2(folder / "captions.srt", out_dir / f"{base}.srt")
        fp = job.load_model(f"clips/{c.clip_id}/reframe.json", Reframe).formats["9x16"]
        results.append(ClipResult(clip_id=c.clip_id, title=c.title, reason=c.reason, score=c.score,
                                  start=c.start, end=c.end, duration_s=round(c.end - c.start, 2),
                                  video=f"export/{base}.mp4", srt=f"export/{base}.srt", layout=fp.layout,
                                  burned_subs=fp.burned_subs_action))
        outputs += [f"export/{base}.mp4", f"export/{base}.srt"]
    job.save_model("results.json", Results(job_id=job.manifest.job_id, source=src.original, language=tr.language,
                                           profile=profile_name, clips=results, warnings=warnings))
    return {"outputs": outputs}
