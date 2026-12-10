# Verification Guide: Step 17 — Daily Voltage Study Skill

## Goal
Proves the `daily_voltage_study` skill runs a 24-hour time-series with a load profile, reports violation windows, worst bus/hour, min/max voltage, energy, losses, and peak demand, and leaves the circuit unchanged.

## Do
1. Open the AI dock in the app.
2. Type each prompt below and press Enter. Wait for the full reply before the next prompt.

## Prompt 1 — Run the study
```
Run a 24-hour daily voltage study with the residential profile.
```
**Expect:** A report showing profile=residential, 24h, 60m steps; worst bus and hour with a per-unit value; max voltage at some bus/hour; energy in kWh; losses in kWh; peak kW at some hour; and optionally "Violation windows: {...}" if any bus violated limits.

## Prompt 2 — Worst hour and bus
```
Which hour and bus had the worst (minimum) voltage in that study?
```
**Expect:** A single bus name and hour (0–23) matching the "Worst bus" line from Prompt 1.

## Prompt 3 — Voltage at a specific bus and hour
```
What was the minimum voltage at bus 671 at hour 18?
```
**Expect:** A per-unit number (e.g., "0.942 pu"). If the study didn't include that bus/hour, the AI says it has no data for that combination.

## Prompt 4 — Query stored result before any study
```
Show me the stored daily study result.
```
**Expect:** A hint that no study has been run yet, e.g., "No daily voltage study stored. Run the skill first." (The skill stores its QSTS result via `qsts_store.store` after a successful run.)

## Expect — Circuit unchanged
After all prompts, run the self-check:
```
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```
**Expect:** Identical output to before: 16 buses, 38 elements, 3466.0 kW, 112.4 kW losses.

## If it differs
- Different bus/hour/value → the study or query logic is wrong; paste the full AI reply.
- Self-check numbers change → the skill mutated the circuit; paste the self-check output.
- "No stored result" appears after Prompt 1 → the store step failed; paste the AI reply.