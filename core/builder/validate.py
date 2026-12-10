"""core/builder/validate.py — the one and only validator for the one-line diagram.

``validate(project)`` is a PURE function: no I/O, no clock, no randomness, no OpenDSS. It only
looks at the model and reports what is wrong with it as a list of ``Issue`` objects. It NEVER
raises: a bus an element cannot resolve, a string where a number belongs, even a whole
:class:`AttributeError` while walking a malformed project, all come back as Issues. That is the
difference from ``emit.py``, which refuses to guess a bus and raises ``ValueError`` for the very
same case: here the unknown bus is an Issue, so the caller can list every problem at once.

Every rule, every message template, every ordering rule and every expected Issue list is
pre-registered in ``docs/CHECKLIST.md`` (step 2). The rules as implemented here:

===== ===================== =================================================
Rule  Severity             Code
===== ===================== =================================================
1     error                NO_SOURCE
2     error                UNKNOWN_BUS
3     error                ISLAND
4     error                DUPLICATE_BUS
5     error                DUPLICATE_ELEMENT
6     error                BASE_KV_MISMATCH
7     error                INVALID_VALUE
8     error                PHASE_MISMATCH
9     warning              LOAD_KV_MISMATCH
10    warning              NO_LOADS
11    error                SELF_LOOP
===== ===================== =================================================

Rule 11 is the one rule beyond the original list (a line from a bus back to itself is always a
drawing mistake). Determinism is a hard requirement: the rules run in numeric order and each one
walks the model in insertion order, so the same project always yields the same list.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.builder.model import CircuitProject

#: The two severity strings used in every Issue.
SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"

#: Rule 7: the line fields that must be a positive number, in check order.
LINE_VALUE_FIELDS = ("length", "r1", "x1")
#: Rule 7: the load fields that must be a positive number, in check order.
LOAD_VALUE_FIELDS = ("kw", "kv")


@dataclass(frozen=True)
class Issue:
    """One thing that is wrong with a project.

    ``severity`` is ``error`` or ``warning``; ``code`` is the rule's short name; ``message`` is
    the full sentence to show a person; ``subject`` is the thing the sentence is about (bus or
    element name, or the project name for project-level rules).
    """

    severity: str
    code: str
    message: str
    subject: str


def has_errors(issues: list[Issue]) -> bool:
    """True iff any issue is an error (a warnings-only list is not a failure)."""
    return any(issue.severity == SEVERITY_ERROR for issue in issues)


def _fmt(value) -> str:
    """Deterministic text for a number in a message, like the emitter's formatter.

    ``None`` and anything non-numeric print via ``repr`` (``None``, ``'abc'``) so a malformed
    value never breaks the message and never raises.
    """
    if value is None or isinstance(value, bool):
        return repr(value)
    try:
        return f"{float(value):.10g}"
    except (TypeError, ValueError):
        return repr(value)


def _is_invalid(value) -> bool:
    """Rule 7's predicate: missing, non-numeric, zero or negative."""
    if value is None or not isinstance(value, (int, float)):
        return True
    return value <= 0


def _unknown_bus_issue(owner: str, subject: str, bus_name) -> Issue:
    """Rule 2's Issue, worded exactly like the emitter's ValueError for the same case."""
    return Issue(SEVERITY_ERROR, "UNKNOWN_BUS",
                 f"{owner} names unknown bus {bus_name!r}; add it with add_bus() first", subject)


def _check_element_phases(phases, bus, owner: str, subject: str, issues: list[Issue]) -> None:
    """Rule 8b: an element's phase count must equal the nodes its bus exposes."""
    nodes = bus.node_numbers()
    if phases != len(nodes):
        issues.append(Issue(SEVERITY_ERROR, "PHASE_MISMATCH",
                            f"{owner} has phases={phases} but bus {bus.name!r} "
                            f"exposes nodes {nodes}", subject))


def _check_value(element, field: str, subject: str, issues: list[Issue]) -> None:
    """Rule 7 for one field of one element."""
    value = getattr(element, field)
    if _is_invalid(value):
        issues.append(Issue(SEVERITY_ERROR, "INVALID_VALUE",
                            f"{subject} {field} must be a positive number (got {_fmt(value)})",
                            subject))


