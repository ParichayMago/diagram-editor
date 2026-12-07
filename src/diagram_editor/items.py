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
# How far each arrow of a two-way pair sits from the line between the boxes.
ARROW_PAIR_OFFSET = 12.0
ARROW_PAIR_LABEL_GAP = 3.0
# Above boxes (z 0) and arrows (z -1).
ARROW_LABEL_Z = 1.0
DEFAULT_LABEL_POSITION = 0.5
ARROW_LABEL_FILL = QColor("#f7f8fa")
ARROW_LABEL_BORDER = QColor("#e2e8f0")
ARROW_LABEL_TEXT = QColor("#2d3748")


class EditableLabel(QGraphicsTextItem):
    """Text owned by a box or arrow that is edited in place.

    When an edit finishes with different text, the scene is told through
    ``label_edited(owner, before, after)`` so it can record the change for undo.
    While editing, Ctrl+Z undoes typing within the label.
    """

    def __init__(self, owner: QGraphicsItem, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self._owner = owner
        self._text_before = ""
        # Tracked separately from the interaction flags because turning those
        # off drops focus, which re-enters finish_editing through focusOutEvent.
        self._editing = False
        self._stop_editing_state()

    @property
    def owner(self) -> QGraphicsItem:
        """The box or arrow this text belongs to."""
        return self._owner

    def is_editing(self) -> bool:
        return self._editing

    def start_editing(self) -> None:
        if self._editing:
            self.setFocus(Qt.OtherFocusReason)
            return
        self._editing = True
        self._text_before = self.toPlainText()
        self.document().clearUndoRedoStacks()
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.setAcceptedMouseButtons(Qt.AllButtons)
        self.setFocus(Qt.OtherFocusReason)
        cursor = self.textCursor()
        cursor.select(QTextCursor.Document)
        self.setTextCursor(cursor)
        self._owner.update()

    def finish_editing(self) -> None:
        if not self._editing:
            return
        self._editing = False
        self._stop_editing_state()
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        self.clearFocus()
        self.document().clearUndoRedoStacks()
        self._owner.update()
        after = self.toPlainText()
        scene = self.scene()
        if after != self._text_before and hasattr(scene, "label_edited"):
            scene.label_edited(self._owner, self._text_before, after)

    def _stop_editing_state(self) -> None:
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        # Let clicks and drags fall through to the owner while not editing.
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


class ArrowLabel(EditableLabel):
    """What travels over an arrow, drawn on a backing so the line doesn't cross the text.

    It is a separate top-level item rather than a child of the arrow so it can
    be drawn above boxes: an arrow passing behind a box must not hide its label.
    Dragging the label slides it along its arrow.
    """

    def __init__(self, arrow: ArrowItem) -> None:
        self._drag: tuple[float, float] | None = None
        super().__init__(arrow)
        self.setZValue(ARROW_LABEL_Z)

    @property
    def arrow(self) -> ArrowItem:
        return self._owner

    def _stop_editing_state(self) -> None:
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setCursor(Qt.OpenHandCursor)

    def start_editing(self) -> None:
        super().start_editing()
        self.setCursor(Qt.IBeamCursor)

    def finish_editing(self) -> None:
        was_editing = self.is_editing()
        super().finish_editing()
        if was_editing:
            self.arrow._place_label()

    def mousePressEvent(self, event) -> None:
        if self.is_editing():
            super().mousePressEvent(event)
            return
        if event.button() != Qt.LeftButton:
            event.ignore()
            return
        arrow = self.arrow
        if not arrow.isSelected():
            if self.scene() is not None and not event.modifiers() & Qt.ControlModifier:
                self.scene().clearSelection()
            arrow.setSelected(True)
        self._drag = (arrow.label_position, arrow.position_along(event.scenePos()))
        self.setCursor(Qt.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self.is_editing() or self._drag is None:
            super().mouseMoveEvent(event)
            return
        start, grabbed_at = self._drag
        self.arrow.set_label_position(
            start + self.arrow.position_along(event.scenePos()) - grabbed_at
        )
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self.is_editing() or self._drag is None:
            super().mouseReleaseEvent(event)
            return
        start, _ = self._drag
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)
        arrow = self.arrow
        scene = self.scene()
        if arrow.label_position != start and hasattr(scene, "label_moved"):
            scene.label_moved(arrow, start, arrow.label_position)
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if self.is_editing():
            super().mouseDoubleClickEvent(event)
            return
        if event.button() == Qt.LeftButton:
            self.arrow.start_editing()
            event.accept()

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if self.toPlainText() or self.is_editing():
            painter.setPen(QPen(ARROW_LABEL_BORDER, 1))
            painter.setBrush(QBrush(ARROW_LABEL_FILL))
            painter.drawRoundedRect(self.boundingRect().adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        super().paint(painter, option, widget)


class BoxItem(QGraphicsItem):
    """A named box. Its position is the centre of the box."""

    def __init__(self, name: str = "", box_id: str = "") -> None:
        super().__init__()
        self.box_id = box_id
        self.setFlags(
            QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.arrows: list[ArrowItem] = []
        self._rect = QRectF(
            -BOX_MIN_WIDTH / 2, -BOX_MIN_HEIGHT / 2, BOX_MIN_WIDTH, BOX_MIN_HEIGHT
        )
        self.label = EditableLabel(self, self)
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


def clamp_label_position(position: float) -> float:
    return min(1.0, max(0.0, float(position)))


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


def exit_point(rect: QRectF, origin: QPointF, direction: QPointF) -> QPointF:
    """Where the ray from ``origin`` (inside ``rect``) along ``direction`` leaves it."""
    dx, dy = direction.x(), direction.y()
    if dx > 0:
        t_x = (rect.right() - origin.x()) / dx
    elif dx < 0:
        t_x = (rect.left() - origin.x()) / dx
    else:
        t_x = math.inf
    if dy > 0:
        t_y = (rect.bottom() - origin.y()) / dy
    elif dy < 0:
        t_y = (rect.top() - origin.y()) / dy
    else:
        t_y = math.inf
    t = min(t_x, t_y)
    if math.isinf(t):
        return QPointF(origin)
    return origin + direction * t


class ArrowItem(QGraphicsPathItem):
    """A directed connection from one box to another that follows both boxes."""

    def __init__(
        self,
        source: BoxItem,
        target: BoxItem,
        label: str = "",
        label_position: float = DEFAULT_LABEL_POSITION,
    ) -> None:
        super().__init__()
        self.source = source
        self.target = target
        # How far along the arrow the label sits, from 0 at the start to 1 at the tip.
        self.label_position = clamp_label_position(label_position)
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setZValue(-1)
        self.label = ArrowLabel(self)
        self.label.setPlainText(label)
        self._apply_style()
        self.update_path()
        self.label.document().contentsChanged.connect(self._place_label)

    @property
    def text(self) -> str:
        return self.label.toPlainText()

    @text.setter
    def text(self, value: str) -> None:
        self.label.setPlainText(value)

    def start_editing(self) -> None:
        if self._layout() is None:
            return
        self.label.setVisible(True)
        self.label.start_editing()

    def set_label_position(self, position: float) -> None:
        self.label_position = clamp_label_position(position)
        self._place_label()

    def position_along(self, point: QPointF) -> float:
        """The fraction along the arrow nearest to ``point``."""
        points = self.endpoints()
        if points is None:
            return self.label_position
        start, end = points
        d = end - start
        length_sq = d.x() ** 2 + d.y() ** 2
        if length_sq == 0:
            return self.label_position
        p = point - start
        return (p.x() * d.x() + p.y() * d.y()) / length_sq

    def reverse(self) -> ArrowItem | None:
        """The arrow between the same two boxes going the other way, if there is one."""
        for arrow in self.source.arrows:
            if arrow.source is self.target and arrow.target is self.source:
                return arrow
        return None

    def _layout(self) -> tuple[QPointF, QPointF, QPointF, float] | None:
        """Start, tip, unit normal and sideways offset, or None if the boxes overlap.

        An arrow that has a partner going the other way is shifted to one side
        along its normal. The partner's normal points the opposite way, so the
        two end up side by side instead of on top of each other.
        """
        source_rect = self.source.scene_rect()
        target_rect = self.target.scene_rect()
        if source_rect.intersects(target_rect):
            return None
        line = QLineF(source_rect.center(), target_rect.center())
        length = line.length()
        if length == 0:
            return None
        unit = QPointF(line.dx() / length, line.dy() / length)
        normal = QPointF(-unit.y(), unit.x())
        offset = 0.0
        if self.reverse() is not None:
            # Keep the shifted line starting inside both boxes.
            limit = min(
                source_rect.width(), source_rect.height(),
                target_rect.width(), target_rect.height(),
            ) / 2 - 2
            offset = max(0.0, min(ARROW_PAIR_OFFSET, limit))
        shift = normal * offset
        start = exit_point(source_rect, source_rect.center() + shift, unit)
        end = exit_point(target_rect, target_rect.center() + shift, -unit)
        return start, end, normal, offset

    def endpoints(self) -> tuple[QPointF, QPointF] | None:
        """Start and tip of the arrow in scene coordinates, or None if the boxes overlap."""
        layout = self._layout()
        if layout is None:
            return None
        return layout[0], layout[1]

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
        self._place_label()

    def _place_label(self) -> None:
        layout = self._layout()
        if layout is None:
            self.label.finish_editing()
            self.label.setVisible(False)
            return
        start, end, normal, offset = layout
        mid = start + (end - start) * self.label_position
        text_rect = self.label.boundingRect()
        if offset:
            # Move the label out to this arrow's side of the pair, far enough
            # that it can't cover the partner's line or label.
            between = mid - normal * offset
            half_extent = (
                text_rect.width() * abs(normal.x()) + text_rect.height() * abs(normal.y())
            ) / 2
            mid = between + normal * max(offset, half_extent + ARROW_PAIR_LABEL_GAP)
        self.label.setPos(mid.x() - text_rect.width() / 2, mid.y() - text_rect.height() / 2)
        # An empty label is invisible, so it doesn't catch clicks meant for
        # the boxes it now sits above.
        self.label.setVisible(bool(self.text) or self.label.is_editing())

    def _apply_style(self) -> None:
        color = SELECTION_COLOR if self.isSelected() else ARROW_COLOR
        width = 2.5 if self.isSelected() else 1.5
        self.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        self.setBrush(QBrush(color))
        self.label.setDefaultTextColor(
            SELECTION_COLOR if self.isSelected() else ARROW_LABEL_TEXT
        )

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(ARROW_CLICK_WIDTH)
        return stroker.createStroke(self.path()) + self.path()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.start_editing()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedHasChanged:
            self._apply_style()
        return super().itemChange(change, value)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(self.pen())
        painter.setBrush(self.brush())
        painter.drawPath(self.path())
