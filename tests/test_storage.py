"""Storage: free the disk after the copy to the storage folder (Google Drive), restore cache identities."""

import json
import os

from clipforge import storage
from clipforge.jobs import Job, file_key
from clipforge.models import Results, SourceInfo


def test_clean_and_restore(tmp_path):
    data = tmp_path / "data"
    jd = data / "jobs" / "j1"
    jd.mkdir(parents=True)
    job = Job.__new__(Job)
    job.dir = jd
    src = data / "downloads" / "v.mp4"
    src.parent.mkdir()
    src.write_bytes(b"x" * 100)
    (jd / "audio.wav").write_bytes(b"a" * 50)
    (jd / "source.json").write_text(SourceInfo(path=str(src), original="https://example.com/v").model_dump_json())
    os.utime(src, (1_000_000, 1_000_000))
    key = file_key(src)
    p = {"storage": {"clean_after_copy": True}}
    assert storage.clean(job, {"storage": {}}, data) == 0 and src.exists()      # off: nothing deleted
    assert storage.clean(job, p, data) == 150
    assert not src.exists() and not (jd / "audio.wav").exists() and storage.source_missing(job)
    src.write_bytes(b"x" * 100)             # downloaded again: same size, new time
    storage.restore(job)
    assert file_key(src) == key
    src.write_bytes(b"y" * 101)             # other size: a different file, keeps its new time
    storage.restore(job)
    assert file_key(src) != key


def test_own_files_are_never_deleted(tmp_path):
    data = tmp_path / "data"
    jd = data / "jobs" / "j1"
    jd.mkdir(parents=True)
    job = Job.__new__(Job)
    job.dir = jd
    own = tmp_path / "my_video.mp4"
    own.write_bytes(b"x")
    (jd / "source.json").write_text(SourceInfo(path=str(own), original=str(own)).model_dump_json())
    storage.clean(job, {"storage": {"clean_after_copy": True}}, data)
    assert own.exists()


def test_slim_old_export_and_storage(tmp_path):
    jd = tmp_path / "j1"
    out = jd / "export"
    (out / "posting" / "tiktok").mkdir(parents=True)
    (out / "01_a.mp4").write_bytes(b"v" * 10)
    (out / "posting" / "tiktok" / "01_a.mp4").write_bytes(b"v" * 10)
    (out / "posting" / "tiktok" / "01_a.txt").write_text("t")
    (out / "kit_tiktok.zip").write_bytes(b"z" * 30)
    (jd / "results.json").write_text(Results(job_id="j1", source="s", language="en", profile="fast", clips=[],
                                             moments=0, overview="", kits={"tiktok": "export/kit_tiktok.zip"})
                                     .model_dump_json())
    job = Job.__new__(Job)
    job.dir = jd
    assert storage.slim_export(job) == 40
    assert (out / "posting" / "tiktok" / "01_a.mp4").stat().st_nlink == 2
    assert json.loads((jd / "results.json").read_text())["kits"] == {"tiktok": "export/posting/tiktok"}
    drive = tmp_path / "drive"
    (drive / "x" / "posting" / "tiktok").mkdir(parents=True)
    (drive / "x" / "kit_tiktok.zip").write_bytes(b"z" * 5)
    (drive / "x" / "posting" / "tiktok" / "a.mp4").write_bytes(b"v" * 3)
    (drive / "x" / "a.mp4").write_bytes(b"v" * 3)
    assert storage.slim_storage(drive) == 8 and (drive / "x" / "a.mp4").exists()


def test_clips_only_in_storage_then_back(tmp_path):
    jd = tmp_path / "data" / "jobs" / "j1"
    (jd / "clips" / "c1").mkdir(parents=True)
    (jd / "export" / "posting" / "tiktok").mkdir(parents=True)
    clip = jd / "clips" / "c1" / "clip_9x16.mp4"
    clip.write_bytes(b"v" * 300)
    os.utime(clip, (1_000_000, 1_000_000))
    exp = jd / "export" / "01_a.mp4"
    os.link(clip, exp)
    os.link(exp, jd / "export" / "posting" / "tiktok" / "01_a.mp4")
    (jd / "export" / "posting" / "tiktok" / "01_a.txt").write_text("t")
    plate = jd / "clips" / "c1" / "plate_9x16.mp4"
    plate.write_bytes(b"p")
    drive = tmp_path / "drive" / "x"
    drive.mkdir(parents=True)
    (drive / "01_a.mp4").write_bytes(b"v" * 300)
    job = Job.__new__(Job)
    job.dir = jd
    key = file_key(clip)
    assert storage.clean_clips(job, drive) == 300                 # three names, one file
    assert not clip.exists() and not exp.exists() and plate.exists()
    assert storage.clips_away(job) and storage.remote(job, exp) == drive / "01_a.mp4"
    assert set(storage.remote_files(job, jd / "export" / "posting" / "tiktok")) == {"01_a.mp4"}
    assert storage.restore_clips(job) == 1                        # the clip back, export/ is made again by the run
    assert file_key(clip) == key and not exp.exists() and not storage.clips_away(job)


def test_archive_and_back(tmp_path):
    data = tmp_path / "data"
    (data / "golden").mkdir(parents=True)
    (data / "golden" / "v.mp4").write_bytes(b"x" * 2000)
    (data / "golden" / "v.json").write_text("{}")
    target = tmp_path / "drive" / "Archiv"
    assert storage.archive(data, target, ["golden", "missing"], 0.001) == 2000
    assert not (data / "golden" / "v.mp4").exists() and (data / "golden" / "v.json").exists()   # small stays
    assert (target / "golden" / "v.mp4").stat().st_size == 2000 and not list(target.rglob("*.part"))
    assert storage.unarchive(data, target) == 2000 and (data / "golden" / "v.mp4").exists()
