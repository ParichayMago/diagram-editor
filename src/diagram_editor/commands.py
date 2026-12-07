"""Undoable edits to a diagram.

Every change a user makes goes through one of these commands on the scene's
QUndoStack. Commands keep the actual box and arrow objects, so undoing a
delete puts back the same items with their names, labels, ids and positions,
and at the same place in the saved file's order.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF
from PySide6.QtGui import QUndoCommand

from diagram_editor.items import ArrowItem, BoxItem

if TYPE_CHECKING:
    from diagram_editor.scene import DiagramScene

# Commands sharing this id are offered to each other for merging; only
# AddBoxCommand accepts, absorbing the naming of a box it just created.
NAMING_MERGE_ID = 1


def describe_box(box: BoxItem) -> str:
    return f"“{box.name}”" if box.name else "untitled box"


class AddBoxCommand(QUndoCommand):
    def __init__(self, scene: DiagramScene, box: BoxItem, naming: bool = False) -> None:
        super().__init__("Add box")
        self.scene = scene
        self.box = box
        # True while the box was created for typing its name straight away;
        # that first name then belongs to this command.
        self._naming = naming

    def redo(self) -> None:
        self.scene._insert_box(self.box)

    def undo(self) -> None:
        self.scene._detach_box(self.box)

    def id(self) -> int:
        return NAMING_MERGE_ID

    def mergeWith(self, other: QUndoCommand) -> bool:
        if self._naming and isinstance(other, RenameCommand) and other.item is self.box:
            self._naming = False
            self.setText(f"Add box {describe_box(self.box)}")
            return True
        return False


class AddArrowCommand(QUndoCommand):
    def __init__(self, scene: DiagramScene, arrow: ArrowItem) -> None:
        super().__init__("Add arrow")
        self.scene = scene
        self.arrow = arrow

    def redo(self) -> None:
        self.scene._insert_arrow(self.arrow)

    def undo(self) -> None:
        self.scene._detach_arrow(self.arrow)


class DeleteCommand(QUndoCommand):
    """Delete boxes and arrows, including every arrow attached to a deleted box."""

    def __init__(
        self, scene: DiagramScene, boxes: list[BoxItem], arrows: list[ArrowItem]
    ) -> None:
        super().__init__()
        self.scene = scene
        all_arrows = set(arrows)
        for box in boxes:
            all_arrows.update(box.arrows)
        box_order = scene.boxes()
        arrow_order = scene.arrows()
        self.boxes = sorted(set(boxes), key=box_order.index)
        self.arrows = sorted(all_arrows, key=arrow_order.index)
        self.box_indices = [box_order.index(b) for b in self.boxes]
        self.arrow_indices = [arrow_order.index(a) for a in self.arrows]
        if len(self.boxes) == 1 and not set(arrows) - set(self.boxes[0].arrows):
            self.setText(f"Delete {describe_box(self.boxes[0])}")
        elif not self.boxes and len(self.arrows) == 1:
            self.setText("Delete arrow")
        else:
            self.setText(f"Delete {len(self.boxes) + len(self.arrows)} items")

    def redo(self) -> None:
        for arrow in reversed(self.arrows):
            self.scene._detach_arrow(arrow)
        for box in reversed(self.boxes):
            self.scene._detach_box(box)

    def undo(self) -> None:
        # Inserting in ascending order at the recorded indices rebuilds the
        # original order exactly.
        for box, index in zip(self.boxes, self.box_indices):
            self.scene._insert_box(box, index)
        for arrow, index in zip(self.arrows, self.arrow_indices):
            self.scene._insert_arrow(arrow, index)
        self.scene.clearSelection()
        for item in [*self.boxes, *self.arrows]:
            item.setSelected(True)


class MoveCommand(QUndoCommand):
    def __init__(self, moves: dict[BoxItem, tuple[QPointF, QPointF]]) -> None:
        """``moves`` maps each box to its (old, new) position."""
        if len(moves) == 1:
            text = f"Move {describe_box(next(iter(moves)))}"
        else:
            text = f"Move {len(moves)} boxes"
        super().__init__(text)
        self.moves = {box: (QPointF(old), QPointF(new)) for box, (old, new) in moves.items()}

    def redo(self) -> None:
        for box, (_, new) in self.moves.items():
            box.setPos(new)

    def undo(self) -> None:
        for box, (old, _) in self.moves.items():
            box.setPos(old)


class PinCommand(QUndoCommand):
    """Pin boxes so Layout leaves them where they are, or unpin them."""

    def __init__(self, boxes: list[BoxItem], pinned: bool) -> None:
        verb = "Pin" if pinned else "Unpin"
        super().__init__(
            f"{verb} {describe_box(boxes[0])}" if len(boxes) == 1 else f"{verb} {len(boxes)} boxes"
        )
        self.boxes = list(boxes)
        self.pinned = pinned
        self.before = [box.pinned for box in boxes]

    def redo(self) -> None:
        for box in self.boxes:
            box.pinned = self.pinned

    def undo(self) -> None:
        for box, was in zip(self.boxes, self.before):
            box.pinned = was


class LayoutCommand(QUndoCommand):
    """Put boxes in new places, give arrows new routes and move labels, as one step."""

    def __init__(
        self,
        moves: dict[BoxItem, tuple[QPointF, QPointF]],
        routes: dict[ArrowItem, tuple[list[QPointF], list[QPointF]]],
        labels: dict[ArrowItem, tuple[float, float]],
        scene: DiagramScene,
        direction: tuple[str, str],
    ) -> None:
        """``moves`` maps each box to its (old, new) position, ``routes`` each
        arrow to its (old, new) waypoints, ``labels`` each arrow to its
        (old, new) label position and ``direction`` is the scene's (old, new)
        layout direction."""
        super().__init__("Layout" if moves or routes or labels else "Layout direction")
        self.scene = scene
        self.direction = direction
        self.moves = {box: (QPointF(old), QPointF(new)) for box, (old, new) in moves.items()}
        self.routes = {
            arrow: ([QPointF(p) for p in old], [QPointF(p) for p in new])
            for arrow, (old, new) in routes.items()
        }
        self.labels = dict(labels)

    def redo(self) -> None:
        self._apply(1)

    def undo(self) -> None:
        self._apply(0)

    def _apply(self, which: int) -> None:
        self.scene._set_layout_direction(self.direction[which])
        for box, positions in self.moves.items():
            box.setPos(positions[which])
        for arrow, points in self.routes.items():
            arrow.set_waypoints(points[which])
        for arrow, position in self.labels.items():
            arrow.set_label_position(position[which])


class ReconnectArrowCommand(QUndoCommand):
    """Move one end of an arrow to a different box. Its label stays as it is.

    Bends the arrow was routed through belong to the old connection, so the
    arrow goes straight until the next layout.
    """

    def __init__(
        self, scene: DiagramScene, arrow: ArrowItem, end: str, old: BoxItem, new: BoxItem
    ) -> None:
        super().__init__(f"Reconnect arrow to {describe_box(new)}")
        self.scene = scene
        self.arrow = arrow
        self.end = end
        self.old = old
        self.new = new
        self.waypoints = [QPointF(p) for p in arrow.waypoints]

    def redo(self) -> None:
        self.arrow.waypoints = []
        self.scene._reattach_arrow(self.arrow, self.end, self.new)

    def undo(self) -> None:
        self.arrow.waypoints = [QPointF(p) for p in self.waypoints]
        self.scene._reattach_arrow(self.arrow, self.end, self.old)


class MoveLabelCommand(QUndoCommand):
    def __init__(self, arrow: ArrowItem, before: float, after: float) -> None:
        super().__init__("Move arrow label")
        self.arrow = arrow
        self.before = before
        self.after = after

    def redo(self) -> None:
        self.arrow.set_label_position(self.after)

    def undo(self) -> None:
        self.arrow.set_label_position(self.before)


class RenameCommand(QUndoCommand):
    """Change a box's name or an arrow's label."""

    def __init__(self, item: BoxItem | ArrowItem, before: str, after: str) -> None:
        super().__init__("Rename box" if isinstance(item, BoxItem) else "Edit arrow label")
        self.item = item
        self.before = before
        self.after = after

    def _set(self, text: str) -> None:
        if self.item.label.toPlainText() != text:
            self.item.label.setPlainText(text)

    def redo(self) -> None:
        self._set(self.after)

    def undo(self) -> None:
        self._set(self.before)

    def id(self) -> int:
        return NAMING_MERGE_ID

    def mergeWith(self, other: QUndoCommand) -> bool:
        return False
