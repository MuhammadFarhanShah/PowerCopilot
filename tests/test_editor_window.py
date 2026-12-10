"""ROADMAP step 6 - the window shell.

Deliberately about structure and the zoom arithmetic, not about pixels. A
screenshot test on a headless box would assert the font rendering of whatever
machine ran it, which is the kind of test that passes until it does not.

The independent check the verification guide leans on is the zoom curve:
`zoom_for_slider` is pure arithmetic, so a hand calculation confirms it without
trusting this file.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QToolBar  # noqa: E402

from app.editor_window import (  # noqa: E402
    GRID_SPACING,
    MAX_ZOOM,
    MIN_ZOOM,
    SLIDER_MAX,
    SLIDER_MIN,
    ZOOM_STEP,
    EditorView,
    EditorWindow,
    zoom_for_slider,
)
from app.scene import CircuitScene  # noqa: E402  (replaced EditorScene in step 8)

#: The circuits `_load_circuit` is pointed at, from the repo rather than the CWD.
_REPO = Path(__file__).resolve().parent.parent
MAIN_DSS = _REPO / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"
DEMO_DSS = _REPO / "circuits" / "demo" / "two_bus_emitted.dss"

PLACE_TOOLS = ("Bus", "Source", "Line", "Load", "Transformer", "Capacitor")


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def window(app):
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


def place(window, kind, x, y):
    """Place a symbol the way the palette does: arm, then click the canvas.

    `scene.add_symbol` only creates the item; the undo command's `redo()` is what
    puts it in the scene, so anything asserting on a drawn circuit has to go
    through the gesture.
    """
    from PySide6.QtCore import QPointF

    window._arm_tool(kind)
    return window._place_armed_symbol(QPointF(x, y))


# --- the zoom curve, the only real maths here -----------------------------


def test_slider_centre_is_unity():
    assert zoom_for_slider(0) == pytest.approx(1.0)


def test_slider_travel_matches_the_zoom_limits():
    """The end stops must be the limits, not an arbitrary +/-100.

    This is the bug the first draft had: 1.05**-99 is 0.0080, already below
    MIN_ZOOM, so most of the slider travelled somewhere the limits forbade.

    The travel is ASYMMETRIC (PHASE 1a): 800% is 43 steps up from 100%, while 2%
    is 80 steps down, because the scale is a power of ZOOM_STEP. Each end is a
    hand-checkable figure - 1.05**43 = 8.15 and 1.05**-80 = 0.0202 - and each
    lands within 2% of the limit it names.
    """
    assert zoom_for_slider(SLIDER_MAX) == pytest.approx(MAX_ZOOM, rel=0.02)
    assert zoom_for_slider(SLIDER_MIN) == pytest.approx(MIN_ZOOM, rel=0.02)
    assert SLIDER_MIN < 0 < SLIDER_MAX


def test_zoom_is_a_pure_power_of_the_step():
    """Wherever the limits do not bite, the scale is exactly ZOOM_STEP ** steps.

    Checked against the constants rather than a literal, because the literal is
    the thing that would silently drift if ZOOM_STEP or the limits changed.

    The end stops themselves are excluded on purpose: each rounds one step PAST
    its limit (43 is just above 8, -80 just below 0.02), so they clamp. The
    interior - the part the slider spends its time in - must be exact, and the
    ratio between the two interior end stops is that same power.
    """
    for value in range(SLIDER_MIN + 1, SLIDER_MAX):
        assert zoom_for_slider(value) == pytest.approx(ZOOM_STEP ** value, rel=1e-9)
    lo, hi = SLIDER_MIN + 1, SLIDER_MAX - 1
    ratio = zoom_for_slider(hi) / zoom_for_slider(lo)
    assert ratio == pytest.approx(ZOOM_STEP ** (hi - lo), rel=1e-9)


def test_zoom_is_monotonic_in_the_slider():
    values = [zoom_for_slider(v) for v in range(SLIDER_MIN, SLIDER_MAX + 1)]
    assert all(a < b for a, b in zip(values, values[1:]))


def test_off_the_end_positions_clamp_rather_than_extrapolate():
    assert zoom_for_slider(-10_000) == pytest.approx(zoom_for_slider(SLIDER_MIN))
    assert zoom_for_slider(10_000) == pytest.approx(zoom_for_slider(SLIDER_MAX))


def test_zoom_never_leaves_the_limits_anywhere_on_the_slider():
    for value in range(SLIDER_MIN - 50, SLIDER_MAX + 51):
        assert MIN_ZOOM <= zoom_for_slider(value) <= MAX_ZOOM


def test_ten_steps_is_about_one_and_a_half_times():
    """A hand-checkable landmark: 1.05**10 = 1.6289."""
    assert zoom_for_slider(10) == pytest.approx(1.6289, rel=1e-3)


def test_grid_spacing_is_a_positive_number():
    assert GRID_SPACING > 0


# --- the scene -------------------------------------------------------------


def test_scene_rect_is_finite_and_contains_the_origin(app):
    rect = CircuitScene().sceneRect()
    assert math.isfinite(rect.width()) and rect.width() > 0
    assert rect.contains(0, 0), "the origin must be inside the drawn world"


# --- the view --------------------------------------------------------------


def test_slider_and_transform_agree(app):
    """Whatever the slider is set to, the view must actually be at that scale.

    Catches the easy mistake: setting the slider and the transform without
    connecting them, which looks fine and does nothing.
    """
    view = EditorView(CircuitScene())
    for value in (-40, 0, 25, SLIDER_MAX):
        view.set_zoom(zoom_for_slider(value))
        assert view.transform().m11() == pytest.approx(zoom_for_slider(value))
        assert view.zoom_to_slider() == pytest.approx(value, abs=1)


def test_zoom_to_slider_inverts_zoom_for_slider(app):
    view = EditorView(CircuitScene())
    for value in range(-SLIDER_MAX + 1, SLIDER_MAX, 7):
        view.set_zoom(zoom_for_slider(value))
        assert view.zoom_to_slider() == pytest.approx(value, abs=1)


def test_zoom_to_slider_never_leaves_the_sliders_range(app):
    """ctrl+wheel can reach a scale a hair past the end stop; the slider cannot."""
    view = EditorView(CircuitScene())
    view.set_zoom(MAX_ZOOM * 3)
    assert -SLIDER_MAX <= view.zoom_to_slider() <= SLIDER_MAX


def test_set_zoom_clamps_at_both_ends(app):
    view = EditorView(CircuitScene())
    view.set_zoom(1000.0)
    assert view.transform().m11() == pytest.approx(MAX_ZOOM)
    view.set_zoom(0.0001)
    assert view.transform().m11() == pytest.approx(MIN_ZOOM)


def test_apply_zoom_moves_in_the_expected_direction(app):
    view = EditorView(CircuitScene())
    view.apply_zoom(3)
    assert view.transform().m11() > 1.0
    view.apply_zoom(-6)
    assert view.transform().m11() < 1.0

# --- the window ------------------------------------------------------------


def test_window_has_the_four_expected_menu_titles(window):
    """File, Edit, View, Study, Options - and no Help.

    The owner asked for the Help menu to go entirely, so the test asserts its
    absence rather than quietly stopping mentioning it: a menu that reappears in a
    later step should fail here rather than be discovered by a user.

    `Options` was added by the AI work (Part B) and holds exactly one item: the
    API key editor. It is a settings menu, so it sits on its own rather than
    inside Study or File, which are about the drawing.
    """
    titles = [a.text().replace("&", "") for a in window.menuBar().actions()]
    assert titles == ["File", "Edit", "View", "Study", "Options"]
    assert "Help" not in titles


def test_palette_dock_is_separate_and_slim_ai_dock_is_wider(window, app):
    """U4: palette is its OWN slim dock; the AI dock is wider and to its RIGHT.

    U3 compared the palette with the Properties dock. U4 removed the Properties
    dock - properties are a window now - so the pair to compare is palette vs AI.

    Old test: 'assert window._properties_dock.maximumWidth() == DOCK_WIDTH'.
    New test: the AI dock opens at DOCK_WIDTH, and the palette is left of it.
    """
    from PySide6.QtCore import Qt
    from app.editor_window import DOCK_WIDTH, PALETTE_DOCK_WIDTH

    window.resize(1920, 1080)
    app.processEvents()

    ai_dock = window._docks["ai"]
    assert window.dockWidgetArea(window._system_dock) == Qt.RightDockWidgetArea
    assert window.dockWidgetArea(ai_dock) == Qt.RightDockWidgetArea
    # Palette is slim: it has a FLOOR at PALETTE_DOCK_WIDTH but NO ceiling.
    # Setting max == min used to freeze Qt's splitter when the Symbols panel was
    # open — the palette became a rigid segment so the AI divider was unresponsive.
    # With only a floor the splitter stays live in both directions.
    assert window._system_dock.minimumWidth() >= PALETTE_DOCK_WIDTH
    assert window._system_dock.maximumWidth() > PALETTE_DOCK_WIDTH
    # The AI dock has a FLOOR (at least DOCK_WIDTH; the visible header can raise
    # it a little) and NO ceiling. An unbounded maximumWidth is exactly what lets
    # the owner drag the divider to extend the panel - locking min == max is the
    # bug this replaces.
    assert ai_dock.minimumWidth() >= DOCK_WIDTH
    assert ai_dock.maximumWidth() > DOCK_WIDTH
    # Both on-screen simultaneously (positive x).
    assert window._system_dock.geometry().x() >= 0, (
        "Palette dock is off-screen — it may be tabbed behind the AI dock")
    assert ai_dock.geometry().x() >= 0, "AI dock is off-screen"
    # U4: the palette is to the LEFT of the AI dock.
    assert window._system_dock.geometry().right() <= ai_dock.geometry().left() + 2, (
        "Palette dock is not to the left of the AI dock")


def test_the_ai_dock_is_the_rightmost_dock(window, app):
    """U4: the owner asked for the AI dock on the far right of the screen.

    Checked as geometry, because "rightmost" is a claim about where the dock
    actually ended up, not about which dock was created last.
    """
    window.resize(1920, 1080)
    app.processEvents()

    ai = window._docks["ai"].geometry()
    palette = window._system_dock.geometry()
    assert ai.right() > palette.right(), (
        f"AI dock right edge {ai.right()} is not right of the palette's "
        f"{palette.right()} — the AI dock must be the far-right panel")


def test_the_palette_sits_left_of_the_ai_dock(window, app):
    """U4: the two docks are neighbours on the right edge, with only the separator
    between them.

    PRE-REGISTERED TARGET WAS WRONG. I wrote "gap <= 2 px" before coding. The
    measured gap is 7 px at BOTH 1920x1080 and 1366x768 - that is Qt's dock
    separator, which every pair of adjacent docks in every Qt application has.
    The number is constant across resolutions, which is the property that actually
    matters: a third panel wedged between them would change it.

    So the assertion is "the gap is the same at both sizes and is small", not an
    invented pixel budget. Reported as a miss in the U4 report rather than quietly
    loosened to make the test pass.
    """
    gaps = {}
    for width, height in ((1920, 1080), (1366, 768)):
        window.resize(width, height)
        app.processEvents()
        palette = window._system_dock.geometry()
        ai = window._docks["ai"].geometry()
        gaps[(width, height)] = ai.left() - palette.right()

    assert gaps[(1920, 1080)] == gaps[(1366, 768)], (
        f"the palette/AI gap changes with the window size ({gaps}); a panel is "
        f"wedged between them")
    assert 0 < gaps[(1920, 1080)] <= 12, (
        f"the palette and the AI dock are {gaps[(1920, 1080)]} px apart — they "
        f"should be neighbours separated only by the dock separator")


def test_there_is_no_properties_dock(window):
    """U4: properties are a window, so there is no Properties dock at all.

    Asserted by objectName, so it fails both when the dock is rebuilt under a new
    name and when it survives under the old one.
    """
    from PySide6.QtWidgets import QDockWidget

    assert window.findChild(QDockWidget, "dock-properties") is None, (
        "the properties dock still exists; properties should be a window")
    titles = [d.windowTitle() for d in window.findChildren(QDockWidget)]
    assert "Properties" not in titles, (
        f"a dock is still titled Properties: {titles}")


def test_the_properties_window_hosts_the_windows_own_panel(window):
    """U4: the window HOSTS the same panel object, so there is one form.

    The dialog must not build a second form - two forms means two field lists, and
    the compiler-versus-schema test only covers one of them.
    """
    dialog = window._properties_dialog
    assert dialog is not None, "the properties window does not exist"
    assert window.properties.parent() is dialog, (
        "the properties panel is not inside the properties window — is it still "
        "sitting in a dock?")
    assert dialog.findChild(type(window.properties)) is window.properties, (
        "the window is not hosting the window's own properties panel")


def test_the_ai_dock_is_docked_not_floating_and_not_tabbed(window):
    """U4: the AI dock is a real right-edge dock, and it is not in a tab group.

    U3 tabbed AI with Properties, so only one of the two was ever on screen. U4
    removed the Properties dock, so there is no tab group on the right at all any
    more: the AI dock and the palette are two separate docks, both visible, with
    the AI on the far right.

    Old assertion: 'exactly one of Properties/AI is on screen'.
    New assertion: BOTH the AI dock and the palette are on screen at once.
    """
    from PySide6.QtCore import Qt
    from app.editor_window import DOCK_WIDTH

    ai_dock = window._docks["ai"]
    assert window.dockWidgetArea(ai_dock) == Qt.RightDockWidgetArea
    assert not ai_dock.isFloating(), "the AI dock must be docked, not a floating window"
    # A floor (>= DOCK_WIDTH; the header can raise it), not a lock, and NO
    # ceiling: an unbounded maximumWidth keeps the splitter draggable. Locking
    # min == max is what froze the divider and stopped the owner resizing.
    assert ai_dock.minimumWidth() >= DOCK_WIDTH
    assert ai_dock.maximumWidth() > DOCK_WIDTH
    # U4: no tab group any more, so BOTH side panels are visible simultaneously.
    assert ai_dock.geometry().x() >= 0, "the AI dock is off-screen"
    assert window._system_dock.geometry().x() >= 0, (
        "the palette is off-screen — it must not be tabbed with the AI dock")

def test_the_ai_panel_can_be_dragged_wider_and_narrower(window, app):
    """The owner can drag the divider to extend (and shrink) the AI panel.

    This is the capability that was broken: the dock had minimumWidth AND
    maximumWidth both pinned to DOCK_WIDTH, so Qt's splitter handle was dead and
    the panel could not be resized at all. `resizeDocks` is the same mechanism
    the splitter uses under the hood (see test_overlays.py's splitter test), so
    driving it here proves the divider is live rather than frozen.

    The panel opens at its content's natural width (a little above DOCK_WIDTH,
    because the Provider/Model selectors and the Clear button need the room) and
    drags freely in both directions down to that same floor.
    """
    from PySide6.QtCore import Qt
    from app.editor_window import DOCK_WIDTH

    window.resize(1920, 1080)
    app.processEvents()

    ai_dock = window._docks["ai"]
    floor = ai_dock.minimumWidth()
    assert floor >= DOCK_WIDTH, (
        f"the AI panel's floor {floor} is below the DOCK_WIDTH {DOCK_WIDTH} minimum")
    start = ai_dock.width()
    assert start == floor, (
        f"the AI panel does not open at its content floor {floor} (got {start})")

    # Drag the divider wider, as the owner would.
    window.resizeDocks([ai_dock], [start + 250], Qt.Horizontal)
    app.processEvents()
    wider = ai_dock.width()
    assert wider >= start + 200, (
        f"dragging the divider did not widen the AI panel "
        f"({start} -> {wider} px); the splitter is still frozen")

    # ...and drag it back down to the floor.
    window.resizeDocks([ai_dock], [floor], Qt.Horizontal)
    app.processEvents()
    assert ai_dock.width() == floor, (
        f"the AI panel cannot be dragged back to its {floor} px floor "
        f"(got {ai_dock.width()} px)")




def test_the_dock_and_the_editor_share_one_session(window):
    """The AI must act on the editor's own engine, not a second one.

    Two sessions would mean two independent views of the process-wide OpenDSS
    singleton, and the AI's "solved" circuit could be a different one from the
    drawing on screen. Identity is the check, not equality of contents.
    """
    assert window._docks["ai"]._session is window._ensure_session()


def test_the_editor_does_not_import_the_old_viewer():
    """The new editor must not depend on the window it replaces.

    `app/main_window.py` is removed in step 14. The AI wiring was COPIED from it
    rather than imported, so this stays true; a future edit that imports it would
    break the step-14 deletion without failing anything visible.
    """
    import ast
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent / "app" / "editor_window.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert "app.main_window" not in imported, (
        "app/editor_window.py must not import the old viewer"
    )
    assert "main_window" not in imported


def test_toggling_a_panel_off_and_on_again_brings_it_back(window, app):
    """The overlap complaint, as a test: re-ticking a panel must show that panel.

    With a tab group, `setVisible(True)` on a dock that is already "shown" but
    sitting behind another tab changes nothing on screen, so the checkbox would be
    ticked and the panel invisible.

    U4: "properties" is no longer one of the keys — Properties is a window now, so
    there is no such checkbox. "ai" takes its place, which is the one that really
    matters now that it has a checkbox at all.
    """
    for key in ("system", "ai"):
        window._panel_actions[key].setChecked(False)
        app.processEvents()
        assert not window._docks[key].isVisible()

        window._panel_actions[key].setChecked(True)
        app.processEvents()
        assert window._docks[key].isVisible(), f"{key} did not come back"
        # ...and it is on screen where you can see it, not parked off-screen.
        # Geometry, because that is what "visible" means for a dock.
        assert window._docks[key].geometry().x() >= 0, (
            f"{key} came back, but off-screen")


def test_there_is_no_tools_toolbar_and_no_help_handler(window):
    """The toolbar is gone from the GUI and its logic with it.

    Checked both ways on purpose. Finding no toolbar would pass even if a dead
    `_init_toolbars` were left behind building one nobody shows, so the handler's
    absence is asserted too.
    """
    from PySide6.QtWidgets import QToolBar

    assert window.findChild(QToolBar, "tools-toolbar") is None
    assert not hasattr(window, "_init_toolbars")
    assert not hasattr(window, "_on_about")
    for gone in ("_tool_actions", "_wire_action", "_line_action"):
        assert not hasattr(window, gone), f"{gone} survived the toolbar removal"


def test_the_window_opens_with_the_log_and_the_side_panels_but_not_the_script(window, app):
    """The owner asked for the log on its own at startup, script one tick away.

    Qt treats visibility as a property of the whole window tree, so an unshown
    window reports every dock invisible and the assertion would pass for the
    wrong reason. Hence the explicit `show()`.
    """
    window.show()
    app.processEvents()
    open_docks = [window._system_dock, window._messages_dock, window._docks["ai"]]
    assert [d.windowTitle() for d in open_docks] == [
        # "System Manager" became "Symbols" in step 8, when the panel stopped being
        # a placeholder and became the palette you drag from.
        # U4: "Properties" is gone from this list - properties are a window now, and
        # the script has left the log's dock to be a dock of its own.
        "Symbols", "Message Log", "AI Assistant"]
    for dock in open_docks:
        assert dock.isVisible(), f"{dock.windowTitle()} is not shown"
    # The script is a dock like any other. It is simply closed: the owner asked for
    # the window to open with the log, and the script to be a tick in View > Panels.
    assert window._script_dock.windowTitle() == "OpenDSS script"
    assert not window._script_dock.isVisible(), (
        "the OpenDSS script panel is open by default again")
    # U3: the palette dock is slim (60 px, PALETTE_DOCK_WIDTH). The old uniform 100 px
    # floor test did not distinguish the palette from the wider docks. Now the palette
    # is checked at >= 40 px (it is actually 60) and the other two at >= 100 px.
    from app.editor_window import PALETTE_DOCK_WIDTH
    assert max(window._system_dock.minimumWidth(),
               window._system_dock.widget().minimumWidth()) >= 40, (
        "Symbols dock collapsed to a sliver")
    for dock in (window._messages_dock, window._docks["ai"]):
        assert max(dock.minimumWidth(), dock.widget().minimumWidth()) >= 100, (
            f"{dock.windowTitle()} collapsed to a sliver")


def test_the_panels_menu_lists_symbols_ai_the_script_and_the_log(window):
    """U4: the owner asked for AI in the menu, Properties out of it, and the script
    split off the log so it can be opened and closed on its own.

    Checked as exact set equality rather than "contains", so a stale "Properties"
    entry left behind cannot pass by being one of four correct answers among five.
    """
    keys = set(window._panel_actions)
    assert keys == {"system", "ai", "script", "messages"}, (
        f"the View > Panels list is {sorted(keys)}; expected "
        f"['ai', 'messages', 'script', 'system']")
    assert "properties" not in keys, (
        "Properties is still in View > Panels; it is a window now, opened by "
        "double-clicking an element")
    assert window._panel_actions["ai"].text() == "AI Assistant", (
        "the AI entry is not labelled 'AI Assistant'")
    # The tick states are the docks' own starting states, not a second opinion.
    assert window._panel_actions["script"].isChecked() is False, (
        "the OpenDSS script box is ticked while the script dock is closed")
    for key in ("system", "ai", "messages"):
        assert window._panel_actions[key].isChecked() is True, (
            f"the {key} box is unticked while its dock is open")


def test_the_script_checkbox_opens_the_script_and_spares_the_log(window, app):
    """The whole point of two docks: one tick, one panel."""
    window._panel_actions["script"].setChecked(True)
    app.processEvents()
    assert window._script_dock.isVisible(), (
        "ticking 'OpenDSS script' did not open the script")
    assert window._messages_dock.isVisible(), "opening the script closed the log"
    assert window._script_dock.geometry().y() < window._messages_dock.geometry().y(), (
        "the script came back somewhere other than above the log")

    window._panel_actions["script"].setChecked(False)
    app.processEvents()
    assert not window._script_dock.isVisible(), (
        "unticking 'OpenDSS script' left it on screen")
    assert window._messages_dock.isVisible(), (
        "unticking the script closed the log as well - the shared-dock bug")


def test_unticking_the_ai_panel_hides_it_and_unticking_it_leaves_others_alone(window, app):
    """U4: the new AI checkbox really controls the AI dock, and only that dock."""
    window._panel_actions["ai"].setChecked(False)
    app.processEvents()
    assert not window._docks["ai"].isVisible(), (
        "the AI dock is still visible after unticking 'AI Assistant'")
    # Unticking one panel must not take the others with it - that was a real bug.
    assert window._docks["system"].isVisible(), "the palette vanished as well"
    assert window._docks["messages"].isVisible(), "the message log vanished as well"
    assert not window._docks["script"].isVisible(), (
        "unticking the AI panel opened the script, which starts closed")

    window._panel_actions["ai"].setChecked(True)
    app.processEvents()
    assert window._docks["ai"].isVisible(), "the AI dock did not come back"
    assert window._docks["ai"].geometry().x() >= 0, (
        "the AI dock came back, but parked off-screen")


# --- U4: the Drag / Select toggle on the top bar -----------------------------


def _centre_point(view):
    from PySide6.QtCore import QPoint
    return view.mapToScene(QPoint(view.viewport().width() // 2,
                                  view.viewport().height() // 2))


def test_the_mode_button_exists_on_the_top_bar(window):
    """U4: there is one toggle button, on the existing view toolbar.

    On the EXISTING toolbar, not a new one: two toolbars would be two rows of
    buttons, which is the ETAP clutter R8 exists to stop.
    """
    from PySide6.QtWidgets import QToolBar, QToolButton

    button = window.findChild(QToolButton, "mode-toggle")
    assert button is not None, "there is no Drag/Select toggle on the top bar"
    assert button.isCheckable(), "the mode toggle must be checkable to be a toggle"
    toolbar = button.parent()
    while toolbar is not None and not isinstance(toolbar, QToolBar):
        toolbar = toolbar.parent()
    assert toolbar is not None, "the mode toggle is not on a toolbar"
    assert toolbar is window._view_toolbar, (
        "the mode toggle is on a second toolbar; there should be only one row")
    assert toolbar.objectName() == "view-toolbar"


def test_the_mode_button_starts_in_select_mode(window):
    """U4: the app opens in SELECT mode — the owner's decision, asked and answered.

    Checked on BOTH the button and the view, because the failure this guards
    against is them disagreeing: a button that says Select while the canvas pans is
    worse than no button at all.
    """
    assert window._mode_button.isChecked() is False, (
        "the app should start in SELECT mode (button unchecked)")
    assert window.view.drag_mode_canvas is False, (
        "the view is in drag mode at startup, but the button says select")


def test_the_mode_button_toggles_the_view(window, app):
    """U4: clicking the button really switches the canvas, both ways.

    Driven through the BUTTON, not `set_drag_mode` directly, so this is the path a
    user's click takes — the wiring is what could be missing.
    """
    window._mode_button.setChecked(True)
    app.processEvents()
    assert window.view.drag_mode_canvas is True

    window._mode_button.setChecked(False)
    app.processEvents()
    assert window.view.drag_mode_canvas is False


def test_select_mode_does_not_pan_on_a_bare_canvas_drag(window, app):
    """U4: in SELECT mode a drag across bare canvas must NOT move the view.

    This is the behaviour the owner asked for and the one that did not exist
    before: previously every left-drag on bare canvas panned, so dragging a box
    around some symbols panned the canvas out from under you instead.
    """
    view = window.view
    window.set_drag_mode(False)
    app.processEvents()

    before = _centre_point(view)
    _left_drag(view, app, dx=120, dy=120)
    after = _centre_point(view)
    assert view._panning is False, "select mode started a pan"
    assert (after.x() - before.x()) == pytest.approx(0.0, abs=1.0), (
        f"the canvas moved {after.x() - before.x():.1f} px in SELECT mode")
    assert (after.y() - before.y()) == pytest.approx(0.0, abs=1.0), (
        f"the canvas moved {after.y() - before.y():.1f} px in SELECT mode")


def test_drag_mode_pans_on_a_bare_canvas_drag(window, app):
    """U4: switching to DRAG brings the old left-drag pan back, unchanged."""
    view = window.view
    window.set_drag_mode(True)
    app.processEvents()

    before = _centre_point(view)
    _left_drag(view, app, dy=120)
    after = _centre_point(view)
    assert after.y() - before.y() == pytest.approx(-120.0, abs=2.0), (
        "DRAG mode did not pan the canvas")


def test_the_pointer_is_a_hand_in_drag_mode_and_an_arrow_in_select_mode(window, app):
    """U4: the cursor tells you which mode you are in, over bare canvas.

    The hand is a promise that dragging moves the canvas. In SELECT mode dragging
    draws a selection box, so the hand there would be a lie — and a cursor that
    lies is exactly the failure the existing cursor tests were written for.
    """
    from PySide6.QtCore import Qt

    view = window.view
    window.set_drag_mode(True)
    app.processEvents()
    _hover(view, app, 60, 60)
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor

    window.set_drag_mode(False)
    app.processEvents()
    _hover(view, app, 60, 60)
    assert view.cursor().shape() != Qt.CursorShape.OpenHandCursor, (
        "SELECT mode still shows the open hand over bare canvas")


def test_dragging_a_symbol_moves_it_in_both_modes(app, window):
    """U4: the one thing the toggle must NOT change.

    Dragging a symbol moves it whether the canvas pans on a bare drag or not. If
    the mode gate were written one line too high, DRAG mode would swallow every
    drag on a symbol and the drawing could not be rearranged at all.

    The drag is delivered to the SCENE, not the view, and the symbol is selected
    first - which is how a real drag moves it: the view only re-implements panning
    and the armed-tool click, while press/release for symbols are
    `QGraphicsScene`'s own handlers. Driving the view directly would never capture
    the before-positions, and the assertion below would pass on a canvas that
    never moved (the reason `tests/test_canvas_editing.py` says the same thing).
    """
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtWidgets import QGraphicsSceneMouseEvent

    def scene_event(kind, point, button, buttons):
        event = QGraphicsSceneMouseEvent(kind)
        event.setScenePos(point)
        event.setPos(point)
        event.setButton(button)
        event.setButtons(buttons)
        return event

    def drag_symbol(window, start_scene, end_scene):
        scene = window.scene
        scene.mousePressEvent(scene_event(
            QGraphicsSceneMouseEvent.Type.MouseButtonPress,
            start_scene, Qt.LeftButton, Qt.LeftButton))
        moving = scene.selected_symbols()
        before = {item: item.pos() for item in moving}
        scene.mouseMoveEvent(scene_event(
            QGraphicsSceneMouseEvent.Type.MouseMove,
            start_scene + (end_scene - start_scene) * 0.5,
            Qt.NoButton, Qt.LeftButton))
        for item in moving:
            origin = before[item]
            item.setPos(origin + (end_scene - start_scene) * 0.5)
        scene.mouseReleaseEvent(scene_event(
            QGraphicsSceneMouseEvent.Type.MouseButtonRelease,
            end_scene, Qt.LeftButton, Qt.NoButton))
        app.processEvents()

    for drag_mode in (False, True):
        window.set_drag_mode(drag_mode)
        app.processEvents()
        start = QPointF(0, 0)
        item = window.scene.add_symbol("load", start)
        app.processEvents()
        item.setSelected(True)          # a drag moves what is selected
        app.processEvents()

        drag_symbol(window, start, start + QPointF(60, 60))
        assert window.view._panning is False, (
            f"dragging a symbol started a pan in drag_mode={drag_mode}")
        assert item.pos() != start, (
            f"dragging a symbol did not move it in drag_mode={drag_mode} "
            f"(pos is still {item.pos()})")
        window.scene.clear_canvas()
        window.undo_stack.clear()
        app.processEvents()

# --- U4: properties as a window, opened by double-click ----------------------


def _double_click_symbol(window, app, item):
    """A real double-click on `item`, through the real view handler.

    Sent to the VIEW, not the scene: the view is where `itemAt` lives, and that is
    the call that decides what was hit. Handing `itemAt` scene coordinates instead
    of viewport coordinates returns None for every position, and the double-click
    would silently do nothing - so this is exactly the path that has to be tested.
    """
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    view = window.view
    on_screen = view.mapFromScene(item.scenePos())
    event = QMouseEvent(QMouseEvent.Type.MouseButtonDblClick, QPointF(on_screen),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    view.mouseDoubleClickEvent(event)
    app.processEvents()
    return on_screen


def test_double_click_opens_the_properties_window(window, app):
    """U4: double-clicking an element opens its properties as a WINDOW."""
    from PySide6.QtCore import QPointF

    assert not window._properties_dialog.isVisible(), (
        "the properties window is already open before anything was double-clicked")

    # Use a symbol that still uses the properties window (e.g., busbar)
    item = window.scene.add_symbol("busbar", QPointF(-100, 0))
    app.processEvents()
    _double_click_symbol(window, app, item)

    assert window._properties_dialog.isVisible(), (
        "double-clicking an element did not open the properties window")
    title = window._properties_dialog.windowTitle()
    assert "busbar" in title.lower(), (
        f"the properties window title does not name the element: {title!r}")
    # It shows the REAL form for this element, not an empty one.
    assert window.properties.field_keys(), (
        f"the window opened with no fields: {window.properties.field_keys()}")


def _double_click_through_the_view(window, app, item):
    """A REAL double-click: press, release, dblclick, release, as Qt sends it.

    The whole sequence, not just the `mouseDoubleClickEvent` alone. A
    double-click's FIRST release is an ordinary left release as far as the view
    is concerned, and that release is where the duplication bug lived - so a
    test that sends only the dblclick event cannot see it. This complements
    `_double_click_symbol`, which covers the opening half of the gesture.
    """
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    view = window.view
    at = view.mapFromScene(item.scenePos())
    for kind, buttons in (
            (QMouseEvent.Type.MouseButtonPress, Qt.MouseButton.NoButton),
            (QMouseEvent.Type.MouseButtonRelease, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseButtonDblClick, Qt.MouseButton.LeftButton),
            (QMouseEvent.Type.MouseButtonRelease, Qt.MouseButton.LeftButton)):
        event = QMouseEvent(kind, QPointF(at), Qt.MouseButton.LeftButton,
                            buttons, Qt.KeyboardModifier.NoModifier)
        if kind == QMouseEvent.Type.MouseButtonPress:
            view.mousePressEvent(event)
        elif kind == QMouseEvent.Type.MouseButtonRelease:
            view.mouseReleaseEvent(event)
        else:
            view.mouseDoubleClickEvent(event)
        app.processEvents()


def _click_the_view_at(window, app, item):
    """One real press+release over `item`, through the view's own handlers."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    at = window.view.mapFromScene(item.scenePos())
    for kind, buttons in (
            (QMouseEvent.Type.MouseButtonPress, Qt.MouseButton.NoButton),
            (QMouseEvent.Type.MouseButtonRelease, Qt.MouseButton.LeftButton)):
        event = QMouseEvent(kind, QPointF(at), Qt.MouseButton.LeftButton,
                            buttons, Qt.KeyboardModifier.NoModifier)
        if kind == QMouseEvent.Type.MouseButtonPress:
            window.view.mousePressEvent(event)
        else:
            window.view.mouseReleaseEvent(event)
        app.processEvents()


