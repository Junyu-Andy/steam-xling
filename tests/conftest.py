"""Shared pytest fixtures: redirect data paths to per-test tmp dirs."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point every config-driven path at tmp_path. Tests must not touch real data/."""
    monkeypatch.setenv("STEAM_XLING_DB_PATH", str(tmp_path / "test.sqlite"))
    monkeypatch.setenv("STEAM_XLING_RAW_DIR", str(tmp_path / "raw"))
    monkeypatch.setenv("STEAM_XLING_EXPORT_DIR", str(tmp_path / "exports"))
    monkeypatch.setenv("STEAM_XLING_CONTACT_EMAIL", "test@example.invalid")
    # Salt is needed by the export path; tests can set it explicitly if they care.
    monkeypatch.setenv("STEAMID_HMAC_SALT", "0" * 64)
    yield tmp_path
