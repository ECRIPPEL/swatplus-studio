"""Shared fixtures for the observed-data tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def mini_dir() -> Path:
    """Synthetic HMSCal layout: ``bfi_targets.csv`` and ``chandeg.con`` above ``obs/``."""
    return FIXTURES_DIR / "hmscal_mini"


@pytest.fixture(scope="session")
def mini_obs(mini_dir: Path) -> Path:
    """The ``obs/`` folder of the synthetic layout (holds ``obs_index.csv``)."""
    return mini_dir / "obs"


@pytest.fixture
def write_csv(tmp_path: Path) -> Callable[..., Path]:
    """Write ``lines`` to ``tmp_path / name``; ``newline`` and ``bom`` mimic other writers."""

    def _write(
        name: str,
        *lines: str,
        newline: str = "\n",
        bom: bool = False,
        encoding: str = "utf-8",
    ) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = (newline.join(lines) + newline).encode(encoding)
        path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)
        return path

    return _write