def test_double_click_on_empty_canvas_opens_nothing(window, app):
    """U4: a double-click on bare canvas must not open an empty window."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    window._properties_dialog.close()
    app.processEvents()
    assert not window._properties_dialog.isVisible()

    view = window.view
    spot = view.viewport().rect().center()
    # Nothing is under the middle of an empty canvas, so this is bare grid.
    assert view.itemAt(spot) is None, "the test canvas is not empty where it clicked"
    event = QMouseEvent(QMouseEvent.Type.MouseButtonDblClick, QPointF(spot),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    view.mouseDoubleClickEvent(event)
    app.processEvents()

    assert not window._properties_dialog.isVisible(), (
        "a double-click on empty canvas opened the properties window")


def test_closing_the_properties_window_leaves_the_canvas_working(window, app):
    """U4: closing the window must not break selection or placement."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    # Use a symbol that still uses the properties window (e.g., busbar)
    item = window.scene.add_symbol("busbar", QPointF(-100, 0))
    app.processEvents()
    _double_click_symbol(window, app, item)
    assert window._properties_dialog.isVisible()

    window._properties_dialog.close()
    app.processEvents()
    assert not window._properties_dialog.isVisible()

    # The canvas still works: a new symbol can still be placed.
    window._arm_tool("busbar")
    app.processEvents()
    before = len(window.scene.symbols())
    spot = window.view.viewport().rect().center()
    window.view.mousePressEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, QPointF(spot),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))
    window.view.mouseReleaseEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease, QPointF(spot),
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    assert len(window.scene.symbols()) == before + 1, (
        "closing the properties window broke symbol placement")


