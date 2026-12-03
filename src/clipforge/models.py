"""Pydantic models for every JSON file a job writes.

All times are in SOURCE time (seconds from the start of the original video),
except inside ASS/SRT files, which are clip-relative.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1


class StageRecord(BaseModel):
    status: Literal["done", "failed", "retry"] = "done"   # retry: finished, but run again next time
    version: str
    cache_key: str
    outputs: list[str] = []
    device: str | None = None
    duration_s: float = 0.0
    warnings: list[str] = []


class SourceRef(BaseModel):
    kind: Literal["file", "url"]
    value: str
    platform: str | None = None


class Manifest(BaseModel):
    schema_version: int = SCHEMA_VERSION
    job_id: str
    created_at: str
    source: SourceRef
    profile: str
    mode: Literal["A", "B"] = "A"
    stages: dict[str, StageRecord] = {}


# --- ingest / probe ---------------------------------------------------------

class SourceInfo(BaseModel):
    schema_version: int = SCHEMA_VERSION
    path: str                      # mode a: the video used for analysis/render; mode b: the audio-only file
    original: str                  # what the user passed in
    video_id: str | None = None    # for URLs
    title: str | None = None
    converted_to_cfr: bool = False
    # M9 mode b (metadata + audio first, video only in sections). Old source.json files lack these = mode a.
    mode: Literal["a", "b"] = "a"
    url: str | None = None         # mode b: where the sections are downloaded from
    duration_s: float | None = None  # mode b: from the metadata (there is no full video file to probe)
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    has_video: bool | None = None
    format_id: str | None = None   # mode b: yt-dlp format chosen from the metadata, sections use the same


# fields that only mode b writes: mode a source.json files stay byte-identical (their cache keys too)
MODE_B_FIELDS = {"mode", "url", "duration_s", "width", "height", "fps", "has_video", "format_id"}


class Section(BaseModel):
    """A downloaded piece of the source video (mode b). Source time t is at file time t - offset_s."""
    file: str                      # file name inside the job's source/ folder, e.g. sec_01.mp4
    offset_s: float                # REAL source time of the file's first frame (measured, not the requested start)
    duration_s: float              # measured with ffprobe
    requested: tuple[float, float]  # what we asked yt-dlp for (source time)
    method: str = ""               # how offset_s was measured: "xcorr" (audio match) or "ffprobe"
    match: float | None = None     # xcorr: peak correlation 0-1 (low = unsure)
    width: int = 0                 # video size and yt-dlp format of the file: a section that does not fit
    height: int = 0                # the current probe.json / source.json is not used
    format_id: str | None = None

    @property
    def end_s(self) -> float:
        return self.offset_s + self.duration_s


class Sections(BaseModel):
    """sections.json (mode b). Kept apart from source.json so adding sections does not change the cache keys
    of select/titles/critic, which hash source.json."""
    schema_version: int = SCHEMA_VERSION
    url: str
    items: list[Section] = []


class HeatPoint(BaseModel):
    start: float
    end: float
    value: float


class ProbeInfo(BaseModel):
    schema_version: int = SCHEMA_VERSION
    duration_s: float
    width: int
    height: int
    fps: float
    has_audio: bool
    has_video: bool = True
    heatmap: list[HeatPoint] = []


# --- transcript -------------------------------------------------------------

class Word(BaseModel):
    w: str
    start: float
    end: float
    p: float | None = None


class Segment(BaseModel):
    """A sentence/pause unit built from words (not a raw Whisper segment)."""
    id: int
    start: float
    end: float
    text: str
    words: list[Word]


class Transcript(BaseModel):
    schema_version: int = SCHEMA_VERSION
    language: str | None = None
    model: str
    engine: str
    device: str
    segments: list[Segment]


# --- selection --------------------------------------------------------------

class LlmCandidate(BaseModel):
    """Exactly what the LLM must return per clip (validated)."""
    start_seg: int = Field(ge=0)
    end_seg: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=600)
    score: int = Field(ge=0, le=100)
    # select_v4+: peak and rubric (None for older prompts and for moments added by signals)
    peak_seg: int | None = Field(None, ge=0)   # the key moment (punchline, reveal) between start and end
    hook: int | None = Field(None, ge=0, le=10)        # first seconds make you stay
    payoff: int | None = Field(None, ge=0, le=10)      # clear punchline / answer / result
    standalone: int | None = Field(None, ge=0, le=10)  # understandable without the rest of the video
    emotion: int | None = Field(None, ge=0, le=10)     # funny, surprising, moving, controversial


RUBRIC = ("hook", "payoff", "standalone", "emotion")


class LlmStory(BaseModel):
    """select_v5+: a longer story that only works as a whole; code cuts it into parts (Part 1/3 ...)."""
    start_seg: int = Field(ge=0)
    end_seg: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=600)
    score: int = Field(ge=0, le=100)


class LlmSelection(BaseModel):
    candidates: list[LlmCandidate]
    stories: list[LlmStory] = []


class LlmCandidateV4(BaseModel):
    """select_v4 answer: peak and rubric are required (strict schema for Ollama).
    Field order is the order the LLM writes them: rubric before the overall score."""
    start_seg: int = Field(ge=0)
    peak_seg: int = Field(ge=0)
    end_seg: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=600)
    hook: int = Field(ge=0, le=10)
    payoff: int = Field(ge=0, le=10)
    standalone: int = Field(ge=0, le=10)
    emotion: int = Field(ge=0, le=10)
    score: int = Field(ge=0, le=100)


class LlmSelectionV4(BaseModel):
    candidates: list[LlmCandidateV4]


class LlmSelectionV5(BaseModel):
    candidates: list[LlmCandidateV4]
    stories: list[LlmStory]


class LlmTitle(BaseModel):
    """Title and reason the LLM writes for a moment that signals added (titles stage)."""
    id: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=600)


class LlmTitles(BaseModel):
    titles: list[LlmTitle]


class MomentTitle(BaseModel):
    start: float
    end: float
    title: str
    reason: str


class MomentTitles(BaseModel):
    schema_version: int = SCHEMA_VERSION
    items: list[MomentTitle] = []


class LlmCliff(BaseModel):
    id: int
    text: str


class LlmCliffs(BaseModel):
    items: list[LlmCliff]


class Cliffhanger(BaseModel):
    """The teaser line at the end of a story part (M12), keyed by story and part."""
    series_id: str
    part: int
    text: str


class Cliffhangers(BaseModel):
    schema_version: int = SCHEMA_VERSION
    items: list[Cliffhanger] = []


class Candidate(LlmCandidate):
    id: str
    start: float   # computed by code from segment ids
    end: float
    llm_score: int | None = None     # score from the LLM before signals were mixed in (None: added by signals)
    signal_score: int | None = None  # 0-100 from signals (heatmap, audio events)
    signal_reason: str | None = None  # why signals added this moment (kept when the titles stage rewrites reason)
    variants: dict[str, tuple[float, float]] = {}  # short/medium/long (start, end), filled by boundaries


class Content(BaseModel):
    """M21: what kind of video this is (gameplay changes signals, selection and layout), content.json."""
    schema_version: int = SCHEMA_VERSION
    kind: Literal["talk", "gameplay"] = "talk"
    silent: bool = False        # gameplay with (almost) no speech: moments from the signals only
    wpm: float = 0.0            # words per minute in the transcript
    why: str = ""               # shown on the review page (German)


class Signals(BaseModel):
    """Per-second hints about where interesting moments are (all optional)."""
    schema_version: int = SCHEMA_VERSION
    step_s: float = 1.0
    series: dict[str, list[float]] = {}   # e.g. "heat": YouTube most-replayed 0-1


class Story(LlmStory):
    id: str
    start: float
    end: float
    parts: list[tuple[float, float]] = []   # filled by boundaries (sentence-aligned)


class Candidates(BaseModel):
    schema_version: int = SCHEMA_VERSION
    prompt_version: str
    model: str
    fallback_used: bool = False
    candidates: list[Candidate]
    stories: list[Story] = []


class ClipEdit(BaseModel):
    """Per-clip look from the editor (M13): None / empty = as the run options say."""
    style: str | None = None                  # styles/<name>.json
    style_overrides: dict[str, object] = {}   # see review.STYLE_KEYS
    layout: str | None = None                 # auto | crop | blur | black | split | facecam
    crop_x: float | None = None               # crop layouts: fixed horizontal centre 0-1 (instead of following)
    hook: bool | None = None                  # title at the top for the first seconds
    captions: bool | None = None              # burn captions
    cliff_text: str | None = None             # story parts: own teaser line at the end ("" = no card)
    hook_text: str | None = None              # own hook text (None = clip title / packaging headline)
    label_text: str | None = None             # story parts: own "Part 1/3" label ("" = no label)
    cliff_next: str | None = None             # story parts: own second line of the end card ("" = none)
    progress_bar: bool | None = None          # thin bar over the clip on/off


class PlannedClip(BaseModel):
    clip_id: str
    candidate_id: str
    start: float
    end: float
    title: str
    reason: str
    score: int
    variant: str = "medium"           # short | medium | long (see [variants] in config/pipeline.toml)
    peak: float | None = None         # source time of the key moment, if the LLM named one
    series_id: str | None = None      # story id when this clip is one part of a story
    part: int | None = None           # 1-based part number
    parts: int | None = None          # number of parts of the story
    status: Literal["proposed", "accepted", "rejected", "edited", "needs_review"] = "proposed"
    origin: Literal["ai", "user"] = "ai"
    edit: ClipEdit | None = Field(default=None, exclude=True)   # editor settings from review.json (not saved)


class Plan(BaseModel):
    schema_version: int = SCHEMA_VERSION
    clips: list[PlannedClip]


# --- per clip ---------------------------------------------------------------

class Face(BaseModel):
    x: float  # normalized 0-1, top-left
    y: float
    w: float
    h: float
    score: float
    track_id: int = -1
    mouth: float | None = None   # mouth motion since the previous sample (mean grey change, None = unknown)


class FaceSample(BaseModel):
    t: float
    faces: list[Face]
    cut: bool = False            # a scene cut happened right before this sample (track VERSION 5)
    change: float = 0.0          # colour change of the whole picture since the last sample, 0-1 (VERSION 6)


class Tracks(BaseModel):
    schema_version: int = SCHEMA_VERSION
    sample_fps: float
    analysis_height: int
    dominant_track_id: int | None
    samples: list[FaceSample]


class SpeakerTurn(BaseModel):
    start: float                 # source time
    end: float
    voice: int                   # voice cluster of the diarization
    face_x: float | None = None  # where the face of that voice sits (centre x 0-1, None = not matched)


class Speakers(BaseModel):
    """M18: who talks when (clips/<id>/speakers.json); empty turns + note when not used."""
    schema_version: int = SCHEMA_VERSION
    turns: list[SpeakerTurn] = Field(default_factory=list)
    voices: int = 0
    note: str | None = None


class OcrHit(BaseModel):
    t: float
    text: str
    y0: float  # normalized box
    y1: float
    x0: float
    x1: float
    match: float  # share of characters that match the transcript


class BurnedSubs(BaseModel):
    """Subtitles already burned into the source, found by OCR (normalized source coordinates)."""
    schema_version: int = SCHEMA_VERSION
    detected: bool
    frames: int
    frames_with_subs: int
    y0: float | None = None
    y1: float | None = None
    x0: float | None = None
    x1: float | None = None
    hits: list[OcrHit] = []


class Keyframe(BaseModel):
    t: float
    cx: float  # normalized crop center
    cy: float
    zoom: float = 1.0


class Panel(BaseModel):
    """One stacked part of a split layout: a source region (pixels) shown full width, out_h pixels high."""
    x: int
    y: int
    w: int
    h: int
    out_h: int


class FormatPlan(BaseModel):
    # face_center/center: the region fills the output (crop)
    # blur/black: the region is fitted inside the output on a blurred copy / black bars
    # split: two speakers stacked (top/bottom), facecam: webcam on top, gameplay below (see panels)
    layout: Literal["face_center", "center", "blur", "black", "split", "facecam"]
    out_w: int
    out_h: int
    crop_w: int   # shown source region in source pixels
    crop_h: int
    keyframes: list[Keyframe]
    burned_subs_action: str = "none"   # what was done with burned-in subtitles
    caption_center_y: float | None = None  # output y (0-1) for our captions, None = style default
    add_captions: bool = True
    panels: list[Panel] = []                 # split/facecam only, top to bottom
    zoom: list[tuple[float, float]] = []     # crop only: (start, end) clip-relative seconds of a punch-in zoom
    zoom_factor: float = 1.0
    zoom_anchor_y: float = 0.4               # zoom centre height in the output (0 top, 1 bottom)
    note: str | None = None                  # why a chosen layout (split/facecam) was not used, for the editor
    # split per shot: stacked only in these clip-relative (start, end) ranges, the alt plan (crop/blur) elsewhere
    split_ranges: list[tuple[float, float]] = []
    alt: FormatPlan | None = None


class Reframe(BaseModel):
    schema_version: int = SCHEMA_VERSION
    formats: dict[str, FormatPlan]


# --- quality (M8) -------------------------------------------------------------

class QcCheck(BaseModel):
    """One technical check of a finished clip."""
    name: str                      # length | start_mid_word | end_mid_word | silence | loudness | black_frames
                                   # | face_in_frame | captions_safe_zone
    passed: bool
    value: float | None = None     # measured value (seconds, LUFS, share ...)
    limit: str | None = None       # human readable limit, e.g. "-14 +-2 LUFS"
    detail: str = ""
    fix: str | None = None         # what code can change: trim_start | trim_end | extend_end | None (nothing)
    fix_s: float | None = None     # suggested new source time for that fix


class QcTech(BaseModel):
    """Technical checks of one clip (one format: the first output format)."""
    schema_version: int = SCHEMA_VERSION
    clip_id: str
    fmt: str
    start: float
    end: float
    checks: list[QcCheck]

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


class LlmCritique(BaseModel):
    """What the strict critic LLM returns for one clip. It picks sentence ids, code computes times."""
    id: int = Field(ge=0)                       # clip number in the prompt
    verdict: Literal["ok", "fix", "reject"]
    issues: list[str] = []                      # short problems, e.g. "ends before the punchline"
    start_seg: int | None = Field(None, ge=0)   # better first sentence (only with verdict fix)
    end_seg: int | None = Field(None, ge=0)     # better last sentence (only with verdict fix)
    hook: int = Field(ge=0, le=10)              # sub-scores 0-10 of the clip as it is now
    emotion: int = Field(ge=0, le=10)
    standalone: int = Field(ge=0, le=10)
    payoff: int = Field(ge=0, le=10)
    trend: int = Field(ge=0, le=10)
    start_change: Literal["earlier", "later", "keep"] | None = None   # critic_v2+: direction first
    end_change: Literal["earlier", "later", "keep"] | None = None


class LlmCritiques(BaseModel):
    clips: list[LlmCritique]


class LlmCritiqueV2(BaseModel):
    """critic_v2 answer (strict schema). Field order = writing order: look at each edge first, then judge."""
    id: int = Field(ge=0)
    start_change: Literal["earlier", "later", "keep"]
    start_seg: int | None = Field(..., ge=0)     # required (null allowed): Ollama leaves optional fields out
    end_change: Literal["earlier", "later", "keep"]
    end_seg: int | None = Field(..., ge=0)
    verdict: Literal["ok", "fix", "reject"]
    issues: list[str]
    hook: int = Field(ge=0, le=10)
    emotion: int = Field(ge=0, le=10)
    standalone: int = Field(ge=0, le=10)
    payoff: int = Field(ge=0, le=10)
    trend: int = Field(ge=0, le=10)


class LlmCritiquesV2(BaseModel):
    clips: list[LlmCritiqueV2]


class Critique(BaseModel):
    verdict: Literal["ok", "fix", "reject", "skipped"]
    issues: list[str] = []
    start: float | None = None     # new source times when the critic asked for a fix (computed by code)
    end: float | None = None
    parts: dict[str, int] = {}     # critic sub-scores 0-10


class Critiques(BaseModel):
    """qc/critic_r<n>.json: the critic's answer of one round, per clip id."""
    schema_version: int = SCHEMA_VERSION
    items: dict[str, Critique] = {}


