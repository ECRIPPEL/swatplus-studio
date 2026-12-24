"""Observed streamflow from a Weather Extractor download: USGS water data or ANA HidroWeb.

Weather Extractor saves a USGS water-data download as one folder (its
``README.txt`` lists the files)::

    available_data.csv                      every dataset found; ``selected`` = downloaded
    quantity/daily/<site>_daily.csv         date, <var>_cfs, <var>_m3s, <var>_status, ..., site_id
    quantity/continuous/<site>_<var>.csv    site_id, datetime_utc, value, unit, value_metric, ...
    usgs_<folder>.gpkg                      layer quantity_stations: site_id, name, drain_km2, point

and a download of the Brazilian network of ANA (HidroWeb) as::

    available_data.csv                      every dataset found; ``selected`` = downloaded
    hidroweb_index.csv                      site_id, code, name, latitude, longitude, drainage_km2, ...
    daily/ana_<code>_discharge.csv          date, discharge_m3s (-99: no value that day)
    daily/ana_<code>_precipitation.csv      rain gauges (not streamflow: not read here)

An ANA download holds one flow dataset, the daily discharge (consisted
data where ANA has them, raw data otherwise, as the download's README
says), already a daily value comparable with the simulated daily flow.

:func:`find_downloads` finds such folders in a folder the user chooses
(by default the project's ``swatplus_studio_v1/observed/``), up to three levels
below it (``TxtInOut/results/flow/usgs_water_data`` from ``TxtInOut``), and lists the flow datasets each holds (the rows
of ``available_data.csv`` marked ``selected``): streamflow (USGS parameter
00060) and tide-filtered streamflow (72137), as daily statistics or
continuous readings. :func:`read_downloads` reads the datasets the user
keeps into a :class:`~swatplus_studio.observed.stations.StationFlow`, with the
stations' location and drainage area from the geopackage, ready for
:func:`~swatplus_studio.observed.stations.pair_stations`.

Each station gets one daily series, from the first of its kept datasets
in this order: the USGS daily mean, the tide-filtered daily mean, the
tide-filtered continuous readings, the continuous readings, then a daily
maximum or minimum. A station with a tide-filtered series is tidal, so
its filtered readings come before its raw ones. Continuous readings
(UTC) become the mean of each day in local standard time, the hour offset
taken from the station's longitude (UTC-6 at -87°), as USGS defines its
daily values; every day with readings is kept.
"""

from __future__ import annotations

import csv
import math
import re
import sqlite3
import struct
from collections.abc import Callable, Sequence
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict

from swatplus_studio.observed._csv import ObservedDataError
from swatplus_studio.observed.stations import Station, StationFlow

__all__ = [
    "MAX_FOLDERS_SEARCHED",
    "Download",
    "FlowDataset",
    "find_downloads",
    "read_download",
    "read_downloads",
    "station_places",
]

# Whether to read a station, from its latitude and longitude (None when unknown).
Keep = Callable[[float | None, float | None], bool]

AVAILABLE_FILENAME = "available_data.csv"
HIDROWEB_INDEX = "hidroweb_index.csv"
MAX_FOLDERS_SEARCHED = 5000
_ANA_MISSING = -99.0
_ANA_DISCHARGE = "discharge:daily:mean"
_ANA_FILE = re.compile(r"^ana_(\d+)_discharge\.csv$", re.IGNORECASE)
_STATIONS_LAYER = "quantity_stations"
_CFS_TO_M3S = 0.0283168466

# (lat, lon, drainage area km2, name) of a station in the geopackage.
_Place = tuple[float | None, float | None, float | None, str | None]
_ToLonLat = Callable[[float, float], tuple[float, float]]

# Flow variables of a download and their USGS parameter labels.
_FLOW_VARIABLES = {
    "streamflow": "Streamflow (00060)",
    "streamflow_tidal": "Streamflow, tide-filtered (72137)",
}
# USGS statistic codes of the daily datasets: the column suffix and its label.
_DAILY_STATISTICS = {
    "00003": ("", "daily mean"),
    "00001": ("_max", "daily maximum"),
    "00002": ("_min", "daily minimum"),
}


