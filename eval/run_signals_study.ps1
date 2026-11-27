# Signals study 2026-11-27: two select-only runs on the whole golden set.
#  1. select_v3 with heatmap (what YouTube links get from now on)
#  2. select_v2 without heatmap (baseline on 48 videos; stays in the cache for sound-event tests)
$ErrorActionPreference = 'Continue'
$env:PYTHONUNBUFFERED = '1'
Set-Location (Split-Path $PSScriptRoot -Parent)
uv run python eval/fetch.py
uv run python eval/evaluate.py --select-only --use-heatmap --prompt select_v3 --label v3_heat
uv run python eval/evaluate.py --select-only --prompt select_v2 --label v2_big
