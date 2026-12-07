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
# A pinned box: Layout leaves it where it is.
PINNED_FILL = QColor("#fff7dc")
PINNED_BORDER = QColor("#b7791f")
PIN_HEAD_RADIUS = 4.5

# A region: a frame around some boxes, with a name on a bar along its top.
REGION_PADDING = 22.0
# A frame is this much larger for each level of regions inside it.
REGION_NESTING_STEP = 16.0
REGION_TITLE_HEIGHT = 28.0
# How wide the border is where the frame can be grabbed.
REGION_BORDER_GRAB = 10.0
REGION_CORNER_RADIUS = 10.0
REGION_FILL = QColor(43, 108, 176, 20)
REGION_TITLE_FILL = QColor(43, 108, 176, 48)
REGION_BORDER = QColor("#5b7fa8")
REGION_TITLE_TEXT = QColor("#2c4a6e")
# A pinned region: Layout leaves the frame and its boxes where they are.
PINNED_REGION_FILL = QColor(183, 121, 31, 24)
PINNED_REGION_TITLE_FILL = QColor(183, 121, 31, 64)
SELECTION_COLOR = QColor("#2b6cb0")
ARROW_COLOR = QColor("#4a5568")
PLACEHOLDER_COLOR = QColor("#a0aec0")

ARROW_HEAD_LENGTH = 12.0
ARROW_HEAD_WIDTH = 9.0
ARROW_CLICK_WIDTH = 10.0
# How far each arrow of a two-way pair sits from the line between the boxes.
ARROW_PAIR_OFFSET = 12.0
ARROW_PAIR_LABEL_GAP = 3.0
# How close to an arrow's end a press must be to drag that end.
ARROW_END_GRAB_RADIUS = 14.0
ARROW_END_HANDLE_RADIUS = 4.0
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


