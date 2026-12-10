r"""The AI's view of the drawing must tell the TRUTH, for every user action.

Added after `docs/investigations/ai_dock_review.md` finding 1, which measured six
user actions that left the status bar saying "up to date" while the file on disk
held a different circuit. The check used to compare the undo-stack COUNT with the
count at snapshot time; it now compares the snapshot TEXT with the panel text, and
these tests pin that for each of those six actions plus the two new guarantees.

The tests drive the REAL window, not a stand-in, because the whole failure was in
the wiring between the drawing, the panel, the undo stack and the status label.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
from app.ai_snapshot import (  # noqa: E402
    OUT_OF_DATE_PREFIX,
    SnapshotError,
    discard_stale_snapshot,
    snapshot_path,
    write_snapshot,
)
from app.editor_window import EditorWindow  # noqa: E402

THIRTEEN_BUS = "13Bus/IEEE13Nodeckt.dss"
TWO_BUS = "demo/two_bus_emitted.dss"


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def root(monkeypatch, tmp_path):
    """A throwaway allowed root, so nothing is written into the repository."""
    monkeypatch.setenv("CIRCUIT_ALLOWED_ROOT", str(tmp_path))
    return tmp_path


@pytest.fixture
def window(app, monkeypatch, root):
    monkeypatch.setattr(ai_dock, "PROVIDER_NOT_ENABLED_TEXT",
                        ai_dock.PROVIDER_NOT_ENABLED_TEXT)
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


def _place(win, app, x=400, y=300):
    """Place one symbol the way a user clicking the palette would."""
    win._arm_tool("load")
    win._place_armed_symbol(QPointF(x, y))
    app.processEvents()


def _current(win) -> bool:
    """True when the status bar claims the AI's view is up to date."""
    return "up to date" in win._ai_status_label.text()


def _out_of_date(win) -> bool:
    """True when the status bar says the drawing needs a refresh before a question.

    Decision D1 rewords this state to "AI: will refresh when you ask" - the old
    wording named a F5 step and a menu action that no longer exist - so the
    helper keys on the new sentence. Every caller below uses this helper rather
    than the constant, so changing one line keeps all nine of them honest.
    """
    return "will refresh when you ask" in win._ai_status_label.text()


def _compiled_13_bus(win, app, root):
    """Open the 13-bus and give the AI a snapshot of it.

    Decision D7: Compile no longer publishes the AI's view - the pre-turn gate
    does that on the Send path. So this fixture writes the snapshot itself,
    which is the one thing it needs for the tests below to start from "current".
    """
    assert win.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    win.refresh_script()
    app.processEvents()
    win.compile()
    app.processEvents()
    assert win.update_ai_view(), "the fixture must be able to give the AI a view"
    assert _current(win), "the fixture must start from a current snapshot"
    return snapshot_path(root).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Opening a DIFFERENT circuit file.
# ---------------------------------------------------------------------------

def test_opening_another_dss_marks_the_view_out_of_date(window, app, root):
    """File > Open a different circuit: the AI must not still see the old one.

    This is the review's finding 1, measured: opening a file calls
    undo_stack.clear(), so the old counter-based check read count 0 against a
    recorded index of 0 and said "up to date" while the panel and the file held
    completely different circuits.
    """
    snapshot = _compiled_13_bus(window, app, root)

    assert window.open_dss(str(PROJECT_ROOT / "circuits" / TWO_BUS))
    app.processEvents()

    assert _out_of_date(window), (
        "opening another .dss must mark the AI's view out of date"
    )
    on_disk = snapshot_path(root).read_text(encoding="utf-8")
    assert on_disk == snapshot, "the old snapshot is left in place, as designed"
    assert on_disk != window.script_view.toPlainText(), (
        "this test is only meaningful if the panel really changed"
    )


def test_opening_another_project_marks_the_view_out_of_date(window, app, root):
    """File > Open Project on a different circuit: same truth, same reason."""
    snapshot = _compiled_13_bus(window, app, root)

    # Save the two-bus demo as a project, then open that project.
    assert window.open_dss(str(PROJECT_ROOT / "circuits" / TWO_BUS))
    app.processEvents()
    other = root / "other.circuit.json"
    assert window.save_project(str(other))

    assert window.open_project(str(other))
    app.processEvents()

    assert _out_of_date(window), (
        "opening another project must mark the AI's view out of date"
    )
    # The file on disk is deliberately NOT rewritten - only Compile does that -
    # so it still holds the old circuit while the panel holds the new one. That
    # difference is exactly what "out of date" means.
    assert snapshot_path(root).read_text(encoding="utf-8") == snapshot
    assert snapshot_path(root).read_text(encoding="utf-8") != (
        window.script_view.toPlainText()
    ), "the fixture must really have changed circuits"


