# Calibration: `swatplus-studio calibrate`

```bash
uv run swatplus-studio calibrate calibration.yaml
```

Module 2 is new (alpha). Its pieces have been checked against the HMSCal R outputs on the URU project, but it has not yet been run end to end on a full calibration. Expect changes in the YAML and in the result tables.

## What the command does

`calibrate` runs a hierarchical calibration described by one YAML file. It follows the sequence of HMSCal, the author's R calibration framework (`swatplus-hmscal`): each iteration screens its parameters with Morris (LH-OAT), draws parameter sets from its ranges, runs them in parallel copies of the project, scores every run against the observed data (runoff coefficient, baseflow index and, optionally, ET by landscape unit; NSE and KGE at a monthly or daily step), accepts the runs within its tolerances and narrows the parameter ranges for the next iteration by Morris class. With a `validation` block, the last iteration's accepted parameter sets then run over other years, as a split-sample test. Every finished run is saved at once, so running the same command again resumes an interrupted calibration. The project's input files are never modified: every run works in a worker folder.

## Before you start

### Find the gauges and subbasins: `topology`

Gauges are channel ids of `chandeg.con` (the number in `cha073`). Subbasins are the QSWAT+ subbasin numbers. To see both, build the basin graph:

```bash
uv run swatplus-studio topology /path/to/project
```

It prints the subbasins with their outlet channels and writes `channels.csv`, `subbasins.csv`, `aquifers.csv` and `routing_units.csv` (plus `notes.txt` when something did not fit together) to `swatplus_studio_v1/app/topology/` inside the project's `TxtInOut` folder (for an Editor project root, the `TxtInOut` of its `Default` scenario). `--out <folder>` writes them elsewhere. The calibration results (`swatplus_studio_v1/runs/calibration/`) and the session logs (`swatplus_studio_v1/app/logs/`) go to the same `swatplus_studio_v1/` folder.

What to read from the tables:

- **RC gauge** (`gauges.rc`): usually the outfall, listed after `outfalls:` in the printed summary and in the `outfall` column of both tables.
- **BFI gauges** (`gauges.bfi`): must be subbasin outlets, the channels with `subbasin_outlet = True` in `channels.csv` (the `outlet_channel` column of `subbasins.csv`). A channel inside a subbasin would miss that subbasin's own aquifer, which discharges at the outlet, so the command refuses it and names the subbasin's outlet instead.
- **ET landscape units (LSUs)**: the `gis_id` column of `routing_units.csv`, the `LSUID` of the QSWAT+ LSU shapefile (`Watershed/Shapes/lsus2.shp`): `channel * 10 + 1` on the floodplain, `+ 2` upslope, `+ 0` when the channel's area is not split. URU has 422 LSUs on its 211 channels.

On URU (211 channels, 23 subbasins), for example:

```text
subbasin,outlet_channel,...,upstream_subbasins,upstream_area_km2,outfall
5,73,...,1,3893.452,33
6,79,...,1,1599.019,33
7,33,...,23,61976.598,33
23,194,...,1,2907.891,33
```

Channel 33 is the outfall (all 23 subbasins upstream); channels 73, 79 and 194 are subbasin outlets with observed flow.

### Observed data files

Both files are long CSV tables, one row per object and date, so one file holds every gauge or landscape unit. A header line is required; extra columns are ignored; `NA`, `NaN` or an empty field mean a missing value.

**Daily flow** (`observed.flow`), required:

```text
channel,date,flow
33,1980-01-01,812.4
33,1980-01-02,795.1
73,1980-01-01,NA
cha073,1980-01-02,61.3
```

- `channel`: a `chandeg.con` id, written `73` or `cha073`.
- `date`: an ISO day (`YYYY-MM-DD`).
- `flow`: the daily mean discharge in m3/s. Negative values and a repeated channel and date are errors.

Every RC, fit and BFI gauge must have observed flow in the window, and also in the validation's printed years when there is a `validation` block. The observed BFI of a gauge needs at least 365 valid days in that period.

**Monthly ET** (`observed.et`), optional:

```text
lsu,date,modis_et_mm,modis_valid_fraction
11,2003-01-01,95.2,0.98
12,2003-01-01,88.7,1.00
```

- `lsu`: the landscape unit's `LSUID` (the `gis_id` of `rout_unit.con`, `ls_unit.def` and the `lsunit_wb` outputs). The routing unit's name (`rtu0011`) is read as the number it carries, and the column may also be called `lsuid` or `lsu_id`.
- `date`: any ISO day of the month (`YYYY-MM-DD`) or the month (`YYYY-MM`); `year` and `month` columns can stand in for it.
- `et_mm`: the month's actual evapotranspiration in mm, the mean over the LSU's polygon. Another value column can be named with `observed.et_value` (for example `modis_et_mm` or `openet_et_mm`, as the Weather Extractor writes them).
- With `observed.et_coverage` naming a coverage column (for example `modis_valid_fraction`), months whose coverage is below 0.5, or empty, are left out.

### Warm-up, printed years and the evaluation window

The simulated flow, aquifer discharge and ET are read from the printed years. The daily flow is read from the first printed year on: the `time.sim` start year plus `print.prt` `nyskip`, or the `print.prt` `yrc_start` when that is later. The calibration iterations keep the project's `time.sim`, `nyskip` and print period; they only switch objects on and off (see [How runs are executed](#how-runs-are-executed)).

