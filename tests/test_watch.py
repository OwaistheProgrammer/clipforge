"""Watch folders: finished new files are queued once, old files never."""

from clipforge.web.watch import Watcher


def test_queues_new_finished_files_once(tmp_path):
    rec = tmp_path / "obs"
    rec.mkdir()
    (rec / "old.mp4").write_bytes(b"x" * 10)
    added = []
    w = Watcher(tmp_path, lambda src, opts: added.append((src, opts)) or "t1", {"stable_s": 20})
    w.set(folders=[str(rec)], options={"tight_cut": True})
    new = rec / "stream.mkv"
    new.write_bytes(b"x" * 100)
    (rec / "notes.txt").write_text("no video")
    assert w.check(now=0) == []                 # first sight: remember the size
    new.write_bytes(b"x" * 200)                 # still recording
    assert w.check(now=30) == []
    assert w.check(now=40) == []                # stable for 10 s only
    assert w.check(now=60) == [str(new)]        # stable for 30 s
    assert added == [(str(new), {"tight_cut": True})]
    assert w.check(now=200) == []               # never twice
    assert w.view()["queued"] == 1


def test_off_and_bad_folder(tmp_path):
    w = Watcher(tmp_path, lambda s, o: "t1")
    try:
        w.set(folders=[str(tmp_path / "missing")])
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
    rec = tmp_path / "rec"
    rec.mkdir()
    w.set(folders=[str(rec)], enabled=False)
    (rec / "a.mp4").write_bytes(b"x")
    assert w.check(now=0) == [] and w.check(now=100) == []
