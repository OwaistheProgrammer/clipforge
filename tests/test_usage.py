"""Storage page: where ClipForge keeps its files and how much space they take (usage.py)."""

import os

from clipforge import usage
from clipforge.config import load_settings


def test_du_counts_hard_links_once(tmp_path):
    (tmp_path / "a").mkdir()
    f = tmp_path / "a" / "clip.mp4"
    f.write_bytes(b"x" * 1000)
    os.link(f, tmp_path / "copy.mp4")
    assert usage.du(tmp_path, links=True) == (1000, 1)
    assert usage.du(tmp_path)[0] == 2000          # fast mode: no link check


def test_measure_places_and_disks(tmp_path, monkeypatch):
    s = load_settings(None, tmp_path / "data", use_local=False)
    (s.jobs_dir / "j1").mkdir(parents=True)
    (s.jobs_dir / "j1" / "clip.mp4").write_bytes(b"v" * 5000)
    (s.data_dir / "queue.json").write_text("{}")
    drive = tmp_path / "Meine Ablage" / "ClipForge"
    (drive / "job").mkdir(parents=True)
    (drive / "job" / "01.mp4").write_bytes(b"v" * 700)
    s.pipeline["storage"]["copy_to"] = str(drive)
    s.pipeline["usage"]["storage_quota_gb"] = 15
    monkeypatch.setattr(usage, "hf_dir", lambda: tmp_path / "none")
    r = usage.measure(s, fresh=True)
    loc = {l["id"]: l for l in r["locations"]}
    assert loc["data"]["bytes"] == 5002 and loc["data"]["parts"][0]["bytes"] == 5000
    assert loc["data"]["parts"][-1]["files"] == 1                       # single files in one line
    assert loc["storage"]["kind"] == "cloud" and loc["storage"]["bytes"] == 700
    assert loc["storage"]["label"] == "Google Drive" and "1 Videos" in loc["storage"]["note"]
    assert r["total_cloud"] == 700
    disk = next(d for d in r["disks"] if d["kind"] == "cloud") if any(
        d["kind"] == "cloud" for d in r["disks"]) else None
    if disk:                       # the cloud folder is on its own disk only outside of tests
        assert disk["total"] == 15e9
