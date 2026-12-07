from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPolygonF,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsTextItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

BOX_MIN_WIDTH = 120.0
BOX_MIN_HEIGHT = 50.0
BOX_PADDING_X = 16.0
BOX_PADDING_Y = 10.0
BOX_CORNER_RADIUS = 6.0

BOX_FILL = QColor("#ffffff")
BOX_BORDER = QColor("#4a5568")
SELECTION_COLOR = QColor("#2b6cb0")
ARROW_COLOR = QColor("#4a5568")
PLACEHOLDER_COLOR = QColor("#a0aec0")

ARROW_HEAD_LENGTH = 12.0
ARROW_HEAD_WIDTH = 9.0
ARROW_CLICK_WIDTH = 10.0


class BoxLabel(QGraphicsTextItem):
    """The editable name shown inside a box."""

    def __init__(self, box: BoxItem) -> None:
        super().__init__(box)
        self._box = box
        self._stop_editing_state()

    def is_editing(self) -> bool:
        return bool(self.textInteractionFlags() & Qt.TextEditorInteraction)

    def start_editing(self) -> None:
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.setAcceptedMouseButtons(Qt.AllButtons)
        self.setFocus(Qt.OtherFocusReason)
        cursor = self.textCursor()
        cursor.select(QTextCursor.Document)
        self.setTextCursor(cursor)
        self._box.update()

    def finish_editing(self) -> None:
        if not self.is_editing():
            return
        self._stop_editing_state()
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        self.clearFocus()
        self._box.update()

    def _stop_editing_state(self) -> None:
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        # Let clicks and drags fall through to the box while not editing.
        self.setAcceptedMouseButtons(Qt.NoButton)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.finish_editing()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
            self.finish_editing()
            event.accept()
            return
        super().keyPressEvent(event)


class BoxItem(QGraphicsItem):
    """A named box. Its position is the centre of the box."""

    def __init__(self, name: str = "") -> None:
        super().__init__()
        self.setFlags(
            QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.arrows: list[ArrowItem] = []
        self._rect = QRectF(
            -BOX_MIN_WIDTH / 2, -BOX_MIN_HEIGHT / 2, BOX_MIN_WIDTH, BOX_MIN_HEIGHT
        )
        self.label = BoxLabel(self)
        self.label.setPlainText(name)
        self.label.document().contentsChanged.connect(self._relayout)
        self._relayout()

    @property
    def name(self) -> str:
        return self.label.toPlainText()

    @name.setter
    def name(self, value: str) -> None:
        self.label.setPlainText(value)

    def rect(self) -> QRectF:
        return QRectF(self._rect)

    def scene_rect(self) -> QRectF:
        return self.mapRectToScene(self._rect)

    def start_editing(self) -> None:
        self.label.start_editing()

    def _relayout(self) -> None:
        text_rect = self.label.boundingRect()
        width = max(BOX_MIN_WIDTH, text_rect.width() + 2 * BOX_PADDING_X)
        height = max(BOX_MIN_HEIGHT, text_rect.height() + 2 * BOX_PADDING_Y)
        new_rect = QRectF(-width / 2, -height / 2, width, height)
        if new_rect != self._rect:
            self.prepareGeometryChange()
            self._rect = new_rect
        self.label.setPos(-text_rect.width() / 2, -text_rect.height() / 2)
        for arrow in self.arrows:
            arrow.update_path()

    def boundingRect(self) -> QRectF:
        return self._rect.adjusted(-2, -2, 2, 2)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(self._rect, BOX_CORNER_RADIUS, BOX_CORNER_RADIUS)
        return path

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.setRenderHint(QPainter.Antialiasing)
        if self.isSelected():
            pen = QPen(SELECTION_COLOR, 2.5)
        else:
            pen = QPen(BOX_BORDER, 1.5)
        painter.setPen(pen)
        painter.setBrush(QBrush(BOX_FILL))
        painter.drawRoundedRect(self._rect, BOX_CORNER_RADIUS, BOX_CORNER_RADIUS)
        if not self.name and not self.label.is_editing():
            painter.setPen(PLACEHOLDER_COLOR)
            painter.drawText(self._rect, Qt.AlignCenter, "Untitled")

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.start_editing()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            for arrow in self.arrows:
                arrow.update_path()
        return super().itemChange(change, value)


def boundary_point(rect: QRectF, toward: QPointF) -> QPointF:
    """Where the ray from the centre of ``rect`` toward ``toward`` leaves it."""
    center = rect.center()
    dx = toward.x() - center.x()
    dy = toward.y() - center.y()
    if dx == 0 and dy == 0:
        return center
    half_w = rect.width() / 2
    half_h = rect.height() / 2
    scale_x = half_w / abs(dx) if dx else math.inf
    scale_y = half_h / abs(dy) if dy else math.inf
    scale = min(scale_x, scale_y)
    return QPointF(center.x() + dx * scale, center.y() + dy * scale)


class ArrowItem(QGraphicsPathItem):
    """A directed connection from one box to another that follows both boxes."""

    def __init__(self, source: BoxItem, target: BoxItem) -> None:
        super().__init__()
        self.source = source
        self.target = target
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setZValue(-1)
        self._apply_style()
        self.update_path()

    def endpoints(self) -> tuple[QPointF, QPointF] | None:
        """Start and tip of the arrow in scene coordinates, or None if the boxes overlap."""
        source_rect = self.source.scene_rect()
        target_rect = self.target.scene_rect()
        if source_rect.intersects(target_rect):
            return None
        start = boundary_point(source_rect, target_rect.center())
        end = boundary_point(target_rect, source_rect.center())
        return start, end

    def update_path(self) -> None:
        path = QPainterPath()
        points = self.endpoints()
        if points is not None:
            start, end = points
            line = QLineF(start, end)
            length = line.length()
            if length > 0:
                unit = QPointF(line.dx() / length, line.dy() / length)
                normal = QPointF(-unit.y(), unit.x())
                head_length = min(ARROW_HEAD_LENGTH, length)
                base = end - unit * head_length
                path.moveTo(start)
                path.lineTo(base)
                path.addPolygon(
                    QPolygonF(
                        [
                            end,
                            base + normal * (ARROW_HEAD_WIDTH / 2),
                            base - normal * (ARROW_HEAD_WIDTH / 2),
                            end,
                        ]
                    )
                )
        self.setPath(path)

    def _apply_style(self) -> None:
        color = SELECTION_COLOR if self.isSelected() else ARROW_COLOR
        width = 2.5 if self.isSelected() else 1.5
        self.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        self.setBrush(QBrush(color))

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(ARROW_CLICK_WIDTH)
        return stroker.createStroke(self.path()) + self.path()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedHasChanged:
            self._apply_style()
        return super().itemChange(change, value)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(self.pen())
        painter.setBrush(self.brush())
        painter.drawPath(self.path())
