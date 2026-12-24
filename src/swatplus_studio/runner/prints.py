"""Output settings of a worker: what each run prints, and the gauge flows it reads back.

A calibration run needs a few series, not the hundreds of megabytes a
project's ``print.prt`` usually asks for. Trimming the prints barely
changes the run time but cuts the disk use about a hundredfold (URU,
2 years: 340 MB to 3 MB), which is what lets several workers run at once.

* :func:`trim_print_prt` keeps only the objects and time steps asked for,
  with csv, ``mgt_out.txt`` and the other optional files off; the warm-up
  (``nyskip``) and the print period stay as the project set them.
* :func:`write_object_prt` asks SWAT+ for the daily total flow of single
  channels (``object.prt`` rows ``sdc <n> tot``, read by
  ``object_read_output.f90``) and names it in ``file.cio`` (``simulation``
  slot 3). Those files hold flow in m3/day and every simulated day, the
  warm-up included (``obj_output.f90``). The total flow is the channel's
  outflow (``channel_sdmorph`` ``flo_out``). For gauges at the start or in
  the middle of their channel it also asks for the channel's daily water
  balance (``sdc <n> cha_fp``), whose first value is the inflow
  (``ch_fp_wb%inflo``, set in ``ch_rtmusk.f90``). The SWAT+ Editor's rev
  61.0.1 executable leaves those files empty; rev 61.0.2 writes them.
* :func:`read_object_flows` reads them back as m3/s from the first printed
  year, at the gauge's position along its channel.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from swatplus_studio.observed.gauges import ChannelPosition

TimeStep = Literal["daily", "monthly", "yearly", "avann"]

OBJECT_PRT: Final = "object.prt"
_STEPS: Final = ("daily", "monthly", "yearly", "avann")
_SECONDS_PER_DAY: Final = 86400.0
_OFF_FLAGS: Final = {
    "csvout": "n",
    "dbout": "n",
    "cdfout": "n",
    "mgtout": "n",
    "hydcon": "n",
    "fdcout": "n",
}


def trim_print_prt(worker: Path, keep: Mapping[str, Collection[TimeStep]]) -> None:
    """Rewrite ``worker/print.prt`` to print only ``keep`` (object name to time steps).

    Unknown time steps and object names absent from the file raise
    :class:`ValueError`. The ``use_obj_lbls`` flag and the row order are kept.
    """
    for name, steps in keep.items():
        bad = sorted(set(steps) - set(_STEPS))
        if bad:
            raise ValueError(f"{name}: unknown time steps {bad}; use {list(_STEPS)}")
    path = Path(worker) / "print.prt"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out: list[str] = []
    seen: set[str] = set()
    in_objects = False
    header: list[str] = []
    for line in lines:
        tokens = line.split()
        if in_objects and tokens:
            name = tokens[0]
            seen.add(name)
            steps = keep.get(name, ())
            out.append(f"{name:<18}" + "".join(f"{'y' if s in steps else 'n':>10}" for s in _STEPS))
            continue
        if tokens and tokens[0] == "objects":
            in_objects = True
        elif header:  # the value row under a csvout or soilout header
            tokens = [_OFF_FLAGS.get(h, t) for h, t in zip(header, tokens, strict=False)]
            line = "  ".join(f"{t:<8}" for t in tokens).rstrip()
        header = tokens if tokens and tokens[0] in ("csvout", "soilout", "crop_yld") else []
        out.append(line)
    missing = sorted(set(keep) - seen)
    if missing:
        raise ValueError(f"{path}: no print.prt objects {missing}")
    path.unlink()
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def set_period(worker: Path, *, first_year: int, last_year: int, warmup_years: int) -> None:
    """Simulate whole years ``first_year`` to ``last_year`` and print after ``warmup_years``.

    Rewrites the value row of ``time.sim`` (``day_start`` and ``day_end``
    0: whole years, ``time_control.f90`` L129-137; the time step is kept)
    and the period row of ``print.prt``: ``nyskip`` and its own print
    period at 0, so the printed years are ``first_year + warmup_years`` to
    ``last_year`` (the print interval is kept).
    """
    if not first_year <= last_year:
        raise ValueError(f"first year {first_year} is after last year {last_year}")
    if not 0 <= warmup_years <= last_year - first_year:
        raise ValueError(
            f"{warmup_years} warm-up years leave nothing to print in {first_year}-{last_year}"
        )
    worker = Path(worker)
    sim = worker / "time.sim"
    lines = sim.read_text(encoding="utf-8", errors="replace").splitlines()
    step = lines[2].split()[4] if len(lines) > 2 and len(lines[2].split()) > 4 else "0"
    lines[2] = f"{0:>10}{first_year:>10}{0:>10}{last_year:>10}{step:>10}"
    sim.unlink()
    sim.write_text("\n".join(lines) + "\n", encoding="utf-8")
    prt = worker / "print.prt"
    lines = prt.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines[:-1]):
        if line.split()[:1] == ["nyskip"]:
            values = lines[i + 1].split()
            values[0] = str(warmup_years)
            values[1:5] = ["0", "0", "0", "0"]  # day_start yrc_start day_end yrc_end: the whole run
            lines[i + 1] = "  ".join(f"{v:<8}" for v in values).rstrip()
            break
    else:
        raise ValueError(f"{prt}: no nyskip row")
    prt.unlink()
    prt.write_text("\n".join(lines) + "\n", encoding="utf-8")


def object_file(channel: int) -> str:
    """The ``object.prt`` output file of a channel, ``cha033_obj.txt`` for 33."""
    return f"cha{channel:03d}_obj.txt"


def inflow_file(channel: int) -> str:
    """The ``object.prt`` water-balance file of a channel (its inflow), ``cha033_fp.txt`` for 33."""
    return f"cha{channel:03d}_fp.txt"


def write_object_prt(
    worker: Path, channels: Sequence[int], *, inflow: Collection[int] = ()
) -> None:
    """Write ``worker/object.prt`` for the daily total flow of ``channels`` (chandeg ids),
    and the daily water balance (``cha_fp``, which holds the inflow) of the ``inflow`` ones.

    ``file.cio`` is rewritten to read it. SWAT+ numbers the rows itself
    from 1 (``ob_out(i)``), so the rows are written in that order.
    """
    worker = Path(worker)
    if len(set(channels)) != len(channels) or any(c < 1 for c in channels):
        raise ValueError(f"channels must be distinct positive chandeg ids: {list(channels)}")
    extra = sorted(set(inflow) - set(channels))
    if extra:
        raise ValueError(f"inflow channels must also be flow channels: {extra}")
    files = [(c, "tot", object_file(c)) for c in channels]
    files += [(c, "cha_fp", inflow_file(c)) for c in channels if c in inflow]
    rows = [f"{i:>4}  sdc  {c:>6}  {kind}  {name}" for i, (c, kind, name) in enumerate(files, 1)]
    target = worker / OBJECT_PRT
    target.unlink(missing_ok=True)
    target.write_text(
        "object.prt: swatplus-ai gauges\nNUMB  OBTYP  OBTYPNO  HYDTYP  FILENAME\n"
        + "\n".join(rows)
        + "\n",
        encoding="utf-8",
    )
    cio = worker / "file.cio"
    lines = cio.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines):
        tokens = line.split()
        if tokens and tokens[0] == "simulation":
            if len(tokens) < 4:
                raise ValueError(f"{cio}: the simulation line has no slot 3")
            tokens[3] = OBJECT_PRT
            lines[i] = "".join(f"{t:<18}" for t in tokens).rstrip()
            break
    else:
        raise ValueError(f"{cio}: no simulation line")
    cio.unlink()
    cio.write_text("\n".join(lines) + "\n", encoding="utf-8")


def first_printed_year(worker: Path) -> int:
    """The first year SWAT+ prints: the ``time.sim`` start year plus ``print.prt`` ``nyskip``,
    or the ``print.prt`` start year (``yrc_start``) when that is later."""
    from swatplus_studio.parser.inputs.print_prt import parse_print_prt
    from swatplus_studio.parser.inputs.time_sim import parse_time_sim

    worker = Path(worker)
    prints = parse_print_prt(worker / "print.prt")
    return max(parse_time_sim(worker / "time.sim").yrc_start + prints.nyskip, prints.yrc_start)


def read_object_flows(
    worker: Path,
    channels: Sequence[int],
    *,
    first_year: int | None = None,
    positions: Mapping[int, ChannelPosition] | None = None,
) -> pd.DataFrame:
    """Daily flow (m3/s) of ``channels`` from ``first_year`` on (default: the first printed year).

    Columns ``date`` (ISO text) and one ``cha<NNN>`` column per channel.
    ``positions`` says where each gauge sits along its channel, as on the
    Evaluation screen: ``outlet`` (the default) reads the channel's
    outflow, ``inlet`` its inflow and ``middle`` the mean of the two; the
    inflow comes from the ``cha_fp`` file of :func:`write_object_prt`.
    """
    if first_year is None:
        first_year = first_printed_year(worker)
    positions = positions or {}
    columns: dict[str, pd.Series] = {}
    for channel in channels:
        position = positions.get(channel, "outlet")
        flows = []
        if position != "inlet":
            flows.append(_daily_m3s(Path(worker) / object_file(channel)))
        if position != "outlet":
            flows.append(_daily_m3s(Path(worker) / inflow_file(channel)))
        columns[f"cha{channel:03d}"] = flows[0] if len(flows) == 1 else (flows[0] + flows[1]) / 2
    if not columns:
        raise ValueError("no channels to read")
    frame = pd.DataFrame(columns).sort_index()
    frame = frame[frame.index.year >= first_year]
    if frame.empty:
        raise ValueError(f"{worker}: no days from {first_year} on (is nyskip longer than the run?)")
    frame.insert(0, "date", frame.index.strftime("%Y-%m-%d"))
    return frame.reset_index(drop=True)


def _daily_m3s(path: Path) -> pd.Series:
    """The first value of each day of an ``object.prt`` file, m3/day to m3/s, by date.

    Rows are ``jday mon day yr``, two text columns (``typ name``, or
    ``name typ`` in a ``cha_fp`` file), then the values: the total flow, or
    the inflow in a ``cha_fp`` file. Values are read by position, since the
    ``cha_fp`` header has one label more than its rows (``dormant``).
    """
    rows = path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]
    if not any(row.strip() for row in rows):
        hint = (
            "; the channel water balance (cha_fp) needs a SWAT+ that writes it "
            "(rev 61.0.2 does, the SWAT+ Editor's rev 61.0.1 does not)"
            if path.name.endswith("_fp.txt")
            else ""
        )
        raise ValueError(f"{path}: SWAT+ wrote no days{hint}")
    data = np.loadtxt(rows, usecols=(1, 2, 3, 6), ndmin=2)
    dates = pd.to_datetime(
        pd.DataFrame({"year": data[:, 2], "month": data[:, 0], "day": data[:, 1]}).astype(int)
    )
    return pd.Series(data[:, 3] / _SECONDS_PER_DAY, index=pd.DatetimeIndex(dates))


__all__ = [
    "OBJECT_PRT",
    "TimeStep",
    "first_printed_year",
    "inflow_file",
    "object_file",
    "read_object_flows",
    "set_period",
    "trim_print_prt",
    "write_object_prt",
]
