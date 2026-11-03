"""Module 2, calibration: the user's HMSCal method on the SWAT+ai batch runner.

* :mod:`.outputs`: what each run prints and the simulated values read back
  (gauge flows, upstream aquifer discharge, subbasin ET);
* :mod:`.criteria`: the relative errors, fit terms, aggregate error and
  acceptance of one run.
"""

from swatplus_ai.calibration.criteria import (
    Criteria,
    RunScore,
    Step,
    efficiencies,
    et_error,
    fit_error,
    flow_volume_error,
    relative_error,
    score_run,
)
from swatplus_ai.calibration.outputs import (
    RunOutputs,
    check_outputs,
    configure_worker,
    flows_by_channel,
    make_extractor,
    observed_flows,
    simulated_bfi,
)

__all__ = [
    "Criteria",
    "RunOutputs",
    "RunScore",
    "Step",
    "check_outputs",
    "configure_worker",
    "efficiencies",
    "et_error",
    "fit_error",
    "flow_volume_error",
    "flows_by_channel",
    "make_extractor",
    "observed_flows",
    "relative_error",
    "score_run",
    "simulated_bfi",
]
