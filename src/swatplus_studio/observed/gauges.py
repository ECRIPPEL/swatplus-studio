"""The multisite gauge index (``obs_index.csv``) and BFI targets (``bfi_targets.csv``).

``obs_index.csv`` (HMSCal ``data/obs/``) has one row per gauge. The
shipped example holds these columns: ``source``, ``code``,
``channel_id``, ``channel_position``, ``quality_class``, ``status``,
``interpret_results``, ``obs_file_daily``, ``obs_file_monthly``,
``first_date``, ``last_date``, ``n_total``, ``n_valid``, ``gauge_lat``,
``gauge_lon``, ``gauge_source``, ``channel_lat``, ``channel_lon``.
HMSCal's R code does not read this file; it is the metadata record of
the gauges. Here ``code``, ``channel_id`` and at least one of the two
file columns are required; every other column is optional, and columns
not listed above are kept as text in :attr:`Gauge.extra`. In the example,
``first_date`` / ``last_date`` / ``n_total`` / ``n_valid`` summarise
1985-2024, while the daily files start in 1980: they describe a
period chosen by the author, not the file, and are not checked against it.

``bfi_targets.csv`` (HMSCal ``data/``, read by ``read_bfi_targets()`` in
``R/bfi_eckhardt.R``) holds the observed baseflow index per gauge
channel. Required, as in HMSCal: ``channel_id``, ``bfi``, ``a``,
``bfimax_q9050``; optional: ``gauge_code``, ``area_km2``, ``gauge_lat``,
``gauge_lon``. The targets depend on the period they were computed over
(HMSCal ships ``bfi_targets.csv`` for the calibration decade and
``bfi_targets_1990s.csv`` for validation), and the file does not say
which period that is.

``channel_id`` is the SWAT+ channel number: the ``unit`` column of the
channel output files, which is the 1-based row position in
``chandeg.con`` and equals that row's ``id``. It is not ``gis_id``,
which can differ.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

from swatplus_studio.observed._csv import (
    CsvRow,
    ObservedDataError,
    optional,
    parse_float,
    parse_int,
    parse_iso_date,
    read_csv_table,
)
from swatplus_studio.observed.series import ObservedSeries, Timestep, read_observed_series
from swatplus_studio.parser.inputs.chandeg_con import ChandegCon

if TYPE_CHECKING:
    from swatplus_studio.parser.txtinout import TxtInOutProject

__all__ = [
    "BfiTarget",
    "ChannelCheck",
    "ChannelPosition",
    "ChannelProblem",
    "Gauge",
    "GaugeIndex",
    "channel_name",
    "check_channels",
    "normalize_position",
    "read_bfi_targets",
    "read_gauge_index",
]

INDEX_FILENAME = "obs_index.csv"
BFI_TARGETS_FILENAME = "bfi_targets.csv"

# ``cha073_obs_daily_71498000.csv``: channel number, time step, gauge code.
_OBS_FILENAME = re.compile(r"cha(\d+)_obs_(daily|mon)_(.+)\.csv", re.IGNORECASE)
_CHANNEL_NAME = re.compile(r"cha(\d+)")

_INDEX_COLUMNS: tuple[str, ...] = (
    "source",
    "code",
    "channel_id",
    "channel_position",
    "quality_class",
    "status",
    "interpret_results",
    "obs_file_daily",
    "obs_file_monthly",
    "first_date",
    "last_date",
    "n_total",
    "n_valid",
    "gauge_lat",
    "gauge_lon",
    "gauge_source",
    "channel_lat",
    "channel_lon",
)
_BFI_COLUMNS: tuple[str, ...] = (
    "gauge_code",
    "channel_id",
    "area_km2",
    "gauge_lat",
    "gauge_lon",
    "bfi",
    "a",
    "bfimax_q9050",
)


# Where a gauge sits along its channel (``channel_position``), which sets
# the simulated flow it is compared with: the channel's inflow at its
# start, the mean of inflow and outflow in its middle, its outflow at its
# end. HMSCal's index writes ``inlet``, ``meio`` and ``outlet``.
ChannelPosition = Literal["inlet", "middle", "outlet"]
_POSITIONS: dict[str, ChannelPosition] = {
    "inlet": "inlet",
    "start": "inlet",
    "middle": "middle",
    "mid": "middle",
    "meio": "middle",
    "outlet": "outlet",
    "end": "outlet",
}


def normalize_position(value: str | None) -> ChannelPosition:
    """``inlet``, ``middle`` or ``outlet`` for a ``channel_position`` value; ``outlet`` otherwise."""
    return _POSITIONS.get((value or "").strip().lower(), "outlet")


def channel_name(channel_id: int) -> str:
    """The SWAT+ Editor name of channel ``channel_id``: ``cha`` plus three digits.

    ``channel_name(33) == "cha033"``, the prefix of HMSCal's file names.
    This is the Editor's naming convention; a project's actual names are
    in ``chandeg.con``, see :func:`check_channels`.
    """
    if channel_id < 1:
        raise ValueError(f"channel_id must be >= 1, got {channel_id}")
    return f"cha{channel_id:03d}"


class BfiTarget(BaseModel):
    """Observed baseflow-index target at one gauge channel (one ``bfi_targets.csv`` row)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    channel_id: int
    bfi: float
    """Observed BFI (Eckhardt filter on observed daily flow), in [0, 1]."""
    a: float
    """Recession constant of the Eckhardt filter, in (0, 1)."""
    bfimax: float
    """Eckhardt ``BFImax`` (column ``bfimax_q9050``), in (0, 1]."""
    gauge_code: str | None
    area_km2: float | None
    gauge_lat: float | None
    gauge_lon: float | None
    line_no: int


