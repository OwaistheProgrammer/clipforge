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
    path: str                      # absolute path of the video used for analysis/render
    original: str                  # what the user passed in
    video_id: str | None = None    # for URLs
    title: str | None = None
    converted_to_cfr: bool = False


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


class Candidate(LlmCandidate):
    id: str
    start: float   # computed by code from segment ids
    end: float
    llm_score: int | None = None     # score from the LLM before signals were mixed in (None: added by signals)
    signal_score: int | None = None  # 0-100 from signals (heatmap, audio events)
    signal_reason: str | None = None  # why signals added this moment (kept when the titles stage rewrites reason)
    variants: dict[str, tuple[float, float]] = {}  # short/medium/long (start, end), filled by boundaries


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


class FaceSample(BaseModel):
    t: float
    faces: list[Face]


class Tracks(BaseModel):
    schema_version: int = SCHEMA_VERSION
    sample_fps: float
    analysis_height: int
    dominant_track_id: int | None
    samples: list[FaceSample]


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


class Reframe(BaseModel):
    schema_version: int = SCHEMA_VERSION
    formats: dict[str, FormatPlan]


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


class Results(BaseModel):
    schema_version: int = SCHEMA_VERSION
    job_id: str
    source: str
    language: str | None
    profile: str
    clips: list[ClipResult]
    moments: int = 0            # all moments found (rendered or not)
    overview: str | None = None  # path of the overview page
    warnings: list[str] = []
