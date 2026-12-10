"""ROADMAP step 5 - the .dss importer, ported from the designer's core/importer.py.

The reference numbers are `main.py --selfcheck circuits\\13Bus\\IEEE13Nodeckt.dss`,
which reaches its counts through core/loader.py and the engine rather than through
anything in this file, so it is an independent check rather than a restatement.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import opendssdirect as dss
import pytest

from core.designer.importer import (
    ImportFailure,
    import_dss,
    import_dss_files,
    import_dss_path,
)
from core.designer.model import Circuit
from core.designer.project import load_project, save_project
from core.designer.compiler import compile_circuit
from core.session import CircuitSession

REPO_ROOT = Path(__file__).resolve().parent.parent
BUSDIR = REPO_ROOT / "circuits" / "13Bus"
MAIN = BUSDIR / "IEEE13Nodeckt.dss"
LINECODES = BUSDIR / "IEEELineCodes.DSS"


@pytest.fixture(scope="module")
def imported() -> dict:
    """The 13-bus read the way a real File > Open would: the main file AND the file it
    references, because the 13-bus redirects to IEEELineCodes.DSS."""
    files = [{"name": p.name, "text": p.read_text(encoding="utf-8")}
             for p in (MAIN, LINECODES)]
    return import_dss_files(files)


@pytest.fixture(scope="module")
def circuit(imported: dict) -> Circuit:
    return Circuit.model_validate(imported["circuit"])


# --- the reference circuit --------------------------------------------------

def test_the_13_bus_imports_without_anything_unsupported(imported):
    assert imported["unsupported"] == []


def test_it_yields_one_busbar_per_bus(circuit):
    """Sixteen, which is the number --selfcheck reports for this circuit."""
    assert len([n for n in circuit.nodes if n.type == "busbar"]) == 16


def test_the_busbars_carry_the_real_bus_names(circuit):
    """A drawing whose buses are all called 'bus_1' cannot be read by anyone,
    including us, so the names have to survive the round trip through the engine."""
    names = {n.params.get("name") for n in circuit.nodes if n.type == "busbar"}
    for expected in ("611", "650", "671", "rg60"):
        assert expected in names


def test_every_load_survives(circuit):
    assert len([n for n in circuit.nodes if n.type == "load"]) == 15


def test_the_three_regulators_and_two_plain_transformers_are_kept(circuit):
    """The 13-bus has five transformers, three of which a RegControl drives. The
    drawing models those as regulators rather than transformers, which is the same
    five physical machines seen two ways - and 2 + 3 is 5."""
    kinds = Counter(n.type for n in circuit.nodes)
    assert kinds["regulator"] == 3
    assert kinds["transformer"] == 2


def test_the_conductor_library_survives(circuit):
    """7 of the 36 LineCodes are used by a line; the rest are reported as unused
    rather than silently dropped, which is what the warning below says."""
    assert len(circuit.lineCodes) == 7
    for spec in circuit.lineCodes.values():
        assert spec.rmatrix or spec.r1 is not None


def test_lines_arrive_as_line_edges_not_wires(circuit):
    kinds = Counter(e.type for e in circuit.edges)
    assert kinds["line"] == 11
    assert kinds["wire"] == 54


def test_comments_from_the_file_are_kept(circuit):
    """Keyed by the element they sat above, and preserved verbatim. The 13-bus has no
    header comment above `new circuit`, so there is no "circuit" key here - the
    comments that exist belong to the sub transformer, the capacitors and the lines."""
    assert circuit.comments
    assert "transformer.sub" in circuit.comments
    assert circuit.comments["transformer.sub"].lstrip().startswith("!")
    assert any(key.startswith("line.") for key in circuit.comments)


# --- what the importer tells you --------------------------------------------

def test_the_missing_geographic_file_is_reported_not_guessed(imported):
    """BusCoords IEEE13Node_BusXY.csv sits next to the circuit but was not supplied,
    and the importer says so rather than inventing a layout."""
    assert any("BusCoords" in w for w in imported["warnings"])


def test_unused_line_codes_are_reported_rather_than_dropped_silently(imported):
    assert any("line codes" in w for w in imported["warnings"])


def test_a_file_that_references_another_is_refused_with_an_explanation():
    """The single most likely thing to get wrong in a File > Open dialog, and the
    message has to tell the user what to do about it."""
    with pytest.raises(ImportFailure) as exc:
        import_dss(MAIN.read_text(encoding="utf-8"))
    message = str(exc.value)
    assert "IEEELineCodes" in message
    assert "Ctrl+click" in message


# --- it produces a usable drawing ------------------------------------------

def test_the_imported_circuit_survives_a_project_save_and_load(circuit, tmp_path):
    """Import is only worth anything if what it produced can be kept and reopened."""
    back = load_project(save_project(circuit, tmp_path / "imported.circuit.json"))
    assert back.model_dump() == circuit.model_dump()


def test_the_imported_circuit_validates_and_compiles(circuit):
    from core.designer.compiler import compile_circuit
    result = compile_circuit(circuit)
    assert not [i for i in result.issues if i.severity == "error"], \
        [(i.code, i.message) for i in result.issues]
    assert any(c.startswith("new circuit.") for c in result.commands)


# --- reading a path, with the files it names (step 13's entry point) ---------


def test_a_path_brings_its_companion_files_along():
    """The 13-bus is three files: the main one, the line codes it redirects to and
    the bus coordinates it names. A user picks ONE file in the dialog, so all three
    have to be read from the directory the file sits in."""
    result = import_dss_path(MAIN)
    circuit = Circuit.model_validate(result["circuit"])
    assert result["unsupported"] == []
    assert len([n for n in circuit.nodes if n.type == "busbar"]) == 16
    assert len(circuit.lineCodes) == 7
    assert any(n.position is not None for n in circuit.nodes), "the BusCoords CSV"
    assert not any("BusCoords" in w for w in result["warnings"])


def test_a_companion_that_is_absent_is_still_refused_by_name(tmp_path):
    lonely = tmp_path / "lonely.dss"
    lonely.write_text(MAIN.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ImportFailure) as exc:
        import_dss_path(lonely)
    assert "IEEELineCodes" in str(exc.value)


def test_a_path_that_cannot_be_read_says_so(tmp_path):
    with pytest.raises(ImportFailure) as exc:
        import_dss_path(tmp_path / "absent.dss")
    assert "cannot read" in str(exc.value)
    assert "absent.dss" in str(exc.value)


def test_a_reference_is_followed_more_than_one_file_deep(tmp_path):
    """A master that redirects to a second master that redirects to a third. If the
    second hop were not followed, the missing `codes.dss` would refuse the import
    instead of the line code being reported as unused."""
    (tmp_path / "codes.dss").write_text(
        "New LineCode.LC1 nphases=3 r1=1 x1=1 units=km\n", encoding="utf-8")
    (tmp_path / "inner.dss").write_text("Redirect codes.dss\n", encoding="utf-8")
    (tmp_path / "master.dss").write_text(
        "Clear\nNew Circuit.M basekV=4.16 pu=1 phases=3 bus1=B1.1.2.3\n"
        "~ R1=0.1 X1=0.5\nRedirect inner.dss\n"
        "New Load.L1 phases=3 bus1=B1.1.2.3 conn=wye model=1 kv=4.16 kw=100 kvar=0\n",
        encoding="utf-8")

    result = import_dss_path(tmp_path / "master.dss")
    assert Circuit.model_validate(result["circuit"]).name.lower() == "m"
    assert "lc1" in " ".join(result["warnings"]).lower()


def test_a_file_that_is_not_utf8_is_refused_rather_than_imported_wrong(tmp_path):
    path = tmp_path / "latin1.dss"
    path.write_bytes(b"Clear\n! a degree sign \xb0\nNew Circuit.L basekV=4.16\n")
    with pytest.raises(ImportFailure) as exc:
        import_dss_path(path)
    assert "UTF-8" in str(exc.value)


# --- a file OpenDSS rejects, in both engine error modes ---------------------
#
# Whether File > Open noticed that OpenDSS had stopped reading a file used to
# depend on the engine's global UseExceptions flag: ON in a fresh process, so
# the file was refused; OFF after the first compile in that process, so the
# file was half imported, nothing was said, and the error OpenDSS had reported
# sat in the engine for the NEXT Compile - of a drawing that never mentioned
# the file - to trip over. The flag must not decide what the owner sees.

def _rejecting_file(tmp_path: Path) -> Path:
    """A file OpenDSS stops reading at line 2: the parameter does not exist."""
    path = tmp_path / "reject.dss"
    path.write_text(
        "New Circuit.Reject basekV=12.47 phases=3 bus1=B1\n"
        "New Line.L1 bus1=B1 bus2=B2 notaprop=1\n",
        encoding="utf-8")
    return path


@pytest.mark.parametrize("exceptions", [False, True])
def test_a_file_opendss_rejects_is_refused_with_its_own_message(tmp_path, exceptions):
    """Refused with the engine's words whichever mode the engine happens to be in.

    Fail-without-fix: with `exceptions=False` (the state every earlier compile in
    the process leaves behind) the old code raised nothing, returned a partial
    model and left the error unread, so this test saw no exception at all.
    """
    path = _rejecting_file(tmp_path)
    saved = dss.Error.UseExceptions()
    try:
        dss.Error.UseExceptions(exceptions)
        with pytest.raises(ImportFailure) as exc:
            import_dss_path(str(path))
    finally:
        dss.Error.UseExceptions(saved)
    message = " ".join(str(exc.value).split())
    assert "OpenDSS could not compile the file" in message
    assert "notaprop" in message


def test_opening_a_good_file_leaves_nothing_for_the_next_compile_to_trip_over(tmp_path):
    """Open a file, then Compile - the owner's exact two actions - and the second
    one must not be blamed on an error from before the file was opened.

    The pending error below stands in for any earlier operation that failed
    without anybody reading `Error.Description()` (clear-on-read, so it stays).
    The importer must consume it before compiling, and must not leave one of its
    own behind: what the next `compile_script` reads has to be its own.
    """
    good = tmp_path / "good.dss"
    good.write_text(
        "New Circuit.Good basekV=12.47 phases=3 bus1=B1\n"
        "New Load.LD1 bus1=B1 phases=3 conn=wye kv=12.47 kw=100\n",
        encoding="utf-8")
    saved = dss.Error.UseExceptions()
    try:
        dss.Error.UseExceptions(False)
        dss.Text.Command("clear")
        dss.Text.Command("New Line.X notaprop=1 bus1=A bus2=B")   # fails, unread
        # Number() reports the code and resets the CODE, but does not consume the
        # description (measured), so the error is still pending for the import.
        assert dss.Error.Number() != 0, "the fixture left no error pending"

        result = import_dss_path(str(good))
        assert dss.Error.Description() == "", (
            "opening a file left an engine error behind for the next Compile to find")

        # The Compile that follows, fed exactly what the GUI's script panel would
        # hold for this drawing, must succeed.
        panel = "\n".join(compile_circuit(
            Circuit.model_validate(result["circuit"])).commands)
        compiled = CircuitSession().compile_script(panel)
        assert compiled.ok, compiled.errors
    finally:
        dss.Error.UseExceptions(saved)
