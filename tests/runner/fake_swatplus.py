"""A stand-in for the SWAT+ executable in the runner tests, run as ``python fake_swatplus.py``.

It works in the current directory like SWAT+: it checks that ``file.cio``
names ``calibration.cal``, reads the changes there, and writes one
``object.prt`` file per row with a daily flow of ``(10 + cn2) * 86400``
m3/day over the ``time.sim`` years, plus ``extra_out.txt``. Special cn2
values: -50 fails with exit code 3, -40 hangs. A leftover ``extra_out.txt``
(outputs not cleared between runs) exits with code 4.
"""

from __future__ import annotations

import sys
import time
from datetime import date, timedelta
from pathlib import Path

if Path("extra_out.txt").exists():
    print("ERROR: outputs of an earlier run are still here")
    sys.exit(4)
chg = next(
    line.split() for line in Path("file.cio").read_text().splitlines() if line.startswith("chg")
)
if chg[2] != "calibration.cal":
    print("ERROR: file.cio does not read calibration.cal")
    sys.exit(5)
lines = Path("calibration.cal").read_text().splitlines()
values = {t[0]: float(t[2]) for t in (line.split() for line in lines[3:]) if t}
cn2 = values.get("cn2", 0.0)
if cn2 == -50:
    print("ERROR: the simulation stopped")
    sys.exit(3)
if cn2 == -40:
    time.sleep(120)
period = Path("time.sim").read_text().splitlines()[2].split()
first, last = int(period[1]), int(period[3])
obj = Path("object.prt")
rows = (
    [line.split() for line in obj.read_text().splitlines()[2:] if line.strip()]
    if obj.exists()
    else []
)
for row in rows:
    with Path(row[4]).open("w") as out:
        out.write("jday  mon  day  yr  name  type  flo  sed\n")
        day = date(first, 1, 1)
        while day.year <= last:
            out.write(
                f"{day.timetuple().tm_yday} {day.month} {day.day} {day.year} chandeg "
                f"cha{int(row[2]):03d} {(10 + cn2) * 86400:.4f} 0.0\n"
            )
            day += timedelta(days=1)
Path("extra_out.txt").write_text(lines[0] + "\n")
print("  Execution successfully completed ")