class ClipScore(BaseModel):
    """score.json: sub-scores 0-10 and a weighted total 0-100 (weights in [score] of config/pipeline.toml)."""
    total: int
    weights_version: str
    parts: dict[str, float]        # hook, emotion, standalone, payoff, pace_length, trend, audio_visual
    reason: str = ""


class QcRound(BaseModel):
    round: int
    start: float
    end: float
    status: Literal["pass", "fix", "needs_review"]
    checks: list[QcCheck]
    critic: Critique


class ClipQc(BaseModel):
    """qc.json of one clip: every round, the final times and status, the score."""
    schema_version: int = SCHEMA_VERSION
    clip_id: str
    status: Literal["pass", "needs_review"]
    start: float
    end: float
    rounds: list[QcRound]
    score: ClipScore | None = None
    key: str = ""                  # finished clip + settings; same key on the next run = reuse, no new rounds
    critic_keys: list[str] = []    # per round: what the critic saw (text, times, failed checks), M13: a new
                                   # look (colour, crop) renders the video again but needs no new critic call


class ClipFix(BaseModel):
    clip_id: str
    orig_start: float              # times from plan.json the fix was made for (a new plan = fix no longer valid)
    orig_end: float
    start: float
    end: float
    round: int
    why: str


class QcFixes(BaseModel):
    """qc/fixes.json: clip times changed by quality rounds (plan.json from boundaries stays unchanged)."""
    schema_version: int = SCHEMA_VERSION
    fixes: dict[str, ClipFix] = {}


