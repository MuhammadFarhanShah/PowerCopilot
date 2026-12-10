# MCP Tools Progress (branch: feature/ai-performance)
- [x] 1a Safety-net test
- [x] 2  MCP skeleton + envelope + load_circuit
- [x] 1b Service-layer refactor (session.solve, shared extraction, constants, GUI calls session.solve)
- [x] 3  solve_powerflow + get_all_bus_voltages
- [x] 3b Detect single-phase overvoltage
- [x] 4  Tests (parity, architecture guard, stdio smoke) + schema dump
- [x] Ollama tool-calling diagnostic harness (tools/test_ollama_client.py)
- [x] Ollama performance baseline benchmark (tools/benchmark_ollama.py)
- [x] Local AI Assistant dock (app/ai_dock.py, tools/ollama_utils.py)
- [x] Ollama tool-call parsing fix + pinned sampling in the shared Ollama client
- [x] load_circuit loop: diagnosis + FIX A (shared SYSTEM_PROMPT in the benchmark) + FIX B (real circuit paths in SYSTEM_PROMPT and the not-found hint)
- [x] Hardware-aware Ollama settings (Stages 1-3: detect hardware once, derive payload options, unload model on graceful close)
- [x] num_thread A/B (Stage 4: real auto-vs-12-vs-16 benchmark -> ship auto, no override) + offscreen unload lifecycle test
- [x] 5e Tool_Combo: load_solve_getvoltages, 3 tool calls -> 1 per turn (commits ea66a9a, d9f8261; round-trip wording corrected by 5f)
- [x] 5d GUI model selector: list_ollama_models() shares the /api/tags call, AIDock combobox, no persistence (commit eafd0c3)
- [x] 5d follow-up: close-time unload uses the selected model, not DEFAULT_MODEL (commit ce34070)
- [x] 5f final before/after benchmark: arm C post5e_shipped vs cited arms A/A'/B; RT=2 headline prediction confirmed, correctness-gate finding recorded (artifacts commit 99f19bd)
- [x] 5g free-typed/ambiguous queries: deterministic grounding (one app-run tool call, tools then withdrawn) - live gate 3/3 (prerequisites 552e044, fix this commit)
- [x] Stale doc/config references: README, .vscode/{launch,tasks}.json, build_exe.bat, tools/render_check.py point at real paths
- [x] 5f gate finding investigated + CLOSED (Option A: gate was mis-specified, combo path correct, no code change)
- [x] Exe rebuilt + reinstalled (was stale: predated 5d/5e/5g); frozen selfcheck + GUI run verified
- [x] AI dock: auto-launch Ollama on first prompt + automatic model-selector refresh (no button); status "Waiting for Model to Launch..."
- [x] Minimal Gemini provider option (testing-phase scaffold): tools/gemini_utils.py, "Provider:" selector, in-memory API key, round-2 "omit tools" (tests 104 passed / 3 skipped; hermetic only, no live Gemini call)
- [x] Groq provider added alongside Gemini (three providers total): tools/groq_utils.py, second independent in-memory key field, tool_choice="none" for round 2 (tests 107 passed / 3 skipped)
- [x] Persistent API keys: Options -> Edit API Keys (Ctrl+K) in app/api_key_dialog.py, stored in the app's existing QSettings; AI dock header key fields REMOVED (Option A); Model dropdown now hides for cloud providers (tests 111 passed / 3 skipped)
- [x] Groq 400 "Tools should have a name!" fixed: every outgoing tool message now carries a non-empty `name` (tests 112 passed / 3 skipped)
- [x] Overvoltage mitigation skill: regulator taps -> shunt reactor -> capacitor ladder under a whole-circuit safety gate, Option-3 tap lock, structured evaluation trace, MCP tool `mitigate_overvoltage` + regenerated schema, tools/verify_overvoltage_skill.py (tests 117 passed / 3 skipped)
- [x] Groq round-2 live 400 `tool_use_failed` fixed: round 2 omits `tools` only (Gemini parity, no `tool_choice` ever) + provider-agnostic round-2 guard in the shared worker loop (one nudge retry, then a loud error — never a silent empty answer) (tests 121 passed / 3 skipped; live 3-provider re-verification OPEN)
- [x] In-memory circuit mutations now show live in the GUI: `refresh_snapshot()` engine re-extract + dock signal after `mitigate_overvoltage` (also fixes the missing `load_solve_getvoltages` refresh) + inspector re-show + tree visibility preserved; disk file untouched (tests 126 passed / 3 skipped)
- [x] Groq multi-round tool loop: the one-tool-round cap is gone for Groq — the model keeps the tools until it stops, and the app only intervenes on a lack of progress (consecutive identical call / tool failure / 8 calls / 5 min). Fixes the real cause of the `tool_use_failed` 400. Ollama + Gemini deliberately unchanged (tests 142 passed / 3 skipped; live falsification test PENDING)
- [x] Two live defects fixed: short Groq 429s are slept through and the same request retried once (never the raw body, so no org id / token ledger in chat), and `mitigate_overvoltage` now states that a kept change is live-session only, since a model narrated it as "updated and saved" (tests 148 passed / 3 skipped)
- [x] Groq token-cost pass (2026-09-29): reply cap `max_completion_tokens=512`, compact model-facing `mitigate_overvoltage` copy (3,152 -> 906 bytes on the real 13-bus result), `get_all_bus_voltages` description + one `SYSTEM_PROMPT` line naming `summary.max_pu/min_pu`; the 429 policy and the `persistence` field were already shipped in ee34949 and were verified, not rebuilt (tests 158 -> 160 passed / 3 skipped)
- [x] Ollama model-selector poll moved off the GUI thread (commit 527f96a): the 1s /api/tags probe ran on the GUI thread and froze the window ~4.1s per tick while Ollama was down; now a ModelRefreshWorker QThread fetches and `_apply_model_names()` applies the result, with the probe joined from both closeEvent() and __del__ (tests 160 passed / 3 skipped)
- [x] Token-budget bundle COMPLETE + live-confirmed (commits d721fc7 code, c56a49f docs): persistence-honesty message shown correctly, multi-round loop confirmed across two more real turns, response length visibly shorter
- [x] Chitchat gate (2026-09-29): a pure greeting no longer forces the 5g grounding call — `is_chitchat_only()` added as a third branch of `_grounding_call()`, whole-message match only (a greeting glued to a real question still grounds), tools still offered in round 1 (tests 160 -> 222 passed / 3 skipped)
- [x] Groq-only forced-call removal (2026-09-29): new `app/groq_worker.py` holds `GroqAssistantWorker(AIAssistantWorker)` whose `_grounding_call()` always returns `None`, and the dock builds it when `provider == PROVIDER_GROQ` — so `how is the weather there` no longer gets an app-injected `load_solve_getvoltages` on Groq; Ollama/Gemini keep the forced call untouched (tests 222 -> 226 passed / 3 skipped)

## Current state (update at end of every session)
Last completed: **Prompt-cache visibility, Step 1 ONLY, is COMPLETE (code commit `bb770dc`).** The
whole cache/TPM question was investigated first and the deciding fact confirmed from Groq's CURRENT
docs: **cached tokens do not count towards rate limits** (stated on both the prompt-caching page and
the rate-limits page), so caching genuinely reduces TPM pressure rather than only cost and latency —
which is why Step 1 was worth doing. `call_groq` now reads `usage.prompt_tokens`,
`usage.prompt_tokens_details.cached_tokens`, `usage.prompt_time` and the
`x-ratelimit-remaining-tokens` header and reports them on the **existing `on_status` channel** — the
same plumbing the 429 retry already used, so no new UI surface, no new dependency, and
`response.json()` already had everything. `parse_groq_response`'s `(text, tool_calls)` contract is
**untouched**; this is additive measurement only. Nothing about tool disclosure, message ordering, the
tool loop, or the chitchat allowlist changed. Committed tests **233 passed / 3 skipped** (was 226,
+7), selfcheck PASS, `mcp_server` architecture guard grep clean.

Two unknowns from the investigation are now answerable from real use instead of being assumed: the
actual cache hit rate, and whether our prefix clears Groq's minimum cacheable size (the docs section
stating it never rendered across four fetch attempts — our prefix measures ≈1,421 tokens, which is
above OpenAI's and Anthropic's thresholds, but that is not Groq's number and was not verified).

**Step 3 is explicitly NOT done** — see the new section below. Do not let this get treated as
"handled".

