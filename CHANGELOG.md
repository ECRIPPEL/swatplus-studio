# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **`chat` command.** `swatplus-ai chat <project> [--observed <folder>]` answers questions about a project, grounded in its setup and evaluation findings and in I/O-docs passages retrieved for each question; citations are checked as in `check`. Transcripts are saved in `<project>/.swatplus-ai/chats/` (`--no-save` to skip) and `--resume <id|last>` continues one.
- **UI assistant bar.** `serve` answers the assistant bar through `/api/assistant` with the same grounded chat (`--provider` / `--model`; the mock backend without a key); the compact bar asks for short answers, the expanded panel for full ones. The sidebar shows the provider and model in use.
- **Crops harvested with zero yield.** `basin_crop_yld_yr.txt` is parsed, and the evaluation rule `crop.harvest_zero_yield` reports each plant that a harvest operation removed nothing from in some year (a positive harvested area next to a zero yield), with a note when the file is not listed in the last run's `files_out.out`.
- **Management log checks.** `mgt_out.txt` is read as a stream (tens of MB on a basin), and two evaluation rules use it: `mgt.harvest_zero_yield` reports, per plant, harvests that removed nothing and splits them by cause (no biomass: the plant had not grown; biomass but no yield: the harvest itself), and `mgt.plant_already_growing` reports scheduled plantings SWAT+ skipped because the previous planting was never ended by a kill.
- **`plants.plt` is parsed** (plant type, days to maturity, harvest index). When a plant's harvests found biomass but no yield, `mgt.harvest_zero_yield` names the plant's parameters and the harvest operations used (from `management.sch` and `lum.dtl`, with their `harv.ops` type and efficiency); for a grain harvest it explains that SWAT+ forms seed only after half of the heat units to maturity.
- **`calibrate` command (Module 2).** `swatplus-ai calibrate <calibration.yaml>` runs the user's HMSCal sequence on the batch runner: each iteration screens its parameters with Morris (or reuses the previous classes), draws its parameter sets (LHS or uniform, one base seed with a seed per step), runs and scores them, accepts the runs within its tolerances and narrows the ranges for the next iteration; iterations can add or drop parameters. An optional `validation` block then runs the last iteration's accepted sets over other years (split-sample test, with the observed targets of those years) and reports how many are still accepted. The YAML names the project, the executable, the observed flow (and ET), the RC, fit and BFI gauges, the evaluation window, the parameters and the iterations. Every step is a batch under `<project>/.swatplus-ai/runs/<name>_v<N>/` with its tables as CSV (scores, Morris effects, indices and classes, narrowed ranges); the worker folders are shared by all steps, and running the command again resumes an interrupted calibration (a finished step keeps its failed runs as they were, so resuming never changes its result).
- **`calibration.cal` and `object.prt` are parsed** (`file.cio` `chg` slot 2 and `simulation` slot 3): each parameter change with its layer, year and day limits, its object list (ranges expanded as SWAT+ does) and its condition lines, and each object hydrograph SWAT+ is asked to print. Unknown change, object or hydrograph types, `object.prt` rows whose number is not their position, file names longer than SWAT+'s 26 characters, and values SWAT+ ignores are recorded as parser drift.
- **`runs` command.** `swatplus-ai runs <folder>` shows how far a calibration (every step) or one batch is from its `runs.sqlite` files, also while it runs: runs ok, failed, timed out and pending, the mean run time and a rough time left (`--workers`); `--failures` lists the failed runs with their messages and `--export` writes a batch's runs and kept outputs as CSV. Docs: `docs/calibration.md` describes the calibration YAML and how a calibration runs.
- **Morris screening and range narrowing (`swatplus_ai.calibration.morris`).** A port of HMSCal's LH-OAT: `r` trajectories of `p + 1` runs that move one parameter at a time by ±delta (0.20 by default), elementary effects on the normalized coordinates, `mu_star` and `sigma` per parameter and metric, the three Morris classes (cut-offs at the means over the parameters), and the narrowed ranges from the accepted runs (Q5-Q95, Q10-Q90 or Q25-Q75 by class, R's type-8 quantile), with an optional auto-drop of insensitive parameters. On the URU thesis runs, `mu_star` and `sigma` match the R outputs of the three screenings to 1e-14 and the narrowed ranges of the four calibration iterations match exactly.
- **Calibration criteria and run outputs (`swatplus_ai.calibration`, Python API).** Each run keeps the daily flow at the gauges, the average annual aquifer-to-channel discharge (`flo_cha`) of the floodplain aquifers upstream of the BFI gauges, and the monthly ET of chosen subbasins (the area-weighted mean of their routing units, from `lsunit_wb_mon`); BFI gauges must be subbasin outlets. A run is scored with relative errors against the observed data: `e_RC` (mean flow at the outfall over the paired days, the long-term runoff-coefficient error), `e_BFI` and `e_ET` (medians over gauges and subbasins), and at a monthly or daily step `e_NSE = max(0, 1 - min(NSE, 1))` and `e_KGE`. The aggregate error for Morris is their unweighted sum; a run is accepted when each relative error is within its tolerance (20 % by default) and NSE and KGE reach the iteration's minimum.
- **Observed data in long CSV tables.** `read_flow_long` reads daily flow as `channel,date,flow` and `read_et_long` monthly ET per subbasin as `subbasin,date,et_mm` (another value column, such as `modis_et_mm`, and a coverage column can be named), one file for every gauge or subbasin.
- **`topology` command and basin graph.** `swatplus-ai topology <project>` builds the graph of every channel, reservoir, aquifer and routing unit from the `*.con` files and writes `channels.csv`, `subbasins.csv`, `aquifers.csv` and `routing_units.csv` to `<project>/.swatplus-ai/topology/` (`--out` for another folder). No SWAT+ file says which subbasin a channel belongs to: it is found through the aquifer each routing unit recharges, the subbasin outlet is the channel the floodplain aquifer drains to (checked against the channel whose downstream leaves the subbasin), and subbasins take the QSWAT+ number (`gis_id = subbasin * 10 + 1` or `2`). Upstream queries pass through reservoirs and handle several outfalls; `notes.txt` lists what does not fit together (a reservoir no object routes to, an aquifer that does not drain to its subbasin's outlet).
- **Batch runner (`swatplus_ai.runner`), the run engine for calibration.** `run_batch` runs parameter sets in parallel worker folders (copies of the project's inputs, without outputs, archives, programs or documents; the project itself is never changed), one `calibration.cal` per run, with an optional timeout, at below-normal priority, and keeps the computer from sleeping while it runs (Windows). Each finished run is saved at once in the batch's `runs.sqlite` (the batch definition, every run with its parameter values, status, time and message, and the outputs the batch keeps), so an interrupted batch resumes where it stopped and a resumed batch must keep its parameters, settings and input files. Worker outputs can be cut to what a batch reads (`trim_print_prt`) and gauge flows printed alone through `object.prt` (`write_object_prt`, `read_object_flows`, in m³/s). Parameter sets come from Latin Hypercube or uniform sampling, with one base seed and a seed derived per step, or from a table (CSV, or the parameters of a SWATrunR `inputs.sqlite`, to rerun an earlier batch exactly).
- Every parsed output frame records in `attrs["listed_in_files_out"]` whether the last run listed the file, and the "Parser notes" of `check` and `evaluate` list the output files the last run did not write, since their values may not match it.

### Fixed
- `serve --static-dir` answers the UI's own routes (`/evaluation`, `/setup`) with the app, so a reload or a typed link no longer gets a 404.
- `hru.fk_consistency` builds its name lookups once (33 s down to 0.02 s on a 12,458-HRU project, which also shortens the `serve` startup).
- Without an LLM key, the mock backend echoes only the question instead of the whole prompt turn.

## [0.2.0a0] - 2026-11-02

### Added
- **SWAT+ Editor project folders.** `check` and `serve` accept an Editor project root as well as a TxtInOut folder; the root resolves to `Scenarios/Default/TxtInOut` (or to the only scenario when there is just one).
- **SWAT+ Editor v4 projects (SWAT+ rev 62) parse.** `print.prt` column 2 is read as `use_obj_lbls` from rev 61.0.2.61 on, `codes.bsn` accepts the optional `idc_till` and the SWAT+ Toolbox column labels.
- **"Parser notes" footer** in `check` output: unknown columns, files that `file.cio` switches off or renames, and output files that failed to parse.
- **Hidden key entry.** `swatplus-ai config set-key <provider>` prompts for the key with hidden input when it is omitted; `-` reads it from stdin. Passing the key as an argument still works.
- **`--project` option** on `logs list`, `logs show` and `logs export`. `logs show` also displays LLM call details and rule errors.
- **`sources:` field on rules and findings** for upstream URLs (e.g. the SWAT+ Fortran source). They reach the LLM prompt as plain links and the UI as citations labelled with the file name.
- **Host-header check** in `serve` when bound to a loopback address (guards against DNS rebinding).
- **Python 3.14** support; CI tests Python 3.11 to 3.14.
- **Daily and monthly output series.** `project.series` queries the `channel_sd`, `channel_sdmorph` and `aquifer` daily and monthly outputs by object name, variable and date without loading the whole file. Each file is converted once to a parquet cache in `<project>/.swatplus-ai/cache/outputs/<scenario>/`.
- **Observed streamflow loader** (`swatplus_ai.observed`) for the HMSCal multisite format: one `Date,Flow` file per gauge, `obs_index.csv` and `bfi_targets.csv`. Gauges are matched to channels through `chandeg.con`, and observed and simulated series are paired by day or month, with the gaps on each side counted.
- **Fit at the gauges.** `observed.project_gauge_fits` pairs the simulated `flo_out` of each gauge's channel with the observed flow, daily or monthly, and reports NSE, KGE, PBIAS and R², with the Moriasi et al. (2015) Table 9 streamflow rating for NSE, PBIAS and R².
- **Gauge evaluation rule.** With observed data attached (`project.with_observed(read_gauge_index(...))`), the evaluation-stage rule `gauge.streamflow_fit` reports NSE, KGE, PBIAS and R² for every gauge, daily and monthly; a Moriasi "unsatisfactory" rating is a warning.
- **`evaluate` command.** `swatplus-ai evaluate <project> [--observed <folder>]` runs the evaluation-stage rules on a finished run and renders them like `check`; unless `--skip-llm` is given, the LLM explains them with a Module 3 (evaluation) prompt, grounded and citation-checked like the setup check.
- **Observed-data API.** `serve --observed <folder>` enables `/api/gauges` (NSE, KGE, PBIAS and R² per gauge, daily and monthly) and `/api/hydrograph?gauge=&timestep=` (paired observed and simulated flow of one gauge); without observed data both answer 501 with a hint.
- **Evaluation screen on real data.** With `serve --observed`, the UI's Evaluation screen lists every gauge (window, steps, NSE, KGE, PBIAS, R², Moriasi rating, or why it could not be scored), switches between daily and monthly, and shows the selected gauge's metric cards, Moriasi bands and observed vs simulated hydrograph.
- **Hydrological signatures** in `swatplus_ai.metrics`: runoff coefficient, Eckhardt baseflow filter and baseflow index (BFI), Vogel and Kroll recession constant, Collischonn and Fan BFImax, and a simulated BFI from aquifer outputs. Validated against the HMSCal R code.
- **SWAT+ Editor hydrology checks.** Seven evaluation-stage `wb.*` rules port the Hydrology section of the SWAT+ Editor model check, with its thresholds and messages. A new setup rule, `hru.can_max_uniform`, warns when every HRU shares one `can_max` across several plant communities.

### Changed
- **`file.cio` is the manifest.** Each input file is read under the name its `file.cio` slot gives, as SWAT+ does. A slot set to `null` means the file is absent even if a default-named file sits in the folder, a renamed file is read under its new name, and a required file that is switched off or missing raises an error naming the file and the `file.cio` line.
- **Logs and the retrieval cache live in the analysed project**, under `<project>/.swatplus-ai/` (`logs/` and `cache/retrieval/`), where `<project>` is the Editor project root or, for a bare TxtInOut folder, that folder. They used to be written relative to the directory the command was launched from. The telemetry on/off flag stays in `~/.swatplus-ai/config.toml`.
- **Retrieval covers the full SWAT+ I/O documentation.** The fetcher follows every page of the paginated docs dump (about 1,190 pages) instead of only the first part (about 100 pages, which missed files such as `hru-data.hru`, `soils.sol` and `management.sch`). Caches written by the older fetcher are refetched automatically.
- **One failing rule no longer hides the others.** A check that crashes, or a broken message template, yields one internal-error finding for that rule; the other rules still report.
- **A failing LLM call no longer hides the findings.** On an authentication error, rate limit or timeout, `check` renders the rule findings followed by an "LLM unavailable" panel and exits 0. Transport errors name the provider and endpoint. Without `--provider`, a keyring that fails at runtime falls back to the mock backend instead of crashing.
- **A malformed output file no longer aborts the project read.** That output is skipped and listed in the parser notes. Output rows with an unexpected width raise an error with path and line instead of losing or padding values silently.
- **Declared record counts are trusted as SWAT+ does** (`cal_parms.cal`, `ls_unit.def`, soft-calibration files, decision tables): fewer records than declared raise an error, extra records are reported as drift.
- **Single-record control files** (`codes.bsn`, `parameters.bsn`, `time.sim`, `object.cnt`, `codes.sft`, `print.prt`) are matched by column name, with aliases for labels written by other tools.
- Finding ids are unique per finding (`<rule_id>#<n>`).
- Input files are decoded as UTF-8, falling back to cp1252.
- `serve` parses the project once at startup and exits with the reason when the project cannot be read; `--static-dir` must point to an existing directory.
- A typo in a rule's `requires:` list raises an error naming the rule when the engine is built, instead of silently skipping the rule. `references:` holds citation handles only.
- Retrieval runs one query per rule instead of one per finding, and loaded indexes are reused within a process.
- The unimplemented `chat` command is hidden from `--help`.
- Outputs are read from the folder named by the `file.cio` `out_path` line (SWAT+ rev 61.0.2.61 and later). A named folder that does not exist is reported instead of falling back to the TxtInOut folder.
- `metrics.classify()` takes an optional `time_step` (`daily`, `monthly` or `annual`) and enforces the time steps of Moriasi et al. (2015) Table 9.
- `wb.et_precip_ratio` flags evapotranspiration greater than precipitation, as the SWAT+ Editor check does. Its uncited 0.35–0.95 range is gone; `wb.water_yield_ratio` covers both ends.
- **UI:** endpoints the server does not provide yet show a "not available yet" card instead of an endless loading skeleton. Outside mock mode the assistant bar is disabled and the sidebar no longer shows a placeholder model and cost. Moriasi ratings follow the same 2015 streamflow criteria as `metrics.classify()` (four classes; KGE is shown but not rated). Fonts are bundled locally, so the UI makes no Google Fonts request.

### Fixed
- The basin area sent to the LLM was 100 times too large (`object.cnt` hectares passed as km²).
- Projects whose `file.cio` switches reservoirs off no longer get a false object-count finding from leftover reservoir files.
- `wx.source_consistency` finds weather files through the `file.cio` path lines, as SWAT+ does, so weather data kept in a subfolder is no longer reported missing.
- Moriasi et al. (2015) sediment NSE "satisfactory" threshold corrected to > 0.45 (was 0.50) after re-checking Table 9. `classify()` rejects NaN and infinite values.
- Telemetry redaction no longer erases model ids (dated ids looked like API keys); scoped OpenAI keys, Windows paths with spaces and UNC paths are now redacted. Session logs record the real exit code.
- `swatplus-ai version` and the API server reported 0.0.1 instead of the installed version.
- Anthropic streaming stops at the end-of-message event, and the HTTP client is closed after `check`.
- Citation handles in the retrieval corpus are unique, and field pages such as `name (weather_sta.cli)` no longer switch the file a passage is attributed to. An unreadable index cache is rebuilt.
- A literal `null` in an optional text field is read as unset.
- **UI:** the world mini-map draws countries again (it now uses the bundled map data), and `pnpm install --frozen-lockfile` works.

### Removed
- The experimental OAuth backend (it could not be selected from the CLI).
- The placeholder `/api/chat-history` endpoint.

## [0.1.0a0] - 2026-05-25

First public alpha. Module 1 (setup check) is functional end-to-end on real SWAT+ projects.

### Added
- **`swatplus-ai check <path>`**: parses a TxtInOut folder, runs bundled setup-stage diagnostic rules, and (unless `--skip-llm`) invokes an LLM with a retrieval-grounded prompt to explain the findings. Renders results via Rich in the terminal.
- **Diagnostic rules.** Bundled setup-stage rules ship with the package: object-count consistency, PET method vs observed climate availability, warmup ratio sanity, `parameters.bsn` `day_lag_max` Editor-bug detection, land-use/HRU cross-checks. Rules are authored in YAML + Python and loaded from a bundled rule set.
- **TxtInOut parser.** Covers control/inventory files (`time.sim`, `print.prt`, `file.cio`, `codes.bsn`, `parameters.bsn`, `object.cnt`), HRU-core (`hydrology.hyd`, `hru-data.hru`, `landuse.lum`, `plant.ini`, `soils.sol`, `topography.hyd`, `nutrients.sol`), weather (`weather-sta.cli`, `weather-wgn.cli`, generic `.cli` series), operations (`harv.ops`, `graze.ops`, `irr.ops`, `fire.ops`, `sweep.ops`, `chem_app.ops`), inputs (`fertilizer.frt`, `pesticide.pes`, `tillage.til`), routing, aquifers, reservoirs, wetlands, and the 13 annual-average output files.
- **SWAT+ Editor version gate.** Projects written by Editor < v3.0 (format `rev.60.x`) are rejected with a concrete upgrade message instead of crashing deeper in the parse pipeline. Gate fails open on unparseable version strings so custom builds aren't silently blocked.
- **Column-drift tolerance.** Output parsers reconcile on-disk headers against canonical schemas by name rather than position, so projects written by different SWAT+ simulator builds parse cleanly even when the Fortran binary reorders or adds physical columns between revisions. Unknown columns are recorded as drift records (four-category taxonomy: `spec_compliant`, `tool_bug`, `user_invalid`, `unknown_column`) without blocking the parse.
- **Retrieval-grounded LLM responses.** Module 1 prompts fetch relevant passages from the SWAT+ I/O documentation via BM25 over a cached corpus; every `[doc:<id>]` citation in the LLM reply is validated against the exact passages the model was shown, and unknown citations are surfaced to the user. Retrieval failures degrade gracefully: the check still runs without citations rather than crashing.
- **LLM backends.** Anthropic, OpenAI, and a deterministic `mock` backend for offline / testing. Streaming on by default; `--no-stream` for a single-shot response.
- **Secure API key storage.** `swatplus-ai config set-key <provider>` stores keys via the OS keyring (`keyring` extra). `show-key`, `delete-key`, `status` for inspection and rotation.
- **Session telemetry.** Append-only per-session JSONL logs in `.swatplus-ai/logs/` under the directory the command runs from. API-key patterns, emails, and absolute paths are redacted at write time. Inspect with `swatplus-ai logs list|show|export`. Disable with `swatplus-ai telemetry disable` or the one-shot `SWATPLUS_AI_NO_LOG=1` env var.
- **Goodness-of-fit metrics module** (`swatplus_ai.metrics`): `nash_sutcliffe`, `kling_gupta` (2009 and 2012 variants), `pbias`, `r_squared`, `p_factor`, `r_factor`, and `classify()`, which maps metric values to Moriasi et al. (2015) performance ratings (`unsatisfactory` / `satisfactory` / `good` / `very_good`) for streamflow and sediment. KGE, nitrogen and phosphorus classification raise `NotImplementedError` until their thresholds are verified. Inputs accept any `ArrayLike` (list, tuple, `numpy.ndarray`, `pandas.Series`); NaN pairs are dropped pairwise; length mismatch, empty and zero-variance inputs raise `ValueError` with explicit messages. Not yet used by any command.
- **`swatplus-ai serve`** (experimental): local FastAPI server exposing `/api/project`, `/api/findings`, `/api/landuse` for a React UI. Unimplemented endpoints return HTTP 501 with a stable JSON body. Install with `pip install 'swatplus-ai[serve]'`.
- **React UI** under `ui/`: Vite + React + TypeScript scaffold talking to the `serve` backend. Home, Setup Check, and Landuse views wired; Calibration and Evaluation views are placeholders.

### Known limitations
- **Calibration (Module 2) and Evaluation (Module 3) are not implemented.** Only the setup check is usable this release.
- **SWAT+ Editor < v3.0 not supported.** Projects in format `rev.60.x` are rejected. Re-open in a newer editor and Save As to upgrade the format.
- **Retrieval corpus is the SWAT+ I/O documentation.**
- **UI is experimental.** Most endpoints return HTTP 501; the UI renders placeholders for unimplemented stages.
- **Windows + Unix only tested informally.** CI validates Linux; Windows works locally but isn't yet part of the CI matrix.

### Dependencies
- Runtime: `pydantic>=2.6`, `typer>=0.12`, `rich>=13.7`, `pyyaml>=6.0`, `httpx>=0.27`, `numpy>=1.26`, `pandas>=2.2`, `pyarrow>=16`, `rank-bm25>=0.2.2`.
- Optional: `keyring>=24` for API-key storage (`secrets` extra), `fastapi>=0.110` + `uvicorn[standard]>=0.29` for the UI backend (`serve` extra).
