"""Small pieces the local server's route modules share (``api/server.py`` and its parts).

No route here: what holds the AI in use and a waiting ChatGPT sign-in, what a
project app was built from, and the answers several routes give alike (a
request that is not JSON, no project open, no observed data).
"""

from __future__ import annotations

import dataclasses
import threading
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse

from swatplus_studio.llm.interface import LLMBackend
from swatplus_studio.project_state import (
    resolve_txtinout_dir,
)


@dataclasses.dataclass
class Llm:
    """The LLM the project apps use; replaced when a key is given in the app."""

    backend: LLMBackend | None
    model: str | None


class SignIn:
    """The ChatGPT sign-in waiting for the browser, if any: setting ``cancel`` stops it."""

    def __init__(self) -> None:
        self.cancel: threading.Event | None = None


@dataclasses.dataclass(frozen=True)
class ProjectSource:
    """What a project app was built from, so a setup check can read it again."""

    path: Path
    observed: Path | None
    calibration: Path | None


def no_project_open(path: str) -> JSONResponse:
    detail = f"{path} needs an open project: open one with POST /api/project/open."
    return JSONResponse(status_code=409, content={"detail": detail})


def json_only(request: Request) -> JSONResponse | None:
    # A JSON body forces a CORS preflight, which this server never grants,
    # so a page from another origin cannot open projects or dialogs here.
    if request.headers.get("content-type", "").startswith("application/json"):
        return None
    return JSONResponse(status_code=415, content={"detail": "send application/json"})


def same_project(a: Path, b: Path) -> bool:
    """Whether two project paths (Editor root or TxtInOut) name the same TxtInOut folder."""

    try:
        return resolve_txtinout_dir(a).resolve() == resolve_txtinout_dir(b).resolve()
    except (OSError, ValueError):
        return False


def no_observed(path: str) -> JSONResponse:
    """501 for an observed-data endpoint of a project without observed data."""
    detail = (
        f"{path} needs observed streamflow: import it on Home, under Observed data"
        " (or start swatplus-studio serve with --observed <folder>)."
    )
    return JSONResponse(status_code=501, content={"detail": detail})