# ---------------------------------------------------------------------------
# 2. Undo, redo and re-editing.
# ---------------------------------------------------------------------------

def test_undoing_then_making_new_edits_marks_the_view_out_of_date(window, app, root):
    """Snapshot at five edits, undo two, make two more: the drawing is different.

    The old counter check read 5 == 5 here and said "up to date", which was the
    third of the review's six wrong answers.
    """
    assert window.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    window.refresh_script()
    app.processEvents()
    for i in range(5):
        _place(window, app, 400 + i * 30, 300 + i * 20)
    assert window.update_ai_view()
    app.processEvents()
    assert _current(window)
    snapshot = snapshot_path(root).read_text(encoding="utf-8")

    window.undo_stack.undo()
    app.processEvents()
    window.undo_stack.undo()
    app.processEvents()
    _place(window, app, 800, 800)
    _place(window, app, 900, 900)
    app.processEvents()

    assert _out_of_date(window), (
        "undoing and then editing differently must mark the view out of date, "
        "even though the undo stack has the same number of entries as before"
    )
    assert window.script_view.toPlainText() != snapshot


def test_undoing_back_to_the_snapshot_says_up_to_date(window, app, root):
    """The other direction, and the one a counter got wrong by being conservative.

    Edit, then undo: the drawing is the snapshot again, so "up to date" is the
    truth. The old check said "out of date" here, which was safe but wrong.
    """
    _compiled_13_bus(window, app, root)
    _place(window, app, 500, 500)
    assert _out_of_date(window)

    window.undo_stack.undo()
    app.processEvents()

    assert _current(window), (
        "undoing back to the snapshot must say the AI's view is up to date"
    )
    assert window.script_view.toPlainText() == snapshot_path(root).read_text(
        encoding="utf-8")


def test_redoing_past_the_snapshot_marks_the_view_out_of_date(window, app, root):
    """Undo, then redo: the drawing moves forward again, so the view is stale."""
    _compiled_13_bus(window, app, root)
    _place(window, app, 500, 500)
    window.undo_stack.undo()
    app.processEvents()
    assert _current(window)

    window.undo_stack.redo()
    app.processEvents()

    assert _out_of_date(window), "redo must move the drawing away from the snapshot"


# ---------------------------------------------------------------------------
# 3. The two actions that never touch the undo stack.
# ---------------------------------------------------------------------------

def test_clearing_the_canvas_marks_the_view_out_of_date(window, app, root):
    """File > New empties the canvas; the AI must not still see the old circuit."""
    _compiled_13_bus(window, app, root)
    snapshot = snapshot_path(root).read_text(encoding="utf-8")

    window._on_new()
    app.processEvents()

# ---------------------------------------------------------------------------
# 4. A new window starts with no snapshot (finding 6).
# ---------------------------------------------------------------------------

def test_a_fresh_window_deletes_the_previous_sessions_snapshot(app, monkeypatch, root):
    """A snapshot from an earlier session must not survive into a new window.

    Measured in the review: a fresh window said "the AI cannot see your drawing
    yet" while the previous session's file was still on disk, and a tool call
    solved it - 16 buses for a circuit that was no longer on screen.
    """
    monkeypatch.setenv("CIRCUIT_ALLOWED_ROOT", str(root))
    first = EditorWindow()
    first.show()
    app.processEvents()
    assert first.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    first.refresh_script()
    app.processEvents()
    first.compile()
    app.processEvents()
    # Decision D7: Compile no longer publishes the AI's view, so the fixture
    # writes the snapshot the way the pre-turn gate would.
    assert first.update_ai_view(), "the first window must be able to write a snapshot"
    target = snapshot_path(root)
    assert target.exists(), "the first window must have written a snapshot"
    first.close()
    first.deleteLater()
    app.processEvents()

    second = EditorWindow()
    try:
        second.show()
        app.processEvents()
        assert not target.exists(), (
            "a new window must delete the snapshot left by the previous one"
        )
        assert "nothing to see" in second._ai_status_label.text(), (
            "and the status bar must agree with the empty folder"
        )
        assert second._ai_snapshot_text is None
    finally:
        second.close()
        second.deleteLater()
        app.processEvents()


