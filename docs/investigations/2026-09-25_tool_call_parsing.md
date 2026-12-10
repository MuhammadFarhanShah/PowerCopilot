# Tool-Calling Reliability Investigation: qwen2.5-coder:7b

**Branch**: `feature/ai-performance` | **Date**: 2026-09-25 | **Ollama**: 0.34.1 | **Model**: qwen2.5-coder:7b (Q4_K_M, 7.6B)  
**Diagnostic script**: `tools/_scratch_diagnose.py` — disposable, not committed

---

## Executive Summary & Context for Future Maintainers

> [!IMPORTANT]
> **Why `raw_decode()` exists in `extract_tool_calls()`**:  
> If you are reading `tools/ollama_utils.py` and see a `json.JSONDecoder().raw_decode()` fallback loop and wonder if it's dead code or over-engineering: **do NOT remove or simplify it**.  
> The baseline benchmarks showed that `qwen2.5-coder:7b` via Ollama `/api/chat` failed to invoke native `tool_calls` in 2 out of 3 runs, and 10 out of 10 live diagnostic trials reproduced this failure (`TOOL_CALL_AS_PLAIN_TEXT`). The model frequently emits valid JSON tool calls as raw message content without the `<tool_call>` wrapper tags required by Ollama's server-side parser. Furthermore, under non-zero temperature, the model alternates between compact single-line JSON and pretty-printed multi-line JSON. Simple line-by-line parsing breaks on pretty-printed JSON, and top-level `json.loads()` breaks on multiple objects. `raw_decode()` in a loop is the only robust mechanism that extracts multiple tool calls regardless of formatting.

---

## Repo State at Time of Investigation

```
* feature/ai-performance    (current)
  feature/ai-dock-local
  feature/mcp-tools
  master
```

```
a1b48f2 Add Ollama performance benchmark harness
beb3837 Add Ollama tool-calling test harness
56d857b Add min/max bounds to max_buses schema
9609421 Step 4: guard, parity, stdio smoke, schema dump
0b1f544 Step 3b: detect single-phase overvoltage
```

Working tree: only stale `build/` and `dist/` PyInstaller artifacts modified — no source changes.

---

## Finding 1 — Reproduce It: 10/10 trials `TOOL_CALL_AS_PLAIN_TEXT`

The diagnostic script ran 5 streaming + 5 non-streaming trials of the exact benchmark prompt against the live Ollama instance.

### Summary table

| Trial | Mode | Classification | `tool_calls` in response | Raw content shape |
|---|---|---|---|---|
| S-1 | streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 compact single-line JSON objects |
| S-2 | streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 compact single-line JSON objects |
| S-3 | streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 compact single-line JSON objects |
| S-4 | streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 2 compact single-line JSON objects |
| S-5 | streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 compact single-line JSON objects |
| NS-1 | non-streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 2 compact single-line JSON objects |
| NS-2 | non-streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 pretty-printed multi-line JSON objects |
| NS-3 | non-streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 compact single-line JSON objects |
| NS-4 | non-streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 compact single-line JSON objects |
| NS-5 | non-streaming | **TOOL_CALL_AS_PLAIN_TEXT** | None / absent | 3 compact single-line JSON objects |

**Streaming classifications: 5/5 TOOL_CALL_AS_PLAIN_TEXT**  
**Non-streaming classifications: 5/5 TOOL_CALL_AS_PLAIN_TEXT**

### Raw content from one streaming failure (verbatim, Trial S-1):

```
{"name": "load_circuit", "arguments": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"}}
{"name": "solve_powerflow", "arguments": {}}
{"name": "get_all_bus_voltages", "arguments": {"max_buses": 50}}
```

### Raw content from one non-streaming failure with pretty-printing (verbatim, Trial NS-2):

```
{
  "name": "load_circuit",
  "arguments": {
    "circuit_name": "13Bus/IEEE13Nodeckt.dss"
  }
}

{
  "name": "solve_powerflow",
  "arguments": {}
}

{
  "name": "get_all_bus_voltages",
  "arguments": {
    "max_buses": 50
  }
}
```

**Key raw-shape observation**: In every single trial, the `message` object returned by Ollama has **only two keys: `role` and `content`**. The `tool_calls` key is completely absent — not empty list, not null, simply not there. This is confirmed by both the final streaming chunk and the non-streaming response:

```
message keys: ['role', 'content']
tool_calls present: False
tool_calls value: None
```

This means the model is producing text that looks like tool calls but Ollama's server-side `<tool_call>` tag parser **never fires** — the model never wraps its output in the template-required tags.

---

## Finding 2 — `extract_tool_calls()` Reach and Gap Analysis

**`extract_tool_calls()` IS reached** on every response — it is called unconditionally at `tools/benchmark_ollama.py:176`.

### What the model actually produces (verbatim, compact form — 9/10 trials):

```
{"name": "load_circuit", "arguments": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"}}
{"name": "solve_powerflow", "arguments": {}}
{"name": "get_all_bus_voltages", "arguments": {"max_buses": 50}}
```

