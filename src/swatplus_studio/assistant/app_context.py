"""What the chat knows of SWAT+ Studio itself: its screens, and the project's settings on them.

:func:`render_app_guide` describes the screens (``app_guide.md``) with the
Run screen's model options taken from
:data:`~swatplus_studio.runner.model_options.OPTIONS`, so the guide offers the
choices the screen offers. :func:`render_project_settings` reads what the
project has now: the model options, what the chosen ones need that the
project lacks, the period and the outputs printed. It reads small files
only, so the chat reads it again for every question and follows the
changes made on the Run screen.
"""

from __future__ import annotations

import logging
import re
from functools import cache
from importlib.resources import files
from pathlib import Path

from swatplus_studio.runner.model_options import (
    OPTIONS,
    Choice,
    Need,
    read_model_options,
    unmet,
)
from swatplus_studio.runner.project_run import RunSetup, read_run_setup

_LOG = logging.getLogger(__name__)

_GUIDE_RESOURCE = "app_guide.md"
_STEPS = ("daily", "monthly", "yearly", "avann")


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith(".") else f"{text}."


def _render_need(need: Need) -> str:
    if need.kind == "note":
        return _sentence(need.text)
    if need.kind == "file":
        return _sentence(f"Needs {need.file}: {need.text}")
    return _sentence(f"Needs {need.text}")


def _render_choice(choice: Choice) -> str:
    needs = " ".join(_render_need(n) for n in choice.needs)
    return f"  - {choice.value}: {choice.label}" + (f". {needs}" if needs else "")


@cache
def render_app_guide() -> str:
    """The screens of SWAT+ Studio, with the Run screen's model options and their choices."""
    options = "\n".join(
        f"- **{o.label}** ({o.group}; writes {o.where}): {o.text}\n"
        + "\n".join(_render_choice(c) for c in o.choices)
        for o in OPTIONS
    )
    template = (
        files("swatplus_studio.assistant").joinpath(_GUIDE_RESOURCE).read_text(encoding="utf-8")
    )
    return template.replace("{{MODEL_OPTIONS}}", options)


_OPTIONS_HEADING = "### Model options"


# The screens a question may be asked on: their key (from the UI) and name.
CHAT_SCREENS: dict[str, str] = {
    "home": "Home (the project overview)",
    "setup": "Setup Check",
    "run": "Run",
    "sensitivity": "Sensitivity analysis (under Run)",
    "calibration": "Calibration",
    "validation": "Validation",
    "evaluation": "Evaluation",
}


def screen_name(key: str | None) -> str | None:
    """The name of the screen ``key`` (a :data:`CHAT_SCREENS` key); None for any other."""
    return CHAT_SCREENS.get(key) if key else None


def render_app_screens() -> str:
    """The guide's screens only, without the model options and what the carbon cycle reads.

    The assistant gets this with every question; the rest it looks up
    (:func:`lookup_app_guide`).
    """
    return render_app_guide().split(_OPTIONS_HEADING)[0].rstrip()


@cache
def app_guide_topics() -> dict[str, str]:
    """The guide by topic: each screen (and its pages), each model option, the carbon cycle."""
    guide = render_app_guide()
    screens, _, rest = guide.partition(_OPTIONS_HEADING)
    topics: dict[str, str] = {}
    blocks = re.split(r"(?m)^(?=- \*\*)", screens)
    for block in blocks:
        name = re.match(r"- \*\*(.+?)\*\*", block)
        if name:
            topics[name.group(1)] = block.strip()
            for page in re.findall(r"(?m)^  - \*\*(.+?)\*\*", block):
                topics.setdefault(page, block.strip())
    options, _, carbon = rest.partition("### What the carbon cycle reads")
    for block in re.split(r"(?m)^(?=- \*\*)", options):
        name = re.match(r"- \*\*(.+?)\*\*", block)
        if name:
            topics[name.group(1)] = f"Run SWAT+, step 3 (Model options):\n{block.strip()}"
    if carbon.strip():
        topics["Carbon cycle"] = f"What the carbon cycle reads:{carbon.rstrip()}"
    return topics