class FlowDataset(BaseModel):
    """One flow dataset of a download: a variable as daily values or continuous readings."""

    model_config = ConfigDict(frozen=True)

    key: str  # "<variable>:<format>:<statistic>", e.g. "streamflow:daily:00003"
    variable: str
    format: str  # daily | continuous
    statistic: str
    label: str
    stations: tuple[str, ...]
    # A daily mean, or continuous readings averaged by day: what SWAT+
    # prints as daily flow. Daily maxima and minima are not.
    comparable: bool


class Download(BaseModel):
    """A Weather Extractor download folder and the flow datasets it holds."""

    model_config = ConfigDict(frozen=True)

    path: Path
    accessed: str | None  # README "Data accessed"
    period: str | None  # README "Period"
    datasets: tuple[FlowDataset, ...]
    source: str = "usgs"  # usgs | ana


def find_downloads(folder: Path, *, depth: int = 3) -> tuple[Download, ...]:
    """The Weather Extractor downloads in ``folder``: it, or a folder up to ``depth`` levels below.

    A download's own subfolders are not searched (``quantity/`` holds no
    other download), and folders that cannot be listed are skipped, so a
    broad folder such as a whole drive gives what it can instead of failing.
    At most :data:`MAX_FOLDERS_SEARCHED` folders are looked at.
    """
    if not folder.is_dir():
        return ()
    found: list[Path] = []
    level = [folder]
    seen = 0
    for _ in range(depth + 1):
        below: list[Path] = []
        for path in level:
            seen += 1
            if seen > MAX_FOLDERS_SEARCHED:
                break
            if _is_download(path):
                found.append(path)
                continue
            try:
                below.extend(sorted(p for p in path.iterdir() if p.is_dir()))
            except OSError:  # no permission, a broken link
                continue
        level = below
    return tuple(read_download(p) for p in found)


def _is_download(path: Path) -> bool:
    return _is_usgs(path) or _is_hidroweb(path)


def _is_usgs(path: Path) -> bool:
    return (path / AVAILABLE_FILENAME).is_file() and (path / "quantity").is_dir()


def _is_hidroweb(path: Path) -> bool:
    return (path / HIDROWEB_INDEX).is_file() and (path / "daily").is_dir()


def read_download(path: Path) -> Download:
    """The flow datasets of one download (``available_data.csv`` rows marked selected)."""
    if _is_hidroweb(path) and not _is_usgs(path):
        return _read_hidroweb(path)
    rows = _selected_rows(path)
    groups: dict[tuple[str, str, str], set[str]] = {}
    for row in rows:
        variable = row["variable"]
        if row.get("layer") != "quantity" or variable not in _FLOW_VARIABLES:
            continue
        fmt = row["format"]
        if fmt not in ("daily", "continuous"):
            continue
        statistic = row.get("statistic") or ""
        if fmt == "daily" and statistic not in _DAILY_STATISTICS:
            continue
        groups.setdefault((variable, fmt, statistic), set()).add(row["site_id"])
    datasets = [
        _dataset(variable, fmt, statistic, sites)
        for (variable, fmt, statistic), sites in groups.items()
    ]
    accessed, period = _readme(path)
    return Download(
        path=path,
        accessed=accessed,
        period=period,
        datasets=tuple(sorted(datasets, key=_priority)),
    )


def _read_hidroweb(path: Path) -> Download:
    """An ANA HidroWeb download: its daily discharge files, one per station with values."""
    sites = []
    for file in (path / "daily").iterdir():
        found = _ANA_FILE.match(file.name)
        if found:
            sites.append(f"ANA-{found.group(1)}")
    datasets: tuple[FlowDataset, ...] = ()
    if sites:
        datasets = (
            FlowDataset(
                key=_ANA_DISCHARGE,
                variable="discharge",
                format="daily",
                statistic="mean",
                label="Discharge (ANA HidroWeb), daily",
                stations=tuple(sorted(sites)),
                comparable=True,
            ),
        )
    accessed, period = _readme(path)
    return Download(path=path, accessed=accessed, period=period, datasets=datasets, source="ana")


