"""M15 Twitch signals: VOD id, chat speed, clip density, signal stage with a fake Twitch (no internet)."""

import json

import httpx
import pytest

from clipforge import twitch
from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import ProbeInfo, SourceInfo, SourceRef
from clipforge.stages import signals


def test_vod_id():
    assert twitch.vod_id("https://www.twitch.tv/videos/2946359779?t=1h2m3s") == "2946359779"
    assert twitch.vod_id("https://m.twitch.tv/zackrawrr/v/123456789") == "123456789"
    assert twitch.vod_id("https://www.twitch.tv/zackrawrr/clip/FunnyClip") is None
    assert twitch.vod_id("https://www.youtube.com/watch?v=abc") is None
    assert twitch.vod_id(None, "v2946359779") == "2946359779"
    assert twitch.vod_id(None, "abc") is None


def test_page_rate():
    assert twitch.page_rate([100, 101, 102, 103, 104, 105], 100, 20) == pytest.approx(6 / 5)
    assert twitch.page_rate([], 100, 20) == 0.0
    assert twitch.page_rate([400.0], 100, 20) == pytest.approx(1 / 300)       # quiet: next message far away


def test_chat_series_finds_spike():
    rates = [(float(t), 1.0) for t in range(0, 3600, 20)]
    rates[90] = (1800.0, 5.0)                                                 # 5x the usual speed at 30:00
    s = twitch.chat_series(rates, 3600, delay_s=6, baseline_s=600, peak=3.0)
    assert len(s) == 3600
    assert max(s) == 1.0 and 1780 <= s.index(1.0) <= 1800                    # moved back by the delay
    assert s[600] == 0.0


def test_clip_series():
    clips = [{"start": 100, "duration": 30, "views": 1000, "title": "a"},
             {"start": 110, "duration": 10, "views": 0, "title": "b"},
             {"start": 500, "duration": 20, "views": 5, "title": "c"}]
    s = twitch.clip_series(clips, 600)
    assert s[115] == 1.0 and 0 < s[105] < 1.0 and 0 < s[505] < s[105] and s[50] == 0.0
    assert twitch.clip_series([], 600) == []


def fake_twitch(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if isinstance(body, list):        # chat page
        off = body[0]["variables"]["contentOffsetSeconds"]
        n = 60 if 1200 <= off < 1260 else 6           # a spike around 20:00
        edges = [{"node": {"contentOffsetSeconds": off + i * (20 / n)}} for i in range(n)]
        return httpx.Response(200, json=[{"data": {"video": {"comments": {"edges": edges}}}}])
    clips = [{"cursor": "c1", "node": {"id": "1", "title": "wow", "viewCount": 50, "durationSeconds": 30,
                                       "videoOffsetSeconds": 1190}}]
    return httpx.Response(200, json={"data": {"video": {"clips": {"edges": clips, "pageInfo": {"hasNextPage": False}}}}})


def test_signals_stage_with_fake_twitch(tmp_path, monkeypatch):
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake_twitch)))
    job = Job.create(tmp_path / "jobs", SourceRef(kind="url", value="https://www.twitch.tv/videos/123456789"), "fast")
    job.save_model("source.json", SourceInfo(path="a.mp4", original="https://www.twitch.tv/videos/123456789",
                                             video_id="v123456789"))
    job.save_model("probe.json", ProbeInfo(duration_s=2400, width=1920, height=1080, fps=30, has_audio=True))
    p = load_settings("fast", tmp_path).pipeline
    p["signals"].update(audio_events=False, reaction=False, ranker_model="")
    out = signals.run(job, p, log=lambda *a: None)
    assert out["warnings"] == []
    sig = json.loads(job.path("signals.json").read_text(encoding="utf-8"))["series"]
    chat, clips = sig["chat"], sig["clips"]
    assert max(range(len(chat)), key=chat.__getitem__) in range(1180, 1260)
    assert clips[1200] == 1.0 and clips[100] == 0.0
    assert json.loads(job.path("twitch.json").read_text())["key"]["vod"] == "123456789"
    # second run: from twitch.json, no network
    monkeypatch.setattr(httpx, "Client", lambda **kw: (_ for _ in ()).throw(AssertionError("online again")))
    signals.run(job, p, log=lambda *a: None)


def test_local_file_never_online(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "Client", lambda **kw: (_ for _ in ()).throw(AssertionError("went online")))
    job = Job.create(tmp_path / "jobs", SourceRef(kind="file", value="x.mp4"), "fast")
    job.save_model("source.json", SourceInfo(path="x.mp4", original="C:/videos/x.mp4"))
    job.save_model("probe.json", ProbeInfo(duration_s=100, width=1920, height=1080, fps=30, has_audio=True))
    p = load_settings("fast", tmp_path).pipeline
    p["signals"].update(audio_events=False, reaction=False, ranker_model="")
    signals.run(job, p, log=lambda *a: None)
    assert "chat" not in json.loads(job.path("signals.json").read_text(encoding="utf-8"))["series"]


def test_twitch_chat_counts_like_heatmap():
    from test_signals import CFG, segs_every

    from clipforge.models import Candidate, Candidates, Signals, Transcript
    from clipforge.stages import boundaries
    tr = Transcript(language="en", model="test", engine="test", device="CPU", segments=segs_every(5, 300))
    pick = Candidate(id="cand_01", start_seg=2, end_seg=7, title="t", reason="r", score=80, start=10, end=39.8,
                     llm_score=80)
    cands = Candidates(prompt_version="test", model="test", candidates=[pick])
    laugh, chat = [0.0] * 300, [0.0] * 300
    laugh[100:140] = [1.0] * 40
    chat[200:240] = [1.0] * 40
    pipe = {"signals": {**CFG, "weight_no_heat": 1.2, "events_with_heat": False,
                        "weights": {"heat": 1.0, "chat": 1.0, "clips": 1.0, "laugh": 1.0}},
            "clips": {"min_s": 20, "max_s": 60}}
    out, _ = boundaries.scored_moments(cands, tr, Signals(series={"chat": chat, "laugh": laugh}), pipe)
    added = [c for c in out.candidates if c.llm_score is None]
    assert added and all(c.start >= 150 for c in added)          # the chat spike wins over the laugh
    assert any("Twitch" in (c.signal_reason or c.reason) for c in added)
