"""Titles stage: LLM titles for moments added by signals."""

import json

from clipforge.models import Candidate, Candidates, Plan, PlannedClip, Segment, Transcript, Word
from clipforge.stages import titles


def make_tr() -> Transcript:
    segs = [Segment(id=i, start=i * 10.0, end=i * 10.0 + 9, text=f"sentence {i}.",
                    words=[Word(w=f"sentence {i}.", start=i * 10.0, end=i * 10.0 + 9)]) for i in range(10)]
    return Transcript(language="en", model="t", engine="t", device="CPU", segments=segs)


def test_prompt_lists_added_moments_with_their_text():
    tr = make_tr()
    added = Candidate(id="cand_02", start_seg=3, end_seg=5, title="sentence 3.", reason="Heatmap.", score=70,
                      start=30, end=59, llm_score=None)
    p = titles.build_prompt("{title}|{language}|{reason_language}|{moments}", [added], tr, "My video", "German")
    assert p.startswith("My video|en|German|[1] (00:30, 29s) sentence 3. sentence 4. sentence 5.")


def test_parse_ignores_unknown_ids():
    got = titles.parse_titles(json.dumps({"titles": [{"id": 1, "title": "A", "reason": "R"},
                                                     {"id": 9, "title": "X", "reason": "Y"}]}), 1)
    assert got == {1: ("A", "R")}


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
    pipeline = {"select": {"reason_language": "German", "timeout_s": 10, "title_prompt": "title_v1"}}
    profile = {"llm": {"model": "x"}}
    ollama_url = "http://127.0.0.1:1"


def test_run_and_apply_update_moments_and_plan(tmp_path):
    from clipforge.models import SourceInfo

    job = FakeJob(tmp_path)
    tr = make_tr()
    llm_pick = Candidate(id="cand_01", start_seg=0, end_seg=2, title="LLM title", reason="good", score=80,
                         start=0, end=29, llm_score=80)
    added = Candidate(id="cand_02", start_seg=3, end_seg=5, title="sentence 3. sentence 4.",
                      reason="Heatmap.", score=70, start=30, end=59, llm_score=None)
    job.save_model("transcript.json", tr)
    job.save_model("source.json", SourceInfo(path="x.mp4", original="x.mp4", title="Vid"))
    job.save_model("moments.json", Candidates(prompt_version="t", model="t", candidates=[llm_pick, added]))
    job.save_model("plan.json", Plan(clips=[PlannedClip(clip_id="c01", candidate_id="cand_02", start=30, end=59,
                                                        title=added.title, reason=added.reason, score=70)]))
    seen = []

    def fake_llm(prompt):
        seen.append(prompt)
        return json.dumps({"titles": [{"id": 1, "title": "The big reveal", "reason": "Starke Wendung."}]})

    res = titles.run(job, FakeSettings(), fake_llm, log=lambda *_: None)
    assert res["warnings"] == [] and len(seen) == 1 and "LLM title" not in seen[0]
    assert titles.apply(job) == 1 and titles.apply(job) == 1          # idempotent
    moments = job.load_model("moments.json", Candidates).candidates
    assert moments[0].title == "LLM title"
    assert moments[1].title == "The big reveal" and moments[1].reason == "Starke Wendung. (Heatmap.)"
    plan = job.load_model("plan.json", Plan)
    assert plan.clips[0].title == "The big reveal"


def test_no_added_moments_means_no_llm_call(tmp_path):
    job = FakeJob(tmp_path)
    pick = Candidate(id="cand_01", start_seg=0, end_seg=2, title="t", reason="r", score=80, start=0, end=29,
                     llm_score=80)
    job.save_model("moments.json", Candidates(prompt_version="t", model="t", candidates=[pick]))

    def boom(_):
        raise AssertionError("LLM must not be called")

    assert titles.run(job, FakeSettings(), boom)["warnings"] == []