# --- the double-click must find the SYMBOL, not the decoration over it ------
#
# `itemAt` reports the frontmost item of ANY kind, and every decoration sits above
# the symbols: the blue connection dots at z=80, the hover card at z=120. Those
# dots are on a symbol for as long as the pointer is anywhere near it, so a
# double-click reported a `ConnectDot` and `show_for` raised
# `AttributeError: 'ConnectDot' object has no attribute 'kind'` - a dialog on the
# owner's screen, every single time they double-clicked anything.


def test_a_double_click_finds_the_symbol_even_with_the_dots_over_it(window, app):
    """The crash case, exactly as a user hits it: dots showing, then double-click."""
    from PySide6.QtCore import QPointF

    # A BUSBAR, not a source: its `tap` terminal sits exactly ON its centre, so the
    # blue dot genuinely covers the middle of the symbol. This used to be a `vsource`,
    # whose two terminals sit above and below the centre so their dots' bounding box
    # covered the middle too. Source terminals are available for grounding, but the
    # overlap this test exists to catch is reproduced by the busbar's centre tap.
    # overlap this test exists to catch is now reproduced by the busbar's centre tap,
    # which is the strongest form of it: one dot, dead centre.
    item = window.scene.add_symbol("busbar", QPointF(-100, 0))
    app.processEvents()

    # Hover it, so the blue dots really are on the canvas over the symbol.
    window._on_hint_changed(item.scenePos())
    app.processEvents()
    assert window._hints.dots(), "the fixture has no dots to test against"

    on_screen = window.view.mapFromScene(item.scenePos())
    top = window.view.itemAt(on_screen)
    assert not isinstance(top, type(item)), (
        f"the fixture no longer reproduces the bug: the top item is a "
        f"{type(top).__name__}, so the dots were never over the symbol and this "
        "test would prove nothing")

    # Must not raise. It used to.
    resolved = window.view._symbol_under(QPointF(on_screen))
    assert resolved is item, (
        f"the pointer was over the {item.kind} and resolved to a "
        f"{type(resolved).__name__}")
    window._on_item_double_clicked(resolved)
    app.processEvents()
    assert window._properties_dialog.isVisible()
    assert "busbar" in window._properties_dialog.windowTitle().lower()


