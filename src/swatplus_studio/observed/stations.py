"""Observed streamflow stations from one long CSV, paired with the model's channels.

The input is the table many download tools give: one row per station and
day, the station's own data repeated on each row::

    station_id,station_name,lat,lon,drainage_area_km2,...,date,flow_m3s,...

Column names are matched without case, with a few common spellings
(:data:`_COLUMNS`); only the station, the date and the flow are required.
Each station is paired with a channel of ``chandeg.con`` by its
coordinates and, when the file gives it, its drainage area: among the
channels within ``max_km`` the one whose ``area`` (the drainage area,
hectares) is closest to the station's, within ``area_tol``; with no
drainage area, the nearest channel. When no channel that close fits, a
channel within ``far_km`` whose drainage area is within ``far_area_tol``
(tighter) is taken and marked ``area_far``: on a large river the channel's
coordinates (its centroid) can lie several kilometres from a gauge on it.
The pairing can be changed by hand.

A file can also hold one station's series alone, two columns ``Date,Flow``
(m³/s), daily or monthly: :func:`peek_flow_csv` says which kind a file is
and guesses its time step, and :func:`read_flow_series` reads it as the
station the user pairs with a channel by hand.

:func:`write_gauge_index` writes the paired stations in the multisite
layout :func:`~swatplus_studio.observed.read_gauge_index` reads
(``obs_index.csv`` plus a daily and a monthly ``Date,Flow`` file per
gauge; a monthly series gets the monthly file only), so the gauge fits,
the hydrographs, the evaluation rules and the calibration use them
unchanged. :func:`write_pairings` keeps the stations,
their daily flows and their pairing, so a pairing changed by hand is
written again without reading the source (:func:`read_saved_flow`).
:func:`merge_flows` adds the stations of an import to those kept, so a
second file or download does not drop the first.
Weather Extractor downloads are read by
:mod:`swatplus_studio.observed.weather_extractor`.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict

from swatplus_studio.observed._csv import ObservedDataError
from swatplus_studio.observed.gauges import INDEX_FILENAME, ChannelPosition
from swatplus_studio.parser.inputs.chandeg_con import ChandegCon, ChandegConRow

__all__ = [
    "FlowStep",
    "Pairing",
    "Station",
    "StationFlow",
    "merge_flows",
    "pair_stations",
    "peek_flow_csv",
    "read_flow_series",
    "read_pairings",
    "read_saved_flow",
    "read_station_flow",
    "write_gauge_index",
    "write_pairings",
]

FlowStep = Literal["daily", "monthly"]

# Accepted spellings of each column (lower case); the first match wins.
_COLUMNS: dict[str, tuple[str, ...]] = {
    "station": ("station_id", "station", "site_no", "code", "gauge", "id"),
    "name": ("station_name", "name", "site_name", "station_nm"),
    "lat": ("lat", "latitude", "dec_lat_va", "gauge_lat"),
    "lon": ("lon", "longitude", "lng", "dec_long_va", "gauge_lon"),
    "area": ("drainage_area_km2", "area_km2", "drainage_area", "drain_area_km2"),
    "date": ("date", "datetime", "day"),
    "flow": ("flow_m3s", "flow", "discharge_m3s", "q_m3s", "value"),
}
_REQUIRED = ("station", "date", "flow")

# Pairing defaults, as in the modeller's outlet finder: a channel within
# 2 km of the station whose drainage area is within 25 % of the station's.
DEFAULT_MAX_KM = 2.0
DEFAULT_AREA_TOL = 0.25
# Farther channels, for gauges on large rivers: within 10 km, area within 10 %.
DEFAULT_FAR_KM = 10.0
DEFAULT_FAR_AREA_TOL = 0.10

PAIRINGS_FILENAME = "stations.json"
SAVED_FLOW_FILENAME = "stations_daily.csv"

# "duplicate": the channel went to another station (one station per channel);
# "excluded": the user left the station out.
# "area_far": paired by drainage area with a channel beyond max_km (check it).
MatchStatus = Literal[
    "area", "area_far", "distance", "unmatched", "manual", "duplicate", "excluded"
]


class Station(BaseModel):
    """One observed station: its code, name, location, drainage area and record."""

    model_config = ConfigDict(frozen=True)

    code: str
    name: str | None
    lat: float | None
    lon: float | None
    area_km2: float | None
    first_date: date
    last_date: date
    n_days: int
    # The dataset the daily series came from (a Weather Extractor download),
    # e.g. "Streamflow (00060), daily mean"; None for a flow CSV.
    series: str | None = None
    # The file or download the station was imported from (its name), and
    # whether its series is monthly; set when stations of several imports
    # are kept together (:func:`merge_flows`).
    source: str | None = None
    monthly: bool = False


class StationFlow(BaseModel):
    """The stations of a file and their flows (m³/s), one row per station and day.

    With ``timestep`` monthly the rows are months instead, dated at the
    month's end (a monthly ``Date,Flow`` file); the frame keeps its name.
    Stations of several imports kept together say their own source and
    step (:attr:`Station.source`, :attr:`Station.monthly`).
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    source_path: Path
    stations: tuple[Station, ...]
    daily: pd.DataFrame  # columns: station, date (datetime64), flow (float)
    timestep: FlowStep = "daily"

    def is_monthly(self, station: Station) -> bool:
        """Whether ``station``'s series is monthly (month-end rows)."""
        return self.timestep == "monthly" or station.monthly

    def source_of(self, station: Station) -> str:
        """The name of the file or download ``station`` came from."""
        return station.source or self.source_path.name


