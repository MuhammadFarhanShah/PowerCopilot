# Ported-and-extended: core/designer/project.py is NEW in this tree, not a port.
"""Project files: a drawn circuit, saved and reloaded as JSON.

A project file is an envelope, not a bare circuit:

    {"schemaVersion": 1, "circuit": { ...the Circuit model... }}

**Two version numbers, deliberately.** ``SCHEMA_VERSION`` below is the version of
*this file format* — what this module writes and what it will read. ``Circuit.version``
is a different thing: it is the version of the circuit document wire format that
the designer and its frontend exchange, it rides along inside the model, and this
module preserves it verbatim without ever interpreting it. Conflating the two
would mean that a future bump of the inner format silently claimed to bump the
outer one.

The envelope exists so that "a file I cannot read" is always distinguishable from
"a circuit that is empty". ``load_project`` refuses anything whose
``schemaVersion`` it does not recognise, naming both numbers, rather than guessing.
There are no migrations yet because there is no version 0 to migrate from; when
SCHEMA_VERSION becomes 2, this is where they go.

Qt-free and engine-free: nothing here imports PySide6 or opendssdirect. Exporting
``.dss`` text is ``compiler.export_dss``, which is already public and is not
wrapped here — a second export path would be a second source of truth.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.designer.model import Circuit

#: Version of THIS file format. Bump it only when the envelope or the meaning of a
#: field changes; a pure addition that older readers tolerate does not need a bump.
SCHEMA_VERSION = 1

#: Suffix for project files, so a drawing is never mistaken for a circuit script.
PROJECT_SUFFIX = ".circuit.json"


class ProjectError(Exception):
    """A project file could not be used. Always says why, never half-loads."""


class ProjectVersionError(ProjectError):
    """The file's schemaVersion is not one this module can read."""


class ProjectFormatError(ProjectError):
    """The file is not a project file at all, or is not readable JSON."""


def project_to_dict(circuit: Circuit) -> dict[str, Any]:
    """The exact dict `save_project` writes. Pure; no filesystem involved."""
    return {
        "schemaVersion": SCHEMA_VERSION,
        "circuit": circuit.model_dump(mode="json"),
    }


def project_from_dict(data: Any) -> Circuit:
    """Rebuild a Circuit from `project_to_dict` output, or say why it cannot.

    Every failure path raises rather than returning a partial circuit: a project
    that loads with half its elements missing is worse than one that refuses to
    open, because the drawing on screen then disagrees with the file on disk and
    the next save bakes the difference in.
    """
    if not isinstance(data, dict):
        raise ProjectFormatError(
            f"not a project file: expected a JSON object, got {type(data).__name__}")
    if "schemaVersion" not in data:
        raise ProjectFormatError(
            "not a project file: it has no 'schemaVersion'. A bare circuit document "
            "(the wire format this program's own model uses) is a different thing and "
            "cannot be opened as a project.")
    found = data["schemaVersion"]
    if not isinstance(found, int) or isinstance(found, bool):
        raise ProjectVersionError(
            f"project file has a non-integer schemaVersion {found!r}")
    if found != SCHEMA_VERSION:
        # Newer files may contain fields this build would silently drop; older ones
        # may rely on meanings that have changed. Neither is safe to guess at.
        direction = ("newer than" if found > SCHEMA_VERSION else "older than")
        raise ProjectVersionError(
            f"project file schemaVersion is {found}, which is {direction} this program's "
            f"{SCHEMA_VERSION}. Open it with a matching build, or re-save it from one.")
    if "circuit" not in data:
        raise ProjectFormatError("project file has no 'circuit' section")
    try:
        return Circuit.model_validate(data["circuit"])
    except Exception as exc:  # pydantic's own error, verbatim
        raise ProjectFormatError(f"project file's circuit section is not valid: {exc}") from exc


def save_project(circuit: Circuit, path: str | Path) -> Path:
    """Write the circuit as a project file and return the path written.

    The parent directory is created, and the text is written with LF endings on
    every platform so the committed file does not depend on who generated it --
    the same reason tools/emit_demo.py does this.
    """
    target = Path(path)
    if target.suffix.lower() != ".json":
        target = target.with_name(target.name + PROJECT_SUFFIX)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(project_to_dict(circuit), indent=2, ensure_ascii=False) + "\n"
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def load_project(path: str | Path) -> Circuit:
    """Read a project file written by `save_project`.

    Raises `ProjectVersionError` or `ProjectFormatError` — never returns a circuit
    that is quietly missing something.
    """
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProjectFormatError(f"cannot read project file {source}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        # The bare file name, not the whole path: this string is what a message box
        # will show, and a 90-character temp path in front of the sentence helps nobody.
        raise ProjectFormatError(
            f"project file {source.name} is not valid JSON: {exc}") from exc
    try:
        return project_from_dict(data)
    except ProjectError as exc:
        raise type(exc)(f"{source.name}: {exc}") from exc
