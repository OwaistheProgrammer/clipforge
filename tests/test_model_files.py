"""M14b: model files that are not in git are fetched once, never half-written."""

import contextlib

import pytest

from clipforge import model_files as mf


class FakeStream:
    def __init__(self, data: bytes, status: int = 200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_bytes(self, n):
        yield self.data


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(mf, "ROOT", tmp_path)
    return tmp_path


def test_fetch_loads_missing_and_skips_present(root, monkeypatch):
    urls = []

    @contextlib.contextmanager
    def stream(method, url, **kw):
        urls.append(url)
        yield FakeStream(b"model-bytes")
    monkeypatch.setattr(mf.httpx, "stream", stream)
    assert {m["name"] for m in mf.missing_needed()} == {"faces", "sound", "asd_audio", "asd_visual", "asd_backend"}
    assert sorted(mf.fetch([])) == ["asd_audio", "asd_backend", "asd_visual", "diar_emb", "diar_seg", "faces",
                                    "matte", "sound"]
    assert (root / "models/faces/face_detection_yunet_2023mar.onnx").read_bytes() == b"model-bytes"
    assert mf.missing_needed() == [] and len(urls) == 8
    assert mf.fetch([]) == [] and len(urls) == 8          # nothing loaded twice


def test_failed_download_leaves_no_model(root, monkeypatch):
    @contextlib.contextmanager
    def stream(method, url, **kw):
        yield FakeStream(b"", 404)
    monkeypatch.setattr(mf.httpx, "stream", stream)
    with pytest.raises(RuntimeError):
        mf.fetch([])
    assert not (root / "models/faces/face_detection_yunet_2023mar.onnx").exists()


def test_whisper_folder_needs_xml(root, monkeypatch):
    def repo(name, dest, log=print):
        dest.mkdir(parents=True)
        (dest / "openvino_encoder_model.xml").write_text("<x/>")
        (dest / "openvino_encoder_model.bin").write_bytes(b"w")
    monkeypatch.setattr(mf, "_download_repo", repo)
    monkeypatch.setattr(mf, "_download_file", lambda url, dest, log=print: (dest.parent.mkdir(parents=True, exist_ok=True), dest.write_bytes(b"1")))
    assert "small" in mf.fetch(["small"])
    assert next(m for m in mf.status() if m["name"] == "small")["present"]
    def half(name, dest, log=print):            # broken download: graph without weights
        dest.mkdir(parents=True)
        (dest / "openvino_encoder_model.xml").write_text("<x/>")
    monkeypatch.setattr(mf, "_download_repo", half)
    with pytest.raises(RuntimeError, match="not a usable model"):
        mf.fetch(["turbo"])
