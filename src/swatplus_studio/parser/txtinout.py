"""Top-level orchestrator for a SWAT+ ``TxtInOut/`` project directory.

Reading every input file we care about through the individual per-file
parsers is fine for focused tests, but downstream code (calibration,
what-if analysis, reporting) wants a single typed object that holds
the entire project. :class:`TxtInOutProject` is that object, and
:meth:`TxtInOutProject.read` is the one-shot constructor.

``file.cio`` is the manifest. SWAT+ reads it first and then opens, for
each slot, the file name the slot gives, skipping slots set to ``null``
(``readcio_read.f90`` plus the per-file readers, e.g. ``res_read.f90``).
We do the same: :data:`_INPUTS` maps every parser to its ``file.cio``
slot, a ``null`` slot means "absent" even when a same-named file sits in
the folder, and a renamed slot is read under its new name. Files on disk
that no slot enables are not parsed; their names land in
:attr:`TxtInOutProject.ignored_files`. Output files (``*_aa.txt``) are
not listed in ``file.cio`` and are discovered by name, as before, in the
output folder: TxtInOut itself unless ``file.cio``'s ``out_path`` line
names another one (see :func:`_output_folder`). The daily / monthly
series of that folder are opened lazily through
:attr:`TxtInOutProject.series`.

Required files must be enabled in ``file.cio`` and present, otherwise
:meth:`TxtInOutProject.read` raises :class:`ParseError`. Optional files
are ``None`` when their slot is ``null`` or the named file is absent.
The five per-variable observed-weather
index files (``pcp.cli``, ``tmp.cli``, ``slr.cli``, ``hmd.cli``,
``wnd.cli``) are optional because real projects only ship the ones
they actually use — a WGN-only or reanalysis-driven project may have
none of them. Parameter / operation / lookup databases
(``fertilizer.frt``, ``tillage.til``, ``pesticide.pes``, ``*.ops``,
``cntable.lum``, ``cons_practice.lum``, ``ovn_table.lum``) are also
optional because trimmed-down projects often omit DBs whose entries
aren't actually referenced. Routing-body files (``aquifer.aqu``,
``channel-lte.cha``, ``hyd-sed-lte.cha``, ``nutrients.cha``, the
``*.res`` set, ``wetland.wet``, ``hydrology.wet``, and the three
``initial.{aqu,cha,res}`` files) are likewise optional — a channels-only
project has no reservoirs; an HRU-only sketch has no routing bodies
at all. HRU initial / chemistry files (``soil_plant.ini``,
``om_water.ini``) are optional for the same reason: projects that
don't use HRU soil/plant initial-condition sets or organic-matter
water states simply don't ship them. Calibration / change files
(``cal_parms.cal``, ``calibration.cal`` plus the soft-calibration set
``codes.sft``, ``plant_gro.sft``, ``plant_parms.sft``,
``water_balance.sft``, ``wb_parms.sft``) are optional for the same
reason: a project that only runs forward simulations without
calibration may ship none of them. Decision-table files (``lum.dtl``,
``res_rel.dtl``) are optional because projects can drive management
through operation schedules alone, and reservoir release logic is only
present when a reservoir is actually modeled. ``object.prt`` is
optional too: SWAT+ prints single-object hydrographs only when asked.
"""

from __future__ import annotations

import functools
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

from pydantic import BaseModel, ConfigDict

