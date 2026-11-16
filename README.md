# SWAT+ai

![Status](https://img.shields.io/badge/status-alpha-orange) ![License](https://img.shields.io/badge/license-MIT-green)

> Open-source AI assistant for SWAT+ model setup, calibration, and evaluation.

**Early alpha. Most of the planned functionality is not implemented yet.**

Modules 1 (setup check) and 3 (evaluation) are usable end-to-end. Module 2 (calibration) runs, but has not been tested on a full calibration yet. Expect breaking changes throughout the `0.x` series.

## What's being developed

SWAT+ projects involve hundreds of input files, dozens of physical parameters, and a calibration workflow that rewards experience. SWAT+ai is an experiment in using LLMs grounded in the SWAT+ I/O documentation to help interpret what a project is doing and flag obvious setup issues, a tool to assist the modeller's work.

Planned scope:

- **Setup check**: parse a TxtInOut folder, run diagnostic rules, explain the findings.
- **Calibration assistant**: tool helper for the iteration loop.
- **Evaluation**: goodness-of-fit metrics + results interpretation.

Everything runs locally. Only the LLM call leaves your machine, and only when you ask for it.

## What's already built

Module 1 (setup check) is functional end-to-end. Module 3 (evaluation) runs from the command line (`evaluate`: rules on a finished run plus an LLM explanation) and in the UI's Evaluation screen. Module 2 (calibration) runs from the command line (`calibrate`) or block by block from the UI's Calibration screen, which sets it up in four steps and follows it; `review` reports and explains a calibration's results. Concretely, the codebase currently ships:

- **64 input file parsers** (70 input files, located through `file.cio` as SWAT+ does) covering control / inventory, HRU core, weather stations, weather generator and observed-series index files, management schedules + operation databases, land-use lookup tables, spatial connectivity, routing bodies, HRU chemistry initial conditions, calibration parameter registry, parameter changes (`calibration.cal`) and soft-calibration files, single-object prints (`object.prt`), and decision tables.
- **15 annual-average output parsers** with column-drift tolerance across SWAT+ simulator revisions (headers reconciled by name, not by position), plus lazy queries over the daily and monthly channel and aquifer outputs (converted once to a parquet cache in the project).
- **Observed data loaders**: streamflow in per-gauge CSV files with a gauge index (the HMSCal multisite layout), matched to SWAT+ channels through `chandeg.con`, and long CSV tables of daily flow per channel and monthly ET per landscape unit (LSU), as the Weather Extractor's polygon download writes them (MODIS or OpenET).
- **11 setup-stage diagnostic rules** covering object-count consistency, simulation period and warmup sanity, PET-vs-climate availability, HRU cross-references (land use, soils, topography, hydrology), management date order, channel routing topology, weather-file references, `parameters.bsn` Editor-bug detection, and a single canopy storage (`can_max`) shared by every plant community.
- **7 calibration-stage rules** (`review`): the plan and progress of a calibration, failed runs, Morris classes, why runs were rejected, how the ranges narrowed, and the validation.
- **50 evaluation-stage rules**: the hydrology, nitrogen cycle, phosphorus cycle, plant growth, landscape nutrient losses, land-use summary, point source, in-stream and reservoir sections of the SWAT+ Editor model check on the annual-average outputs, the LAI growth and senescence curve of each land use (from monthly HRU outputs), crops harvested with a zero yield, management problems in the operations log (harvests that removed nothing, plantings skipped because the previous crop was never killed), and observed vs simulated streamflow at each gauge (daily and monthly).
- **Project chat** (`chat` command and the UI's assistant bar): questions answered from the project's setup and evaluation findings and the I/O docs, with the citations checked, and saved transcripts.
- **3 LLM backends**: Anthropic, OpenAI, and a deterministic mock. Streaming on by default; secure API-key storage via the OS keyring.
- **BM25 retrieval** over the official SWAT+ I/O documentation, with citation validation against the passages the model was shown.
- **Goodness-of-fit metrics module**: NSE, KGE (2009 and 2012), PBIAS, R², P-factor, R-factor, plus Moriasi et al. (2015) performance classification for streamflow, and hydrological signatures (runoff coefficient, Eckhardt baseflow filter and baseflow index).
- **Basin graph** (`topology` command): the subbasin of every channel, subbasin outlets, outfalls, upstream areas, aquifers and routing units, written as CSV tables.
- **Hierarchical calibration** (`calibrate` command, Module 2): Morris screening, sampling, parallel runs, acceptance and range narrowing per iteration, from one YAML file, resumable.
- **Calibration criteria** (Python API): per-run relative errors of runoff coefficient, BFI (aquifer-to-channel discharge at subbasin outlets) and ET by landscape unit, NSE and KGE terms, the Morris aggregate error and acceptance with percent tolerances.
- **Batch runner** under the `calibrate` command: parallel runs in copies of the project, one `calibration.cal` per run, results saved per run in SQLite with automatic resume, trimmed outputs and gauge flows through `object.prt`, Latin Hypercube or uniform sampling from one base seed.
- **Local session telemetry** (redacted JSONL logs) and an experimental FastAPI server for the React UI prototype.

## Quick start

Requires Python 3.11+ and a SWAT+ project saved from SWAT+ Editor v3.0 through v4.

```bash
git clone https://github.com/ECRIPPEL/swatplus-ai
cd swatplus-ai
uv sync --extra dev --extra secrets

# parsing + rules only, no LLM
# (the path is an Editor project folder or a TxtInOut folder)
uv run swatplus-ai check /path/to/project --skip-llm

# with LLM (needs Anthropic or OpenAI key; you are prompted for it)
uv run swatplus-ai config set-key anthropic
uv run swatplus-ai check /path/to/project

# after a run: water-balance checks and, with --observed, the fit at each gauge
uv run swatplus-ai evaluate /path/to/project --observed /path/to/obs

# subbasins, outlets and upstream areas as CSV tables (in <TxtInOut>/swatplusai/topology/)
uv run swatplus-ai topology /path/to/project

# hierarchical calibration from a YAML file (see docs/calibration.md)
uv run swatplus-ai calibrate calibration.yaml

# what a calibration found so far, explained by the LLM
uv run swatplus-ai review calibration.yaml

# questions about the project, grounded in its findings and the I/O docs
uv run swatplus-ai chat /path/to/project
```

Use `uv run swatplus-ai --help` for the full command surface.

## Known limitations

- Module 2 (calibration) runs from the command line (the UI's Calibration screen follows it but cannot start it or save edits yet), and has been checked against the thesis R outputs piece by piece but not yet on a full calibration; `evaluate` reads observed data in the HMSCal multisite layout only
- SWAT+ Editor < v3.0 (format `rev.60.x`) is rejected by design at the version gate
- Retrieval grounding covers the SWAT+ I/O documentation only
- UI is experimental: `serve` provides project, findings and land-use data, plus the gauge fits and hydrographs of the Evaluation screen with `--observed`, the water, nutrient and carbon balance of the basin, a subbasin or an HRU, the simulated against observed ET of each landscape unit, the LAI curves, and a calibration's blocks, progress and results on the Calibration screen; everything else shows "not available yet"; the assistant bar answers through `serve`'s LLM (`--provider`, or the mock backend without a key)
- CI validates Linux only; Windows works locally but isn't yet part of the CI matrix

## License

[MIT](LICENSE)
