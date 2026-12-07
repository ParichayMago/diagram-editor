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

from diagram_editor.items import ArrowItem, BoxItem, RegionItem

if TYPE_CHECKING:
    from diagram_editor.scene import DiagramScene

# Commands sharing this id are offered to each other for merging; only
# AddBoxCommand accepts, absorbing the naming of a box it just created.
NAMING_MERGE_ID = 1


def describe_box(box: BoxItem) -> str:
    return f"“{box.name}”" if box.name else "untitled box"


def describe_region(region: RegionItem) -> str:
    return f"“{region.name}”" if region.name else "untitled region"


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


class AddRegionCommand(QUndoCommand):
    def __init__(self, scene: DiagramScene, region: RegionItem, naming: bool = False) -> None:
        super().__init__("Add region")
        self.scene = scene
        self.region = region
        # True while the region was created for typing its name straight away.
        self._naming = naming

    def redo(self) -> None:
        self.scene._insert_region(self.region)

    def undo(self) -> None:
        self.scene._detach_region(self.region)

    def id(self) -> int:
        return NAMING_MERGE_ID

    def mergeWith(self, other: QUndoCommand) -> bool:
        if self._naming and isinstance(other, RenameCommand) and other.item is self.region:
            self._naming = False
            self.setText(f"Add region {describe_region(self.region)}")
            return True
        return False


class RegionMembersCommand(QUndoCommand):
    """Change which boxes a region frames. It must keep at least one."""

    def __init__(
        self, scene: DiagramScene, region: RegionItem, after: list[BoxItem], text: str
    ) -> None:
        super().__init__(text)
        self.scene = scene
        self.region = region
        self.before = list(region.members)
        self.after = list(after)

    def redo(self) -> None:
        self.scene._set_region_members(self.region, self.after)

    def undo(self) -> None:
        self.scene._set_region_members(self.region, self.before)


class CollapseCommand(QUndoCommand):
    """Fold regions to a bar with their name, or open them again. Nothing moves."""

    def __init__(self, scene: DiagramScene, regions: list[RegionItem], collapsed: bool) -> None:
        verb = "Fold" if collapsed else "Unfold"
        what = describe_region(regions[0]) if len(regions) == 1 else f"{len(regions)} regions"
        super().__init__(f"{verb} {what}")
        self.scene = scene
        self.regions = list(regions)
        self.collapsed = collapsed

    def redo(self) -> None:
        self.scene._apply_collapsed(self.regions, self.collapsed)

    def undo(self) -> None:
        self.scene._apply_collapsed(self.regions, not self.collapsed)