def paint_pin(painter: QPainter, head: QPointF) -> None:
    """A drawing pin: a round head at ``head`` with a needle below it."""
    painter.setPen(QPen(PINNED_BORDER, 1.5, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(head + QPointF(-1.5, 3.0), head + QPointF(-5.5, 8.5))
    painter.setBrush(QBrush(PINNED_BORDER))
    painter.drawEllipse(head, PIN_HEAD_RADIUS, PIN_HEAD_RADIUS)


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
        # The regions this box belongs to; they keep their frames around it.
        self.regions: list[RegionItem] = []
        self._drop_highlight = False
        self._pinned = False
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

    @property
    def pinned(self) -> bool:
        """Whether Layout leaves this box where it is."""
        return self._pinned

    @pinned.setter
    def pinned(self, value: bool) -> None:
        if value != self._pinned:
            self._pinned = value
            self.update()

    def rect(self) -> QRectF:
        return QRectF(self._rect)

    def scene_rect(self) -> QRectF:
        return self.mapRectToScene(self._rect)

    def start_editing(self) -> None:
        self.label.start_editing()

    def set_drop_highlight(self, on: bool) -> None:
        """Mark this box as where a dragged arrow end would attach."""
        if on != self._drop_highlight:
            self._drop_highlight = on
            self.update()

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
        for region in self.regions:
            region.refit()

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
        if self._drop_highlight:
            pen = QPen(SELECTION_COLOR, 3, Qt.DashLine)
        elif self.isSelected():
            pen = QPen(SELECTION_COLOR, 2.5)
        elif self._pinned:
            pen = QPen(PINNED_BORDER, 1.5)
        else:
            pen = QPen(BOX_BORDER, 1.5)
        painter.setPen(pen)
        painter.setBrush(QBrush(PINNED_FILL if self._pinned else BOX_FILL))
        painter.drawRoundedRect(self._rect, BOX_CORNER_RADIUS, BOX_CORNER_RADIUS)
        if self._pinned:
            self._paint_pin(painter)
        if not self.name and not self.label.is_editing():
            painter.setPen(PLACEHOLDER_COLOR)
            painter.drawText(self._rect, Qt.AlignCenter, "Untitled")

    def _paint_pin(self, painter: QPainter) -> None:
        paint_pin(painter, QPointF(self._rect.right() - 12.0, self._rect.top() + 11.0))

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
            for region in self.regions:
                region.refit()
        return super().itemChange(change, value)


def region_margins(levels: int) -> tuple[float, float]:
    """How far a region's frame stands off its boxes at the sides and bottom, and
    above them (room for its title bar and, in each level of regions inside it,
    another), given how many levels of regions lie inside it."""
    pad = REGION_PADDING + REGION_NESTING_STEP * levels
    return pad, pad + REGION_TITLE_HEIGHT + levels * (REGION_TITLE_HEIGHT - REGION_NESTING_STEP + 4)


def around_inner_frame(frame: QRectF) -> QRectF:
    """The least a frame holding the frame ``frame`` of a region inside it must cover."""
    return frame.adjusted(
        -REGION_NESTING_STEP, -(REGION_TITLE_HEIGHT + 4), REGION_NESTING_STEP, REGION_NESTING_STEP
    )


# Space left beside a region's name inside its frame.
REGION_TITLE_ROOM = 24.0


class RegionItem(QGraphicsItem):
    """A named frame drawn around a group of boxes, such as a team or a network zone.

    The frame always fits its boxes, so it follows them when they move or grow.
    Dragging the frame by its border or title bar moves all its boxes; the
    inside is left clickable for what lies in it. A region that holds all the
    boxes of another, and more, is drawn larger so the frames don't merge.
    """

    def __init__(self, boxes: list[BoxItem], name: str = "") -> None:
        super().__init__()
        self.members: list[BoxItem] = list(boxes)
        self._pinned = False
        self._rect = QRectF()
        self._drag: tuple[QPointF, dict, dict] | None = None
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setZValue(-2)
        self.label = EditableLabel(self, self)
        font = self.label.font()
        font.setBold(True)
        self.label.setFont(font)
        self.label.setDefaultTextColor(REGION_TITLE_TEXT)
        self.label.setPlainText(name)
        self.label.document().contentsChanged.connect(self.refit)
        self.refit()

    @property
    def name(self) -> str:
        return self.label.toPlainText()

    @name.setter
    def name(self, value: str) -> None:
        self.label.setPlainText(value)

    @property
    def pinned(self) -> bool:
        """Whether Layout leaves the frame and every box in it where they are."""
        return self._pinned

    @pinned.setter
    def pinned(self, value: bool) -> None:
        if value != self._pinned:
            self._pinned = value
            self.update()

    def min_width(self) -> float:
        """The least width the frame has, so that its name fits."""
        return self.label.boundingRect().width() + REGION_TITLE_ROOM

    def frame(self) -> QRectF:
        """The frame, in scene coordinates."""
        return QRectF(self._rect)

    def start_editing(self) -> None:
        self.label.start_editing()

    def _nesting_height(self) -> int:
        scene = self.scene()
        return scene.nesting_height(self) if hasattr(scene, "nesting_height") else 0

    def compute_frame(self) -> QRectF:
        """Where the frame goes: around the boxes, and around the frames of the
        regions inside it, which can stick out where a long name widens them."""
        if not self.members:
            return QRectF()
        around = QRectF()
        for box in self.members:
            around = around.united(box.scene_rect())
        pad, top = region_margins(self._nesting_height())
        rect = around.adjusted(-pad, -top, pad, pad)
        scene = self.scene()
        if hasattr(scene, "inner_regions"):
            for inner in scene.inner_regions(self):
                rect = rect.united(around_inner_frame(inner.compute_frame()))
        rect.setWidth(max(rect.width(), self.min_width()))
        return rect

    def refit(self) -> None:
        """Fit the frame around the boxes, and the name inside the frame's title bar."""
        rect = self.compute_frame()
        text = self.label.boundingRect()
        if rect != self._rect:
            self.prepareGeometryChange()
            self._rect = rect
        self.label.setPos(
            rect.left() + 8.0, rect.top() + (REGION_TITLE_HEIGHT - text.height()) / 2
        )
        self.update()

    def boundingRect(self) -> QRectF:
        return self._rect.adjusted(-2, -2, 2, 2)

    def shape(self) -> QPainterPath:
        outer = QPainterPath()
        outer.addRoundedRect(self._rect, REGION_CORNER_RADIUS, REGION_CORNER_RADIUS)
        inner = QPainterPath()
        inner.addRect(
            self._rect.adjusted(
                REGION_BORDER_GRAB, REGION_TITLE_HEIGHT, -REGION_BORDER_GRAB, -REGION_BORDER_GRAB
            )
        )
        return outer.subtracted(inner)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing)
        selected = self.isSelected()
        pinned = self._pinned
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(PINNED_REGION_FILL if pinned else REGION_FILL))
        painter.drawRoundedRect(self._rect, REGION_CORNER_RADIUS, REGION_CORNER_RADIUS)
        bar = QPainterPath()
        bar.addRoundedRect(self._rect, REGION_CORNER_RADIUS, REGION_CORNER_RADIUS)
        clip = QPainterPath()
        clip.addRect(
            QRectF(self._rect.left(), self._rect.top(), self._rect.width(), REGION_TITLE_HEIGHT)
        )
        painter.setBrush(QBrush(PINNED_REGION_TITLE_FILL if pinned else REGION_TITLE_FILL))
        painter.drawPath(bar.intersected(clip))
        painter.setBrush(Qt.NoBrush)
        if selected:
            border = QPen(SELECTION_COLOR, 2.5)
        elif pinned:
            border = QPen(PINNED_BORDER, 1.5, Qt.SolidLine)
        else:
            border = QPen(REGION_BORDER, 1.5, Qt.DashLine)
        painter.setPen(border)
        painter.drawRoundedRect(self._rect, REGION_CORNER_RADIUS, REGION_CORNER_RADIUS)
        if pinned:
            head = QPointF(self._rect.right() - 16.0, self._rect.top() + REGION_TITLE_HEIGHT / 2 - 2)
            paint_pin(painter, head)
        if not self.name and not self.label.is_editing():
            painter.setPen(PLACEHOLDER_COLOR)
            title = QRectF(
                self._rect.left() + 10, self._rect.top(), self._rect.width() - 20, REGION_TITLE_HEIGHT
            )
            painter.drawText(title, Qt.AlignVCenter | Qt.AlignLeft, "Region")

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if event.button() != Qt.LeftButton:
            return
        event.accept()
        routes = {
            arrow: [QPointF(p) for p in arrow.waypoints]
            for box in self.members
            for arrow in box.arrows
            if arrow.waypoints and arrow.source in self.members and arrow.target in self.members
        }
        self._drag = (
            event.scenePos(),
            {box: QPointF(box.pos()) for box in self.members},
            routes,
        )

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            super().mouseMoveEvent(event)
            return
        start, positions, routes = self._drag
        delta = event.scenePos() - start
        for box, pos in positions.items():
            box.setPos(pos + delta)
        for arrow, points in routes.items():
            arrow.set_waypoints(p + delta for p in points)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag is None:
            super().mouseReleaseEvent(event)
            return
        _, positions, routes = self._drag
        self._drag = None
        scene = self.scene()
        if hasattr(scene, "region_dragged"):
            scene.region_dragged(self, positions, routes)
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.start_editing()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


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
    """A directed connection from one box to another that follows both boxes.

    Either end can be dragged onto another box to reconnect the arrow. While
    an end is being dragged the arrow is drawn to the pointer, or to the box
    under it, and the scene decides on release whether the new box is allowed.
    """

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
        # Points, in scene coordinates, the arrow bends through on its way from
        # source to target. Empty for a straight arrow.
        self.waypoints: list[QPointF] = []
        self._line_path = QPainterPath()
        self._head_path = QPainterPath()
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setZValue(-1)
        # While an end is dragged: which end, the pointer, and the box it would
        # attach to if dropped now.
        self._end_drag: tuple[str, QPointF, BoxItem | None] | None = None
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
        if self.waypoints:
            return self._fraction_along_route(point)
        start, end = points
        d = end - start
        length_sq = d.x() ** 2 + d.y() ** 2
        if length_sq == 0:
            return self.label_position
        p = point - start
        return (p.x() * d.x() + p.y() * d.y()) / length_sq

    def set_waypoints(self, points) -> None:
        self.waypoints = [QPointF(p) for p in points]
        self.update_path()

    def _route(self) -> list[QPointF] | None:
        """The points the arrow is drawn through, start to tip, or None if the boxes overlap."""
        layout = self._layout()
        if layout is None:
            return None
        start, end = layout[0], layout[1]
        if not self.waypoints or self._end_drag is not None:
            return [start, end]
        # A bend that has ended up inside either box (because the box was moved)
        # is skipped, so the arrow doesn't double back into it.
        # A bend on a box's edge is where layout puts the first and last bends.
        source_rect = self.source.scene_rect()
        target_rect = self.target.scene_rect()
        inside_source = source_rect.adjusted(1, 1, -1, -1)
        inside_target = target_rect.adjusted(1, 1, -1, -1)
        inner = [
            p for p in self.waypoints
            if not inside_source.contains(p) and not inside_target.contains(p)
        ]
        if not inner:
            return [start, end]
        source_center = source_rect.center()
        target_center = target_rect.center()
        start = exit_point(source_rect, source_center, inner[0] - source_center)
        end = exit_point(target_rect, target_center, inner[-1] - target_center)
        points = [start, *inner, end]
        return [p for i, p in enumerate(points) if i == 0 or QLineF(p, points[i - 1]).length() > 0.01]

    def _fraction_along_route(self, point: QPointF) -> float:
        points = self._route()
        lengths = [QLineF(a, b).length() for a, b in zip(points, points[1:])]
        total = sum(lengths)
        if total == 0:
            return self.label_position
        best_distance, best_along, travelled = math.inf, 0.0, 0.0
        for (a, b), length in zip(zip(points, points[1:]), lengths):
            if length > 0:
                d = b - a
                t = max(0.0, min(1.0, ((point - a).x() * d.x() + (point - a).y() * d.y()) / length**2))
                nearest = a + d * t
                distance = QLineF(point, nearest).length()
                if distance < best_distance:
                    best_distance, best_along = distance, travelled + t * length
            travelled += length
        return best_along / total

    def _point_at(self, fraction: float) -> QPointF:
        return self._point_on(self._route(), fraction)

    @staticmethod
    def _point_on(points: list[QPointF], fraction: float) -> QPointF:
        if len(points) == 2:
            return points[0] + (points[1] - points[0]) * fraction
        lengths = [QLineF(a, b).length() for a, b in zip(points, points[1:])]
        remaining = sum(lengths) * fraction
        for (a, b), length in zip(zip(points, points[1:]), lengths):
            if remaining <= length and length > 0:
                return a + (b - a) * (remaining / length)
            remaining -= length
        return points[-1]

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
        if self._end_drag is not None:
            end_name, point, candidate = self._end_drag
            if candidate is not None:
                if end_name == "source":
                    source_rect = candidate.scene_rect()
                else:
                    target_rect = candidate.scene_rect()
            else:
                return self._layout_to_point(end_name, point, source_rect, target_rect)
        if source_rect.intersects(target_rect):
            return None
        line = QLineF(source_rect.center(), target_rect.center())
        length = line.length()
        if length == 0:
            return None
        unit = QPointF(line.dx() / length, line.dy() / length)
        normal = QPointF(-unit.y(), unit.x())
        offset = 0.0
        if self._end_drag is None and not self.waypoints and self.reverse() is not None:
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

    @staticmethod
    def _layout_to_point(end_name, point, source_rect, target_rect):
        """Layout for an end being dragged over empty canvas: drawn to the pointer."""
        fixed = target_rect if end_name == "source" else source_rect
        if fixed.contains(point):
            return None
        edge = boundary_point(fixed, point)
        start, end = (point, edge) if end_name == "source" else (edge, point)
        line = QLineF(start, end)
        if line.length() == 0:
            return None
        normal = QPointF(-line.dy(), line.dx()) / line.length()
        return start, end, normal, 0.0

    # Reconnecting by dragging an end

    def end_near(self, point: QPointF) -> str | None:
        """"source" or "target" if ``point`` is close enough to grab that end."""
        points = self.endpoints()
        if points is None:
            return None
        start, end = points
        to_start = QLineF(point, start).length()
        to_end = QLineF(point, end).length()
        if min(to_start, to_end) > ARROW_END_GRAB_RADIUS:
            return None
        return "source" if to_start < to_end else "target"

    def is_reconnecting(self) -> bool:
        return self._end_drag is not None

    def _drag_end_to(self, end_name: str, point: QPointF) -> None:
        scene = self.scene()
        candidate = None
        if hasattr(scene, "reconnect_candidate"):
            candidate = scene.reconnect_candidate(self, end_name, point)
        previous = self._end_drag[2] if self._end_drag else None
        if previous is not None and previous is not candidate:
            previous.set_drop_highlight(False)
        if candidate is not None:
            candidate.set_drop_highlight(True)
        self._end_drag = (end_name, QPointF(point), candidate)
        self.update_path()

    def cancel_reconnect(self) -> None:
        """Abandon dragging an end, putting the arrow back where it was."""
        if self._end_drag is None:
            return
        self._end_reconnect()
        if self.scene() is not None and self.scene().mouseGrabberItem() is self:
            self.ungrabMouse()

    def _end_reconnect(self) -> None:
        candidate = self._end_drag[2]
        if candidate is not None:
            candidate.set_drop_highlight(False)
        self._end_drag = None
        self.unsetCursor()
        self.update_path()

    def mousePressEvent(self, event) -> None:
        end_name = self.end_near(event.scenePos()) if event.button() == Qt.LeftButton else None
        if end_name is None:
            super().mousePressEvent(event)
            return
        if not self.isSelected():
            if self.scene() is not None and not event.modifiers() & Qt.ControlModifier:
                self.scene().clearSelection()
            self.setSelected(True)
        self.setCursor(Qt.ClosedHandCursor)
        self._drag_end_to(end_name, event.scenePos())
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._end_drag is None:
            super().mouseMoveEvent(event)
            return
        self._drag_end_to(self._end_drag[0], event.scenePos())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._end_drag is None:
            super().mouseReleaseEvent(event)
            return
        end_name, point, _ = self._end_drag
        self._end_reconnect()
        scene = self.scene()
        if hasattr(scene, "arrow_end_dropped"):
            scene.arrow_end_dropped(self, end_name, point)
        event.accept()

    def hoverMoveEvent(self, event) -> None:
        if self.end_near(event.scenePos()) is not None:
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.unsetCursor()
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        if self._end_drag is None:
            self.unsetCursor()
        super().hoverLeaveEvent(event)

    def endpoints(self) -> tuple[QPointF, QPointF] | None:
        """Start and tip of the arrow in scene coordinates, or None if the boxes overlap."""
        route = self._route()
        if route is None:
            return None
        return route[0], route[-1]

    def update_path(self) -> None:
        line = QPainterPath()
        head = QPainterPath()
        route = self._route()
        if route is not None:
            end = route[-1]
            last = QLineF(route[-2], end)
            length = last.length()
            if length > 0:
                unit = QPointF(last.dx() / length, last.dy() / length)
                normal = QPointF(-unit.y(), unit.x())
                base = end - unit * min(ARROW_HEAD_LENGTH, length)
                line.moveTo(route[0])
                for point in route[1:-1]:
                    line.lineTo(point)
                line.lineTo(base)
                head.addPolygon(
                    QPolygonF(
                        [
                            end,
                            base + normal * (ARROW_HEAD_WIDTH / 2),
                            base - normal * (ARROW_HEAD_WIDTH / 2),
                            end,
                        ]
                    )
                )
        self.prepareGeometryChange()
        self._line_path = line
        self._head_path = head
        whole = QPainterPath(line)
        whole.addPath(head)
        self.setPath(whole)
        self._place_label()

    def _label_rect(self, layout, route: list[QPointF], fraction: float) -> QRectF:
        """Where the label would sit, in scene coordinates, at ``fraction`` along the arrow."""
        normal, offset = layout[2], layout[3]
        mid = self._point_on(route, fraction)
        text_rect = self.label.boundingRect()
        if offset:
            # Move the label out to this arrow's side of the pair, far enough
            # that it can't cover the partner's line or label.
            between = mid - normal * offset
            half_extent = (
                text_rect.width() * abs(normal.x()) + text_rect.height() * abs(normal.y())
            ) / 2
            mid = between + normal * max(offset, half_extent + ARROW_PAIR_LABEL_GAP)
        return QRectF(
            mid.x() - text_rect.width() / 2,
            mid.y() - text_rect.height() / 2,
            text_rect.width(),
            text_rect.height(),
        )

    def label_rects(self, fractions: list[float]) -> list[QRectF]:
        """Where the label would sit at each of ``fractions`` along the arrow.

        Empty if the boxes overlap and the arrow isn't drawn.
        """
        layout = self._layout()
        route = self._route()
        if layout is None or route is None:
            return []
        return [self._label_rect(layout, route, f) for f in fractions]

    def _place_label(self) -> None:
        layout = self._layout()
        if layout is None:
            self.label.finish_editing()
            self.label.setVisible(False)
            return
        rect = self._label_rect(layout, self._route(), self.label_position)
        self.label.setPos(rect.x(), rect.y())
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
        shape = stroker.createStroke(self._line_path)
        shape.addPath(self._head_path)
        return shape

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

    def boundingRect(self) -> QRectF:
        margin = ARROW_END_HANDLE_RADIUS + 1
        return super().boundingRect().adjusted(-margin, -margin, margin, margin)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(self.pen())
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self._line_path)
        painter.setBrush(self.brush())
        painter.drawPath(self._head_path)
        points = self.endpoints()
        if self.isSelected() and points is not None:
            # Handles showing that the ends can be dragged to another box.
            painter.setPen(QPen(SELECTION_COLOR, 1.5))
            painter.setBrush(QBrush(BOX_FILL))
            for point in points:
                painter.drawEllipse(point, ARROW_END_HANDLE_RADIUS, ARROW_END_HANDLE_RADIUS)