from swatplus_studio import telemetry
from swatplus_studio.diagnostics.drift import DriftRecord, DriftRegistry
from swatplus_studio.parser._base import ParseError, timed_parse
from swatplus_studio.parser.defaults import default_text
from swatplus_studio.parser.inputs.aqu_catunit_ele import AquCatunitEle, parse_aqu_catunit_ele
from swatplus_studio.parser.inputs.aquifer_aqu import AquiferAqu, parse_aquifer_aqu
from swatplus_studio.parser.inputs.aquifer_con import AquiferCon, parse_aquifer_con
from swatplus_studio.parser.inputs.cal_parms_cal import CalParmsCal, parse_cal_parms_cal
from swatplus_studio.parser.inputs.calibration_cal import CalibrationCal, parse_calibration_cal
from swatplus_studio.parser.inputs.chandeg_con import ChandegCon, parse_chandeg_con
from swatplus_studio.parser.inputs.channel_lte_cha import ChannelLteCha, parse_channel_lte_cha
from swatplus_studio.parser.inputs.chem_app_ops import ChemAppOps, parse_chem_app_ops
from swatplus_studio.parser.inputs.cntable_lum import CnTableLum, parse_cntable_lum
from swatplus_studio.parser.inputs.codes_bsn import CodesBsn, parse_codes_bsn
from swatplus_studio.parser.inputs.codes_sft import CodesSft, parse_codes_sft
from swatplus_studio.parser.inputs.cons_practice_lum import ConsPracticeLum, parse_cons_practice_lum
from swatplus_studio.parser.inputs.fertilizer_frt import FertilizerFrt, parse_fertilizer_frt
from swatplus_studio.parser.inputs.file_cio import (
    CioSlot,
    FileCio,
    check_swatplus_version,
    parse_file_cio,
)
from swatplus_studio.parser.inputs.fire_ops import FireOps, parse_fire_ops
from swatplus_studio.parser.inputs.graze_ops import GrazeOps, parse_graze_ops
from swatplus_studio.parser.inputs.harv_ops import HarvOps, parse_harv_ops
from swatplus_studio.parser.inputs.hru_con import HruCon, parse_hru_con
from swatplus_studio.parser.inputs.hru_data import HruData, parse_hru_data
from swatplus_studio.parser.inputs.hyd_sed_lte_cha import HydSedLteCha, parse_hyd_sed_lte_cha
from swatplus_studio.parser.inputs.hydrology_hyd import HydrologyHyd, parse_hydrology_hyd
from swatplus_studio.parser.inputs.hydrology_res import HydrologyRes, parse_hydrology_res
from swatplus_studio.parser.inputs.hydrology_wet import HydrologyWet, parse_hydrology_wet
from swatplus_studio.parser.inputs.initial_any import InitialAny, parse_initial_any
from swatplus_studio.parser.inputs.irr_ops import IrrOps, parse_irr_ops
from swatplus_studio.parser.inputs.landuse_lum import LanduseLum, parse_landuse_lum
from swatplus_studio.parser.inputs.ls_unit_def import LsUnitDef, parse_ls_unit_def
from swatplus_studio.parser.inputs.ls_unit_ele import LsUnitEle, parse_ls_unit_ele
from swatplus_studio.parser.inputs.lum_dtl import LumDtl, parse_lum_dtl
from swatplus_studio.parser.inputs.management_sch import ManagementSch, parse_management_sch
from swatplus_studio.parser.inputs.nutrients_cha import NutrientsCha, parse_nutrients_cha
from swatplus_studio.parser.inputs.nutrients_res import NutrientsRes, parse_nutrients_res
from swatplus_studio.parser.inputs.nutrients_sol import NutrientsSol, parse_nutrients_sol
from swatplus_studio.parser.inputs.object_cnt import ObjectCnt, parse_object_cnt
from swatplus_studio.parser.inputs.object_prt import ObjectPrt, parse_object_prt
from swatplus_studio.parser.inputs.om_water_ini import OmWaterIni, parse_om_water_ini
from swatplus_studio.parser.inputs.ovn_table_lum import OvnTableLum, parse_ovn_table_lum
from swatplus_studio.parser.inputs.parameters_bsn import ParametersBsn, parse_parameters_bsn
from swatplus_studio.parser.inputs.pesticide_pes import PesticidePes, parse_pesticide_pes
from swatplus_studio.parser.inputs.plant_gro_sft import PlantGroSft, parse_plant_gro_sft
from swatplus_studio.parser.inputs.plant_ini import PlantIni, parse_plant_ini
from swatplus_studio.parser.inputs.plant_parms_sft import PlantParmsSft, parse_plant_parms_sft
from swatplus_studio.parser.inputs.plants_plt import PlantsPlt, parse_plants_plt
from swatplus_studio.parser.inputs.print_prt import PrintPrt, parse_print_prt
from swatplus_studio.parser.inputs.res_rel_dtl import ResRelDtl, parse_res_rel_dtl
from swatplus_studio.parser.inputs.reservoir_con import ReservoirCon, parse_reservoir_con
from swatplus_studio.parser.inputs.reservoir_res import ReservoirRes, parse_reservoir_res
from swatplus_studio.parser.inputs.rout_unit_con import RoutUnitCon, parse_rout_unit_con
from swatplus_studio.parser.inputs.rout_unit_def import RoutUnitDef, parse_rout_unit_def
from swatplus_studio.parser.inputs.rout_unit_ele import RoutUnitEle, parse_rout_unit_ele
from swatplus_studio.parser.inputs.rout_unit_rtu import RoutUnitRtu, parse_rout_unit_rtu
from swatplus_studio.parser.inputs.sediment_res import SedimentRes, parse_sediment_res
from swatplus_studio.parser.inputs.soil_plant_ini import SoilPlantIni, parse_soil_plant_ini
from swatplus_studio.parser.inputs.soils_sol import SoilsSol, parse_soils_sol
from swatplus_studio.parser.inputs.sweep_ops import SweepOps, parse_sweep_ops
from swatplus_studio.parser.inputs.tillage_til import TillageTil, parse_tillage_til
from swatplus_studio.parser.inputs.time_sim import TimeSim, parse_time_sim
from swatplus_studio.parser.inputs.topography_hyd import TopographyHyd, parse_topography_hyd
from swatplus_studio.parser.inputs.water_balance_sft import WaterBalanceSft, parse_water_balance_sft
from swatplus_studio.parser.inputs.wb_parms_sft import WbParmsSft, parse_wb_parms_sft
from swatplus_studio.parser.inputs.weather_cli import WeatherCli, parse_weather_cli
from swatplus_studio.parser.inputs.weather_sta_cli import WeatherStaCli, parse_weather_sta_cli
from swatplus_studio.parser.inputs.weather_wgn_cli import WeatherWgnCli, parse_weather_wgn_cli
from swatplus_studio.parser.inputs.wetland_wet import WetlandWet, parse_wetland_wet
from swatplus_studio.parser.models import ParsedFile
from swatplus_studio.parser.outputs import (
    OutputParseError,
    OutputsNamespace,
    SeriesAccessor,
    series_cache_dir,
)
from swatplus_studio.parser.topology import TopologyAccessor

