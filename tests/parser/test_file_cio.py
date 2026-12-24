"""Tests for ``swatplus_studio.parser.inputs.file_cio``."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.diagnostics.drift import DriftRegistry
from swatplus_studio.parser._base import UnsupportedSwatPlusVersionError
from swatplus_studio.parser.inputs.file_cio import (
    CIO_SECTIONS,
    CioSlot,
    FileCio,
    check_swatplus_version,
    parse_file_cio,
    parse_swatplus_rev,
)


def test_parse_minimal(minimal_project: Path) -> None:
    f = parse_file_cio(minimal_project / "file.cio")
    assert isinstance(f, FileCio)
    assert f.swatplus_version == "61.0.2"
    assert f.editor_version == "3.1.4"

    simulation = f.section("simulation")
    assert simulation is not None
    assert simulation.files == ("time.sim", "print.prt", None, "object.cnt", None)

    basin = f.section("basin")
    assert basin is not None
    assert basin.files == ("codes.bsn", "parameters.bsn")

    hru = f.section("hru")
    assert hru is not None
    assert hru.files == ("hru-data.hru", None)

    assert f.section("nonexistent") is None


def test_parse_uru(uru_project: Path) -> None:
    f = parse_file_cio(uru_project / "file.cio")
    assert f.swatplus_version == "61.0.2"
    assert f.editor_version == "3.1.4"

    for section_name in ("simulation", "basin", "climate", "hru", "soils"):
        assert f.section(section_name) is not None, f"missing section {section_name}"

    simulation = f.section("simulation")
    assert simulation is not None
    assert simulation.files[0] == "time.sim"
    assert simulation.files[1] == "print.prt"


class TestSwatplusVersionGate:
    """Behaviour of the ``rev.61+`` floor enforced via :func:`check_swatplus_version`."""

    def _cio(self, tmp_path: Path, title: str) -> FileCio:
        p = tmp_path / "file.cio"
        p.write_text(title + "\nsimulation time.sim print.prt null null null\n")
        return parse_file_cio(p)

    def test_rev_triple_parses(self) -> None:
        assert parse_swatplus_rev("61.0.2") == (61, 0, 2)
        assert parse_swatplus_rev("60.5.4") == (60, 5, 4)
        assert parse_swatplus_rev("61.0.2-dev") == (61, 0, 2)

    def test_rev_triple_rejects_junk(self) -> None:
        assert parse_swatplus_rev(None) is None
        assert parse_swatplus_rev("") is None
        assert parse_swatplus_rev("beta") is None
        assert parse_swatplus_rev("61.0") is None

    def test_rev61_accepted(self, tmp_path: Path) -> None:
        cio = self._cio(
            tmp_path,
            "file.cio: written by SWAT+ editor v3.1.4 on 2026-03-18 for SWAT+ rev.61.0.2",
        )
        check_swatplus_version(cio)  # no raise

    def test_rev60_rejected(self, tmp_path: Path) -> None:
        cio = self._cio(
            tmp_path,
            "file.cio: written by SWAT+ editor v2.1.3 on 2022-11-10 for SWAT+ rev.60.5.4",
        )
        with pytest.raises(UnsupportedSwatPlusVersionError) as exc_info:
            check_swatplus_version(cio)
        msg = str(exc_info.value)
        assert "rev.60.5.4" in msg
        assert "rev.61+" in msg

    def test_unparseable_version_fails_open(self, tmp_path: Path) -> None:
        """An exotic or custom-build version shouldn't be silently blocked —
        if the project has real problems, downstream parsers will surface
        them."""
        cio = self._cio(
            tmp_path,
            "file.cio: custom build for SWAT+ rev.experimental",
        )
        check_swatplus_version(cio)  # no raise


class TestManifestLookup:
    """Positional section lookup and slot resolution, as in ``readcio_read``."""

    def test_minimal_fixture_has_the_editor_line_order(self, minimal_project: Path) -> None:
        f = parse_file_cio(minimal_project / "file.cio")
        assert tuple(s.name for s in f.sections) == CIO_SECTIONS[: len(f.sections)]
        assert len(f.sections) == 30  # rev.61 files stop before out_path
        assert f.sections[0].line_no == 2

    def test_file_for_resolves_named_null_and_short_slots(self, minimal_project: Path) -> None:
        f = parse_file_cio(minimal_project / "file.cio")
        assert f.file_for(CioSlot("simulation", 1, "time.sim")) == "time.sim"
        assert f.file_for(CioSlot("connect", 13, "chandeg.con")) == "chandeg.con"
        # Literal null.
        assert f.file_for(CioSlot("simulation", 3, "object.prt")) is None
        # rev.61 basin lines have two slots; carbon.bsn (slot 3) arrived in rev.62.
        assert f.file_for(CioSlot("basin", 3, "carbon.bsn")) is None

    def test_missing_line_resolves_to_none(self, tmp_path: Path) -> None:
        p = tmp_path / "file.cio"
        p.write_text("title for SWAT+ rev.61.0.2\nsimulation time.sim print.prt null null null\n")
        f = parse_file_cio(p)
        assert f.section("basin") is None
        assert f.file_for(CioSlot("basin", 1, "codes.bsn")) is None

    def test_sections_are_positional_and_relabels_are_drift(self, tmp_path: Path) -> None:
        # SWAT+ reads line 3 as the basin section whatever its label says.
        p = tmp_path / "file.cio"
        p.write_text(
            "title for SWAT+ rev.61.0.2\n"
            "simulation time.sim print.prt null object.cnt null\n"
            "bsn codes.bsn parameters.bsn\n"
        )
        with DriftRegistry() as reg:
            f = parse_file_cio(p)
        basin = f.section("basin")
        assert basin is not None
        assert basin.name == "bsn"
        assert basin.line_no == 3
        assert f.section("bsn") is None
        assert f.file_for(CioSlot("basin", 2, "parameters.bsn")) == "parameters.bsn"
        (rec,) = reg.all()
        assert rec.file == "file.cio"
        assert rec.column == "basin"
        assert rec.observed == "bsn"
        assert rec.category == "user_invalid"
        assert "readcio_read.f90" in rec.source_ref

    def test_uru_labels_match_positions(self, uru_project: Path) -> None:
        with DriftRegistry() as reg:
            f = parse_file_cio(uru_project / "file.cio")
        assert reg.all() == ()
        # The slots P-1 is about: null although the files are on disk.
        assert f.file_for(CioSlot("connect", 8, "reservoir.con")) is None
        assert f.file_for(CioSlot("reservoir", 2, "reservoir.res")) is None
        assert f.file_for(CioSlot("reservoir", 3, "hydrology.res")) is None
        assert f.file_for(CioSlot("reservoir", 4, "sediment.res")) == "sediment.res"
