# Verification Guide: Step 23 — Import custom load profile CSV

**Goal:** Prove that a user can import a 24-hour CSV file as a custom load profile through the GUI, and that the imported profile immediately appears in the `assign_loadshape` / `daily_voltage_study` enums for the AI.

---

## Do

1. **Open the app:**
   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

2. **Load a circuit** (any, e.g., File > Open Circuit > `circuits\13Bus\IEEE13Nodeckt.dss`).

3. **Create a test CSV** (e.g., in Notepad, save as `test_profile.csv`):
   ```csv
   0.5
   0.6
   0.7
   0.8
   0.9
   1.0
   1.1
   1.2
   1.1
   1.0
   0.9
   0.8
   0.7
   0.6
   0.5
   0.4
   0.3
   0.3
   0.4
   0.5
   0.6
   0.7
   0.8
   0.9
   ```

4. **File > Import load profile...** → select `test_profile.csv` → Open.

---

## Expect

- **Success message** in the Message Log and status bar:
  ```
  Imported profile '24 pts' as 'test_profile'
  ```

- **No error dialog** — any failure (negative value, NaN, empty file, >8760 rows, duplicate name) shows a plain-words message like:
  ```
  Import FAILED: Row 5: negative value not allowed: -0.1
  ```

- **The profile is now available to the AI** on the next turn. You can verify by asking the AI:
  > "What load profiles are available?"
  The answer must include `test_profile` (alongside the six built-ins: `residential`, `commercial_office`, `industrial`, `data_center`, `solar_generation`, `peak_stress`).

---

## If it differs

| Symptom | Meaning | Paste back |
|---------|---------|------------|
| No "Import load profile..." menu item | `editor_window.py` edit not applied | Full `_init_menus` block and `_on_import_load_profile` method |
| "Import FAILED: Profile file not found" | File dialog returned empty path | The exact CSV path you selected |
| "Import FAILED: A profile named 'test_profile' already exists" | Duplicate name in user profiles folder | Delete `%LOCALAPPDATA%\GridOrch\PowerCopilot\profiles\test_profile.csv` and retry |
| AI does not list the new profile | Registry not reading user folder at call time | Output of `list_profile_names()` from a Python REPL |
| Selfcheck numbers change | Regression in core | `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` output |

---

## Automated tests (run by CI / finish ritual)

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_import_profile.py -v
```
**Expect:** 11 passed.

```powershell
.\.venv\Scripts\python.exe -m pytest
```
**Expect:** pytest count ≥ 1277 passed / 3 skipped (was 1266 before S23). 3 pre-existing failures in `test_engine_lock.py` and `test_open_dss.py` unchanged.

```powershell
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```
**Expect:** PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).

```powershell
Select-String -Path mcp_server\*.py -Pattern 'print\('
```
**Expect:** nothing.

---

## Files touched

- `app/editor_window.py` — menu action + handler
- `tests/test_import_profile.py` — 11 tests
- (No core changes — `import_profile_csv` was added in S12)