class Pairing(BaseModel):
    """The channel a station is compared with, and how it was chosen."""

    model_config = ConfigDict(frozen=True)

    station: str
    channel_id: int | None
    channel_name: str | None
    distance_km: float | None
    area_ratio: float | None  # channel drainage area / station drainage area
    status: MatchStatus
    # Where the station sits along the channel: its simulated flow is the
    # channel's flo_in (inlet), their mean (middle) or flo_out (outlet).
    position: ChannelPosition = "outlet"


def _column(header: Sequence[str], key: str) -> str | None:
    lowered = {h.strip().lower(): h for h in header}
    for name in _COLUMNS[key]:
        if name in lowered:
            return lowered[name]
    return None


def read_station_flow(path: Path) -> StationFlow:
    """Read a long ``station, date, flow`` CSV (with optional station metadata columns)."""
    with path.open(newline="", encoding="utf-8-sig") as fh:
        header = next(csv.reader(fh), [])
    columns = {key: _column(header, key) for key in _COLUMNS}
    missing = [key for key in _REQUIRED if columns[key] is None]
    if missing:
        wanted = "; ".join(f"{key}: one of {', '.join(_COLUMNS[key])}" for key in missing)
        raise ObservedDataError(path, 1, f"no column for {wanted}")
    usecols = [c for c in columns.values() if c is not None]
    frame = pd.read_csv(
        path, usecols=usecols, dtype={columns["station"]: str}, encoding="utf-8-sig"
    )
    rename = {c: key for key, c in columns.items() if c is not None}
    frame = frame.rename(columns=rename)
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["flow"] = pd.to_numeric(frame["flow"], errors="coerce")
    frame = frame.dropna(subset=["station", "date"])
    if frame.empty:
        raise ObservedDataError(path, 0, "no rows with a station and a date")

    stations: list[Station] = []
    for code, rows in frame.groupby("station", sort=True):
        valid = rows.dropna(subset=["flow"])
        first = rows.iloc[0]
        stations.append(
            Station(
                code=str(code),
                name=_text(first.get("name")),
                lat=_number(first.get("lat")),
                lon=_number(first.get("lon")),
                area_km2=_number(first.get("area")),
                first_date=rows["date"].min().date(),
                last_date=rows["date"].max().date(),
                n_days=len(valid),
            )
        )
    daily = frame[["station", "date", "flow"]].sort_values(["station", "date"])
    return StationFlow(
        source_path=path, stations=tuple(stations), daily=daily.reset_index(drop=True)
    )


