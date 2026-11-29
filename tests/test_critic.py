"""M8: strict LLM critic (mock LLM only) and sub-scores."""

import json

from clipforge.config import load_settings
from clipforge.models import (Candidate, Critique, LlmCritique, PlannedClip, QcCheck, Segment, SourceInfo,
                              Transcript, Word)
from clipforge.stages import critic, score


def make_tr(n: int = 20) -> Transcript:
    """Sentence i runs from 5*i to 5*i + 4.5 s."""
    segs = [Segment(id=i, start=i * 5.0, end=i * 5.0 + 4.5, text=f"sentence {i}.",
                    words=[Word(w="sentence", start=i * 5.0, end=i * 5.0 + 2),
                           Word(w=f"{i}.", start=i * 5.0 + 2, end=i * 5.0 + 4.5)]) for i in range(n)]
    return Transcript(language="en", model="t", engine="t", device="CPU", segments=segs)


def clip(cid="c01", start=40.0, end=74.5) -> PlannedClip:   # sentences 8..14
    return PlannedClip(clip_id=cid, candidate_id="cand_01", start=start, end=end, title="Big moment",
                       reason="r", score=80)


def answer(**kw) -> dict:
    a = {"id": 1, "verdict": "ok", "issues": [], "hook": 7, "emotion": 6, "standalone": 8, "payoff": 7, "trend": 5}
    a.update(kw)
    return a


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
    def __init__(self, enabled=True):
        self.pipeline = load_settings("fast").pipeline
        self.pipeline["critic"]["enabled"] = enabled
        self.profile = {"llm": {"model": "x"}}
        self.ollama_url = "http://127.0.0.1:1"   # nothing listens: never a real LLM


def make_job(tmp_path) -> FakeJob:
    job = FakeJob(tmp_path)
    job.save_model("transcript.json", make_tr())
    job.save_model("source.json", SourceInfo(path="x.mp4", original="x.mp4", title="Vid"))
    return job


# --- prompt and parsing -------------------------------------------------------

def test_prompt_marks_inside_and_context_and_lists_failed_checks():
    p = load_settings("fast").pipeline
    p["critic"]["context_segments"] = 2
    failed = [QcCheck(name="loudness", passed=False, value=-20.0, detail="-20.0 LUFS"),
              QcCheck(name="silence", passed=True)]
    text = critic.build_prompt(critic.prompt_text("critic_v1"), [(clip(), failed, 40.0, 74.5)], make_tr(), "Vid", p)
    assert "Video title: Vid" in text
    assert 'Clip 1: "Big moment", 34s' in text
    assert "> [8] (4s) sentence 8." in text and "> [14] (4s) sentence 14." in text
    assert "  [6] (4s) sentence 6." in text and "  [16] (4s) sentence 16." in text
    assert "[5]" not in text and "[17]" not in text
    assert "loudness off target (-20.0 LUFS)" in text and "silence" not in text.split("Clips:")[1]
    assert f"between {p['clips']['min_s']} and {p['clips']['max_s']} seconds" in text


def test_parse_strips_fences_and_drops_unknown_ids():
    raw = "```json\n" + json.dumps({"clips": [answer(), answer(id=7)]}) + "\n```"
    got = critic.parse_critiques(raw, 1)
    assert list(got) == [1] and got[1].verdict == "ok"


def test_parse_bad_json_raises():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        critic.parse_critiques("not json", 1)
    with pytest.raises(ValidationError):
        critic.parse_critiques(json.dumps({"clips": [answer(verdict="great")]}), 1)


# --- to_critique ------------------------------------------------------------

def window():
    return critic.clip_window(make_tr().segments, 40.0, 74.5, 6)[0]   # sentences 2..19


def test_valid_fix_gets_sentence_times():
    c = critic.to_critique(LlmCritique(**answer(verdict="fix", start_seg=6, end_seg=12, issues=["no setup"])),
                           40.0, 74.5, window(), 20, 60)
    assert c.verdict == "fix" and (c.start, c.end) == (30.0, 64.5)
    assert c.issues == ["no setup"] and c.parts["hook"] == 7


def test_fix_only_end_keeps_start():
    c = critic.to_critique(LlmCritique(**answer(verdict="fix", end_seg=12)), 40.0, 74.5, window(), 20, 60)
    assert c.verdict == "fix" and (c.start, c.end) == (40.0, 64.5)


