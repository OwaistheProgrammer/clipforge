"""Tests never read the person's own settings (config/local.toml) or keys (.env)."""

import pytest


@pytest.fixture(autouse=True)
def _no_local_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPFORGE_LOCAL_CONFIG", str(tmp_path / "no-local.toml"))
    monkeypatch.setenv("CLIPFORGE_ENV_FILE", str(tmp_path / "no.env"))
    for k in ("CLIPFORGE_PROFILE", "CLIPFORGE_DATA_DIR"):
        monkeypatch.delenv(k, raising=False)
