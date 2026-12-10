# The AI dock in the PowerCopilot editor

The AI panel is now part of the new editor. This page is for someone who is **not**
a developer: it says what you will see, and how to check each thing yourself.

Every check below was run by the person who wrote this page, and the "Expect"
lines are copied from what it actually printed.

---

## 1. There is an AI tab

**Goal.** The AI panel is really there, next to Symbols and Properties.

**Do.**

```powershell
.\.venv\Scripts\python.exe main.py circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect.** Down the **right-hand** edge there are now **three** tabs: **Symbols**,
**Properties** and **AI Assistant**. Click **AI Assistant**.

**If it differs.** If there are only two tabs, you are on an older build. Run
`git log --oneline -3` and say what you see.

---

## 2. Choosing Ollama says "not enabled yet"

**Goal.** PowerCopilot uses Groq. Picking Ollama tells you so, instead of failing
quietly or hanging.

**Do.** In the AI tab, set **Provider** to **Ollama**, type anything in the box at
the bottom, and press **Send**.

**Expect.** One line in the chat, in yellow, that says **"Not enabled yet"** and
explains that PowerCopilot uses Groq and that the Ollama code is still there.
Nothing else happens: no error box, no waiting.

**If it differs.** If the app tries to start Ollama, or the chat goes blank, paste
what you saw.

---

## 3. Entering your Groq key

**Goal.** You only have to type your key once.

**Do.**

1. Start PowerCopilot.
2. Click **Options** in the menu bar, then **Edit AI API Key...**.
3. Paste your Groq key into the **Groq** box. The text is hidden as you type.
4. Click **Save**.

**Expect.** The status line says **"AI API key saved."** and the dialog closes.
Your key is stored in this computer's settings and is found automatically next
time. It is never printed, never written into a log, and never shown again.

**If you already had a key in the old program.** It is copied across for you the
first time. You do not need to paste it again. If Groq still says it has no key,
check **Options > Edit AI API Key...** again.

**If it differs.** If the dialog does not open, or Save does nothing, paste what
you saw.

---

## 4. The five status texts and what each one means

**Goal.** The short line at the bottom of the window tells you what the AI can see,
in plain words. There are exactly five, and each means one thing.

**Do.** Open `circuits\13Bus\IEEE13Nodeckt.dss` with **File > Open Circuit...**,
then look at the AI line near the middle of the bottom status bar.

**Expect** — and what each text means:

| Text you see | What it means | What happens when you Send |
|---|---|---|
| `AI: nothing to see` | The canvas has no circuit at all. A question is still allowed; the AI is told there is nothing drawn. | The question goes out. No compile, no solve. |
| `AI: drawing has problems` | The circuit has errors the validator cannot compile. A question is **refused** in the chat. | The question stays in the box. The validator's own sentences appear as chat messages. |
| `AI: will refresh when you ask` | The drawing exists but has not been compiled or has changed since the last compile. | On Send, the app compiles, writes the snapshot, and solves — all automatically, before the question goes out. One refresh line: `The AI's view of your drawing was refreshed (HH:MM:SS).` |
| `AI: up to date` | The drawing is compiled and current. Nothing changed. | The question goes out. No compile, no solve, no snapshot write, no log line. |
| `The engine no longer matches the drawing. AI changes are not saved to the drawing.` (in red) | The engine holds an AI change that is **not** in your drawing. The AI's fix is in the engine only. | On Send, the app recompiles your drawing first, discarding the AI's fix, and logs that it did so. |

**If it differs.** If the line says something else, paste the exact text.

---

## 5. Edit, then ask — no manual step

**Goal.** The AI always answers about the latest drawing, with no manual compile or
publish step from you.

**Do.**

1. Open `circuits\13Bus\IEEE13Nodeckt.dss` with **File > Open Circuit...**.
2. The AI line should read **`AI: will refresh when you ask`**.
3. Drag any symbol to a new place, or change a parameter in the OpenDSS script panel.
4. The AI line should still read **`AI: will refresh when you ask`**.
5. Type **"what is the lowest voltage bus?"** into the AI box and press **Enter**.

**Expect.**

* The AI line changes to **`AI: up to date`** — the app compiled your drawing, wrote
  the snapshot, and solved, all by itself, before the question went out.
* The Message Log gains exactly one line:
  **`The AI's view of your drawing was refreshed (HH:MM:SS).`**
* The chat shows the AI calling its tools and answering about the circuit **as you
  last drew it**, with the right numbers.

**What this means.** The drawing you see and the circuit the AI measures are the same
one. You never publish by hand — Send does it.

**If it differs.** If the AI line stays on "will refresh" after the question, or the
chat answers about a stale circuit, paste the Message Log line and the exact question.