def test_fix_outside_window_is_ignored():
    c = critic.to_critique(LlmCritique(**answer(verdict="fix", start_seg=0, end_seg=12)), 40.0, 74.5,
                           window(), 20, 60)
    assert c.verdict == "ok" and c.start is None and "not shown" in c.issues[-1]


def test_fix_too_long_or_reversed_is_ignored():
    long = critic.to_critique(LlmCritique(**answer(verdict="fix", start_seg=2, end_seg=19)), 40.0, 74.5,
                              window(), 20, 60)
    assert long.verdict == "ok" and "outside 20-60s" in long.issues[-1]
    rev = critic.to_critique(LlmCritique(**answer(verdict="fix", start_seg=12, end_seg=9)), 40.0, 74.5,
                             window(), 20, 60)
    assert rev.verdict == "ok" and "end before start" in rev.issues[-1]


def test_fix_unchanged_or_without_ids_is_ok():
    same = critic.to_critique(LlmCritique(**answer(verdict="fix", start_seg=8, end_seg=14)), 39.85, 74.8,
                              window(), 20, 60)
    assert same.verdict == "ok" and same.issues == []
    none = critic.to_critique(LlmCritique(**answer(verdict="fix", issues=["slow"])), 40.0, 74.5, window(), 20, 60)
    assert none.verdict == "ok" and none.issues[0] == "slow" and none.start is None


def test_reject_is_kept():
    c = critic.to_critique(LlmCritique(**answer(verdict="reject", issues=["no sense alone"])), 40.0, 74.5,
                           window(), 20, 60)
    assert c.verdict == "reject" and c.start is None


# --- run_round with a mock LLM ------------------------------------------------

def test_run_round_ok_and_fix_in_one_call(tmp_path):
    calls = []

    def llm(prompt):
        calls.append(prompt)
        return json.dumps({"clips": [answer(), answer(id=2, verdict="fix", end_seg=4)]})

    items = [(clip(), [], 40.0, 74.5), (clip("c02", 0.0, 34.5), [], 0.0, 34.5)]   # c02: sentences 0..6
    got, warns = critic.run_round(make_job(tmp_path), FakeSettings(), items, llm_fn=llm, log=lambda *_: None)
    assert len(calls) == 1 and warns == []
    assert got["c01"].verdict == "ok"
    assert got["c02"].verdict == "fix" and (got["c02"].start, got["c02"].end) == (0.0, 24.5)


def test_run_round_garbage_answer_skips_with_warning(tmp_path):
    got, warns = critic.run_round(make_job(tmp_path), FakeSettings(), [(clip(), [], 40.0, 74.5)],
                                  llm_fn=lambda p: "sorry, no JSON", log=lambda *_: None)
    assert got == {"c01": Critique(verdict="skipped")} and "unusable" in warns[0]


def test_run_round_missing_answer_skips_that_clip(tmp_path):
    items = [(clip(), [], 40.0, 74.5), (clip("c02", 0.0, 24.5), [], 0.0, 24.5)]
    got, warns = critic.run_round(make_job(tmp_path), FakeSettings(), items,
                                  llm_fn=lambda p: json.dumps({"clips": [answer()]}), log=lambda *_: None)
    assert got["c01"].verdict == "ok" and got["c02"].verdict == "skipped" and "c02" in warns[0]


def test_run_round_disabled_never_calls_llm(tmp_path):
    def llm(prompt):
        raise AssertionError("must not be called")

    got, warns = critic.run_round(make_job(tmp_path), FakeSettings(enabled=False), [(clip(), [], 40.0, 74.5)],
                                  llm_fn=llm, log=lambda *_: None)
    assert got["c01"].verdict == "skipped" and warns == []


def test_run_round_llm_unreachable_skips(tmp_path):
    got, warns = critic.run_round(make_job(tmp_path), FakeSettings(), [(clip(), [], 40.0, 74.5)],
                                  log=lambda *_: None)
    assert got["c01"].verdict == "skipped" and "critic skipped" in warns[0]


# --- score ------------------------------------------------------------------

PACE = {"ideal_wps": 2.8, "wps_range": 1.4, "ideal_s": 35, "length_range_s": 30}


def test_pace_length_edges():
    assert score.pace_length(98, 35.0, PACE) == 10.0          # 2.8 words/s, ideal length
    assert score.pace_length(0, 35.0, PACE) == 5.0            # silent, ideal length
    assert score.pace_length(0, 65.0, PACE) == 0.0            # silent and too long
    assert score.pace_length(10, 0.0, PACE) == 0.0
    assert score.pace_length(49, 35.0, PACE) == 5.0           # 1.4 words/s = edge of the range