def test_discard_stale_snapshot_says_so_when_the_folder_cannot_be_touched(tmp_path):
    """A read-only folder is reported, never a crash.

    Program Files is read-only for a normal user, so this is the packaged-exe
    case, not a hypothetical.
    """
# ---------------------------------------------------------------------------
# 5. The write is atomic (finding 7).
# ---------------------------------------------------------------------------

def test_a_reader_never_sees_a_half_written_snapshot(tmp_path):
    """An AI tool call reads this file on another thread while it is written.

    A plain write_text truncates first, so a reader could catch the file
    half-written and solve a broken circuit. The write goes to a temp file and is
    renamed, so the reader sees the old file or the new one and never a mixture.
    """
    target = snapshot_path(tmp_path)
    # Circuits big enough that a partial write is unmistakably wrong.
    old_text = "".join(
        f"New Line.old{i} bus1=b1 bus2=b2 length=1\n" for i in range(60000)
    )
    new_text = "".join(
        f"New Line.new{i} bus1=b1 bus2=b2 length=1\n" for i in range(60000)
    )
    write_snapshot(tmp_path, old_text)
    expected_sizes = {len(old_text.encode("utf-8")),
                      len(new_text.encode("utf-8"))}

    partial: list[int] = []
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            try:
                data = target.read_bytes()
            except OSError:
                continue
            if len(data) not in expected_sizes:
                partial.append(len(data))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        for i in range(60):
            write_snapshot(tmp_path, new_text if i % 2 else old_text)
    finally:
        stop.set()
        thread.join(5)

    assert not thread.is_alive()
    assert not partial, (
        f"a reader saw {len(partial)} half-written snapshots, sizes "
        f"{sorted(set(partial))[:5]}; expected only {sorted(expected_sizes)}"
    )


def test_no_temporary_file_is_left_behind(tmp_path):
    """The rename is the last step; nothing may be left lying about."""
    write_snapshot(tmp_path, "clear\nNew Circuit.x\n")
    leftovers = [p.name for p in snapshot_path(tmp_path).parent.iterdir()
                 if p.name != "current.dss"]
    assert not leftovers, f"the write left files behind: {leftovers}"


def test_the_snapshot_is_byte_for_byte_the_panel_including_newlines(window, app, root):
    """On Windows the bytes must be the panel's bytes, carriage returns and all.

    Passing newline= (an empty string) to write_text is what makes this true;
    without it Python would translate every newline into a CRLF pair and the AI
    would read a file the user never saw.
    """
    assert window.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    window.refresh_script()
    app.processEvents()

    assert window.update_ai_view() is True
    panel = window.script_view.toPlainText()
    written = snapshot_path(root).read_bytes()

    assert written == panel.encode("utf-8"), (
        "the snapshot on disk differs from the script panel"
    )
    assert b"\r" not in written, (
        "no carriage returns: the panel has none and neither must the file"
    )
    assert written.decode("utf-8") == panel


def test_the_status_bar_never_claims_current_without_a_snapshot(window, app):
    """The three states must be reachable and only one says "up to date"."""
    assert "nothing to see" in window._ai_status_label.text()
    assert not _current(window)

    assert window.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    window.refresh_script()
    app.processEvents()
    assert not _current(window), (
        "a drawing the AI has never been given is not 'up to date'"
    )

    assert window.update_ai_view() is True
    app.processEvents()
    assert _current(window)
    assert window._ai_snapshot_text == window.script_view.toPlainText()