_YEAR_LAST = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{4}")


def _read_dates(values: pd.Series) -> pd.Series:
    """Dates as flow CSVs write them: year first (1993-01-31, 1993/1/31, 1993/1,
    1993-01), month and year (01/1993), or day first with the year last
    (31/01/1993: the day comes first, as in Brazilian records)."""
    text = values.astype(str).str.strip()
    sample = next((v for v in text if v and v.lower() != "nan"), "")
    day_first = bool(_YEAR_LAST.fullmatch(sample))
    return pd.to_datetime(text, errors="coerce", dayfirst=day_first, format="mixed")


def _two_columns(header: Sequence[str]) -> tuple[str, str] | None:
    """The date and flow columns of a one-station file, by name, else its first two."""
    date_col, flow_col = _column(header, "date"), _column(header, "flow")
    if date_col and flow_col:
        return date_col, flow_col
    if len(header) == 2:
        return header[0], header[1]
    return None


def peek_flow_csv(path: Path) -> dict[str, object]:
    """What a flow CSV holds, before it is read: its kind, period and likely time step.

    ``kind`` is ``stations`` for a long file with a station column (read by
    :func:`read_station_flow`) and ``series`` for one station's ``Date,Flow``
    (read by :func:`read_flow_series`); ``timestep`` is the step its dates
    suggest (``daily`` or ``monthly``), None when they do not say.
    """
    with path.open(newline="", encoding="utf-8-sig") as fh:
        header = next(csv.reader(fh), [])
    if _column(header, "station") is not None:
        return {"kind": "stations", "columns": header}
    columns = _two_columns(header)
    if columns is None:
        wanted = "two columns, Date and Flow (m³/s), or a station column for several stations"
        raise ObservedDataError(path, 1, f"no column for the date and the flow: {wanted}")
    frame = pd.read_csv(path, usecols=list(columns), dtype=str, encoding="utf-8-sig")
    dates = _read_dates(frame[columns[0]]).dropna().sort_values()
    if dates.empty:
        raise ObservedDataError(path, 2, f"no date could be read in column {columns[0]!r}")
    gaps = dates.diff().dt.days.dropna()
    step: FlowStep | None = None
    if not gaps.empty:
        typical = float(gaps.median())
        step = "daily" if typical <= 1.5 else "monthly" if 27 <= typical <= 32 else None
    return {
        "kind": "series",
        "columns": header,
        "rows": len(frame),
        "first": dates.iloc[0].date().isoformat(),
        "last": dates.iloc[-1].date().isoformat(),
        "timestep": step,
    }


def read_flow_series(path: Path, *, timestep: FlowStep, code: str | None = None) -> StationFlow:
    """Read one station's ``Date,Flow`` CSV (m³/s), daily or monthly.

    The station is named ``code`` (by default the file's name). Monthly
    values are dated at the month's end, whatever day the file gives.
    Negative flows (such as -99, a common missing-value mark) count as
    missing; a date given twice is an error.
    """
    with path.open(newline="", encoding="utf-8-sig") as fh:
        header = next(csv.reader(fh), [])
    columns = _two_columns(header)
    if columns is None:
        raise ObservedDataError(path, 1, "no column for the date and the flow (Date,Flow)")
    frame = pd.read_csv(path, usecols=list(columns), dtype=str, encoding="utf-8-sig")
    dates = _read_dates(frame[columns[0]])
    flow = pd.to_numeric(frame[columns[1]], errors="coerce")
    series = pd.DataFrame({"date": dates, "flow": flow.where(flow >= 0)}).dropna(subset=["date"])
    if series.empty:
        raise ObservedDataError(path, 2, f"no date could be read in column {columns[0]!r}")
    if timestep == "monthly":
        series["date"] = series["date"] + pd.offsets.MonthEnd(0)
    twice = series["date"][series["date"].duplicated()]
    if not twice.empty:
        when = twice.iloc[0].date().isoformat()
        step = "month" if timestep == "monthly" else "day"
        raise ObservedDataError(
            path, 0, f"the {step} {when} is given twice: is the time step right?"
        )
    name = code or path.stem
    station_code = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:40] or "station"
    series = series.sort_values("date").assign(station=station_code)
    valid = series.dropna(subset=["flow"])
    station = Station(
        code=station_code,
        name=path.stem,
        lat=None,
        lon=None,
        area_km2=None,
        first_date=series["date"].min().date(),
        last_date=series["date"].max().date(),
        n_days=len(valid),
        series=f"{timestep} mean (flow CSV)",
    )
    return StationFlow(
        source_path=path,
        stations=(station,),
        daily=series[["station", "date", "flow"]].reset_index(drop=True),
        timestep=timestep,
    )


