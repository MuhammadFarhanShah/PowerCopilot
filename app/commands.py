"""One `QUndoCommand` per gesture - ROADMAP step 8.

Every mutation of the drawing goes through this file, so undo has exactly one place
to look. The rule, taken from the survey's accepted design: **one gesture is one undo
step**, and **selecting is not an undo step at all**.

That second rule is why selection lives in the scene rather than in a command. A user
shift-clicking through five symbols to delete them should press Ctrl+Z once and get
all five back, not have to walk back through five selection changes first.

`MoveSymbols` is the command that makes "one gesture = one step" real: it carries the
before and after positions of *every* symbol that moved, so a drag of six selected
symbols pushes a single command, not six. Qt has already moved the items by the time
we are called, so the command records the difference rather than performing it.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtGui import QUndoCommand


class AddSymbol(QUndoCommand):
    """Place one symbol.

    Takes the item the scene already built, rather than a kind to build from. The
    first version rebuilt it inside redo(), and `redo()` runs twice for a single
    push() - once by the caller, once by the stack - so every placement produced
    three items stacked on the same spot, and undo removed one and left two orphans.
    That is precisely the roadmap's "Delete leaves an orphan" failure, arriving
    through the other door, and it is why the command now owns the exact object.
    """

    def __init__(self, scene, item):
        super().__init__(f"Add {item.kind}")
        self._scene = scene
        self._item = item

    def redo(self) -> None:
        self._scene.add_item(self._item)

    def undo(self) -> None:
        self._scene.remove_item(self._item)


class DeleteSymbols(QUndoCommand):
    """Remove one or more symbols AND every wire attached to them.

    Takes a list rather than a single item so that deleting a multi-selection is one
    command. `Delete leaves an orphan` is the roadmap's falsification for this file,
    which is why redo() re-adds exactly the same item objects rather than rebuilding
    them from their kinds: a rebuilt item would come back with a fresh id and no link
    to anything already wired to it.

    The attached wires go with the symbols, in the SAME command. Deleting a load and
    leaving its wire behind leaves a wire with one end pointing at something that no
    longer exists - a dangling edge that compiles into a circuit with a terminal on a
    bus nobody can name, and which only surfaces as a wrong answer much later. One
    command also means one Ctrl+Z puts the whole thing back.
    """

    def __init__(self, scene, items: list):
        names = ", ".join(item.kind for item in items)
        super().__init__(f"Delete {names}" if len(items) != 1
                         else f"Delete {items[0].kind}")
        self._scene = scene
        self._items = list(items)
        self._positions = {item: item.pos() for item in self._items}
        # Collected at CONSTRUCTION time, not in redo(): after the first redo the wires
        # are detached from the scene and can no longer be found by searching it.
        self._wires = [wire for wire in scene.wires()
                      if wire.source in self._items or wire.target in self._items]

    def redo(self) -> None:
        for wire in self._wires:
            self._scene.remove_wire(wire)
        for item in self._items:
            self._scene.remove_item(item)
        self._scene.connectivity_changed()

    def undo(self) -> None:
        for item, position in self._positions.items():
            item.setPos(position)
            self._scene.add_item(item)
        for wire in self._wires:
            self._scene.add_wire(wire)
        self._scene.connectivity_changed()


class MoveSymbols(QUndoCommand):
    """Move one or more symbols: ONE undo step for the whole gesture.

    Qt has already put the items where the drag left them when this is constructed,
    so `before` is captured by the scene at press time and passed in. The command
    then only has to put them back.
    """

    def __init__(self, scene, items: list, before: dict, after: dict):
        moved = len([item for item in before if before[item] != after[item]])
        super().__init__("Move" if moved == 1 else f"Move {moved} symbols")
        self._scene = scene
        self._before = dict(before)
        self._after = dict(after)

    def redo(self) -> None:
        for item, position in self._after.items():
            item.setPos(position)

    def undo(self) -> None:
        for item, position in self._before.items():
            item.setPos(position)


class RelayoutSymbols(QUndoCommand):
    """Lay the whole drawing out again, as ONE undo step.

    "Re-layout" moves every symbol at once, so it is one thing the user did and
    therefore one entry on the stack - forty separate moves would mean forty undos
    to get back to where they were. The tables are taken at construction, and the
    items are the ones already on the canvas: a re-layout must not rebuild the
    symbols, because a rebuilt symbol comes back with a fresh id and every wire
    pointing at it falls off.
    """

    def __init__(self, before: dict, after: dict,
                 before_waypoints: dict | None = None,
                 after_waypoints: dict | None = None) -> None:
        super().__init__("Re-layout")
        self._before = dict(before)
        self._after = dict(after)
        self._before_waypoints = dict(before_waypoints or {})
        self._after_waypoints = dict(after_waypoints or {})

    def redo(self) -> None:
        self._apply(self._after, self._after_waypoints)

    def undo(self) -> None:
        self._apply(self._before, self._before_waypoints)

    def _apply(self, table: dict, waypoint_table: dict) -> None:
        for item, state in table.items():
            if isinstance(state, dict):
                item.setPos(state["position"])
                item.setRotation(state["rotation"])
                width = state.get("width")
                if width is not None and hasattr(item, "set_layout_width"):
                    item.set_layout_width(width)
            else:
                item.setPos(state)
        for wire, points in waypoint_table.items():
            wire.set_waypoints(points)


class ClearCanvas(QUndoCommand):
    """Remove everything, as one step - used by File > New.

    Exists so "New" is undoable. Without it, File > New would be the one action in
    the editor that destroys a drawing irrecoverably.
    """

    def __init__(self, scene, items: list):
        super().__init__("New drawing" if items else "No change")
        self._scene = scene
        self._items = list(items)
        self._positions = {item: item.pos() for item in self._items}
        self._wires = list(scene.wires())

    def redo(self) -> None:
        for wire in self._wires:
            self._scene.remove_wire(wire)
        for item in self._items:
            self._scene.remove_item(item)
        self._scene.connectivity_changed()

    def undo(self) -> None:
        for item, position in self._positions.items():
            item.setPos(position)
            self._scene.add_item(item)
        for wire in self._wires:
            self._scene.add_wire(wire)
        self._scene.connectivity_changed()

class ConnectEdge(QUndoCommand):
    """Draw one wire between two terminals.

    `type` is "wire" or "line", and the difference is electrical, not cosmetic: a
    *wire* is pure connectivity and merges the two buses, while a *line* is an OpenDSS
    Line object carrying its own impedance, so its two ends stay on separate buses.
    `connectivity.synthesize` treats them differently, which is the whole reason the
    model has both edge types.
    """

    def __init__(self, scene, source, source_terminal, target, target_terminal,
                 edge_type="wire"):
        label = "Wire" if edge_type == "wire" else "Line"
        super().__init__(f"{label} {source.kind}.{source_terminal}"
                         f" to {target.kind}.{target_terminal}")
        self._scene = scene
        self._source = source
        self._source_terminal = source_terminal
        self._target = target
        self._target_terminal = target_terminal
        self._type = edge_type
        self._item = None

    def redo(self) -> None:
        from app.items_edge import WireItem

        self._item = WireItem(self._source, self._source_terminal,
                              self._target, self._target_terminal,
                              edge_type=self._type)
        self._scene.add_wire(self._item)
        self._scene.connectivity_changed()

    def undo(self) -> None:
        if self._item is not None:
            self._scene.remove_wire(self._item)
            self._item = None
            self._scene.connectivity_changed()


class DeleteWires(QUndoCommand):
    """Remove one or more wires, as a single gesture.

    Deleting a wire is a normal edit, not a special case, so it goes on the same
    stack as everything else. Grouped like `DeleteSymbols` for the same reason: a
    rubber-band delete over ten wires is one thing the user did.
    """

    def __init__(self, scene, wires):
        super().__init__("Delete wire" if len(wires) == 1
                         else f"Delete {len(wires)} wires")
        self._scene = scene
        self._wires = list(wires)

    def redo(self) -> None:
        for wire in self._wires:
            self._scene.remove_wire(wire)
        self._scene.connectivity_changed()

    def undo(self) -> None:
        for wire in self._wires:
            self._scene.add_wire(wire)
        self._scene.connectivity_changed()

class SetParam(QUndoCommand):
    """Change one field on one symbol.

    One command per *edit*, not per keystroke. A spin box emits while the user is
    still typing, and a command per keystroke would mean twenty undos to back out of
    one correction; the form only emits on `editingFinished`, so one edit is one undo
    step and that is the granularity a user expects.
    """

    def __init__(self, scene, symbol, key: str, before, after):
        super().__init__(f"Set {symbol.kind}.{key} = {after}")
        self._scene = scene
        self._symbol = symbol
        self._key = key
        self._before = before
        self._after = after

    def _apply(self, value) -> None:
        if self._key == "edge_type":
            self._symbol.edge_type = value
        elif value is None:
            self._symbol.params.pop(self._key, None)
        else:
            self._symbol.params[self._key] = value
        self._scene.symbol_changed(self._symbol)

    def redo(self) -> None:
        self._apply(self._after)

    def undo(self) -> None:
        self._apply(self._before)