class Gauge(BaseModel):
    """One gauge of ``obs_index.csv``, with its BFI target when one matches."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    channel_id: int
    daily_file: Path | None
    """Resolved path of the daily file, or ``None`` when the index names none."""
    monthly_file: Path | None
    """Resolved path of the monthly file, or ``None`` when the index names none."""
    source: str | None
    channel_position: str | None
    quality_class: str | None
    status: str | None
    interpret_results: str | None
    first_date: date | None
    last_date: date | None
    n_total: int | None
    n_valid: int | None
    gauge_lat: float | None
    gauge_lon: float | None
    gauge_source: str | None
    channel_lat: float | None
    channel_lon: float | None
    bfi: BfiTarget | None
    extra: dict[str, str]
    """Columns of ``obs_index.csv`` this loader does not know, as text."""
    line_no: int

    @property
    def channel_name(self) -> str:
        """Conventional SWAT+ name of the gauge channel (``cha033``); see :func:`channel_name`."""
        return channel_name(self.channel_id)

    @property
    def position(self) -> ChannelPosition:
        """Where the gauge sits along its channel; ``outlet`` when the index does not say."""
        return normalize_position(self.channel_position)

    def file_for(self, timestep: Timestep) -> Path | None:
        """The gauge's file at ``timestep``, or ``None`` when the index names none."""
        return self.daily_file if timestep == "daily" else self.monthly_file

    def read_series(self, timestep: Timestep) -> ObservedSeries:
        """Read the gauge's daily or monthly file with :func:`read_observed_series`."""
        path = self.file_for(timestep)
        if path is None:
            raise ValueError(f"gauge {self.code} has no {timestep} file in the index")
        return read_observed_series(path, timestep)


