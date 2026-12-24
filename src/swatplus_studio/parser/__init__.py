"""Typed parsers for SWAT+ TxtInOut files."""

from swatplus_studio.parser._base import ParseError
from swatplus_studio.parser.inputs._decision_table import (
    DecisionTable,
    DtlAction,
    DtlCondition,
    parse_decision_tables,
)
from swatplus_studio.parser.inputs.aqu_catunit_ele import (
    AquCatunitEle,
    AquCatunitEleRow,
    parse_aqu_catunit_ele,
)
from swatplus_studio.parser.inputs.aquifer_aqu import AquiferAqu, AquiferAquRow, parse_aquifer_aqu
from swatplus_studio.parser.inputs.aquifer_con import AquiferCon, AquiferConRow, parse_aquifer_con
from swatplus_studio.parser.inputs.cal_parms_cal import (
    CalParmsCal,
    CalParmsCalRow,
    parse_cal_parms_cal,
)
from swatplus_studio.parser.inputs.calibration_cal import (
    CalibrationCal,
    CalibrationChange,
    CalibrationCondition,
    parse_calibration_cal,
)
from swatplus_studio.parser.inputs.chandeg_con import ChandegCon, ChandegConRow, parse_chandeg_con
from swatplus_studio.parser.inputs.channel_lte_cha import (
    ChannelLteCha,
    ChannelLteChaRow,
    parse_channel_lte_cha,
)
from swatplus_studio.parser.inputs.chem_app_ops import (
    ChemAppOps,
    ChemAppOpsRow,
    parse_chem_app_ops,
)
from swatplus_studio.parser.inputs.cntable_lum import CnTableLum, CnTableLumRow, parse_cntable_lum
from swatplus_studio.parser.inputs.codes_bsn import CodesBsn, parse_codes_bsn
from swatplus_studio.parser.inputs.codes_sft import CodesSft, parse_codes_sft
from swatplus_studio.parser.inputs.cons_practice_lum import (
    ConsPracticeLum,
    ConsPracticeLumRow,
    parse_cons_practice_lum,
)
from swatplus_studio.parser.inputs.fertilizer_frt import (
    FertilizerFrt,
    FertilizerFrtRow,
    parse_fertilizer_frt,
)
from swatplus_studio.parser.inputs.file_cio import FileCio, FileCioSection, parse_file_cio
from swatplus_studio.parser.inputs.fire_ops import FireOps, FireOpsRow, parse_fire_ops
from swatplus_studio.parser.inputs.graze_ops import GrazeOps, GrazeOpsRow, parse_graze_ops
from swatplus_studio.parser.inputs.harv_ops import HarvOps, HarvOpsRow, parse_harv_ops
from swatplus_studio.parser.inputs.hru_con import HruCon, HruConRow, parse_hru_con
from swatplus_studio.parser.inputs.hru_data import HruData, HruDataRow, parse_hru_data
from swatplus_studio.parser.inputs.hyd_sed_lte_cha import (
    HydSedLteCha,
    HydSedLteChaRow,
    parse_hyd_sed_lte_cha,
)
from swatplus_studio.parser.inputs.hydrology_hyd import (
    HydrologyHyd,
    HydrologyHydRow,
    parse_hydrology_hyd,
)
from swatplus_studio.parser.inputs.hydrology_res import (
    HydrologyRes,
    HydrologyResRow,
    parse_hydrology_res,
)
from swatplus_studio.parser.inputs.hydrology_wet import (
    HydrologyWet,
    HydrologyWetRow,
    parse_hydrology_wet,
)
from swatplus_studio.parser.inputs.initial_any import InitialAny, InitialAnyRow, parse_initial_any
from swatplus_studio.parser.inputs.irr_ops import IrrOps, IrrOpsRow, parse_irr_ops
from swatplus_studio.parser.inputs.landuse_lum import LanduseLum, LanduseLumRow, parse_landuse_lum
from swatplus_studio.parser.inputs.ls_unit_def import LsUnitDef, LsUnitDefRow, parse_ls_unit_def
from swatplus_studio.parser.inputs.ls_unit_ele import LsUnitEle, LsUnitEleRow, parse_ls_unit_ele
from swatplus_studio.parser.inputs.lum_dtl import LumDtl, parse_lum_dtl
from swatplus_studio.parser.inputs.management_sch import (
    AutoOp,
    ManagementSch,
    ManagementSchedule,
    ScheduledOp,
    parse_management_sch,
)
from swatplus_studio.parser.inputs.nutrients_cha import (
    NutrientsCha,
    NutrientsChaRow,
    parse_nutrients_cha,
)
from swatplus_studio.parser.inputs.nutrients_res import (
    NutrientsRes,
    NutrientsResRow,
    parse_nutrients_res,
)
from swatplus_studio.parser.inputs.nutrients_sol import (
    NutrientsSol,
    NutrientsSolRow,
    parse_nutrients_sol,
)
from swatplus_studio.parser.inputs.object_cnt import ObjectCnt, parse_object_cnt
from swatplus_studio.parser.inputs.object_prt import ObjectPrt, ObjectPrtRow, parse_object_prt
from swatplus_studio.parser.inputs.om_water_ini import OmWaterIni, OmWaterIniRow, parse_om_water_ini
from swatplus_studio.parser.inputs.ovn_table_lum import (
    OvnTableLum,
    OvnTableLumRow,
    parse_ovn_table_lum,
)
from swatplus_studio.parser.inputs.parameters_bsn import ParametersBsn, parse_parameters_bsn
from swatplus_studio.parser.inputs.pesticide_pes import (
    PesticidePes,
    PesticidePesRow,
    parse_pesticide_pes,
)
from swatplus_studio.parser.inputs.plant_gro_sft import (
    PlantGroSft,
    PlantGroSftGroup,
    PlantGroSftTarget,
    parse_plant_gro_sft,
)
from swatplus_studio.parser.inputs.plant_ini import (
    PlantCommunity,
    PlantIni,
    PlantMember,
    parse_plant_ini,
)
from swatplus_studio.parser.inputs.plant_parms_sft import (
    PlantParmsSft,
    PlantParmsSftGroup,
    PlantParmsSftRow,
    parse_plant_parms_sft,
)
from swatplus_studio.parser.inputs.print_prt import ObjectPrintFlags, PrintPrt, parse_print_prt
from swatplus_studio.parser.inputs.res_rel_dtl import ResRelDtl, parse_res_rel_dtl
from swatplus_studio.parser.inputs.reservoir_con import (
    ReservoirCon,
    ReservoirConRow,
    parse_reservoir_con,
)
from swatplus_studio.parser.inputs.reservoir_res import (
    ReservoirRes,
    ReservoirResRow,
    parse_reservoir_res,
)
from swatplus_studio.parser.inputs.rout_unit_con import (
    RoutUnitCon,
    RoutUnitConRow,
    parse_rout_unit_con,
)
from swatplus_studio.parser.inputs.rout_unit_def import (
    RoutUnitDef,
    RoutUnitDefRow,
    parse_rout_unit_def,
)
from swatplus_studio.parser.inputs.rout_unit_ele import (
    RoutUnitEle,
    RoutUnitEleRow,
    parse_rout_unit_ele,
)
from swatplus_studio.parser.inputs.rout_unit_rtu import (
    RoutUnitRtu,
    RoutUnitRtuRow,
    parse_rout_unit_rtu,
)
from swatplus_studio.parser.inputs.sediment_res import (
    SedimentRes,
    SedimentResRow,
    parse_sediment_res,
)
from swatplus_studio.parser.inputs.soil_plant_ini import (
    SoilPlantIni,
    SoilPlantIniRow,
    parse_soil_plant_ini,
)
from swatplus_studio.parser.inputs.soils_sol import Soil, SoilLayer, SoilsSol, parse_soils_sol
from swatplus_studio.parser.inputs.sweep_ops import SweepOps, SweepOpsRow, parse_sweep_ops
from swatplus_studio.parser.inputs.tillage_til import TillageTil, TillageTilRow, parse_tillage_til
from swatplus_studio.parser.inputs.time_sim import TimeSim, parse_time_sim
from swatplus_studio.parser.inputs.topography_hyd import (
    TopographyHyd,
    TopographyHydRow,
    parse_topography_hyd,
)
from swatplus_studio.parser.inputs.water_balance_sft import (
    WaterBalanceSft,
    WaterBalanceSftGroup,
    WaterBalanceSftTarget,
    parse_water_balance_sft,
)
from swatplus_studio.parser.inputs.wb_parms_sft import WbParmsSft, WbParmsSftRow, parse_wb_parms_sft
from swatplus_studio.parser.inputs.weather_cli import WeatherCli, parse_weather_cli
from swatplus_studio.parser.inputs.weather_sta_cli import (
    WeatherStaCli,
    WeatherStaCliRow,
    parse_weather_sta_cli,
)
from swatplus_studio.parser.inputs.weather_wgn_cli import (
    WeatherWgnCli,
    WgnMonth,
    WgnStation,
    parse_weather_wgn_cli,
)
from swatplus_studio.parser.inputs.wetland_wet import WetlandWet, WetlandWetRow, parse_wetland_wet
from swatplus_studio.parser.models import ConConnection, ParsedFile
from swatplus_studio.parser.outputs import (
    OutputParseError,
    OutputsNamespace,
    parse_aquifer_aa,
    parse_basin_ls_aa,
    parse_basin_nb_aa,
    parse_basin_pw_aa,
    parse_basin_wb_aa,
    parse_channel_sd_aa,
    parse_channel_sdmorph_aa,
    parse_hru_ls_aa,
    parse_hru_nb_aa,
    parse_hru_pw_aa,
    parse_hru_wb_aa,
    parse_reservoir_aa,
    parse_wetland_aa,
)
from swatplus_studio.parser.topology import TopologyAccessor
from swatplus_studio.parser.txtinout import TxtInOutProject

