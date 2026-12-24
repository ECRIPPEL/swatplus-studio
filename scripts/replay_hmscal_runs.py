"""Replay HMSCal (R) runs with the SWAT+ Studio runner and compare the results run by run.

Takes the parameter sets of an HMSCal batch (the SWATrunR ``inputs.sqlite``),
runs some or all of them through :func:`swatplus_studio.runner.run_batch` on the
same project, and compares what SWAT+ Studio computes with HMSCal's
``simulation_results_<TAG>.csv``:

* ``rc_sim``: the outfall's mean flow over the printed years, in mm over the
  aquifer area upstream, divided by ``basin_wb_aa`` precipitation;
* ``bfi_sim_ch<N>``: the aquifer-to-channel BFI at each BFI gauge;
* ``obj_rc = |rc_sim - rc_target|`` and ``obj_bfi_mdae = median |BFI_sim - BFI_obs|``
  with HMSCal's own targets (``rc_target`` and ``BFI_obs = bfi_sim - bfi_dev``
  from the same CSV), and the acceptance at HMSCal's thresholds.

The batch folder is resumable: run the command again to finish an
interrupted replay. Usage (the thesis CAL1, two sets, two at a time)::

    uv run python scripts/replay_hmscal_runs.py \\
        --project C:/SWAT/URU \\
        --executable C:/SWAT/URU/swatplus-61.0.2.61-ifx-win_amd64-Rel.exe \\
        --hmscal C:/SWAT/URUGUAI_DATA/results/hms_results/CAL1_v1 \\
        --runs 41 1 --workers 2 --out replay_CAL1

Without ``--runs`` every set of the batch is replayed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from swatplus_studio.calibration.outputs import (
    RunOutputs,
    configure_worker,
    flows_by_channel,
    make_extractor,
    simulated_bfi,
)
from swatplus_studio.parser.outputs.basin_wb_aa import parse_basin_wb_aa
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_state import resolve_txtinout_dir
from swatplus_studio.runner import read_swatrunr_inputs, run_batch

_SECONDS_PER_YEAR = 86400 * 365


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--executable", type=Path, required=True)
    parser.add_argument(
        "--hmscal", type=Path, required=True, help="an HMSCal result folder (<TAG>_v<N>)"
    )
    parser.add_argument(
        "--runs", type=int, nargs="*", help="run_index values to replay (default: all)"
    )
    parser.add_argument("--outlet", type=int, default=33)
    parser.add_argument("--bfi-gauges", type=int, nargs="*", default=[73, 79, 194])
    parser.add_argument("--rc-threshold", type=float, default=0.10)
    parser.add_argument("--bfi-threshold", type=float, default=0.10)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--timeout-h", type=float, default=4.0)
    parser.add_argument("--out", type=Path, required=True, help="batch folder (resumable)")
    args = parser.parse_args(argv)

    folder = Path(args.hmscal)
    results = next(
        (p for p in sorted(folder.glob("simulation_results_*.csv")) if "satisf" not in p.name), None
    )
    if results is None:
        parser.error(f"no simulation_results_*.csv in {folder}")
    reference = pd.read_csv(results).set_index("run_index")
    parameters, sets = read_swatrunr_inputs(folder / "inputs.sqlite")
    chosen = args.runs or list(range(1, len(sets) + 1))
    unknown = [r for r in chosen if not 1 <= r <= len(sets)]
    if unknown:
        parser.error(f"run_index outside 1..{len(sets)}: {unknown}")

    txtinout = resolve_txtinout_dir(args.project)
    graph = TxtInOutProject.read(txtinout).topology.graph()
    outputs = RunOutputs(
        gauges=tuple(sorted({args.outlet, *args.bfi_gauges})), bfi_gauges=tuple(args.bfi_gauges)
    )
    tables = make_extractor(graph, outputs)

    def extract(worker: Path) -> dict[str, pd.DataFrame]:
        kept = dict(tables(worker))
        kept["basin"] = parse_basin_wb_aa(Path(worker) / "basin_wb_aa.txt")[["precip", "et"]]
        return kept

    def progress(result: object, ok: int, total: int) -> None:
        print(f"{result}  ({ok}/{total} ok)", flush=True)

    store = run_batch(
        txtinout,
        args.out,
        parameters,
        [sets[r - 1] for r in chosen],
        executable=args.executable,
        configure=configure_worker(outputs),
        extract=extract,
        settings=outputs.settings() | {"hmscal": str(folder), "runs": chosen},
        workers=args.workers,
        timeout=args.timeout_h * 3600,
        progress=progress,
        decimals=None,  # the R sets exactly as HMSCal ran them
    )

    area_ha = graph.catchment(args.outlet).aquifer_area_ha
    runs = store.runs().set_index("run_id")
    flow_all = store.load("flow")
    aquifer_all = store.load("aquifer")
    basin_all = store.load("basin")
    rows = []
    for batch_id, run_index in enumerate(chosen, start=1):
        row: dict[str, object] = {"run_index": run_index, "status": runs.at[batch_id, "status"]}
        ref = reference.loc[run_index]
        if row["status"] == "ok":
            flow = flow_all[flow_all["run_id"] == batch_id].drop(columns="run_id")
            aquifer = aquifer_all[aquifer_all["run_id"] == batch_id].drop(columns="run_id")
            precip = float(basin_all.loc[basin_all["run_id"] == batch_id, "precip"].iloc[0])
            q = flows_by_channel(flow)[args.outlet]
            rc = float(q.mean()) * _SECONDS_PER_YEAR / (area_ha * 10) / precip
            bfi = simulated_bfi(graph, outputs, flow, aquifer)
            bfi_obs = {
                g: float(ref[f"bfi_sim_ch{g}"] - ref[f"bfi_dev_ch{g}"]) for g in args.bfi_gauges
            }
            obj_rc = abs(rc - float(ref["rc_target"]))
            obj_bfi = float(np.median([abs(bfi[g] - bfi_obs[g]) for g in args.bfi_gauges]))
            row |= {
                "P_py": precip,
                "P_r": float(ref["P_sim"]),
                "rc_py": rc,
                "rc_r": float(ref["rc_sim"]),
                **{f"bfi{g}_py": bfi[g] for g in args.bfi_gauges},
                **{f"bfi{g}_r": float(ref[f"bfi_sim_ch{g}"]) for g in args.bfi_gauges},
                "obj_rc_py": obj_rc,
                "obj_rc_r": float(ref["obj_rc"]),
                "obj_bfi_py": obj_bfi,
                "obj_bfi_r": float(ref["obj_bfi_mdae"]),
                "accepted_py": obj_rc <= args.rc_threshold and obj_bfi <= args.bfi_threshold,
                "accepted_r": bool(ref["satisfactory_run"]),
            }
        rows.append(row)
    table = pd.DataFrame(rows)
    table.to_csv(Path(args.out) / "comparison.csv", index=False)
    with pd.option_context("display.width", 200, "display.max_columns", 50):
        print(table.round(5).to_string(index=False))
    done = table[table["status"] == "ok"]
    if not done.empty:
        worst = {
            "rc": (done["rc_py"] - done["rc_r"]).abs().max(),
            **{
                f"bfi{g}": (done[f"bfi{g}_py"] - done[f"bfi{g}_r"]).abs().max()
                for g in args.bfi_gauges
            },
        }
        print("largest |SWAT+ Studio - HMSCal|:", {k: f"{v:.2e}" for k, v in worst.items()})
        print("same acceptance:", bool((done["accepted_py"] == done["accepted_r"]).all()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
