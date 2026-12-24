"""Write ``ui/src/mock/evaluation.json``: the mock UI's Streamflow at gauges.

Usage:

    uv run python scripts/mock_evaluation.py

The mock screens (``VITE_USE_MOCK=1``) need gauge rows and hydrographs
that agree with each other for every source and time step. Rather than
compute metrics in TypeScript, this script runs the app's own Python code
(pairing, metrics, the band's factors, the hydrograph points) on the
synthetic series of ``ui/src/mock/hydrograph.json``, with a gap in the
observed, and keeps what the API would answer. The numbers are example
data, not a reference: ``tests/api/test_mock_evaluation.py`` only checks
that the committed file is what this script writes.
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "src"))

from swatplus_studio.api.adapters import to_gauge_fit_vms, to_hydrograph_points  # noqa: E402
from swatplus_studio.metrics import band_factors  # noqa: E402
from swatplus_studio.observed import align_series, read_gauge_index  # noqa: E402
from swatplus_studio.observed.evaluate import gauge_fits, monthly_means  # noqa: E402
from swatplus_studio.observed.gauges import ChannelCheck  # noqa: E402

SOURCE = _REPO_ROOT / "ui" / "src" / "mock" / "hydrograph.json"
TARGET = _REPO_ROOT / "ui" / "src" / "mock" / "evaluation.json"
CODE = "syntheticDailyFlow"
CHANNEL = "cha63"
GAP = ("2013-04-10", "2013-04-21")  # days without an observed value
STEPS = ("daily", "monthly")


def _series() -> tuple[pd.Series, pd.Series]:
    rows = json.loads(SOURCE.read_text(encoding="utf-8"))
    index = pd.DatetimeIndex([r["date"] for r in rows], name="date")
    observed = pd.Series([float(r["observed"]) for r in rows], index=index)
    simulated = pd.Series([float(r["simulated"]) for r in rows], index=index)
    observed[GAP[0] : GAP[1]] = float("nan")
    return observed, simulated


def _write_gauge(folder: Path, observed: pd.Series) -> None:
    daily = observed.rename("Flow").rename_axis("Date")
    monthly = monthly_means(observed.to_frame("Flow")).rename_axis("Date")["Flow"]
    daily.to_csv(folder / f"cha063_obs_daily_{CODE}.csv", date_format="%Y-%m-%d")
    monthly.to_csv(folder / f"cha063_obs_mon_{CODE}.csv", date_format="%Y-%m-%d")
    (folder / "obs_index.csv").write_text(
        "source,code,channel_id,channel_position,obs_file_daily,obs_file_monthly\n"
        f"synthetic,{CODE},63,outlet,cha063_obs_daily_{CODE}.csv,cha063_obs_mon_{CODE}.csv\n",
        encoding="utf-8",
    )


def _at(step: str, daily: pd.Series) -> pd.Series:
    return daily if step == "daily" else monthly_means(daily.to_frame("v"))["v"]


def build() -> dict[str, Any]:
    """The mock's gauges and hydrographs, per source and time step."""
    observed, last = _series()
    # The calibrated model: a mean nearer the observed, inside a band around it.
    filled = observed.fillna(last)
    mean = 0.6 * last + 0.4 * filled
    spread = pd.Series([0.25 + 0.15 * math.sin(i / 9) for i in range(len(mean))], index=mean.index)
    low, high = mean * (1 - spread), mean * (1 + spread * 1.3)

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        _write_gauge(folder, observed)
        index = read_gauge_index(folder)
        channels = ChannelCheck(
            source_path=folder / "chandeg.con", names={CODE: CHANNEL}, problems=()
        )
        gauge = index.gauges[0]
        out: dict[str, Any] = {}
        for source, simulated in (("last", last), ("calibrated-v1", mean)):
            reports = [
                gauge_fits(
                    index,
                    channels,
                    _at(step, simulated).to_frame(CHANNEL),
                    timestep=step,  # type: ignore[arg-type]
                    simulated_source=source,
                )
                for step in STEPS
            ]
            rows = []
            hydrographs: dict[str, list[dict[str, object]]] = {}
            for vm in to_gauge_fit_vms(reports):
                step = vm.timestep
                pairs = align_series(gauge.read_series(step), _at(step, simulated), timestep=step)
                if source == "last":
                    hydrographs[step] = to_hydrograph_points(pairs)
                else:
                    band_low, band_high = _at(step, low), _at(step, high)
                    hydrographs[step] = to_hydrograph_points(pairs, low=band_low, high=band_high)
                    when = pairs.pairs.index
                    factors = band_factors(
                        pairs.pairs["obs"], band_low.reindex(when), band_high.reindex(when)
                    )
                    vm = vm.model_copy(
                        update={
                            "p_factor": factors.p_factor,
                            "r_factor": factors.r_factor,
                            "band_note": factors.note,
                        }
                    )
                rows.append(vm.model_dump(by_alias=True))
            out[source] = {"gauges": rows, "hydrograph": hydrographs}
    return out


def render() -> str:
    """The file's text: rounded to 4 decimals, as the mock shows them."""

    def rounded(value: object) -> object:
        if isinstance(value, float):
            return round(value, 4)
        if isinstance(value, dict):
            return {k: rounded(v) for k, v in value.items()}
        if isinstance(value, list):
            return [rounded(v) for v in value]
        return value

    return json.dumps(rounded(build()), indent=1) + "\n"


if __name__ == "__main__":
    TARGET.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(_REPO_ROOT)}")
