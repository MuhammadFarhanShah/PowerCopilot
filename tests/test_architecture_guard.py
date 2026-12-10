"""Architecture guard: AST-based checks for import / literal / print() hygiene.

Uses the Python ast module (not regex).  All checks are per-file so failures
name the exact offending file.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

MCP_SERVER_DIR = PROJECT_ROOT / "mcp_server"
CORE_DIR = PROJECT_ROOT / "core"
APP_DIR = PROJECT_ROOT / "app"

# Forbidden numeric literals in specific scopes
_FORBIDDEN_LITERALS_MCP = {0.95, 1.05, 0.98, 1.02}
_FORBIDDEN_LITERALS_SESSION = {0.95, 1.05}

# Forbidden import module names (top-level package name only)
_FORBIDDEN_MCP_IMPORTS = {"opendssdirect", "dss", "PySide6"}
_FORBIDDEN_CORE_IMPORTS = {"PySide6"}


def _py_files(directory: Path) -> list[Path]:
    return sorted(directory.glob("*.py"))


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _import_names(tree: ast.Module) -> set[str]:
    """Collect top-level imported package names."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[0])
    return names


def _has_print_calls(tree: ast.Module) -> list[int]:
    """Return line numbers of print() call sites."""
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "print":
                lines.append(node.lineno)
    return lines


def _forbidden_float_literals(tree: ast.Module, forbidden: set[float]) -> list[tuple[int, float]]:
    """Return (lineno, value) for any Constant float literal in forbidden set."""
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            if node.value in forbidden:
                hits.append((node.lineno, node.value))
    return hits


# ---------------------------------------------------------------------------
# mcp_server/*.py checks
# ---------------------------------------------------------------------------

def test_mcp_server_no_forbidden_imports():
    """mcp_server/*.py must not import opendssdirect, dss, or PySide6."""
    failures = []
    for path in _py_files(MCP_SERVER_DIR):
        tree = _parse(path)
        bad = _import_names(tree) & _FORBIDDEN_MCP_IMPORTS
        if bad:
            failures.append(f"{path.name}: forbidden imports {bad}")
    assert not failures, "\n".join(failures)


def test_mcp_server_no_print():
    """mcp_server/*.py must not call print() (stdout belongs to MCP protocol)."""
    failures = []
    for path in _py_files(MCP_SERVER_DIR):
        tree = _parse(path)
        lines = _has_print_calls(tree)
        if lines:
            failures.append(f"{path.name}: print() on lines {lines}")
    assert not failures, "\n".join(failures)


def test_mcp_server_no_hardcoded_voltage_literals():
    """mcp_server/*.py must not contain numeric literals 0.95, 1.05, 0.98, 1.02."""
    failures = []
    for path in _py_files(MCP_SERVER_DIR):
        tree = _parse(path)
        hits = _forbidden_float_literals(tree, _FORBIDDEN_LITERALS_MCP)
        if hits:
            failures.append(f"{path.name}: forbidden literals {hits}")
    assert not failures, "\n".join(failures)


# ---------------------------------------------------------------------------
# core/session.py checks
# ---------------------------------------------------------------------------

def test_session_no_hardcoded_voltage_literals():
    """core/session.py must not contain numeric literals 0.95 or 1.05."""
    path = CORE_DIR / "session.py"
    tree = _parse(path)
    hits = _forbidden_float_literals(tree, _FORBIDDEN_LITERALS_SESSION)
    assert not hits, f"session.py: forbidden literals {hits}"


# ---------------------------------------------------------------------------
# core/*.py checks
# ---------------------------------------------------------------------------

def test_core_no_PySide6_imports():
    """core/*.py must not import PySide6."""
    failures = []
    for path in _py_files(CORE_DIR):
        tree = _parse(path)
        bad = _import_names(tree) & _FORBIDDEN_CORE_IMPORTS
        if bad:
            failures.append(f"{path.name}: forbidden imports {bad}")
    assert not failures, "\n".join(failures)


def test_core_no_print():
    """core/*.py must not call print()."""
    failures = []
    for path in _py_files(CORE_DIR):
        tree = _parse(path)
        lines = _has_print_calls(tree)
        if lines:
            failures.append(f"{path.name}: print() on lines {lines}")
    assert not failures, "\n".join(failures)


# ---------------------------------------------------------------------------
# app/main_window.py: CircuitSolver.run calls session.solve()
# ---------------------------------------------------------------------------

def test_circuit_solver_run_calls_session_solve():
    """app/main_window.py: CircuitSolver.run() must call session.solve().

    This proves the GUI Solve button and the MCP solve_powerflow tool use the
    same function (session.solve) rather than two separate implementations.
    """
    path = APP_DIR / "main_window.py"
    tree = _parse(path)

    # Find class CircuitSolver
    circuit_solver_class = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "CircuitSolver":
            circuit_solver_class = node
            break
    assert circuit_solver_class is not None, "CircuitSolver class not found in main_window.py"

    # Find method run() inside CircuitSolver
    run_method = None
    for node in ast.walk(circuit_solver_class):
        if isinstance(node, ast.FunctionDef) and node.name == "run":
            run_method = node
            break
    assert run_method is not None, "CircuitSolver.run() method not found"

    # Check that run() contains a call to <something>.solve()
    solve_calls = []
    for node in ast.walk(run_method):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "solve":
                solve_calls.append(node.lineno)

    assert solve_calls, (
        "CircuitSolver.run() does not call session.solve(); "
        "GUI and MCP solve paths are diverging"
    )