def test_audio_visual_penalties():
    assert score.audio_visual([]) == 10.0
    checks = [QcCheck(name="loudness", passed=False), QcCheck(name="silence", passed=False),
              QcCheck(name="black_frames", passed=True), QcCheck(name="start_mid_word", passed=False)]
    assert score.audio_visual(checks) == 5.0                  # start_mid_word is not an audio/picture check
    all_bad = [QcCheck(name=n, passed=False) for n in score.AV_PENALTIES]
    assert score.audio_visual(all_bad) == 0.0
    assert score.audio_visual([QcCheck(name="loudness", passed=False)], {"loudness": 0.5}) == 9.5


def test_clip_score_from_critic():
    cfg = load_settings("fast").pipeline["score"]
    crit = Critique(verdict="ok", parts={"hook": 10, "emotion": 10, "standalone": 10, "payoff": 10, "trend": 10})
    s = score.clip_score(clip(start=0, end=35), crit, None, [QcCheck(name="loudness", passed=True)], 98, cfg)
    assert s.total == 100 and s.weights_version == cfg["weights_version"]
    assert set(s.parts) == {"hook", "emotion", "standalone", "payoff", "trend", "pace_length", "audio_visual"}


def test_clip_score_falls_back_to_rubric_and_renormalises():
    cfg = {"weights_version": "t", "pace": PACE,
           "weights": {"hook": 1.0, "emotion": 1.0, "standalone": 1.0, "payoff": 1.0, "pace_length": 2.0,
                       "trend": 5.0, "audio_visual": 5.0}}
    cand = Candidate(id="cand_01", start_seg=0, end_seg=6, title="t", reason="r", score=80, start=0, end=35,
                     hook=8, payoff=8, standalone=8, emotion=8)
    s = score.clip_score(clip(start=0, end=35), Critique(verdict="skipped"), cand, [], 98, cfg)
    # no trend, no audio_visual: (4 * 8 + 2 * 10) / 6 = 8.67
    assert "trend" not in s.parts and "audio_visual" not in s.parts
    assert s.total == 87
    assert s.reason == "strongest: pace_length 10; weakest: hook 8"


def test_clip_score_rubric_with_gaps_and_nothing():
    cfg = {"weights_version": "t", "pace": PACE, "weights": {"hook": 1.0, "payoff": 1.0, "pace_length": 1.0}}
    cand = Candidate(id="c", start_seg=0, end_seg=1, title="t", reason="r", score=50, start=0, end=35, hook=4)
    s = score.clip_score(clip(start=0, end=35), None, cand, [], list(range(98)), cfg)
    assert set(s.parts) == {"hook", "pace_length"} and s.total == 70
    empty = score.clip_score(clip(start=0, end=35), None, None, [], 98, {"weights": {}, "pace": PACE})
    assert empty.total == 0 and empty.reason == ""


def test_v2_direction_must_match_the_sentences():
    from clipforge.models import LlmCritique, Segment
    from clipforge.stages import critic as cr
    segs = [Segment(id=i, start=i * 5.0, end=i * 5.0 + 4.8, text=f"s{i}", words=[]) for i in range(20)]
    base = dict(id=1, verdict="fix", issues=["x"], hook=5, emotion=5, standalone=5, payoff=5, trend=5)
    # clip 25-60 (segments 5..11); "end later" but sentence 9 ends earlier -> edge ignored
    c = LlmCritique(**base, start_change="earlier", start_seg=3, end_change="later", end_seg=9)
    got = cr.to_critique(c, 25.0, 59.8, segs, 20, 60)
    assert got.verdict == "fix" and got.start == 15.0 and got.end == 59.8
    assert any("end later ignored" in i for i in got.issues)
    keep = LlmCritique(**base, start_change="keep", start_seg=3, end_change="keep", end_seg=None)
    assert cr.to_critique(keep, 25.0, 59.8, segs, 20, 60).verdict == "ok"
    raw = ('{"clips": [{"id": 1, "start_change": "keep", "start_seg": null, "end_change": "later", "end_seg": 13,'
           ' "verdict": "fix", "issues": [], "hook": 6, "emotion": 7, "standalone": 5, "payoff": 8, "trend": 5}]}')
    parsed = cr.parse_critiques(raw, 1)[1]
    assert parsed.end_change == "later" and parsed.end_seg == 13
    assert cr.schema_for(cr.prompt_text("critic_v2")).__name__ == "LlmCritiquesV2"