BFI_sim uses the **average annual** aquifer discharge (`aquifer_aa`) of the printed years, while the flow it is divided by is clipped to the `window`. Set `time.sim`, `nyskip` and the print period so that the printed years are the evaluation window. URU, for example, simulates 1976-1989 with `nyskip = 4` and its `print.prt` print-period fields at 0, so it prints 1980-1989, the window of the example below.

### Parameters and `cal_parms.cal`

Each parameter `name` must be a parameter of the project's `cal_parms.cal`; SWAT+ looks it up there. Before a batch starts, every parameter set is checked against that file: an unknown name, or an `absval` value outside the parameter's `abs_min` to `abs_max`, stops the batch before any run. A change applies to every object of the parameter's type (`obj_typ` in `cal_parms.cal`).

`print.prt` must list the objects the runs print: `basin_wb` always, `aquifer` with BFI gauges and `lsunit_wb` with observed ET. A complete `print.prt` lists them all.

### Disk space

Each worker folder is a full copy of the project's input files. Before creating worker folders, the command checks that the disk has room for them plus 1 GB, and stops with a message if not. See [Time and disk](#time-and-disk).

## Running the command

```bash
uv run swatplus-studio calibrate calibration.yaml
uv run swatplus-studio calibrate calibration.yaml --root D:/calibrations/uru_try
```

Each finished run prints one line with its step, status, time and the runs `ok` so far:

```text
[iteration1/morris] run 12 ok in 1,262 s (12/225 ok)
```

The validation runs print as `[validation] ...`. When everything is done, the command prints the calibration folder; for each iteration, the runs accepted, the runs that ran, the folder of its tables, and a table of every parameter with its Morris class, its range and the range it was narrowed to; and, with a validation, one line:

```text
validation (1990-01-01 to 1999-12-31): N of M accepted sets still accepted (K ran); tables in ...
```

