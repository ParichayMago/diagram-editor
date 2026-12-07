from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPen, QUndoCommand, QUndoStack
from PySide6.QtWidgets import QGraphicsLineItem, QGraphicsScene, QMenu

from diagram_editor.commands import (
    AddArrowCommand,
    AddBoxCommand,
    AddRegionCommand,
    CollapseCommand,
    DeleteCommand,
    LayoutCommand,
    MoveCommand,
    MoveLabelCommand,
    PinCommand,
    ReconnectArrowCommand,
    RegionMembersCommand,
    RevealCommand,
    RenameCommand,
    describe_box,
    describe_region,
)
from diagram_editor.items import (
    DEFAULT_LABEL_POSITION,
    SELECTION_COLOR,
    ArrowItem,
    BoxItem,
    EditableLabel,
    RegionItem,
    around_inner_frame,
    region_margins,
)
from diagram_editor.layout import LEFT_TO_RIGHT, TOP_TO_BOTTOM, choose_label_spots, layered_layout

SCENE_EXTENT = 20000.0
# How far along an arrow, in steps, a label may be tried, and how much
# wider than needed the gaps between columns get while labels don't fit.
LABEL_STEPS = 64
LABEL_SPREADS = (1.0, 1.4, 2.0, 3.0)


_INNER = around_inner_frame(QRectF(0, 0, 0, 0))
# How far a region's frame stands off a region inside it: at the sides and
# bottom, and above.
INNER_FRAME_MARGINS = (_INNER.right(), -_INNER.top())


def _same_place(a: QPointF, b: QPointF) -> bool:
    return abs(a.x() - b.x()) < 0.01 and abs(a.y() - b.y()) < 0.01


class Mode(Enum):
    SELECT = "select"
    CONNECT = "connect"


