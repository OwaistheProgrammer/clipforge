"""Trend radar (M16): optional LLM categories for hit titles (one short call per check with hits)."""

from __future__ import annotations

from .models import LlmRadarCategories
from .stages.select import make_llm, prompt_text


def build_prompt(template: str, titles: list[str], categories: list[str]) -> str:
    lines = "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1))
    return template.format(categories=", ".join(categories), titles=lines)


def parse(raw: str, n: int, categories: list[str]) -> list[str]:
    """Category per title; unknown or missing -> 'other'."""
    got = LlmRadarCategories.model_validate_json(raw)
    allowed = {c.lower(): c for c in categories}
    out = ["other"] * n
    for it in got.items:
        if 1 <= it.id <= n:
            out[it.id - 1] = allowed.get(it.category.strip().lower(), "other")
    return out


def categorize(settings, titles: list[str], cfg: dict) -> list[str]:
    fn = make_llm(settings, LlmRadarCategories, settings.pipeline["select"]["timeout_s"])
    return parse(fn(build_prompt(prompt_text(cfg["prompt"]), titles, cfg["category_list"])), len(titles),
                 cfg["category_list"])