Previous: **The Groq forced-call split is COMPLETE (code commit `40a90c0`).** The reported
bug — Groq, circuit loaded, `how is the weather there` produced a `load_solve_getvoltages` call and
an answer apologising for a call the model never made — is fixed FOR GROQ ONLY: `app/groq_worker.py`
holds `GroqAssistantWorker(AIAssistantWorker)` whose `_grounding_call()` always returns `None` (the
base contract's "nothing to ground"), and `_on_send_clicked()` builds that class when
`provider == PROVIDER_GROQ`. Everything else — multi-round loop, `TOOL_LOOP_POLICY` stop conditions,
`tool_call_id` matching, round-2 guard, transport — is inherited unchanged, so there is still ONE
loop and no second copy (AGENTS rule 1; the base module-level import would be circular, so the
subclass import sits at the construction site). Ollama and Gemini still run the base class with the
5g forced call, because under-calling was measured on local models while Groq's documented failure
is the opposite (`hi` → the model called `mitigate_overvoltage` first). Round 1 still offers the
full tool list, so a MODEL-initiated call is unaffected; what disappears is only the app's ability
to guarantee grounding for Groq — an ungrounded circuit question on Groq is now the model's choice.
Also shipped: the two `SYSTEM_PROMPT` chit-chat lines with the `converstational` → `conversational`
typo fixed (commit `7ea7591`). Committed tests **226 passed / 3 skipped**, selfcheck PASS,
`mcp_server` architecture guard grep clean. Live check (type the weather prompt on Groq) OPEN.

## Prompt-cache visibility 2026-09-29 — Step 1 only: measure the cache, change nothing

**Why this exists.** Groq's free tier caps us at **8K tokens per minute**, which is the constraint
behind the recurring 429s; the token-cost pass reduced per-request size but cannot make a multi-round
turn reliably fit. Groq caches an identical request prefix automatically, and our system prompt + 5
tool schemas + the two leading messages are byte-identical on every request in a conversation —
exactly the shape caching targets. Until now that was an **assumption**; this step makes it a
measurement.

**The deciding fact, from live docs (fetched 2026-09-29, not memory).** Cached tokens do **not** count
towards rate limits — stated on `console.groq.com/docs/prompt-caching` ("Cached tokens do not count
towards your rate limits", in both *How It Works* and the FAQ) and repeated as a standalone line on
the rate-limits page. So caching is a real reduction in TPM pressure, not just a cost/latency
discount. One caveat quoted from the same page: cached tokens are subtracted from limits *after*
processing, so a single very large cold request can still 429. Caching is automatic, cannot be
disabled, and needs no opt-in; `openai/gpt-oss-120b` (our `GROQ_MODEL`) is on the supported list, and
the docs name tool definitions and system prompts as cacheable prefix content — our exact shape.

- **What was added.** `tools/groq_utils.py::_usage_notice()` reads `usage.prompt_tokens`,
  `usage.prompt_tokens_details.cached_tokens`, `usage.prompt_time` and the
  `x-ratelimit-remaining-tokens` header; `call_groq` emits it on `on_status` **after** the 200 check
  and before parsing. No new UI surface, no new dependency, no new file. `parse_groq_response` still
  returns `(text, tool_calls)` and is not on the logging path at all.
- **A field name worth recording.** The real field is
  `usage.prompt_tokens_details.cached_tokens` — **not** `cachedInputTokens`, which is *Anthropic's*
  name. Getting it wrong would report a permanent, plausible-looking 0% and hide the very effect we
  are measuring, so `tests/test_groq_utils.py` pins the parse against the **literal usage block quoted
  in Groq's API reference** (`prompt_tokens: 4641`, `cached_tokens: 4608` → asserted 99%), not against
  my reading of the field name.
- **Degradation is deliberate.** A response with **no** `usage` block at all logs nothing (no empty
  chat line). A response with `usage` but **no** `prompt_tokens_details` — a full cache miss, or a
  shape we have not seen — still reports, saying `no cache data` rather than a misleading `0%`.
  Wrong types anywhere (`"many"`, `None`, a non-dict, a 0/0 division) yield a plain line, never an
  exception: this runs on the success path of every reply, so an unanticipated shape must cost a log
  line, not a failed turn.
- **Nothing else changed — deliberately.** No payload field, no message ordering, no tool disclosure
  (all 5 schemas still sent every request), no tool-selection or chitchat-allowlist behaviour, and no
  live/opt-in test. This is Step 1 of a plan, not the plan.
- **Tests 226 → 233 (+7)**, all hermetic. The docs-example parse, the missing-cache-block case, the
  malformed-usage sweep, the silent-no-usage case, the end-to-end `on_status` emission with the return
  contract asserted unchanged, `on_status=None` still working, and a regression that a 429 retry with
  a plain reply still logs **only** the pause line (so usage reporting did not make the existing
  rate-limit chat noisier).

**Step 3 — moving `build_session_context_message()` to the END of the message list — is NOT DONE and
is flagged only.** It is the obvious candidate if the measured hit rate turns out to be poor, because
that session-context message sits at **position 1, inside the cached prefix**, and it mutates on every
load/solve (`No circuit loaded` / `loaded but not solved` / `(solved) + name`), which invalidates
everything after it — Groq's own guidance is to put variable content at the end, precisely because
"if you put variable information at the beginning, even identical system instructions later in the
prompt won't benefit from caching". It was **not** done now because it needs measured data first, and
because it cuts against the 5g structural fix that was only just validated (that message exists so
the model cannot answer generically, and it is deliberately placed ahead of the conversation).
Reopening it is a deliberate decision, not a follow-up chore.

**What is still unknown, and Step 1 is what resolves it.** (a) The real cache hit rate in a normal
conversation — expected high on steady-state follow-ups and poor on load/solve transitions, but
unmeasured. (b) Whether our ≈1,421-token prefix clears Groq's **minimum cacheable size**: the docs
section stating it never rendered across four fetch attempts, and OpenAI's (1024) and Anthropic's
(1024/2048) thresholds are not Groq's numbers, so ours being above them proves nothing. (c) Whether
Groq serializes tool definitions before or after the system messages, which decides how much a
context-message change actually costs. All three are answered by one real conversation now, not by
more documentation reading.

## Groq splits off the forced grounding call 2026-09-29 — same loop, no app-forced tool call

**The reported bug.** Groq, circuit loaded, the user typed `how is the weather there` and got a
`load_solve_getvoltages` tool call — followed by an answer that *apologised for the call*. Three
reproductions (`hi how are you`, `how is the weather there`, `why did u call a tool…`) all showed
the same shape, and none of them matched `_CHITCHAT_ONLY`/`_DEFINITIONAL_MARKERS`. Reading settled
the mechanism: the call was made by the APP, in code — `_grounding_call()` fires at round 1 when the
model returns plain prose with a circuit loaded — and the model, receiving voltages it never asked
for, confabulated an explanation for having "called" a tool. The chitchat gate (`02251c6`) narrowed
the forced-call window but could not close it: a weather prompt is not chitchat and not
definitional, so it still grounded.

- **The fix is a subclass, not a branch.** `app/groq_worker.py` (new) holds
  `GroqAssistantWorker(AIAssistantWorker)` whose entire body is `_grounding_call()` returning
  `None` — the base contract's "nothing to ground" outcome, which makes `run()` fall through to the
  plain-text path. `_on_send_clicked()` builds it when `provider == PROVIDER_GROQ`, else the base
  class; the import sits at the construction site because a module-level one would be circular
  (`groq_worker` imports `ai_dock`). The multi-round loop, `TOOL_LOOP_POLICY` stop conditions,
  `tool_call_id` matching, round-2 guard and transport are inherited untouched — ONE loop, no
  second copy (AGENTS rule 1 / rule 4), so every future loop fix lands on Groq automatically.
- **Why Groq only, with the evidence.** The forced call is 5g's anti-under-calling countermeasure,
  measured on LOCAL models that return generic prose instead of calling (2/3 live gate cases).
  Groq's documented failure is the opposite: the `TOOL_LOOP_POLICY` comment records that a bare
  `hi` made the Groq model call `mitigate_overvoltage` FIRST and answer cleanly. Dropping the
  forcing for the provider that over-calls, while keeping it for the two that under-call, moves
  nothing measured.
- **What Groq loses, stated honestly.** The app-side *guarantee* of grounding: a circuit question
  the model chooses not to call now returns prose without real numbers. Round 1 still ships the
  full tool list (`tools_offered` is set before the loop and never touched here), so a
  model-initiated call is unaffected — the change removes only the app's contribution.
- **What did NOT change.** `tools/ollama_utils.py` (`plan_grounding_call`, `is_chitchat_only`,
  `is_definitional_question` — still live for Ollama/Gemini), Ollama and Gemini behaviour and all
  of their tests, and `SYSTEM_PROMPT` except the two user-written chit-chat lines (commit
  `7ea7591`, typo `converstational` → `conversational`).
- **Tests 222 → 226 (+4).** `tests/test_groq_worker.py` (new): Groq + loaded session + the weather
  prompt executes nothing, ends in one round, still offers the tools; the SAME prompt and session
  on the base class still executes `load_solve_getvoltages` with tools withdrawn for round 2; and
  two dock tests pin that `_on_send_clicked()` builds `GroqAssistantWorker` for Groq and the plain
  base class for Ollama (a correct subclass the dock never picks would be dead code).
  `tests/test_groq_multi_round.py::_worker()` now mirrors the dock's class choice. Selfcheck PASS,
  `mcp_server` architecture guard grep clean.
- **The falsification test, OPEN.** This change makes the earlier diagnosis testable: after the
  rebuild, type `how is the weather there` on Groq with a circuit loaded. If no tool call appears,
  the calls were the app's (as diagnosed). If one DOES appear, it is provably MODEL-initiated —
  the app's forcing is gone — and the fix moves to the model side: the `SYSTEM_PROMPT` lines just
  committed, or a chitchat blocker that refuses model-initiated calls.

## Chitchat gate 2026-09-29 — a pure greeting no longer forces a grounding call

**The cost, and what it was buying.** The observation above was measured, not speculated: with a
circuit loaded, `hi` deterministically produced a `load_solve_getvoltages` round trip — roughly 4K
tokens — for a message that contains no question. Under a free tier's 8K TPM that is not a rounding
error, and it was spent by the APP, not chosen by the model. The gate that skipped it was rejected
at the time on the grounds that it would weaken 5g's anti-under-calling property; this change
implements it in a form that cannot do that.

- **One branch, one decision point.** `is_chitchat_only()` (`tools/ollama_utils.py`) is consulted
  as the FIRST condition of `_grounding_call()` in `app/ai_dock.py`, before the definitional check.
  It does not live in `plan_grounding_call()` (which takes only a session and must stay pure) and
  not in `run()` (which already has one decision point for "does this turn get a forced call").
  Three-way flow, all returning `None` for distinct reasons: pure chitchat → skip; a definition was
  asked → skip and let the model answer generically; otherwise → ground.
- **Whole-message membership, never substring.** The message is lowercased, non-alphanumerics are
  replaced with spaces (so `thank-you` → `thank you`), whitespace is collapsed and stripped, and the
  RESULT must equal an entry in `_CHITCHAT_ONLY`. `"hi, are there violations"` normalizes to a
  different string and grounds. An input that normalizes to `""` (`"   "`, `"!!!"`) is never
  chitchat, so the default is always to ground. `yes`/`no`/`sure`/`hmm` are excluded deliberately —
  they are answers and requests, and grounding one is harmless.
- **Only the app's forced call is removed.** The check sits inside `if not detected_calls:` at
  round 1, so a model that calls a tool itself is never affected; `tools_offered` is set before the
  loop and nothing in this path touches it, so round 1 still goes out with the full tool list. The
  definitional branch, `MAX_TOOL_ROUNDS`, the Groq `multi_round` policy and `TOOL_LOOP_POLICY` are
  unchanged, and `SYSTEM_PROMPT` was deliberately not touched (the saving is in the tool result
  payload, not the prompt).
- **Ordering is a readability choice, stated as such.** `is_chitchat_only` runs first because exact
  membership is the stricter test and should decide first if the two lists ever grow into each
  other. Today they cannot both fire — no chitchat entry contains a definitional marker — and both
  return `None` anyway, so the order changes no observable behaviour. `test_chitchat_and_
  definitional_lists_are_disjoint` pins the premise instead of assuming it.
- **Growing the list later** follows the same discipline as `_DEFINITIONAL_MARKERS`: add a complete
  phrase only from a real phrasing, never a loose fragment, and the whole-message rule means a
  longer entry can never swallow a question (`"great, now fix it"` will not match `"great"`).

**Tests 160 → 222 (+62).** `tests/test_ollama_utils.py` +58 (21 greetings, 9 greeting-plus-content
adversarial cases, 11 non-greetings including `yes`/`no`/`sure`, 10 case/whitespace/punctuation
variants, 5 empty/punctuation-only, the fixed-point property of the entry list, and the
disjointness pin). `tests/test_ai_dock_round2_guard.py` +4, using a `_SessionStub` with
`is_loaded = True` (same double idiom as `test_live_refresh.py`'s `_StubSession`, which avoids
duplicating `_MINIMAL_DSS` into a second test module) and `_worker()` extended with defaulted
`prompt=`/`session=` kwargs so its four existing call sites are unchanged: `"hi"` executes nothing
and still offers the tools in round 1; `"hi, are there voltage violations"` still executes
`load_solve_getvoltages` with the tools withdrawn for round 2; the definitional branch is unchanged;
and an ordinary data question with a loaded circuit still grounds. Selfcheck PASS, `mcp_server`
architecture guard grep clean. **No live test was needed — this is deterministic text routing, and
the live gate in `tests/test_free_typed_prompts.py` is unaffected because `_last_user_text()`
returns the LAST user message, which in that conversation is the follow-up question, not `hi`.**

- **The reported failure, reproduced live:** `User: fix the overvoltage problem` →
  `get_all_bus_voltages(max_buses=50) ok` → `Error: Groq API error (400): Tool choice is none, but
  model called a tool`. A dead turn: the tool ran, then the user's question was never answered.
- **Why it happened.** The model read the voltages (a natural first move for "fix…"), got a table of
  numbers with no conclusion, and was about to call `mitigate_overvoltage` — the correct next step.
  Round 2 had the tools withdrawn, so that call became a 400. **The model was not misbehaving; it
  was caught mid-task.** Proof it is not random: the very next turn in the same session typed `hi`,
  the model called `mitigate_overvoltage` FIRST, had a complete result, and narrated it cleanly
  (rg60 → 1.0498 pu, taps 8/5/8, zero violations). Round 2 works fine on Groq when the model does
  not try to call a tool; the only broken thing was the no-second-call constraint.
- **TWO EARLIER DIAGNOSES WERE WRONG, and the second one shipped.** (1) The original code sent
  `tool_choice: "none"`, documented as a "stronger guarantee"; the first live 400 was blamed on it.
  (2) That was fixed by removing `tool_choice` entirely (round 2 sends only `{model, messages}`,
  "Gemini parity"), plus a shared round-2 guard. **The user then hit the identical 400 from the new
  build.** Stale binary ruled out with evidence: `tools/groq_utils.py` modified 02:45:28, frozen exe
  built 03:33:03, installed exe SHA256 byte-identical to `dist`, app process started 03:42:46 (after
  both), and a repo-wide grep found `tool_choice` only in docstrings/comments/tests — never in
  payload code. **The real mechanism, from Groq's own API reference: "none is the default when no
  functions are present."** Omitting `tools` and sending `tool_choice:"none"` produce the SAME
  server-side state, so that "fix" changed nothing observable. A fix that only makes a precondition
  *visible* rather than *absent* is not a fix.
- **Why a cap existed at all, and why it was too blunt.** An unbounded loop was already built and
  tested here: `MAX_TOOL_CALLS = 10`, and `docs/PROGRESS.md` records that `llama3.1:8b` "calls
  `get_all_bus_voltages` again and again until MAX_TOOL_CALLS=10 is exhausted, and returns an empty
  final answer." The one-round cap was the response — but the same file's comment over-generalised,
  concluding "the LLM cannot be trusted to decide *when to stop*". The `hi` turn disproves that: that
  model stopped perfectly on its own. **The cap punished work as hard as it punished looping.**
- **The fix (`app/ai_dock.py`, ONE loop + a per-provider policy record — not two loops).** `Groq`
  gets `multi_round: True`; Ollama and Gemini keep `MAX_TOOL_ROUNDS = 1` untouched, which is what
  makes this safe for the `llama3.1:8b` case that motivated the cap. The model keeps the tools and
  the app only steps in on a **lack of progress**:
  | model behaviour | app response |
  |---|---|
  | calls a tool | run it, offer tools again, keep going |
  | repeats the IMMEDIATELY PRECEDING call (same tool AND same args) | withdraw tools → prose |
  | a tool returned `ok=False` | withdraw tools → prose |
  | progressing normally | nothing; it ends when it answers in prose |
  | 8 calls, or 5 minutes (liveness floors, not budgets) | withdraw tools → answer from findings |

  Consecutive-only on purpose: read → fix → re-read-to-verify is legitimate progress. Every stop flips
  the EXISTING tools-withdrawn flag, so the turn ends through the round-2 guard every provider already
  used — no second ending path. `MAX_TOOL_CALLS_PER_TURN = 8` / `TURN_TIME_BUDGET_S = 300.0` live in
  `tools/ollama_utils.py` beside the constant they replace. The 5g **grounding** path also keeps the
  tools under this policy: the app grounded the turn, but the model has just been handed the voltages
  and may legitimately want to act on them — withdrawing there is the exact 400 this fixes.
- **`tool_call_id` is now REQUIRED, not just tested.** `_build_messages()` used to match tool results
  to calls by `pending.pop(0)`, which its own docstring admitted was exact only "because 5g permits
  one tool call per turn" — an assumption the multi-round loop removes. The loop now records the id the
  API returned on the assistant turn, `_run_tool` pins each result to it, and matching is by id
  (positional is a last-resort fallback). `parallel_tool_calls: false` is sent on both rounds so one
  response carries one call. Harmony 400s on a mismatched or unnamed tool message, and has done so in
  this codebase before.
- **`GroqToolUseError` backstop kept** (a `GroqError` subclass, so every existing handler still works).
  Matched on the structured `error.code == "tool_use_failed"` first, message text only as fallback, so
  an unrelated 400 is never mislabelled. In a tools-withdrawn round it is reported as the tool-shaped
  round it effectively is (the guard then nudges); **in round 1 the tools WERE offered, so it stays a
  genuine error.** With multi-round in place this becomes rare, not unreachable.
- **Tool documentation instead of intent classification** (`mcp_server/server.py`, schema regenerated
  with `python -m mcp_server --dump-schemas`, never hand-edited): `mitigate_overvoltage` now says it
  "takes its own full-circuit baseline first, so call it directly — no prior voltage read is needed".
  **No keyword/word-list logic anywhere** — a word list rots the moment a second repair skill exists.
- **Token measurement (reported, no behaviour change).** The `mitigate_overvoltage` result as sent to
  the model is **3,344 chars ≈ 836 tokens**; the whole round-2 request body is 6,216 chars ≈ 1,554
  tokens, so the result is ~54% of it (system prompt alone ≈ 459 tokens; `get_all_bus_voltages(50)` ≈
  139 tokens for comparison). Breakdown: `data.after` ~211 tok, `data.before` ~226 tok,
  `data.evaluation_trace` ~163 tok, the rest small. **Under the 2–3k threshold, so a trimmed
  model-facing copy is NOT needed now** — the full trace costs little and is worth keeping for the UI
  and future work-animation. Revisit only if a result grows materially.
   **SUPERSEDED 2026-09-29:** the trimmed model-facing copy WAS implemented, on a corrected
   diagnosis (the fixed per-request overhead, paid once per remaining round, is the binding
   cost) rather than on the trigger written here. The measurement above still stands as a
   measurement; only the conclusion changed - see "Groq token-cost pass 2026-09-29".
- **Tests: 126 → 142 (+16).** New `tests/test_groq_multi_round.py` (10): read → fix → prose in ONE
  turn with tools offered every round; the consecutive-repeat stop; same tool with DIFFERENT args
  still allowed (read → fix → re-read); tool-failure stop; call ceiling; time ceiling (injected
  clock); a stopped turn never leaks a raw provider string; and explicit regressions that **Ollama and
  Gemini are unchanged** (one tool round, then tools withdrawn). `tests/test_groq_utils.py` (+6):
  `parallel_tool_calls` on both rounds, a three-round history where every result matches its own call
  and is named, a two-call assistant turn with deliberately REVERSED results (breaks anything matching
  by position), and three `GroqToolUseError` tests including "an unrelated 400 must NOT be
  mislabelled". Two guard tests moved to the single-round provider on purpose: with Groq multi-round
  the tools are no longer withdrawn, so those scripts would now (correctly) hit the repeat detector.
- **Live falsification test PENDING — this is a hypothesis, not a proven repair.** The previous fix
  shipped with high confidence and did not work, so treat this one the same way. Requires: RELOAD the
  13-bus (rg60 back to 1.056 pu — after a successful mitigation there is nothing left to fix and the
  test proves nothing), start a NEW chat, then send exactly `fix the overvoltage problem`. PASS = a
  single turn that runs its tools and ends in a prose summary with no 400. Report tool sequence, round
  count and wall-clock. **If it fails, STOP and report the raw evidence — do not stack another
  speculative fix.**

## Groq token-cost pass 2026-09-29 - what was cut, and what no free model can fix

Requested as four fixes plus a documentation-only correctness fix. **Two of the four were already
implemented and tested** (`ee34949`), established by reading the code and running the existing
tests rather than by taking the report on trust: `tools/groq_utils.py` already retries a 429 once
when the wait is at most 15s, shows the status line in chat, never renders the organization id or
the token ledger, and `core/skills/overvoltage_mitigation.py` already returns `persistence`
whenever `circuit_modified` is true, with the MCP description saying the same. **They were NOT
re-implemented.** A fifth item, the cryptominer seen at
`%LOCALAPPDATA%\Updates\WindowsService.exe` (PID 5208), is deprioritized by the user and is
unrelated to the assistant.

The three changes that were actually needed:

1. **Reply cap (`tools/groq_utils.py`).** `max_completion_tokens = 512`; unset, Groq applied its
   own 1024. This matters because generated tokens are charged to the SAME 8K-per-minute budget
   the request draws from, so the default was spending headroom a multi-step turn needs. 512
   mirrors `tools/ollama_utils.DEFAULT_NUM_PREDICT` and the longest real answer on record is 101
   tokens, so nothing is truncated. A reply cap costs nothing per request.
2. **Compact model-facing result (`core/skills/overvoltage_mitigation.model_facing_result`).**
   Every tool message is re-sent on every later round, and a mitigation result is dominated by
   `evaluation_trace` (every candidate tried, with its gate verdict, ~163 tokens) plus two whole
   per-bus maps. Measured on the real 13-bus result: **3,152 -> 906 bytes (~71% smaller)**. The
   compact copy is derived by OMISSION (`evaluation_trace`, `strategies`, `buses`), so a small
   field added later flows through by itself and there is no second schema to keep in step. The
   FULL record is unchanged for the GUI/tool-call panel and for the loop's stop rules: the dock
   trims only the string it puts in the transcript (`_model_facing_content`), and the source dict
   is never mutated (pinned by test).
3. **Voltage ambiguity, docs-only text (`mcp_server/server.py`, one line in `SYSTEM_PROMPT`).** The
   live "highest bus voltage 1.0311 pu" answer came from ranking the per-bus `buses` map - one
   UNLABELLED display value per bus, min or max by priority (`core/models.py`) - so it was
   ambiguous output, not a wrong number. `get_all_bus_voltages` now says to read `summary.max_pu`
   with `summary.max_bus`, and `summary.min_pu` with `summary.min_bus`, for highest/lowest
   questions and never to rank the map; `SYSTEM_PROMPT` carries only the general form of that rule
   next to the existing tool-reading sentence, so the specific instruction lives in one place.
   Cost: the description grows 74 -> 366 chars (~73 tokens per request). The map SHAPE is
   deliberately NOT restructured - a labelled-object `buses` map would add ~150 tokens to EVERY
   request. `docs/mcp_schemas.json` regenerated via `python -m mcp_server --dump-schemas`.

### The honest structural finding

Even with all three changes, **every free Groq model shares the same 8K-tokens-per-minute
ceiling**, so occasional throttling on a multi-round turn is EXPECTED behaviour, not a bug to
keep chasing without a plan change (paid tier, or a materially smaller prompt/schema set). The
fixed per-request overhead measured here:

| piece | size |
|---|---|
| tool schemas, re-offered every round | the largest single piece (5 tools; `mitigate_overvoltage`
  589 chars, `get_all_bus_voltages` 366, `load_solve_getvoltages` 141) |
| `SYSTEM_PROMPT` | ~459 tokens |
| live session-context message + conversation history | grows with the turn |
| the mitigation tool result | 3,152 -> **906 bytes** with this change |

That is roughly **1,100-2,300 tokens of fixed overhead per request** depending on the real
tokenizer density (chars/4 is an estimate - no real tokenizer was run), and a 3-round turn pays
it three times. `reasoning_effort` was NOT touched, the prompt was NOT shortened, `buses` was NOT
restructured, and no paid/dev-tier work or key was added anywhere in code or docs.

Tests 148 -> 160 committed (+12): `tests/test_model_facing_result.py` (7 - the compact shape, the
parity property that every narrated number equals the record, the size drop, derivation-by-
omission, the dry-run fields, and the dock boundary where the model copy is trimmed but the GUI
copy and the return value are not), `test_groq_utils` +1 (the cap, in both rounds),
`test_mcp_tools` +2 (the live tool description names the summary extremes; the description change
leaves the returned data shape exactly as it was), and `test_ai_dock_model_selector` +2 (the poll
tick does not block the GUI thread; destroying the dock without close() still joins the probe) for
the off-GUI-thread poll fix in `527f96a`. Selfcheck PASS; `mcp_server` architecture guard grep
clean.

## Live test pass 2026-09-28 (three providers) — results and two fixes

**Results: Groq 3/3 PASS, Gemini PASS, Ollama PASS (slow).** But the three Groq passes were all
SINGLE-TOOL turns, so **the multi-round path is still not live-exercised** — the falsification test
above stays open for exactly that reason. Ollama took 4–5 minutes per turn on loaded RAM
(RAM-bound, not a defect; parked as a known condition).

- **Dashboard finding — TPM is the binding limit, and it is close.** ~4K tokens for a single-tool
  Groq turn; ~3.7K per request with tools on offer. Against the free tier's 8K TPM that is thin
  headroom, so a genuinely multi-step turn (read → fix → prose) is what tips it over: the 429s are
  a budget symptom, not a payload bug. The multi-round loop cannot be validated on the free tier
  without a paid tier or deliberate token reduction. **Token-reduction proposals were
  investigated and NOT implemented at the time** (prompt/schema trimming, a model-facing
  trimmed result, `reasoning_effort: "low"`, a `max_completion_tokens` cap). **Two of them
  were implemented on 2026-09-29** - the cap and the model-facing trimmed result - see "Groq
  token-cost pass 2026-09-29" above. Prompt/schema trimming and `reasoning_effort` remain NOT
  implemented, and the 8K-TPM ceiling remains the structural limit on every free model.
- **429 handling (fixed, `tools/groq_utils.py`).** Live: a raw `Groq API error (429): Rate limit
  reached ... TPM: Limit 8000, Used 4556, Requested 3731. Please try again in 2.15s` was rendered
  into chat, printing the organization id and an internal token ledger at the user and discarding a
  2.15 s wait that would almost certainly have succeeded. Now: a 429 whose wait is at most 15 s is
  slept through and the SAME request is sent once more, with a visible status line in chat
  ("Rate limited by Groq, retrying in 2s"). Only the request repeats — the payload was already
  built, so no tool re-executes and the dock's loop never sees an extra round, which is what keeps a
  429 from being counted as a tool failure. A longer wait, or a second 429, becomes one short clean
  sentence, built locally rather than reused from `_error_summary`, so the org id and the ledger can
  never reach the chat view. The API key is still header-only. The retry-after header is
  authoritative, Groq's own "try again in 2.15s" phrasing is the fallback, and `sleep` is injected
  so tests never actually wait. 5 new tests: 429→success, header beats body, 429 twice → clean
  message, long wait → no sleep at all, and the 15 s boundary itself.
- **Persistence honesty (fixed, `core/skills/overvoltage_mitigation.py`).** Live: a model narrated
  a mitigation as "The circuit has been updated and saved". That is false — the skill edits only
  the in-memory engine and writes nothing to disk. `mitigate_overvoltage` now returns a
  `persistence` field whenever `circuit_modified` is true, stating that the change is live-session
  only, that the `.dss` is unchanged, and that reloading restores the original; the MCP tool
  description says the same, so the instruction reaches the model even before the tool runs.
  `docs/mcp_schemas.json` regenerated with `python -m mcp_server --dump-schemas` (never
  hand-edited). A plain fact — no keyword or word-list logic, the same reasoning that made 5g a
  detector rather than a prompt. Verified rather than asserted: a new test hashes the `.dss` before
  and after an applied fix (byte-identical) and reloads into a fresh session (original taps
  restored).
- **Bare `hi` triggered `load_solve_getvoltages` — and it was the APP, not the model (RESOLVED
  2026-09-29).** `is_definitional_question("hi")` is False, so with a circuit loaded
  `plan_grounding_call()` deterministically returned `load_solve_getvoltages` (same for `hello`,
  `hey`): the model was never asked. That was 5g working as designed — the app decides *whether* to
  call, the model only decides which — but a greeting costing ~4K tokens is wrong, and the concern
  recorded here was that skipping it "would weaken the anti-under-calling property the 5g gate
  earned." **Resolved by `is_chitchat_only()` rather than left alone.** The concern was about a
  SUBSTRING test, and the implementation is not one: membership is checked over the ENTIRE
  normalized message, so `"hi, are there violations"` and `"ok, run the power flow"` still ground,
  `""` never skips, and every message containing a question reaches the gate unchanged. Skipping
  also removes only the *app's* forced call — round 1 still offers the full tool list, so the
  model's own call is untouched. Pinned both ways: 58 parametrized pure-gate cases (greetings,
  greeting-plus-content adversarial cases, non-greetings like `yes`/`no`/`sure`, normalization
  variants, empty input) plus 4 worker-level tests on a loaded-circuit stub — `"hi"` executes
  nothing while `dispatched[0][1] is True`, `"hi, are there voltage violations"` still executes
  `load_solve_getvoltages` with the tools withdrawn in round 2. The definitional markers and the
  chitchat list are proved disjoint by `test_chitchat_and_definitional_lists_are_disjoint`.
- **Open observation: "highest bus voltage 1.0311 pu" was ambiguous output, not a misread.** The
  raw payload was min_pu 0.9608@611, max_pu 1.056@rg60; 1.0311 is rg60's per-phase minimum. The
  per-bus `buses` map is a flat `bus_name → ONE number` and that number is `voltage_pu_display`,
  chosen by priority (undervoltage → min, else overvoltage → max, else worst scalar,
  `core/models.py:41-46`) with nothing labelling which. `summary` is unambiguous; the map is not.
  Candidate fix (label the value, or tell the model to read `summary.max_pu`) NOT applied — it
  costs tokens and is a correctness/budget trade to decide deliberately.

**Tests: 142 → 148 (+6).** Selfcheck PASS, mcp_server architecture guard clean.

- **The gap (display side only — the skill was already in-memory).** The skill mutates only the
  live OpenDSS engine (RegControl taps/enabled, `New Reactor`, capacitor edits — no file writes),
  but nothing ever re-read it for display: element properties are extracted only at load
  (`core/loader.py`), `solve()` refreshes buses/solution only, the dock's `circuit_state_changed`
  omitted BOTH `mitigate_overvoltage` and `load_solve_getvoltages` (pre-existing gap: an AI-driven
  load through the combo tool never refreshed the diagram/tree either), and
  `InspectorDock.set_data` never re-showed the open selection — it kept showing the load-time
  `ElementInfo` snapshot object.
- **Core (one implementation, AGENTS rule 1/2).** `core/loader.refresh_from_engine(data)` is now
  the single "snapshot from engine" routine — no compile, no file read — and `load_circuit()`'s
  old inline extraction tail was folded into it rather than duplicated. The new lock-protected
  `CircuitSession.refresh_snapshot()` calls it after a mutation.
- **Dock (`app/ai_dock._run_tool`).** After a successful `mitigate_overvoltage` with
  `circuit_modified`, the worker calls `refresh_snapshot()` FIRST, then emits
  `circuit_state_changed` (dry-run/unresolved: neither — nothing changed). The emit set is now
  load_circuit / load_solve_getvoltages / solve_powerflow / mitigate_overvoltage; read-only tools
  (`get_all_bus_voltages`) never signal.
- **Main window.** `_on_ai_circuit_state_changed` gained the combo-tool and mitigation branches;
  post-tool branches go through one renderer, `_refresh_from_session(fit=False)` — scene, tree,
  inspector, search, summary plus the converge labels (extracted from `_on_circuit_solved` into
  `_update_solve_labels`). `fit=False` keeps the user's zoom (a value change must not re-frame the
  view); the load branch keeps today's behavior. Note: `_refresh_from_session` existed before but
  had **no callers** — it is now the live render path.
