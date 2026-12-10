# Verification Guide: Step 23 — AI drawing adoption (skill fixes written into the drawing)

**Goal:** Prove that an applied AI fix (tap / reactor / capacitor) is written into
the drawing, survives Compile and Solve, and can be undone, while non-skill tool
names are refused.

---

## Do

1. **Open the app:** `.\\.venv\\Scripts\\python.exe main.py`
2. **Load the 13-bus:** File > Open Circuit > `circuits\\13Bus\\IEEE13Nodeckt.dss`.
3. *(Optional)* Have the AI apply an overvoltage-mitigation tap fix (the
   `mitigate_overvoltage` skill); the fix is written into the drawing as
   `tapnum` + `enabled=no` on reg1/reg2/reg3.
4. **Compile (Study > Compile):** the script panel now shows `tapnum=8`,
   `tapnum=5`, `tapnum=8` and `enabled=no` on the regulator lines.
5. **Solve (Study > Solve):** rg60 solves to ~1.0498 pu (was 1.0560), 0
   violations, converged.
6. **Undo:** the whole AI adoption is removed in one step; the drawing and
   script panel revert to the pre-fix state.
7. *(Optional)* Have the AI apply a reactor fix (new `ai_reactor_rg60`,
   300 kvar, wired) or a capacitor fix (600→300 kvar); each lands in the
   drawing and survives Compile/Solve.
8. *(Optional)* Ask the AI to use a non-skill tool name (e.g., `inspect_bus`)
   to "fix" the voltage; the change is refused — the drawing is untouched and
   the engine-mismatch warning stays.

---

## Expect

- **Compile shows the drawn fix:** `tapnum=8`, `tapnum=5`, `tapnum=8` and
  `enabled=no` on the regulator lines; a new `ai_reactor_rg60` line for the
  reactor fix; `kvar=300` on the capacitor line.
- **Solve:** 16 buses, 38 elements, 3466.0 kW, 112.4 kW, unchanged; 0
  violations; converged.
- **Undo:** one `undo()` removes the whole adoption — the drawing and the
  script panel revert to the pre-fix state.
- **Refused tools:** a non-skill tool name leaves the drawing untouched,
  `_ai_changed_engine` stays True, and the stale overlay warning stays.
- **Undrawable change:** a `modification` with an unknown `type` keeps the
  honest engine-mismatch warning (no guessing).

---

## If it differs

| Symptom | Meaning | Paste back |
|---------|---------|------------|
| Compile does not show `tapnum=` | `_adopt_tap_change` did not run | output of `git diff app/editor_window.py` |
| Solve shows 0 violations but rg60 > 1.05 | the fix was not written into the drawing | script panel text + `_adopted` log |
| Undo does not remove the fix | `_set_param_if_changed` pushed no undo step | `window.undo_stack.count()` before/after |
| Non-skill tool name was written to the drawing | `extract_modification` or the tool-name guard is missing | `app/ai_dock.py`, `app/editor_window.py` |
| Selfcheck numbers change | regression in `core/designer/compiler.py` | `main.py --selfcheck` output |

---

## Automated tests (run by CI / finish ritual)

```powershell
.\\.venv\\Scripts\\python.exe -m pytest tests/test_ai_drawing_adoption.py -v
```

**Expect:** 8 passed.

```powershell
.\\.venv\\Scripts\\python.exe -m pytest
```

**Expect:** pytest = **4 failed, 1274 passed, 3 skipped** (was 1266; +8 tests
in `tests/test_ai_drawing_adoption.py`; 4 pre-existing failures unchanged).

```powershell
.\\.venv\\Scripts\\python.exe main.py --selfcheck circuits\\13Bus\\IEEE13Nodeckt.dss
```

**Expect:** PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW
losses).

```powershell
Select-String -Path mcp_server\\*.py -Pattern 'print\\('
```

**Expect:** nothing.

---

## Files touched

- `app/ai_dock.py` — `extract_modification()`; `AIDock._last_ai_change` +
  `last_ai_change` property; `_on_tool_executed` capture.
- `app/editor_window.py` — `_ai_changed_engine`, `_on_ai_circuit_state_changed`,
  `_adopt_ai_change`, `_set_param_if_changed`, `_adopt_tap_change`,
  `_adopt_reactor_change`, `_adopt_capacitor_change`.
- `core/designer/compiler.py` — drawn tap/capacitor emitted as command text.
- `tests/test_ai_drawing_adoption.py` — 8 tests.
- (No core changes beyond the compiler.)
