# ROADMAP step 3 — project files: save, load, export: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before this guide was committed, and the outputs quoted below
are exactly what it produced.

**What this step changed, in one sentence:** a drawn circuit can now be written to a file and read
back with nothing lost, and the file you get back produces exactly the same OpenDSS script.

> **Do not add `-q` to any pytest command below.** `pytest.ini` already sets `-q`, and a second one
> makes pytest `-qq`, which prints dots and **no summary line at all**.

---

## Check A — a circuit survives being written and read back

**Goal:** prove nothing is lost. The circuit used here is the full-schema sample — every element
type, both edge types, terminal handles, drawing coordinates, wire waypoints, a conductor library, a
load-shape library, a curve library, imported text and comments. A two-bus circuit would prove very
little.

**Do:**

```
.\.venv\Scripts\python.exe -c "import json; from pathlib import Path; from core.designer.model import Circuit; from core.designer.project import load_project, save_project; from core.designer.compiler import export_dss; c = Circuit.model_validate(json.loads(Path('tests/designer/fixtures/full-circuit.oneline.json').read_text(encoding='utf-8'))); p = save_project(c, Path(r'$env:TEMP/roundtrip.circuit.json')); back = load_project(p); print('  file written           :', p.name, '(%d bytes)' % p.stat().st_size); print('  model_dump equal       :', back.model_dump() == c.model_dump()); print('  nodes / edges / codes  :', len(back.nodes), '/', len(back.edges), '/', len(back.lineCodes)); a,_ = export_dss(c); b,_ = export_dss(back); print('  export bytes identical :', a == b, '(%d bytes)' % len(a))"
```

**Expect:**

```
  file written           : roundtrip.circuit.json (15484 bytes)
  model_dump equal       : True
  nodes / edges / codes  : 20 / 20 / 1
  export bytes identical : True (3235 bytes)
```

The file is written to your temporary folder, not into the repository. `model_dump equal: True`
means every field of every object survived. `export bytes identical: True` is the one that matters
most: **saving the project does not change what it compiles to**, so a reloaded project is the same
program, not a slightly different one.

**If it differs:** if `model_dump equal` reads `False`, something is being dropped on the way through
the file. Write down which part differs and stop — do not re-save over the top to "fix" it.

---

## Check B — a file it cannot read is refused, and says why

**Goal:** prove a bad file is rejected with a clear message instead of loading half a circuit.

**Do 1** — a file from a future version of the program:

```
.\.venv\Scripts\python.exe -c "from core.designer.project import project_from_dict, ProjectVersionError; 
try: project_from_dict({'schemaVersion': 99, 'circuit': {}})
except ProjectVersionError as e: print('  refused:', e)"
```

**Expect:** the message names **both** numbers and the word `newer`, for example
`refused: project file schemaVersion is 99, which is newer than this program's 1. ...`

**Do 2** — a bare circuit document, which is a real file in this repository but is *not* a project
file:

```
.\.venv\Scripts\python.exe -c "import json; from pathlib import Path; from core.designer.project import project_from_dict, ProjectFormatError; 
try: project_from_dict(json.loads(Path('tests/designer/fixtures/full-circuit.oneline.json').read_text(encoding='utf-8')))
except ProjectFormatError as e: print('  refused:', e)"
```

**Expect:** the message says it has no `schemaVersion` and explains that a bare circuit document is
a different thing.

**Do 3** — a file that is not JSON at all:

```
.\.venv\Scripts\python.exe -c "from pathlib import Path; from core.designer.project import load_project, ProjectFormatError; p = Path(r'$env:TEMP/broken.circuit.json'); p.write_text('{not json', encoding='utf-8')
try: load_project(p)
except ProjectFormatError as e: print('  refused:', e)"
```

**Expect:** a message naming `broken.circuit.json` — the bare file name, not a long path — and
saying it is not valid JSON, for example
`refused: project file broken.circuit.json is not valid JSON: Expecting property name ...`

**If it differs:** a wrong-but-clear message is fine. A *missing* message, or a half-loaded circuit
returned instead of an error, is not — that is the failure this step exists to prevent.


---

## Check C — the whole test suite

**Do:**

```
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads

```
399 passed, 3 skipped in 22.43s
```

(the time varies). It was 379 passed / 3 skipped before this step, which added 20 tests.

**If it differs:** any failure means stop and report. Do not delete a test to make the suite green.

---

## Check D — the 13-bus reference circuit is untouched

**Do:**

```
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
`SELFCHECK: PASS` — byte-identical to every previous run.

---

## Check E — the boundaries still hold

**Do 1** — nothing in `core/designer/` may import the engine, Qt or a web framework. This step adds
a new file there, so this is the check that would catch a mistake in it:

```
Select-String -Path core\designer\*.py -Pattern '^\s*(import|from)\s+(opendssdirect|PySide6|fastapi|starlette)'
```

**Expect:** **no output at all.**

**Do 2** — and there may be no voltage limits there:

```
Select-String -Path core\designer\*.py -Pattern 'undervoltage|overvoltage|V_VIOLATION'
```

**Expect:** **no output at all.**

**Do 3** — `core/session.py` may talk to the engine but never to the GUI:

```
Select-String -Path core\session.py -Pattern 'PySide6|fastapi|starlette'
```

**Expect:** **no output at all.**

**Do 4** — and the MCP layer still prints nothing:

```
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

**Expect:** **no output at all.**

**If it differs:** stop and report. Any of these is a boundary break, not a cosmetic issue.

---

## Check F — no stray files were left in the repository

This step's tests write only to pytest's temporary folder, but check A writes a file too.

**Do:**

```
git status --short
```

**Expect:** the only lines are the two pre-existing unstaged deletions
(` D "Grid Orch.pdf"` and ` D PowerCopilot.pptx`) and the untracked investigation documents.
**There must be no `out/` directory and no `*.circuit.json` in the repository.**

**If it differs:** if an `out/` folder or a project file appeared in the repository, a command wrote
somewhere it should not have. Delete it and report which command.