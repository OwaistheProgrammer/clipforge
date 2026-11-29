"""M14b setup: choices in config/local.toml, keys only in .env, never a key value in the status."""

import os
import tomllib

import pytest

from clipforge import cli, setup_wizard as sw
from clipforge.config import load_settings


@pytest.fixture()
def env_file(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    monkeypatch.setattr(sw, "ENV_FILE", f)
    return f


def test_save_and_load_roundtrip(tmp_path):
    ch = sw.check_choice({"llm": {"provider": "anthropic", "model": "claude-opus-5-5"},
                          "transcribe": {"provider": "groq"}, "profile": "fast", "data_dir": 'D:\\Clips "neu"'})
    sw.save(ch)
    data = tomllib.loads(sw.local_path().read_text(encoding="utf-8"))
    assert data["llm"] == {"provider": "anthropic", "model": "claude-opus-5-5"}
    assert data["paths"]["data_dir"] == 'D:\\Clips "neu"' and data["profile"] == "fast"
    s = load_settings()
    assert s.profile_name == "fast" and s.profile["transcribe_cloud"] == {"provider": "groq"}
    sw.save(sw.check_choice({"transcribe": "local", "profile": "", "data_dir": "", "llm": {}}))
    data = tomllib.loads(sw.local_path().read_text(encoding="utf-8"))
    assert data == {}                                         # back to the shared defaults


def test_bad_choices_are_refused():
    for bad in ({"llm": {"provider": "nope"}}, {"llm": {"provider": "openai", "model": 'a"b'}},
                {"llm": {"provider": "custom", "base_url": "ftp://x"}}, {"transcribe": {"provider": "nope"}},
                {"profile": "turbo"}, {"llm": "x"}):
        with pytest.raises(ValueError):
            sw.check_choice(bad)


def test_keys_only_in_env(env_file, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    env_file.write_text("OTHER=1\nGROQ_API_KEY=old\n", encoding="utf-8")
    sw.save_key("GROQ_API_KEY", " gsk_new ")
    assert env_file.read_text(encoding="utf-8") == "OTHER=1\nGROQ_API_KEY=gsk_new\n"
    assert os.environ["GROQ_API_KEY"] == "gsk_new" and sw.has_key("GROQ_API_KEY")
    st = sw.status()
    assert "gsk_new" not in str(st)                           # the page never sees a key value
    assert next(p for p in st["whisper"] if p["name"] == "groq")["key_set"] is True
    with pytest.raises(ValueError):
        sw.save_key("PATH", "x")                              # only the providers' key names
    with pytest.raises(ValueError):
        sw.save_key("GROQ_API_KEY", "a\nEVIL=1")
    sw.save_key("GROQ_API_KEY", "")
    assert env_file.read_text(encoding="utf-8") == "OTHER=1\n" and "GROQ_API_KEY" not in os.environ


def test_cli_setup_flow(env_file, monkeypatch, capsys):
    monkeypatch.delenv("CLIPFORGE_LLM_API_KEY", raising=False)
    answers = iter([
        str(1 + list(sw.status()["providers"][i]["name"] for i in range(len(sw.status()["providers"]))).index("custom")),
        "http://127.0.0.1:9/v1",       # server address (nothing listens: the model list fails politely)
        "my-model",                    # model
        "n",                           # no test call
        "",                            # transcription: keep local
        "2",                           # profile: fast
        "",                            # data folder: default
    ])
    monkeypatch.setattr("builtins.input", lambda q="": next(answers))
    monkeypatch.setattr(sw, "hardware", lambda: {"cpu_cores": 4, "ram_gb": 16.0, "ffmpeg": True, "encoders": [],
                                                  "openvino": [], "nvidia": False, "fonts_extra": 0})
    assert cli.main(["setup"]) == 0
    data = tomllib.loads(sw.local_path().read_text(encoding="utf-8"))
    assert data["llm"] == {"provider": "custom", "model": "my-model", "base_url": "http://127.0.0.1:9/v1"}
    assert data["profile"] == "fast" and "transcribe" not in data
    out = capsys.readouterr().out
    assert "16.0 GB RAM" in out and "Cloud-KI" in out          # advice for a small computer
    assert not env_file.exists()                              # local server: no key asked


def test_settings_api(env_file, monkeypatch):
    from fastapi.testclient import TestClient

    from clipforge.web.server import create_app
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(sw, "hardware", lambda: {"cpu_cores": 8, "ram_gb": 32.0, "ffmpeg": True, "encoders": [],
                                                  "openvino": ["GPU"], "nvidia": False, "fonts_extra": 0})
    import tempfile
    c = TestClient(create_app(load_settings(None, tempfile.mkdtemp()), start_queue=False))
    st = c.get("/api/settings").json()
    assert st["llm"]["provider"] == "" and any(p["name"] == "gemini" for p in st["providers"])
    r = c.post("/api/settings", json={"llm": {"provider": "gemini", "model": "gemini-x"}, "transcribe": {"provider": "groq"}})
    assert r.status_code == 200 and r.json()["llm"]["provider"] == "gemini" and r.json()["transcribe"]["provider"] == "groq"
    assert c.post("/api/settings", json={"profile": "turbo"}).status_code == 422
    k = c.post("/api/settings/key", json={"name": "GEMINI_API_KEY", "value": "AIza-secret"})
    assert k.json() == {"name": "GEMINI_API_KEY", "key_set": True}
    assert "AIza-secret" not in c.get("/api/settings").text and "AIza-secret" in env_file.read_text(encoding="utf-8")
    # another website in the browser, or a form post, must not change anything
    assert c.post("/api/settings/key", json={"name": "GEMINI_API_KEY", "value": "x"},
                  headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/settings/key", content='{"name": "GEMINI_API_KEY", "value": "x"}',
                  headers={"Content-Type": "text/plain"}).status_code in (415, 422)      # refused either way
    store = c.app.state.store
    store.tasks.add("run", {"source": "a"})["state"] = "running"
    assert c.post("/api/settings/test", json={}).status_code == 409          # never next to a running task


def test_env_example_has_no_values(tmp_path, monkeypatch):
    from clipforge.config import ROOT, _load_dotenv
    for k in ("ANTHROPIC_API_KEY", "GROQ_API_KEY", "X_TEST"):
        monkeypatch.delenv(k, raising=False)
    _load_dotenv(ROOT / ".env.example")                       # copied as is: no key counts as set
    assert "ANTHROPIC_API_KEY" not in os.environ and "GROQ_API_KEY" not in os.environ
    f = tmp_path / ".env"
    f.write_text('GROQ_API_KEY=gsk_1   # mine\nX_TEST="a b"\n', encoding="utf-8")
    _load_dotenv(f)
    assert os.environ["GROQ_API_KEY"] == "gsk_1" and os.environ["X_TEST"] == "a b"
    assert set(sw.key_names()) <= set((ROOT / ".env.example").read_text(encoding="utf-8").replace("=", " ").split())
