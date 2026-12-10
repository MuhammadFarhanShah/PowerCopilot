# Step 13 (AI track) — Fault study tool: `run_fault_study`

**Goal:** the AI assistant can answer "how big would the fault current be at this bus?"
with engine-computed numbers, and the circuit is left exactly as it was.

## What this adds

`run_fault_study` — a short-circuit tool for the AI dock. You name a bus and a fault kind
(`3ph` three-phase, `slg` single line-to-ground, `ll` line-to-line, `llg` line-to-line-ground).
The app applies the fault inside OpenDSS, solves it, and returns only what a short answer
needs: the bus, the fault type, the per-phase fault current in kA, and the bus voltage
during the fault. It is a read-only what-if — the pre-fault voltages, loads and losses are
restored exactly, even when the study fails part-way. The in-app tool surface now has 13
tools including this one; the standalone MCP server has 18. **Ollama does not get this
tool** (its 5-tool core tier excludes it) — use Gemini or Groq in the dock.

## Do — load `13Bus/IEEE13Nodeckt.dss`, wait for it to finish solving, then in the AI dock type:

1. `What is the three-phase fault current at bus 671?`
2. `Run a single line-to-ground fault at bus 634 and report the current and the voltage.`
3. `What is the fault current at bus 999?` (bus 999 does not exist)

## Expect

1. Three kA values, about **5.7, 5.6 and 4.8 kA** on phases A, B and C (within a few
   percent), and the bus voltage during the fault close to **0 pu** on every phase — a
   bolted fault pulls the faulted bus down to almost zero.
2. One current on the faulted phase, about **16.2 kA**; the faulted phase's voltage at
   634 drops to near zero while the two healthy phases stay near or just above 1 pu.
3. A short plain-English error such as "There is no bus called '999' in this circuit"
   with a "Did you mean…?" hint — no traceback, no invented numbers.

After any of the three, ask `What is the voltage at bus 611?` — it must still read
0.9608 pu with 1 violation, proving the feeder was restored. Independent hand check
(external to our code): at the source bus, I = MVAsc3 / (√3 × kV) = 20000 / (√3 × 115)
≈ **100.4 kA**; the tool at bus `sourcebus`, type `3ph`, must agree within 5%.

**If it differs:** paste the dock transcript (your prompt, the tool call, the numbers)
and the output of
`.\.venv\Scripts\python.exe -m pytest tests/test_fault_tool.py tests/test_fault_study_session.py`.
