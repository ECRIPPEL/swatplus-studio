"""What SWAT+ Studio writes for its assistant at each question (:class:`StudioContext`).

The assistant's :class:`~swatplus_ai.chat.ChatContext`, read from the open
project: its status (:mod:`.project_status`), its settings on the Run
screen and the app's screens (:mod:`.app_context`), its record
(:mod:`swatplus_studio.project_record`), the SWAT+ names a question uses
and the guide to the screens.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from swatplus_ai.findings import FindingLike

from swatplus_studio.assistant.app_context import (
    lookup_app_guide,
    render_app_screens,
    render_project_settings,
    screen_name,
)
from swatplus_studio.assistant.project_status import (
    documentation_terms,
    project_status,
    render_status,
)
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.project_record import render_for_assistant


@dataclass(frozen=True)
class StudioContext:
    """The context of the project at ``project_path``; ``names`` are its SWAT+ names."""

    project_path: Path
    names: frozenset[str] = frozenset()

    def documentation_terms(self, question: str) -> Sequence[str]:
        return documentation_terms(question, (), self.names)

    def status(
        self, findings: Sequence[FindingLike], evaluation: Sequence[FindingLike]
    ) -> str | None:
        # The findings the Studio gave the session: its own.
        setup = cast(Sequence[Finding], findings)
        outputs = cast(Sequence[Finding], evaluation)
        return render_status(project_status(self.project_path, setup, outputs))

    def settings(self) -> str | None:
        return render_project_settings(self.project_path)

    def record(self) -> str | None:
        return render_for_assistant(self.project_path)

    def app_screens(self) -> str:
        return render_app_screens()

    def screen_name(self, key: str | None) -> str | None:
        return screen_name(key)

    def app_guide(self, topic: str) -> str:
        return lookup_app_guide(topic)


__all__ = ["StudioContext"]
