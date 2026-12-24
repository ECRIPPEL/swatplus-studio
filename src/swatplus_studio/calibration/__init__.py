"""Module 2, calibration: the user's HMSCal method on the SWAT+ Studio batch runner.

* :mod:`.outputs`: what each run prints and the simulated values read back
  (gauge flows, upstream aquifer discharge, ET by landscape unit);
* :mod:`.criteria`: the relative errors, fit terms, aggregate error and
  acceptance of one run;
* :mod:`.morris`: LH-OAT trajectories, elementary effects, Morris classes
  and the Morris-stratified range narrowing.
"""

from swatplus_studio.calibration.criteria import (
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
from swatplus_studio.calibration.morris import (
    auto_drop,
    classify,
    elementary_effects,
    lhoat_trajectories,
    morris_indices,
    narrow_ranges,
    narrowed,
    scale,
)
from swatplus_studio.calibration.outputs import (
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
    "auto_drop",
    "check_outputs",
    "classify",
    "configure_worker",
    "efficiencies",
    "elementary_effects",
    "et_error",
    "fit_error",
    "flow_volume_error",
    "flows_by_channel",
    "lhoat_trajectories",
    "make_extractor",
    "morris_indices",
    "narrow_ranges",
    "narrowed",
    "observed_flows",
    "relative_error",
    "scale",
    "score_run",
    "simulated_bfi",
]
