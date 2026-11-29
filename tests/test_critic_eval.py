"""Pure helpers of the critic measurement (eval/critic_eval.py), no LLM."""

import json
import sys

from clipforge.config import ROOT, load_settings
from clipforge.evaluation import Heat
from clipforge.models import Critique, PlannedClip, ProbeInfo, SourceInfo, Transcript, Segment, Word

sys.path.insert(0, str(ROOT / "eval"))
import critic_eval  # noqa: E402

# heat: 0-100 s low, 100-140 s hot, 140-300 s low (10 s points)
HEAT = [Heat(t, t + 10, 1.0 if 100 <= t < 140 else 0.1) for t in range(0, 300, 10)]


def test_fixed_span_only_for_fix_and_pads_only_changed_edges():
    words = [Word(w="a", start=50.0, end=51.0), Word(w="b", start=95.0, end=96.0)]
    assert critic_eval.fixed_span(10, 40, Critique(verdict="ok"), words, 0.2, 0.3, 300) == (10, 40)
    assert critic_eval.fixed_span(10, 40, Critique(verdict="reject"), words, 0.2, 0.3, 300) == (10, 40)
    # start kept exactly (no second pad), end moved: padded up to the next word
    cr = Critique(verdict="fix", start=10.0, end=60.0)
    assert critic_eval.fixed_span(10, 40, cr, words, 0.2, 0.3, 300) == (10, 60.3)
    cr = Critique(verdict="fix", start=20.0, end=94.9)
    assert critic_eval.fixed_span(10, 40, cr, words, 0.2, 0.3, 300) == (19.8, 95.0)   # next word at 95


def test_compare_better_after_moving_into_the_hot_part():
    before = [(50.0, 90.0), (100.0, 140.0)]
    after = [(95.0, 135.0), (100.0, 140.0)]
    r = critic_eval.compare(before, after, ["fix", "ok"], HEAT, 0.10, 40)
    assert r["scored"] and r["fixed"] == 1
    assert r["norm_after"] > r["norm_before"]
    assert r["fixed_norm_after"] > r["fixed_norm_before"]
    assert r["clip_norms"][1] == [1.0, 1.0]
    assert r["verdicts"] == {"ok": 1, "fix": 1, "reject": 0, "skipped": 0}


def test_compare_without_reject_drops_rejected_clip():
    r = critic_eval.compare([(0.0, 40.0), (100.0, 140.0)], [(0.0, 40.0), (100.0, 140.0)], ["reject", "ok"],
                            HEAT, 0.10, 40)
    assert r["norm_after"] == r["norm_before"] and r["fixed"] == 0
    assert r["norm_after_no_reject"] == 1.0


def test_compare_without_heat_is_not_scored():
    assert critic_eval.compare([(0.0, 40.0)], [(0.0, 40.0)], ["ok"], [], 0.1, 40)["scored"] is False


def test_length_changes_and_summary():
    assert critic_eval.length_changes([(0, 40), (50, 80)], [(0, 30), (50, 80)]) == [-10]
    before, after = [(50.0, 90.0), (0.0, 40.0)], [(95.0, 135.0), (0.0, 40.0)]
    row = {"id": "a", "before": before, "after": after, "length_change_s": [0.0], "llm_s": 12.0, "fix_asked": 2,
           **critic_eval.compare(before, after, ["fix", "reject"], HEAT, 0.10, 40)}
    s = critic_eval.summarize([row, {"id": "b", "error": "x"}])
    assert s["videos"] == 2 and s["scored"] == 1 and s["failed"] == 1
    assert s["fix_asked"] == 2 and s["fix_valid"] == 1 and s["fixed_clips_scored"] == 1
    assert s["fixed_better"] == 1 and s["fixed_worse"] == 0
    assert s["diff_norm"] > 0 and s["llm_s_mean"] == 12.0


class FakeJob:
    def __init__(self, tmp):
        self.dir = tmp

    def path(self, name):
        return self.dir / name

    def save_model(self, name, m):
        self.path(name).write_text(m.model_dump_json(), encoding="utf-8")

    def load_model(self, name, cls):
        return cls.model_validate_json(self.path(name).read_text(encoding="utf-8"))


class FakeSettings:
    def __init__(self):
        self.pipeline = load_settings("fast").pipeline
        self.pipeline["critic"]["enabled"] = True
        self.profile = {"llm": {"model": "x"}}
        self.ollama_url = "http://127.0.0.1:1"   # nothing listens: never a real LLM


def test_replayed_answer_is_scored_like_the_pipeline(tmp_path):
    """Sentence i runs 10*i .. 10*i+9 s. Clip = sentences 5..8, critic moves it to 10..13 (100-139 s)."""
    segs = [Segment(id=i, start=i * 10.0, end=i * 10.0 + 9, text=f"s{i}.",
                    words=[Word(w=f"s{i}.", start=i * 10.0, end=i * 10.0 + 9)]) for i in range(30)]
    job = FakeJob(tmp_path)
    job.save_model("transcript.json", Transcript(language="en", model="t", engine="t", device="CPU", segments=segs))
    job.save_model("source.json", SourceInfo(path="x.mp4", original="x.mp4", title="Vid"))
    job.save_model("probe.json", ProbeInfo(duration_s=300.0, width=1920, height=1080, fps=30.0, has_audio=True))
    settings = FakeSettings()
    settings.pipeline["critic"]["context_segments"] = 6
    clip = PlannedClip(clip_id="c01", candidate_id="m1", start=50.0, end=89.0, title="T", reason="r", score=80)
    raw = json.dumps({"clips": [{"id": 1, "verdict": "fix", "start_seg": 10, "end_seg": 13, "issues": ["late"],
                                 "hook": 5, "emotion": 5, "standalone": 5, "payoff": 5, "trend": 5}]})
    got, warn, saved_raw, _ = critic_eval.run_video(job, settings, [clip], lambda _p: raw)
    assert warn == [] and saved_raw == raw and got["c01"].verdict == "fix"
    row = critic_eval.score_video({"id": "v"}, job, settings, [clip], got, HEAT,
                                  {"top_share": 0.10, "oracle_window_s": 40})
    s, e = row["after"][0]
    assert 99.0 <= s <= 100.0 and 139.0 <= e <= 140.0      # sentence edges plus the small pads
    assert row["norm_after"] > row["norm_before"] and row["hit_after"] == 1.0
    assert critic_eval.fix_asked(raw, 1) == 1 and critic_eval.fix_asked("junk", 1) == 0
