WORKING RULES (every chunk obeys this file)

1. REPLY STYLE. Write to the owner in SIMPLE WORDS and short sentences, as if explaining to a smart person who is not a
   programmer. Small tables for numbers. Code and file names are fine.
2. START OF EVERY SESSION. Read AGENTS.md, CLAUDE_BRIEFING.md, docs/ROADMAP.md, this file, and every file the chunk names.
   Record the baseline: pytest counts (read from the JUnit XML; floor = the ACTUAL number), `main.py --selfcheck
   circuits\13Bus\IEEE13Nodeckt.dss` (16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS), tools\verify_hand_calc.py
   (0.960856 match True), `tools\gui_smoke_loop.py --runs 5 --platform windows` (exit {0: 5}, 0 tracebacks, 0 non-FPC
   fatals). They must stay unchanged except for new tests. If the tree is not clean at the start, or pytest differs between two
   consecutive runs, STOP and say so.
3. CODE RULES. Minimal diffs outside app/. No new dependencies. One implementation per capability: search before writing.
   Never modify the owner's .dss files. PROTECTED unless the chunk says otherwise: app/ai_dock.py, mcp_server/,
   tools/ollama_utils.py, tools/groq_utils.py, core/skills/, core/session.py, app/main_window.py, app/inspector.py.
   No getattr(x, name, default) and no `except Exception: pass/continue` in new code. Connect real Qt signals (a signal is not
   a virtual method). No hard-coded voltage limits. mcp_server never imports opendssdirect or PySide6 and never prints.
4. TEST RULES. Drive the REAL window with real QMouseEvent / QWheelEvent / QKeyEvent / QAction, never a detached object.
   Visual claims get a rendering test (widget.grab() and check pixels) wherever possible. Extend the AST duplicate-definition
   test to every new method. No pinned counts: assert relationships (for example set(PALETTE) == set(SYMBOLS) minus a named
   exception). For EVERY behaviour fix: after writing the test, temporarily undo the fix, show the test FAILS, then restore it,
   and record "test fails without fix: yes/no". A test that cannot fail does not count.
5. HONESTY. Label claims READ / RAN / INFERRED / UNKNOWN with file:line. Anything only the owner's eyes can judge ("looks
   good") is UNVERIFIED until he confirms. Never say a command passed unless you ran it. If a pre-registered target is missed,
   report the miss; never loosen a tolerance to pass.
6. PROCESS. Write the pre-registered outcomes into the chunk's report file BEFORE writing code; add actual vs pre-registered
   afterwards. Code and docs in SEPARATE commits. Do not push. Never touch the Windows registry. Never print, log or commit
   an API key. Edit documents with the editor tool, never a PowerShell -replace over files, and run `git diff --stat` after
   every doc edit. Keep command output small (counts, Select-Object -First/-Last, write long output to a file).
7. CONTEXT. If you are running low: finish the current step, commit only green work, write
   docs/investigations/handoff_next.md (done / not done / the exact next step), and STOP. Never leave a half-built tree.
8. FINAL OUTPUT (simple words, one page): what was met or missed with numbers; "test fails without fix: yes/no" per fix; files
   changed; what is UNVERIFIED or UNKNOWN. Then run and show: git status; git log --oneline -8; pytest counts; the 13-bus
   --selfcheck; tools\verify_hand_calc.py; the smoke loop's last 5 lines; Select-String -Path mcp_server\*.py -Pattern
   "opendssdirect|PySide6|print\(|0\.95|1\.05" (must print nothing). Then STOP.
9. STOP CONDITIONS. pytest below the floor; selfcheck or hand calc changed; smoke loop shows a traceback or a non-FPC fatal;
   a protected file needs editing; a test cannot be made to fail without its fix; a key would be exposed.