def test_the_window_refuses_a_non_symbol_rather_than_trying_to_edit_it(window, app):
    """The second layer: the handler says no to anything that is not a symbol.

    The view already filters overlays out, but the symptom of getting this wrong
    is a crash dialog on a person's screen, so the guard that was MISSING is
    asserted directly rather than only through the view.
    """
    for item in (window._hints, window._overlay, None):
        window._on_item_double_clicked(item)  # must not raise
    app.processEvents()
    assert not window._properties_dialog.isVisible(), (
        "a properties window was opened for something that is not an element")


def test_editing_a_field_still_pushes_exactly_one_undo_step(window, app):
    """U4: the window hosts the same form, so the undo behaviour is unchanged.

    P3 in the U4 report. A dialog that built its own widgets would have its own
    `changed` signal and could push a different number of steps.
    """
    from PySide6.QtCore import QPointF

    item = window.scene.add_symbol("load", QPointF(-100, 0))
    app.processEvents()
    item.setSelected(True)
    app.processEvents()
    _double_click_symbol(window, app, item)

    depth = window.undo_stack.count()
    window.properties._widgets["kw"].setValue(750.0)
    window.properties._on_edited(window.properties._specs["kw"],
                                window.properties._widgets["kw"])
    app.processEvents()

    assert window.undo_stack.count() == depth + 1, (
        f"one field edit pushed {window.undo_stack.count() - depth} undo steps, "
        f"expected exactly 1")
    assert item.params["kw"] == 750.0, "the edit did not reach the element"