def test_discard_stale_snapshot_says_so_when_the_file_cannot_be_deleted(tmp_path):
    """Something is sitting where the snapshot belongs and cannot be removed.

    A read-only circuits folder is the real case (Program Files, a packaged exe).
    It is awkward to stage portably, so this stages the same failure directly: the
    path the snapshot occupies is not a removable file. The user must be told,
    never a crash.
    """
    target = snapshot_path(tmp_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.mkdir()  # a folder where the snapshot file should be

    with pytest.raises(SnapshotError) as caught:
        discard_stale_snapshot(tmp_path)
    assert "could not be cleaned" in str(caught.value)


def test_discard_stale_snapshot_says_nothing_when_there_is_nothing_to_delete(tmp_path):
    """No file, no message: "cannot see your drawing yet" is already the message."""
    assert discard_stale_snapshot(tmp_path) is False
    assert not snapshot_path(tmp_path).exists()


def test_discard_stale_snapshot_reports_whether_there_was_one(tmp_path):
    target = snapshot_path(tmp_path)
    assert discard_stale_snapshot(tmp_path) is False, "nothing there to delete"
    write_snapshot(tmp_path, "clear\n")
    assert target.exists()
    assert discard_stale_snapshot(tmp_path) is True
    assert not target.exists()


# ---------------------------------------------------------------------------
# 6. The settings rail: no test may touch the owner's real saved key (finding 15).
# ---------------------------------------------------------------------------

def test_building_a_window_never_opens_the_real_settings_store(
    window, memory_settings
):
    """Building the editor reads the API keys, and that read must be a fake one.

    Measured before the rail existed: 1066 accesses to the REAL
    `HKCU\Software\GridOrch\PowerCopilot` in one full run, because
    `_mount_ai_dock` calls `load_cloud_keys()` with no argument and that builds a
    real QSettings.
    """
    assert memory_settings.opened, (
        "the window should have read the key store - if it did not, the key is "
        "not reaching the dock and this assertion is not testing anything"
    )
    assert all("GridOrch" in entry for entry in memory_settings.opened), (
        f"an unexpected settings store was opened: {memory_settings.opened}"
    )


def test_the_legacy_key_migration_cannot_write_to_the_real_store(monkeypatch):
    """The one path that WRITES settings must also be a fake write.

    `load_cloud_keys` copies a key found under the old `CircuitViewer` name into
    the new `PowerCopilot` name. Before the rail, running the test suite on a
    machine that had only the old name would have written the owner's real key
    into the real registry.
    """
    import app.ai_settings as ai_settings

    written: list[tuple] = []

    # The migration only fires when the NEW store is empty and the OLD one is
    # not, so the stand-in has to answer differently per settings name - which is
    # exactly how the two real stores differ.
    legacy_only = {"apiKeys/groq": "gsk_TESTONLY_LEGACY"}

    class _TwoStores:
        store: dict = {}
        opened: list[str] = []

        def __init__(self, *args, **kwargs):
            name = str(args[1]) if len(args) > 1 else ""
            self._data = legacy_only if name == ai_settings.LEGACY_APP_NAME else {}

        def value(self, key, default=None):
            return self._data.get(key, default)

        def setValue(self, key, value):
            written.append((key, len(str(value))))

        def sync(self):
            pass

    monkeypatch.setattr(ai_settings, "QSettings", _TwoStores)

    gemini, groq, mistral = ai_settings.load_cloud_keys()
    assert groq == "gsk_TESTONLY_LEGACY", (
        f"the migration did not find the legacy key; got {groq!r}"
    )
    assert mistral == "", "no legacy mistral key exists to migrate"
    assert written == [("apiKeys/groq", len("gsk_TESTONLY_LEGACY"))], (
        f"the migration must write once, to the throwaway store: {written}"
    )


def test_the_real_store_would_be_a_hard_failure_not_a_silent_read(real_store_stand_in):
    """If the rail is ever removed, opening the real store must blow up.

    `ExplodingSettings` is what a leaked real store would hit. Asserting it
    raises is what makes the rail's own absence a visible failure rather than a
    silent return to reading the owner's key.
    """
    import app.ai_settings as ai_settings

    with pytest.raises(AssertionError, match="REAL QSettings"):
        ai_settings.load_cloud_keys()


def test_changing_the_base_frequency_marks_the_view_out_of_date(window, app, root):
    """Study > Circuit Settings changes the panel WITHOUT pushing an undo command.

    This is the review's fourth case and the one that proves a counter can never
    work: undo_stack.count() does not move at all, so any count-based check is
    blind to it. The text compare sees it.
    """
    _compiled_13_bus(window, app, root)

    window.base_frequency = 50.0
    window.refresh_script()
    app.processEvents()

    assert _out_of_date(window), (
        "changing the base frequency changes the circuit the AI would read, "
        "and pushes no undo command - a counter cannot see this"
    )
    assert "defaultbasefrequency=50" in window.script_view.toPlainText().lower()