def _rule1_no_source(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 1: OpenDSS's ``New Circuit.`` is the source; without it there is no circuit."""
    if project.source is None:
        issues.append(Issue(SEVERITY_ERROR, "NO_SOURCE",
                            f"project {project.name!r} has no source", project.name))


def _rule2_unknown_bus(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 2: an element naming a bus that does not exist is an unconnected terminal.

    The lookup is case-sensitive exact, the same one ``emit.py`` uses, so every bus the emitter
    refuses to invent is reported here. Order: source, then lines, then loads.
    """
    source = project.source
    if source is not None and project.bus_by_name(source.bus) is None:
        issues.append(_unknown_bus_issue("the source", "Source", source.bus))
    for line in project.lines:
        owner = f"Line {line.name!r}"
        for bus_name in (line.bus1, line.bus2):
            if project.bus_by_name(bus_name) is None:
                issues.append(_unknown_bus_issue(owner, owner, bus_name))
    for load in project.loads:
        owner = f"Load {load.name!r}"
        if project.bus_by_name(load.bus) is None:
            issues.append(_unknown_bus_issue(owner, owner, load.bus))


def _rule3_islands(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 3: every bus must be reachable from the source through lines.

    Skipped entirely if there is no source (rule 1) or the source's own bus is unknown (rule 2):
    reachability is undefined then, and the missing source is already reported. Lines with an
    unresolvable end contribute no edge.
    """
    source = project.source
    if source is None or project.bus_by_name(source.bus) is None:
        return
    reachable = {source.bus}
    queue = [source.bus]
    while queue:
        current = queue.pop()
        for line in project.lines:
            if (project.bus_by_name(line.bus1) is None
                    or project.bus_by_name(line.bus2) is None):
                continue
            if line.bus1 == current and line.bus2 not in reachable:
                reachable.add(line.bus2)
                queue.append(line.bus2)
            elif line.bus2 == current and line.bus1 not in reachable:
                reachable.add(line.bus1)
                queue.append(line.bus1)
    for bus in project.buses:
        if bus.name not in reachable:
            issues.append(Issue(SEVERITY_ERROR, "ISLAND",
                                f"bus {bus.name!r} is not reachable from the source",
                                f"Bus {bus.name!r}"))


def _rule4_duplicate_bus_names(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 4: OpenDSS matches bus names case-insensitively, so we do too."""
    seen: set[str] = set()
    for bus in project.buses:
        key = bus.name.casefold()
        if key in seen:
            issues.append(Issue(SEVERITY_ERROR, "DUPLICATE_BUS",
                                f"duplicate bus name {bus.name!r}; OpenDSS matches bus "
                                f"names case-insensitively", f"Bus {bus.name!r}"))
        seen.add(key)


def _rule5_duplicate_element_names(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 5: duplicate element name within one class (lines, then loads)."""
    for kind, elements in (("line", project.lines), ("load", project.loads)):
        seen: set[str] = set()
        for element in elements:
            key = element.name.casefold()
            if key in seen:
                subject = f"{kind.capitalize()} {element.name!r}"
                issues.append(Issue(SEVERITY_ERROR, "DUPLICATE_ELEMENT",
                                    f"duplicate {kind} name {element.name!r}; OpenDSS "
                                    f"matches element names case-insensitively", subject))
            seen.add(key)


def _rule6_line_base_kv(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 6: a line may only join buses at the same base kV; otherwise a Transformer is needed."""
    for line in project.lines:
        bus1 = project.bus_by_name(line.bus1)
        bus2 = project.bus_by_name(line.bus2)
        if bus1 is None or bus2 is None:
            continue
        if bus1.base_kv != bus2.base_kv:
            issues.append(Issue(SEVERITY_ERROR, "BASE_KV_MISMATCH",
                                f"Line {line.name!r} connects buses at different base kV "
                                f"({_fmt(bus1.base_kv)} vs {_fmt(bus2.base_kv)}); use a "
                                f"Transformer, which is not available yet",
                                f"Line {line.name!r}"))


def _rule7_required_values(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 7: line length/r1/x1 and load kw/kv must be positive numbers; lines before loads."""
    for line in project.lines:
        for field in LINE_VALUE_FIELDS:
            _check_value(line, field, f"Line {line.name!r}", issues)
    for load in project.loads:
        for field in LOAD_VALUE_FIELDS:
            _check_value(load, field, f"Load {load.name!r}", issues)


def _rule8_phases(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 8: bus node lists vs bus phases (8a), then element phases vs exposed nodes (8b)."""
    for bus in project.buses:
        if not bus.nodes:
            continue
        allowed = set(range(1, bus.phases + 1))
        if any(node not in allowed for node in bus.nodes):
            issues.append(Issue(SEVERITY_ERROR, "PHASE_MISMATCH",
                                f"bus {bus.name!r} node list {bus.nodes} does not fit "
                                f"its {bus.phases} phases", f"Bus {bus.name!r}"))
    source = project.source
    if source is not None:
        bus = project.bus_by_name(source.bus)
        if bus is not None:
            _check_element_phases(source.phases, bus, "the source", "Source", issues)
    for line in project.lines:
        owner = f"Line {line.name!r}"
        for bus_name in (line.bus1, line.bus2):
            bus = project.bus_by_name(bus_name)
            if bus is not None:
                _check_element_phases(line.phases, bus, owner, owner, issues)
    for load in project.loads:
        owner = f"Load {load.name!r}"
        bus = project.bus_by_name(load.bus)
        if bus is not None:
            _check_element_phases(load.phases, bus, owner, owner, issues)


def _rule9_load_kv(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 9 (warning): a load declared at a different kV than its bus base kV."""
    for load in project.loads:
        bus = project.bus_by_name(load.bus)
        if bus is None:
            continue
        if load.kv != bus.base_kv:
            issues.append(Issue(SEVERITY_WARNING, "LOAD_KV_MISMATCH",
                                f"Load {load.name!r} kv={_fmt(load.kv)} does not match bus "
                                f"{bus.name!r} base kV {_fmt(bus.base_kv)}", f"Load {load.name!r}"))


def _rule10_no_loads(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 10 (warning): a circuit with no loads usually means a half-finished drawing."""
    if not project.loads:
        issues.append(Issue(SEVERITY_WARNING, "NO_LOADS",
                            f"project {project.name!r} has no loads", project.name))


def _rule11_self_loops(project: CircuitProject, issues: list[Issue]) -> None:
    """Rule 11: a line drawn from a bus back to that same bus is always a drawing mistake."""
    for line in project.lines:
        if line.bus1 == line.bus2:
            issues.append(Issue(SEVERITY_ERROR, "SELF_LOOP",
                                f"Line {line.name!r} connects bus {line.bus1!r} to itself; "
                                f"a line needs two different buses", f"Line {line.name!r}"))


def validate(project) -> list[Issue]:
    """Validate a project and return its Issues, in the pre-registered order.

    Pure and deterministic: the same project always yields the same list. Never raises — a
    non-project argument, or a project too malformed to walk, is reported as a ``BAD_PROJECT``
    issue (plus whatever was already collected).
    """
    if not isinstance(project, CircuitProject):
        type_name = type(project).__name__
        return [Issue(SEVERITY_ERROR, "BAD_PROJECT",
                      f"validate() needs a CircuitProject, got {type_name}", type_name)]
    issues: list[Issue] = []
    try:
        _rule1_no_source(project, issues)
        _rule2_unknown_bus(project, issues)
        _rule3_islands(project, issues)
        _rule4_duplicate_bus_names(project, issues)
        _rule5_duplicate_element_names(project, issues)
        _rule6_line_base_kv(project, issues)
        _rule7_required_values(project, issues)
        _rule8_phases(project, issues)
        _rule9_load_kv(project, issues)
        _rule10_no_loads(project, issues)
        _rule11_self_loops(project, issues)
    except Exception as exc:  # never raise: a malformed project is an Issue, not a crash
        issues.append(Issue(SEVERITY_ERROR, "BAD_PROJECT",
                            f"could not read the project: {type(exc).__name__}: {exc}",
                            "project"))
    return issues
