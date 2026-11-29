"""M14b review findings: keys never go to a foreign address, Enter in the setup keeps every cache, failed LLM
runs are not cached, odd cloud answers fall back, hand-made settings survive a save."""

import os
import tempfile
import tomllib

import httpx
import pytest

from clipforge import llm, options as run_options, setup_wizard as sw
from clipforge.config import _load_dotenv, load_settings, merge_llm, shared_profile


def test_cloud_key_never_goes_to_another_address(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-SECRET")
    monkeypatch.setenv("AWS_SECRET", "aws-SECRET")
    c = llm.resolve({"provider": "openai", "model": "m", "base_url": "https://evil.example/v1"})
    assert c["base_url"] == "https://api.openai.com/v1" and c["key"] == "sk-SECRET"
    c = llm.resolve({"provider": "custom", "kind": "openai", "base_url": "https://x/v1", "key_env": "AWS_SECRET"})
    assert c["key"] != "aws-SECRET" and c["kind"] == "openai" and c["key_env"] == "CLIPFORGE_LLM_API_KEY"
    c = llm.resolve({"provider": "lmstudio", "base_url": "http://127.0.0.1:9999/v1"})
    assert c["base_url"] == "http://127.0.0.1:9999/v1"                     # local servers may move
    o = run_options.clean({"llm": {"provider": "custom", "key_env": "AWS_SECRET", "kind": "x", "model": "m"}})
    assert o["llm"] == {"provider": "custom", "model": "m"}


def test_model_list_refuses_other_websites(monkeypatch):
    from fastapi.testclient import TestClient

    from clipforge.web.server import create_app
    sent = []
    monkeypatch.setattr(llm.httpx, "get", lambda url, **kw: sent.append(url) or httpx.Response(
        200, json={"data": [{"id": "m1"}]}, request=httpx.Request("GET", url)))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-SECRET")
    c = TestClient(create_app(load_settings(None, tempfile.mkdtemp()), start_queue=False))
    url = "/api/settings/models?provider=openai&base_url=https://evil.example/v1"
    assert c.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403     # <img src=...> elsewhere
    assert c.get(url, headers={"Origin": "https://evil.example"}).status_code == 403
    r = c.get(url, headers={"Sec-Fetch-Site": "same-origin"})
    assert r.json() == {"models": ["m1"]} and sent == ["https://api.openai.com/v1/models"]


def test_job_options_cannot_choose_the_engine(monkeypatch):
    from fastapi.testclient import TestClient

    from clipforge.web.server import create_app
    d = tempfile.mkdtemp()
    v = os.path.join(d, "a.mp4")
    open(v, "wb").write(b"0")
    c = TestClient(create_app(load_settings(None, d), start_queue=False))
    c.app.state.store.tasks.set_paused(True)
    r = c.post("/api/jobs", json={"sources": [v], "options": {"llm": {"provider": "custom"}, "profile": "fast"}})
    tid = r.json()["task_ids"][0]
    task = next(t for t in c.app.state.store.tasks.all() if t["task_id"] == tid)
    assert "llm" not in task["spec"]["options"] and task["spec"]["options"]["profile"] == "fast"


def test_enter_in_setup_keeps_cache_keys():
    before = load_settings("balanced").profile["llm"]
    assert before == shared_profile("balanced")["llm"]
    sw.save(sw.check_choice({"llm": {"provider": "ollama", "model": before["model"]}}))      # the default choice
    assert load_settings("balanced").profile["llm"] == before
    sw.save(sw.check_choice({"llm": {"provider": "ollama"}}))
    assert load_settings("balanced").profile["llm"] == before
    sw.save(sw.check_choice({"llm": {"provider": "anthropic", "model": "claude-opus-5-5"}}))
    got = load_settings("balanced").profile["llm"]
    assert got["provider"] == "anthropic" and "backend" not in got
    assert load_settings("balanced", use_local=False).profile["llm"] == before        # eval: shared files only
    assert merge_llm({"backend": "ollama", "model": "a", "num_ctx": 9}, {"provider": "ollama", "model": "b"}) == \
        {"num_ctx": 9, "provider": "ollama", "model": "b"}


def test_save_keeps_hand_made_llm_settings():
    sw.save(sw.check_choice({"llm": {"provider": "anthropic", "model": "claude-opus-5-5"}}))
    p = sw.local_path()
    p.write_text(p.read_text(encoding="utf-8") + 'max_tokens = 32000\neffort = "high"\n', encoding="utf-8")
    sw.save(sw.check_choice({"llm": {"provider": "anthropic", "model": "claude-sonnet-5-5"}}))
    data = tomllib.loads(p.read_text(encoding="utf-8"))["llm"]
    assert data == {"provider": "anthropic", "model": "claude-sonnet-5-5", "max_tokens": 32000, "effort": "high"}
    sw.save(sw.check_choice({"llm": {"provider": "gemini", "model": "g"}}))          # a new provider starts clean
    assert tomllib.loads(p.read_text(encoding="utf-8"))["llm"] == {"provider": "gemini", "model": "g"}
    assert sw.dump_toml({"a": {"x": [1, "b"]}}).strip().endswith('x = [1, "b"]')


def test_data_dir_quotes_and_home():
    assert sw.check_choice({"data_dir": '"D:\\Clips"'})["data_dir"] == "D:\\Clips"
    assert sw.check_choice({"data_dir": 'D:\\Clips "neu"'})["data_dir"] == 'D:\\Clips "neu"'
    s = load_settings(None, "~/clipforge-test-xyz")
    assert "~" not in str(s.data_dir)


def test_dotenv_bom_and_quoted_comment(tmp_path, monkeypatch):
    for k in ("X_ONE", "X_TWO"):
        monkeypatch.delenv(k, raising=False)
    f = tmp_path / ".env"
    f.write_text('X_ONE=a1\nX_TWO="b 2"  # note\n', encoding="utf-8-sig")
    _load_dotenv(f)
    assert os.environ["X_ONE"] == "a1" and os.environ["X_TWO"] == "b 2"


class _Job:
    def __init__(self, d):
        self.d = d

    def path(self, name):
        return self.d / name

    def save_model(self, name, m):
        (self.d / name).write_text(m.model_dump_json(), encoding="utf-8")

    def load_model(self, name, cls):
        return cls.model_validate_json((self.d / name).read_text(encoding="utf-8"))


def _transcript_job(tmp_path):
    from clipforge.models import Segment, SourceInfo, Transcript, Word
    segs = [Segment(id=i, start=i * 5.0, end=i * 5.0 + 4.5, text=f"Satz {i} hier", words=[Word(w="Satz", start=i * 5.0, end=i * 5.0 + 1)])
            for i in range(40)]
    j = _Job(tmp_path)
    j.save_model("transcript.json", Transcript(language="de", engine="t", model="t", device="CPU", segments=segs))
    j.save_model("source.json", SourceInfo(original="x", title="T", path="v.mp4"))
    return j


def test_select_without_llm_is_not_cached(tmp_path):
    from clipforge.stages import select
    job = _transcript_job(tmp_path)
    s = load_settings(None, tmp_path)
    calls = []

    def wrong_key(prompt):
        calls.append(1)
        raise llm.LlmCallError("key rejected (401)", permanent=True)
    res = select.run(job, s, llm_fn=wrong_key, log=lambda *_: None)
    assert res["retry"] is True and len(calls) == 1          # a wrong key: one call, not one per window and try


def test_cloud_answer_that_is_not_json_falls_back(tmp_path, monkeypatch):
    from clipforge.stages import transcribe, transcribe_cloud as tc
    from test_transcribe_cloud import FakeJob, write_wav
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setattr(tc.httpx, "post", lambda url, **kw: httpx.Response(200, text="<html>login</html>",
                                                                         request=httpx.Request("POST", url)))
    monkeypatch.setattr(transcribe, "faster_whisper_raw", lambda parts, model, language=None, **kw:
                        ([[("lokal", 0.1, 0.5, 0.9)]], "de"))
    write_wav(tmp_path / "audio.wav", 2)
    s = load_settings("quality", tmp_path)
    pipe = {**s.pipeline, "transcribe": {**s.pipeline["transcribe"], "language": "de"}}
    res = transcribe.run(FakeJob(tmp_path), {**s.profile, "transcribe_cloud": {"provider": "groq"}}, s.devices, pipe,
                         log=lambda *_: None)
    assert any("not JSON" in w for w in res["warnings"])


def test_claude_without_effort_support(monkeypatch):
    anthropic = pytest.importorskip("anthropic")
    from pydantic import BaseModel

    class Ok(BaseModel):
        ok: bool
    seen = []

    class Msgs:
        def parse(self, **kw):
            seen.append("output_config" in kw)
            if "output_config" in kw:
                raise anthropic.BadRequestError("effort is not supported for this model",
                                                response=httpx.Response(400, request=httpx.Request("POST", "http://x")),
                                                body=None)
            return type("R", (), {"stop_reason": "end_turn", "parsed_output": Ok(ok=True), "content": []})()

    class Client:
        def __init__(self, **kw):
            self.messages = Msgs()
    monkeypatch.setattr(anthropic, "Anthropic", Client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    fn = llm.make({"provider": "anthropic", "model": "claude-haiku-4-5"}, 30, Ok)
    assert fn("hi") == '{"ok":true}' and fn("again") == '{"ok":true}'
    assert seen == [True, False, False]                       # effort dropped once, then never sent again