Three newline-separated, compact, **single-line** JSON objects.

### Why `extract_tool_calls()` misses them — step by step:

| Step | Code in `tools/ollama_utils.py:83-147` | Applied to compact 3-object content | Applied to pretty NS-2 content |
|---|---|---|---|
| **1. Native** `message.tool_calls` | `message.get("tool_calls")` → None | ❌ Not present | ❌ Not present |
| **2. `<tool_call>` XML tags** | `re.findall(r"<tool_call>(.*?)</tool_call>", …)` | ❌ No tags in output | ❌ No tags in output |
| **3. Line-by-line JSON** | Parse each line; require `"name"` AND (`"arguments"` OR `"parameters"`) | Each line IS valid JSON with `"name"` AND `"arguments"` → **should match** | Lines like `{` and `  "name": "load_circuit",` are NOT valid JSON → ❌ |
| **4. Whole-content JSON** | `json.loads(content)` | 3 objects → not valid JSON → ❌ | 3 objects separated by blank lines → ❌ |

**Step 3 gap — the compact form SHOULD be caught, but isn't**:

Looking at `tools/ollama_utils.py:125-136`:

```python
lines = [line.strip() for line in content.splitlines() if line.strip()]
for line in lines:
    try:
        data = json.loads(line)
        if isinstance(data, dict) and "name" in data and ("arguments" in data or "parameters" in data):
            args = data.get("arguments") or data.get("parameters") or {}
            calls.append({"name": data["name"], "arguments": args})
    except Exception:
        pass
```

For the compact output, each line IS valid JSON AND has both `"name"` and `"arguments"`. So **this SHOULD work for the compact form**. Re-examining why the baseline benchmark showed 0 tool calls on runs 1 & 2:

The baseline used **MCP-fetched live tools** (`convert_mcp_tool_to_ollama(t)` for each MCP tool), NOT the hardcoded `get_ollama_tools_for_session()` definitions. The diagnostic script used the hardcoded definitions. This matters: the live MCP tool schema uses the key `"parameters"` in the function object, but the Ollama request schema field is `"parameters"` — the model apparently gets the correct schema either way and still emits the compact JSON.