class ClipReview(BaseModel):
    """What a person decided in the review UI (M10). Counts only while the clip belongs to the same moment."""
    candidate_id: str
    ai_start: float | None = None     # plan times when the decision was made: a new plan with other times
    ai_end: float | None = None       # for this clip id means another moment, the decision no longer counts
    review: Literal["proposed", "accepted", "rejected"] = "proposed"
    start: float | None = None        # own times (source time), None = keep the AI times
    end: float | None = None
    title: str | None = None
    added: bool = False               # a moment the AI did not render, added by the person
    reason: str = ""                  # only for added clips
    score: int = 0
    peak: float | None = None
    edit: ClipEdit = ClipEdit()        # editor settings (M13)


class Review(BaseModel):
    """review.json: decisions and corrections from the review UI, applied on top of plan.json."""
    schema_version: int = SCHEMA_VERSION
    clips: dict[str, ClipReview] = {}
    words: dict[str, str] = {}        # word start "%.3f" -> corrected text ("" = leave the word out)


class LlmPost(BaseModel):
    """One post per clip (postcopy_v2); the texts per platform are cut from it in code."""
    id: int
    hook: str = ""
    title: str = ""
    caption: str = ""
    short: str = ""
    tags: list[str] = []


class LlmPosts(BaseModel):
    posts: list[LlmPost]