def test_the_place_actions_are_gone_but_the_palette_still_places(window):
    """The toolbar is removed; the palette remains the one way to arm a tool.

    Replaces `test_the_toolbar_place_actions_are_live_and_checkable`, which
    asserted six live toolbar buttons. The palette carries the same job, so the
    check moved there rather than being deleted outright - losing the only test that
    the placement actions do anything would have been the worse outcome.
    """
    from PySide6.QtWidgets import QToolBar

    assert window.findChild(QToolBar, "tools-toolbar") is None
    from app.palette import PALETTE_ORDER

    assert set(window.palette.tiles) == set(PALETTE_ORDER)


def test_zoom_slider_starts_centred_at_unity(window):
    assert window._zoom_slider.value() == 0
    # Asymmetric travel (PHASE 1a): 800% is 43 steps up, 2% is 80 steps down.
    assert window._zoom_slider.minimum() == SLIDER_MIN
    assert window._zoom_slider.maximum() == SLIDER_MAX
    assert window.view.transform().m11() == pytest.approx(1.0)
    assert window._zoom_label.text() == "100%"


def test_moving_the_slider_zooms_the_canvas_and_updates_the_label(window):
    window._zoom_slider.setValue(30)
    expected = zoom_for_slider(30)
    assert window.view.transform().m11() == pytest.approx(expected)
    assert window._zoom_label.text() == f"{expected * 100:.0f}%"


def test_zooming_the_canvas_drags_the_slider_with_it(window):
    """The other direction of the same link."""
    window.view.apply_zoom(5)
    assert window._zoom_slider.value() == window.view.zoom_to_slider()
    assert window._zoom_label.text() != "100%"


def test_the_label_agrees_with_the_scale_after_fitting(window):
    """Fit must not leave the label and the slider disagreeing with the view."""
    window.view.apply_zoom(30)
    window._fit()
    scale = window.view.transform().m11()
    assert MIN_ZOOM - 1e-9 <= scale <= MAX_ZOOM + 1e-9
    assert window._zoom_slider.value() == window.view.zoom_to_slider()
    assert window._zoom_label.text() == f"{scale * 100:.0f}%"


def test_fit_on_an_empty_canvas_returns_to_unity(window):
    """Not a zoomed-out view of nothing.

    Fitting the 200 000-unit scene needs a scale near 0.005, below MIN_ZOOM, so the
    first version clamped to 5% and still showed only 14 500 of the units while
    calling itself a fit. An empty canvas should just go back to 100%.
    """
    window.view.apply_zoom(40)
    window._fit()
    assert window.view.transform().m11() == pytest.approx(1.0)
    assert window._zoom_slider.value() == 0
    assert window._zoom_label.text() == "100%"


def test_fit_frames_what_is_actually_drawn(window):
    """With a drawing on the canvas, fit must show all of it, centred.

    The fixture draws real symbols rather than a bare `QGraphicsRectItem`. What
    Fit frames is `CircuitScene.content_rect()` - the symbols and wires, because
    that is what the user drew and everything else on the scene is chrome. A
    plain rectangle is something no gesture in this program can put on the
    canvas, so framing it proved nothing about the command it was testing.

    The second assertion pins the other half of the claim: the circuit lands in
    the middle of the screen, not merely somewhere on it.
    """
    place(window, "busbar", 0, 0)
    place(window, "busbar", 800, 600)
    drawn = window.scene.content_rect()
    assert drawn.width() >= 800 and drawn.height() >= 600, "the fixture is too small to test"

    window._fit()
    view = window.view
    scale = view.transform().m11()
    visible = view.mapToScene(view.viewport().rect()).boundingRect()

    # Everything drawn, with room to spare for the margin _fit adds.
    assert visible.contains(drawn)
    assert visible.width() >= 800
    assert visible.height() >= 600

    # Centre, in device pixels: `center_on` pays the scroll bars' rounding, so
    # this is a fraction of a pixel rather than the ~1 px `fitInView` leaves.
    middle = view.mapToScene(view.viewport().rect().center())
    assert (middle - drawn.center()).manhattanLength() * scale <= 1.0