class RevealCommand(QUndoCommand):
    """Unfold the regions hiding a box, select it and bring it into view.

    Undo folds them again and puts back what the user was looking at: the same
    zoom and centre, and the same selection. Redo shows the box again.
    """

    def __init__(
        self,
        scene: DiagramScene,
        box: BoxItem,
        regions: list[RegionItem],
        view_before: object,
        selection_before: list,
    ) -> None:
        super().__init__(f"Show {describe_box(box)}")
        self.scene = scene
        self.box = box
        self.regions = list(regions)
        self.view_before = view_before
        self.selection_before = list(selection_before)
        # Known once the view has moved to the box, so the first redo leaves it to the caller.
        self.view_after: object = None

    def redo(self) -> None:
        self.scene._apply_collapsed(self.regions, False)
        if self.view_after is not None:
            self.scene.clearSelection()
            self.box.setSelected(True)
            self.scene.restore_view(self.view_after)

    def undo(self) -> None:
        self.scene._apply_collapsed(self.regions, True)
        self.scene.clearSelection()
        for item in self.selection_before:
            if item.scene() is self.scene and item.isVisible():
                item.setSelected(True)
        self.scene.restore_view(self.view_before)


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
    """Delete boxes, arrows and regions.

    Every arrow attached to a deleted box goes too. Deleting a region leaves its
    boxes; deleting boxes takes them out of their regions, and a region left
    with no boxes goes as well.
    """

    def __init__(
        self,
        scene: DiagramScene,
        boxes: list[BoxItem],
        arrows: list[ArrowItem],
        regions: list[RegionItem] | None = None,
    ) -> None:
        super().__init__()
        self.scene = scene
        gone = set(boxes)
        region_order = scene.regions()
        touched = [r for r in region_order if gone & set(r.members)]
        removed = set(regions or [])
        removed.update(r for r in touched if set(r.members) <= gone)
        self.regions = sorted(removed, key=region_order.index)
        self.region_indices = [region_order.index(r) for r in self.regions]
        # Regions that stay but lose boxes, with the boxes they had.
        self.shrinking = [
            (r, list(r.members), [b for b in r.members if b not in gone])
            for r in touched
            if r not in removed
        ]
        # Regions that go keep their boxes, so undo can frame them again.
        self.removed_members = [list(r.members) for r in self.regions]
        all_arrows = set(arrows)
        for box in boxes:
            all_arrows.update(box.arrows)
        box_order = scene.boxes()
        arrow_order = scene.arrows()
        self.boxes = sorted(set(boxes), key=box_order.index)
        self.arrows = sorted(all_arrows, key=arrow_order.index)
        self.box_indices = [box_order.index(b) for b in self.boxes]
        self.arrow_indices = [arrow_order.index(a) for a in self.arrows]
        explicit = len(regions or [])
        if len(self.boxes) == 1 and not set(arrows) - set(self.boxes[0].arrows) and not explicit:
            self.setText(f"Delete {describe_box(self.boxes[0])}")
        elif not self.boxes and not self.arrows and len(self.regions) == 1:
            self.setText(f"Delete region {describe_region(self.regions[0])}")
        elif not self.boxes and not self.regions and len(self.arrows) == 1:
            self.setText("Delete arrow")
        else:
            count = len(self.boxes) + len(self.arrows) + explicit
            self.setText(f"Delete {count} items")

    def redo(self) -> None:
        for arrow in reversed(self.arrows):
            self.scene._detach_arrow(arrow)
        for region, _, after in self.shrinking:
            self.scene._set_region_members(region, after)
        for region in reversed(self.regions):
            self.scene._detach_region(region)
        for box in reversed(self.boxes):
            self.scene._detach_box(box)

    def undo(self) -> None:
        # Inserting in ascending order at the recorded indices rebuilds the
        # original order exactly.
        for box, index in zip(self.boxes, self.box_indices):
            self.scene._insert_box(box, index)
        for region, members, index in zip(self.regions, self.removed_members, self.region_indices):
            region.members = list(members)
            self.scene._insert_region(region, index)
        for region, before, _ in self.shrinking:
            self.scene._set_region_members(region, before)
        for arrow, index in zip(self.arrows, self.arrow_indices):
            self.scene._insert_arrow(arrow, index)
        self.scene.clearSelection()
        for item in [*self.boxes, *self.arrows, *self.regions]:
            item.setSelected(True)


class MoveCommand(QUndoCommand):
    def __init__(
        self,
        moves: dict[BoxItem, tuple[QPointF, QPointF]],
        routes: dict[ArrowItem, tuple[list[QPointF], list[QPointF]]] | None = None,
        text: str | None = None,
    ) -> None:
        """``moves`` maps each box to its (old, new) position; ``routes`` maps
        arrows that move along with them to their (old, new) waypoints."""
        if text is None:
            if len(moves) == 1:
                text = f"Move {describe_box(next(iter(moves)))}"
            else:
                text = f"Move {len(moves)} boxes"
        super().__init__(text)
        self.moves = {box: (QPointF(old), QPointF(new)) for box, (old, new) in moves.items()}
        self.routes = {
            arrow: ([QPointF(p) for p in old], [QPointF(p) for p in new])
            for arrow, (old, new) in (routes or {}).items()
        }

    def redo(self) -> None:
        for box, (_, new) in self.moves.items():
            box.setPos(new)
        for arrow, (_, new) in self.routes.items():
            arrow.set_waypoints(new)

    def undo(self) -> None:
        for box, (old, _) in self.moves.items():
            box.setPos(old)
        for arrow, (old, _) in self.routes.items():
            arrow.set_waypoints(old)


class PinCommand(QUndoCommand):
    """Pin boxes and regions so Layout leaves them where they are, or unpin them."""

    def __init__(self, items: list[BoxItem | RegionItem], pinned: bool) -> None:
        verb = "Pin" if pinned else "Unpin"
        if len(items) == 1:
            item = items[0]
            text = f"{verb} {describe_box(item) if isinstance(item, BoxItem) else describe_region(item)}"
        elif all(isinstance(item, BoxItem) for item in items):
            text = f"{verb} {len(items)} boxes"
        elif all(isinstance(item, RegionItem) for item in items):
            text = f"{verb} {len(items)} regions"
        else:
            text = f"{verb} {len(items)} items"
        super().__init__(text)
        self.items = list(items)
        self.pinned = pinned
        self.before = [item.pinned for item in items]

    def redo(self) -> None:
        for item in self.items:
            item.pinned = self.pinned

    def undo(self) -> None:
        for item, was in zip(self.items, self.before):
            item.pinned = was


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
        super().__init__(
            "Rename box" if isinstance(item, BoxItem)
            else "Rename region" if isinstance(item, RegionItem)
            else "Edit arrow label"
        )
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