if TYPE_CHECKING:
    from swatplus_studio.calibration.results import CalibrationRecord
    from swatplus_studio.observed.gauges import GaugeIndex


@dataclass(frozen=True)
class _Input:
    """One input parser wired to the ``file.cio`` slot that enables it."""

    field: str
    slot: CioSlot
    parser: Callable[[Path], ParsedFile]
    required: bool = False
    # File-name suffixes this parser does not read even when file.cio
    # names them; the field is then None (a setup rule says why).
    not_read: tuple[str, ...] = ()


# Slot indices and default names come from the derived types in
# ``input_file_module.f90`` (identical for every slot below in tags 61.0.1,
# 61.0.2, 61.0.2.61 and 62.0.1) and agree with the I/O docs page
# "Master File (file.cio)". "Required" means the rest of this package
# cannot work without the file: when it is missing, the parser reads what
# SWAT+ falls back to (an empty table, or the control file's defaults, see
# :mod:`swatplus_studio.parser.defaults`) and lists it in
# ``TxtInOutProject.missing_inputs``. Order is the parse order, which fixes
# drift-record order.
_INPUTS: tuple[_Input, ...] = (
    _Input("time_sim", CioSlot("simulation", 1, "time.sim"), parse_time_sim, required=True),
    _Input("print_prt", CioSlot("simulation", 2, "print.prt"), parse_print_prt, required=True),
    _Input("object_prt", CioSlot("simulation", 3, "object.prt"), parse_object_prt),
    _Input("object_cnt", CioSlot("simulation", 4, "object.cnt"), parse_object_cnt),
    _Input("codes_bsn", CioSlot("basin", 1, "codes.bsn"), parse_codes_bsn, required=True),
    _Input(
        "parameters_bsn", CioSlot("basin", 2, "parameters.bsn"), parse_parameters_bsn, required=True
    ),
    _Input(
        "hydrology_hyd",
        CioSlot("hydrology", 1, "hydrology.hyd"),
        parse_hydrology_hyd,
        required=True,
    ),
    _Input(
        "topography_hyd",
        CioSlot("hydrology", 2, "topography.hyd"),
        parse_topography_hyd,
        required=True,
    ),
    _Input("hru_data", CioSlot("hru", 1, "hru-data.hru"), parse_hru_data, required=True),
    _Input("landuse_lum", CioSlot("lum", 1, "landuse.lum"), parse_landuse_lum, required=True),
    _Input("plant_ini", CioSlot("init", 1, "plant.ini"), parse_plant_ini, required=True),
    _Input("soils_sol", CioSlot("soils", 1, "soils.sol"), parse_soils_sol, required=True),
    _Input("nutrients_sol", CioSlot("soils", 2, "nutrients.sol"), parse_nutrients_sol),
    _Input(
        "management_sch", CioSlot("lum", 2, "management.sch"), parse_management_sch, required=True
    ),
    _Input("plants_plt", CioSlot("hru_parm_db", 1, "plants.plt"), parse_plants_plt),
    _Input("fertilizer_frt", CioSlot("hru_parm_db", 2, "fertilizer.frt"), parse_fertilizer_frt),
    _Input("tillage_til", CioSlot("hru_parm_db", 3, "tillage.til"), parse_tillage_til),
    _Input("pesticide_pes", CioSlot("hru_parm_db", 4, "pesticide.pes"), parse_pesticide_pes),
    _Input("harv_ops", CioSlot("ops", 1, "harv.ops"), parse_harv_ops),
    _Input("graze_ops", CioSlot("ops", 2, "graze.ops"), parse_graze_ops),
    _Input("irr_ops", CioSlot("ops", 3, "irr.ops"), parse_irr_ops),
    _Input("fire_ops", CioSlot("ops", 5, "fire.ops"), parse_fire_ops),
    _Input("sweep_ops", CioSlot("ops", 6, "sweep.ops"), parse_sweep_ops),
    _Input("chem_app_ops", CioSlot("ops", 4, "chem_app.ops"), parse_chem_app_ops),
    _Input("cntable_lum", CioSlot("lum", 3, "cntable.lum"), parse_cntable_lum),
    _Input("cons_practice_lum", CioSlot("lum", 4, "cons_practice.lum"), parse_cons_practice_lum),
    _Input("ovn_table_lum", CioSlot("lum", 5, "ovn_table.lum"), parse_ovn_table_lum),
    _Input("hru_con", CioSlot("connect", 1, "hru.con"), parse_hru_con),
    _Input("aquifer_con", CioSlot("connect", 5, "aquifer.con"), parse_aquifer_con),
    _Input("chandeg_con", CioSlot("connect", 13, "chandeg.con"), parse_chandeg_con),
    _Input("reservoir_con", CioSlot("connect", 8, "reservoir.con"), parse_reservoir_con),
    _Input("rout_unit_con", CioSlot("connect", 3, "rout_unit.con"), parse_rout_unit_con),
    _Input("ls_unit_def", CioSlot("regions", 2, "ls_unit.def"), parse_ls_unit_def),
    _Input("ls_unit_ele", CioSlot("regions", 1, "ls_unit.ele"), parse_ls_unit_ele),
    _Input("rout_unit_def", CioSlot("routing_unit", 1, "rout_unit.def"), parse_rout_unit_def),
    _Input("rout_unit_ele", CioSlot("routing_unit", 2, "rout_unit.ele"), parse_rout_unit_ele),
    _Input("rout_unit_rtu", CioSlot("routing_unit", 3, "rout_unit.rtu"), parse_rout_unit_rtu),
    _Input("aqu_catunit_ele", CioSlot("regions", 9, "aqu_catunit.ele"), parse_aqu_catunit_ele),
    _Input("aquifer_aqu", CioSlot("aquifer", 2, "aquifer.aqu"), parse_aquifer_aqu),
    _Input("initial_aqu", CioSlot("aquifer", 1, "initial.aqu"), parse_initial_any),
    _Input("channel_lte_cha", CioSlot("channel", 6, "channel-lte.cha"), parse_channel_lte_cha),
    _Input("hyd_sed_lte_cha", CioSlot("channel", 7, "hyd-sed-lte.cha"), parse_hyd_sed_lte_cha),
    _Input("nutrients_cha", CioSlot("channel", 5, "nutrients.cha"), parse_nutrients_cha),
    _Input("initial_cha", CioSlot("channel", 1, "initial.cha"), parse_initial_any),
    _Input("reservoir_res", CioSlot("reservoir", 2, "reservoir.res"), parse_reservoir_res),
    _Input("hydrology_res", CioSlot("reservoir", 3, "hydrology.res"), parse_hydrology_res),
    _Input("nutrients_res", CioSlot("reservoir", 5, "nutrients.res"), parse_nutrients_res),
    _Input("sediment_res", CioSlot("reservoir", 4, "sediment.res"), parse_sediment_res),
    _Input("initial_res", CioSlot("reservoir", 1, "initial.res"), parse_initial_any),
    _Input("wetland_wet", CioSlot("reservoir", 7, "wetland.wet"), parse_wetland_wet),
    _Input("hydrology_wet", CioSlot("reservoir", 8, "hydrology.wet"), parse_hydrology_wet),
    _Input("soil_plant_ini", CioSlot("init", 2, "soil_plant.ini"), parse_soil_plant_ini),
    _Input("om_water_ini", CioSlot("init", 3, "om_water.ini"), parse_om_water_ini),
    _Input("cal_parms_cal", CioSlot("chg", 1, "cal_parms.cal"), parse_cal_parms_cal),
    _Input("calibration_cal", CioSlot("chg", 2, "calibration.cal"), parse_calibration_cal),
    _Input("codes_sft", CioSlot("chg", 3, "codes.sft"), parse_codes_sft),
    _Input("wb_parms_sft", CioSlot("chg", 4, "wb_parms.sft"), parse_wb_parms_sft),
    _Input("water_balance_sft", CioSlot("chg", 5, "water_balance.sft"), parse_water_balance_sft),
    _Input("plant_gro_sft", CioSlot("chg", 9, "plant_gro.sft"), parse_plant_gro_sft),
    _Input("plant_parms_sft", CioSlot("chg", 8, "plant_parms.sft"), parse_plant_parms_sft),
    _Input("lum_dtl", CioSlot("decision_table", 1, "lum.dtl"), parse_lum_dtl),
    _Input("res_rel_dtl", CioSlot("decision_table", 2, "res_rel.dtl"), parse_res_rel_dtl),
    # SWAT+ Editor 3.2.0+ names its netCDF station table (``netcdf.ncw``)
    # here; SWAT+ has no netCDF reader up to 62.0.1.
    _Input(
        "weather_sta",
        CioSlot("climate", 1, "weather-sta.cli"),
        parse_weather_sta_cli,
        required=True,
        not_read=(".ncw",),
    ),
    _Input(
        "weather_wgn",
        CioSlot("climate", 2, "weather-wgn.cli"),
        parse_weather_wgn_cli,
    ),
    # Climate slot 3 is ``pet.cli`` in the Fortran type (``wind-dir.cli``
    # in the docs); we have no parser for it.
    _Input("pcp_cli", CioSlot("climate", 4, "pcp.cli"), parse_weather_cli),
    _Input("tmp_cli", CioSlot("climate", 5, "tmp.cli"), parse_weather_cli),
    _Input("slr_cli", CioSlot("climate", 6, "slr.cli"), parse_weather_cli),
    _Input("hmd_cli", CioSlot("climate", 7, "hmd.cli"), parse_weather_cli),
    _Input("wnd_cli", CioSlot("climate", 8, "wnd.cli"), parse_weather_cli),
)


