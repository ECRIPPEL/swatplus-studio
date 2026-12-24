"""Shared fixtures for the diagnostic-engine tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from swatplus_studio.diagnostics import registry
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
RULES_DIR = FIXTURES_DIR / "diagnostic_rules"


@pytest.fixture(scope="session")
def rule_fixtures_dir() -> Path:
    """Path to the committed synthetic rule YAML fixtures."""
    return RULES_DIR


@pytest.fixture(scope="session")
def minimal_project() -> Path:
    """Path to the committed, synthetic minimal SWAT+ project.

    Re-declared here (duplicate of the same-named fixture in
    ``tests/parser/conftest.py``) so diagnostic-engine tests can build
    a real :class:`TxtInOutProject` without pulling in ``tests.parser``.
    """
    return FIXTURES_DIR / "txtinout_minimal"


@pytest.fixture
def clean_registry() -> Iterator[None]:
    """Snapshot and restore the module-level check registry.

    Tests register synthetic checks at module load time; this fixture
    lets individual tests register / unregister without leaking state
    into later tests in the same session.
    """
    snapshot = dict(registry._CHECKS)
    try:
        yield
    finally:
        registry._CHECKS.clear()
        registry._CHECKS.update(snapshot)


@pytest.fixture
def clean_setup_project(minimal_project: Path) -> TxtInOutProject:
    """A ``TxtInOutProject`` with every bundled rule satisfied.

    The committed minimal fixture is faithful to the SWAT+ file grammar
    but is not an internally-consistent project. Several kinds of drift
    fire bundled rules on the raw fixture, so we ``model_copy`` each
    one — leaving the on-disk files untouched so other parser tests
    keep pinning the exact bytes they were written against:

    * **Period and counts:** a 1-year warm-up (``nyskip=1``) on a 2-year run;
      ``object.cnt.res=0`` but ``reservoir.con`` lists one row; the
      ``chandeg.con`` channel is counted in ``cha`` instead of ``lcha``; no channel
      flows into the reservoir (a second channel, ``cha002``, does in the copy).
    * **Cross-file references:** ``codes.bsn.pet=1`` (Penman-Monteith)
      would fire ``setup.pet_method_vs_climate`` because every station has
      ``tmp/slr/hmd/wnd = sim``; the two HRU rows reference ``soil=soil1``
      which isn't in ``soils.sol``; the single ``chandeg.con`` row is a
      self-loop (``cha001 → cha001``) with ``out_tot=1`` and no outfall;
      ``pcp.cli`` lists filenames that don't exist on disk; the HRUs name a
      ``snow.sno`` row while ``file.cio`` has no ``snow.sno``.
    * **Land-use links:** ``corn_lum`` names a plant community and both land
      uses a curve number table that are not in the fixture's ``plant.ini`` /
      ``cntable.lum``, and ``corn_rot``'s automatic operation names a decision
      table ``lum.dtl`` does not have.
    * **HRUs per subbasin:** two HRUs in one subbasin fire the HRU
      density rules (``setup.hru.*_per_subbasin`` / ``*_few_hrus``);
      without ``rout_unit.def`` they skip.
    """
    project = TxtInOutProject.read(minimal_project)
    fixed_time = project.time_sim.model_copy(update={"yrc_end": 2009})
    fixed_print = project.print_prt.model_copy(update={"nyskip": 3})
    assert project.object_cnt is not None
    # The fixture counts its SWAT-DEG channel in cha; SWAT+ counts chandeg.con in lcha.
    fixed_cnt = project.object_cnt.model_copy(update={"res": 1, "cha": 0, "lcha": 2})
    # ...and its obj total is the sum of the counts again.
    counts = ("hru", "lhru", "rtu", "gwfl", "aqu", "cha", "res", "rec", "exco", "dlr")
    counts += ("can", "pmp", "out", "lcha", "aqu2d", "hrd", "wro")
    fixed_cnt = fixed_cnt.model_copy(update={"obj": sum(getattr(fixed_cnt, c) for c in counts)})
    # pet=2 (Hargreaves) reads the temperature only; sta001 observes it, so
    # the PET-vs-climate rule emits nothing.
    fixed_codes = project.codes_bsn.model_copy(update={"pet": 2})
    assert project.weather_sta is not None
    sta_rows = (
        project.weather_sta.rows[0].model_copy(update={"tmp": "sta001.tmp"}),
        *project.weather_sta.rows[1:],
    )
    fixed_sta = project.weather_sta.model_copy(update={"rows": sta_rows})
    # Point both HRU rows at a soil name that actually exists in soils.sol, and
    # drop their snow parameters: file.cio has no snow.sno slot in the fixture.
    fixed_hru_rows = tuple(
        r.model_copy(update={"soil": "sandy_loam", "snow": None}) for r in project.hru_data.rows
    )
    fixed_hru_data = project.hru_data.model_copy(update={"rows": fixed_hru_rows})
    # Convert the single cha001 row into a proper outfall: no connections,
    # out_tot=0 — satisfies outfall existence and avoids the self-loop
    # cycle detection branch.
    assert project.chandeg_con is not None
    clean_cha_row = project.chandeg_con.rows[0].model_copy(update={"out_tot": 0, "connections": ()})
    # A second channel flows into the reservoir, which drains to cha001 (reservoir.con):
    # cha002 -> res001 -> cha001, so the reservoir is connected both ways.
    from swatplus_studio.parser.models import ConConnection

    into_res = ConConnection(obj_typ="res", obj_id=1, hyd_typ="tot", frac=1.0)
    upstream = clean_cha_row.model_copy(
        update={"id": 2, "name": "cha002", "out_tot": 1, "connections": (into_res,)}
    )
    fixed_chandeg = project.chandeg_con.model_copy(update={"rows": (clean_cha_row, upstream)})
    # Land uses that name rows plant.ini and cntable.lum have, and an automatic
    # operation that names a decision table lum.dtl has.
    communities = {c.pcom_name for c in project.plant_ini.communities}
    cn_tables = project.cntable_lum.rows if project.cntable_lum is not None else ()
    fixed_lum_rows = tuple(
        r.model_copy(
            update={
                "plnt_com": r.plnt_com if r.plnt_com in communities else "rotation_comm",
                "cn2": cn_tables[0].name if cn_tables else None,
            }
        )
        for r in project.landuse_lum.rows
    )
    fixed_lum = project.landuse_lum.model_copy(update={"rows": fixed_lum_rows})
    assert project.lum_dtl is not None
    table = project.lum_dtl.tables[0].name
    fixed_schedules = tuple(
        sch.model_copy(
            update={"autos": tuple(a.model_copy(update={"op_typ": table}) for a in sch.autos)}
        )
        for sch in project.management_sch.schedules
    )
    fixed_mgt = project.management_sch.model_copy(update={"schedules": fixed_schedules})
    return project.model_copy(
        update={
            "time_sim": fixed_time,
            "print_prt": fixed_print,
            "object_cnt": fixed_cnt,
            "codes_bsn": fixed_codes,
            "weather_sta": fixed_sta,
            "hru_data": fixed_hru_data,
            "chandeg_con": fixed_chandeg,
            "landuse_lum": fixed_lum,
            "management_sch": fixed_mgt,
            # pcp.cli lists station filenames (sta001.pcp, sta002.pcp,
            # sta003.pcp) that aren't present in the scrubbed fixture
            # directory — dropping the index tells wx.source_consistency
            # to skip that variable entirely.
            "pcp_cli": None,
            # The HRU density rules map HRUs to subbasins through the
            # routing units; the fixture has 2 HRUs in one subbasin.
            "rout_unit_def": None,
        }
    )
