"""The model options of the Run screen: SWAT+ switches of ``codes.bsn``, ``codes.sft`` and ``file.cio``.

Checked against the SWAT+ 61.0.2.61 source:

* ``codes.bsn``: ``basin_read_cc.f90`` reads the value line list-directed
  into ``bsn_cc``, so a value counts by its position, whatever the header
  calls it (the SWAT+ Toolbox labels position 24, ``qual2e``, as
  ``i_fpwet``). The positions used here are the ones of the
  ``basin_control_codes`` type (``basin_module.f90``).
* ``codes.sft`` (``calsoft_read_codes.f90``): soft calibration of the
  water balance (``a`` every component, ``b`` baseflow and total runoff),
  plant growth and upland sediment (``calsoft_control.f90``); its other
  codes are left as they are.
* ``file.cio``: the atmospheric deposition file (``climate`` line, read by
  ``cli_read_atmodep.f90``, nothing when ``null``), the PET file list
  (``pet.cli``) and the soft calibration files (``chg`` line).

:func:`option_views` gives each option's value and choices, with what a
choice needs that the project lacks; :func:`unmet` lists those needs for
the chosen values; :func:`write_model_options` writes the choices, keeping
each file as it was first in ``swatplusai/run/original/``.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

from swatplus_ai.project_state import project_state_dir

__all__ = [
    "OPTIONS",
    "Choice",
    "Need",
    "Option",
    "option_views",
    "precipitation_steps",
    "read_model_options",
    "unmet",
    "write_model_options",
]

NeedKind = Literal["file", "condition", "subdaily", "note"]


@dataclass(frozen=True)
class Need:
    """What a choice needs: a file of the TxtInOut, a condition, a sub-daily step, or a note."""

    kind: NeedKind
    text: str
    file: str | None = None


@dataclass(frozen=True)
class Choice:
    value: str
    label: str
    needs: tuple[Need, ...] = ()


@dataclass(frozen=True)
class Option:
    key: str
    group: str
    label: str
    text: str  # what it does
    where: str  # the file and value it writes
    choices: tuple[Choice, ...]
    default: str = "0"


# codes.bsn value positions (basin_control_codes, basin_module.f90; 0 and 1 are file names).
_BSN: Final = {
    "pet": 2,
    "crack": 4,
    "rte_cha": 7,
    "nostress": 10,
    "carbon": 13,
    "lapse": 14,
    "tiledrain": 17,
    "wtable": 18,
    "soil_p": 19,
    "gampt": 20,
    "qual2e": 23,
}
# codes.sft value positions (soft_calibration_codes, calibration_data_module.f90).
_SFT: Final = {"soft_hyd": 0, "soft_plt": 2, "soft_sed": 3}
_SFT_HEADER: Final = ("hyd", "landscape", "plnt", "sed", "nut", "ch_sed", "ch_nut", "res")
# file.cio slots after the line's label (input_file_module.f90).
_CLIMATE_PET: Final = 2
_CLIMATE_ATMO: Final = 8
_CHG: Final = {
    "codes.sft": 2,
    "wb_parms.sft": 3,
    "water_balance.sft": 4,
    "plant_parms.sft": 7,
    "plant_gro.sft": 8,
}
_SOFT_FILES: Final = {
    "soft_hyd": ("water_balance.sft", "wb_parms.sft"),
    "soft_sed": ("water_balance.sft", "wb_parms.sft"),
    "soft_plt": ("plant_parms.sft", "plant_gro.sft"),
}
_RUN_DIR: Final = "run"

_OFF_ON = (Choice("0", "Off"), Choice("1", "On"))

OPTIONS: Final[tuple[Option, ...]] = (
    Option(
        "gampt",
        "Water",
        "Surface runoff",
        "How rainfall becomes surface runoff in the HRUs.",
        "codes.bsn gampt",
        (
            Choice("0", "Curve number"),
            Choice(
                "1",
                "Green-Ampt infiltration",
                (
                    Need(
                        "subdaily",
                        "a sub-daily time step (Period) with sub-daily precipitation: Green-Ampt "
                        "reads the rainfall of each step of the day",
                    ),
                ),
            ),
        ),
    ),
    Option(
        "pet",
        "Water",
        "Potential ET",
        "The potential evapotranspiration method.",
        "codes.bsn pet",
        (
            Choice(
                "0",
                "Priestley-Taylor",
                (
                    Need(
                        "note",
                        "Uses solar radiation; a station without it takes the weather generator's.",
                    ),
                ),
            ),
            Choice(
                "1",
                "Penman-Monteith",
                (
                    Need(
                        "note",
                        "Uses solar radiation, humidity and wind; a station without them takes "
                        "the weather generator's.",
                    ),
                ),
            ),
            Choice("2", "Hargreaves", (Need("note", "Uses the temperature only."),)),
            Choice(
                "3",
                "Read from files",
                (
                    Need("file", "the list of PET files (file.cio climate line)", "pet.cli"),
                    Need(
                        "condition", "weather stations that name a PET file (weather-sta.cli pet)"
                    ),
                ),
            ),
        ),
    ),
    Option(
        "crack",
        "Water",
        "Crack flow",
        "Water that flows through soil cracks.",
        "codes.bsn crack",
        _OFF_ON,
    ),
    Option(
        "lapse",
        "Water",
        "Elevation lapse",
        "Adjusts precipitation and temperature for the elevation of each HRU against its station.",
        "codes.bsn lapse",
        _OFF_ON,
    ),
    Option(
        "tiledrain",
        "Water",
        "Tile drainage",
        "The equation of tile flow, in HRUs with tile drains.",
        "codes.bsn tiledrain",
        (Choice("0", "Drawdown days"), Choice("1", "DRAINMOD")),
    ),
    Option(
        "wtable",
        "Water",
        "Water table",
        "How the depth of the shallow water table is computed.",
        "codes.bsn wtable",
        (Choice("0", "Original routine"), Choice("1", "DRAINMOD routine")),
    ),
    Option(
        "carbon",
        "Plants and soil",
        "Soil carbon model",
        "The soil carbon model. The Century carbon outputs print only with Century on.",
        "codes.bsn carbon",
        (
            Choice("0", "Static soil carbon"),
            Choice("1", "C-FARM, one carbon pool"),
            Choice(
                "2",
                "Century",
                (
                    Need(
                        "note",
                        "carb_coefs.cbn is optional: without it SWAT+ uses its own coefficients. "
                        "Tick the HRU carbon rows in Outputs to print to get the carbon files.",
                        "carb_coefs.cbn",
                    ),
                ),
            ),
        ),
    ),
    Option(
        "nostress",
        "Plants and soil",
        "Plant stress",
        "Which stresses limit plant growth.",
        "codes.bsn nostress",
        (
            Choice("0", "All stresses"),
            Choice("1", "No plant stress"),
            Choice("2", "No nutrient stress"),
        ),
    ),
    Option(
        "soil_p",
        "Plants and soil",
        "Soil phosphorus model",
        "The soil P model. SWAT+ 61.0.2.61 does not use this option yet.",
        "codes.bsn soil_p",
        (Choice("0", "Original"), Choice("1", "Vadas and White (2010)")),
    ),
    Option(
        "rte_cha",
        "Channels",
        "Channel routing",
        "How water is routed through the channels.",
        "codes.bsn rte_cha",
        (Choice("0", "Variable storage"), Choice("1", "Muskingum")),
    ),
    Option(
        "qual2e",
        "Channels",
        "In-stream nutrients",
        "How nutrients change in the channels.",
        "codes.bsn qual2e (24th value)",
        (Choice("0", "QUAL2E"), Choice("1", "Simplified")),
    ),
    Option(
        "atmodep",
        "Climate",
        "Atmospheric deposition",
        "Nitrogen deposited from the air with rain and as dry deposition.",
        "file.cio climate: atmodep.cli",
        (
            Choice("off", "Off"),
            Choice(
                "on",
                "On",
                (
                    Need("file", "the deposition stations and their data", "atmodep.cli"),
                    Need(
                        "condition",
                        "weather stations that name a deposition station (weather-sta.cli "
                        "atmo_dep)",
                    ),
                ),
            ),
        ),
        default="off",
    ),
    Option(
        "soft_hyd",
        "Soft calibration",
        "Water balance",
        "SWAT+ adjusts the HRU parameters to the water balance targets of each land use.",
        "codes.sft hyd",
        (
            Choice("n", "Off"),
            Choice(
                "a",
                "All components",
                (
                    Need(
                        "file",
                        "the water balance targets by region and land use",
                        "water_balance.sft",
                    ),
                    Need("file", "the parameters soft calibration may change", "wb_parms.sft"),
                ),
            ),
            Choice(
                "b",
                "Baseflow and total runoff",
                (
                    Need(
                        "file",
                        "the water balance targets by region and land use",
                        "water_balance.sft",
                    ),
                    Need("file", "the parameters soft calibration may change", "wb_parms.sft"),
                ),
            ),
        ),
        default="n",
    ),
    Option(
        "soft_plt",
        "Soft calibration",
        "Plant growth",
        "SWAT+ adjusts plant parameters to the plant growth targets.",
        "codes.sft plnt",
        (
            Choice("n", "Off"),
            Choice(
                "y",
                "On",
                (
                    Need(
                        "file",
                        "the plant parameters soft calibration may change",
                        "plant_parms.sft",
                    ),
                    Need("file", "the plant growth targets by region", "plant_gro.sft"),
                ),
            ),
        ),
        default="n",
    ),
    Option(
        "soft_sed",
        "Soft calibration",
        "Upland sediment",
        "SWAT+ adjusts the HRU parameters to the sediment yield targets of each land use.",
        "codes.sft sed",
        (
            Choice("n", "Off"),
            Choice(
                "y",
                "On",
                (
                    Need(
                        "file", "the sediment targets by region and land use", "water_balance.sft"
                    ),
                    Need("file", "the parameters soft calibration may change", "wb_parms.sft"),
                ),
            ),
        ),
        default="n",
    ),
)
_BY_KEY: Final = {o.key: o for o in OPTIONS}


# --- reading ---------------------------------------------------------------------------------


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _cio_line(txtinout: Path, label: str) -> list[str] | None:
    path = txtinout / "file.cio"
    if not path.is_file():
        return None
    for line in _lines(path):
        tokens = line.split()
        if tokens and tokens[0] == label:
            return tokens[1:]
    return None


def _value_line(path: Path) -> list[str] | None:
    if not path.is_file():
        return None
    lines = _lines(path)
    return lines[2].split() if len(lines) > 2 else None


def read_model_options(txtinout: Path) -> dict[str, str]:
    """The value of each option in the project (the SWAT+ default where a file lacks it)."""
    txtinout = Path(txtinout)
    values = {o.key: o.default for o in OPTIONS}
    bsn = _value_line(txtinout / "codes.bsn")
    for key, position in _BSN.items():
        if bsn is not None and position < len(bsn):
            values[key] = bsn[position]
    climate = _cio_line(txtinout, "climate") or []
    atmo = climate[_CLIMATE_ATMO] if len(climate) > _CLIMATE_ATMO else "null"
    values["atmodep"] = "off" if atmo.lower() == "null" else "on"
    chg = _cio_line(txtinout, "chg") or []
    sft_name = chg[_CHG["codes.sft"]] if len(chg) > _CHG["codes.sft"] else "null"
    sft = None if sft_name.lower() == "null" else _value_line(txtinout / sft_name)
    for key, position in _SFT.items():
        if sft is not None and position < len(sft):
            values[key] = sft[position].lower()
    if values["soft_hyd"] == "y":  # SWAT+ does baseflow and total runoff for any value but a
        values["soft_hyd"] = "b"
    return values


def _choices(option: Option, current: str) -> tuple[Choice, ...]:
    """The option's choices, with the project's own value when it is none of them."""
    if any(c.value == current for c in option.choices):
        return option.choices
    return (*option.choices, Choice(current, f"{current} (as in the file)"))


def _stations(txtinout: Path) -> list[dict[str, str]]:
    path = txtinout / "weather-sta.cli"
    if not path.is_file():
        return []
    lines = _lines(path)
    if len(lines) < 2:
        return []
    header = lines[1].split()
    return [dict(zip(header, line.split(), strict=False)) for line in lines[2:] if line.strip()]


def _named(stations: list[dict[str, str]], column: str) -> int:
    return sum(1 for s in stations if s.get(column, "null").lower() not in ("null", "sim", ""))


def precipitation_steps(txtinout: Path) -> dict[str, int]:
    """The ``tstep`` of each measured precipitation file the stations use (0: daily)."""
    txtinout = Path(txtinout)
    steps: dict[str, int] = {}
    for station in _stations(txtinout):
        name = station.get("pcp", "null")
        if name.lower() in ("null", "sim", "") or name in steps:
            continue
        values = _value_line(txtinout / name)
        if values is None:
            continue  # a file the project lacks: the setup check reports it
        try:
            steps[name] = int(values[1]) if values and len(values) > 1 else 0
        except ValueError:
            steps[name] = 0
    return steps


def _met(txtinout: Path, option: str, need: Need, stations: list[dict[str, str]]) -> bool:
    if need.kind == "file":
        return need.file is not None and (txtinout / need.file).is_file()
    if need.kind == "condition":
        column = "pet" if option == "pet" else "atmo_dep"
        return _named(stations, column) > 0
    return True  # notes; the sub-daily step is checked against the chosen step


def option_views(txtinout: Path) -> list[dict[str, object]]:
    """Each option with its value and choices; each need says whether the project meets it."""
    txtinout = Path(txtinout)
    values = read_model_options(txtinout)
    stations = _stations(txtinout)
    views: list[dict[str, object]] = []
    for option in OPTIONS:
        views.append(
            {
                "key": option.key,
                "group": option.group,
                "label": option.label,
                "text": option.text,
                "where": option.where,
                "value": values[option.key],
                "choices": [
                    {
                        "value": c.value,
                        "label": c.label,
                        "needs": [
                            {
                                "kind": n.kind,
                                "text": n.text,
                                "file": n.file,
                                "met": _met(txtinout, option.key, n, stations),
                            }
                            for n in c.needs
                        ],
                    }
                    for c in _choices(option, values[option.key])
                ],
            }
        )
    return views


def unmet(txtinout: Path, chosen: Mapping[str, str], *, step: int | None = None) -> list[str]:
    """What the chosen values need that the project lacks, in words (empty: they can run).

    With ``step`` (the ``time.sim`` steps a day, 0 or 1 daily), the needs of
    a sub-daily step are checked too: Green-Ampt wants one, and a sub-daily
    step wants every measured precipitation file at that step
    (``cli_pmeas.f90``: "the precip time step has to be the same as time%step").
    """
    txtinout = Path(txtinout)
    stations = _stations(txtinout)
    current = read_model_options(txtinout)
    problems: list[str] = []
    for key, value in chosen.items():
        option = _BY_KEY.get(key)
        if option is None:
            raise ValueError(f"unknown model option {key!r}")
        choice = next((c for c in _choices(option, current[key]) if c.value == value), None)
        if choice is None:
            known = ", ".join(c.value for c in option.choices)
            raise ValueError(f"{option.label}: {value!r} is not one of {known}")
        for need in choice.needs:
            if need.kind == "subdaily":
                if step is not None and step <= 1:
                    problems.append(f"{option.label} ({choice.label}) needs {need.text}.")
            elif need.kind != "note" and not _met(txtinout, key, need, stations):
                what = need.file or need.text
                problems.append(f"{option.label} ({choice.label}) needs {what}.")
    if step is not None and step > 1:
        daily = [f for f, s in precipitation_steps(txtinout).items() if s != step]
        if daily:
            problems.append(
                f"A time step of {step} a day needs precipitation files with the same step "
                f"(tstep {step}); {len(daily)} are not: {', '.join(daily[:5])}"
                + (" ..." if len(daily) > 5 else "")
            )
    return problems


# --- writing ---------------------------------------------------------------------------------


def _keep_original(txtinout: Path, name: str) -> None:
    source = txtinout / name
    original = project_state_dir(txtinout) / _RUN_DIR / "original" / name
    if source.is_file() and not original.exists():
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, original)


def _replace_tokens(line: str, changes: Mapping[int, str]) -> str:
    """``line`` with the tokens at some positions replaced, the blanks between them kept."""
    parts = re.split(r"(\s+)", line)
    index = -1
    for i, part in enumerate(parts):
        if part and not part.isspace():
            index += 1
            if index in changes:
                parts[i] = changes[index]
    if index < max(changes, default=-1):
        raise ValueError(f"the line has {index + 1} values, position {max(changes) + 1} is missing")
    return "".join(parts)


def _write_cio(txtinout: Path, label: str, slots: Mapping[int, str]) -> None:
    path = txtinout / "file.cio"
    lines = _lines(path)
    for i, line in enumerate(lines):
        tokens = line.split()
        if tokens and tokens[0] == label:
            values = tokens[1:]
            while len(values) <= max(slots):
                values.append("null")
            for slot, name in slots.items():
                values[slot] = name
            lines[i] = "".join(f"{t:<18}" for t in [label, *values]).rstrip()
            break
    else:
        raise ValueError(f"{path}: no {label} line")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@dataclass
class _Plan:
    bsn: dict[int, str] = field(default_factory=dict)
    sft: dict[int, str] = field(default_factory=dict)
    climate: dict[int, str] = field(default_factory=dict)
    chg: dict[int, str] = field(default_factory=dict)


def write_model_options(txtinout: Path, chosen: Mapping[str, str]) -> None:
    """Write the options that differ from the project's, keeping the files as they were first.

    Raises ``ValueError`` for an unknown option or value, and for a choice
    whose files the project lacks (see :func:`unmet`; the step is not
    checked here).
    """
    txtinout = Path(txtinout)
    current = read_model_options(txtinout)
    missing = unmet(txtinout, chosen)
    if missing:
        raise ValueError(" ".join(missing))
    plan = _Plan()
    for key, value in chosen.items():
        if current.get(key) == value:
            continue
        if key in _BSN:
            plan.bsn[_BSN[key]] = value
            if key == "pet" and value == "3":
                plan.climate[_CLIMATE_PET] = "pet.cli"
        elif key in _SFT:
            plan.sft[_SFT[key]] = value
            if value != "n":
                for name in _SOFT_FILES[key]:
                    plan.chg[_CHG[name]] = name
        elif key == "atmodep":
            plan.climate[_CLIMATE_ATMO] = "atmodep.cli" if value == "on" else "null"
    if plan.bsn:
        _keep_original(txtinout, "codes.bsn")
        path = txtinout / "codes.bsn"
        lines = _lines(path)
        if len(lines) < 3:
            raise ValueError(f"{path}: no value line")
        lines[2] = _replace_tokens(lines[2], plan.bsn)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if plan.sft:
        chg = _cio_line(txtinout, "chg") or []
        named = chg[_CHG["codes.sft"]] if len(chg) > _CHG["codes.sft"] else "null"
        name = "codes.sft" if named.lower() == "null" else named
        plan.chg[_CHG["codes.sft"]] = name
        _keep_original(txtinout, name)
        path = txtinout / name
        if path.is_file():
            lines = _lines(path)
        else:
            lines = [
                "codes.sft: written by SWAT+ai",
                "".join(f"{h:<14}" for h in _SFT_HEADER).rstrip(),
                "".join(f"{'n':<14}" for _ in _SFT_HEADER).rstrip(),
            ]
        lines[2] = _replace_tokens(lines[2], plan.sft)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if plan.climate or plan.chg:
        _keep_original(txtinout, "file.cio")
        if plan.climate:
            _write_cio(txtinout, "climate", plan.climate)
        if plan.chg:
            _write_cio(txtinout, "chg", plan.chg)
