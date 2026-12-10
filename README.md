# PowerCopilot

A desktop one-line diagram editor for OpenDSS circuits, built with PySide6 (Qt 6).

> **Status: the editor is being rebuilt, step by step.** Steps 1-7 of the plan in
> [`docs/ROADMAP.md`](docs/ROADMAP.md) are done. The window opens with an empty gridded
> canvas that you can pan and zoom. You cannot yet place a symbol (step 8), wire one up
> (step 9), or solve (step 11). `docs/CHECKLIST.md` tracks what is verified and
> `docs/verify/` holds a plain-language guide per step.
>
> The previous read-only viewer still exists as `app/main_window.py` and is no longer
> launched; it is kept because the AI dock and the properties inspector are being
> updated separately.

## Quick Start

All commands from the repo root, in PowerShell.

```powershell
# One-time setup (Python 3.14 is tested)
DO THIS
--------------------------------
py -3.14 -m venv venv
venv\Scripts\activate

python -m pip install --upgrade pip
pip install -r requirements.txt
------------------------------------------------

# Run the editor (this is the window you want)
.\.venv\Scripts\python.exe main.py

# Run it with no console window (better for normal use)
.\.venv\Scripts\pythonw.exe main.py

# Headless self-check: writes the completeness table, no window
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss

# Run the tests (do not add -q; pytest.ini already sets it)
.\.venv\Scripts\python.exe -m pytest
```

### If the window does not appear

The most common cause is an inherited headless flag. If a previous command left
`QT_QPA_PLATFORM` set to `offscreen`, Qt renders the window to an invisible buffer:
the program runs, uses ~100 MB, writes no error, and shows nothing.

```powershell
Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue
.\.venv\Scripts\pythonw.exe main.py
```

Startup milestones are logged to `%LOCALAPPDATA%\GridOrch\PowerCopilot\startup.log`.
Check the `QApplication created (platform=...)` line: it must say `windows`, not
`offscreen`.

## Features

- **Interactive diagram**: Pan, zoom (mouse wheel), fit-to-window (F key)
- **Voltage coloring**: Buses color-coded by voltage level (green = nominal, red = low, orange = high)
- **Element selection**: Click any element to see properties in the inspector panel
- **Property descriptions**: The inspector's property table has a **Desc** column that explains, in one sentence, what each attribute means; the same attribute always shows the same description (see `core/property_docs.py`)
- **Layer visibility**: Toggle element classes (Line, Load, Transformer, etc.) on/off
- **Per-element visibility**: Checkbox tree for individual element toggles
- **Geographic layout**: Uses BusXY coordinates when available, falls back to auto-layout
- **Auto-layout**: Layered tree layout from source bus for circuits without coordinates
- **Grounding**: Imported grounded neutrals are shown with earth symbols; place Ground from the palette and wire it to a device neutral to ground it electrically
- **SVG export**: Save diagrams as SVG files
- **Screenshot**: Export current view as PNG
- **Loaded-data export**: File > Export Loaded Data... writes the currently loaded feeder to JSON for external or LLM analysis
- **Screen-pixel rendering**: Symbols and labels maintain fixed pixel size at any zoom level

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| F | Fit to window |
| Ctrl+O | Open .dss file |
| Ctrl+Q | Quit |

## Architecture

```
main.py              — Entry point, QApplication setup, --selfcheck mode
core/
  loader.py          — OpenDSS circuit loading via opendssdirect.py
  session.py         — Service layer: the single load/solve/voltage implementation
  results.py         — Solution result assembly and violation reporting
  export.py          — Loaded-data JSON export
  layout.py          — Coordinate resolution (BusXY → BFS tree fallback)
  models.py          — Data classes (CircuitData, BusInfo, ElementInfo) + voltage limits
  units.py           — Unit conversion constants
  registry.py        — Element class registry (28 classes including definitions)
  property_docs.py   — One-sentence descriptions for inspector property rows
app/
  ai_dock.py         — AI Assistant dock (Groq on by default; Ollama/Gemini optional)
  ai_settings.py     — Provider selection and API key store
  ai_snapshot.py     — Canvas snapshot writer (for AI context)
  ai_sync.py         — Readiness (compile/solve) before each AI turn
  colors.py          — Single light colour set (circuit + grid)
  diagram_view.py    — QGraphicsScene + QGraphicsView with screen-pixel symbols
  layers_dock.py     — Layer visibility control dock
  declutter.py       — Label overlap avoidance for the diagram
  element_tree.py    — Element browser tree dock with per-element checkboxes
  inspector.py       — Properties inspector dock
  search.py          — Element search dock
  ai_dock.py         — Local Ollama AI Assistant dock (model selector + chat)
  main_window.py     — QMainWindow with all docks + menu
mcp_server/
  server.py          — MCP server exposing the tools over stdio
  tools.py           — Tool implementations; thin wrappers over core/session.py
  envelope.py        — Uniform ok/error/hint response envelope
tools/
  ollama_utils.py    — System prompt, tool schemas, and Ollama routing (core/extended tiers)
  benchmark_ollama.py — Latency/reliability benchmark harness
  groq_utils.py      — Groq provider dispatch (full in-app surface)
  gemini_utils.py    — Gemini provider dispatch (schema reshaping)
  render_check.py    — Off-screen render + overlap checks
  combine_dss.py     — Merge a multi-file OpenDSS circuit into one .dss
circuits/
  13Bus/             — IEEE 13-bus feeder (.dss, BusXY, line codes)
tests/                — pytest suite; run all of it with `pytest` (see Testing)
```

