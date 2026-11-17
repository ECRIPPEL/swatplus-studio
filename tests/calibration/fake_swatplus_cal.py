"""A stand-in for SWAT+ in the calibration tests, run as ``python fake_swatplus_cal.py``.

From ``calibration.cal`` (cn2 as a percent change, esco as a value) it
writes, for every ``time.sim`` day, the ``object.prt`` flow
``(10 + cn2 / 5) * (1 + 0.5 sin(doy / 10))`` m3/s (in m3/day; a ``cha_fp``
row gets an inflow of 80 % of that flow, laid out as SWAT+ writes it), an
``aquifer_aa.txt`` with ``flo_cha = 1000 * esco`` mm for every aquifer of
``aquifer.con``, and an ``lsunit_wb_mon.txt`` with ``et = 50 * esco`` mm
for every routing unit (by its ``gis_id``) and printed month (``print.prt`` ``nyskip``).
It also writes a ``basin_wb_aa.txt`` (the minimal fixture's, as SWAT+
lays it out) with ``wateryld = 430 (1 + cn2 / 100)`` and
``et = 400 + 500 esco`` mm.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

lines = Path("calibration.cal").read_text().splitlines()
values = {t[0]: float(t[2]) for t in (line.split() for line in lines[3:]) if t}
cn2, esco = values.get("cn2", 0.0), values.get("esco", 0.5)
period = Path("time.sim").read_text().splitlines()[2].split()
first, last = int(period[1]), int(period[3])
nyskip = int(Path("print.prt").read_text().splitlines()[2].split()[0])

prt = Path("object.prt")
lines_prt = prt.read_text().splitlines()[2:] if prt.is_file() else []  # none without gauges
rows = [line.split() for line in lines_prt if line.strip()]
for row in rows:
    balance = row[3] == "cha_fp"
    with Path(row[4]).open("w") as out:
        if balance:  # one label more than values, as SWAT+ writes it
            out.write("jday mon day yr name type inflo outflo dormant tl ev\n")
        else:
            out.write("jday mon day yr name type flo\n")
        day = date(first, 1, 1)
        while day.year <= last:
            doy = day.timetuple().tm_yday
            flow = (10 + cn2 / 5) * (1 + 0.5 * math.sin(doy / 10)) * 86400
            when = f"{doy} {day.month} {day.day} {day.year}"
            name = f"cha{int(row[2]):03d}"
            if balance:
                out.write(f"{when} {name} chandeg {0.8 * flow:.4f} {flow:.4f} 0 0\n")
            else:
                out.write(f"{when} chandeg {name} {flow:.4f}\n")
            day += timedelta(days=1)


def ids(name: str) -> list[tuple[int, str]]:
    body = Path(name).read_text().splitlines()[2:]
    return [(int(t[0]), t[1]) for t in (line.split() for line in body) if t]


with Path("aquifer_aa.txt").open("w") as out:
    out.write(
        " fake\n jday mon day yr unit gis_id name flo dep_wt stor rchrg seep revap no3_st minp orgn"
    )
    out.write(" orgp no3_rchg no3_loss no3_lat no3_seep flo_cha flo_res flo_ls\n")
    out.write(
        " - - - - - - - mm m mm mm mm mm kg/ha kg/ha kg/ha kg/ha kg/ha kg/ha kg/ha kg/ha mm mm mm\n"
    )
    for unit, name in ids("aquifer.con"):
        out.write(
            f"365 12 31 {last} {unit} {unit} {name} 1 1 1 1 1 1 1 1 1 1 1 1 1 1 {1000 * esco:.4f} 0 0\n"
        )

body = Path("rout_unit.con").read_text().splitlines()[2:]
units = [(int(t[0]), t[1], int(t[2])) for t in (line.split() for line in body) if t]
with Path("lsunit_wb_mon.txt").open("w") as out:
    out.write(" fake\n jday mon day yr unit gis_id name precip et\n - - - - - - - mm mm\n")
    for year in range(first + nyskip, last + 1):
        for month in range(1, 13):
            for unit, name, gis_id in units:
                out.write(f"1 {month} 1 {year} {unit} {gis_id} {name} 100.0 {50 * esco:.4f}\n")

template = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal" / "basin_wb_aa.txt"
title, header, unit_row, basin = template.read_text().splitlines()[:4]
names, row = header.split(), basin.split()
row[names.index("wateryld")] = f"{430 * (1 + cn2 / 100):.3f}"
row[names.index("et")] = f"{400 + 500 * esco:.3f}"
lines_aa = [title, header, unit_row, "  " + " ".join(row)]
Path("basin_wb_aa.txt").write_text("\n".join(lines_aa) + "\n")

print(" Execution successfully completed")
