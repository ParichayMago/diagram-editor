from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QLineF, QPointF, Qt, Signal
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QGraphicsLineItem, QGraphicsScene

from diagram_editor.items import SELECTION_COLOR, ArrowItem, BoxItem, EditableLabel

SCENE_EXTENT = 20000.0


class Mode(Enum):
    SELECT = "select"
    CONNECT = "connect"


class DiagramScene(QGraphicsScene):
    """Holds the boxes and arrows and handles drawing new connections.

    Dragging from one box to another draws an arrow when the scene is in
    connect mode, or in select mode while Shift is held.
    """

    mode_changed = Signal(Mode)
    # Emitted whenever something that gets saved changes: boxes or arrows
    # added or removed, a box moved, or a name or label edited.
    contents_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSceneRect(
            -SCENE_EXTENT / 2, -SCENE_EXTENT / 2, SCENE_EXTENT, SCENE_EXTENT
        )
        self._mode = Mode.SELECT
        self._pending_source: BoxItem | None = None
        self._pending_line: QGraphicsLineItem | None = None
        # Kept in creation order so saved files list items in a stable order.
        self._boxes: list[BoxItem] = []
        self._arrows: list[ArrowItem] = []
        self._next_box_number = 1

    # Model operations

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

    def mark_changed(self) -> None:
        self.contents_changed.emit()

    def clear_diagram(self) -> None:
        self._cancel_pending_connection()
        self.set_mode(Mode.SELECT)
        for box in list(self._boxes):
            self.remove_box(box)
        self._next_box_number = 1

    def _new_box_id(self) -> str:
        used = {box.box_id for box in self._boxes}
        while True:
            box_id = f"box-{self._next_box_number}"
            self._next_box_number += 1
            if box_id not in used:
                return box_id

    def add_box(
        self,
        pos: QPointF,
        name: str = "",
        edit: bool = False,
        box_id: str | None = None,
        select: bool = True,
    ) -> BoxItem:
        box = BoxItem(name, box_id or self._new_box_id())
        box.setPos(pos)
        self.addItem(box)
        self._boxes.append(box)
        if select:
            self.clearSelection()
            box.setSelected(True)
        if edit:
            box.start_editing()
        self.mark_changed()
        return box

    def add_arrow(
        self, source: BoxItem, target: BoxItem, label: str = ""
    ) -> ArrowItem | None:
        """Connect two boxes. Returns None for a self-connection or a duplicate."""
        if source is target:
            return None
        if any(arrow.target is target for arrow in source.arrows if arrow.source is source):
            return None
        arrow = ArrowItem(source, target, label)
        source.arrows.append(arrow)
        target.arrows.append(arrow)
        self.addItem(arrow)
        self._arrows.append(arrow)
        partner = arrow.reverse()
        if partner is not None:
            partner.update_path()
        self.mark_changed()
        return arrow

    def remove_arrow(self, arrow: ArrowItem) -> None:
        for box in (arrow.source, arrow.target):
            if arrow in box.arrows:
                box.arrows.remove(arrow)
        if arrow in self._arrows:
            self._arrows.remove(arrow)
        if arrow.scene() is self:
            self.removeItem(arrow)
        partner = arrow.reverse()
        if partner is not None:
            partner.update_path()
        self.mark_changed()

    def remove_box(self, box: BoxItem) -> None:
        for arrow in list(box.arrows):
            self.remove_arrow(arrow)
        if box in self._boxes:
            self._boxes.remove(box)
        if box.scene() is self:
            self.removeItem(box)
        self.mark_changed()

    def delete_selected(self) -> None:
        selected = self.selectedItems()
        for item in selected:
            if isinstance(item, ArrowItem):
                self.remove_arrow(item)
        for item in selected:
            if isinstance(item, BoxItem):
                self.remove_box(item)

    def box_at(self, pos: QPointF) -> BoxItem | None:
        return self._owner_at(pos, BoxItem)

    def arrow_at(self, pos: QPointF) -> ArrowItem | None:
        return self._owner_at(pos, ArrowItem)

    def _owner_at(self, pos: QPointF, kind: type):
        for item in self.items(pos):
            if isinstance(item, kind):
                return item
            parent = item.parentItem()
            if isinstance(parent, kind):
                return parent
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

    def mouseDoubleClickEvent(self, event) -> None:
        if (
            event.button() == Qt.LeftButton
            and self._mode == Mode.SELECT
            and self.box_at(event.scenePos()) is None
            and self.arrow_at(event.scenePos()) is None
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
            if self._pending_source is not None:
                self._cancel_pending_connection()
            else:
                self.set_mode(Mode.SELECT)
            event.accept()
        elif key == Qt.Key_C and not event.modifiers():
            self.set_mode(Mode.SELECT if self._mode == Mode.CONNECT else Mode.CONNECT)
            event.accept()
        else:
            super().keyPressEvent(event)