## Testing

The suite is pytest-based and lives entirely in `tests/`. Run it as a whole:

```bash
pytest
```

GUI tests set `QT_QPA_PLATFORM=offscreen` themselves, so no display is needed and
the same command works headless.

Live tests that talk to a provider endpoint (Groq, Ollama, Gemini) are **opt-in**
and skipped by default:

```bash
set POWERCP_LIVE_OLLAMA=1
pytest tests/test_free_typed_prompts.py
```

The automated routing harness lives at `tools/ai_routing_check.py`: 15 canned circuit
prompts with an expected first tool/skill and a number-audit that flags any number in
the model's answer not grounded in a tool result.

## Building Standalone Executable

```bash
build_exe.bat
```

This creates `dist/PowerCopilot/PowerCopilot.exe` using the `COLLECT`-based PyInstaller spec. The folder includes the runtime, bundled circuit data, and a self-contained IEEE 13-bus sample.

To install per-user shortcuts without administrator access:

```powershell
.\tools\install.ps1
# Optional: add PowerCopilot to the .dss Open With list
.\tools\install.ps1 -RegisterDss
```

The installer copies the folder to `%LOCALAPPDATA%\Programs\PowerCopilot` and creates Desktop and Start Menu shortcuts.

## Dependencies

- Python 3.14+
- PySide6 6.11+
- opendssdirect.py 0.9.4+
- networkx (for auto-layout)
- PyInstaller (for building exe)

## Supported Element Types

Bus, Line, Transformer, Load, Capacitor, Generator, PVSystem, Storage, RegControl, Vsource, Isource, Reactor, Fuse, Recloser, Relay, Monitor, EnergyMeter. Definition classes (LineCode, LoadShape) are also extracted into `CircuitData.definitions`.

## Self-Check

The `--selfcheck` mode loads a circuit, builds the scene, and produces a completeness table comparing raw DSS declarations against OpenDSS element counts and scene-drawn items. The report is written to `selfcheck.log`. Exits non-zero on convergence failure or count mismatch.

## Exporting Data for Analysis

Load any `.dss` file, wait for it to finish loading, then choose **File > Export Loaded Data...**. The JSON is created from the application's loaded `CircuitData`, not by rereading the circuits folder. It includes buses, resolved coordinates, typed elements, raw properties, definitions, solution results, class counts, warnings, and property errors.

## AI Assistant

The app includes a local AI assistant dock (right-hand panel) backed by Groq by
default, with Ollama and Gemini as optional providers. Open the dock from
**View > Panels > AI Assistant**.

**Design:** every number the assistant returns comes from an engine result — the LLM
never computes a voltage or loss itself. Before each turn the session auto-compiles
and auto-solves, then writes an auto-context digest (~2.5 KB) that summarizes bus and
element counts, total load/losses, voltage extremes, violations, regulators,
capacitors, reactors, DER capacity, and overloaded elements. The assistant sees that
digest plus the circuit snapshot, never the raw OpenDSS state.

**Surface:** 13 in-app tools, 18 on the standalone MCP server, and 5 skills:

| | Count | Examples |
|---|---|---|
| Tools (Groq) | 13 in-app | `inspect_bus`, `inspect_element`, `find_buses`, `trace_network`, `run_fault_study`, `add_capacitor`, `set_regulator_tap`, … |
| Tools (Ollama) | 5 core | `inspect_bus`, `inspect_element`, `find_buses`, `trace_network`, `run_skill` |
| Tools (standalone MCP server) | 18 | the 13 in-app plus `load_circuit`, `solve_powerflow`, `get_all_bus_voltages`, `load_solve_getvoltages`, `mitigate_overvoltage` |
| Skills | 5 | `overvoltage_mitigation`, `voltage_violation_analysis`, `capacitor_placement_optimization`, `daily_voltage_study`, `der_hosting_capacity` |

Ollama gets only the "core" tier (5 essential tools) because of its single-round-call
limit; Groq gets the full in-app surface. Skills are never exposed as top-level tools —
they are reachable only through `run_skill`, which dispatches to the skill registry
(`core/skills/`). The system prompt is built dynamically via `build_system_prompt()`
(`tools/ollama_utils.py`), which injects the live skill catalog from
`get_registry().catalog_text()`. Total per-turn context is ~12.6 KiB (schemas
8.1 KiB + catalog 1.4 KiB + prompt 2.8 KiB + context 0.3 KiB), well under the 64 KiB
budget.

A `SkillReport` is returned for each skill run, with before/after voltage deltas,
applied/reverted state, and a recommendation for the next skill.

## Troubleshooting

Startup milestones and crash details are written outside the application folder:

- `%LOCALAPPDATA%\GridOrch\PowerCopilot\startup.log` — one line per startup milestone (frozen flag, Qt platform plugin, window shown)
- `%LOCALAPPDATA%\GridOrch\PowerCopilot\crash.log` — Python tracebacks plus Qt fatal-error dumps

The executable is built without a console window, so a failure during module import would otherwise be silent. Check `startup.log` first when the app does not open.

## License

See AGENTS.md for project configuration.