def _text(value: object) -> str | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip()
    return text or None


def _number(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine, mean Earth radius 6371 km)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def pair_stations(
    stations: Sequence[Station],
    chandeg: ChandegCon,
    *,
    max_km: float = DEFAULT_MAX_KM,
    area_tol: float = DEFAULT_AREA_TOL,
    far_km: float = DEFAULT_FAR_KM,
    far_area_tol: float = DEFAULT_FAR_AREA_TOL,
    manual: dict[str, int] | None = None,
    positions: dict[str, ChannelPosition] | None = None,
    excluded: Iterable[str] = (),
) -> tuple[Pairing, ...]:
    """Pair each station with a channel; ``manual`` (station -> channel id) wins.

    A channel takes one station: a manual choice keeps it, otherwise the
    station whose drainage area is closest (then the nearest); the others
    are ``duplicate`` and stay out of the gauge index. ``excluded``
    stations get no channel. ``positions`` (station -> position along the
    channel) is kept on each pairing; ``outlet`` when not given.
    """
    left_out = set(excluded)
    channels = {row.id: row for row in chandeg.rows}
    pairs: list[Pairing] = []
    for station in stations:
        if station.code in left_out:
            pairs.append(
                Pairing(
                    station=station.code,
                    channel_id=None,
                    channel_name=None,
                    distance_km=None,
                    area_ratio=None,
                    status="excluded",
                )
            )
            continue
        chosen = (manual or {}).get(station.code)
        if chosen is not None and chosen in channels:
            pairs.append(_pair(station, channels[chosen], "manual"))
            continue
        if station.lat is None or station.lon is None:
            pairs.append(
                Pairing(
                    station=station.code,
                    channel_id=None,
                    channel_name=None,
                    distance_km=None,
                    area_ratio=None,
                    status="unmatched",
                )
            )
            continue
        around = [
            (_distance_km(station.lat, station.lon, row.lat, row.lon), row) for row in chandeg.rows
        ]
        near = [(d, row) for d, row in around if d <= max_km]
        if station.area_km2 and station.area_km2 > 0:
            area = station.area_km2
            fits = _fitting(near, area, area_tol)
            if fits:
                _, _, row = min(fits, key=lambda item: (item[0], item[1]))
                pairs.append(_pair(station, row, "area"))
                continue
            beyond = [(d, row) for d, row in around if max_km < d <= far_km]
            farther = _fitting(beyond, area, far_area_tol)
            if farther:
                _, _, row = min(farther, key=lambda item: (item[0], item[1]))
                pairs.append(_pair(station, row, "area_far"))
                continue
            pairs.append(
                Pairing(
                    station=station.code,
                    channel_id=None,
                    channel_name=None,
                    distance_km=None,
                    area_ratio=None,
                    status="unmatched",
                )
            )
            continue
        if near:
            _, row = min(near, key=lambda item: item[0])
            pairs.append(_pair(station, row, "distance"))
        else:
            pairs.append(
                Pairing(
                    station=station.code,
                    channel_id=None,
                    channel_name=None,
                    distance_km=None,
                    area_ratio=None,
                    status="unmatched",
                )
            )
    where = positions or {}
    return tuple(
        pair.model_copy(update={"position": where[pair.station]}) if pair.station in where else pair
        for pair in _one_per_channel(pairs)
    )