---

## 6. When the AI fixes the circuit, the fix lands in your drawing

**Goal.** The AI's fix is written into the drawing itself, so you can see it and
Compile/Solve keep it.

**Do.**

1. Open the 13-bus and type **"fix the overvoltage"** into the AI box, then press
   **Enter**. (No manual compile needed — the question compiles and solves for you.)
2. When it finishes, look at the voltage badge over bus **rg60** and at the
   Message Log.
3. Now choose **Study > Compile**, then **Study > Solve**.
4. Press **Ctrl+Z** once.

**Expect.**

* The rg60 badge changes to **1.0498 pu** the moment the AI finishes — in colour,
  not grey — and the Message Log says
  **"The AI's fix is now part of your drawing: reg1 tap 8; reg2 tap 5; reg3 tap 8."**
* The script panel now shows `tapnum=8` (and 5, 8 on the other regulators) plus
  `enabled=no` on their `new regcontrol.` lines — that IS the fix, as drawing data.
* After **Study > Compile** and **Study > Solve** the badge still reads
  **1.0498 pu**: the compile rebuilt the FIXED circuit, because the fix is part
  of the drawing now, not something living only inside the engine.
* One **Ctrl+Z** removes the whole AI fix in a single step, and the script panel
  returns to the original text.

**What this means.** The drawing stays the single source of truth: the AI's fix
is merged into it as ordinary, undoable, editable data. Compile and Solve always
work on what is on the drawing right now. (A change the drawing cannot express
keeps the old warning: the bottom message says the engine changed but the
drawing did not, and the badges go grey.)

**If it differs.** If the badge stays at 1.056, or the fix does not survive
Compile, paste the Message Log lines. If your other symbols moved or disappeared,
that is a fault — save your project and paste what happened.

---

## 7. Checking that Groq really works

**Goal.** Prove the whole path works: your key, the model, and the circuit tools
returning the right numbers.

**Do.**

```powershell
.\.venv\Scripts\python.exe tools\groq_live_check.py
```

**Expect** (measured on this machine):

```text
PASS  a key is saved (56 characters). The key itself is not shown.
PASS  Groq listed 11 models.
PASS  openai/gpt-oss-120b is available.
PASS  the model answered in 0.7s (144 characters).
      the model called: load_solve_getvoltages
      load_solve_getvoltages returned 16 buses
      lowest voltage: 0.9608 pu at bus 611
PASS  the tools returned the 13-bus correctly, in 1.4s.
ALL CHECKS PASSED. Groq works from PowerCopilot as a prototype.
```

The times will differ, and the model list may grow. The numbers **16 buses** and
**0.9608 pu at bus 611** are the reference 13-bus values — the same ones
`--selfcheck` prints, which is what makes this an independent check rather than
the AI agreeing with itself.

**Your key is never printed.** The check only ever says how many characters it
found.

**If it differs.**

* **"No key found"** — do section 3 first, then run it again.
* **"Could not reach Groq"** — check your internet connection.
* **"Groq rejected the API key (401)"** — your key was refused. It may have been
  revoked. Enter a new one (section 3).
* **"is NOT in the live list any more"** — the model in the code has been retired.
  The check prints what Groq offers and asks **you** to choose. Put your choice in
  `GROQ_MODEL` near the top of `tools\groq_utils.py`. **The check will not pick
  for you.**
* **"the model answered without calling any tool"** — the model talked instead of
  measuring. Ask it again, or phrase the question more directly.

---

## 9. The owner's hand-check: is Groq really OK *in the program*?

**Goal.** Prove the AI works in the real window with your own key — the one thing
`tools/groq_live_check.py` cannot do, because it drives the worker directly rather
than through the window. Everything below is a person clicking; nothing here is
automated, which is exactly why it has not been done yet.

**Do.**

1. Start PowerCopilot the normal way (`.\.venv\Scripts\python.exe main.py`).
2. **Options > Edit AI API Key...** Paste your Groq key and save. The status line
   should say **"AI API key saved."**
3. Click the **AI** tab on the right edge. The provider box should read **Groq**.
4. Open `circuits\13Bus\IEEE13Nodeckt.dss` with **File > Open Circuit...**.
   The AI line along the bottom should read **`AI: will refresh when you ask`**.
5. Type **"solve it and tell me the lowest voltage bus"** and press Enter.
6. Place one symbol on the canvas and look at the AI line again.

**Expect.**