class PostCopy(BaseModel):
    title: str = ""
    description: str = ""
    tags: list[str] = []
    source: str = "llm"              # llm | fallback


class ClipPosts(BaseModel):
    start: float
    end: float
    title: str
    posts: dict[str, PostCopy] = {}


class PostCopies(BaseModel):
    schema_version: int = SCHEMA_VERSION
    items: dict[str, ClipPosts] = {}     # clip id -> posts


class ClipResult(BaseModel):
    clip_id: str
    title: str
    reason: str
    score: int
    start: float
    end: float
    duration_s: float
    video: str                       # first format
    videos: dict[str, str] = {}      # format -> file
    srt: str
    layout: str
    layouts: dict[str, str] = {}
    burned_subs: str = "none"
    series_id: str | None = None
    part: int | None = None
    parts: int | None = None
    status: str = "pass"             # pass | needs_review (M8 quality check)
    qc_issues: list[str] = []        # failed checks and critic issues
    score_parts: dict[str, float] = {}
    review: str = "proposed"         # proposed | accepted (review UI, M10)
    words_key: str = ""              # word corrections inside the clip when it was rendered
    platforms: dict[str, str] = {}   # platform name -> file for it (M11, only when platforms are chosen)
    edit_key: str = ""               # editor settings of the clip when it was rendered (M13)
    platform_issues: list[str] = []  # too long / too big for a chosen platform
    posts: dict[str, PostCopy] = {}  # platform -> post text (posting kit)
    covers: dict[str, str] = {}      # platform -> cover image file


class Results(BaseModel):
    schema_version: int = SCHEMA_VERSION
    job_id: str
    source: str
    language: str | None
    profile: str
    clips: list[ClipResult]
    moments: int = 0            # all moments found (rendered or not)
    overview: str | None = None  # path of the overview page
    kits: dict[str, str] = {}    # platform -> export/posting/<platform> (older jobs: export/kit_<platform>.zip)
    collection: dict | None = None   # best-of video: {"title", "video", "videos", "chapters", "duration_s"}
    warnings: list[str] = []


class LlmRadarCategory(BaseModel):
    id: int
    category: str


class LlmRadarCategories(BaseModel):
    """LLM answer of the trend radar (M16): one category per video title."""
    items: list[LlmRadarCategory]
