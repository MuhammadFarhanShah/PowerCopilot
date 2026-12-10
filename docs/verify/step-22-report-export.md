# Step S22 — Export AI reports from the GUI (verification guide)

## Goal

Prove that a real AI skill run can be saved from **File > Export** as a
standalone HTML file, a JSON file, and a QSTS CSV — and that all three
menu entries are greyed out until there is something to export.

## Do

All commands run from the repository root.

**1. Run two real skills and export their results** (no LLM needed; this
calls the skill gateway directly on the bundled IEEE-13 circuit):

```powershell
$out = "$env:TEMP\s22_verify"
New-Item -ItemType Directory -Force -Path $out | Out-Null
@'
import os, pathlib
from core.session import CircuitSession
from mcp_server.tools import run_skill
from core.report_export import qsts_to_csv, skill_report_to_html, skill_report_to_json

out = pathlib.Path(os.environ["TEMP"]) / "s22_verify"
s = CircuitSession()
s.load_path(r"circuits\13Bus\IEEE13Nodeckt.dss", solve=True)
res = run_skill(s, "voltage_violation_analysis", {})
assert res["ok"], res
report = res["data"]
(out / "report.html").write_text(skill_report_to_html(report), encoding="utf-8")
(out / "report.json").write_text(skill_report_to_json(report), encoding="utf-8")
res2 = run_skill(s, "daily_voltage_study",
                 {"profile": "residential", "hours": 24, "step_minutes": 60, "loads": "all"})
assert res2["ok"], res2
(out / "qsts_result.csv").write_text(qsts_to_csv(s.qsts_store), encoding="utf-8")
print("recommendation:", report["recommendation"][:80])
print("wrote report.html, report.json, qsts_result.csv to", out)
'@ | .\.venv\Scripts\python.exe -
```

**2. Check the JSON parses with a tool that is not part of this repo**
(Python's own stdlib JSON tool):

```powershell
.\.venv\Scripts\python.exe -m json.tool "$env:TEMP\s22_verify\report.json" | Select-Object -First 4
```

**3. Check the HTML is self-contained** (no external assets, no live
markup — `Select-String` is the independent tool here):

```powershell
Select-String -Path "$env:TEMP\s22_verify\report.html" -Pattern 'http://|https://|<link|<script|<img' | Measure-Object | Select-Object -ExpandProperty Count
```

**4. Check the CSV shape, and cross-check the bus count by hand**
(19 columns minus the 3 fixed columns must equal the 16 buses the
selfcheck reports — a different code path from the export):

```powershell
$rows = Get-Content "$env:TEMP\s22_verify\qsts_result.csv" | Where-Object { $_.Trim() -ne "" }
"lines: $($rows.Count); columns: $((($rows[0] -split ',').Count))"
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss | Select-String "Buses:"
```

**5. Check the empty state in the GUI** (exact clicks):

1. Run `.\.venv\Scripts\python.exe main.py`
2. Click **File**
3. Look at the entries after **Export .dss...**

## Expect

1. Step 1 ends with a `recommendation:` line (e.g. `1 voltage
   violation(s): rg60 is 0.006 pu beyond the 1.05 pu limit ...`) and
   `wrote report.html, report.json, qsts_result.csv to ...`.
2. Step 2 prints the parsed JSON, starting with `{` then `"steps": [`.
3. Step 3 prints `0`.
4. Step 4 prints `lines: 25; columns: 19` (1 header + 24 hourly rows;
   3 fixed columns + 16 bus columns) and `Buses: 16` — the hand
   calculation 19 − 3 = 16 matches.
5. Step 5: **Last AI report (HTML...)**, **Last AI report (JSON...)**
   and **QSTS result (CSV)...** are all greyed out.

## If it differs

- Step 1 fails an `assert`: the skill gateway or the export raised —
  paste the full traceback.
- Step 2 fails to parse: the JSON export is malformed — paste the
  `json.tool` error.
- Step 3 prints more than `0`: the HTML references an external asset or
  left raw markup — paste the matching line(s).
- Step 4 prints a different line/column count, or a bus count that does
  not match `Buses: 16`: the CSV export dropped or added columns/rows —
  paste the header line.
- Step 5 shows any of the three entries enabled at startup: the empty
  state is broken — note which entry is enabled.

The offline test suite covers the same ground without the GUI
(`tests/test_report_export.py`: escaping, round-trip, CSV shape, and the
disabled/enabled menu states).