- **Inspector.** `set_data` re-resolves the selected element/bus in the fresh snapshot and
  re-shows it, so `Taps` / `TapNum` / `Enabled` / capacitor `kvar` rows update in place with no
  re-click. Default-visible rows cover the story (Transformer `Taps` is essential; `TapNum` sits
  behind "Show Hidden" — same as before).
- **Element tree.** `set_data` carries the user's show/hide checkboxes across rebuilds (the
  refresh is far more frequent now); brand-new elements (the reactor) default visible and class
  rows show the correct tri-state.
- **Tests (5 new, `tests/test_live_refresh.py`).** (1) `refresh_snapshot` sees a tap change AND a
  new reactor while the .dss file stays byte-identical (the in-memory-only contract); (2) the
  worker signals all four mutating tools — regression for the combo gap — and re-extracts only
  when `circuit_modified`; (3) the inspector table updates without a re-click; (4) tree hide
  choices survive a refresh; (5) full offscreen `MainWindow` mitigation-handler test (the live
  user story: change a tap in memory → the GUI shows it). **126 passed / 3 skipped;
  selfcheck PASS.**
- **Live check still to do with the rebuilt exe** (joins the 3-provider AI verification below):
  run "fix the overvoltage..." and watch the Inspector's transformer `Taps` row and the element
  tree change with no re-click; then reload the file and confirm the original values come back
  (proves the disk file was never written).

