"""Own subtitle file instead of Whisper."""

from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import SourceRef, Transcript
from clipforge.stages import transcribe_srt

SRT = """1
00:00:01,000 --> 00:00:03,000
<i>Hallo</i> zusammen.

2
00:00:03,500 --> 00:00:05,500
Heute geht es um Geld!

3
00:00:03,500 --> 00:00:05,500
Heute geht es um Geld!
"""

VTT = """WEBVTT

00:00:10.000 --> 00:00:12.000 align:start
Zweiter Test
"""


def test_parse_srt_and_vtt():
    cues = transcribe_srt.parse(SRT)
    assert cues == [(1.0, 3.0, "Hallo zusammen."), (3.5, 5.5, "Heute geht es um Geld!")]
    assert transcribe_srt.parse(VTT) == [(10.0, 12.0, "Zweiter Test")]


def test_run_builds_a_transcript(tmp_path):
    f = tmp_path / "subs.srt"
    f.write_text(SRT, encoding="utf-8")
    job = Job.create(tmp_path / "jobs", SourceRef(kind="file", value="x.mp4"), "fast")
    s = load_settings("fast", tmp_path)
    s.pipeline["transcribe"]["language"] = "de"
    transcribe_srt.run(job, f, s.pipeline)
    tr = job.load_model("transcript.json", Transcript)
    assert tr.language == "de" and tr.engine == "subtitle file"
    words = [w for sg in tr.segments for w in sg.words]
    assert [w.w for w in words][:2] == ["Hallo", "zusammen."]
    assert words[0].start == 1.0 and abs(words[1].end - 3.0) < 1e-6
    assert len(tr.segments) == 2      # sentence ends split the units