class DiagramScene(QGraphicsScene):
    """Holds the boxes and arrows and handles drawing new connections.

    Dragging from one box to another draws an arrow when the scene is in
    connect mode, or in select mode while Shift is held.
    """

    mode_changed = Signal(Mode)
    # A short message for the user, such as why an edit was refused.
    notice = Signal(str)
    # The direction Layout runs in changed, by an edit, undo or opening a file.
    layout_direction_changed = Signal(str)
    # A box was brought out of a folded region and the view should show it.
    reveal_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSceneRect(
            -SCENE_EXTENT / 2, -SCENE_EXTENT / 2, SCENE_EXTENT, SCENE_EXTENT
        )
        self.undo_stack = QUndoStack(self)
        self._mode = Mode.SELECT
        self._pending_source: BoxItem | None = None
        self._pending_line: QGraphicsLineItem | None = None
        # Kept in creation order so saved files list items in a stable order.
        self._boxes: list[BoxItem] = []
        self._arrows: list[ArrowItem] = []
        self._regions: list[RegionItem] = []
        # Every id handed out since the diagram was cleared, including boxes
        # that are deleted but could come back through undo.
        self._known_box_ids: set[str] = set()
        self._next_box_number = 1
        self._press_positions: dict[BoxItem, QPointF] | None = None
        self._layout_direction = LEFT_TO_RIGHT
        self._view = None

    def attach_view(self, view) -> None:
        """Tell the scene which view shows it, so edits that move the view can put it back on undo."""
        self._view = view

    def capture_view(self):
        """What the user is looking at (zoom and centre), or None if no view is attached."""
        return self._view.view_state() if self._view is not None else None

    def restore_view(self, state) -> None:
        if state is not None and self._view is not None:
            self._view.restore_view_state(state)

    @property
    def mode(self) -> Mode:
        return self._mode

    def set_mode(self, mode: Mode) -> None:
        if mode == self._mode:
            return
        self._cancel_pending_connection()
        self._mode = mode
        self.mode_changed.emit(mode)

    def boxes(self) -> list[BoxItem]:
        return list(self._boxes)

    def arrows(self) -> list[ArrowItem]:
        return list(self._arrows)

    def regions(self) -> list[RegionItem]:
        return list(self._regions)

    # Undoable edits. Each pushes a command onto the undo stack.

    def push(self, command: QUndoCommand) -> None:
        self.commit_editing()
        self.undo_stack.push(command)

    def undo(self) -> None:
        self.commit_editing()
        self.undo_stack.undo()

    def redo(self) -> None:
        self.commit_editing()
        self.undo_stack.redo()

    def commit_editing(self) -> None:
        """Finish any name or label being typed, so it is recorded as an edit."""
        focus = self.focusItem()
        if isinstance(focus, EditableLabel):
            focus.finish_editing()

    def add_box(
        self,
        pos: QPointF,
        name: str = "",
        edit: bool = False,
        box_id: str | None = None,
        select: bool = True,
        pinned: bool = False,
    ) -> BoxItem:
        box = BoxItem(name, box_id or self._new_box_id())
        box.setPos(pos)
        box.pinned = pinned
        self.push(AddBoxCommand(self, box, naming=edit))
        if select:
            self.clearSelection()
            box.setSelected(True)
        if edit:
            box.start_editing()
        return box

    def add_arrow(
        self,
        source: BoxItem,
        target: BoxItem,
        label: str = "",
        label_position: float = DEFAULT_LABEL_POSITION,
    ) -> ArrowItem | None:
        """Connect two boxes. Returns None for a self-connection or a duplicate."""
        if source is target:
            return None
        if any(arrow.target is target for arrow in source.arrows if arrow.source is source):
            return None
        arrow = ArrowItem(source, target, label, label_position)
        self.push(AddArrowCommand(self, arrow))
        return arrow

    def remove_arrow(self, arrow: ArrowItem) -> None:
        self.push(DeleteCommand(self, [], [arrow]))

    def remove_box(self, box: BoxItem) -> None:
        """Delete a box together with its arrows."""
        self.push(DeleteCommand(self, [box], []))

    def delete_selected(self) -> None:
        selected = self.selectedItems()
        boxes = [item for item in selected if isinstance(item, BoxItem)]
        arrows = [item for item in selected if isinstance(item, ArrowItem)]
        regions = [item for item in selected if isinstance(item, RegionItem)]
        if boxes or arrows or regions:
            self.push(DeleteCommand(self, boxes, arrows, regions))

    def move_boxes(self, positions: dict[BoxItem, QPointF]) -> None:
        moves = {
            box: (box.pos(), QPointF(pos))
            for box, pos in positions.items()
            if box.pos() != pos
        }
        if moves:
            self.push(MoveCommand(moves))

    def set_pinned(self, items: list[BoxItem | RegionItem], pinned: bool) -> None:
        """Pin or unpin boxes and regions; those already as asked are left out of the edit."""
        changing = [item for item in items if item.pinned != pinned]
        if changing:
            self.push(PinCommand(changing, pinned))

    def is_held(self, box: BoxItem) -> bool:
        """Whether Layout leaves ``box`` where it is: it is pinned, or it is in a pinned region."""
        return box.pinned or any(region.pinned for region in box.regions)

    def selected_boxes(self) -> list[BoxItem]:
        selected = set(self.selectedItems())
        return [box for box in self._boxes if box in selected]

    def selected_pinnable(self) -> list[BoxItem | RegionItem]:
        """The selected boxes and regions."""
        return [*self.selected_boxes(), *self.selected_regions()]

    def pin_verb(self) -> str:
        """"Unpin" when every selected box and region is pinned, otherwise "Pin"."""
        items = self.selected_pinnable()
        return "Unpin" if items and all(item.pinned for item in items) else "Pin"

    def toggle_pin_selected(self) -> None:
        """Pin the selected boxes and regions, or unpin them if they are all pinned already."""
        items = self.selected_pinnable()
        if items:
            self.set_pinned(items, not all(item.pinned for item in items))

    # Regions

    def add_region(
        self, boxes: list[BoxItem], name: str = "", edit: bool = False, pinned: bool = False
    ) -> RegionItem | None:
        """Frame ``boxes`` in a new region. Returns None if there are none."""
        members = [box for box in self._boxes if box in set(boxes)]
        if not members:
            return None
        region = RegionItem(members, name)
        region.pinned = pinned
        self.push(AddRegionCommand(self, region, naming=edit))
        if edit:
            self.clearSelection()
            region.setSelected(True)
            region.start_editing()
        return region

    def selected_regions(self) -> list[RegionItem]:
        selected = set(self.selectedItems())
        return [region for region in self._regions if region in selected]

    def group_selected(self) -> RegionItem | None:
        """Put the selected boxes in a new region and start naming it."""
        return self.add_region(self.selected_boxes(), edit=True)

    def can_add_to_region(self) -> bool:
        regions = self.selected_regions()
        return len(regions) == 1 and any(
            box not in regions[0].members for box in self.selected_boxes()
        )

    def add_selected_to_region(self) -> None:
        """Add the selected boxes to the one region that is selected too."""
        if self.can_add_to_region():
            region = self.selected_regions()[0]
            boxes = [b for b in self.selected_boxes() if b not in region.members]
            self.add_to_region(region, boxes)

    def add_to_region(self, region: RegionItem, boxes: list[BoxItem]) -> None:
        added = [box for box in self._boxes if box in set(boxes) and box not in region.members]
        if added:
            members = [box for box in self._boxes if box in region.members or box in added]
            self.push(RegionMembersCommand(
                self, region, members,
                f"Add {len(added)} box{'es' if len(added) > 1 else ''} to {describe_region(region)}",
            ))

    def can_remove_from_regions(self) -> bool:
        return any(box.regions for box in self.selected_boxes())

    def remove_selected_from_regions(self) -> None:
        self.remove_from_regions(self.selected_boxes())

    def remove_from_regions(self, boxes: list[BoxItem]) -> None:
        """Take boxes out of every region they are in; a region left empty is deleted."""
        leaving = set(boxes)
        affected = [r for r in self._regions if leaving & set(r.members)]
        if not affected:
            return
        self.undo_stack.beginMacro(f"Remove {len(leaving)} box{'es' if len(leaving) > 1 else ''} from regions")
        for region in affected:
            kept = [box for box in region.members if box not in leaving]
            if kept:
                self.push(RegionMembersCommand(
                    self, region, kept, f"Remove boxes from {describe_region(region)}"
                ))
            else:
                self.push(DeleteCommand(self, [], [], [region]))
        self.undo_stack.endMacro()

    def inner_regions(self, region: RegionItem) -> list[RegionItem]:
        """The regions directly inside ``region``: those whose boxes are all among
        its boxes, and that aren't inside another such region."""
        mine = set(region.members)
        inside = [
            other for other in self._regions
            if other is not region and set(other.members) < mine
        ]
        return [
            r for r in inside
            if not any(set(r.members) < set(o.members) for o in inside)
        ]

    def nesting_height(self, region: RegionItem) -> int:
        """How many levels of regions lie inside ``region``: those whose boxes are
        all among its boxes, and fewer."""
        mine = set(region.members)
        inside = [
            other for other in self._regions
            if other is not region and set(other.members) < mine
        ]
        return 1 + max(map(self.nesting_height, inside)) if inside else 0

    def region_at(self, pos: QPointF) -> RegionItem | None:
        return self._owner_at(pos, RegionItem)

    def region_dragged(self, region: RegionItem, before: dict, routes: dict) -> None:
        """Record a region the user finished dragging; its boxes are already in place."""
        moves = {
            box: (old, box.pos()) for box, old in before.items() if box.pos() != old
        }
        # The drag has been recorded here, so the scene doesn't record it again as boxes moving.
        self._press_positions = None
        if moves:
            delta = next(iter(moves.values()))[1] - next(iter(moves.values()))[0]
            self.push(MoveCommand(
                moves,
                {arrow: (old, [p + delta for p in old]) for arrow, old in routes.items()},
                f"Move region {describe_region(region)}",
            ))

    def folded_away(self, region: RegionItem) -> bool:
        """Whether ``region`` is out of sight because a folded region holds all its boxes."""
        mine = set(region.members)
        for other in self._regions:
            if other is region or not other.collapsed:
                continue
            theirs = set(other.members)
            if mine < theirs or (
                mine == theirs and self._regions.index(other) < self._regions.index(region)
            ):
                return True
        return False

    def set_collapsed(self, regions: list[RegionItem], collapsed: bool) -> None:
        """Fold regions to a bar with their name, or open them again; boxes stay where they are."""
        changing = [region for region in regions if region.collapsed != collapsed]
        if changing:
            self.push(CollapseCommand(self, changing, collapsed))

    def toggle_fold_selected(self) -> None:
        """Fold the selected regions, or open them if they are all folded already."""
        regions = self.selected_regions()
        if regions:
            self.set_collapsed(regions, not all(region.collapsed for region in regions))

    def fold_verb(self) -> str:
        regions = self.selected_regions()
        return "Unfold Region" if regions and all(r.collapsed for r in regions) else "Fold Region"

    def reveal_box(self, box: BoxItem) -> None:
        """Unfold every folded region that hides ``box``, then select it and ask the view to show it."""
        folded = [region for region in box.regions if region.collapsed]
        command = None
        if folded:
            command = RevealCommand(self, box, folded, self.capture_view(), self.selectedItems())
            self.push(command)
        self.clearSelection()
        box.setSelected(True)
        self.reveal_requested.emit(box)
        if command is not None:
            command.view_after = self.capture_view()

    def connection_choices(self, arrow: ArrowItem) -> list[tuple[str, object]]:
        """What picking from the list of connections bundled with ``arrow`` can do.

        Each entry is (text, action). A connection with one end hidden jumps to
        that end; one with both ends hidden has a submenu entry per end, given as
        (text, [(text, action), ...]).
        """
        choices: list = []
        for member in arrow.bundle():
            hidden = member.hidden_ends()
            if len(hidden) == 1:
                choices.append((member.describe(), lambda b=hidden[0]: self.reveal_box(b)))
            elif hidden:
                choices.append((
                    member.describe(),
                    [(f"Show {describe_box(b)}", lambda b=b: self.reveal_box(b)) for b in hidden],
                ))
        return choices

    def show_connections(self, arrow: ArrowItem, screen_pos) -> None:
        """Pop up every connection bundled with ``arrow``; picking one unfolds and selects its hidden service."""
        choices = self.connection_choices(arrow)
        if not choices:
            return
        menu = QMenu()
        count = len(choices)
        header = menu.addAction(
            "1 connection: pick it to show it" if count == 1
            else f"{count} connections: pick one to show its service"
        )
        header.setEnabled(False)
        menu.addSeparator()
        actions = {}
        for text, action in choices:
            if isinstance(action, list):
                submenu = menu.addMenu(text)
                for sub_text, sub_action in action:
                    actions[submenu.addAction(sub_text)] = sub_action
            else:
                actions[menu.addAction(text)] = action
        chosen = self.run_menu(menu, screen_pos)
        if chosen in actions:
            actions[chosen]()

    def run_menu(self, menu: QMenu, screen_pos):
        """Show ``menu`` at ``screen_pos`` and return the action picked, or None."""
        return menu.exec(screen_pos)

    def _apply_collapsed(self, regions: list[RegionItem], collapsed: bool) -> None:
        for region in regions:
            region._collapsed = collapsed
        self._refit_regions()

    def _refit_regions(self) -> None:
        """Show or hide boxes by which regions are folded, then fit every region."""
        changed = []
        for box in self._boxes:
            hidden = box.fold_target() is not None
            if box.isVisible() == hidden:
                box.setVisible(not hidden)
                changed.append(box)
        for region in self._regions:
            region.refit()
        # Arrows to a folded region are drawn as one per pair of ends, so any
        # change to what is folded can change another arrow's bundle.
        stale = {arrow for box in changed for arrow in box.arrows}
        if changed or any(region.collapsed for region in self._regions):
            stale.update(arrow for arrow in self._arrows if arrow.is_folded())
        for arrow in stale:
            arrow.update_path()

    @property
    def layout_direction(self) -> str:
        """Which way Layout runs; saved with the diagram."""
        return self._layout_direction

    def _set_layout_direction(self, direction: str) -> None:
        if direction != self._layout_direction:
            self._layout_direction = direction
            self.layout_direction_changed.emit(direction)

    def auto_layout(self, direction: str | None = None) -> None:
        """Arrange every box in columns following the arrows, left to right or
        (``direction`` "top-to-bottom") in rows from top to bottom.

        Pinned boxes, and every box in a pinned region, stay exactly where they
        are and the rest is arranged around them; with any pinned, the diagram is
        not re-centred. The arrows between the boxes of a pinned region, and their
        labels, stay as they are too.

        The boxes of each region are kept together in its frame, with no other
        box inside it; frames overlap only where one region is inside another.

        ``direction`` defaults to the one the diagram last used, and becomes the
        diagram's direction from now on.

        Arrows that would run over other boxes are routed through the gaps
        between them, and every label is moved to a place along its arrow where
        it covers no box and no other label. One undoable step. The diagram
        keeps its centre, so it stays in view.
        """
        boxes = self._boxes
        direction = direction or self._layout_direction
        direction_change = (self._layout_direction, direction)
        if not boxes:
            if direction_change[0] != direction_change[1]:
                self.push(LayoutCommand({}, {}, {}, self, direction_change))
            return
        index = {box: i for i, box in enumerate(boxes)}
        arrows = self._arrows
        old_positions = [box.pos() for box in boxes]
        old_routes = [list(arrow.waypoints) for arrow in arrows]
        old_bounds = QRectF()
        for box in boxes:
            old_bounds = old_bounds.united(box.scene_rect())
        label_sizes = [
            (arrow.label.boundingRect().width(), arrow.label.boundingRect().height())
            if arrow.text else (0.0, 0.0)
            for arrow in arrows
        ]
        pairs = [(index[a.source], index[a.target]) for a in arrows]
        kept = self.kept_arrows()
        pins = {i: (box.pos().x(), box.pos().y()) for i, box in enumerate(boxes) if self.is_held(box)}
        regions = [
            (
                [index[box] for box in region.members],
                *region_margins(self.nesting_height(region)),
                region.min_width(),
                *INNER_FRAME_MARGINS,
            )
            for region in self._regions
        ]

        # Try the layout in place, widening the gaps between columns while some
        # label still has no clear spot, then put everything back for the command.
        try:
            for spread in LABEL_SPREADS:
                result = layered_layout(
                    [(box.rect().width(), box.rect().height()) for box in boxes],
                    pairs, label_sizes, spread, direction, pins, regions,
                )
                new_bounds = QRectF()
                for box, (x, y) in zip(boxes, result.centers):
                    size = box.rect()
                    new_bounds = new_bounds.united(QRectF(
                        x - size.width() / 2, y - size.height() / 2, size.width(), size.height()
                    ))
                shift = QPointF() if pins else old_bounds.center() - new_bounds.center()
                for box, (x, y) in zip(boxes, result.centers):
                    box.setPos(QPointF(x, y) + shift)
                for arrow, route in zip(arrows, result.routes):
                    if arrow not in kept:
                        arrow.waypoints = [QPointF(x, y) + shift for x, y in route]
                    arrow.update_path()
                new_positions = [box.pos() for box in boxes]
                new_routes = [list(arrow.waypoints) for arrow in arrows]
                spots, unresolved = self._choose_label_spots(kept)
                if not unresolved:
                    break
        finally:
            for box, pos in zip(boxes, old_positions):
                box.setPos(pos)
            for arrow, route in zip(arrows, old_routes):
                arrow.set_waypoints(route)

        moves = {
            box: (old, new)
            for box, old, new in zip(boxes, old_positions, new_positions)
            if not _same_place(old, new)
        }
        routes = {}
        for arrow, old, new in zip(arrows, old_routes, new_routes):
            if len(new) != len(old) or not all(_same_place(a, b) for a, b in zip(old, new)):
                routes[arrow] = (old, new)
        labels = {
            arrow: (arrow.label_position, position)
            for arrow, position in spots.items()
            if abs(arrow.label_position - position) > 1e-4
        }
        if moves or routes or labels or direction_change[0] != direction_change[1]:
            self.push(LayoutCommand(moves, routes, labels, self, direction_change))

        notes = []
        if result.backward_arrows:
            back = "up" if direction == TOP_TO_BOTTOM else "to the left"
            if result.backward_arrows == 1:
                notes.append(f"1 arrow closes a loop, so it points back {back}.")
            else:
                notes.append(
                    f"{result.backward_arrows} arrows close loops, so they point back {back}."
                )
        if unresolved:
            notes.append(
                f"{unresolved} label{'s' if unresolved > 1 else ''} couldn't be kept clear "
                "of boxes and other labels."
            )
        if notes:
            self.notice.emit(" ".join(notes))
        elif not (moves or routes or labels):
            self.notice.emit("The diagram is already laid out.")

    def kept_arrows(self) -> set[ArrowItem]:
        """The arrows Layout leaves as they are: those between two boxes of a pinned region."""
        pinned = [set(region.members) for region in self._regions if region.pinned]
        return {
            arrow for arrow in self._arrows
            if any(arrow.source in members and arrow.target in members for members in pinned)
        }

    def _choose_label_spots(
        self, kept: set[ArrowItem] = frozenset()
    ) -> tuple[dict[ArrowItem, float], int]:
        """Where each labelled arrow's label goes, given where boxes and arrows are now.

        Returns the fraction along its arrow for each, and how many labels have
        no spot clear of every box and every other label. The labels of the
        arrows in ``kept`` stay where they are and count as boxes to keep clear of.
        """
        fractions = sorted(
            (i / LABEL_STEPS for i in range(LABEL_STEPS + 1)),
            key=lambda f: (abs(f - DEFAULT_LABEL_POSITION), f),
        )
        labelled = [arrow for arrow in self._arrows if arrow.text and arrow not in kept]
        candidates = [
            [(r.left(), r.top(), r.right(), r.bottom()) for r in arrow.label_rects(fractions)]
            for arrow in labelled
        ]
        rects = [box.scene_rect() for box in self._boxes]
        for arrow in kept:
            if arrow.text:
                rects += arrow.label_rects([arrow.label_position])
        chosen, unresolved = choose_label_spots(
            [(r.left(), r.top(), r.right(), r.bottom()) for r in rects], candidates
        )
        return (
            {arrow: fractions[k] for arrow, k in zip(labelled, chosen) if k is not None},
            unresolved,
        )

    def rename(self, item: BoxItem | ArrowItem, text: str) -> None:
        """Set a box's name or an arrow's label."""
        before = item.label.toPlainText()
        if text != before:
            self.push(RenameCommand(item, before, text))

    def reconnect_problem(self, arrow: ArrowItem, end: str, box: BoxItem) -> str | None:
        """Why ``arrow``'s ``end`` ("source" or "target") can't move to ``box``, or None."""
        source = box if end == "source" else arrow.source
        target = box if end == "target" else arrow.target
        if source is target:
            return "An arrow can't start and end at the same box."
        if any(
            other is not arrow and other.source is source and other.target is target
            for other in source.arrows
        ):
            return f"There is already an arrow from {source.name or 'that box'} to {target.name or 'that box'}."
        return None

    def reconnect_arrow(self, arrow: ArrowItem, end: str, box: BoxItem) -> bool:
        """Attach one end of an arrow to another box, keeping its label."""
        current = arrow.source if end == "source" else arrow.target
        if box is current or self.reconnect_problem(arrow, end, box) is not None:
            return False
        self.push(ReconnectArrowCommand(self, arrow, end, current, box))
        return True

    def reconnect_candidate(self, arrow: ArrowItem, end: str, point: QPointF) -> BoxItem | None:
        """The box a dragged arrow end would attach to if dropped at ``point``."""
        box = self.box_at(point)
        if box is None:
            return None
        current = arrow.source if end == "source" else arrow.target
        if box is not current and self.reconnect_problem(arrow, end, box) is not None:
            return None
        return box

    def arrow_end_dropped(self, arrow: ArrowItem, end: str, point: QPointF) -> None:
        box = self.box_at(point)
        if box is None:
            return
        problem = self.reconnect_problem(arrow, end, box)
        current = arrow.source if end == "source" else arrow.target
        if box is not current and problem is not None:
            self.notice.emit(problem)
            return
        self.reconnect_arrow(arrow, end, box)

    def move_label(self, arrow: ArrowItem, position: float) -> None:
        """Slide an arrow's label to ``position`` (0 at the start, 1 at the tip)."""
        before = arrow.label_position
        arrow.set_label_position(position)
        if arrow.label_position != before:
            self.push(MoveLabelCommand(arrow, before, arrow.label_position))

    def label_moved(self, arrow: ArrowItem, before: float, after: float) -> None:
        """Record a label the user finished dragging; it is already in place."""
        self.push(MoveLabelCommand(arrow, before, after))

    def label_edited(self, owner, before: str, after: str) -> None:
        """Record text the user finished typing; it is already shown."""
        self.push(RenameCommand(owner, before, after))

    # Not undoable: replaces everything and forgets the history.

    def clear_diagram(self) -> None:
        self._cancel_pending_connection()
        self.set_mode(Mode.SELECT)
        self.commit_editing()
        for arrow in list(self._arrows):
            self._detach_arrow(arrow)
        for region in list(self._regions):
            self._detach_region(region)
        for box in list(self._boxes):
            self._detach_box(box)
        self.undo_stack.clear()
        self._known_box_ids.clear()
        self._next_box_number = 1
        self._set_layout_direction(LEFT_TO_RIGHT)

    # Primitive changes, used by the commands.

    def _new_box_id(self) -> str:
        while True:
            box_id = f"box-{self._next_box_number}"
            self._next_box_number += 1
            if box_id not in self._known_box_ids:
                return box_id

    def _insert_box(self, box: BoxItem, index: int | None = None) -> None:
        self._boxes.insert(len(self._boxes) if index is None else index, box)
        self._known_box_ids.add(box.box_id)
        self.addItem(box)

    def _insert_region(self, region: RegionItem, index: int | None = None) -> None:
        self._regions.insert(len(self._regions) if index is None else index, region)
        for box in region.members:
            box.regions.append(region)
        self.addItem(region)
        self._refit_regions()

    def _detach_region(self, region: RegionItem) -> None:
        for box in region.members:
            box.regions.remove(region)
        self._regions.remove(region)
        self.removeItem(region)
        self._refit_regions()

    def _set_region_members(self, region: RegionItem, members: list[BoxItem]) -> None:
        for box in region.members:
            if box not in members:
                box.regions.remove(region)
        for box in members:
            if box not in region.members:
                box.regions.append(region)
        region.members = list(members)
        self._refit_regions()

    def _detach_box(self, box: BoxItem) -> None:
        assert not box.arrows, "detach a box's arrows before the box"
        assert not box.regions, "detach a box's regions before the box"
        self._boxes.remove(box)
        self.removeItem(box)

    def _insert_arrow(self, arrow: ArrowItem, index: int | None = None) -> None:
        self._arrows.insert(len(self._arrows) if index is None else index, arrow)
        arrow.source.arrows.append(arrow)
        arrow.target.arrows.append(arrow)
        self.addItem(arrow)
        self.addItem(arrow.label)
        arrow.update_path()
        for other in arrow.related():
            other.update_path()

    def _reattach_arrow(self, arrow: ArrowItem, end: str, box: BoxItem) -> None:
        before = arrow.related()
        current = arrow.source if end == "source" else arrow.target
        current.arrows.remove(arrow)
        if end == "source":
            arrow.source = box
        else:
            arrow.target = box
        box.arrows.append(arrow)
        for item in (arrow, *before, *arrow.related()):
            item.update_path()

    def _detach_arrow(self, arrow: ArrowItem) -> None:
        arrow.source.arrows.remove(arrow)
        arrow.target.arrows.remove(arrow)
        self._arrows.remove(arrow)
        self.removeItem(arrow.label)
        self.removeItem(arrow)
        for other in arrow.related():
            other.update_path()

    def box_at(self, pos: QPointF) -> BoxItem | None:
        return self._owner_at(pos, BoxItem)

    def arrow_at(self, pos: QPointF) -> ArrowItem | None:
        return self._owner_at(pos, ArrowItem)

    def _owner_at(self, pos: QPointF, kind: type):
        for item in self.items(pos):
            owner = item.owner if isinstance(item, EditableLabel) else item
            if isinstance(owner, kind):
                return owner
        return None

    def is_editing_text(self) -> bool:
        focus = self.focusItem()
        return isinstance(focus, EditableLabel) and focus.is_editing()

    # Drawing connections

    def _start_pending_connection(self, source: BoxItem, pos: QPointF) -> None:
        self._pending_source = source
        line = QGraphicsLineItem(QLineF(source.scenePos(), pos))
        pen = QPen(SELECTION_COLOR, 1.5, Qt.DashLine)
        line.setPen(pen)
        line.setZValue(1000)
        self.addItem(line)
        self._pending_line = line

    def _cancel_pending_connection(self) -> None:
        if self._pending_line is not None:
            self.removeItem(self._pending_line)
        self._pending_line = None
        self._pending_source = None

    # Events

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and (
            self._mode == Mode.CONNECT or event.modifiers() & Qt.ShiftModifier
        ):
            source = self.box_at(event.scenePos())
            if source is not None:
                self._start_pending_connection(source, event.scenePos())
                event.accept()
                return
        if event.button() == Qt.LeftButton:
            self._press_positions = {box: box.pos() for box in self._boxes}
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._pending_line is not None and self._pending_source is not None:
            self._pending_line.setLine(
                QLineF(self._pending_source.scenePos(), event.scenePos())
            )
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._pending_source is not None and event.button() == Qt.LeftButton:
            source = self._pending_source
            self._cancel_pending_connection()
            target = self.box_at(event.scenePos())
            if target is not None:
                self.add_arrow(source, target)
            event.accept()
            return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton and self._press_positions is not None:
            self._record_drag(self._press_positions)
            self._press_positions = None

    def _record_drag(self, before: dict[BoxItem, QPointF]) -> None:
        """Push one move for every box a mouse drag moved. They are already in place."""
        moves = {
            box: (old, box.pos())
            for box, old in before.items()
            if box.scene() is self and box.pos() != old
        }
        if moves:
            self.push(MoveCommand(moves))

    def contextMenuEvent(self, event) -> None:
        box = self.box_at(event.scenePos())
        region = self.region_at(event.scenePos()) if box is None else None
        if box is None and region is None:
            super().contextMenuEvent(event)
            return
        item = box or region
        if not item.isSelected():
            self.clearSelection()
            item.setSelected(True)
        menu = QMenu()
        if box is not None:
            actions = {
                menu.addAction(self.pin_verb()): self.toggle_pin_selected,
                menu.addAction("Group into Region"): self.group_selected,
            }
            if self.can_remove_from_regions():
                actions[menu.addAction("Remove from Region")] = self.remove_selected_from_regions
            for member_of in box.regions:
                label = member_of.name or "untitled region"
                actions[menu.addAction(f"Fold “{label}”")] = (
                    lambda r=member_of: self.set_collapsed([r], True)
                )
        else:
            actions = {
                menu.addAction(self.pin_verb()): self.toggle_pin_selected,
                menu.addAction(self.fold_verb()): self.toggle_fold_selected,
                menu.addAction("Rename Region"): region.start_editing,
                menu.addAction("Delete Region"): self.delete_selected,
            }
        chosen = menu.exec(event.screenPos())
        if chosen in actions:
            actions[chosen]()
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if (
            event.button() == Qt.LeftButton
            and self._mode == Mode.SELECT
            and self.box_at(event.scenePos()) is None
            and self.arrow_at(event.scenePos()) is None
            and self.region_at(event.scenePos()) is None
        ):
            self.add_box(event.scenePos(), edit=True)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        if self.is_editing_text():
            super().keyPressEvent(event)
            return
        key = event.key()
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
            event.accept()
        elif key == Qt.Key_Escape:
            grabber = self.mouseGrabberItem()
            if isinstance(grabber, ArrowItem) and grabber.is_reconnecting():
                grabber.cancel_reconnect()
            elif self._pending_source is not None:
                self._cancel_pending_connection()
            else:
                self.set_mode(Mode.SELECT)
            event.accept()
        elif key == Qt.Key_C and not event.modifiers():
            self.set_mode(Mode.SELECT if self._mode == Mode.CONNECT else Mode.CONNECT)
            event.accept()
        else:
            super().keyPressEvent(event)