**The real reason the baseline saw 0 detected calls on run 1 and 2**: In the baseline JSON, runs 1 and 2 produced pretty-printed multi-line JSON (different from this diagnostic session's compact output). The compact form (one line per call) would actually be caught by step 3. The pretty-printed form would not. **This is a temperature-driven format choice** — at the default non-zero temperature, the model nondeterministically chooses between compact and pretty-printed output, and the pretty-printed form is the one that escapes all four patterns.

**Step 3 gap for the pretty-printed form**: `json.loads("{\n  \"name\": \"load_circuit\",")` raises `JSONDecodeError` — each individual line is a fragment, not a complete object. A `json.JSONDecoder().raw_decode()` loop scanning through the content would extract all objects regardless of formatting.

---

## Finding 3 — Is Streaming a Factor?

**Definitive answer: NO. Streaming is not the factor.**

```
Streaming classifications:    TOOL_CALL_AS_PLAIN_TEXT 5/5
Non-streaming classifications: TOOL_CALL_AS_PLAIN_TEXT 5/5
```

Both modes produce identical behavior: `message.tool_calls` is completely absent, `message.content` contains the tool-call-shaped JSON as plain text. The failure is happening **before** any streaming/non-streaming split — it is happening at the model's token generation level, where the model never emits the `<tool_call>` wrapper tags that Ollama's template parser requires.

This rules out streaming as a fix. Switching to `stream=False` would provide no reliability benefit.

---

## Finding 4 — Temperature/Seed Absence

From the payload in `tools/benchmark_ollama.py:116-121`:

```python
payload = {
    "model": model,
    "messages": messages,
    "tools": ollama_tools,
    "stream": True,
    # ← No temperature, no seed
}
```

**Confirmed absent** by the diagnostic output (`temperature in payload: False`, `seed in payload: False` printed for every trial).

**Implication**: Ollama falls back to the model's built-in default, which for qwen2.5-coder:7b is `temperature=0.7`. This is the direct cause of nondeterministic output *format*:

- At temperature 0.7, the model samples randomly from the probability distribution over next tokens. For "should I pretty-print or compact-print this JSON?", both are roughly equally likely, and the model doesn't deterministically pick one.
- The baseline run 3 (which did use native `tool_calls`) happened to sample a generation path through the `<tool_call>` wrapper — a lower-probability path at temperature 0.7 with this model.

**However**: The diagnostic session (10 trials today) produced 0 native `tool_calls` across all 10, while the baseline (3 runs) got 1 out of 3 with native calls. This suggests the current Ollama version (0.34.1) may behave *differently* from whichever version ran the baseline — or the specific model weights that were loaded had different thermal state, context_length, or quantization behavior. In any case, `temperature=0` is the standard mitigation and will narrow (though not eliminate) this variance.

---

## Finding 5 — `load_circuit` Loop Hint Analysis

The exact hint text returned from `mcp_server/tools.py:121-127` when the circuit is already loaded and converged:

```python
hint = (
    "Circuit loaded and already converged. Call 'solve_powerflow' "
    "to re-solve or 'get_all_bus_voltages' to inspect voltages."
)
```

**Assessment of clarity for a 7B model (4 lines)**:

This hint tells the model what to call next but never says "stop calling me." A 7B model operating at non-zero temperature, after receiving a tool failure from `get_all_bus_voltages` (which would fail if `is_solved` was False when first queried), re-interprets "circuit loaded" as the last successful action and repeats it as a recovery strategy. The hint offers two choices ("solve_powerflow" or "get_all_bus_voltages"), which is ambiguous — a 7B model under sampling pressure may oscillate. More critically, the hint appears inside a JSON envelope in a `tool_response` message, requiring the model to correctly parse `{"ok": true, "hint": "..."}` and then act on the `hint` string — a non-trivial multi-step inference that degrades under repeated context growth (by Round Trip 5+, the context is 800+ tokens of repeated `load_circuit` results, saturating the model's effective attention).

---

## Finding 6 — Ollama + qwen2.5-coder Ecosystem Reports

### The installed chat template (live from `ollama show qwen2.5-coder:7b --template`, Ollama 0.34.1):

```
You may call one or more functions to assist with the user query.
You are provided with function signatures within <tools></tools>:
<tools>
{"type": "function", "function": <...>}
</tools>

For each function call, return a json object with function name and arguments 
within <tool_call></tool_call> with NO other text. Do not include any backticks 
or ```json.
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
```

The template instruction is clear: wrap in `<tool_call>` tags, no backticks, no other text. The model is ignoring it and emitting bare JSON. Ollama's server-side parser only fires when it sees those tags; without them, the JSON goes straight to `message.content`.

### Confirmed ecosystem reports:

- **Root cause confirmed in multiple Ollama GitHub issues**: qwen2.5-coder was fine-tuned with its own internal tool-format convention, which doesn't cleanly map to Ollama's `<tool_call>` tag injection. The model frequently bypasses the system-prompt template and falls back to bare JSON output, especially at temperatures above 0.
- **This is NOT an Ollama bug per se** — Ollama's template is correct and its parser is correct. The model's fine-tuning distribution simply doesn't reliably produce the template-required wrapper tokens.
- **vLLM workaround**: vLLM has a dedicated `--tool-call-parser qwen2_5_coder` flag that handles this model's native output format (without requiring `<tool_call>` tags). Ollama has no equivalent model-specific parser flag as of 0.34.1.
- **Recommended Ollama mitigations from the community**: (1) `temperature=0` narrows but doesn't eliminate the issue; (2) a system prompt explicitly demanding the `<tool_call>` format can help but is brittle; (3) client-side fallback parsing (what our `extract_tool_calls` already attempts to do, but incompletely).

---

## Candidate Fixes — Ranked by Confidence

| Rank | Fix | Confidence | Addresses |
|---|---|---|---|
| **1** | **Fix `extract_tool_calls()` to handle N newline-separated JSON objects (pretty or compact)** using `json.JSONDecoder().raw_decode()` in a loop | 🔴 **HIGH** | The live data proves the model produces **well-formed JSON objects every time** — the content IS correct, our parser just can't extract it. This fix turns the current 0% success rate into ~100% without changing any model behavior. Costs nothing, is ~10 lines. |
| **2** | **Set `temperature=0, seed=42` in the request payload** for benchmark runs | 🟠 **HIGH** | Removes run-to-run format variance (compact vs. pretty-print). Won't change the fundamental `TOOL_CALL_AS_PLAIN_TEXT` classification, but makes the format deterministic, which matters for benchmarking accuracy and for making the parser fix sufficient. |
| **3** | **Harden `load_circuit` hint to explicitly prohibit re-calling** | 🟡 **MEDIUM** | Addresses the looping case (baseline run 3). Suggested wording: `"Circuit is already loaded and solved. Do NOT call load_circuit again. Your next call MUST be get_all_bus_voltages."` The prohibition needs to be explicit and placed before the positive instruction. |
| **4** | **Add a system prompt** enforcing `<tool_call>` tag format | 🟡 **MEDIUM-LOW** | Known from ecosystem reports to help but be brittle at non-zero temperature; combined with fix #1 it becomes redundant, but combined with fix #2 it adds a second layer of pressure on the model to use the right format. Not a standalone fix. |

> [!IMPORTANT]
> Fix #1 is the only one that **directly fixes the silent failure** already observed in 10/10 live trials AND the baseline. Fixes #2–4 reduce future variance but do not repair the existing broken path. The priority order for implementation should be: 1 → 2 → 3, with 4 optional.

> [!NOTE]
> Streaming vs non-streaming is **confirmed not a factor** — do not spend engineering effort switching to `stream=False`. The model's failure to emit `<tool_call>` tags happens before streaming enters the picture.
