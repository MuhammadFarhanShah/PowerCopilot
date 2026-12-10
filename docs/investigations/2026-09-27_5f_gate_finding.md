# 5f gate finding — why combo-path answers omit min 0.9608 pu @ bus 611

- **Date**: 2026-09-27
- **Status**: **CLOSED — Option A accepted (reclassify and close).** The combo path is not defective
  and no code change was made. This document is the record; do not re-open the "why does the combo
  path omit the minimum?" question without new evidence that contradicts §1–§3.
- **Origin**: `docs/benchmarks/20260926_232404_final_vs_baseline_summary.md` finding 3 deferred this
  as "a new investigate-and-propose step".
- **Method**: read the committed payloads and re-ran both tool paths locally against
  `circuits/13Bus/IEEE13Nodeckt.dss`. **No live LLM re-run** — Ollama was not running during this
  investigation, so the causal claim in §4 is inference from the payloads, not a fresh measurement.

## 1. The data is not missing from the combo payload

5f recorded that the combo envelope "carries `min_pu`/`min_bus`" and therefore declined to treat
this as a code bug. That is correct, and it is the crux. Executing the real tool confirms it:

```
COMBO  load_solve_getvoltages -> data.min_pu = 0.9608, data.min_bus = '611'
ATOMIC get_all_bus_voltages   -> data.summary.min_pu = 0.9608, data.summary.min_bus = '611'
```

Both paths put the identical value in front of the model. Nothing was truncated
(`truncated: false`, 16 of 16 buses present) and nothing was filtered.

## 2. The nesting runs the opposite way to the obvious hypothesis

The natural guess is that the combo tool buried the value and the atomic path surfaced it. The
payloads say the reverse:

| | atomic `get_all_bus_voltages` | combo `load_solve_getvoltages` |
|---|---|---|
| min/max location | nested under `data.summary` | **top-level in `data`** |
| surrounding keys | 4 (`summary`, `violations`, `buses`, `truncated`) | 17 |
| per-bus `buses` map | yes | yes (identical) |

The combo payload is the **flatter and less buried** of the two — `min_pu` sits at the same depth
as `total_load_kw`, not inside a sub-object. So "the model could not see it" is not supported by
the data. `tests/test_parity.py::test_load_solve_getvoltages_parity` already pins min/max/violation
parity across all three paths, so this cannot silently regress.

## 3. The omitted element is not a violation — and the question did not ask for it

This is the finding that reframes everything above.

- The prompt under test was **"Load the 13 bus feeder and tell me about voltage violations"**.
- `V_VIOLATION_LOW = 0.95`, `V_VIOLATION_HIGH = 1.05` (`core/models.py`).
- **`min_pu = 0.9608` is inside the acceptable band.** Bus 611 is *not* a violation. The circuit has
  exactly one violation: the rg60 overvoltage at 1.056 pu.

So arm C's answers — which report the rg60 overvoltage and state that all other buses are within
0.95–1.05 pu — are **complete and correct answers to the question that was asked**. The historical
atomic-path answers volunteered the voltage minimum as extra context; the combo-path answers did
not. Every arm-C answer is true, and none is false.

## 4. Why the style shifted (inference, not measured)

Ruled out:

- **Prompt wording.** "Then provide a clear, concise natural language answer summarizing the
  results" is present at the arm-B commit; `git log -S'concise'` attributes it to `5f27c61`, well
  before 5e. The instruction did not change between arms.
- **Missing data / truncation.** See §1 and §2.
- **A 5e regression.** The parity test passes on all three paths today.

What did change is the *shape* of what the model reads: one flat 17-key envelope instead of three
narrow ones. A plausible mechanism is that summarising a single dense payload favours the salient
outlier (the violation) over the interior statistic (the minimum). This is a hypothesis about a 7B
model's attention, and it is **not** verified — confirming it needs a live A/B with Ollama running.

## 5. The project's own current gate already agrees with arm C

`tests/test_free_typed_prompts.py::test_free_typed_violation_question_calls_a_tool` — written for
5g, after 5f — asserts the answer contains `"rg60"`. It deliberately does **not** require
`0.9608` or `611`. The behaviour that 5f flagged as a reliability defect is the behaviour the newer
gate accepts.

## Conclusion

The 5f "hard correctness gate" required an answer element that (a) the prompt did not ask for and
(b) is not a violation. Requiring it penalised the more focused answer. On the evidence, there is
no defect in the combo tool to fix, and the 87-test hermetic suite plus the 3-way parity test
already guarantee the values are present and equal across paths.

## Options considered — **DECIDED: A**

- **A. Reclassify and close — ACCEPTED 2026-09-27.** The gate was mis-specified; the combo path is
  correct; no code change. Accepted cost: an answer to a violations question does not volunteer the
  voltage minimum. That is the intended behaviour, not a regression — the user asked about
  violations, and bus 611 is not one.
- **B. Make the reporting explicit in `SYSTEM_PROMPT`** (e.g. "when reporting violations, also give
  the lowest and highest bus voltage"). Rejected: restores the old style, but spends prompt tokens on
  every turn to answer a question the user did not ask, and 5b's own investigation identifies context
  as the scarce resource (that is what motivated 5e's round-trip collapse in the first place).
- **C. Add a margin-to-limit figure** (e.g. "611 is 0.011 pu above the undervoltage limit"). Deferred,
  not rejected: genuinely more useful than a bare minimum and the only option that adds information
  rather than restating it. It is a **new capability**, not a fix for this finding, and needs its own
  step and tests. It does not block closing this finding.

**Not recommended, and not done:** changing tool payloads or the envelope. §1–§2 show the data is
already present and already flatter than the path it replaced.

## What closing this does and does not mean

- **Closed:** the 5f "reliability finding" is reclassified as a gate specification error. The combo
  tool needs no change, and the answers it produces are correct.
- **Not claimed:** that the model will always volunteer extremes when asked. If a user asks "what is
  the lowest voltage?", the model has the value in its payload and the question explicitly demands
  it — a different situation from "tell me about voltage violations".
- **Standing risk, unchanged:** the §4 mechanism is still inference, not measurement (Ollama was down).
  It does not affect the decision, because no fix was proposed on the basis of it. If a future change
  makes the combo path *lose* a value that a question explicitly asked for, that would be a real
  defect — `tests/test_parity.py::test_load_solve_getvoltages_parity` is what guards it.