def _fitting(
    candidates: Sequence[tuple[float, ChandegConRow]], area_km2: float, tol: float
) -> list[tuple[float, float, ChandegConRow]]:
    """The channels whose drainage area is within ``tol`` of ``area_km2``: (log ratio, km, row)."""
    return [
        (abs(math.log(row.area / 100.0 / area_km2)), d, row)
        for d, row in candidates
        if row.area > 0 and abs(row.area / 100.0 / area_km2 - 1) <= tol
    ]


def _one_per_channel(pairs: Sequence[Pairing]) -> tuple[Pairing, ...]:
    def rank(pair: Pairing) -> tuple[int, float, float]:
        closeness = abs(math.log(pair.area_ratio)) if pair.area_ratio else math.inf
        return (0 if pair.status == "manual" else 1, closeness, pair.distance_km or math.inf)

    keep: dict[int, Pairing] = {}
    for pair in pairs:
        if pair.channel_id is None:
            continue
        held = keep.get(pair.channel_id)
        if held is None or rank(pair) < rank(held):
            keep[pair.channel_id] = pair
    return tuple(
        pair
        if pair.channel_id is None or keep[pair.channel_id] is pair
        else pair.model_copy(update={"status": "duplicate", "channel_id": None})
        for pair in pairs
    )


def _pair(station: Station, row: object, status: MatchStatus) -> Pairing:
    from swatplus_studio.parser.inputs.chandeg_con import ChandegConRow

    assert isinstance(row, ChandegConRow)
    distance = (
        round(_distance_km(station.lat, station.lon, row.lat, row.lon), 2)
        if station.lat is not None and station.lon is not None
        else None
    )
    ratio = (
        round(row.area / 100.0 / station.area_km2, 3)
        if station.area_km2 and station.area_km2 > 0 and row.area > 0
        else None
    )
    return Pairing(
        station=station.code,
        channel_id=row.id,
        channel_name=row.name,
        distance_km=distance,
        area_ratio=ratio,
        status=status,
    )


def merge_flows(kept: StationFlow | None, new: StationFlow) -> StationFlow:
    """The stations of ``kept`` and ``new`` together: an import adds to what is there.

    A station of ``new`` whose code is kept already replaces it (its series
    read again); the others stay as they were. Each station says the
    source and the step it came with, so a monthly ``Date,Flow`` file and a
    daily download can be kept together. ``kept`` None: ``new`` alone.
    """

    def own(flow: StationFlow) -> list[Station]:
        return [
            s.model_copy(update={"source": flow.source_of(s), "monthly": flow.is_monthly(s)})
            for s in flow.stations
        ]

    added = own(new)
    codes = {s.code for s in added}
    stations = [s for s in (own(kept) if kept is not None else []) if s.code not in codes]
    frames = [new.daily]
    if kept is not None and stations:
        stay = {s.code for s in stations}
        frames.insert(0, kept.daily[kept.daily["station"].isin(stay)])
    daily = pd.concat(frames, ignore_index=True)
    return StationFlow(
        source_path=new.source_path, stations=(*stations, *added), daily=daily, timestep="daily"
    )