class GaugeIndex(BaseModel):
    """Every gauge of an ``obs_index.csv``, plus the BFI targets read with it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_path: Path
    bfi_targets_path: Path | None
    gauges: tuple[Gauge, ...]
    bfi_targets: tuple[BfiTarget, ...]
    """All rows of the BFI targets file, including any whose channel has no gauge here."""

    def by_code(self, code: str) -> Gauge | None:
        """The gauge with ``code``, or ``None``."""
        return next((g for g in self.gauges if g.code == code), None)

    def by_channel(self, channel_id: int) -> Gauge | None:
        """The gauge on channel ``channel_id``, or ``None``."""
        return next((g for g in self.gauges if g.channel_id == channel_id), None)


def _opt_float(row: CsvRow, column: str, path: Path) -> float | None:
    text = optional(row, column)
    return (
        None if text is None else parse_float(text, path=path, line_no=row.line_no, column=column)
    )


def _opt_int(row: CsvRow, column: str, path: Path) -> int | None:
    text = optional(row, column)
    return None if text is None else parse_int(text, path=path, line_no=row.line_no, column=column)


def _opt_date(row: CsvRow, column: str, path: Path) -> date | None:
    text = optional(row, column)
    if text is None:
        return None
    return parse_iso_date(text, path=path, line_no=row.line_no, column=column)


def _channel_id(row: CsvRow, path: Path) -> int:
    value = parse_int(row.values["channel_id"], path=path, line_no=row.line_no, column="channel_id")
    if value < 1:
        raise ObservedDataError(path, row.line_no, f"channel_id {value} must be >= 1")
    return value


def _in_range(
    value: float, low: float, high: float, *, closed: tuple[bool, bool], name: str
) -> str | None:
    ok_low = value >= low if closed[0] else value > low
    ok_high = value <= high if closed[1] else value < high
    if ok_low and ok_high:
        return None
    left = "[" if closed[0] else "("
    right = "]" if closed[1] else ")"
    return f"{name} {value} is outside {left}{low:g}, {high:g}{right}"


def read_bfi_targets(path: Path) -> tuple[BfiTarget, ...]:
    """Read an HMSCal ``bfi_targets.csv``.

    Raises :class:`~swatplus_studio.observed.ObservedDataError` for a missing
    file or required column, a malformed value, ``bfi`` outside [0, 1],
    ``a`` outside (0, 1), ``bfimax_q9050`` outside (0, 1] (the ranges
    for which the Eckhardt filter is defined), or a repeated
    ``channel_id`` (HMSCal looks targets up by channel).
    """
    path = Path(path)
    table = read_csv_table(
        path,
        required=("channel_id", "bfi", "a", "bfimax_q9050"),
        expected="the HMSCal columns channel_id, bfi, a, bfimax_q9050",
    )
    targets: list[BfiTarget] = []
    first_line: dict[int, int] = {}
    for row in table.rows:
        ln = row.line_no
        channel = _channel_id(row, path)
        if channel in first_line:
            raise ObservedDataError(
                path, ln, f"channel_id {channel} repeated (first on line {first_line[channel]})"
            )
        first_line[channel] = ln
        bfi = parse_float(row.values["bfi"], path=path, line_no=ln, column="bfi")
        a = parse_float(row.values["a"], path=path, line_no=ln, column="a")
        bfimax = parse_float(
            row.values["bfimax_q9050"], path=path, line_no=ln, column="bfimax_q9050"
        )
        for problem in (
            _in_range(bfi, 0.0, 1.0, closed=(True, True), name="bfi"),
            _in_range(a, 0.0, 1.0, closed=(False, False), name="a"),
            _in_range(bfimax, 0.0, 1.0, closed=(False, True), name="bfimax_q9050"),
        ):
            if problem is not None:
                raise ObservedDataError(path, ln, problem)
        targets.append(
            BfiTarget(
                channel_id=channel,
                bfi=bfi,
                a=a,
                bfimax=bfimax,
                gauge_code=optional(row, "gauge_code"),
                area_km2=_opt_float(row, "area_km2", path),
                gauge_lat=_opt_float(row, "gauge_lat", path),
                gauge_lon=_opt_float(row, "gauge_lon", path),
                line_no=ln,
            )
        )
    return tuple(targets)


def _find_bfi_targets(index_path: Path) -> Path | None:
    # Next to obs_index.csv (HMSCal reads it from project_path, where the
    # obs files also live), else one level up (HMSCal's data/ + data/obs/).
    for folder in (index_path.parent, index_path.parent.parent):
        candidate = folder / BFI_TARGETS_FILENAME
        if candidate.is_file():
            return candidate
    return None


def _obs_file(
    row: CsvRow,
    column: str,
    timestep: Timestep,
    *,
    path: Path,
    code: str,
    channel: int,
) -> Path | None:
    name = optional(row, column)
    if name is None:
        return None
    ln = row.line_no
    resolved = path.parent / name
    match = _OBS_FILENAME.fullmatch(Path(name).name)
    if match is not None:
        number, kind, file_code = match.groups()
        expected_kind = "daily" if timestep == "daily" else "mon"
        if kind.lower() != expected_kind:
            raise ObservedDataError(
                path, ln, f"{column} {name!r} is named as a {kind} file, not a {timestep} one"
            )
        if int(number) != channel:
            raise ObservedDataError(
                path, ln, f"{column} {name!r} is named for channel {int(number)}, not {channel}"
            )
        if file_code != code:
            raise ObservedDataError(
                path, ln, f"{column} {name!r} is named for gauge {file_code}, not {code}"
            )
    if not resolved.is_file():
        raise ObservedDataError(path, ln, f"{column} {name!r} not found in {path.parent}")
    return resolved


def read_gauge_index(path: Path, *, bfi_targets_path: Path | None = None) -> GaugeIndex:
    """Read ``obs_index.csv`` and the matching ``bfi_targets.csv``.

    ``path`` is the index file or the folder holding ``obs_index.csv``.
    File names in the index are resolved against the index's folder and
    must exist. A name of the HMSCal form ``cha<NNN>_obs_<daily|mon>_<code>.csv``
    must agree with the row's ``channel_id``, ``code`` and column.

    ``bfi_targets_path`` defaults to ``bfi_targets.csv`` next to the
    index, else in its parent folder (HMSCal's ``data/`` layout); no
    targets are read when neither exists. Each target is attached to the
    gauge on its ``channel_id`` (HMSCal's key); when the target also
    gives a ``gauge_code``, it must be that gauge's code.

    Raises :class:`~swatplus_studio.observed.ObservedDataError` for a missing
    file or required column, a malformed value, a repeated ``code`` or
    ``channel_id`` (HMSCal keys gauges by channel), a row without any
    file, a file that is missing or misnamed, or a contradicting target.
    """
    path = Path(path)
    if path.is_dir():
        path = path / INDEX_FILENAME
    table = read_csv_table(
        path,
        required=("code", "channel_id"),
        expected="the obs_index.csv columns code, channel_id, obs_file_daily, obs_file_monthly",
    )
    if "obs_file_daily" not in table.header and "obs_file_monthly" not in table.header:
        raise ObservedDataError(
            path, table.header_line, "header lacks both 'obs_file_daily' and 'obs_file_monthly'"
        )
    if bfi_targets_path is None:
        bfi_targets_path = _find_bfi_targets(path)
    targets = read_bfi_targets(bfi_targets_path) if bfi_targets_path is not None else ()
    by_channel = {t.channel_id: t for t in targets}

    gauges: list[Gauge] = []
    seen_code: dict[str, int] = {}
    seen_channel: dict[int, int] = {}
    for row in table.rows:
        gauges.append(_gauge(row, path, by_channel, bfi_targets_path, seen_code, seen_channel))
    return GaugeIndex(
        source_path=path,
        bfi_targets_path=bfi_targets_path,
        gauges=tuple(gauges),
        bfi_targets=targets,
    )


def _gauge(
    row: CsvRow,
    path: Path,
    targets: dict[int, BfiTarget],
    targets_path: Path | None,
    seen_code: dict[str, int],
    seen_channel: dict[int, int],
) -> Gauge:
    ln = row.line_no
    code = row.values["code"]
    if not code:
        raise ObservedDataError(path, ln, "code is empty")
    if code in seen_code:
        raise ObservedDataError(path, ln, f"code {code} repeated (first on line {seen_code[code]})")
    seen_code[code] = ln
    channel = _channel_id(row, path)
    if channel in seen_channel:
        raise ObservedDataError(
            path,
            ln,
            f"channel_id {channel} repeated (first on line {seen_channel[channel]}); "
            "one gauge per channel",
        )
    seen_channel[channel] = ln

    daily = _obs_file(row, "obs_file_daily", "daily", path=path, code=code, channel=channel)
    monthly = _obs_file(row, "obs_file_monthly", "monthly", path=path, code=code, channel=channel)
    if daily is None and monthly is None:
        raise ObservedDataError(path, ln, f"gauge {code} names neither a daily nor a monthly file")

    target = targets.get(channel)
    if target is not None and target.gauge_code is not None and target.gauge_code != code:
        assert targets_path is not None
        raise ObservedDataError(
            targets_path,
            target.line_no,
            f"channel_id {channel} has gauge_code {target.gauge_code}, "
            f"but {path.name} puts gauge {code} on that channel",
        )

    known = set(_INDEX_COLUMNS)
    return Gauge(
        code=code,
        channel_id=channel,
        daily_file=daily,
        monthly_file=monthly,
        source=optional(row, "source"),
        channel_position=optional(row, "channel_position"),
        quality_class=optional(row, "quality_class"),
        status=optional(row, "status"),
        interpret_results=optional(row, "interpret_results"),
        first_date=_opt_date(row, "first_date", path),
        last_date=_opt_date(row, "last_date", path),
        n_total=_opt_int(row, "n_total", path),
        n_valid=_opt_int(row, "n_valid", path),
        gauge_lat=_opt_float(row, "gauge_lat", path),
        gauge_lon=_opt_float(row, "gauge_lon", path),
        gauge_source=optional(row, "gauge_source"),
        channel_lat=_opt_float(row, "channel_lat", path),
        channel_lon=_opt_float(row, "channel_lon", path),
        bfi=target,
        extra={k: v for k, v in row.values.items() if k not in known},
        line_no=ln,
    )


# --- chandeg.con ---------------------------------------------------------------

ChannelProblemKind = Literal["missing", "id_mismatch", "name_mismatch"]


class ChannelProblem(BaseModel):
    """A gauge whose ``channel_id`` does not map cleanly onto ``chandeg.con``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    gauge_code: str
    channel_id: int
    kind: ChannelProblemKind
    """``missing``: no row at that position; ``id_mismatch``: the row there has
    another ``id``; ``name_mismatch``: the row there is named ``cha<M>`` with M
    different from the id."""
    message: str


class ChannelCheck(BaseModel):
    """Gauge channels resolved against a project's ``chandeg.con``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_path: Path
    """The ``chandeg.con`` checked."""
    names: dict[str, str]
    """Gauge code to channel name, for the gauges without a problem."""
    problems: tuple[ChannelProblem, ...]

    @property
    def ok(self) -> bool:
        """True when every gauge maps onto a ``chandeg.con`` row."""
        return not self.problems


def check_channels(
    gauges: GaugeIndex | Iterable[Gauge], project: TxtInOutProject | ChandegCon
) -> ChannelCheck:
    """Map each gauge's ``channel_id`` to its channel name in ``chandeg.con``.

    SWAT+ output rows identify a channel by ``unit``, its 1-based row
    position in ``chandeg.con``, which equals the row's ``id``. For each
    gauge the row at position ``channel_id`` is looked up; the gauge
    gets that row's ``name`` unless the row is missing, has a different
    ``id``, or is named ``cha<M>`` with M not the id. Those cases are
    reported in :attr:`ChannelCheck.problems`, never guessed.

    Raises ``ValueError`` when ``project`` has no ``chandeg.con``.
    """
    chandeg = project if isinstance(project, ChandegCon) else project.chandeg_con
    if chandeg is None:
        raise ValueError("the project has no chandeg.con; gauge channels cannot be checked")
    gauge_list = gauges.gauges if isinstance(gauges, GaugeIndex) else tuple(gauges)
    rows = chandeg.rows
    where = chandeg.source_path.name
    names: dict[str, str] = {}
    problems: list[ChannelProblem] = []

    def problem(gauge: Gauge, kind: ChannelProblemKind, message: str) -> None:
        problems.append(
            ChannelProblem(
                gauge_code=gauge.code, channel_id=gauge.channel_id, kind=kind, message=message
            )
        )

    for gauge in gauge_list:
        cid = gauge.channel_id
        if cid > len(rows):
            problem(
                gauge,
                "missing",
                f"gauge {gauge.code}: channel_id {cid} is beyond {where}, "
                f"which has {len(rows)} channels",
            )
            continue
        row = rows[cid - 1]
        if row.id != cid:
            problem(
                gauge,
                "id_mismatch",
                f"gauge {gauge.code}: row {cid} of {where} has id {row.id} ({row.name}); "
                "SWAT+ outputs number channels by row position, so ids must run 1..N in order",
            )
            continue
        match = _CHANNEL_NAME.fullmatch(row.name)
        if match is not None and int(match.group(1)) != cid:
            problem(
                gauge,
                "name_mismatch",
                f"gauge {gauge.code}: channel {cid} of {where} is named {row.name}",
            )
            continue
        names[gauge.code] = row.name
    return ChannelCheck(source_path=chandeg.source_path, names=names, problems=tuple(problems))