A configuration error (a missing or unknown key, a wrong type, a range with `min` not below `max`, one of the combinations listed under [YAML reference](#yaml-reference)) prints `calibrate failed: <path>: <reason>` before anything runs. An error during the calibration prints `calibrate failed: <reason>`. In both cases the command exits with code 1.

`--root <folder>` uses that folder as the calibration folder, as is. Without it, the command picks the folder described in [Resuming](#resuming).

## YAML reference

Every block rejects keys it does not know, so a typo stops the command with a message instead of being ignored.

### Top level

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | text: letters, digits, `_`, `.`, `-`, starting with a letter or digit | `calibration` | Names the results folder `<name>_v<N>`. |
| `project` | path | required | An Editor project folder (its `Scenarios/Default/TxtInOut` is used, or its only scenario) or a `TxtInOut` folder. |
| `executable` | path, or a list `[program, arg, ...]` | required | The SWAT+ executable, or a program and its arguments. |
| `seed` | integer | required | The base seed; every step derives its own seed from it. |
| `sampling` | `lhs` or `random` | `lhs` | Latin Hypercube, or plain uniform sampling, for the runs of each iteration. |
| `workers` | integer, at least 1 | the Settings screen's "Parallel processing (CPUs)" (4 by default) | Parallel runs (never more than the runs left in a step). |
| `timeout_s` | number above 0 | no limit | Seconds a run may take; a run past it is stopped and counted as `timeout`. |
| `runs_dir` | path | `swatplus_studio_v1/runs/calibration` in the project's `TxtInOut` | Where the `<name>_v<N>` folders go (see [Where results go](#where-results-go)). |
| `window` | mapping | no limits | The evaluation window (below). |
| `observed` | mapping | required | The observed files (below). |
| `gauges` | mapping | required | The RC, fit and BFI gauges (below). |
| `et_lsus` | list of integers | the LSUs of the observed ET file | LSUIDs whose ET is compared; needs `observed.et`. |
| `parameters` | list, at least one | required | The parameters and their ranges for the first iteration (below). |
| `iterations` | list, at least one | required | The iterations, in order (below). |
| `validation` | mapping | none | A split-sample validation after the last iteration (below). |
| `narrowing` | mapping of Morris class to `[low, high]` | the table in [How iterations chain](#how-iterations-chain) | The quantile interval (fractions, `0 <= low < high <= 1`) of the accepted runs that becomes the next range, for the classes named; the others keep their default. Example: `{"Low importance": [0.20, 0.80]}`. |

### `window`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `start` | date `YYYY-MM-DD` | none | First day compared. |
| `end` | date `YYYY-MM-DD` | none | Last day compared. |

The window clips the observed and simulated daily flow, the observed flow the observed BFI is computed from, and the months of observed ET. Without a window, every day both series have is used.

### `observed`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `flow` | path | required | Daily flow, `channel,date,flow`. |
| `et` | path | none | Monthly ET by landscape unit, `lsu,date,et_mm`. Without it there is no ET criterion. |
| `et_value` | text | `et_mm` | The value column of the ET file. |
| `et_coverage` | text | none | A coverage column; months below 0.5 or empty are left out. |

### `gauges`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `rc` | list of channel ids, at least one | required | Runoff-coefficient gauges (usually the outfall). |
| `fit` | list of channel ids | the `rc` gauges | Gauges for NSE and KGE. |
| `bfi` | list of channel ids | none | BFI gauges; each must be a subbasin outlet. Without them there is no BFI criterion. |
| `positions` | mapping of channel id to `inlet`, `middle` or `outlet` | `outlet` for every gauge | Where a gauge sits along its channel, as on the Evaluation screen: `inlet` reads the channel's inflow, `middle` the mean of inflow and outflow, `outlet` its outflow. Useful on long channels whose gauge is near the upstream end. |

Every gauge must be a channel of `chandeg.con` and have observed flow.

```yaml
gauges:
  rc: [33]
  bfi: [73, 79]
  positions: {79: inlet}   # gauge 79 sits near the start of its channel
```

A gauge at `inlet` or `middle` needs a SWAT+ executable that writes the channel water balance of `object.prt` (`cha_fp`): rev 61.0.2 does; the rev 61.0.1 executable shipped with the SWAT+ Editor leaves that file empty, and the runs then fail with a message that says so. The inflow it gives matches the `flo_in` of `channel_sdmorph_day` (within 0.4 % on the mean, on a rev 61.0.2 run of a 153-channel basin); it was not checked on a project with gwflow active.

### `parameters` (and `add_parameters`)

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | text | required | The `cal_parms.cal` name written to `calibration.cal`. |
| `change` | `absval`, `pctchg` or `abschg` | required | Replace the value, change it by a percentage, or add to it. |
| `min`, `max` | numbers, `min` below `max` | required | The range values are drawn from. |
| `label` | text | the `name` | The key of the parameter in parameter sets, CSV columns, `drop` and `auto_drop_protect`. |

Keys (the `label`, or the `name` when there is no label) must be distinct, and one name can be changed only once per run. Use `label` when you want a different short name, for example `{name: alpha, change: absval, min: 0.001, max: 0.3, label: alpha_bf}`.

### `iterations`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | text, as for the top-level `name` | required | Distinct per iteration; names the iteration's folder and its seeds. |
| `step` | `annual`, `monthly` or `daily` | `annual` | The time step of NSE and KGE (none at `annual`). |
| `morris` | mapping, or `null` | `{trajectories: 15, delta: 0.2}` | The Morris screening; `null` reuses the classes of the last iteration that screened. The first iteration must screen. |
| `runs` | integer, at least 2 | 250 | Parameter sets drawn and run. |
| `rc_tolerance_pct` | number above 0 | 20 | Largest accepted `e_RC`, in percent. |
| `bfi_tolerance_pct` | number above 0 | 20 | Largest accepted `e_BFI`, in percent. |
| `et_tolerance_pct` | number above 0 | 20 | Largest accepted `e_ET`, in percent. |
| `nse_min` | number | none | Smallest accepted NSE (monthly or daily steps only). |
| `kge_min` | number | none | Smallest accepted KGE (monthly or daily steps only). |
| `add_parameters` | list of parameters | none | Parameters added at the start of this iteration, with their own ranges. |
| `drop` | list of keys | none | Parameters removed at the start of this iteration. |
| `auto_drop_threshold` | number | none | After this iteration's Morris, parameters whose `mu_star` on `E_agg` is at or below it are left out. |
| `auto_drop_protect` | list of keys | none | Parameters `auto_drop_threshold` never leaves out. |

Leaving `morris` out does **not** skip the screening: the default runs one with 15 trajectories. Write `morris: null` to reuse the previous classes.

Two combinations are refused: `nse_min` or `kge_min` on an annual iteration (NSE and KGE are only scored at a monthly or daily step), and `auto_drop_threshold` with `morris: null` (it needs the iteration's own screening).

### `morris`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `trajectories` | integer, at least 2 | 15 | Trajectories `r`; the screening makes `r (p + 1)` runs for `p` parameters. |
| `delta` | number between 0 and 1 | 0.2 | The step of each move, in the normalized range. |

### `validation`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `first_year` | integer | required | First simulated year of the validation runs. |
| `last_year` | integer | required | Last simulated year. |
| `warmup_years` | integer, at least 0 | 0 | Years simulated before printing (`nyskip`). |

The validation prints, and is evaluated over, `first_year + warmup_years` to `last_year`; a period that prints no year is refused. The top-level `window` does not apply to it. See [Validation](#validation-split-sample-test).

### Paths

Relative paths in `project`, `executable` (a single path), `runs_dir`, `observed.flow` and `observed.et` are taken from the YAML file's folder. When `executable` is a list, a relative program path in it is taken from the YAML file's folder if the file is there; otherwise it is left as written, and the runner looks for it from the folder the command runs in, then on PATH (so `[python, script.py]` works).

## Criteria and acceptance

Every run of a step is scored with the iteration's criteria. Runs that did not finish (SWAT+ failed, timed out, or its outputs could not be read or scored) are never accepted and give no Morris effect.

### Runoff coefficient: `e_RC`

```text
e_RC = | mean(Q_sim) - mean(Q_obs) | / mean(Q_obs)
```

The means are taken over the days of the window that both series have, at each RC gauge. Precipitation is the same on both sides, so this is the relative error of the long-term runoff coefficient. With several RC gauges, `e_RC` is their median.

### Baseflow index: `e_BFI`

```text
BFI_sim = sum_i( flo_cha_i * area_i * 10 ) / ( mean(Q_sim) * 86400 * 365 )
e_BFI   = median over the BFI gauges of | BFI_sim - BFI_obs | / BFI_obs
```

- `flo_cha_i`: the average annual aquifer-to-channel flow (mm over the aquifer's area, `aquifer_aa`) of the floodplain aquifer of each subbasin whose outlet is the gauge or upstream of it; `area_i` in ha (`mm * ha * 10` is m3).
- `Q_sim`: the simulated daily flow at the gauge over the window, in m3/s.
- `BFI_obs`: computed from the observed daily flow at the gauge in the window, missing days dropped, as HMSCal's `bfi_targets.csv` defines it: the Eckhardt baseflow filter with the recession constant estimated from the series and `BFImax` from its Q90/Q50 ratio, then `BFI = sum(baseflow) / sum(Q)`.

### Evapotranspiration: `e_ET` (optional)

Only with `observed.et`. For each landscape unit (LSU), the relative error of the mean monthly ET over the months both series have; `e_ET` is the median over the LSUs. The simulated ET of an LSU is its `et` in `lsunit_wb_mon`, the month's total in mm (SWAT+ sums the daily ET over the month; the HRU values enter by their share of the LSU).

### NSE and KGE

At a monthly or daily step only, at the fit gauges: on the paired daily values (`daily`), or on the monthly means of the paired days (`monthly`). With several fit gauges, NSE and KGE are each the median over gauges.

```text
KGE   = 1 - sqrt( (r - 1)^2 + (alpha - 1)^2 + (beta - 1)^2 )
        r: correlation, alpha = sd(sim) / sd(obs), beta = mean(sim) / mean(obs)
e_NSE = max(0, 1 - min(NSE, 1))
e_KGE = max(0, 1 - min(KGE, 1))
```

### Aggregate error: `E_agg`

```text
annual:          E_agg = e_RC + e_BFI + e_ET
monthly, daily:  E_agg = e_RC + e_BFI + e_ET + e_NSE + e_KGE
```

Unit weights; a term without observed data (no BFI gauges, no observed ET) is left out. Morris ranks the parameters on `E_agg`.

### Acceptance

A run is accepted when all of these hold:

- `e_RC <= rc_tolerance_pct / 100`;
- `e_BFI <= bfi_tolerance_pct / 100`, when there are BFI gauges;
- `e_ET <= et_tolerance_pct / 100`, when there is observed ET;
- `NSE >= nse_min` and `KGE >= kge_min`, when the iteration sets them.

The tolerances default to 20 %. The `failed` column of `scores.csv` lists the criteria a run missed (`rc`, `bfi`, `et`, `nse`, `kge`), or `score: <reason>` when a run that finished could not be scored.

### Differences from the published HMSCal configuration

- **Relative tolerances.** Tolerances are relative errors in percent. HMSCal's configuration uses absolute limits of 0.10 on RC and on BFI; on URU that is about 19 % of the observed RC (0.519) and 18-20 % of the observed BFI at gauges 73, 79 and 194, close to the 20 % default.
- **No PBIAS criterion.** HMSCal also limits |PBIAS| at the outlet (10 % in iteration 2, 15 % in iterations 3 and 4). Here, `e_RC` at the outfall over the paired days is the long-term PBIAS, so it is not a separate criterion; set `rc_tolerance_pct` on those iterations for a tighter limit.
- **Seeds.** HMSCal sets `seed: 123` in each iteration's file. SWAT+ Studio takes one base seed and derives a separate seed for each step from it and the step's name.
- **ET.** ET by landscape unit is an optional criterion, used only when an observed ET file is given.
- **Sampling.** HMSCal draws its calibration runs uniformly. Here Latin Hypercube is the default, and `sampling: random` draws uniformly.

## How iterations chain

Each iteration goes through these steps:

1. **Parameters.** The first iteration starts from `parameters`; each later one from the previous iteration's narrowed ranges. Then `drop` removes parameters (an unknown key is an error) and `add_parameters` appends new ones with their own ranges (repeating a key is an error).
2. **Morris screening** (unless `morris: null`). `r` trajectories of `p + 1` runs in the normalized ranges: each starts at a uniform random point and moves the parameters one at a time, in the listed order, by `+delta` when the coordinate is at most `1 - delta`, else by `-delta`. Each move gives an elementary effect per metric (the change of the metric over the change of the moved coordinate). `mu_star` (the mean absolute effect) and `sigma` (the sample standard deviation of the effects) are computed for each parameter and metric, and the parameters are classed on `E_agg` (table below). Then `auto_drop_threshold`, when set, leaves out the parameters with `mu_star` at or below it, except those in `auto_drop_protect`.
3. **Classes reused** (`morris: null`). The classes of the last iteration that screened are used. A parameter added in this iteration has no class and counts as "Not screened".
4. **Sampling.** `runs` parameter sets are drawn from the current ranges, by Latin Hypercube (each parameter has one value in each of `runs` equal strata of its range) or uniformly.
5. **Runs and scores.** The sets run in parallel and are scored and accepted as in [Criteria and acceptance](#criteria-and-acceptance). At least two runs must be accepted; otherwise the scores are written (the step shows as finished, with what each run missed) and the command stops, suggesting to relax the tolerances or draw more runs.
6. **Narrowing.** For each parameter, the new range is a pair of quantiles of its values in the accepted runs, chosen by its Morris class, rounded to three decimals. If a rounded range collapses (the low end is not below the high end), the command stops with a message naming the parameter.

| Morris class | Rule (on `E_agg`) | New range |
|---|---|---|
| High importance + interaction | `mu_star` and `sigma` above their means over the parameters | Q5-Q95 |
| High importance | `mu_star` above its mean, `sigma` not | Q10-Q90 |
| Low importance | otherwise, also when `sigma` is missing | Q25-Q75 |
| Not screened | no class (added after the last screening) | Q5-Q95 |

The quantiles are of type 8 (median-unbiased), as in R; the top-level `narrowing` replaces the interval of the classes it names. The narrowed ranges are the next iteration's starting ranges; those of the last iteration are reported and written to its `ranges.csv`.

**Seeds.** Every step draws from a generator derived from the base `seed` and the step's name, `<iteration>/morris` or `<iteration>/sample`. Steps never reuse each other's draws, every step can be reproduced from the base seed alone, and renaming an iteration changes its draws.

**Dropped parameters.** A parameter left out by `drop` or `auto_drop_threshold` is no longer written to `calibration.cal`, so it keeps the project's value in that iteration and the following ones, unless `add_parameters` brings it back.

## Validation (split-sample test)

With a `validation` block, the command ends with a split-sample test, as HMSCal's `run_val.R` does:

1. Each accepted parameter set of the last iteration runs once more, over `first_year` to `last_year`. Nothing is drawn, so this step uses no seed.
2. In each validation worker, `time.sim` is rewritten to simulate whole years `first_year` to `last_year` (`day_start` and `day_end` 0; the time step is kept), and in `print.prt` `nyskip` is set to `warmup_years` and the print-period fields (`day_start`, `yrc_start`, `day_end`, `yrc_end`) to 0, so the printed years are `first_year + warmup_years` to `last_year`. The printed objects are trimmed as for the iterations.
3. The observed targets are taken over the printed years (1 January of `first_year + warmup_years` to 31 December of `last_year`): the observed flow, the observed BFI of each gauge and the observed ET. The top-level `window` does not apply.
4. Each run is scored and judged with the last iteration's criteria (its step, tolerances and NSE and KGE minimums). The `accepted` column of `validation/runs/scores.csv` shows which sets are still accepted over the validation years.

For URU, HMSCal's validation simulates 1986-1999 with 4 warm-up years, so it is evaluated over 1990-1999:

```yaml
validation: {first_year: 1986, last_year: 1999, warmup_years: 4}
```

The `validation` block is part of the configuration, so adding it to a calibration that has already finished starts a new `<name>_v<N>` folder and runs every iteration again. To run only the validation, pass the finished calibration's folder with `--root`: its steps still match their saved batches and are not run again.

## How runs are executed

- **Workers.** Each parallel run has its own worker folder, `w01`, `w02`, ..., a copy of the project's input files. Output files of earlier runs, sub-folders, and files SWAT+ never reads (archives, executables, documents, images, databases) are left out. Copies are used rather than hardlinks, because SWAT+ opens its inputs for reading and writing. The worker folders are created once and shared by every step of the calibration. Before every step, `print.prt`, `time.sim` and `object.prt` are copied fresh from the project into each worker, so a step never inherits the edits of another (the validation's `time.sim`, for example).
- **Worker settings.** In each worker, `file.cio` names `calibration.cal` on its `chg` line and `object.prt` on its `simulation` line. `object.prt` asks for the daily total flow of each gauge channel, and for the channel water balance (`cha_fp`, which holds the inflow) of the gauges at `inlet` or `middle`. `print.prt` is trimmed to `basin_wb` (average annual), `aquifer` (average annual, with BFI gauges) and `lsunit_wb` (monthly, with observed ET); every other object is off, and so are `csvout`, `dbout`, `cdfout`, `mgtout`, `hydcon` and `fdcout`. `nyskip` and the print period are kept, except in the validation (see [Validation](#validation-split-sample-test)).
- **One run.** The worker's outputs from the previous run are cleared, `calibration.cal` is written with one line per parameter (no conditions, so each change applies to every object of the parameter's type), and the executable runs with the worker as its working folder, at below-normal priority on Windows. A run is `ok` when it exits with code 0 and its console output (kept as `swatplus_stdout.txt` in the worker) holds SWAT+'s closing message `Execution successfully completed`.
- **What is kept per run**, in the step's `runs.sqlite`: the daily flow at the gauges (m3/s, from the first printed year, at each gauge's position), the average annual `flo_cha` of the floodplain aquifers upstream of the BFI gauges, and the monthly ET of the compared LSUs.
- **Failures.** A step stops after 5 runs in a row that are not `ok`, with the last run's message. The runs it finished stay saved.
- **Sleep.** On Windows the computer is kept from sleeping while a step runs.
- **Interruption.** Ctrl+C stops the running SWAT+ processes; their runs stay pending and run on resume.

## Where results go

Each calibration has one folder, `swatplus_studio_v1/runs/calibration/<name>_v<N>` inside the project's `TxtInOut` (or under `runs_dir`, or the `--root` folder): the same `swatplus_studio_v1/` folder that holds the observed data, the other runs and SWAT+ Studio's own files (`app/`). SWAT+ reads only the files of its `TxtInOut`, and the runner copies only files into its workers, so the folder never takes part in a run. The workers, copies of the input files shared by every step, are kept in `swatplus_studio_v1/app/cache/workers/calibration-<name>_v<N>/` while the calibration runs and removed when its last step ends (in `<root>/workers/` for a calibration under `runs_dir`).

```text
<name>_v<N>/
  calibration.json          the configuration of this folder
  iteration1/
    morris/
      runs.sqlite
      design.csv  effects.csv  indices.csv  classes.csv  scores.csv
    runs/
      runs.sqlite
      ranges.csv  scores.csv
  iteration2/
  ...
  validation/               only with a validation block
    runs/
      runs.sqlite
      scores.csv
```

An iteration with `morris: null` has no `morris/` folder. A step's `scores.csv` is written last; its presence marks the step as finished.

| Table | Contents |
|---|---|
| `runs.sqlite` | The step's batch record (project, executable, parameters, a fingerprint of the input files, the gauges and printed objects), one row per run (`run_id`, parameter values, status, worker, start time, seconds, message), and the kept outputs (`out_flow`, `out_aquifer`, `out_et`). |
| `scores.csv` | One row per run: `run_id`, `status` (`ok`, `failed`, `timeout`), `worker`, `started`, `seconds`, `message`, one column per parameter key, then `e_rc`, `e_bfi`, `e_et`, `nse`, `kge`, `e_agg`, `accepted` and `failed`. |
| `design.csv` | The Morris design in normalized coordinates (0 to 1): one column per parameter key, `trajectory`, and `step` (0 for the starting point, `j` when the `j`-th parameter moved). |
| `effects.csv` | One row per move and metric: `trajectory`, `step`, `parameter`, `metric`, `delta_x`, `delta_y`, `ee`. |
| `indices.csv` | `parameter`, `metric`, `mu_star`, `sigma`, `n_ee`, for each metric (`e_rc`, `e_bfi`, `e_et`, `nse`, `kge`, `e_agg`). |
| `classes.csv` | The `e_agg` rows of `indices.csv` with the Morris class (`group`). |
| `ranges.csv` | `parameter`, `group`, `n_runs` (accepted runs), `post_min`, `post_max`, `q_low`, `q_high`, `new_min`, `new_max`, `median`. |

### Resuming

Run the same command again. The command looks through the `<name>_v<N>` folders, newest first, and resumes in the first one whose `calibration.json` equals the current configuration; if none does, it starts a new `<name>_v<N+1>`. Any change to a value of the configuration, a tolerance included, therefore starts a new folder (comments and layout do not count). Relative paths are compared once resolved, so moving the YAML file to another folder also starts a new one.

On resume:

- a finished step (its `scores.csv` exists) is not run again, and its failed and timed-out runs stay as they are, so resuming never changes what a finished step found;
- an unfinished step runs its pending runs and retries its failed and timed-out ones.

Scores, acceptance and the CSV tables are computed again from `runs.sqlite` each time the command runs, and the observed files are read again. Keep the observed files unchanged during a calibration.

Each step's `runs.sqlite` holds a fingerprint of the project's input files (names, sizes and modification times) and the step's parameter sets. If either no longer matches (the project's inputs changed after the calibration started, for example), the command stops and asks you to start a new calibration: another `name`, or another folder with `--root`.

## Following a calibration

The three ways below only read the calibration folder, so they can be used while `calibrate` runs, from another terminal.

**From the command line**, `runs` counts the runs of every step (ok, failed, timed out, pending), with the mean run time and a rough time left:

```bash
uv run swatplus-studio runs C:/SWAT/URU/swatplus_studio_v1/runs/calibration/uru_v1
uv run swatplus-studio runs C:/SWAT/URU/swatplus_studio_v1/runs/calibration/uru_v1/iteration1/runs --failures
```

`--workers` sets the parallel runs of the time-left estimate, `--failures` lists the failed and timed-out runs with their messages, and `--export <folder>` writes one batch's runs and kept outputs as CSV.

**In the UI**, the Calibration screen of `serve` shows the calibration as blocks: a sensitivity analysis (Morris) and a calibration per iteration, or only the calibration when the iteration has `morris: null`. Each block shows its progress, the Morris classes or the accepted runs and narrowed ranges, and the validation follows the last block.

```bash
uv run swatplus-studio serve C:/SWAT/URU --static-dir ui/dist                                  # the calibration started or resumed last
uv run swatplus-studio serve C:/SWAT/URU --static-dir ui/dist --calibration calibration.yaml   # this YAML's calibration
```

Open the UI at the address `serve` prints: it carries the session key the API asks of every request. Without `--calibration`, the screen shows the project's calibration started or resumed last (in `swatplus_studio_v1/runs/calibration`). `--calibration` takes a calibration folder or the YAML; a YAML whose calibration has not started shows the plan, every block not run yet, with the configured ranges. The folder is read again on every page load, so reloading the page shows the latest progress. A step that started but saved no run for a while (three mean run times or twice `timeout_s`, whichever is longer, and at least 15 minutes; two hours while no run of the calibration has finished) shows as stopped: the calibration was interrupted, and running `calibrate` again resumes it. Until an iteration finishes, the blocks after it show the ranges it will narrow.

**A review with an explanation**, `review`, reports what the folder holds as findings, like `check` and `evaluate` do for a project, and the LLM explains them:

```bash
uv run swatplus-studio review C:/SWAT/URU/swatplus_studio_v1/runs/calibration/uru_v1
uv run swatplus-studio review calibration.yaml --skip-llm   # the findings only, no LLM call
```

| Rule | Reports |
|---|---|
| `cal.plan` | The configuration iteration by iteration (scale, Morris settings or the classes reused, runs, acceptance limits, parameters added or dropped) and the status of each step. |
| `cal.step_progress` | Each step that started and has not finished: running (info) or stopped (warning). |
| `cal.failed_runs` | Each step with failed or timed-out runs (warning), with the most common messages. |
| `cal.morris_classes` | Each finished screening: the parameters by Morris class, with `mu_star` and `sigma` on `E_agg`, and those auto-drop left out. |
| `cal.acceptance` | Each finished iteration: the runs accepted, how many ok runs missed each criterion (and how many missed only that one), and the best accepted run. |
| `cal.narrowing` | Each finished iteration: per parameter, the tested range, the accepted runs' range and median, and the narrowed range with its share of the tested width. |
| `cal.validation` | The validation: how many accepted sets stay accepted over the validation years (a warning when none does), and which criteria the others missed. |

The rules report facts from the folder and set no targets of their own (for the share of accepted runs, or how much a range should narrow). `hru.can_max_uniform`, a setup rule, runs too: a canopy storage shared by every plant community is something no parameter change can repair. The LLM explains the findings with the Module 2 prompt, grounded in the SWAT+ I/O documentation on the calibrated parameters; it does not choose parameter values, ranges or tolerances. The options are those of `evaluate`: `--skip-llm`, `--provider`, `--model` and `--no-stream`.

## Time and disk

Measured on the author's 8-thread laptop with URU (211 channels, 12,458 HRUs):

- **Run time**: about 90 s per simulated year per run, warm-up years included. URU simulates 14 years (1976-1989), about 21 min per run.
- **Parallel runs**: 7 workers (8 logical cores) give about 3 times the throughput of one run at a time, so about 7 min per run on average. The app runs 4 at once unless "Parallel processing (CPUs)" in Settings says otherwise (up to the computer's logical cores).
- **Run count**: a screened iteration makes `trajectories * (p + 1) + runs` runs. The example below makes 225 + 250 (iteration 1, 14 parameters), 225 + 250 (iteration 2), 285 + 250 (iteration 3, 18 parameters) and 250 (iteration 4): 1,735 runs, roughly 200 hours of computing on that laptop. The validation adds one run per accepted set of the last iteration (at most its `runs`), each simulating `last_year - first_year + 1` years (14 for 1986-1999).
- **Outputs**: the trimmed prints write about 3 MB per 2-year run instead of 340 MB with the project's own `print.prt`. Each worker holds the outputs of its last run only.
- **Workers**: each worker is a copy of the input files, about 69 MB on URU, so 7 workers take about 0.5 GB. The command asks for that much free space plus 1 GB before creating them.

## Complete example

The four iterations of HMSCal on URU: an annual water-balance iteration (RC and BFI), a monthly one, a daily one that adds four routing parameters, and a second daily one that reuses iteration 3's Morris classes, followed by HMSCal's validation over 1990-1999. Parameter names, change types and initial ranges are those of HMSCal's `iteration1.yaml`; the routing parameters are those of its `iteration3.yaml`; the validation period is that of its `validation.yaml`.

```yaml
# URU: the four iterations of HMSCal (annual, monthly, daily, daily)
name: uru
project: C:/SWAT/URU
executable: C:/SWAT/URU/swatplus-61.0.2.61-ifx-win_amd64-Rel.exe
seed: 123
sampling: lhs                   # lhs (default) | random
# workers: 7                    # default: Settings, "Parallel processing (CPUs)" (4 unless changed)
# timeout_s: 3600               # default: no time limit per run
window: {start: 1980-01-01, end: 1989-12-31}

observed:
  flow: obs/flow.csv            # channel,date,flow (daily, m3/s)
  # et: obs/et.csv              # lsu,date,et_mm (monthly, mm, by LSUID), optional

gauges:
  rc: [33]                      # the outfall; also the NSE / KGE gauge (fit defaults to rc)
  bfi: [73, 79, 194]            # subbasin outlets with observed flow

parameters:                     # iteration 1 ranges (HMSCal iteration1.yaml)
  - {name: cn2, change: pctchg, min: -25, max: 25}
  - {name: awc, change: pctchg, min: -25, max: 25}
  - {name: esco, change: absval, min: 0.01, max: 1.00}
  - {name: epco, change: absval, min: 0.01, max: 1.00}
  - {name: perco, change: absval, min: 0.01, max: 1.00}
  - {name: canmx, change: absval, min: 0.0, max: 10.0}
  - {name: latq_co, change: absval, min: 0.01, max: 1.00}
  - {name: petco, change: absval, min: 0.80, max: 1.20}
  - {name: revap_co, change: absval, min: 0.02, max: 0.20}
  - {name: cn3_swf, change: absval, min: 0.00, max: 1.00}
  - {name: flo_min, change: absval, min: 0.00, max: 3.00}
  - {name: bf_max, change: absval, min: 0.10, max: 1.50}
  - {name: revap_min, change: absval, min: 0.00, max: 2.00}
  - {name: alpha, change: absval, min: 0.001, max: 0.30, label: alpha_bf}

iterations:
  - name: iteration1            # annual water balance: RC and BFI only
    step: annual
    morris: {trajectories: 15, delta: 0.20}
    runs: 250

  - name: iteration2            # monthly flow at the outfall
    step: monthly
    morris: {trajectories: 15, delta: 0.20}
    runs: 250
    nse_min: 0.70
    kge_min: 0.70

  - name: iteration3            # daily flow, routing parameters added
    step: daily
    morris: {trajectories: 15, delta: 0.20}
    runs: 250
    nse_min: 0.50
    kge_min: 0.50
    add_parameters:
      - {name: surlag, change: absval, min: 1, max: 24}
      - {name: lat_ttime, change: absval, min: 0.5, max: 180, label: lattime}
      - {name: chn, change: absval, min: 0.02, max: 0.07}
      - {name: ovn, change: pctchg, min: -50, max: 50}

  - name: iteration4            # daily flow again, on iteration 3's Morris classes
    step: daily
    morris: null
    runs: 250
    nse_min: 0.50
    kge_min: 0.50

validation:                     # iteration 4's accepted sets over 1986-1999, judged on 1990-1999
  first_year: 1986
  last_year: 1999
  warmup_years: 4
```

`obs/flow.csv` is read from the YAML file's folder. The tolerances are the 20 % defaults; see [Differences from the published HMSCal configuration](#differences-from-the-published-hmscal-configuration) for how they relate to HMSCal's limits.

## From the app: the Calibration screen

The Calibration screen of the app runs the same engine without a YAML file, one block at a time:

- Its four steps set up the calibration: the observed stations imported on Home and the period compared, the criteria and the station each uses, the parameters of each scale (from the project's `cal_parms.cal`), then the blocks. The setup is kept in `swatplus_studio_v1/app/settings/calibration_setup.json`.
- It always has three iterations, annual, monthly and daily (`iteration1` to `iteration3`), each with its own Morris screening: six blocks. The runs per block, the sampling, the Morris trajectories and step, the acceptance limits and the narrowing quantiles are the ones of Settings, Calibration advanced options.
- The SWAT+ executable is the one chosen on the Run screen, and the runs simulate the period set there: the period compared must lie inside the days the model prints.
- "Run block N" starts the next block in the background; it can be stopped and resumed, and the screen follows it as it follows a calibration started from the command line. A block opens when the one before it has finished, and after a calibration only when it accepted at least two parameter sets.
- The ET criterion uses the observed ET imported on Home (by LSU, see [Evaluation: ET by landscape unit](#evaluation-et-by-landscape-unit)); it compares every LSU of that file.
- The calibration lives in `swatplus_studio_v1/runs/calibration/v<N>`, with its `calibration.json`, the observed flow of its stations (`observed_flow.csv`) and, with the ET criterion on, the observed ET (`observed_et.csv`), so `swatplus-studio runs` and `swatplus-studio review` read it like any other. "Reset all" (the round button after the six blocks) deletes it, with the runs of every block, the calibrated model it gave the Evaluation and the validations, and keeps the setup (Data, Criteria, Parameters): the next calibration starts from block 1. To keep a calibration and start another, start a new project on Home. The observed BFI of the stations, as the calibration uses it, is kept in `swatplus_studio_v1/observed/bfi/bfi_proxy.csv` (channel, station, period, BFI).
- Not in the app yet: the split-sample validation, `morris: null` iterations and automatic parameter dropping.

## From the app: a sensitivity analysis on its own

The Run step's Sensitivity Analysis screen runs one Morris screening (the LH-OAT design of [`morris`](#morris)) outside a calibration, to see which parameters move the model before calibrating it:

- The parameters start as ten standard ones (`cn2`, `awc`, `esco`, `epco`, `perco`, `latq_co`, `alpha` as `alpha_bf`, `flo_min`, `revap_co`, `surlag`, with the calibration's starting ranges); any other parameter of the project's `cal_parms.cal` can be added, and each one's change type and range edited. The design is the trajectories `r` and the step (a fraction of each range); the seed is 123. SWAT+ runs `r (p + 1)` times.
- The runs use the executable, period and warm-up of the Run SWAT+ screen and as many workers as a calibration ("Parallel processing (CPUs)" in Settings, 4 by default); a calibration block or a single run waits while the analysis runs.
- Each run is read for the basin's average annual water yield, ET, surface runoff, lateral flow and percolation (`basin_wb_aa`), and at each observed station paired on Home for its mean daily flow and, with observed daily flow, the NSE and KGE of the daily flows and of their monthly means and the PBIAS, over the days both series have. mu*, sigma and the Morris class (as in a calibration: above the means of the parameters) are computed for each of these responses.
- The analysis lives in `swatplus_studio_v1/runs/sensitivity/v<N>`: `sensitivity.json` (the analysis, a hash of the input files and of the observed flow), `runs.sqlite`, and once it ends `parameters.csv`, `design.csv` (the trajectories in the unit hypercube), `runs.csv` (each run's trajectory, step, status, parameter values and responses), `effects.csv` (each elementary effect), `morris.csv` (mu*, sigma, the number of effects and the class per parameter and response) and `observed_flow.csv`. Running the same analysis on the same input files and observed flow resumes, or reopens, the same folder; anything else starts `v<N+1>`. Its worker folders are in `swatplus_studio_v1/app/cache/workers/sensitivity-v<N>/` while it runs and removed when it ends.
- In Python: `swatplus_studio.calibration.sensitivity.run_sensitivity(SensitivityConfig(...))`.

## Evaluation: ET by landscape unit

Observed ET is imported on Home, once per project: one CSV with the mean ET of each LSU polygon by month (the format of `observed.et` above), such as the Weather Extractor's polygon download over the QSWAT+ LSU shapefile, from MODIS or OpenET. A file with several datasets (`modis_et_mm`, `openet_et_mm`) keeps one, chosen on Home; months its `<dataset>_valid_fraction` puts below 0.5 are left out, and LSUs the project does not have are listed and left out. The import is kept in `swatplus_studio_v1/observed/et/et_lsu.csv` (`lsu,date,et_mm`) with `et_lsu.json`.

The Evaluation screen's Evapotranspiration section sets it against the simulated ET of every LSU (`lsunit_wb_mon`: the run must print `lsunit_wb` monthly, which the Run screen's recommended outputs do). For each LSU it shows the mean ET of each calendar month and month by month, the mean month observed and simulated, and the bias `(simulated - observed) / observed` over the months both series have; the median of the absolute biases is the calibration's `e_ET`. When an LSU has no month in common, each curve is drawn over its own years and no bias is computed. No threshold is applied.

The MODIS pixel is 500 m (25 ha): a small floodplain LSU covers few pixels, so its observed ET leans on the pixels around it. On URU the median LSU is 58 km², and one of its 422 LSUs is smaller than a pixel.

## Current limits

- Each parameter change applies to every object of its type; there are no per-subbasin, per-layer or conditional changes yet.
- The stop after 5 runs in a row that are not `ok`, and the ET coverage threshold of 0.5, are fixed.