def _fail(filename: str, error: ParseError) -> NoReturn:
    """Emit ``parse_error`` for a file that could not even be opened, then raise."""
    telemetry.emit(
        "parse_error",
        filename=filename,
        exception=type(error).__name__,
        line=error.line_no,
    )
    raise error


def _read_file_cio(folder: Path) -> FileCio:
    path = folder / "file.cio"
    if not path.is_file():
        _fail(
            "file.cio",
            ParseError(path, 0, "file.cio not found; it lists the input files SWAT+ reads"),
        )
    file_cio = timed_parse("file.cio", parse_file_cio, path)
    if not file_cio.sections:
        # Missing input files are read as SWAT+'s stand-ins, but a file.cio
        # that names none is not a SWAT+ project at all.
        _fail("file.cio", ParseError(path, 0, "file.cio lists no input files"))
    return file_cio


class MissingInput(BaseModel):
    """A required input file that SWAT+ will not find, and why."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file: str  # the name file.cio gives, or the slot's default name
    default: str  # the slot's default name (``time.sim``, ``soils.sol`` ...)
    reason: str


def _missing_reason(file_cio: FileCio, slot: CioSlot, name: str | None) -> str:
    if name is not None:
        return "not in the project folder"
    if file_cio.section(slot.section) is None:
        return f"file.cio has no {slot.section} line"
    return f"null in file.cio ({slot.section} line, slot {slot.index})"


def _read_default(folder: Path, name: str, entry: _Input) -> ParsedFile:
    """Parse what SWAT+ reads in place of the missing ``name`` (an empty table or defaults)."""
    text = default_text(entry.slot.default)
    if text is None:  # pragma: no cover - every required input has a default text
        raise ParseError(folder / name, 0, "required input file not found")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / entry.slot.default
        path.write_text(text, encoding="utf-8")
        parsed = entry.parser(path)
    return parsed.model_copy(update={"source_path": folder / name})


def _read_input(
    folder: Path,
    file_cio: FileCio,
    entry: _Input,
    ignored: list[str],
    missing: list[MissingInput],
) -> ParsedFile | None:
    """Parse the file ``file.cio`` names for ``entry``.

    Returns ``None`` for an optional input whose slot is ``null`` or whose
    named file is absent. A required one that is missing is read from what
    SWAT+ falls back to and added to ``missing``.
    """
    slot = entry.slot
    name = file_cio.file_for(slot)
    if (name is None or name.lower() != slot.default.lower()) and (folder / slot.default).is_file():
        # SWAT+ opens only the name file.cio gives (``in_<section>%<slot>``),
        # so a default-named file next to a null or renamed slot is not read.
        ignored.append(slot.default)
    if name is not None and name.lower().endswith(entry.not_read):
        return None
    if name is None or not (folder / name).is_file():
        if entry.required:
            missing.append(
                MissingInput(
                    file=name or slot.default,
                    default=slot.default,
                    reason=_missing_reason(file_cio, slot, name),
                )
            )
            return _read_default(folder, name or slot.default, entry)
        return None
    return timed_parse(name, entry.parser, folder / name)


# ``readcio_read.f90`` at 61.0.2.61 and main (L87-103) reads the line after
# the 30 list-directed sections as raw text, skips the first word and keeps
# the rest; ``output_path_module.f90`` (``init_output_path`` L11-125) treats
# ``null`` / ``NULL`` / blank as the current folder, converts the slashes for
# the OS, prefixes ``C:`` to a leading ``/`` on Windows, and makes every
# output opened through ``open_output_file`` land there, ``files_out.out``
# included. ``simulation.out`` and ``erosion.txt`` stay in TxtInOut
# (``main.f90.in`` L30 / L38); 61.0.1 has no such line and ignores it.
# https://github.com/swat-model/swatplus/blob/61.0.2.61/src/output_path_module.f90#L11-L125
_OUT_PATH_NULL = frozenset({"", "null", "NULL"})


def _out_path_value(file_cio: FileCio) -> tuple[str, int] | None:
    """The raw ``out_path`` value and its line number, or ``None`` when unset."""
    section = file_cio.section("out_path")
    if section is None:
        return None
    data = file_cio.source_path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        # ``parse_file_cio`` already recorded the cp1252 fallback as drift.
        text = data.decode("cp1252", errors="replace")
    line = text.splitlines()[section.line_no - 1]
    parts = line.strip().split(" ", 1)
    value = parts[1].strip() if len(parts) == 2 else ""
    return None if value in _OUT_PATH_NULL else (value, section.line_no)


def _output_folder(folder: Path, file_cio: FileCio) -> tuple[Path, str | None]:
    """Resolve the folder SWAT+ writes outputs to, plus an error when it is missing.

    TxtInOut unless ``file.cio`` line 32 (the 31st section, ``out_path``,
    rev 61.0.2.61 on) names another folder; a relative value is relative
    to TxtInOut, SWAT+'s working directory. A named folder that does not
    exist is not replaced by TxtInOut: outputs written by an earlier run
    without ``out_path`` would be read as if they were current. SWAT+
    creates the folder when it runs, so its absence means no run wrote
    there, and the returned message says so.
    """
    found = _out_path_value(file_cio)
    if found is None:
        return folder, None
    value, line_no = found
    if os.name == "nt":
        value = ("C:" if value.startswith("/") else "") + value.replace("/", "\\")
    else:
        value = value.replace("\\", "/")
    out = Path(value)
    if not out.is_absolute():
        out = folder / out
    if out.is_dir():
        return out, None
    error = OutputParseError(
        file_cio.source_path,
        line_no,
        f"out_path names the output folder {out}, which does not exist; no outputs were read "
        "(SWAT+ creates it when it runs)",
    )
    return out, str(error)


class TxtInOutProject(BaseModel):
    """A fully-parsed SWAT+ ``TxtInOut/`` project."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    folder: Path

    # Simulation / print control
    time_sim: TimeSim
    print_prt: PrintPrt
    object_prt: ObjectPrt | None
    file_cio: FileCio
    object_cnt: ObjectCnt | None

    # Basin setup (calibration-relevant)
    codes_bsn: CodesBsn
    parameters_bsn: ParametersBsn

    # HRU-level definitions
    hydrology_hyd: HydrologyHyd
    topography_hyd: TopographyHyd
    hru_data: HruData
    landuse_lum: LanduseLum
    plant_ini: PlantIni
    soils_sol: SoilsSol
    nutrients_sol: NutrientsSol | None
    management_sch: ManagementSch

    # Operation / parameter databases referenced from management.sch + landuse.lum
    plants_plt: PlantsPlt | None
    fertilizer_frt: FertilizerFrt | None
    tillage_til: TillageTil | None
    pesticide_pes: PesticidePes | None
    harv_ops: HarvOps | None
    graze_ops: GrazeOps | None
    irr_ops: IrrOps | None
    fire_ops: FireOps | None
    sweep_ops: SweepOps | None
    chem_app_ops: ChemAppOps | None

    # Land-use lookup tables
    cntable_lum: CnTableLum | None
    cons_practice_lum: ConsPracticeLum | None
    ovn_table_lum: OvnTableLum | None

    # Connectivity / topology: spatial graph tying HRUs to
    # routing units, channels, aquifers and reservoirs.
    hru_con: HruCon | None
    aquifer_con: AquiferCon | None
    chandeg_con: ChandegCon | None
    reservoir_con: ReservoirCon | None
    rout_unit_con: RoutUnitCon | None
    ls_unit_def: LsUnitDef | None
    ls_unit_ele: LsUnitEle | None
    rout_unit_def: RoutUnitDef | None
    rout_unit_ele: RoutUnitEle | None
    rout_unit_rtu: RoutUnitRtu | None
    aqu_catunit_ele: AquCatunitEle | None

    # Routing bodies: physical aquifer / channel / reservoir /
    # wetland parameters plus their initial conditions.
    aquifer_aqu: AquiferAqu | None
    initial_aqu: InitialAny | None
    channel_lte_cha: ChannelLteCha | None
    hyd_sed_lte_cha: HydSedLteCha | None
    nutrients_cha: NutrientsCha | None
    initial_cha: InitialAny | None
    reservoir_res: ReservoirRes | None
    hydrology_res: HydrologyRes | None
    nutrients_res: NutrientsRes | None
    sediment_res: SedimentRes | None
    initial_res: InitialAny | None
    wetland_wet: WetlandWet | None
    hydrology_wet: HydrologyWet | None

    # HRU initial / chemistry: soil/plant initial-condition
    # sets referenced from hru-data.hru, and organic-matter/water
    # initial states referenced from the initial.* files.
    soil_plant_ini: SoilPlantIni | None
    om_water_ini: OmWaterIni | None

    # Calibration / change: hard-cal registry and the changes applied
    # at start-up, plus the soft-calibration switches, parameter bounds,
    # and basin-scoped water-balance and plant-growth targets.
    cal_parms_cal: CalParmsCal | None
    calibration_cal: CalibrationCal | None
    codes_sft: CodesSft | None
    wb_parms_sft: WbParmsSft | None
    water_balance_sft: WaterBalanceSft | None
    plant_gro_sft: PlantGroSft | None
    plant_parms_sft: PlantParmsSft | None

    # Decision tables: land-use management rules and
    # reservoir / wetland release policies as condition/action grids.
    lum_dtl: LumDtl | None
    res_rel_dtl: ResRelDtl | None

    # Weather wiring
    weather_sta: WeatherStaCli | None  # None for a netCDF weather setup
    weather_wgn: WeatherWgnCli | None  # None when the project has no weather generator

    # Per-variable observed-weather indices (only present when the project
    # ships real observations for that variable; absent when WGN or
    # reanalysis drives that variable instead).
    pcp_cli: WeatherCli | None
    tmp_cli: WeatherCli | None
    slr_cli: WeatherCli | None
    hmd_cli: WeatherCli | None
    wnd_cli: WeatherCli | None

    # Annual-average / yearly outputs. Every DataFrame
    # inside is optional — projects whose simulation hasn't been run
    # will have ``outputs`` present but all fields ``None``.
    # ``outputs.folder`` is the output folder (see ``_output_folder``).
    outputs: OutputsNamespace

    # Tool-bug / spec-divergence observations captured while parsing this
    # project (see :mod:`swatplus_studio.diagnostics.drift`). Empty tuple for a
    # pristine project; the setup rule engine consumes this to emit
    # actionable findings (e.g. ``day_lag_max`` written as float by Editor
    # < v3.1.0). ``spec_compliant`` drifts are absorbed silently and do
    # not land here.
    drifts: tuple[DriftRecord, ...] = ()

    # Known input files present in the folder that file.cio does not
    # enable (slot is ``null`` or names another file). SWAT+ does not read
    # them, so neither do we; the names are kept for diagnostics.
    ignored_files: tuple[str, ...] = ()

    # Required input files SWAT+ will not find (file.cio null, or not in the
    # folder). The parser read what SWAT+ falls back to in their place (an
    # empty table, or the control file's defaults); setup.files_present
    # reports them.
    missing_inputs: tuple[MissingInput, ...] = ()

    # Observed streamflow at gauges (a ``swatplus_studio.observed.GaugeIndex``),
    # attached with :meth:`with_observed`. It does not come from the
    # TxtInOut folder, so it is ``None`` after :meth:`read`, and the
    # evaluation rules that ``require`` it are skipped. Typed ``Any`` here
    # because ``swatplus_studio.observed`` imports this module.
    observed: Any = None

    def with_observed(self, index: GaugeIndex) -> TxtInOutProject:
        """A copy of this project with observed gauge data attached."""
        from swatplus_studio.observed import GaugeIndex

        if not isinstance(index, GaugeIndex):
            raise TypeError(f"with_observed needs a GaugeIndex, got {type(index).__name__}")
        return self.model_copy(update={"observed": index})

    # A calibration of this project (a ``swatplus_studio.calibration.results.
    # CalibrationRecord``), attached with :meth:`with_calibration` so the
    # calibration-stage rules that ``require`` it run. ``None`` after
    # :meth:`read`; typed ``Any`` because the calibration package imports
    # this module.
    calibration: Any = None

    def with_calibration(self, record: CalibrationRecord) -> TxtInOutProject:
        """A copy of this project with a calibration attached."""
        from swatplus_studio.calibration.results import CalibrationRecord

        if not isinstance(record, CalibrationRecord):
            raise TypeError(
                f"with_calibration needs a CalibrationRecord, got {type(record).__name__}"
            )
        return self.model_copy(update={"calibration": record})

    @property
    def topology(self) -> TopologyAccessor:
        """Graph-level queries derived from parsed ``*.con`` tables."""
        return TopologyAccessor(self)

    @functools.cached_property
    def series(self) -> SeriesAccessor:
        """Daily / monthly output series of the output folder, opened on demand.

        Built on first access and reused afterwards (a cached property
        writes the instance ``__dict__`` directly, so the frozen model
        allows it). Nothing is read until a series is asked for; rows
        are cached as parquet under the project's
        ``swatplus_studio_v1/app/cache/outputs/<scenario>/``.
        """
        return SeriesAccessor(
            self.outputs.folder,
            csvout=self.print_prt.csvout,
            cache_dir=series_cache_dir(self.folder),
        )

    @classmethod
    def read(cls, folder: Path, *, progress: Progress | None = None) -> TxtInOutProject:
        """Parse every input file ``file.cio`` enables in ``folder``, plus the outputs.

        ``progress(done, total, item)`` is called before each step
        (``file.cio``, each input slot, the outputs) with the file it reads.
        """
        folder = Path(folder)
        report = progress or _no_progress
        if not folder.is_dir():
            raise NotADirectoryError(f"TxtInOut folder not found: {folder}")

        # Any ``record_drift()`` call inside a parser lands in this registry.
        # Keeping the scope project-wide (not per-file) means rule checks can
        # aggregate drift across files without threading the registry through
        # each parser's signature. ``file.cio`` is parsed inside the scope
        # too, so drift it records is kept.
        with DriftRegistry() as drift_reg:
            # ``file.cio`` comes first: it is the manifest for everything else,
            # and it lets us fail fast on unsupported SWAT+ versions (rev.60.x
            # projects would otherwise crash later in ``object.cnt`` /
            # ``codes.bsn`` / ``hydrology.hyd`` with header drift errors that
            # don't tell the user to upgrade).
            report(0, _READ_STEPS, "file.cio")
            file_cio = _read_file_cio(folder)
            check_swatplus_version(file_cio)
            return cls._read_inner(folder, file_cio, drift_reg, report)

    @classmethod
    def _read_inner(
        cls,
        folder: Path,
        file_cio: FileCio,
        drift_reg: DriftRegistry,
        report: Progress,
    ) -> TxtInOutProject:
        ignored: list[str] = []
        missing: list[MissingInput] = []
        inputs: dict[str, Any] = {}
        for i, entry in enumerate(_INPUTS, start=1):
            report(i, _READ_STEPS, file_cio.file_for(entry.slot) or entry.slot.default)
            inputs[entry.field] = _read_input(folder, file_cio, entry, ignored, missing)
        report(_READ_STEPS - 1, _READ_STEPS, "output files")
        out_folder, out_error = _output_folder(folder, file_cio)
        outputs = (
            OutputsNamespace.read(out_folder)
            if out_error is None
            else OutputsNamespace(folder=out_folder, errors=(("file.cio", out_error),))
        )
        return cls(
            folder=folder,
            file_cio=file_cio,
            outputs=outputs,
            drifts=drift_reg.all(),
            ignored_files=tuple(ignored),
            missing_inputs=tuple(missing),
            **inputs,
        )


Progress = Callable[[int, int, str], None]
"""``progress(done, total, item)``: a step of a long read or check is starting."""

# file.cio, every input slot, then the outputs.
_READ_STEPS = len(_INPUTS) + 2


def _no_progress(done: int, total: int, item: str) -> None:
    del done, total, item


__all__ = ["ParseError", "Progress", "TxtInOutProject"]