def test_no_method_is_defined_twice_in_a_class():
    """An AST check over every class in app/, not one method on one class.

    A method defined twice inside a class body is silently discarded by Python - the
    LAST one wins and the first is dead code - so the file reads one way and runs
    another. It has happened here three times: `EditorView.mouseMoveEvent` (three
    symptoms, no dots, no hover card, a wire preview at the wrong place),
    `CircuitScene.connectivity_result` (the dead copy was the one that swallowed
    errors) and `SymbolItem.paint` (harmless, both `raise NotImplementedError`, and
    found by this test the first time it ran).
    """
    failures = []
    for path in _py_files(APP_DIR):
        tree = _parse(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            names = [child.name for child in node.body
                     if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))]
            duplicated = sorted({name for name in names if names.count(name) > 1})
            if duplicated:
                failures.append(f"{path.name}: {node.name} defines {duplicated} twice")
    assert not failures, "\n".join(failures)


# ---------------------------------------------------------------------------
# mcp_server/ must not import opendssdirect (separate check, aware of app/)
# ---------------------------------------------------------------------------

def test_app_opendssdirect_usage_reported():
    """Report whether app/ imports opendssdirect (informational, not a failure).

    Per spec: if app/ imports opendssdirect, report it rather than fail; the
    mcp_server/ check is strictly enforced either way.
    """
    app_imports_dss = []
    for path in _py_files(APP_DIR):
        tree = _parse(path)
        if "opendssdirect" in _import_names(tree):
            app_imports_dss.append(path.name)
    # This is informational — we don't fail the test, we just record it.
    # The actual enforcement is in test_mcp_server_no_forbidden_imports.
    if app_imports_dss:
        import warnings
        warnings.warn(
            f"app/ files import opendssdirect: {app_imports_dss}. "
            "This is expected for the GUI layer but noted for the audit trail.",
            stacklevel=1,
        )
    # mcp_server/ must never import opendssdirect regardless of app/ state
    for path in _py_files(MCP_SERVER_DIR):
        tree = _parse(path)
        assert "opendssdirect" not in _import_names(tree), (
            f"mcp_server/{path.name} imports opendssdirect"
        )


# ---------------------------------------------------------------------------
# Schema dump: python -m mcp_server --dump-schemas
# ---------------------------------------------------------------------------

def test_dump_schemas_produces_expected_tools(tmp_path, monkeypatch):
    """--dump-schemas writes docs/mcp_schemas.json with both tool profiles.

    S09 split the surface into profiles: in_app (the AI dock: read and
    mitigation tools only) and standalone (the stdio MCP server: also the
    load/solve tools external clients need).
    """
    import subprocess
    import json

    # Run the dump in a subprocess so it doesn't pollute this process's state
    result = subprocess.run(
        [sys.executable, "-m", "mcp_server", "--dump-schemas"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, (
        f"--dump-schemas exited with {result.returncode}.\n"
        f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
    )

    schema_path = PROJECT_ROOT / "docs" / "mcp_schemas.json"
    assert schema_path.is_file(), "docs/mcp_schemas.json was not created"

    profiles = json.loads(schema_path.read_text(encoding="utf-8"))
    assert set(profiles) == {"in_app", "standalone"}, (
        f"mcp_schemas.json must hold both tool profiles: {sorted(profiles)}"
    )

    def _names(profile: str) -> list[str]:
        return sorted(s["name"] for s in profiles[profile])

    def _check_entries(profile: str) -> None:
        for schema in profiles[profile]:
            assert "name" in schema
            assert "description" in schema
            assert "inputSchema" in schema

    _check_entries("in_app")
    _check_entries("standalone")

    in_app_names = _names("in_app")
    assert in_app_names == sorted([
        "add_capacitor", "add_der", "add_reactor", "find_buses", "find_elements",
        "inspect_bus", "inspect_element", "query_qsts_result",
        "remove_shunt", "run_fault_study", "run_skill", "set_regulator_tap", "trace_network",
    ]), f"Unexpected in_app tools: {in_app_names}"
    # The whole point of S09: the dock never sees a load or solve tool.
    assert not {"load_circuit", "solve_powerflow",
                "get_all_bus_voltages", "load_solve_getvoltages"} & set(in_app_names)

    standalone_names = _names("standalone")
    assert standalone_names == sorted([
        "add_capacitor", "add_der", "add_reactor", "find_buses", "find_elements",
        "get_all_bus_voltages", "inspect_bus", "inspect_element", "query_qsts_result",
        "load_circuit", "load_solve_getvoltages", "mitigate_overvoltage",
        "remove_shunt", "run_fault_study", "run_skill", "set_regulator_tap", "solve_powerflow",
        "trace_network",
    ]), f"Unexpected standalone tools: {standalone_names}"
    # External MCP clients have no GUI, so they keep the load/solve tools.
    assert {"load_circuit", "solve_powerflow",
            "get_all_bus_voltages", "load_solve_getvoltages"} <= set(standalone_names)
