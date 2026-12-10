"""ROADMAP step 3 - project files: save, load, and export.

The pre-registered outcomes are in docs/ROADMAP.md step 3. The one that matters
most is losslessness: a project that loads with an element quietly missing is
worse than one that refuses to open, because the drawing on screen then disagrees
with the file on disk and the next save bakes the difference in.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.designer.compiler import export_dss
from core.designer.model import Circuit
from core.designer.project import (
    PROJECT_SUFFIX,
    SCHEMA_VERSION,
    ProjectFormatError,
    ProjectVersionError,
    load_project,
    project_from_dict,
    project_to_dict,
    save_project,
)

FIXTURE = Path(__file__).parent / "designer" / "fixtures" / "full-circuit.oneline.json"


@pytest.fixture
def circuit() -> Circuit:
    """The ported full-schema fixture: every node type, both edge types, handles,
    waypoints, a busNames entry, all four libraries and comments.

    A round trip proved on a two-bus circuit proves very little; this one holds
    something of every kind the model can carry.
    """
    return Circuit.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


# --- the envelope -----------------------------------------------------------

def test_the_envelope_carries_its_own_version(circuit):
    data = project_to_dict(circuit)
    assert data["schemaVersion"] == SCHEMA_VERSION
    assert set(data) == {"schemaVersion", "circuit"}


def test_the_circuits_own_version_is_carried_and_never_interpreted(circuit):
    """Two version numbers, deliberately. `SCHEMA_VERSION` is the project FILE's;
    `Circuit.version` is the document wire format, which rides along untouched."""
    assert circuit.version == 1
    assert project_to_dict(circuit)["circuit"]["version"] == 1
    other = circuit.model_copy(update={"version": 99})
    assert project_to_dict(other)["circuit"]["version"] == 99
    assert project_to_dict(other)["schemaVersion"] == SCHEMA_VERSION


# --- lossless round trip ----------------------------------------------------

def test_save_then_load_is_lossless(circuit, tmp_path):
    path = save_project(circuit, tmp_path / "p.circuit.json")
    back = load_project(path)
    assert back.model_dump() == circuit.model_dump()


def test_saving_twice_gives_identical_bytes(circuit, tmp_path):
    """Otherwise every save is a spurious diff and nothing can be reviewed."""
    first = save_project(circuit, tmp_path / "a.json").read_bytes()
    second = save_project(circuit, tmp_path / "b.json").read_bytes()
    assert first == second


def test_the_saved_file_is_lf_regardless_of_platform(circuit, tmp_path):
    """The same reason tools/emit_demo.py forces it: a committed project file must
    not depend on who generated it."""
    path = save_project(circuit, tmp_path / "p.json")
    assert b"\r\n" not in path.read_bytes()
    assert path.read_bytes().endswith(b"\n")


def test_every_part_of_the_model_survives(circuit, tmp_path):
    """Not just "it round-tripped" - the specific things that would silently drop."""
    back = load_project(save_project(circuit, tmp_path / "p.json"))
    assert len(back.nodes) == len(circuit.nodes) > 0
    assert len(back.edges) == len(circuit.edges) > 0
    assert back.busNames == circuit.busNames
    assert back.lineCodes == circuit.lineCodes
    assert back.loadShapes == circuit.loadShapes
    assert back.tccCurves == circuit.tccCurves
    assert back.passthrough == circuit.passthrough
    code = next(iter(back.lineCodes.values()))
    assert code.rmatrix == next(iter(circuit.lineCodes.values())).rmatrix


def test_a_node_position_and_edge_waypoints_survive(circuit, tmp_path):
    """Drawing coordinates are the part a pure-model test is most likely to drop,
    and the part a user notices first."""
    back = load_project(save_project(circuit, tmp_path / "p.json"))
    assert [n.position for n in back.nodes] == [n.position for n in circuit.nodes]
    assert [e.waypoints for e in back.edges] == [e.waypoints for e in circuit.edges]


# --- export is unchanged by a round trip ------------------------------------

def test_export_is_byte_identical_before_and_after_a_save(circuit, tmp_path):
    """The point of the exercise: saving the project must not perturb what it
    compiles to. One saved-and-reloaded project is one program, not two."""
    before, issues_before = export_dss(circuit)
    after, issues_after = export_dss(load_project(save_project(circuit, tmp_path / "p.json")))
    assert before == after
    assert [i.code for i in issues_before] == [i.code for i in issues_after]


def test_export_after_a_save_still_compiles(circuit, tmp_path):
    text, issues = export_dss(load_project(save_project(circuit, tmp_path / "p.json")))
    assert not [i for i in issues if i.severity == "error"]
    assert "new circuit." in text and "set mode=snapshot" in text


# --- refusing bad files ----------------------------------------------------

def test_a_newer_schema_version_is_refused_by_name():
    with pytest.raises(ProjectVersionError) as exc:
        project_from_dict({"schemaVersion": SCHEMA_VERSION + 1, "circuit": {}})
    message = str(exc.value)
    assert str(SCHEMA_VERSION + 1) in message and str(SCHEMA_VERSION) in message
    assert "newer" in message


def test_an_older_schema_version_is_refused_by_name():
    with pytest.raises(ProjectVersionError) as exc:
        project_from_dict({"schemaVersion": SCHEMA_VERSION - 1, "circuit": {}})
    assert "older" in str(exc.value)


def test_a_bare_circuit_document_is_refused_with_a_reason():
    """The designer's own wire format is a real file that is NOT a project file,
    and saying so beats importing it and losing the distinction."""
    bare = json.loads(FIXTURE.read_text(encoding="utf-8"))
    with pytest.raises(ProjectFormatError) as exc:
        project_from_dict(bare)
    assert "schemaVersion" in str(exc.value)


def test_a_truncated_or_wrong_shape_file_is_refused():
    with pytest.raises(ProjectFormatError):
        project_from_dict({"schemaVersion": SCHEMA_VERSION})          # no circuit
    with pytest.raises(ProjectFormatError):
        project_from_dict("not an object")
    with pytest.raises(ProjectVersionError):
        project_from_dict({"schemaVersion": "one", "circuit": {}})      # not an integer


def test_an_invalid_circuit_section_is_refused_not_half_loaded():
    with pytest.raises(ProjectFormatError) as exc:
        project_from_dict({"schemaVersion": SCHEMA_VERSION,
                           "circuit": {"nodes": [{"id": "a"}]}})      # no `type`
    assert "circuit" in str(exc.value)


def test_invalid_json_names_the_file(tmp_path):
    bad = tmp_path / "broken.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ProjectFormatError) as exc:
        load_project(bad)
    assert "broken.json" in str(exc.value)


def test_a_missing_file_says_so_rather_than_raising_oserror(tmp_path):
    with pytest.raises(ProjectFormatError) as exc:
        load_project(tmp_path / "absent.json")
    assert "cannot read" in str(exc.value)


def test_a_boolean_is_not_mistaken_for_a_version():
    """`True == 1` in Python, so a bool must not slip through as schemaVersion 1."""
    with pytest.raises(ProjectVersionError):
        project_from_dict({"schemaVersion": True, "circuit": {}})


# --- filenames --------------------------------------------------------------

def test_the_suffix_is_added_when_it_is_missing(circuit, tmp_path):
    path = save_project(circuit, tmp_path / "myfeeder")
    assert path.name == "myfeeder" + PROJECT_SUFFIX
    assert load_project(path).name == circuit.name


def test_a_json_suffix_is_left_alone(circuit, tmp_path):
    assert save_project(circuit, tmp_path / "keep.json").name == "keep.json"


def test_the_parent_directory_is_created(circuit, tmp_path):
    path = save_project(circuit, tmp_path / "deep" / "down" / "p.json")
    assert path.exists()