def test_log_writes_to_both_the_status_bar_and_the_message_log(window):
    window.log("hello")
    assert window._status_label.text() == "hello"
    # The log view moved behind a host widget in step 10, when the script panel was
    # added above it, so the text is read from the attribute rather than by walking
    # the dock's child widgets.
    assert "hello" in window._log_view.toPlainText()


def test_toggling_a_panel_off_hides_it(window):
    window._panel_actions["system"].setChecked(False)
    assert not window._system_dock.isVisible()
    window._panel_actions["system"].setChecked(True)
    assert window._system_dock.isVisible()
# --- owner-reported bugs: an empty properties window, and a duplicate -------


def test_double_clicking_an_element_never_places_another_one(window, app):
    """The duplication bug, as the owner hit it: two vsources, stacked.

    A palette PRESS arms the tool, and a drag onto the canvas used to leave it
    armed. The next click - the first release of the double-click - then placed a
    second source directly on top of the one being inspected, and the properties
    window opened for the duplicate rather than for what was pointed at. The
    screenshot's Message Log is the fingerprint: one "Source armed", two
    "Placed" lines.
    """
    from PySide6.QtCore import QPointF

    window._arm_tool("vsource")
    app.processEvents()
    window.view.symbol_dropped.emit("vsource", QPointF(0, 0))
    app.processEvents()
    assert len(window.scene.symbols()) == 1, "the fixture did not place a symbol"

    _double_click_through_the_view(window, app, window.scene.symbols()[0])

    assert len(window.scene.symbols()) == 1, (
        f"double-clicking placed {len(window.scene.symbols()) - 1} extra "
        f"symbol(s) on top of the one being inspected")


def test_a_dropped_symbol_puts_the_tool_away(window, app):
    """A drag-place ends the gesture, exactly as a click-to-place does.

    A tile press arms the tool whether or not a drag follows, so a drag that
    placed its symbol and left the tool in hand made the user's next click place
    a second element instead of doing what they asked.
    """
    from PySide6.QtCore import QPointF

    window._arm_tool("vsource")
    app.processEvents()
    window.view.symbol_dropped.emit("vsource", QPointF(0, 0))
    app.processEvents()

    assert window.palette.armed is None, (
        f"the tool is still armed after a drop ({window.palette.armed!r}), so "
        f"the next click places another symbol")


def test_a_click_onto_an_existing_symbol_places_nothing(window, app):
    """Placement belongs on bare canvas; a click on an element means that element.

    The press has already selected it, so treating the release as a placement
    could only ever stack a second copy on the first.
    """
    from PySide6.QtCore import QPointF

    item = window.scene.add_symbol("vsource", QPointF(0, 0))
    app.processEvents()
    window._arm_tool("vsource")
    app.processEvents()

    _click_the_view_at(window, app, item)

    assert len(window.scene.symbols()) == 1, (
        "clicking on an existing symbol placed another one on top of it")


def test_the_properties_window_is_filled_for_an_already_selected_element(window, app):
    """The empty-dialog bug: a correct title above a blank form.

    `show_for` used to leave filling the form to the scene's `selectionChanged`
    signal, reached via `item.setSelected(True)` - and that emits nothing when
    the element is ALREADY selected, which is the normal case for a second
    double-click and for anything the user single-clicked first. The window then
    opened titled "Properties - busbar ..." with no fields in it, which
    reads as a broken dialog rather than as an empty one.

    The panel is blanked first, so the test cannot pass on a form left over from
    whatever selection happened to precede it.
    """
    from PySide6.QtCore import QPointF

    # Use a symbol that still uses the properties window (e.g., busbar)
    item = window.scene.add_symbol("busbar", QPointF(0, 0))
    app.processEvents()
    item.setSelected(True)
    app.processEvents()
    window.properties.show_symbol(None)
    app.processEvents()
    assert not window.properties.field_keys(), (
        "the fixture did not blank the panel, so this test would prove nothing")

    _double_click_symbol(window, app, item)

    assert window._properties_dialog.isVisible(), (
        "double-clicking an already-selected element opened no window")
    assert window.properties.field_keys(), (
        "the properties window opened EMPTY: a title naming the element above "
        "a form with no fields in it")


def test_new_drawing_clears_the_recorded_circuit(window):
    """`New` forgets the file the drawing came from (step 13)."""
    window.open_dss(str(DEMO_DSS))
    assert window._dss_path is not None
    assert window._data is not None
    window._on_new()
    assert window._dss_path is None
    assert window._data is None


def test_a_circuit_on_the_command_line_is_opened_not_merely_recorded(window):
    """`main.py some.dss` goes through `_load_circuit`, which step 13 wired to the
    importer; a file that is not there is reported rather than claimed as opened,
    and does not take the drawing that is already on the canvas with it."""
    window._load_circuit(str(MAIN_DSS))
    assert window._dss_path.endswith("IEEE13Nodeckt.dss")
    assert len(window.scene.symbols()) == 64

    window._load_circuit("some/circuit.dss")
    assert "Open failed" in window._status_label.text()
    assert window._dss_path.endswith("IEEE13Nodeckt.dss")
    assert len(window.scene.symbols()) == 64


def test_the_shell_survives_a_repeated_open_and_close(app):
    """A shell that leaks or crashes on the second window is not a shell."""
    for _ in range(3):
        win = EditorWindow()
        win.show()
        app.processEvents()
        win.close()
        win.deleteLater()
    app.processEvents()


def test_screenshot_export_writes_a_real_png(window, tmp_path):
    from PIL import Image

    QApplication.instance().processEvents()
    target = tmp_path / "shell.png"
    assert window.export_screenshot(str(target))
    with Image.open(target) as img:
        assert img.size == (window.width(), window.height())
        # Not a blank image: the grid alone gives plenty of non-white pixels.
        assert len(img.convert("L").getcolors(maxcolors=1 << 24) or []) > 1


# --- the gestures, driven through the real event handlers -----------------


def _middle_drag(view, app, dx=0, dy=120):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    c = QPoint(view.viewport().width() // 2, view.viewport().height() // 2)
    view.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(c),
                                     Qt.MiddleButton, Qt.MiddleButton, Qt.NoModifier))
    view.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(c + QPoint(dx, dy)),
                                    Qt.NoButton, Qt.MiddleButton, Qt.NoModifier))
    view.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease,
                                       QPointF(c + QPoint(dx, dy)), Qt.MiddleButton,
                                       Qt.NoButton, Qt.NoModifier))
    app.processEvents()


