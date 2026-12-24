"""Batch runs of SWAT+: parallel worker folders, ``calibration.cal`` per run, results in SQLite.

The calibration module draws parameter sets (:mod:`.sampling`) and hands
them to :func:`.engine.run_batch`, which runs them in copies of the
project, keeps the outputs a batch asks for (:mod:`.prints`) and saves
each finished run in the batch's ``runs.sqlite`` (:mod:`.store`).
"""

from swatplus_studio.runner.calibration_cal import (
    ChangeType,
    Parameter,
    ParameterChange,
    calibration_cal_text,
    changes_for,
    check_changes,
    write_calibration_cal,
)
from swatplus_studio.runner.engine import (
    BatchAbortedError,
    BatchCancelledError,
    RunResult,
    default_runs_root,
    default_workers,
    keep_awake,
    next_batch_dir,
    run_batch,
)
from swatplus_studio.runner.prints import (
    first_printed_year,
    read_object_flows,
    trim_print_prt,
    write_object_prt,
)
from swatplus_studio.runner.sampling import (
    ParameterRange,
    SamplingMethod,
    read_swatrunr_inputs,
    read_table,
    sample,
    step_rng,
)
from swatplus_studio.runner.store import STORE_NAME, BatchMismatchError, RunStore
from swatplus_studio.runner.workers import (
    WorkerSetup,
    is_input_file,
    is_output_file,
    prepare_worker,
)

__all__ = [
    "STORE_NAME",
    "BatchAbortedError",
    "BatchCancelledError",
    "BatchMismatchError",
    "ChangeType",
    "Parameter",
    "ParameterChange",
    "ParameterRange",
    "RunResult",
    "RunStore",
    "SamplingMethod",
    "WorkerSetup",
    "calibration_cal_text",
    "changes_for",
    "check_changes",
    "default_runs_root",
    "default_workers",
    "first_printed_year",
    "is_input_file",
    "is_output_file",
    "keep_awake",
    "next_batch_dir",
    "prepare_worker",
    "read_object_flows",
    "read_swatrunr_inputs",
    "read_table",
    "run_batch",
    "sample",
    "step_rng",
    "trim_print_prt",
    "write_calibration_cal",
    "write_object_prt",
]
