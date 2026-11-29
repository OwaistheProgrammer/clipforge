"""M14b cloud transcription: pieces below the upload limit, word times in source time, local Whisper as fallback."""

import wave

import httpx
import numpy as np
import pytest

from clipforge.config import load_settings
from clipforge.models import Transcript
from clipforge.stages import transcribe, transcribe_cloud as tc


class FakeJob:
    def __init__(self, folder):
        self.dir = folder

    def path(self, name):
        return self.dir / name

    def save_model(self, name, model):
        (self.dir / name).write_text(model.model_dump_json(), encoding="utf-8")


def write_wav(path, seconds):
    t = np.arange(int(seconds * 16000)) / 16000
    audio = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    audio[int(len(audio) * 0.5):int(len(audio) * 0.5) + 1600] = 0       # a quiet spot to cut at
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((audio * 32767).astype("<i2").tobytes())


def test_preset_lang_and_piece_size(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(tc.CloudUnavailable, match="GROQ_API_KEY"):
        tc.preset({"provider": "groq"})
    with pytest.raises(tc.CloudUnavailable, match="unknown"):
        tc.preset({"provider": "nope"})
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    c = tc.preset({"provider": "groq"})
    assert c["model"] == "whisper-large-v3-turbo" and c["key"] == "gk"
    assert tc.piece_s(c) * 16000 * 2 < 25 * 1024 * 1024                          # each piece fits the limit
    assert tc.lang_code("German") == "de" and tc.lang_code("ja") == "ja" and tc.lang_code("klingon") is None


def test_cloud_words_in_source_time(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    sent = []

    def post(url, headers=None, data=None, files=None, timeout=None):
        sent.append({"url": url, "data": data, "size": len(files["file"][1]), "auth": headers["Authorization"]})
        req = httpx.Request("POST", url)
        if len(sent) == 2:
            return httpx.Response(503, text="busy", request=req)                 # retried
        return httpx.Response(200, json={"language": "german", "words": [
            {"word": " Hallo", "start": 0.5, "end": 0.9}, {"word": "Welt", "start": 1.0, "end": 1.4}]}, request=req)
    monkeypatch.setattr(tc.httpx, "post", post)
    monkeypatch.setattr(tc.time, "sleep", lambda s: None)
    write_wav(tmp_path / "audio.wav", 8)
    s = load_settings("fast", tmp_path)
    prof = {**s.profile, "transcribe_cloud": {"provider": "groq", "chunk_minutes": 0.06}}   # pieces of ~3.6 s
    pipe = {**s.pipeline, "transcribe": {**s.pipeline["transcribe"], "cut_search_s": 0.5}}
    res = transcribe.run(FakeJob(tmp_path), prof, s.devices, pipe, log=lambda *_: None)
    tr = Transcript.model_validate_json((tmp_path / "transcript.json").read_text(encoding="utf-8"))
    assert res["device"] == "cloud" and tr.engine == "cloud:groq" and tr.language == "de"
    starts = [w.start for seg in tr.segments for w in seg.words]
    assert len(sent) >= 3 and starts[0] == pytest.approx(0.5) and starts[2] > 3.0     # 2nd piece is shifted
    assert sent[0]["url"].endswith("/audio/transcriptions") and sent[0]["auth"] == "Bearer gk"
    assert sent[0]["data"]["timestamp_granularities[]"] == "word" and "language" not in sent[0]["data"]


def test_cloud_failure_falls_back_to_local(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setattr(tc.httpx, "post", lambda url, **kw: httpx.Response(401, text="bad key",
                                                                         request=httpx.Request("POST", url)))
    called = {}

    def local(parts, model, language=None, **kw):
        called["yes"] = True
        return [[("lokal", 0.1, 0.5, 0.9)]], "de"
    monkeypatch.setattr(transcribe, "faster_whisper_raw", local)
    write_wav(tmp_path / "audio.wav", 2)
    s = load_settings("quality", tmp_path)                 # quality = faster-whisper: no GPU needed in the test
    pipe = {**s.pipeline, "transcribe": {**s.pipeline["transcribe"], "language": "de"}}
    prof = {**s.profile, "transcribe_cloud": {"provider": "groq"}}
    res = transcribe.run(FakeJob(tmp_path), prof, s.devices, pipe, log=lambda *_: None)
    assert called and any("cloud transcription failed" in w and "401" in w for w in res["warnings"])
    tr = Transcript.model_validate_json((tmp_path / "transcript.json").read_text(encoding="utf-8"))
    assert tr.engine == "faster-whisper" and tr.segments[0].words[0].w == "lokal"
