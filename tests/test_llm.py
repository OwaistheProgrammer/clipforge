"""M14b: every LLM provider behind one function (no real calls: fake HTTP answers and a fake SDK client)."""

import json

import httpx
import pytest
from pydantic import BaseModel

from clipforge import llm
from clipforge.config import load_settings


class Pick(BaseModel):
    ids: list[int]


class FakeHttp:
    """Stands in for httpx.post/get: records requests, answers from a list of (status, json)."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def _reply(self, method, url, **kw):
        self.calls.append({"method": method, "url": url, **kw})
        status, body = self.answers.pop(0)
        req = httpx.Request(method, url)
        return httpx.Response(status, json=body, request=req) if not isinstance(body, str) else \
            httpx.Response(status, text=body, request=req)

    def post(self, url, **kw):
        return self._reply("POST", url, **kw)

    def get(self, url, **kw):
        return self._reply("GET", url, **kw)


@pytest.fixture()
def fake(monkeypatch):
    def install(answers):
        f = FakeHttp(answers)
        monkeypatch.setattr(llm.httpx, "post", f.post)
        monkeypatch.setattr(llm.httpx, "get", f.get)
        monkeypatch.setattr(llm.time, "sleep", lambda s: None)
        return f
    return install


def test_resolve_and_missing_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    c = llm.resolve({"provider": "openai", "model": "m1"})
    assert c["kind"] == "openai" and c["base_url"].startswith("https://") and c["key"] == ""
    with pytest.raises(llm.LlmUnavailable, match="OPENAI_API_KEY"):
        llm.make({"provider": "openai", "model": "m1"}, 10, Pick)
    with pytest.raises(llm.LlmUnavailable, match="no model"):
        llm.make({"provider": "gemini"}, 10, Pick)
    with pytest.raises(llm.LlmUnavailable, match="unknown"):
        llm.resolve({"provider": "nope"})
    assert llm.resolve({"backend": "ollama", "model": "x"}, "http://h:1")["base_url"] == "http://h:1"   # old key
    assert llm.describe({"provider": "anthropic", "model": "claude-opus-5-5"}) == "anthropic claude-opus-5-5"


def test_openai_compatible_falls_back_and_retries(fake, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    f = fake([(400, "response_format json_schema not supported"),      # -> JSON mode
              (400, "temperature is not supported for this model"),   # -> no temperature
              (503, "busy"),                                           # retried
              (200, {"choices": [{"message": {"content": '{"ids": [3]}'}}]})])
    fn = llm.make({"provider": "openrouter", "model": "some/model"}, 10, Pick)
    assert json.loads(fn("hi")) == {"ids": [3]}
    last = f.calls[-1]
    assert last["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert last["headers"]["Authorization"] == "Bearer sk-test"
    assert last["json"]["response_format"] == {"type": "json_object"} and "temperature" not in last["json"]
    assert f.calls[0]["json"]["response_format"]["type"] == "json_schema"


def test_local_openai_server_checked_first(fake):
    fake([(500, "down"), ])
    with pytest.raises(llm.LlmUnavailable, match="lmstudio"):
        llm.make({"provider": "lmstudio", "model": "qwen"}, 10, Pick)
    f = fake([(200, {"data": [{"id": "qwen"}]}), (200, {"choices": [{"message": {"content": '{"ids": []}'}}]})])
    assert llm.make({"provider": "lmstudio", "model": "qwen"}, 10, Pick)("x") == '{"ids": []}'
    assert "Authorization" not in (f.calls[1].get("headers") or {})                 # local: no key


def test_errors_become_llm_call_errors(fake, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    fake([(401, "invalid api key")])
    fn = llm.make({"provider": "groq", "model": "m"}, 10, Pick)
    with pytest.raises(llm.LlmCallError, match="key rejected") as e:
        fn("x")
    assert isinstance(e.value, ValueError)            # the stages treat it like a bad answer: no crash
    fake([(429, "slow down")] * 4)
    with pytest.raises(llm.LlmCallError, match="429"):
        llm.make({"provider": "groq", "model": "m"}, 10, Pick)("x")


def test_gemini(fake, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    f = fake([(400, "Invalid JSON payload: unknown field responseJsonSchema"),
              (200, {"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True},
                                                           {"text": '{"ids": [1, 2]}'}]}}]})])
    fn = llm.make({"provider": "gemini", "model": "models/gemini-x"}, 10, Pick)
    assert json.loads(fn("x")) == {"ids": [1, 2]}
    assert f.calls[-1]["url"].endswith("/models/gemini-x:generateContent")
    assert f.calls[-1]["headers"] == {"x-goog-api-key": "g-key"}
    assert "responseJsonSchema" in f.calls[0]["json"]["generationConfig"]
    assert "responseJsonSchema" not in f.calls[-1]["json"]["generationConfig"]
    fake([(200, {"promptFeedback": {"blockReason": "SAFETY"}})])
    with pytest.raises(llm.LlmCallError, match="SAFETY"):
        fn("x")


class FakeAnthropic:
    """Records messages.parse calls; returns what the test sets."""
    last = None
    reply = None

    def __init__(self, api_key=None, timeout=None, max_retries=None):
        self.api_key = api_key
        self.messages = self

    def parse(self, **kw):
        FakeAnthropic.last = kw
        return FakeAnthropic.reply


class Resp:
    def __init__(self, parsed=None, stop="end_turn", text=""):
        self.parsed_output, self.stop_reason = parsed, stop
        self.content = [type("B", (), {"type": "text", "text": text})()]


def test_anthropic_uses_structured_output(monkeypatch):
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", FakeAnthropic)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    fn = llm.make({"provider": "anthropic"}, 10, Pick)          # model from config/llm.toml
    FakeAnthropic.reply = Resp(Pick(ids=[7]))
    assert json.loads(fn("x")) == {"ids": [7]}
    kw = FakeAnthropic.last
    assert kw["model"] == "claude-opus-5-5" and kw["output_format"] is Pick
    assert kw["output_config"] == {"effort": "medium"} and "temperature" not in kw and "thinking" not in kw
    FakeAnthropic.reply = Resp(None, stop="refusal")
    with pytest.raises(llm.LlmCallError, match="declined"):
        fn("x")
    FakeAnthropic.reply = Resp(None, stop="max_tokens")
    with pytest.raises(llm.LlmCallError, match="max_tokens"):
        fn("x")


def test_ping_test(fake, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    fake([(200, {"choices": [{"message": {"content": '```json\n{"ok": true}\n```'}}]})])
    ok, msg, secs = llm.test({"provider": "openai", "model": "m"})
    assert ok and msg == "OK"
    ok, msg, _ = llm.test({"provider": "gemini"})
    assert not ok and "no model" in msg


def test_local_toml_sets_provider_for_all_profiles(tmp_path, monkeypatch):
    base = load_settings("fast", tmp_path)
    assert base.profile["llm"]["backend"] == "ollama" and "transcribe_cloud" not in base.profile
    loc = tmp_path / "local.toml"
    loc.write_text('profile = "quality"\n[llm]\nprovider = "anthropic"\nmodel = "claude-sonnet-5-5"\n'
                   '[transcribe]\nprovider = "groq"\n[paths]\ndata_dir = "' + str(tmp_path / "d").replace("\\", "/")
                   + '"\n', encoding="utf-8")
    monkeypatch.setenv("CLIPFORGE_LOCAL_CONFIG", str(loc))
    s = load_settings()
    assert s.profile_name == "quality" and s.profile["llm"] == {"provider": "anthropic", "model": "claude-sonnet-5-5",
                                                        "num_ctx": 32768, "temperature": 0.2}   # profile tuning kept
    assert s.profile["transcribe_cloud"]["provider"] == "groq" and s.data_dir == (tmp_path / "d").resolve()
    assert load_settings("fast").profile["llm"]["provider"] == "anthropic"          # every profile
    loc.write_text("[llm\nkaputt", encoding="utf-8")
    with pytest.raises(ValueError, match="setup"):
        load_settings()