def _selected_rows(path: Path) -> list[dict[str, str]]:
    with (path / AVAILABLE_FILENAME).open(newline="", encoding="utf-8-sig") as fh:
        return [
            row
            for row in csv.DictReader(fh)
            if (row.get("selected") or "").strip().lower() == "true" and row.get("site_id")
        ]


def _dataset(variable: str, fmt: str, statistic: str, sites: set[str]) -> FlowDataset:
    if fmt == "daily":
        how = _DAILY_STATISTICS[statistic][1]
        comparable = statistic == "00003"
    else:
        how = "continuous, averaged by day"
        comparable = True
    return FlowDataset(
        key=f"{variable}:{fmt}:{statistic}",
        variable=variable,
        format=fmt,
        statistic=statistic,
        label=f"{_FLOW_VARIABLES[variable]}, {how}",
        stations=tuple(sorted(sites)),
        comparable=comparable,
    )


def _priority(dataset: FlowDataset) -> tuple[int, int]:
    """Daily mean, tide-filtered daily mean, tide-filtered continuous, continuous, then the rest."""
    tidal = dataset.variable == "streamflow_tidal"
    daily = dataset.format == "daily"
    order = {(False, True): 0, (True, True): 1, (True, False): 2, (False, False): 3}
    return (0 if dataset.comparable else 1, order[(tidal, daily)])


