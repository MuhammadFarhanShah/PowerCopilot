# ROADMAP step 4 — auto-layout: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before this guide was committed.

**What this step changed, in one sentence:** when a circuit is opened and the file carried no
drawing coordinates, this program now works out where to put the symbols, instead of stacking them
on top of each other in the corner.

> **Do not add `-q` to any pytest command below.** `pytest.ini` already sets `-q`, and a second one
> makes pytest `-qq`, which prints dots and **no summary line at all**.

---

## Check A — twenty real elements, laid out twice, with nothing on top of anything

**Goal:** the actual guarantee, on a real drawing. The circuit used is the full-schema sample with
every coordinate cleared: 20 elements of every kind the program can draw.

**Do:**

```
.\.venv\Scripts\python.exe -c "import json; from pathlib import Path; from core.designer.model import Circuit; from core.designer.autolayout import autolayout, collisions, GRID; c = Circuit.model_validate(json.loads(Path('tests/designer/fixtures/full-circuit.oneline.json').read_text(encoding='utf-8'))); [setattr(n, 'position', None) for n in c.nodes]; a = autolayout(c); b = autolayout(c); pa = {n.id: (n.position.x, n.position.y) for n in a.nodes}; pb = {n.id: (n.position.x, n.position.y) for n in b.nodes}; print('  elements placed :', sum(1 for n in a.nodes if n.position), 'of', len(a.nodes)); print('  same twice      :', pa == pb); print('  all on the grid :', all(x % GRID == 0 and y % GRID == 0 for x, y in pa.values())); print('  overlaps        :', len(collisions(a)))"
```

**Expect:**

```
  elements placed : 20 of 20
  same twice      : True
  all on the grid : True
  overlaps        : 0
```

**If it differs:** `overlaps` must read `0`. If it does not, two symbols are drawn on top of each
other and the step has failed — report which pair.

---

## Check B — an element that already has a position is left alone

**Goal:** prove the layout never overruns a choice somebody made. The sample file is a hand-made
diagram in which two pairs of symbols deliberately share a coordinate, and it also contains an
element the user has already moved.

**Do:**

```
.\.venv\Scripts\python.exe -c "import json; from pathlib import Path; from core.designer.model import Circuit; from core.designer.autolayout import autolayout, collisions; c = Circuit.model_validate(json.loads(Path('tests/designer/fixtures/full-circuit.oneline.json').read_text(encoding='utf-8'))); before = {n.id: (n.position.x, n.position.y) for n in c.nodes}; after = {n.id: (n.position.x, n.position.y) for n in autolayout(c).nodes}; print('  symbols moved by the layout :', sum(1 for k in before if after[k] != before[k])); print('  overlaps left in the file   :', collisions(autolayout(c)))"
```

**Expect:**

```
  symbols moved by the layout : 0
  overlaps left in the file   : [('n_fuse', 'n_stg'), ('n_pv', 'n_reg')]
```

**What that second line means, and why it is correct.** Those two overlaps are *in the file itself*
— the sample deliberately puts two symbols on the same point. The layout reports them rather than
moving them, because silently rearranging a diagram is worse than showing an overlap the editor
can then highlight. So "no overlap" is a promise about the symbols the layout *places*, not about
every symbol in the file, and this check is the one that proves the promise is honestly scoped.

**If it differs:** a non-zero count on the first line means a chosen position was overruled, which is
a bug.


---

## Check C — the whole test suite

**Do:**

```
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads

```
421 passed, 3 skipped in 23.16s
```

(the time varies). It was 399 passed / 3 skipped before this step, which added 22 tests.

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

> **Do 1 and 2 below are HISTORICAL.** They were correct when step 4 was written and are no
> longer true: at step 5 the owner overruled the engine-free boundary, so
> `core/designer/engine.py` and `importer.py` now import `opendssdirect` on purpose, and
> `core/designer/model.py`, `compiler.py`, `project.py`, `autolayout.py` and `validate.py`
> remain free of it. Do 3 is still live and still worth running.
>
> To re-check the *narrow* promise that survives — the geometry modules stay engine-free —
> run Do 1 against the two files that matter:
>
> ```
> Select-String -Path core\designer\autolayout.py -Pattern '^\s*(import|from)\s+(opendssdirect|PySide6|fastapi|starlette)'
> ```

**Expect:** **no output at all.**

**Do 3** — and the engine layer still knows nothing about the GUI:

```
Select-String -Path core\session.py -Pattern 'PySide6|fastapi|starlette'
```

**Expect:** **no output at all.**

**If it differs:** stop and report. Any of these is a boundary break, not a cosmetic issue.