def lookup_app_guide(topic: str) -> str:
    """The guide's parts on ``topic`` (a screen, a page or a model option), else the topics."""
    topics = app_guide_topics()
    wanted = " ".join(topic.lower().split())
    found = [text for name, text in topics.items() if name.lower() == wanted]
    if not found:
        found = [
            text
            for name, text in topics.items()
            if wanted and (wanted in name.lower() or name.lower() in wanted)
        ]
    if not found:
        words = set(re.findall(r"[a-z0-9+]{3,}", wanted))
        found = [
            text
            for name, text in topics.items()
            if words & set(re.findall(r"[a-z0-9+]{3,}", name.lower()))
        ]
    if not found:
        return f"No part of the app guide on {topic!r}. Topics: {', '.join(topics)}."
    return "\n\n".join(dict.fromkeys(found[:3]))


def _period(setup: RunSetup) -> str:
    step = "daily" if setup.step <= 1 else f"{setup.step} steps a day"
    years = "year" if setup.warmup_years == 1 else "years"
    return (
        f"Period: {setup.start.isoformat()} to {setup.end.isoformat()}, "
        f"{setup.warmup_years} warm-up {years}, {step} time step."
    )


def _outputs(setup: RunSetup) -> str:
    printed = [
        f"{o.name} ({', '.join(s for s in _STEPS if getattr(o, s))})"
        for o in setup.outputs
        if any(getattr(o, s) for s in _STEPS)
    ]
    if not printed:
        return "Outputs printed (print.prt): none."
    return f"Outputs printed (print.prt; every other row is off): {', '.join(printed)}."


def render_project_settings(txtinout: Path) -> str:
    """What the project has now on the Run screen: model options, their needs, period, outputs."""
    txtinout = Path(txtinout)
    lines: list[str] = []
    setup: RunSetup | None = None
    try:
        setup = read_run_setup(txtinout)
    except (OSError, ValueError) as exc:
        _LOG.debug("no run setup for the chat", exc_info=True)
        lines.append(
            f"Period and outputs: unknown (time.sim or print.prt could not be read: {exc})."
        )
    if not (txtinout / "codes.bsn").is_file():
        lines.append("Model options: unknown (the project has no codes.bsn).")
    else:
        try:
            values = read_model_options(txtinout)
            lines.append("Model options now (Run SWAT+, step 3):")
            for option in OPTIONS:
                value = values[option.key]
                label = next((c.label for c in option.choices if c.value == value), None)
                shown = f"{label} ({value})" if label else f"{value}, none of the screen's choices"
                lines.append(f"- {option.label}: {shown}")
            needs = unmet(
                txtinout,
                {o.key: values[o.key] for o in OPTIONS},
                step=None if setup is None else setup.step,
            )
            lines.append(
                "What these choices need that the project lacks: "
                + (" ".join(needs) if needs else "nothing.")
            )
        except (OSError, ValueError) as exc:
            _LOG.debug("no model options for the chat", exc_info=True)
            lines.append(
                f"Model options: unknown (codes.bsn or file.cio could not be read: {exc})."
            )
    if setup is not None:
        lines.append(_period(setup))
        lines.append(_outputs(setup))
    lines.extend(_rule_changes(txtinout))
    return "\n".join(lines)


def _rule_changes(txtinout: Path) -> list[str]:
    """The Setup Check rules the project turned off or whose thresholds it changed; none if none."""
    from swatplus_studio.diagnostics.engine import DiagnosticEngine
    from swatplus_studio.diagnostics.rule_settings import describe_changes, read_rule_settings

    settings = read_rule_settings(txtinout)
    if settings.empty:
        return []
    return describe_changes(DiagnosticEngine.from_builtin_rules().rules, settings)


__all__ = [
    "CHAT_SCREENS",
    "render_app_guide",
    "render_app_screens",
    "render_project_settings",
    "screen_name",
]
