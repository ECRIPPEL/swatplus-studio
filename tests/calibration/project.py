"""A small calibration project for tests: the minimal fixture, observed data and a YAML.

The YAML runs the fake SWAT+ (``fake_swatplus_cal.py``) through two
iterations (an annual one with Morris, a monthly one that reuses its
classes) and a validation, in a few seconds. The root ``conftest.py``
runs it once per session (``finished_calibration``).
"""

from __future__ import annotations

import math
import shutil
import sys
from pathlib import Path

import pandas as pd
import yaml

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
FAKE = Path(__file__).with_name("fake_swatplus_cal.py")


def write_setup(folder: Path) -> Path:
    """A project copy, observed flow and ET, and a calibration YAML (as in the driver tests)."""
    project = Path(shutil.copytree(FIXTURE, folder / "TxtInOut"))
    with (project / "print.prt").open("a", encoding="utf-8") as prt:
        prt.write("lsunit_wb  n  n  n  n\naquifer  n  n  n  n\n")
    days = pd.date_range("2001-01-01", "2001-12-31", freq="D")
    flow = [10 * (1 + 0.5 * math.sin(d.dayofyear / 10)) for d in days]
    pd.DataFrame({"channel": 1, "date": days.strftime("%Y-%m-%d"), "flow": flow}).to_csv(
        folder / "flow.csv", index=False
    )
    months = pd.date_range("2001-01-01", periods=12, freq="MS").strftime("%Y-%m-%d")
    pd.DataFrame({"subbasin": 0, "date": months, "et_mm": 25.0}).to_csv(
        folder / "et.csv", index=False
    )
    config = {
        "name": "test",
        "project": "TxtInOut",
        "executable": [sys.executable, str(FAKE)],
        "seed": 123,
        "workers": 2,
        "window": {"start": "2001-01-01", "end": "2001-12-31"},
        "observed": {"flow": "flow.csv", "et": "et.csv"},
        "gauges": {"rc": [1], "bfi": [1]},
        "parameters": [
            {"name": "cn2", "change": "pctchg", "min": -20, "max": 20},
            {"name": "esco", "change": "absval", "min": 0.1, "max": 0.9},
        ],
        "iterations": [
            {
                "name": "iteration1",
                "morris": {"trajectories": 2},
                "runs": 20,
                "bfi_tolerance_pct": 500,
                "et_tolerance_pct": 40,
            },
            {
                "name": "iteration2",
                "step": "monthly",
                "morris": None,
                "runs": 10,
                "bfi_tolerance_pct": 500,
                "nse_min": -10,
            },
        ],
        "validation": {"first_year": 2000, "last_year": 2001, "warmup_years": 1},
    }
    path = folder / "calibration.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path