def _readme(path: Path) -> tuple[str | None, str | None]:
    try:
        text = (path / "README.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None

    def line(label: str) -> str | None:
        found = re.search(rf"^{label}:\s*(.+)$", text, flags=re.MULTILINE)
        return found.group(1).strip() if found else None

    return line("Data accessed"), line("Period")


def read_downloads(
    choices: Sequence[tuple[Path, Sequence[str]]], *, keep: Keep | None = None
) -> StationFlow:
    """Read the kept datasets (``FlowDataset.key``) of each download into one StationFlow.

    A station found in two downloads keeps the first. Stations without a
    value in their kept datasets are left out, and so are those ``keep``
    turns down (a regional download holds hundreds of stations far from the
    basin: they cannot be paired with its channels); a station without
    coordinates is read. Raises
    :class:`~swatplus_studio.observed._csv.ObservedDataError` when nothing is left.
    """
    if not choices:
        raise ValueError("choose at least one download")
    stations: list[Station] = []
    frames: list[pd.DataFrame] = []
    seen: set[str] = set()
    for path, keys in choices:
        download = read_download(path)
        kept = [d for d in download.datasets if d.key in set(keys)]
        unknown = set(keys) - {d.key for d in download.datasets}
        if unknown:
            raise ValueError(f"{path.name} has no dataset {sorted(unknown)[0]!r}")
        places = station_places(path)
        names = _station_names(path) if download.source == "usgs" else {}
        for code in sorted({site for d in kept for site in d.stations}):
            if code in seen:
                continue
            place = places.get(code)
            lon = None if place is None else place[1]
            if keep is not None and not keep(None if place is None else place[0], lon):
                continue
            for dataset in kept:
                if code not in dataset.stations:
                    continue
                series = _read_series(path, code, dataset, lon)
                if series is None or series.dropna().empty:
                    continue
                seen.add(code)
                valid = series.dropna()
                stations.append(
                    Station(
                        code=code,
                        name=names.get(code) or (None if place is None else place[3]),
                        lat=None if place is None else place[0],
                        lon=lon,
                        area_km2=None if place is None else place[2],
                        first_date=valid.index.min().date(),
                        last_date=valid.index.max().date(),
                        n_days=len(valid),
                        series=dataset.label,
                    )
                )
                frames.append(
                    pd.DataFrame({"station": code, "date": series.index, "flow": series.values})
                )
                break
    if not stations:
        first = choices[0][0]
        where = " near the project's channels" if keep is not None else ""
        raise ObservedDataError(first, 0, f"no flow values in the chosen datasets{where}")
    daily = pd.concat(frames, ignore_index=True).sort_values(["station", "date"])
    source = choices[0][0] if len(choices) == 1 else choices[0][0].parent
    return StationFlow(
        source_path=source,
        stations=tuple(sorted(stations, key=lambda s: s.code)),
        daily=daily.reset_index(drop=True),
    )


def _site_stem(code: str) -> str:
    """``USGS-02378500`` -> ``usgs_02378500``, the file name prefix of a site."""
    return re.sub(r"[^0-9a-z]+", "_", code.lower())


def _read_series(
    path: Path, code: str, dataset: FlowDataset, lon: float | None
) -> pd.Series | None:
    if dataset.key == _ANA_DISCHARGE and dataset.variable == "discharge":
        return _read_ana_daily(path / "daily" / f"ana_{code.removeprefix('ANA-')}_discharge.csv")
    if dataset.format == "daily":
        return _read_daily(path / "quantity" / "daily" / f"{_site_stem(code)}_daily.csv", dataset)
    file = path / "quantity" / "continuous" / f"{_site_stem(code)}_{dataset.variable}.csv"
    return _read_continuous(file, lon)


def _read_daily(file: Path, dataset: FlowDataset) -> pd.Series | None:
    if not file.is_file():
        return None
    prefix = dataset.variable + _DAILY_STATISTICS[dataset.statistic][0]
    header = pd.read_csv(file, nrows=0).columns
    if f"{prefix}_m3s" in header:
        column, factor = f"{prefix}_m3s", 1.0
    elif f"{prefix}_cfs" in header:
        column, factor = f"{prefix}_cfs", _CFS_TO_M3S
    else:
        return None
    frame = pd.read_csv(file, usecols=["date", column])
    dates = pd.to_datetime(frame["date"], errors="coerce")
    flow = pd.to_numeric(frame[column], errors="coerce") * factor
    flow = flow.mask(flow < 0)  # -99 and other negatives: no value that day
    series = pd.Series(flow.values, index=dates).dropna()
    series = series[series.index.notna()]
    return series[~series.index.duplicated()].sort_index()


def _read_ana_daily(file: Path) -> pd.Series | None:
    """An ANA daily discharge file (``date,discharge_m3s``); -99 marks a day without a value."""
    if not file.is_file():
        return None
    frame = pd.read_csv(file, usecols=["date", "discharge_m3s"])
    dates = pd.to_datetime(frame["date"], errors="coerce", format="ISO8601")
    flow = pd.to_numeric(frame["discharge_m3s"], errors="coerce")
    flow = flow.mask(flow <= _ANA_MISSING + 1e-9).mask(flow < 0)
    series = pd.Series(flow.values, index=dates).dropna()
    series = series[series.index.notna()]
    return series[~series.index.duplicated()].sort_index()


def _read_continuous(file: Path, lon: float | None) -> pd.Series | None:
    """Daily means of the readings, the day in local standard time (from the longitude)."""
    if not file.is_file():
        return None
    header = pd.read_csv(file, nrows=0).columns
    columns = ("datetime_utc", "value", "unit", "value_metric", "unit_metric")
    wanted = [c for c in columns if c in header]
    frame = pd.read_csv(file, usecols=wanted, dtype={"unit": str, "unit_metric": str})
    if "value_metric" in frame and (frame.get("unit_metric") == "m3s").any():
        flow = pd.to_numeric(frame["value_metric"], errors="coerce")
    elif "value" in frame and (frame.get("unit") == "cfs").any():
        flow = pd.to_numeric(frame["value"], errors="coerce") * _CFS_TO_M3S
    else:
        return None
    flow = flow.mask(flow < 0)  # -99 and other negatives: no reading
    when = pd.to_datetime(frame["datetime_utc"], utc=True, errors="coerce", format="ISO8601")
    readings = pd.DataFrame({"when": when, "flow": flow}).dropna()
    readings = readings.drop_duplicates(subset="when")
    if readings.empty:
        return None
    offset = round(lon / 15.0) if lon is not None else 0
    local = readings["when"].dt.tz_localize(None) + pd.Timedelta(hours=offset)
    return readings.groupby(local.dt.floor("D"))["flow"].mean().sort_index()


def _station_names(path: Path) -> dict[str, str]:
    names: dict[str, str] = {}
    try:
        for row in _selected_rows(path):
            if row.get("site_name"):
                names.setdefault(row["site_id"], row["site_name"])
    except OSError:
        pass
    return names


def station_places(path: Path) -> dict[str, _Place]:
    """``site_id`` -> (lat, lon, drainage area km², name) of a download's stations.

    From ``hidroweb_index.csv`` in an ANA download, else from the
    download's geopackage.
    """
    if _is_hidroweb(path) and not _is_usgs(path):
        return _hidroweb_places(path)
    return _gpkg_places(path)


def _hidroweb_places(path: Path) -> dict[str, _Place]:
    places: dict[str, _Place] = {}
    with (path / HIDROWEB_INDEX).open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            site = (row.get("site_id") or "").strip()
            if not site:
                continue
            area = _number(row.get("drainage_km2"))
            places.setdefault(
                site,
                (
                    _number(row.get("latitude")),
                    _number(row.get("longitude")),
                    area if area is not None and area > 0 else None,
                    (row.get("name") or "").strip() or None,
                ),
            )
    return places


def _number(text: str | None) -> float | None:
    try:
        value = float((text or "").strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _gpkg_places(path: Path) -> dict[str, _Place]:
    """``site_id`` -> (lat, lon, drainage area km², name) from the download's geopackage."""
    places: dict[str, _Place] = {}
    for gpkg in sorted(path.glob("*.gpkg")):
        try:
            con = sqlite3.connect(f"file:{gpkg.as_posix()}?mode=ro", uri=True)
        except sqlite3.Error:
            continue
        try:
            column, srs = con.execute(
                "select column_name, srs_id from gpkg_geometry_columns where table_name = ?",
                (_STATIONS_LAYER,),
            ).fetchone()
            definition = con.execute(
                "select definition from gpkg_spatial_ref_sys where srs_id = ?", (srs,)
            ).fetchone()
            to_lonlat = _projection(definition[0] if definition else "", srs)
            rows = con.execute(
                f'select site_id, name, drain_km2, "{column}" from {_STATIONS_LAYER}'
            ).fetchall()
        except (sqlite3.Error, TypeError):
            continue
        finally:
            con.close()
        for site, name, area, geom in rows:
            point = _gpkg_point(geom)
            lonlat = None if point is None or to_lonlat is None else to_lonlat(*point)
            places.setdefault(
                str(site),
                (
                    None if lonlat is None else lonlat[1],
                    None if lonlat is None else lonlat[0],
                    float(area) if isinstance(area, (int, float)) and area > 0 else None,
                    name,
                ),
            )
    return places


def _gpkg_point(blob: object) -> tuple[float, float] | None:
    """(x, y) of a GeoPackage point geometry (``GP`` header, then WKB)."""
    if not isinstance(blob, bytes) or len(blob) < 8 or blob[:2] != b"GP":
        return None
    flags = blob[3]
    if flags & 0b10000:  # empty geometry
        return None
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get((flags >> 1) & 0b111)
    if envelope is None:
        return None
    wkb = blob[8 + envelope :]
    if len(wkb) < 21:
        return None
    order = "<" if wkb[0] == 1 else ">"
    kind, x, y = struct.unpack(order + "Idd", wkb[1:21])
    if kind % 1000 != 1:  # a point (also its Z / M variants)
        return None
    return x, y


def _projection(definition: str, srs: int) -> _ToLonLat | None:
    """A ``(x, y) -> (lon, lat)`` function for the layer's spatial reference, or None.

    Geographic references pass through; Transverse Mercator ones (every
    UTM zone and many national grids) are inverted with Snyder's series
    (USGS Professional Paper 1395), well under a metre inside a zone.
    """
    text = definition.strip()
    if srs == 4326 or text.startswith(("GEOGCS", "GEOGCRS")):
        return lambda x, y: (x, y)
    if not text.startswith("PROJCS") or "Transverse_Mercator" not in text:
        return None
    spheroid = re.search(r'SPHEROID\["[^"]*",\s*([\d.eE+-]+),\s*([\d.eE+-]+)', text)
    if spheroid is None:
        return None

    def param(name: str, default: float) -> float:
        found = re.search(rf'PARAMETER\["{name}",\s*([\d.eE+-]+)\]', text, flags=re.IGNORECASE)
        return float(found.group(1)) if found else default

    unit = re.findall(r'UNIT\["[^"]*",\s*([\d.eE+-]+)', text)
    to_metre = float(unit[-1]) if unit else 1.0
    a = float(spheroid.group(1))
    inv_f = float(spheroid.group(2))
    f = 1.0 / inv_f if inv_f else 0.0
    return _TransverseMercator(
        a=a,
        f=f,
        lat0=param("latitude_of_origin", 0.0),
        lon0=param("central_meridian", 0.0),
        k0=param("scale_factor", 1.0),
        fe=param("false_easting", 0.0),
        fn=param("false_northing", 0.0),
        to_metre=to_metre,
    )


class _TransverseMercator:
    """Inverse Transverse Mercator on an ellipsoid (Snyder 1987, eqs. 8-12 to 8-25)."""

    def __init__(
        self,
        *,
        a: float,
        f: float,
        lat0: float,
        lon0: float,
        k0: float,
        fe: float,
        fn: float,
        to_metre: float,
    ) -> None:
        self.a, self.k0, self.fe, self.fn, self.to_metre = a, k0, fe, fn, to_metre
        self.lon0 = math.radians(lon0)
        self.e2 = f * (2 - f)
        self.ep2 = self.e2 / (1 - self.e2)
        self.m0 = self._arc(math.radians(lat0))

    def _arc(self, phi: float) -> float:
        e2 = self.e2
        return self.a * (
            (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * phi
            - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024) * math.sin(2 * phi)
            + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * phi)
            - (35 * e2**3 / 3072) * math.sin(6 * phi)
        )

    def __call__(self, x: float, y: float) -> tuple[float, float]:
        e2, ep2 = self.e2, self.ep2
        x, y = x * self.to_metre, y * self.to_metre
        m = self.m0 + (y - self.fn) / self.k0
        mu = m / (self.a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
        e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
        phi1 = (
            mu
            + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
            + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
            + (151 * e1**3 / 96) * math.sin(6 * mu)
            + (1097 * e1**4 / 512) * math.sin(8 * mu)
        )
        sin1, cos1, tan1 = math.sin(phi1), math.cos(phi1), math.tan(phi1)
        c1 = ep2 * cos1**2
        t1 = tan1**2
        n1 = self.a / math.sqrt(1 - e2 * sin1**2)
        r1 = self.a * (1 - e2) / (1 - e2 * sin1**2) ** 1.5
        d = (x - self.fe) / (n1 * self.k0)
        lat = phi1 - (n1 * tan1 / r1) * (
            d**2 / 2
            - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
            + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
        )
        lon = (
            self.lon0
            + (
                d
                - (1 + 2 * t1 + c1) * d**3 / 6
                + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
            )
            / cos1
        )
        return math.degrees(lon), math.degrees(lat)