Last completed before that: **Groq round-2 live 400 (`tool_use_failed`) root-caused and fixed — round 2 now omits
`tools` only (Gemini-parity mechanism, no `tool_choice` ever), plus a provider-agnostic round-2 guard
in the shared worker loop; tests 121 passed / 3 skipped, selfcheck PASS. Live 3-provider
re-verification against this NEW code is still open (below).**

- **The live bug (real Groq key, real prompt "fix the overvoltage and then tell me results").**
  Round 1 worked — `mitigate_overvoltage` executed and the tool result came back — but round 2 died
  with `Groq API error (400): ... code: tool_use_failed`: the request carried
  `tool_choice: "none"` while `openai/gpt-oss-120b` still emitted a tool call, and Groq rejects the
  generation instead of coercing it to text. The user saw the error instead of the prose summary.
  (Externally corroborated: zeroclaw #970, OpenHands #11725, Groq community threads.)
- **Root cause was our own "stronger guarantee".** `build_groq_payload()` set
  `tool_choice: "none"` in round 2, documented at the time as a stronger, explicit guarantee than
  Gemini's implicit omission. The live 400 disproved it: it converts a model quirk into a hard
  request failure.
- **Fix 1 — payload (`tools/groq_utils.py`).** Round 2 omits the `tools` field and sends no
  `tool_choice` at all — byte-for-byte Gemini's mechanism (`build_gemini_payload`), so both cloud
  providers share one round-2 mechanism. The disproven docstring/comment claims were rewritten.
- **Fix 2 — shared round-2 guard (`app/ai_dock.py`, provider-agnostic — AGENTS.md rule 1).**
  Omitting `tool_choice` alone would have converted the hard 400 into a *silent empty answer*: both
  transports used to mask round-2 tool calls, so a tool-shaped reply left empty content that got
  appended as the answer. Both transports now report calls unconditionally, and
  `AIAssistantWorker.run()` checks the answering round BEFORE the tool-execution branch:
  - prose (non-empty text, no stray calls) → normal final answer; the guard is a no-op;
  - tool-call-shaped or empty → ONE retry with `ROUND2_NUDGE` appended as an extra system turn
    (never persisted into the conversation);
  - still no usable text → `ROUND2_NO_ANSWER_ERROR` through the ordinary `error` signal — the same
    display path every provider failure uses. Never an empty `turn_completed`, never an API key.
  Stray round-2 calls can never reach `_run_tool`, so 5g's one-tool-bearing-round invariant holds.
  `MAX_TOOL_ROUNDS` is untouched — deferred, see Notes. The provider branch was factored into
  `_dispatch_round()` so the main loop and the retry share one implementation.
- **SYSTEM_PROMPT (one line, shared by all providers + the benchmark):** a completed tool call's
  result is already verified and complete — summarize it directly instead of re-checking it, which
  reduces the number of unneeded second calls at the source.
- **Tests.** `test_round_two_forces_text_only` reworked: round 2 must contain NO `tool_choice` key
  at all (the live-400 regression is in the docstring). New `tests/test_ai_dock_round2_guard.py`
  (4 hermetic tests driving the real `run()` with scripted dispatch): (a) Ollama round-2 prose is a
  guard no-op — exactly 2 dispatches, no nudge, no error (the explicit no-op regression); (b)
  tool-shaped round 2 → nudge retry → prose, nudge only in the retry request, only the round-1 tool
  executes; (c) double failure → `ROUND2_NO_ANSWER_ERROR`, no `turn_completed`, fake key absent from
  the message; (d) empty round 2 without calls → same guard path. **121 passed / 3 skipped;
  selfcheck PASS.**
- **OPEN — live re-verification against this NEW code for all three providers** (the shared worker
  loop itself changed: transports un-masked, guard inserted before the tool branch, so every earlier
  live note describes the OLD code). Same prompt each time: "fix the overvoltage and then tell me
  results". Record REAL observed output, not pass/fail:
  1. **Groq** — expect `mitigate_overvoltage` to execute and round 2 to return a real prose summary,
     no 400;
  2. **Gemini** — expect the same clean prose summary (guard a genuine no-op on the new code);
  3. **Ollama** — confirm the turn completes in roughly the same wall-clock as before (the guard
     should never fire: `tools=[]` structurally prevents a tool call); if it DOES fire for any
     reason, report the actual added delay honestly rather than just "retry succeeded".

Before that: **Overvoltage mitigation skill COMPLETE — `mitigate_overvoltage` (regulator taps ->
shunt reactor -> capacitor ladder under a whole-circuit safety gate) implemented in `core/skills/`,
MCP-wired, schema regenerated, live-verified on the IEEE 13-bus; tests 117 passed / 3 skipped,
selfcheck PASS.**

- **What ships:** `core/skills/overvoltage_mitigation.py` (the strategy ladder + a structured
  evaluation trace + honest status codes: success / unresolved / request_error / no_voltage_base)
  and engine primitives in `core/session.py` (control mode get/set, regulator freeze/list/taps/
  enabled, capacitor list/state, ensure/set reactor, reactive scale, bus voltage snapshot, Thevenin
  impedance) — the skill holds the only copy of the mitigation logic (rule 1); MCP gets the
  `mitigate_overvoltage` handler + 5th tool registration + regenerated `docs/mcp_schemas.json`; the
  dock gets the dispatch branch (with string-bool coercion), the SYSTEM_PROMPT sentence and the
  updated unknown-tool list. `mcp_server` still has no opendssdirect/PySide6/print/voltage literals
  (rule-3 grep clean).
- **Verified live on the real 13-bus** with `tools/verify_overvoltage_skill.py` (exit 0, all three
  checks PASS): baseline max 1.0560 pu @ rg60 / min 0.9608 @ 611 / 1 violation -> **tap rung wins
  with delta = -1 (reg1 9->8, reg2 6->5, reg3 9->8)** -> max **1.0498 @ rg60**, min **0.9538 @ 611**,
  **0 violations**, byte-identical voltages after a later independent solve. The dry run ran first:
  `revert_verified=True`, circuit untouched.
- **Tap lock = Option 3, and why not vreg:** after a tap rung the skill restores the captured
  `controlmode` and leaves each touched `RegControl enabled=no`, so later solves cannot undo the
  taps. Replacing the RegControl with a plain `vreg` would change what the model *is* rather than
  freeze it; `enabled=no` keeps the device present, listed and inspectable — which is why
  regulators reporting `enabled=false` after success is the intended, reported state (the
  persistence test pins it: taps stay 8/5/8 and `enabled is False` after a separate solve).
  Related engine fact: OpenDSS has no Delete command, so rejected reactors persist *disabled*
  (`ensure_reactor` is idempotent).
- **Real physical finding — rg60 is too stiff for a reactor (re-measured live this session, and the
  trace reports it as `bus_too_stiff_for_reactor` with the numbers, not a generic gate failure).**
  X_th = **0.001611 ohm** at rg60; the closed form `Q = dV*3*V_LN^2/X_th` needs **118,666 kvar** for
  the 0.0110 pu correction while the circuit-reactive ladder is bounded at **8,408 kvar** (2,102 kvar
  scale x 4). Frozen open-loop, the largest in-bound rung (8,408 kvar) moves rg60 by only
  **0.00083 pu** (1.05605 -> 1.05521 — still a violation) and costs the tail bus (611: 0.9608 ->
  0.9599). So Strategy 2 structurally CANNOT fix rg60 at any practical size, and Strategy 1 (tap
  adjustment) is the physically correct tool there; Strategy 2 remains valid where X_th is ordinary
  (the synthetic no-regulator feeder: X_th = 0.4988 ohm, closed form 237 kvar, the 225 kvar ladder
  rung lands b1 at 1.0448 and is kept).
- **Tests (5, `tests/test_overvoltage_skill.py`):** 13-bus success + trace shape; MCP-path
  persistence across a later solve; dry-run revert; unresolvable trade-off (SynthA: every tap and
  reactor candidate fixes one bus and breaks the tail bus -> `unresolved`, circuit left
  byte-identical, strategy rows rejected/not_applicable); no-regulator shunt-reactor fallback
  (SynthB: Strategy 2 succeeds, tap row `not_applicable`, Strategy 3 never runs). Live-checked
  separately: unknown bus -> `ok=False` with hint, unloaded/not-solved preconditions, and the
  `no_voltage_base` guard (a circuit without `VoltageBases` would report volts as pu).

Even earlier: **Groq no longer 400s on a tool result — the harmony-required `name` is now always sent.**

- **The bug, and it was not the API key.** A prompt as simple as `hi` failed on Groq with
  `Groq API error (400): failed to template request: failed to render tokenized output: failed to
  render tokens with harmony: HarmonyError: EncodingError: Message=render failed: Tools should have
  a name!`, immediately after the grounding tool reported `-> load_solve_getvoltages() ok`. The key
  was fine; the request shape was not.
- **Root cause.** Groq serves `openai/gpt-oss-120b` through OpenAI's *harmony* renderer. For a
  message with `role: "tool"`, harmony renders the author's name as the message header and
  `anyhow::bail!`s with `Tools should have a name!` when it is absent (openai/harmony,
  `src/encoding.rs`, `render_conversation` — the same failure vLLM users hit as
  openai-agents-python issue #1605). The OpenAI tool-message shape has **no** `name` field at all,
  so nothing in the request forces it, and `_build_messages()` was not sending one.
- **Why it fired on the first prompt.** The reproducing shape is 5g's grounding path, not a
  model-called tool call: the app appends an assistant turn with *no* `tool_calls`, then the tool
  result. The result therefore has no assistant tool call to inherit a name from — and
  `_build_messages()` emitted `{"role": "tool", "tool_call_id": ...}` with no name, which harmony
  rejects. So the fallback is a live path, not a defensive one.
- **The fix** (all in `tools/groq_utils.py::_build_messages`, no new dependency, no second copy of
  anything — AGENTS.md rule 1):
  - assistant `tool_calls` now record `call_names[call_id]`, so a tool message can be named from the
    call it answers, and a nameless function no longer serialises as `"name": ""`;
  - every `role: "tool"` message carries `"name"`, resolved as the dock's `tool_name` → the name of
    the tool call it answers → `FALLBACK_TOOL_NAME` (`"tool"`). The last step guarantees the field is
    never absent and never empty, which is exactly harmony's failing condition.
  - Sending the extra field is safe: OpenAI-compatible servers ignore unknown keys on a tool
    message, and it is what vLLM's `harmony_utils.py` does (mapping `tool_call_id` back to a name).
- **Tests.** `tests/test_groq_utils.py::test_every_tool_message_carries_a_name_for_harmony` pins both
  the grounding shape and the nameless fallback; the existing round-trip test now also asserts
  `result["name"] == "solve_powerflow"`. Verified the built payload directly: the grounding path emits
  `{"role": "tool", "tool_call_id": "call_0", "name": "load_solve_getvoltages", "content": ...}`.
  112 passed / 3 skipped. Selfcheck PASS.
- **Not done, deliberately:** no live Groq re-verification was run (no key available here), so this
  is hermetically verified only — same caveat already recorded for the Groq scaffold. If a live call
  ever returns this again, the payload is now the place to look first.

### Previous state
Last completed: **API keys are now entered once and persist — and the dock header got simpler as a result.**
- **Key entry moved out of the dock (Option A).** The two masked `QLineEdit` key fields were removed from the AI
  dock header. The single entry point is now **Options -> Edit API Keys...** (Ctrl+K), backed by
  `app/api_key_dialog.py`. One owner for key entry (AGENTS.md rule 1) is what stops the header and the dialog
  from drifting apart. The dialog prefills the stored values, has a "Show keys" toggle to confirm a paste, and
  a Reset button that empties both fields (the only way to forget a persisted key).
- **Persistence.** Keys are stored in the app's already-existing `QSettings("GridOrch", "CircuitViewer")` under
  `apiKeys/gemini` and `apiKeys/groq`. On Windows that is `HKCU\Software\GridOrch\CircuitViewer` — per-user
  registry, NOT a file in the repo. Verified a real QSettings round-trip in a throwaway scope so no test key
  was ever written to the real settings. `MainWindow` loads them into the dock at startup
  (`_load_cloud_keys` / `AIDock.set_cloud_keys`) and pushes updates immediately on Save, so the next prompt
  works without a restart. `AIDock.closeEvent` clears only its in-memory copy; the persisted values are left
  alone deliberately.
- **Security trade-off, stated plainly.** QSettings stores values unencrypted — any process running as the same
  Windows user can read them. This is the same trade-off VS Code makes for settings/tokens and is fine for a
  single-user desktop dev tool, but it is NOT suitable for a shared or multi-user machine. The dialog says so
  on screen. Keys are still never printed, logged, put in an exception message, or written into the source
  tree; the only writes are the two `setValue` calls, and the key-leak grep is clean.
- **Model dropdown now hides for cloud providers.** Selecting Gemini or Groq hides the "Model:" label and the
  local model combo, since each cloud provider has exactly one hardcoded model and listing local qwen/llama
  models implies a choice that does not exist. The combo is only HIDDEN, never cleared — `MainWindow.closeEvent`
  calls `selected_model()` for the Ollama keep_alive unload, which must keep working regardless of the last
  provider used. A test pins that.
- **Test-harness note.** `tests/test_gui_lifecycle.py`'s `_MemorySettings.value()` does not accept QSettings'
  `type=` keyword, so `_load_cloud_keys()` deliberately uses the plain `value(key, default)` form and coerces
  with `str()`. The stub in `tests/test_api_key_settings.py` uses a CLASS-LEVEL store, because a per-instance
  dict would make a "restart" start empty and silently hide a broken persistence path.
- Tests: 111 passed, 3 skipped. Selfcheck PASS. mcp_server architecture guard clean.

### Previous state (older)
- **Models/endpoints, verified against live provider docs on 2026-09-27 (not from training data).**
  - Gemini: `gemini-3.5-flash-lite` via `POST generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`,
    key in the `x-goog-api-key` header. Chosen for free-tier headroom: Google's rate-limits page budgets it at
    500M batch-queued tokens/day on Tier 1 vs 400M for the newer 3.8 Flash. (I initially doubted this string
    existed because the models page truncated past it; it is real — the rate-limits page lists it.)
  - Groq: `openai/gpt-oss-120b` via `POST api.groq.com/openai/v1/chat/completions`, key in
    `Authorization: Bearer`. **The task brief's premise that `llama-3.3-70b-versatile` is also a ~30 RPM /
    1K RPD free-tier model is wrong** — Groq lists it as Enterprise, "Contact Sales", and it is absent
    from the free-plan rate-limit table entirely, so it would not have been usable for testing.
    `openai/gpt-oss-120b` is a Production model with tool-calling at 30 RPM / 1K RPD / 8K TPM / 200K TPD.
- **Groq is materially simpler than Gemini**, as anticipated: it is OpenAI-compatible, so (a) the shared
  Ollama tool-schema list is passed through byte-for-byte with no conversion, and (b) message roles are
  already the OpenAI roles. Only two normalizations were needed — `function.arguments` must be a JSON
  *string*, and tool results need a `tool_call_id` (generated deterministically, matched by position).
- **Round-2 "force text-only" differs per provider, deliberately.** Gemini omits the `tools` field
  (LIVE-VERIFIED earlier in this session: a real prompt returned prose on the tools-less round). Groq omits
  `tools` *and* sets `tool_choice: "none"`, which is Groq's own documented mechanism — a stronger,
  explicit guarantee rather than an implicit one.
- **Keys.** Two independent masked fields, one per provider, never sharing a variable. Verified offscreen
  that Gemini receives only the Gemini key and Groq only the Groq key, and both clear on closeEvent.
  Key-leak grep over all project .py files returns nothing.
- **Still unverified:** no live Groq call has been made (no key available), so Groq's round-1 tool call and
  `tool_choice="none"` behaviour are hermetically tested only. `temperature` is deliberately NOT sent to
  Groq because gpt-oss is a hybrid reasoning model whose hosted deployments commonly reject non-default
  sampling params, and a 400 on an unneeded parameter is the worse failure.

### Previous state
Last completed: **minimal Gemini provider option — a testing-phase scaffold, not a hardened feature.**
- **What was built.** `tools/gemini_utils.py` mirrors `ollama_utils.py`'s shape: `build_gemini_payload()`,
  `parse_gemini_response()`, `call_gemini()` over plain httpx (no new SDK). `app/ai_dock.py` gained a
  "Provider:" combo (Ollama default / Gemini) and a masked, in-memory-only key field. The worker's
  round-1/round-2 loop structure, `plan_grounding_call()`, and `execute_session_tool()` dispatch are
  untouched; only the HTTP transport branches.
- **Verified model/endpoint (docs fetched 2026-09-27, not from memory).** Endpoint
  `POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`.
  Model **`gemini-3.8-flash`** — Google's models page (last updated 2026-09-24) lists it as the current
  *Stable* Flash model. **`gemini-2.0-flash` is marked "(Shut down)" there**, so the model name
  suggested in the original task would no longer answer. Key goes in the `x-goog-api-key` **header**.
- **Round 2 "omit tools": implemented and hermetically verified at the time.** With
  `tools_enabled=False` the `tools` field is absent from the body (not `[]`). CORRECTION (added
  later): the live Gemini check this bullet originally said had not happened DID take place later in
  the same session — a real prompt returned a grounded answer with real bus voltages and the
  tools-less round 2 returned prose (see "Notes / future cleanup"). The original "no live Gemini
  call was made — see the loose end below" caveat is stale. The original mechanism claim, for the
  record: "absent tools ⇒ text-only reply" rested on the documented `tools` field being the only
  channel for function declarations, not on an observed response — until that later live check.
- **Message-shape translation.** Gemini's `Content.role` has no `system`, so the dock's system turns
  become `systemInstruction`; `assistant`→`model`; a tool result becomes a `user` turn carrying the
  result JSON rather than a matched `functionCall`/`functionResponse` pair (this app does not track
  Gemini function-call ids). Round 1 works end to end; this is a known simplification.
- **Key handling.** Never logged, printed, put in an exception message, or written to any file;
  cleared in `AIDock.closeEvent()`. Verified by grep and by `test_error_message_never_contains_the_key`.

### Previous state
Last completed: **stale doc/config references — the "loose end 1" carried forward from 5g, CLOSED.**
- **Scope was wider than recorded.** The carried-forward note described only a stale `tests/test_gui_offscreen.py`
  reference. Checking the tree found three distinct breakages, all from the same root cause (the `tests/data/`
  directory was replaced by `circuits/13Bus/` and the per-file test suite by a pytest suite):
  1. **`tests/data/` no longer exists.** Every documented command in README and both `.vscode` configs pointed
     at `tests/data/IEEE13Nodeckt.dss`, so the Quick Start, the viewer launch config, the self-check config and
     both VS Code tasks were all broken. Retargeted to `circuits/13Bus/IEEE13Nodeckt.dss`.
  2. **All three test files README listed are gone** — `test_core.py`, `test_property_docs.py` and
     `test_gui_offscreen.py` appear nowhere in this branch's git history. The real suite is 10 pytest modules
     run with plain `pytest`. README's Architecture and Testing sections now describe the actual layout
     (including the `mcp_server/`, `tools/` and `circuits/` trees, which were undocumented entirely) and the
     per-file `python tests/test_x.py` invocations are replaced by `pytest`.
  3. **The documented screenshot command failed outright.** `export_screenshot()` is a bare `QPixmap.save()`,
     which does not create directories, so the old `--screenshot tests/data/output/view.png` exited 1 with
     "Unable to save screenshot" (verified). The README now uses a path in an existing directory and states
     that the output directory must already exist.
- **Also fixed:** `build_exe.bat` printed `tests\data\...` in its two post-build "To run" hints, and
  `tools/render_check.py` carried a `tests/data/...` usage example. Both now use real paths.
- **Verification:** `pytest` 87 passed / 3 skipped (unchanged, live Ollama tests still opt-in); selfcheck PASS
  on `circuits/13Bus/IEEE13Nodeckt.dss`; both `.vscode` JSON files re-validated via `ConvertFrom-Json`; the
  corrected render_check invocation runs (its exit 1 is a pre-existing text-overlap finding on the combined
  circuit, unrelated to this change). Docs and editor config only — no Python logic touched.
- **Not done (deliberately):** no test file was created to replace the "missing" GUI rendering suite, and the
  historical note in `tests/test_gui_lifecycle.py` was reworded to record that those references were wrong
  rather than deleted.

Also completed: **the 5f gate finding, INVESTIGATED and CLOSED (Option A)** —
`docs/investigations/2026-09-27_5f_gate_finding.md`.
- **The finding inverts once you check what was actually asked.** The prompt was "tell me about **voltage
  violations**", and `min_pu = 0.9608` is *inside* the 0.95–1.05 band (`V_VIOLATION_LOW`/`HIGH`), so bus 611
  is **not a violation**. The circuit's only violation is the rg60 overvoltage at 1.056 pu. Arm C's answers
  are therefore complete and correct answers; the atomic-path answers merely volunteered the voltage
  minimum as extra context.
- **No data was missing.** Re-running both tool paths confirms the combo envelope carries `min_pu: 0.9608` /
  `min_bus: "611"`, `truncated: false`, all 16 buses. The nesting is the *opposite* of the natural
  hypothesis: the combo payload puts min/max at the **top level**, while the atomic path buries them under
  `data.summary`. "The model couldn't see it" is not supported.
- **Ruled out as causes:** prompt wording (`git log -S'concise'` shows "clear, concise…" predates 5e, from
  `5f27c61`), missing/truncated data, and a 5e regression (`test_load_solve_getvoltages_parity` passes).
  The style shift is most plausibly the model summarising one flat 17-key envelope rather than three narrow
  ones — **inference, not measured**: Ollama was down during this investigation, so no live A/B was run.
- **The 5g live gate already accepts this behaviour:** `test_free_typed_violation_question_calls_a_tool`
  asserts `"rg60" in content` and deliberately does not require `0.9608`/`611`.
- **Conclusion: no defect in the combo tool, and the 5f "hard correctness gate" was mis-specified** — it
  required an element the user did not ask for and that is not a violation. **No code change made.**
  `docs/benchmarks/20260926_232404_final_vs_baseline_summary.md` finding 3 now carries a resolution note.
- **DECISION: Option A accepted — reclassify and close.** The finding is closed; the combo tool needs
  no change, and arm C's wall-clock numbers are no longer gated by it. B (prompt-level min/max
  reporting) rejected: spends context on every turn to answer an unasked question. C (a margin-to-limit
  figure) **deferred, not rejected** — the only option that adds information rather than restating it,
  but a new capability needing its own step and tests, and it does not block this closing. Guard for
  the future: `tests/test_parity.py::test_load_solve_getvoltages_parity` already pins min/max across all
  three paths, so a real "value lost when explicitly asked for" defect would be caught there.

Also completed: **exe rebuilt and reinstalled** so the branch is testable. The installed build had
predated 5d, 5e and 5g (both `dist/` and the installed copy were from 2026-09-26 23:40).
- Rebuilt via `pyinstaller --noconfirm --clean CircuitViewer.spec` (PyInstaller 6.22.3, exit 0), then
  copied the four `circuits/13Bus` sample files as `build_exe.bat` does, then ran `tools/install.ps1`
  (installs to `%LOCALAPPDATA%\Programs\CircuitViewer`, refreshes Desktop + Start Menu shortcuts).
- **Verified in the frozen build, not just the source tree:** `--selfcheck` on the *bundled* circuit
  exits 0 with `SELFCHECK: PASS` from both `dist/` and the installed folder; a full offscreen GUI run
  (`--screenshot`) exits 0 and writes a valid PNG, which exercises `MainWindow` + `AIDock`
  construction. The only stderr is the expected "Ollama is not running or unreachable".
- **The AI-dock dependency question was checked, not assumed.** `docs/PLAN.md` records that the spec
  "does not bundle mcp", which looked like a risk once the dock began importing it. It is fine: the
  spec never needed changing. `httpx`, `pydantic` and the `mcp` packages are pulled in transitively
  (`app/ai_dock.py` → `tools/ollama_utils.py` → `mcp_server.server`) and are present — `httpx` and
  `pydantic` as directories under `_internal/`, `mcp` inside the PYZ (confirmed via `Analysis-00.toc`,
  which is why a directory search for `mcp*` misleadingly reports it missing). The `mcp` import
  therefore loads in the frozen app.
- **Two caveats on what is NOT yet proven frozen:** (1) `get_ollama_tools_for_session()` is lazy — it
  first runs on the first chat message, so it was not exercised by these runs; the import that
  matters is proven, the schema call itself is not. (2) No live Ollama turn has run inside the frozen
  exe, so the chat path itself remains unverified there. Both are covered by the pending live
  AI-dock manual check, which is now easier to run because the dock ships current.

Also completed: **AI dock auto-launch + automatic model refresh** (the two user-reported symptoms).

- **Root cause of both symptoms, established before changing anything:** the 5d selector is populated by
  a *live* HTTP call (`app/ai_dock.py` `_populate_model_combo` -> `list_ollama_models()` ->
  `/api/tags`). With Ollama not running that returns `[]`, the combo fell back to `DEFAULT_MODEL` alone
  — indistinguishable from "the selector is gone" — and the send preflight dead-ended with
  "Ollama is not running". Verified: with Ollama up, the frozen exe logged no warning and listed all
  three installed models. **No auto-start existed anywhere in the repo** (checked every branch and
  `-S` searches over all history for `ollama serve` / `start_ollama` / `Popen`); what used to start
  Ollama was its own `Ollama.lnk` in the Windows Startup folder.
- **Auto-launch on first prompt** (`tools/ollama_utils.launch_ollama` + `wait_for_ollama`): on any
  preflight failure the dock starts Ollama, waits for `/api/tags` to actually answer, refreshes the
  selector, re-runs the model preflight and **continues the turn**. This covers Ollama dying
  mid-session, not only "never reachable at startup". A genuine launch failure (not installed, spawn
  refused, timeout) still shows the old actionable error and re-enables input — no false promise.
  Spawned `DETACHED_PROCESS | CREATE_NO_WINDOW` because the frozen build is `console=False` and a
  plain spawn would flash a console; detached so the server outlives the viewer.
- **Automatic refresh, deliberately no button:** a 1 s `QTimer` re-queries `/api/tags` **only while
  the combo still holds just the fallback**, then stops permanently once real models load — so a
  healthy session makes zero extra requests. A repopulate preserves the user's current selection.
  The timer is stopped in `closeEvent` (pinned by a test): it is the dock's only always-running
  timer and would otherwise outlive the widget.
- **Status wording:** `Waiting for model...` -> `Waiting for Model to Launch...`, emitted **only**
  for the round that follows an actual cold start (worker `launching` flag, cleared after the first
  emit), so the 5g second round and all other labels (`Generating...`, `Calling tool:`, `Done`,
  `Ready`, `Preflight error`) are unchanged, as required.
- **Tests: 100 passed / 3 skipped (was 87; +13).** New hermetic tests cover the no-op-when-already-up
  fast path, spawn-with-flags, not-installed, spawn-error-never-raises, poll-until-ready, clean
  timeout, tray-app-over-CLI resolution, refresh adoption, refresh-idle-when-healthy,
  selection-preserved, launch-then-answer, launch-failure-still-errors, and timer teardown. Nothing
  in the suite starts a real process.
- **Verified live, not just in tests:** killed Ollama, then drove the real `AIDock` — status showed
  `Waiting for Model to Launch...`, Ollama came up, the combo went from 1 fallback entry to all
  three models, the timer stopped, and the turn completed in 39.9 s with both `/api/chat` requests
  returning 200 (11.1 s + 2.8 s, i.e. the 5g two-round flow answered). Cold start costs ~10-20 s of
  that; when Ollama is already running nothing changes (no spawn, no polling, no added latency).

Last completed before that: **5g — free-typed/ambiguous queries, COMPLETE** (commits `552e044` prerequisites, then the fix).
**The originally reported bug is fixed and verified by the live gate.**
- **What changed:** the application now decides, in code, whether a turn is grounded and runs **at most
  one** tool call itself; the answering round is sent with the tool list **withdrawn**, so looping is
  structurally impossible. `is_definitional_question()` (narrow marker list, deliberately excluding
  "what is"/"what are" because those match the very questions that must ground) and
  `plan_grounding_call()` (returns 5e's combo tool with `circuit_name` omitted when a circuit is
  loaded, `None` otherwise so we never invent a path) live in tools/ollama_utils.py; the bounded loop
  lives in `AIAssistantWorker.run()`.
- **Live gate now PASSES 3/3** against the real worker path on qwen2.5-coder:7b, 173 s total
  (`CIRCUITVIEWER_LIVE_OLLAMA=1 pytest tests/test_free_typed_prompts.py`). It drives the real
  `AIAssistantWorker`, not a copy of the orchestration, so it cannot drift from production. The
  regression case now returns the real rg60 finding instead of a textbook paragraph.
- Tests: 87 hermetic (+11 new pinning the decision logic, including the "what are the voltage
  violations must NOT be definitional" regression), 3 live opt-in. Selfcheck PASS, mcp_server guard clean.
- **Costs accepted deliberately:** (1) intent judgment moved out of the LLM — the marker list is a
  heuristic, the documented weak point, and the first thing to revisit if a real data question is
  mistaken for a definition; (2) grounding costs one extra round trip per circuit question; (3) a
  user who wants a different tool for a free-typed turn no longer picks it.
- **Not revisited here:** the 5f gate finding (answers omit min 0.9608@611) is separate and is not
  assumed resolved by this fix.
- **The definitional-marker list is a living heuristic, not a finished classifier:** grow it from real
  phrasings encountered in use, biased toward *under*-classifying as definitional — a false positive
  silently reproduces the original bug (textbook paragraph, nothing signals it), while a false
  negative only costs one harmless extra grounding call before the model still explains the concept.
- **The 2-round tool-then-answer cap has an implicit expiration date:** if future multi-step Skills
  (capacitor placement, overvoltage mitigation, per the Grid-Orch roadmap) are built as LLM-driven
  multi-tool-call chains instead of their own single deterministic combo tool (the
  `load_solve_getvoltages` precedent), this cap must be revisited — it is correct for 4 tools today and
  wrong for genuine multi-step workflows.
- **5g part 1 (commit `552e044`) shipped the structural prerequisites:** optional `circuit_name` on
  the combo tool and `build_session_context_message()`. Those alone did NOT fix the behaviour (live
  gate still failed 2/3) - they are prerequisites, not the fix.

- **Model A/B measurement (2026-09-27, scratch probe, not committed as a harness run):** the same three
  live cases were run against both locally available tool-capable models. Results are the decisive
  evidence for the design below:
- **Shipped and verified (mechanism):** `circuit_name` is now optional on `load_solve_getvoltages` —
  omitted + circuit loaded reuses it (`reloaded=False`), omitted + nothing loaded returns an actionable
  error. This makes the combo tool consistent with `solve_powerflow` and `get_all_bus_voltages`, which
  were already session-implicit (confirmed by reading both: neither takes a circuit-identifying
  parameter). `load_circuit` correctly stays required — with no session state to fall back on, an
  omitted name there has no safe meaning. `build_session_context_message()` reports real
  loaded/solved state read from `CircuitSession` (never hardcoded; a test loads a temp circuit named
  `WidgetFeeder_LongName.dss` and asserts no `IEEE13` leaks in), injected per request by both the dock
  and the benchmark harness. `docs/mcp_schemas.json` regenerated. 76 tests pass.
- **NOT fixed — the behaviour still fails.** The model answers "what are the voltage violations" with
  a generic textbook answer and **no tool call**. The opt-in live gate
  (`CIRCUITVIEWER_LIVE_OLLAMA=1 pytest tests/test_free_typed_prompts.py`) fails **2 of 3**:
  the reproduced regression case still gets the generic answer, and "check for problems" gets
  *"please load a circuit using `load_solve_getvoltages`…"* — it talks about the tool instead of
  calling it. Only the definitional case passes. Two diagnostic probes (pre-5g prompt; 5g prompt with
  the concrete path `'13Bus/IEEE13Nodeckt.dss'` named in the state message) **both still return no
  tool call**, so prompt wording is exhausted as a lever.
- **Conclusion: this is a model-capability limit of `qwen2.5-coder:7b`, not a prompt gap.** The
  original diagnosis (the model had no grounded context) was correct about the mechanism but wrong
  that context alone would be sufficient. Partial credit: the state message did change the failure
  mode from lecturing the user to asking them to load a circuit.
- **OPEN DECISION — do not build either side silently.** Candidates: (a) force tool use via Ollama's
  `tool_choice`, which needs a "is this clearly definitional?" classifier because it would otherwise
  also force calls on definitional questions; (b) use a tool-capable model (now selectable since 5d —
  cheapest, it is a measurement not a commitment, and recommended as the next step); (c)
  deterministic intent pre-routing in the dock, which duplicates judgment the LLM should own and
  cuts against the one-implementation discipline.
- **Benchmark comparability note:** 5g changed the prompt surface sent by the harness, so no arm
  measured through 5f predicts post-5g behaviour. Arms A/A'/B/C remain valid as the historical record
  of their own states; do not compare a future arm to them as if the prompt were unchanged.

- **Model A/B measurement (2026-09-27, scratch probe, not committed as a harness run):** the same three
  live cases were run against both locally available tool-capable models. Results are the decisive
  evidence for the design below:
  - `qwen2.5-coder:7b` — **under-calls**: never emits a tool call for the free-typed question; answers
    generically. 2 of 3 live cases fail. Round trips ~1-2 per case.
  - `llama3.1:8b` — **over-calls**: does call `load_solve_getvoltages` (so the schema is usable by a
    tool-capable model), but then calls `get_all_bus_voltages` again and again until
    `MAX_TOOL_CALLS=10` is exhausted, and returns an **empty final answer**. All 3 cases hit the cap
    (30 requests total); the definitional case failed too, by calling 10 tools when it should have
    called none.
  - **Conclusion: this is NOT purely a model-capability limit, and swapping the model does not fix
    it.** The two models fail in *opposite directions* from the same prompt and the same tool schemas.
    What is broken is that the LLM is left to decide both *whether* to call a tool and *when to stop*
    calling them. Option (b) "use a tool-capable model" is therefore **ruled out by measurement**.
- **Decision (approved by the user): take option (c) — deterministic orchestration.** Per turn the
  application decides whether to ground the answer, runs at most ONE tool call itself, and then asks
  the model for prose with the tool list withdrawn, so looping is structurally impossible. The model
  keeps the job it is good at (writing the answer) and loses the job it is bad at (deciding whether and
  when to call). This is a deliberate, recorded trade: it moves intent judgment out of the LLM, which
  is the cost paid to gain a guarantee.

Last completed before that: **5f final before/after benchmark** (artifacts commit `99f19bd`, docs = this commit).
- Arm C `20260926_232006_post5e_shipped` (3 runs, qwen2.5-coder:7b, shipped options num_ctx 8192 /
  num_predict 512 / keep_alive 30m, 1 warm-up, unload-first): wall mean 82.36 s (median 76.23,
  min 74.29, max 96.55), eval 3.06 tok/s, RT=2 every run, tool sequence `['load_solve_getvoltages']`
  every run. Escalation rule: mean >= 58 s -> done at n=3, no extra runs (arms A/A'/B stay n=3,
  not re-runnable). Full A/B/C table + protocol + caveats:
  docs/benchmarks/20260926_232404_final_vs_baseline_summary.md.
- RT discriminator -> **RT=2 branch -> headline prediction applied**: no LLM invocation was
  eliminated, so 5e is recorded as a **reliability / tool-selection improvement (3 tool calls -> 1
  per turn), NOT a latency improvement**. Wall-clock showed no gain (machine ran ~40 % slower than
  historical arms — eval 3.06 vs 5.12–5.47 tok/s — so the +28 % vs arm B is not attributable to 5e
  either; the claim is "no evidence of a latency win"). Pre-registered acceptable outcome, reported
  plainly per Stage 4 discipline.
- Pre-registered correctness gate -> **FINDING**: 3/3 runs state max 1.056 @ rg60, 1 overvoltage
  violation and 3466 kW correctly with no false facts, but 3/3 **omit min 0.9608 @ bus 611**
  (historical atomic-path answers always included it) -> answer-completeness reliability finding on
  the combo path; arm C wall numbers reported gated, not as a clean win. Not a code bug (expected
  tool sequence, no crash, envelope carries min_pu/min_bus); investigating *why* = future
  investigate-and-propose step.
- Spread honesty note: arm C range 22.3 s (sd ≈ 12.3 s) vs A' 9.4 s / B 16.4 s — wider than the
  historical spread the pre-registered 58/50 s bands assumed; bands NOT revised (as agreed).
- Tests: 71 passed, unchanged (measurement-only step; no code touched).

Last completed before that: **5d GUI model selector** (commit `eafd0c3`) + close-time unload fix (commit `ce34070`).
- Detection: `list_ollama_models()` in tools/ollama_utils.py returns locally downloaded model names;
  it shares the single `GET /api/tags` request with `check_ollama()` through the new private
  `_fetch_model_names()` helper — no second HTTP call to that endpoint, `check_ollama()`'s error
  messages unchanged.
- GUI: the AI dock header carries a QComboBox (replacing the static `Model: <name>` label) listing the
  detected models. The selection feeds both the send preflight (`check_ollama(url, model)`) and
  `AIAssistantWorker(model=...)` -> `build_chat_payload(model=...)`.
- Default selection (specified, not silent): DEFAULT_MODEL when present in the detected list, else the
  first detected model; zero models / Ollama unreachable -> DEFAULT_MODEL alone, which preserves
  pre-selector behavior exactly (preflight error on send, no new error handling).
- Deliberately deferred from 5d (later pass, not missing work): persistence across restarts (QSettings),
  "selected model no longer exists" fallback UI, small/large model categorization/grouping, and any
  change to default_model_options()/hardware tuning (model choice and num_ctx/num_predict/thread
  tuning stay independent).
- Close-time unload corrected (commit `ce34070`, direct consequence of 5d): `MainWindow.closeEvent`
  now passes `AIDock.selected_model` (live combobox text; DEFAULT_MODEL only when nothing was ever
  selected) to `unload_model()` instead of relying on its hardcoded default — the model actually
  resident in Ollama is the one released on quit, otherwise it would linger until its keep_alive
  lease expired. No try/except added at the call site (Stage 3's fire-and-forget contract lives
  inside `unload_model()`); session-only, not persistence. Pinned in tests/test_gui_lifecycle.py.
- Tests: 71 passed (was 64 before 5d; +6 new in 5d: 2 pure detection tests in tests/test_ollama_utils.py,
  4 offscreen in tests/test_ai_dock_model_selector.py covering selector population from a mocked
  list, both default-selection branches, the empty-detection fallback, and the selected model flowing
  into the outgoing /api/chat payload; +1 with the close-unload fix:
  `test_unload_model_uses_selected_model_on_window_close`, plus the existing Stage 3 test now also
  pins the DEFAULT_MODEL fallback argument).

Last completed before that: **5e load_solve_getvoltages** (commits `ea66a9a` implementation + `d9f8261` caveat).
Added 4th MCP tool `load_solve_getvoltages`, replacing the three atomic calls (load_circuit,
solve_powerflow, get_all_bus_voltages) with one call per turn — **3 tool calls -> 1, NOT the
"2 round trips -> 1" originally claimed**: the 5f benchmark measured 2 LLM round trips before
(arms A/A'/B) and 2 after (arm C); the model still needs a second chat request to deliver the final
answer. Corrected per the 5f pre-registered round-trip discriminator
(docs/benchmarks/20260926_232404_final_vs_baseline_summary.md). The original live smoke evidence was
an ad-hoc artifact deliberately removed from docs/benchmarks/ (not lost data); the first durable,
committed measurement of the 5e path is `20260926_232006_post5e_shipped` (commit `99f19bd`) plus the
5f summary. Known 5f gate finding on this path: combo-path answers omit min 0.9608@611 (see above).
- Reload/idempotency: `CircuitSession.load_and_solve()` compares requested path to `self.dss_path` via
  `Path.samefile()` (case-insensitive string fallback on Windows) and skips `load_path()` when they match,
  always re-solves. The `reloaded: true|false` flag is explicit in every response envelope.
- Flat response envelope: single `data{}` dict carrying each fact once (`stage_reached`, `reloaded`,
  `circuit_name`, `bus_count`, `element_count`, `converged`, `iterations`, `total_load_kw`, `losses_kw`,
  `min_pu`, `min_bus`, `max_pu`, `max_bus`, `violation_count`, `violations[]`, `buses{}`, `truncated`);
  partial-failure stages omit unreached fields rather than nulling nested sub-objects.
- Error/hint reuse: stage-1 path validation fully reuses `resolve_and_validate_circuit_path()`; solver
  convergence and voltage-extraction error strings are verbatim from atomic tools.
- Known limitation on record: state-preservation-on-reuse is unverified beyond the `reloaded` flag itself,
  since no circuit-mutation tool (capacitor/reactor/tap) exists yet to apply between calls and assert
  still present afterward — revisit when one is built. Documented in `CircuitSession.load_and_solve()`
  docstring and `test_load_solve_getvoltages_reuse_idempotency` docstring.
- Tests: 64 passed (was 58; +6 new: fresh load, reuse idempotency, Windows path normalization,
  stage-1 path failure, stage-2 non-convergence, parity test). Architecture guard updated to 4-tool list.
  Stdio smoke updated: tool-list assertion + end-to-end load_solve_getvoltages round trip.

Last completed before that: hardware-aware Ollama settings (Stages 1-5b, complete). Investigation:
docs/investigations/2026-09-26_ollama_hardware_settings.md (Phase 1 record verbatim at 114e532 +
Stage 4 A/B result appended); final settings table in "Ollama hardware-aware settings - final
shipped state" below.
- Stage 1 (53b7c64): detect_hardware() in tools/ollama_utils.py probes once (memoized); every probe
  is wrapped, degrades to None with one logging.warning, never raises. Tests: tests/test_ollama_settings.py.
- Stage 2 (78fc51e): default_model_options(hardware) + build_chat_payload() keyword overrides;
  app/ai_dock.py, tools/benchmark_ollama.py and tools/test_ollama_client.py all go through the shared builder.
- Stage 3 (0b6a2bc): MainWindow.closeEvent calls unload_model() (keep_alive=0, 3 s LIFECYCLE_TIMEOUT,
  never raises - the try/except lives in the helper) as the only app-shutdown hook in the codebase.
  Deliberately NOT in AIDock.closeEvent: hiding the dock must not throw away the warm model mid-session.
- Stage 4 (0a40ad4): real num_thread A/B via tools/benchmark_ollama.py, 3 arms x 3 timed runs +
  1 warm-up each, --unload-first between arms, keep_alive=30m, back-to-back in one sitting:
  auto (Ollama picks 8 threads) 5.8433 mean eval tok/s / 55.97 s mean wall; --num-thread 12: 5.8433
  (+0.00%) / 54.17 s; --num-thread 16: 5.4267 (-7.1%) / 57.40 s (regression, as predicted).
  Bar was >10% mean eval improvement with no wall-clock regression -> NO ARM CLEARS IT ->
  DECISION: ship auto, NUM_THREAD_OVERRIDE stays None (no code change). Reports:
  docs/benchmarks/20260926_193100_numthread_ab_summary.md (+ per-arm 20260926_191342_numthread_auto,
  20260926_191922_numthread_12, 20260926_192542_numthread_16, .json + .md each).
- Stage 4 test (16f4aad): tests/test_gui_lifecycle.py (offscreen) pins unload_model() exactly once on
  MainWindow.closeEvent and zero times when only the AI dock is closed. Discrepancy found and since
  fixed (see the stale-doc-references entry in Current state): README, .vscode/launch.json +
  tasks.json and build_exe.bat referenced a tests/data/ directory and a tests/test_gui_offscreen.py
  suite that exist neither in the working tree nor in this branch's git history; the lifecycle test
  is separate, not a recreation of that suite.
- Defaults on this machine (16 logical / 12 physical cores, 15.6 GiB RAM, i5-13500H; Ollama auto =
  8 P-core threads): num_thread omitted (NUM_THREAD_OVERRIDE=None - Stage 4 A/B closed, auto wins),
  num_ctx=8192 (RAM >= MIN_RAM_FOR_RAISED_NUM_CTX=12 GiB; omitted only when RAM is lower or unknown),
  num_predict=512, keep_alive="30m" per request + unload on quit (~5.2 GiB released, skips the
  measured ~32 s cold reload). Verified live at Stage 4: detect_hardware() -> 16 / 12 / 16802754560,
  default_model_options() -> {"num_predict": 512, "num_ctx": 8192} (no num_thread key).

Last completed before that: load_circuit loop resolved - FIX A (benchmark sends the shared SYSTEM_PROMPT) +
FIX B (SYSTEM_PROMPT and the "File not found" hint name only circuit paths that exist)
Baseline: docs/benchmarks/20260925_175604_baseline.md (0/3 runs detected tool calls)
After tool-call fix: docs/benchmarks/20260926_155515_tool_call_fix.md (3/3 runs detect tool calls,
but every run looped on load_circuit into MAX_TOOL_CALLS)
After FIX A: docs/benchmarks/20260926_163221_system_prompt_fix.md (3/3 runs: 2 round trips,
load_circuit -> solve_powerflow -> get_all_bus_voltages - loop gone)
After FIX A + FIX B: docs/benchmarks/20260926_163805_system_prompt_and_hint_fix.md (3/3 runs: same
2-round-trip sequence)
- The loop investigation is RESOLVED: docs/investigations/2026-09-26_benchmark_load_circuit_loop.md.
  Root cause was circuit-path discovery, not hint wording: the benchmark sent no system message, and
  SYSTEM_PROMPT named two circuits that do not exist on disk. Finding 5 of
  docs/investigations/2026-09-25_tool_call_parsing.md (the "loaded and already converged" hint theory)
  is ruled out by the captured data - do not re-open it.
- extract_tool_calls(): added layer 4, a json.JSONDecoder().raw_decode() loop that reads bare
  pretty-printed / multi-object JSON which the line-by-line layer cannot. Explained in
  docs/investigations/2026-09-25_tool_call_parsing.md - do not remove or simplify it.
- build_chat_payload(): the single /api/chat payload builder; pins temperature=0 and seed=42
  under "options" (overridable per call). app/ai_dock.py, tools/test_ollama_client.py and
  tools/benchmark_ollama.py all use it - no call site builds its own payload dict.
- SYSTEM_PROMPT: single copy in tools/ollama_utils.py; app/ai_dock.py and tools/benchmark_ollama.py
  both import it and both send it as the first message, so benchmark runs stay representative of GUI
  usage. It lives there rather than in app/ai_dock.py so the headless benchmark does not import PySide6.
- tools/ollama_utils.py is the only implementation of these Ollama helpers; the dock branch
  (feature/ai-dock-local) was merged in so all three callers share one copy.
In progress: None

## Ollama hardware-aware settings — final shipped state

| Setting | Phase 1 recommendation | Shipped | Verified where |
|---|---|---|---|
| `num_thread` | omit (Ollama auto-tunes); override only if the §4b A/B beats auto by >10 % | `NUM_THREAD_OVERRIDE = None` — never sent; Ollama auto = 8 threads on this machine | `tools/ollama_utils.py:65,290-291`; Stage 4 A/B, commit `0a40ad4`, `docs/benchmarks/20260926_193100_numthread_ab_summary.md`; `tests/test_ollama_settings.py:165` |
| `num_ctx` | 8192 where RAM allows (Phase 1 §2b) | `NUM_CTX_RAISED = 8192` when RAM >= `MIN_RAM_FOR_RAISED_NUM_CTX` (12 GiB), else omitted so Ollama's 4096 applies | `tools/ollama_utils.py:48,53,288-289`; `tests/test_ollama_settings.py:122-155` (this-machine / small-machine / threshold / all-probes-failed) |
| `num_predict` | 512 (5.1× the longest real answer) | `DEFAULT_NUM_PREDICT = 512`, the base of every `default_model_options()` dict | `tools/ollama_utils.py:56,286`; `tests/test_ollama_settings.py:126,143` |
| `keep_alive` | `"30m"` per request + `keep_alive: 0` unload in `MainWindow.closeEvent` | `DEFAULT_KEEP_ALIVE = "30m"` sent top-level (never in `options`) + best-effort `UNLOAD_KEEP_ALIVE = 0` on graceful window close, of the model selected in the dock since `ce34070` | `tools/ollama_utils.py:42,60,377-378`; `app/main_window.py` closeEvent, commits `0b6a2bc` + `ce34070`; `tests/test_gui_lifecycle.py`, commits `16f4aad` + `ce34070` |
| `HTTP_TIMEOUT` | 300 → 600 s as the accepted cost of 8192 (Phase 1 §2b, Q4) | `HTTP_TIMEOUT = 600.0` (global constant) | `tools/ollama_utils.py:36-39` |

**Explicit decisions on record:**
- `num_ctx = 8192` is a **mitigation, not a fix**: it stops the silent history/SYSTEM_PROMPT truncation from ~question 6 (Phase 1 §2b), but the real fix is roadmap item **5e / Tool_Combo** (reducing per-turn context), not a bigger window.
  - 5e scope, corrected: collapse the common case from **2 round trips to 1** (a single Tool_Combo call replacing the current load_circuit + solve_powerflow -> get_all_bus_voltages sequence), not the "3 round trips to 1" originally scoped in the handoff — the 3->2 half already landed as a side effect of the pre-5b SYSTEM_PROMPT reliability fix (FIX A), confirmed by every benchmark run since (all 3 of 5c included), so only the 2->1 collapse remains for 5e.
- **Windows-only is scope, not a gap — Q1 open:** detection uses ctypes/CIM on Windows; Linux/macOS detectors are deferred, not abandoned (`tools/ollama_utils.py:67-68`).
- **psutil declined — Q2 closed:** it would give physical cores + RAM in one cross-platform line, but adds a C-extension dependency (`requirements.txt` + `CircuitViewer.spec`) against AGENTS.md rule 4, when stdlib ctypes/CIM plus "unknown → don't override" already degrade safely.
- **4th circuit-listing tool still deferred — Q3 open:** `list_available_circuits` vs. a richer static error hint remains the open design decision (Notes / future cleanup below); SYSTEM_PROMPT and the architecture guard's 3-tool assertion are untouched.
- **Q6 open (low-end / 8 GiB behavior):** graceful degradation is unit-tested only through fabricated hardware dicts (`tests/test_ollama_settings.py:130-155`); no real low-RAM machine has exercised it, so the 600 s timeout on weak CPUs is unverified in practice.
- **5e load_solve_getvoltages COMPLETE** (commits `ea66a9a` + `d9f8261`): 2->1 round-trip collapse confirmed
  via live Ollama smoke run. Flat envelope, reload/idempotency with `Path.samefile`, 4-tool schema. 64 tests
  passing. Known limit: state-preservation-on-reuse unverified beyond `reloaded` flag — no mutation tool yet.
- **5d GUI model selector COMPLETE** (commit `eafd0c3`): shared model detection + dock combobox,
  70 tests passing. Deferred on record: persistence, missing-model fallback, model categorization.
  **missing-model fallback has since been implemented** (auto-launch + automatic refresh, see Current
  state); persistence and categorization remain deferred.

**Next action (updated 2026-09-29, after the prompt-cache Step 1 commit `bb770dc`): the standing item
is still the Groq multi-round falsification test, and the prompt-cache measurement rides along with it
for free.** Live evidence on 2026-09-29: the multi-round loop worked across two more real turns, the
persistence-honesty message now shows correctly, and response length is visibly shorter - but that is
still not the specified test. RELOAD the 13-bus so rg60 is back at 1.056 pu, start a NEW chat, and send
exactly `fix the overvoltage problem`: PASS = one turn, tools run, prose summary, no 400. Report tool
sequence, rounds and wall-clock. **While in that conversation, also paste the new `Groq usage: …`
lines** - they carry the real cache hit rate and the TPM headroom, which is the data Step 3 needs
before anyone may consider moving `build_session_context_message()`.

**The three token cuts make the turn fit the 8K budget more often, not always: a 429 here is the free
tier's ceiling, NOT a defect to chase** - short waits are now absorbed automatically and a long one
becomes one clean sentence. If the turn fails for any OTHER reason, report the raw evidence and stop
rather than stacking another speculative fix.

**Do not treat prompt caching as handled.** Step 1 only added visibility. Step 2 is "read the measured
hit rate and decide"; Step 3 (moving the session-context message to the end of the message list) is
**flagged only and explicitly not done** - it contradicts the 5g structural fix and must not be
attempted as a routine follow-up.

**Next action after that: visualization** (largest remaining roadmap item) — (2) below is now done, so (3) may
begin. Status of the three candidates: (1) *the 5f min_pu/611 correctness-gate finding* — **CLOSED,
not an action**: Option A recorded in docs/investigations/2026-09-27_5f_gate_finding.md (the combo
path is not defective, the "omitted" 0.9608@611 is present in the payload and in band 0.95-1.05, so
the gate was mis-specified; no code change was made and none is warranted); (2) *exe rebuild* —
**DONE 2026-09-28**: `build_exe.bat` + `tools/install.ps1` re-run after the skill merge
(core/skills/, core/session.py, mcp_server/, tools/ollama_utils.py). PyInstaller analysis reported
zero missing modules, frozen `--selfcheck circuits/13Bus/IEEE13Nodeckt.dss` exited 0 with
`frozen=True ... project modules imported` in startup.log, and the installed exe at
`%LOCALAPPDATA%\Programs\CircuitViewer` is the fresh build. The skill rides the dock import chain
(app.main_window -> app.ai_dock -> tools.ollama_utils -> mcp_server.tools -> core.skills), so it is
bundled in the frozen build and can be exercised live from the AI dock (see loose end 2); the
deterministic verification of the skill stays repo-side (`tools/verify_overvoltage_skill.py` +
pytest — neither ships in the exe, and the exe has no skill CLI hook); (3) *visualization* — pick up
next so manual GUI checks exercise current code. Other open items unchanged: 5g's definitional marker list
stays a heuristic (widen `is_definitional_question()` first if a real data question is ever mistaken
for a definition); selector persistence still deferred (the missing-model fallback is implemented).
Arms A/B/C remain not comparable to any post-5g benchmark (prompt + turn orchestration changed).
One loose end remains:
  2. Live AI dock manual check: `app/ai_dock.py` drives the same `execute_session_tool()` path as
     `tools/benchmark_ollama.py`, but a real human prompt typed into the running dock widget (not the
     headless benchmark) has not been explicitly confirmed since SYSTEM_PROMPT was updated to guide toward
     `load_solve_getvoltages` — worth a quick live check before considering the dock path fully exercised.

## Checks
selfcheck: .venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
tests: .venv\Scripts\pytest.exe

## Notes / future cleanup
- TEMPORARY, **deliberate technical debt** — `build_session_context_message()` (`tools/ollama_utils.py`)
  is now a TWO-state message: "not loaded", or "loaded: 'X'". The third state
  (`(solved)` / `(loaded but not yet solved)`) is **gone**. `is_solved` is no longer read by it.
  Rationale: the message is injected near the FRONT of the list (`app/ai_dock.py:487-490`), so it sits
  in the provider's cached prefix and any change to it invalidates everything after it. Nothing is lost —
  **tool RESULTS are the authoritative solved-state signal**: `mcp_server/tools.py:192-196` returns
  `ok=False` with "call `solve_powerflow` first" for an unsolved circuit, and `load_circuit` returns
  `is_solved` in its envelope. A hardcoded "solved" was explicitly rejected: it would make the model
  claim a solve that never happened, which is the exact 5g failure mode this message exists to prevent.
  **Restore the solved/unsolved wording when the solving-logic work lands** — truthfully, by reading
  `is_solved`, never as a constant. `test_session_context_is_identical_solved_or_not` guards this.
- This does **NOT** make every request cache-hit, and was not expected to. Two invalidations survive it:
  the `unloaded -> loaded` transition (the biggest one, and the `load the circuit` turn that logged
  1024 instead of 2560 cached tokens) and the circuit *name* changing between loads. Step 3 below is
  what actually attacks those.
- OPEN — **prompt-cache Step 3** (move `build_session_context_message()` to the END of the message list).
  Flagged only, **NOT done**, and gated on the measured hit rate from one real conversation now that
  Step 1 (`bb770dc`) reports it. It contradicts the 5g structural fix on purpose, so it is a decision
  to revisit, not a chore. See the prompt-cache section above. The two-state change above is a strictly
  smaller band-aid and does not substitute for it.
- UNVERIFIED from docs, answerable only by the Step 1 log: **Groq's minimum cacheable prefix size.**
  The section stating it never rendered across four fetches, and OpenAI's/Anthropic's thresholds are not
  Groq's — our ≈1,421-token prefix being above theirs proves nothing. If the live hit rate comes back
  near 0%, this is the first thing to check, not the message ordering.
- CLOSED — the Groq live end-to-end check happened 2026-09-28 with a real key: round 1 executed
  `mitigate_overvoltage` live (the grounded answer came back). It then exposed the 400
  `tool_use_failed`, which took TWO wrong diagnoses to root-cause and was finally traced to the
  one-tool-round cap (Current state). **The tool is verified; what remains unverified is the
  multi-round loop** — the falsification test above must pass on the shipped binary.
- Gemini's live check DID happen this session (a real prompt returned a grounded answer with real bus
  voltages, and the tools-less round 2 returned prose), which also confirmed "omit tools ⇒ text-only"
  — but on the OLD worker code. Gemini is deliberately NOT on the multi-round policy in this step.
- OBSERVATION, worth revisiting separately — **a dead turn leaves a dangling user request in the
  history, and a later turn can act on it.** In the recorded session, the "fix the overvoltage" turn
  died with its request unanswered; the NEXT message was "hi", and the model then called
  `mitigate_overvoltage(apply=True)` — mutating the circuit on a turn whose user text was "hi". Two
  things are entangled: (a) a failed turn arguably should not leave an unsatisfied request in the
  conversation, and (b) `mitigate_overvoltage` **defaults to `apply=True`**, so a mis-timed call
  changes the circuit with no explicit user confirmation. Neither is fixed by the multi-round work;
  both deserve a deliberate decision rather than a drive-by.
- REJECTED, and why — **synthesizing an answer from tool results** when round 2 fails. It would let
  the app write a power-engineering answer (voltages, tap positions) the model never produced, against
  this project's standing no-fabricated-results value. Only reconsider with explicit sign-off, and
  only as a last resort.
- DEFERRED — **a cycle detector.** The consecutive-repeat check catches A-A-A-A but not A-B-A-B. The
  8-call ceiling bounds that by design, so it is not urgent; add it only if live usage shows a model
  alternating between two tools.
- DEFERRED — **Gemini may deserve the same multi-round policy.** It is a one-line entry in
  `TOOL_LOOP_POLICY`, not a redesign. Deliberately not done now: the evidence is one Groq model, and the
  local `llama3.1:8b` over-calling case is exactly why one provider at a time is safer than all three
  at once.
- `GEMINI_MODEL = "gemini-3.5-flash-lite"` and `GROQ_MODEL = "openai/gpt-oss-120b"` are hardcoded literals
  by design (no model pickers at this scope). Both will need bumping as providers rotate models; re-check
  ai.google.dev/gemini-api/docs/models and console.groq.com/docs/models when the providers start mattering.
- Groq free tier is 30 RPM / 1K requests-per-day. A turn now costs **one request per round**, not a
  fixed two: 3 on a typical fix (read → fix → narrate), and up to `MAX_TOOL_CALLS_PER_TURN + 2` in the
  worst case. Budget roughly ~300 prompts/day instead of ~500. Retry/backoff is deliberately not
  implemented.
- `requirements.txt` does not list `httpx`, although tools/ollama_utils.py and tools/gemini_utils.py
  both import it and it is installed in .venv. Pre-existing, not introduced here; worth adding so a
  fresh environment can run the AI path.
- Python 3.14 faulthandler on Windows logs first-chance CLR exception 0xe0465043 from opendssdirect C backend during pytest import, but execution completes normally with exit code 0.
- core/results.py imports get_voltage_violations from core/session.py mid-file; the shared classifier belongs in core/models.py (or a small core module) so results.py doesn't depend on the session.
- classify_bus_voltage accepts either a float or a BusInfo; check whether the float branch is still used, and remove it if not.
- get_all_voltages / get_violations / get_compact_voltages overlap; consolidate later.
- Confirm BusInfo.is_estimated is preserved after Solve (solve() replaces bus objects).
- The installed CircuitViewer.exe was stale (predated 5e/5d/5g); REBUILT and reinstalled 2026-09-27,
  verified in the frozen build. Stale again after the overvoltage-skill merge; REBUILT and reinstalled
  2026-09-28 (frozen selfcheck exit 0, zero PyInstaller missing modules). REBUILT + reinstalled again
  2026-09-28 after the Groq round-2 guard fix AND again after the live-GUI-refresh fix (both frozen
  selfcheck exit 0; installed exe timestamp verified == dist) — the build the 3-provider live
  re-verification and the GUI live check must run against. Re-run build_exe.bat +
  tools/install.ps1 after further merges.
- tools/test_ollama_client.py still imports `re` but no longer uses it (leftover from moving
  extract_tool_calls into tools/ollama_utils.py); drop it next time that file is edited.
- app/ai_dock.py runs tools in-process through tools/ollama_utils.execute_session_tool() and
  create_server(session), so the dock path is not covered by tests/test_smoke_stdio.py.
- OPEN DESIGN DECISION - do not build either side silently: a proper 4th MCP tool (e.g.
  list_available_circuits) vs. relying on a richer static error hint for circuit-path discovery. FIX B
  only corrected existing hardcoded example paths and added one example to the not-found hint; there is
  no directory-listing logic anywhere yet. The approach needs to be chosen first.
- Only circuits/13Bus/ holds .dss files right now (IEEE13Nodeckt.dss, IEEE13Bus_combined.dss), so both
  SYSTEM_PROMPT entries are 13-bus variants and "load the 13 bus feeder" is ambiguous between them.
  Tied to the design decision above.
- tools/benchmark_ollama.py persists only tool-call names per round trip (no arguments, no tool
  responses), which is why the loop investigation needed a scratch probe in %TEMP%. Persist both if
  that question comes up again.