def write_gauge_index(folder: Path, flow: StationFlow, pairs: Sequence[Pairing]) -> Path:
    """Write the paired stations as ``obs_index.csv`` plus daily and monthly files.

    Monthly values are the mean of the month's valid days, dated at the
    month end (the multisite layout's convention); a monthly series gets
    its monthly file only. Stations without a
    channel are left out of the index. Returns the folder.
    """
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("cha*_obs_*.csv"):
        old.unlink()
    by_code = {s.code: s for s in flow.stations}
    rows: list[dict[str, object]] = []
    for pair in pairs:
        if pair.channel_id is None:
            continue
        station = by_code[pair.station]
        series = flow.daily[flow.daily["station"] == pair.station].set_index("date")["flow"]
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in pair.station)
        daily_name = f"cha{pair.channel_id:03d}_obs_daily_{safe}.csv"
        monthly_name = f"cha{pair.channel_id:03d}_obs_mon_{safe}.csv"
        if not flow.is_monthly(station):
            _write_series(folder / daily_name, series)
        else:
            daily_name = ""  # a monthly series has no daily file
        monthly = series.resample("ME").mean()
        _write_series(folder / monthly_name, monthly)
        rows.append(
            {
                "source": flow.source_of(station),
                "code": pair.station,
                "channel_id": pair.channel_id,
                "channel_position": pair.position,
                "obs_file_daily": daily_name,
                "obs_file_monthly": monthly_name,
                "first_date": station.first_date.isoformat(),
                "last_date": station.last_date.isoformat(),
                "n_valid": station.n_days,
                "gauge_lat": "" if station.lat is None else station.lat,
                "gauge_lon": "" if station.lon is None else station.lon,
                "station_name": station.name or "",
                "area_km2": "" if station.area_km2 is None else station.area_km2,
                "match": pair.status,
            }
        )
    columns = [
        "source", "code", "channel_id", "channel_position", "obs_file_daily", "obs_file_monthly",
        "first_date",
        "last_date", "n_valid", "gauge_lat", "gauge_lon", "station_name", "area_km2", "match",
    ]  # fmt: skip
    with (folder / INDEX_FILENAME).open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    return folder


def _write_series(path: Path, series: pd.Series) -> None:
    lines = ["Date,Flow"]
    for when, value in series.items():
        flow = "NA" if pd.isna(value) else f"{float(value):.4f}"
        lines.append(f"{pd.Timestamp(when).date().isoformat()},{flow}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_pairings(folder: Path, flow: StationFlow, pairs: Sequence[Pairing]) -> Path:
    """Keep the source, the stations, their daily flows and their pairing.

    ``stations.json`` holds the source, the stations and the pairing;
    ``stations_daily.csv`` the daily flows of every station (``station,
    date, flow``), paired or not.
    """
    folder.mkdir(parents=True, exist_ok=True)
    saved = flow.daily.assign(date=flow.daily["date"].dt.strftime("%Y-%m-%d"))
    saved.to_csv(folder / SAVED_FLOW_FILENAME, index=False, float_format="%.6g")
    record = {
        "source": str(flow.source_path),
        "timestep": flow.timestep,
        "stations": [s.model_dump(mode="json") for s in flow.stations],
        "pairings": [p.model_dump(mode="json") for p in pairs],
    }
    path = folder / PAIRINGS_FILENAME
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return path


def read_pairings(folder: Path) -> tuple[Path, tuple[Station, ...], tuple[Pairing, ...]] | None:
    """The saved source, stations and pairings, or None when there are none."""
    try:
        record = json.loads((folder / PAIRINGS_FILENAME).read_text(encoding="utf-8"))
        return (
            Path(record["source"]),
            tuple(Station.model_validate(s) for s in record["stations"]),
            tuple(Pairing.model_validate(p) for p in record["pairings"]),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_saved_flow(folder: Path) -> StationFlow | None:
    """The stations and daily flows :func:`write_pairings` kept, or None."""
    saved = read_pairings(folder)
    if saved is None:
        return None
    source, stations, _ = saved
    try:
        daily = pd.read_csv(folder / SAVED_FLOW_FILENAME, dtype={"station": str})
    except (OSError, ValueError):
        return None
    daily["date"] = pd.to_datetime(daily["date"])
    try:
        kept = json.loads((folder / PAIRINGS_FILENAME).read_text(encoding="utf-8"))
        step: FlowStep = "monthly" if kept.get("timestep") == "monthly" else "daily"
    except (OSError, ValueError, AttributeError):
        step = "daily"
    return StationFlow(source_path=source, stations=stations, daily=daily, timestep=step)