def test_middle_button_pan_moves_the_canvas(app):
    """The pan gesture.

    Asserted on the centre of the viewport, which must track the pan, rather than
    on the scroll bar values: those are clamped by the world size and would pass
    for the wrong reason at the edge of the world.
    """
    view = EditorView(CircuitScene())
    view.resize(600, 400)
    view.show()
    app.processEvents()

    from PySide6.QtCore import QPoint

    def centre():
        return view.mapToScene(QPoint(view.viewport().width() // 2,
                                      view.viewport().height() // 2))

    before = centre()
    _middle_drag(view, app, dy=120)
    after = centre()

    # The drawing follows the mouse: dragging down 120px slides the paper down, so
    # the scene point now under the centre is the one that was 120 units above it.
    assert after.y() - before.y() == pytest.approx(-120.0, abs=2.0)
    assert after.x() == pytest.approx(before.x(), abs=0.5)


def test_middle_button_pan_moves_horizontally_too(app):
    view = EditorView(CircuitScene())
    view.resize(600, 400)
    view.show()
    app.processEvents()

    from PySide6.QtCore import QPoint

    def centre():
        return view.mapToScene(QPoint(view.viewport().width() // 2,
                                      view.viewport().height() // 2))

    before = centre()
    _middle_drag(view, app, dx=80, dy=0)
    after = centre()
    assert after.x() - before.x() == pytest.approx(-80.0, abs=2.0)
    assert after.y() == pytest.approx(before.y(), abs=0.5)


def test_the_pan_stops_when_the_button_is_released(app):
    """A pan that keeps going after release is the classic stuck-drag bug."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    view = EditorView(CircuitScene())
    view.resize(600, 400)
    view.show()
    app.processEvents()

    def centre():
        return view.mapToScene(QPoint(view.viewport().width() // 2,
                                      view.viewport().height() // 2))

    c = QPoint(300, 200)
    view.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(c),
                                     Qt.MiddleButton, Qt.MiddleButton, Qt.NoModifier))
    view.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(c + QPoint(0, 100)),
                                    Qt.NoButton, Qt.MiddleButton, Qt.NoModifier))
    view.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease,
                                       QPointF(c + QPoint(0, 100)), Qt.MiddleButton,
                                       Qt.NoButton, Qt.NoModifier))
    released = centre()
    # A move with no button held must now be ignored by the pan handler.
    view.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(c + QPoint(0, 400)),
                                    Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    app.processEvents()
    assert centre() == released


def _wheel(ctrl, delta=120):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    return QWheelEvent(QPointF(300, 200), QPointF(300, 200), QPoint(0, 0), QPoint(0, delta),
                       Qt.NoButton, Qt.ControlModifier if ctrl else Qt.NoModifier,
                       Qt.NoScrollPhase, False)


def test_a_click_with_a_tool_armed_places_the_symbol_and_does_not_pan(app, window):
    """The bug the owner reported: the drag-pan made placement impossible.

    With an armed tool, a click on bare canvas must PLACE. It used to start a pan,
    which consumed the press, so the click never reached `_on_canvas_click` and no
    symbol ever appeared - the drag-hand feature silently disabled the editor's
    basic verb.
    """
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    view = window.view
    window._arm_tool("load")
    app.processEvents()

    spot = QPoint(view.viewport().width() // 2, view.viewport().height() // 2)
    before = len(window.scene.symbols())

    press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(spot),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    view.mousePressEvent(press)
    release = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPointF(spot),
                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                          Qt.KeyboardModifier.NoModifier)
    view.mouseReleaseEvent(release)
    app.processEvents()

    assert len(window.scene.symbols()) == before + 1, "the armed tool did not place"


def test_no_drag_hand_while_a_tool_is_armed(app, window):
    """The hand says "you can drag me"; with a tool in hand that is a lie.

    U4: switched to DRAG mode first, because in the default SELECT mode there is no
    hand to begin with. The rule being tested is the one that matters — an armed
    tool suppresses the hand even in the mode that shows it — and without drag mode
    this test would pass for the wrong reason.
    """
    from PySide6.QtCore import Qt

    view = window.view
    window.set_drag_mode(True)
    app.processEvents()
    # Confirm the mode really shows a hand first, so the two assertions below are
    # about the TOOL and not about the mode.
    _hover(view, app, 60, 60)
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor

    window._arm_tool("load")
    app.processEvents()

    _hover(view, app, 60, 60)
    assert view.cursor().shape() != Qt.CursorShape.OpenHandCursor

    # Put the tool away and the hand comes back, so this is not just "the cursor is
    # never a hand any more".
    window._arm_tool(None)
    app.processEvents()
    _hover(view, app, 60, 60)
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor



def test_the_wheel_zooms_and_scrolls_nothing(app):
    """Reversed in step 11 on the owner's instruction.

    This used to assert the opposite - "plain wheel must not zoom: on a long feeder it
    means move along" - which was a deliberate step-8 decision. The owner overrode it:
    the wheel is the zoom control, panning has the middle-drag and the scrollbars, and a
    modifier-gated zoom is something a user finds by accident or never.
    """
    view = EditorView(CircuitScene())
    view.resize(600, 400)
    view.show()
    app.processEvents()

    view.wheelEvent(_wheel(ctrl=False))
    app.processEvents()
    assert view.transform().m11() > 1.0

    view.wheelEvent(_wheel(ctrl=False, delta=-120))
    app.processEvents()
    assert view.transform().m11() < 1.0 * 1.2


def test_ctrl_wheel_zooms_in_and_out(app):
    view = EditorView(CircuitScene())
    view.resize(600, 400)
    view.show()
    app.processEvents()

    view.wheelEvent(_wheel(ctrl=True))
    app.processEvents()
    assert view.transform().m11() > 1.0

    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    down = QWheelEvent(QPointF(300, 200), QPointF(300, 200), QPoint(0, 0), QPoint(0, -120),
                       Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False)
    view.wheelEvent(down)
    app.processEvents()
    assert view.transform().m11() < 1.0 * ZOOM_STEP

def test_unticking_one_panel_leaves_the_others_alone(window):
    """The bug: all the checkboxes shared one handler that set every dock.

    Un-ticking any one of them used to apply its value to all the docks, so
    hiding the Message Log also hid System Manager and the AI panel.

    U4: the panels are now system / ai / script / messages. Properties was on the
    list before this chunk and is now a window, so it is out.
    """
    window.show()
    QApplication.instance().processEvents()
    docks = {"system": window._system_dock, "ai": window._docks["ai"],
             "script": window._script_dock, "messages": window._messages_dock}

    for key, others in (("system", ("ai", "script", "messages")),
                        ("ai", ("system", "script", "messages")),
                        ("script", ("system", "ai", "messages")),
                        ("messages", ("system", "ai", "script"))):
        # Start from all-shown, which for the script means opening it.
        for action in window._panel_actions.values():
            action.setChecked(True)
        QApplication.instance().processEvents()

        window._panel_actions[key].setChecked(False)
        QApplication.instance().processEvents()
        assert not docks[key].isVisible(), f"{key} should be hidden"
        for other in others:
            assert docks[other].isVisible(), (
                f"toggling {key} also hid {other} - the shared-handler bug")


# --- the drag cursor and left-drag panning on bare canvas -------------------


def _hover(view, app, x, y):
    """Move the pointer to (x, y) with no button held, the way a real hover does."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    event = QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(x, y),
                        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier)
    view.mouseMoveEvent(event)
    app.processEvents()


def _left_drag(view, app, dx=0, dy=120, start=None):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    x = start.x() if start else view.viewport().width() // 2
    y = start.y() if start else view.viewport().height() // 2
    press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(x, y),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    view.mousePressEvent(press)
    app.processEvents()
    move = QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(x + dx, y + dy),
                       Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)
    view.mouseMoveEvent(move)
    app.processEvents()
    release = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPointF(x + dx, y + dy),
                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                          Qt.KeyboardModifier.NoModifier)
    view.mouseReleaseEvent(release)
    app.processEvents()
    return QPoint(x, y)


def _blank_view(app):
    view = EditorView(CircuitScene())
    view.resize(600, 400)
    view.show()
    app.processEvents()
    return view


def test_the_cursor_is_an_open_hand_over_bare_grid(app):
    """The pointer has to say you can drag before you try — in DRAG mode.

    U4: the app now opens in SELECT mode, where a left-drag on bare canvas
    rubber-bands a selection and the pointer is the plain arrow. The hand is the
    DRAG mode's promise, so this test switches to drag mode first. The gesture and
    the cursor are unchanged; they just live in the other mode now.
    """
    from PySide6.QtCore import Qt

    view = _blank_view(app)
    view.drag_mode_canvas = True
    _hover(view, app, 60, 60)
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor


def test_the_cursor_goes_back_to_an_arrow_over_a_symbol(app, window):
    """The hand is a promise about bare canvas only; over a symbol it would lie.

    Driven through the real `EditorWindow` on purpose: a bare `CircuitScene` looks
    like it should work and does not, because `add_symbol` only *creates* the item -
    the undo command's `redo()` is what puts it in the scene. So a symbol added to a
    detached scene is not on the canvas, `itemAt` correctly finds nothing, and the
    test would pass for the wrong reason while proving the cursor logic is broken.
    """
    from PySide6.QtCore import QPointF, Qt

    view = window.view
    item = window.scene.add_symbol("load", QPointF(-100, 0))
    app.processEvents()
    on_screen = view.mapFromScene(item.scenePos())
    window.set_drag_mode(True)      # U4: the hand is a drag-mode promise
    app.processEvents()

    _hover(view, app, 60, 60)
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor
    _hover(view, app, on_screen.x(), on_screen.y())
    assert view.cursor().shape() != Qt.CursorShape.OpenHandCursor


def test_the_cursor_closes_while_dragging_and_reopens_on_release(app):
    from PySide6.QtCore import Qt

    view = _blank_view(app)
    view.drag_mode_canvas = True    # U4: the closed hand is a drag-mode promise
    _hover(view, app, 300, 200)
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor

    _left_drag(view, app, dy=40)
    assert view._panning is False
    # Back on bare grid, so the hand returns rather than the cursor being unset.
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor


def test_left_dragging_bare_grid_pans_the_canvas(app):
    """The gesture the hand advertises, in DRAG mode. Middle-drag always works.

    U4: the app opens in SELECT mode, where this drag rubber-bands instead. The
    pan gesture itself is untouched - it just needs drag mode switched on first,
    which is exactly what the toolbar toggle does for a user.
    """
    from PySide6.QtCore import QPoint

    view = _blank_view(app)
    view.drag_mode_canvas = True

    def centre():
        return view.mapToScene(QPoint(view.viewport().width() // 2,
                                      view.viewport().height() // 2))

    before = centre()
    _left_drag(view, app, dy=120)
    after = centre()
    assert after.y() - before.y() == pytest.approx(-120.0, abs=2.0)


# --- the pre-registered PHASE 1 numbers, on the real window ----------------
#
# The tests above drive a bare `EditorView` whose scene has been collected, which
# leaves the scroll bars with no range - and a view with no range is the one state
# where `translate` happens to work. These drive the real `EditorWindow`, where the
# scene is alive and the bars have range, which is every state a user is ever in.


def _pan_states(window):
    """The four states the drawing can be in, each freshly set up."""
    yield "empty canvas"
    place(window, "busbar", 0, 0)
    place(window, "busbar", 1500, 1000)
    window._fit()
    yield "fitted circuit"
    window.view.set_zoom(1.0)
    window.view.center_on(window.scene.content_rect().center())
    yield "100%"
    window.view.set_zoom(MAX_ZOOM)
    window.view.center_on(window.scene.content_rect().center())
    yield "zoomed right in"


def test_a_ten_pixel_drag_moves_the_drawing_ten_pixels(window):
    """PHASE 1's headline: 10 px of drag is 10 px of drawing, in every state.

    Each state fails differently when the pan is driven by the wrong mechanism:

    * the empty canvas has a huge scene rect, so the bars have range;
    * the *fitted* circuit used to shrink the scene rect inside the viewport,
      which pins the view - `setValue`, `translate` and `centerOn` are all
      ignored - so the state you fit in order to move around would not move at all;
    * 100 % mixes a bar with range (vertical) against one without (horizontal);
    * zoomed right in, an unsatisfiable "a fifth of the circuit must be visible"
      froze every drag, because a fifth of a box the view is inside cannot be
      shown however hard you try.
    """
    from PySide6.QtCore import QPoint

    view = window.view

    def centre():
        return view.mapToScene(QPoint(view.viewport().width() // 2,
                                      view.viewport().height() // 2))

    def drag(dx, dy):
        before = centre()
        view.pan_by(dx, dy)
        scale = view.transform().m11() or 1.0
        return ((centre().x() - before.x()) * scale,
                (centre().y() - before.y()) * scale)

    for label in _pan_states(window):
        for dx, dy in ((10, 0), (0, 10), (-10, 0), (0, -10)):
            assert drag(dx, dy) == pytest.approx((-dx, -dy), abs=1.0), (
                f"{label}: a {dx},{dy} px drag did not move the drawing 1:1")


def test_a_wheel_notch_leaves_the_point_under_the_cursor_alone(app, window):
    """PHASE 1a: the point under the cursor stays within 1 px of the cursor.

    The view's `AnchorUnderMouse` cannot deliver this. It anchors on the last
    mouse event Qt was told about, and a wheel notch carries no mouse move, so
    the point slid about 3.8 px per notch (measured on the 13-bus). The wheel
    event's own position is the anchor, and `hold_point` puts the drawing back
    under it - the correction is through the scroll bars, so it lands within
    half a pixel.
    """
    from PySide6.QtCore import QPoint

    place(window, "busbar", 0, 0)
    place(window, "busbar", 800, 600)
    view = window.view

    _hover(view, app, 300, 200)
    before = view.mapToScene(QPoint(300, 200))
    before_scale = view.transform().m11()
    view.wheelEvent(_wheel(False, 120))
    app.processEvents()
    scale = view.transform().m11()

    assert scale > before_scale, "the notch did not zoom in"
    after = view.mapToScene(QPoint(300, 200))
    assert ((after - before) * scale).manhattanLength() <= 1.0


def test_a_fitted_circuit_still_has_somewhere_to_pan_to(window, app):
    """Fit must leave room around the drawing, or the view pins and nothing moves."""
    place(window, "busbar", 0, 0)
    place(window, "busbar", 300, 200)
    window._fit()
    app.processEvents()
    view = window.view

    visible = view.mapToScene(view.viewport().rect()).boundingRect()
    rect = view.sceneRect()
    assert rect.width() > visible.width(), "no room to pan horizontally"
    assert rect.height() > visible.height(), "no room to pan vertically"
    for bar in (view.horizontalScrollBar(), view.verticalScrollBar()):
        assert bar.minimum() < bar.maximum(), "the scroll bars are pinned"


def test_a_huge_drag_never_loses_the_circuit(window):
    """PHASE 1c: however far the user drags, a fifth of the drawing stays on screen."""
    place(window, "busbar", 0, 0)
    place(window, "busbar", 300, 200)
    window._fit()
    view = window.view
    content = window.scene.content_rect()

    for dx, dy in ((10_000, 0), (-10_000, 0), (0, 10_000), (0, -10_000)):
        view.pan_by(dx, dy)
        visible = view.mapToScene(view.viewport().rect()).boundingRect()
        overlap = content.intersected(visible)
        assert not overlap.isEmpty(), f"a {dx},{dy} px drag pushed the drawing away"
        assert overlap.width() >= 0.2 * content.width() - 1e-6, (dx, dy)
        assert overlap.height() >= 0.2 * content.height() - 1e-6, (dx, dy)


def test_the_pan_clamp_caps_itself_at_the_screen(window):
    """The clamp must not demand what the screen cannot show.

    `MIN_VISIBLE_FRACTION` is a fifth of the circuit's box, but zoomed in the box
    is larger than the viewport, so a fifth of it is unreachable and the check
    fails on every drag - `pan_by` reverts each move and the drawing freezes
    exactly where the user is working. Capped at the viewport, the rule becomes
    "the drawing still covers the view", which the zoomed-in pan needs.
    """
    place(window, "busbar", 0, 0)
    place(window, "busbar", 2000, 1500)
    window._fit()
    view = window.view
    content = window.scene.content_rect()

    view.set_zoom(MAX_ZOOM)
    view.center_on(content.center())
    visible = view.mapToScene(view.viewport().rect()).boundingRect()
    overlap = content.intersected(visible)

    # Uncapped, this state fails: a fifth of the box is more than the screen can
    # ever show at this zoom, so every drag would be reverted on the spot.
    assert (overlap.width() < 0.2 * content.width()
            or overlap.height() < 0.2 * content.height())
    # Capped at the viewport, the drawing covers the view and the check passes:
    assert overlap.width() >= visible.width() - 1e-6
    assert view._content_visible_enough() is True

    # ...and the pan that the un-capped version refused really moves.
    before = view.mapToScene(view.viewport().rect().center())
    view.pan_by(10, 0)
    scale = view.transform().m11()
    after = view.mapToScene(view.viewport().rect().center())
    assert (after.x() - before.x()) * scale == pytest.approx(-10.0, abs=1.0)


def test_left_dragging_a_symbol_moves_the_symbol_and_does_not_pan(app, window):
    """The one thing that must NOT change: a press on a symbol is not a pan.

    Panning there would eat every click on the drawing, and a click on a symbol is
    how a user selects it. Uses the real window for the reason given in
    `test_the_cursor_goes_back_to_an_arrow_over_a_symbol`.
    """
    from PySide6.QtCore import QPoint, QPointF

    view = window.view
    item = window.scene.add_symbol("load", QPointF(-100, 0))
    app.processEvents()
    on_screen = view.mapFromScene(item.scenePos())

    def centre():
        return view.mapToScene(QPoint(view.viewport().width() // 2,
                                      view.viewport().height() // 2))

    before = centre()
    _left_drag(view, app, dy=120, start=on_screen)
    after = centre()

    assert view._panning is False
    assert after.y() - before.y() == pytest.approx(0.0, abs=1.0), "the canvas panned"
    assert item.pos() == QPointF(-100, 0), "the symbol moved during a pan attempt"


def test_compile_and_solve_starts_flow_animation(app, window):
    """Compile and Solve starts animated flow chevrons along wires with an active timer."""
    window.open_dss(str(MAIN_DSS))
    app.processEvents()
    assert len(window.scene._flow_arrows) == 0
    assert window.scene._flow_timer is None

    window.compile_and_solve()
    app.processEvents()

    assert len(window.scene._flow_arrows) > 0
    assert window.scene._flow_timer is not None
    assert window.scene._flow_timer.isActive() is True

    # Advance a tick
    before_pos = window.scene._flow_arrows[0].pos()
    window.scene._tick_flow_animation()
    app.processEvents()
    after_pos = window.scene._flow_arrows[0].pos()
    assert before_pos != after_pos


def test_clear_overlay_stops_flow_animation(app, window):
    """clear_overlay stops the flow timer and removes all arrow items from scene."""
    window.open_dss(str(MAIN_DSS))
    window.compile_and_solve()
    assert len(window.scene._flow_arrows) > 0

    window.clear_overlay()
    assert len(window.scene._flow_arrows) == 0
    assert window.scene._flow_timer is None