| Step | What you should see |
|---|---|
| 4 | `AI: will refresh when you ask`. Do **not** compile by hand — the program compiles on Send. |
| 5 | The chat shows the tool call, then an answer naming the lowest voltage. Against the 13-bus it should be **0.9608 pu at bus 611**. The Message Log gains one line: `The AI's view of your drawing was refreshed (HH:MM:SS).` **No red warning along the bottom, and the voltage badges are still in colour** — measuring the drawing you are looking at changes nothing. |
| 6 | The AI line changes to `AI: will refresh when you ask` again (your edit changed the drawing). Ask **any** question and it compiles + solves + writes the snapshot all automatically, then answers about your latest drawing. |

**If it differs.**

* **"Preflight error — No Groq API key saved"** — step 2 did not save. Do it again.
* **A red "The engine no longer matches the drawing" with grey badges after step 5** — the AI changed the engine, which is correct. This is **not** a regression; it means the AI was allowed to try a fix. Place a symbol (step 6) and ask any question — the program will compile your drawing, discard the AI's fix (logged), and answer about your actual drawing.
* **An answer with no numbers** — the model talked instead of calling a tool. Ask again, and if it repeats run section 7 and paste its output.
* **The Message Log has no "refreshed" line after the first question** — the snapshot was not written. Paste the exact Message Log.
* **The chat is blank after an error** — paste the Message Log. It should have a plain sentence, never a stack trace and never your key.

**Until every row above has been seen once by a person**, the honest statement
about Groq is: *live transport and one tool round trip verified by script; the
in-window experience with a real key is unverified.*

---

## 8. Numbers you can check without the AI at all

**Goal.** Prove the circuit maths is right, independently of anything above.

**Do.**

```powershell
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
.\.venv\Scripts\python.exe tools\verify_hand_calc.py
```

**Expect.**

* The first prints `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
  `SELFCHECK: PASS`, with **16 buses** and **38 elements**.
* The second prints
  `FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)`.

The second is a **hand calculation** worked out on paper and then in code. It
does not use OpenDSS and it does not use the AI. If both of these pass, then the
numbers the AI reports are trustworthy.

**If it differs.** Anything other than `SELFCHECK: PASS` or `match: True` is a
fault. Paste the whole output.

---

## 9. Running the whole test suite

**Goal.** One command that checks everything, including all the AI work.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest
```

**Expect.** A summary line ending in **`passed`** and no `FAILED` lines. The count
itself is deliberately **not written down here** — it grows every time a fix
lands, and a pinned number goes stale and teaches people to ignore it. What
matters is that nothing **failed**.

**Do not** run plain `pytest` — it cannot find this project's own modules and
will report errors that are not real. **Do not** add `-q`: the summary line is
what you are reading.

**If it differs.** Paste the last 20 lines, including any `FAILED` lines.

---

## What is still future work

None of this is built yet, and none of it is needed for the AI to work today:

| Future work | What it would mean |
|---|---|
| Turn Ollama on | Ollama is deliberately off. Its code is still here and tested; turning it on is one switch in `app/ai_settings.py`. |
| Bring Gemini back | Hidden for now. Its code is untouched. |
| Let the AI edit the drawing | Today the AI can only measure and try fixes in the engine. Making it place symbols would go through undoable steps. |
| Split `mitigate_overvoltage` into plan and apply | Today it applies. A "show me what you would change" step first would be safer. |
| An allowed folder that works in the packaged `.exe` | The AI reads circuits from a folder beside the program. In the built `.exe` there is no such folder yet, and the repo's `circuits` folder is **read-only under `C:\Program Files`**, so the snapshot cannot be written there at all. See the note below. |
| Where the AI's API key lives | Today the key is **plain text** in `HKCU\Software\GridOrch\PowerCopilot\apiKeys\groq` (Windows registry, no encryption). That is the same trade the old viewer made and is acceptable for a prototype. Moving it to the Windows Credential Manager is better but needs a **new dependency and an owner decision**, so it is not done. |

### Where the AI's snapshot must live for the packaged exe (step 15)

**Measured, not guessed.** With the allowed root pointed at a folder under
`C:\Program Files`, writing the snapshot fails immediately and the program says
so in plain words rather than crashing:

```text
The AI's folder could not be created at C:\Program Files\...\circuits\_canvas:
[WinError 5] Access is denied.
```

That is handled, but it means the AI would be **permanently blind** in a packaged
build, with no way to fix it from the interface. So step 15 must also:

1. put the drawing snapshot under
   `%LOCALAPPDATA%\GridOrch\PowerCopilot\canvas\current.dss`, which is writable
   for a normal user; and
2. let the sandbox accept that **one extra path** — or set
   `CIRCUIT_ALLOWED_ROOT` to it on first run.

Neither has been done. Until it is, "the AI works" is true of the source-tree run
and **unproven for the exe**.