__all__ = [
    "AquCatunitEle",
    "AquCatunitEleRow",
    "AquiferAqu",
    "AquiferAquRow",
    "AquiferCon",
    "AquiferConRow",
    "AutoOp",
    "CalParmsCal",
    "CalParmsCalRow",
    "CalibrationCal",
    "CalibrationChange",
    "CalibrationCondition",
    "ChandegCon",
    "ChandegConRow",
    "ChannelLteCha",
    "ChannelLteChaRow",
    "ChemAppOps",
    "ChemAppOpsRow",
    "CnTableLum",
    "CnTableLumRow",
    "CodesBsn",
    "CodesSft",
    "ConConnection",
    "ConsPracticeLum",
    "ConsPracticeLumRow",
    "DecisionTable",
    "DtlAction",
    "DtlCondition",
    "FertilizerFrt",
    "FertilizerFrtRow",
    "FileCio",
    "FileCioSection",
    "FireOps",
    "FireOpsRow",
    "GrazeOps",
    "GrazeOpsRow",
    "HarvOps",
    "HarvOpsRow",
    "HruCon",
    "HruConRow",
    "HruData",
    "HruDataRow",
    "HydSedLteCha",
    "HydSedLteChaRow",
    "HydrologyHyd",
    "HydrologyHydRow",
    "HydrologyRes",
    "HydrologyResRow",
    "HydrologyWet",
    "HydrologyWetRow",
    "InitialAny",
    "InitialAnyRow",
    "IrrOps",
    "IrrOpsRow",
    "LanduseLum",
    "LanduseLumRow",
    "LsUnitDef",
    "LsUnitDefRow",
    "LsUnitEle",
    "LsUnitEleRow",
    "LumDtl",
    "ManagementSch",
    "ManagementSchedule",
    "NutrientsCha",
    "NutrientsChaRow",
    "NutrientsRes",
    "NutrientsResRow",
    "NutrientsSol",
    "NutrientsSolRow",
    "ObjectCnt",
    "ObjectPrintFlags",
    "ObjectPrt",
    "ObjectPrtRow",
    "OmWaterIni",
    "OmWaterIniRow",
    "OutputParseError",
    "OutputsNamespace",
    "OvnTableLum",
    "OvnTableLumRow",
    "ParametersBsn",
    "ParseError",
    "ParsedFile",
    "PesticidePes",
    "PesticidePesRow",
    "PlantCommunity",
    "PlantGroSft",
    "PlantGroSftGroup",
    "PlantGroSftTarget",
    "PlantIni",
    "PlantMember",
    "PlantParmsSft",
    "PlantParmsSftGroup",
    "PlantParmsSftRow",
    "PrintPrt",
    "ResRelDtl",
    "ReservoirCon",
    "ReservoirConRow",
    "ReservoirRes",
    "ReservoirResRow",
    "RoutUnitCon",
    "RoutUnitConRow",
    "RoutUnitDef",
    "RoutUnitDefRow",
    "RoutUnitEle",
    "RoutUnitEleRow",
    "RoutUnitRtu",
    "RoutUnitRtuRow",
    "ScheduledOp",
    "SedimentRes",
    "SedimentResRow",
    "Soil",
    "SoilLayer",
    "SoilPlantIni",
    "SoilPlantIniRow",
    "SoilsSol",
    "SweepOps",
    "SweepOpsRow",
    "TillageTil",
    "TillageTilRow",
    "TimeSim",
    "TopographyHyd",
    "TopographyHydRow",
    "TopologyAccessor",
    "TxtInOutProject",
    "WaterBalanceSft",
    "WaterBalanceSftGroup",
    "WaterBalanceSftTarget",
    "WbParmsSft",
    "WbParmsSftRow",
    "WeatherCli",
    "WeatherStaCli",
    "WeatherStaCliRow",
    "WeatherWgnCli",
    "WetlandWet",
    "WetlandWetRow",
    "WgnMonth",
    "WgnStation",
    "parse_aqu_catunit_ele",
    "parse_aquifer_aa",
    "parse_aquifer_aqu",
    "parse_aquifer_con",
    "parse_basin_ls_aa",
    "parse_basin_nb_aa",
    "parse_basin_pw_aa",
    "parse_basin_wb_aa",
    "parse_cal_parms_cal",
    "parse_calibration_cal",
    "parse_chandeg_con",
    "parse_channel_lte_cha",
    "parse_channel_sd_aa",
    "parse_channel_sdmorph_aa",
    "parse_chem_app_ops",
    "parse_cntable_lum",
    "parse_codes_bsn",
    "parse_codes_sft",
    "parse_cons_practice_lum",
    "parse_decision_tables",
    "parse_fertilizer_frt",
    "parse_file_cio",
    "parse_fire_ops",
    "parse_graze_ops",
    "parse_harv_ops",
    "parse_hru_con",
    "parse_hru_data",
    "parse_hru_ls_aa",
    "parse_hru_nb_aa",
    "parse_hru_pw_aa",
    "parse_hru_wb_aa",
    "parse_hyd_sed_lte_cha",
    "parse_hydrology_hyd",
    "parse_hydrology_res",
    "parse_hydrology_wet",
    "parse_initial_any",
    "parse_irr_ops",
    "parse_landuse_lum",
    "parse_ls_unit_def",
    "parse_ls_unit_ele",
    "parse_lum_dtl",
    "parse_management_sch",
    "parse_nutrients_cha",
    "parse_nutrients_res",
    "parse_nutrients_sol",
    "parse_object_cnt",
    "parse_object_prt",
    "parse_om_water_ini",
    "parse_ovn_table_lum",
    "parse_parameters_bsn",
    "parse_pesticide_pes",
    "parse_plant_gro_sft",
    "parse_plant_ini",
    "parse_plant_parms_sft",
    "parse_print_prt",
    "parse_res_rel_dtl",
    "parse_reservoir_aa",
    "parse_reservoir_con",
    "parse_reservoir_res",
    "parse_rout_unit_con",
    "parse_rout_unit_def",
    "parse_rout_unit_ele",
    "parse_rout_unit_rtu",
    "parse_sediment_res",
    "parse_soil_plant_ini",
    "parse_soils_sol",
    "parse_sweep_ops",
    "parse_tillage_til",
    "parse_time_sim",
    "parse_topography_hyd",
    "parse_water_balance_sft",
    "parse_wb_parms_sft",
    "parse_weather_cli",
    "parse_weather_sta_cli",
    "parse_weather_wgn_cli",
    "parse_wetland_aa",
    "parse_wetland_wet",
]
