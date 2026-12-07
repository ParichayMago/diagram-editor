from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from diagram_editor.items import (
    ARROW_COLOR,
    BOX_BORDER,
    REGION_BORDER,
    SEARCH_MATCH_COLOR,
    SELECTION_COLOR,
)

OVERVIEW_WIDTH = 200
OVERVIEW_HEIGHT = 140
OVERVIEW_MARGIN = 12
INNER_MARGIN = 6.0
MIN_BOX_SIZE = 3.0


class Overview(QWidget):
    """A small map of the whole diagram in a corner of the canvas.

    It outlines the part of the diagram the view shows; clicking or dragging in
    it pans the view there without changing the zoom.
    """

    def __init__(self, view) -> None:
        # A child of the view, not of its viewport: Qt moves a viewport's children when it scrolls.
        super().__init__(view)
        self.view = view
        self.setFixedSize(OVERVIEW_WIDTH, OVERVIEW_HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Overview: click or drag to move the view")
        self._wanted = True
        view.scene().changed.connect(self.sync)
        view.viewport().installEventFilter(self)
        self.sync()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Resize:
            self.place()
        return False

    def set_wanted(self, wanted: bool) -> None:
        """Whether the overview shows at all; it is also hidden while the diagram has no boxes."""
        self._wanted = wanted
        self.sync()

    @property
    def wanted(self) -> bool:
        return self._wanted

    def sync(self, *_args) -> None:
        show = self._wanted and bool(self.view.scene().boxes())
        if show != self.isVisibleTo(self.view):
            self.setVisible(show)
        if show:
            self.update()

    def place(self) -> None:
        parent = self.view.viewport().geometry()
        self.move(
            parent.right() - OVERVIEW_MARGIN - self.width() + 1,
            parent.bottom() - OVERVIEW_MARGIN - self.height() + 1,
        )
        self.raise_()

    def _view_rect(self) -> QRectF:
        return self.view.mapToScene(self.view.viewport().rect()).boundingRect()

    def _world(self) -> QRectF:
        """Everything the map covers: the diagram plus wherever the view is looking."""
        scene = self.view.scene()
        world = QRectF()
        for box in scene.boxes():
            if box.isVisible():
                world = world.united(box.scene_rect())
        for region in scene.regions():
            if region.isVisible():
                world = world.united(region.frame())
        return world.united(self._view_rect())

    def _fit(self, world: QRectF) -> tuple[float, QPointF]:
        """Scale and offset taking scene coordinates to widget coordinates."""
        room_w = self.width() - 2 * INNER_MARGIN
        room_h = self.height() - 2 * INNER_MARGIN
        scale = min(room_w / max(world.width(), 1.0), room_h / max(world.height(), 1.0))
        offset = QPointF(
            (self.width() - world.width() * scale) / 2 - world.left() * scale,
            (self.height() - world.height() * scale) / 2 - world.top() * scale,
        )
        return scale, offset

    def to_scene(self, point: QPointF) -> QPointF:
        scale, offset = self._fit(self._world())
        return QPointF((point.x() - offset.x()) / scale, (point.y() - offset.y()) / scale)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#a0aec0"), 1))
        painter.setBrush(QColor(255, 255, 255, 250))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)

        scene = self.view.scene()
        world = self._world()
        scale, offset = self._fit(world)

        def map_rect(rect: QRectF) -> QRectF:
            return QRectF(
                rect.left() * scale + offset.x(),
                rect.top() * scale + offset.y(),
                rect.width() * scale,
                rect.height() * scale,
            )

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(REGION_BORDER, 1))
        for region in scene.regions():
            if region.isVisible():
                painter.drawRect(map_rect(region.frame()))

        painter.setPen(QPen(ARROW_COLOR.lighter(160), 0.8))
        for arrow in scene.arrows():
            a = map_rect(arrow.source.shown_rect()).center()
            b = map_rect(arrow.target.shown_rect()).center()
            if a != b:
                painter.drawLine(a, b)

        painter.setPen(Qt.NoPen)
        for box in scene.boxes():
            if not box.isVisible():
                continue
            rect = map_rect(box.scene_rect())
            if rect.width() < MIN_BOX_SIZE or rect.height() < MIN_BOX_SIZE:
                rect = QRectF(0, 0, max(rect.width(), MIN_BOX_SIZE), max(rect.height(), MIN_BOX_SIZE))
                rect.moveCenter(map_rect(box.scene_rect()).center())
            if box.search_match:
                color = SEARCH_MATCH_COLOR
            elif box.isSelected():
                color = SELECTION_COLOR
            else:
                color = BOX_BORDER.lighter(130)
            painter.setBrush(color)
            painter.drawRect(rect)

        painter.setBrush(QColor(43, 108, 176, 30))
        painter.setPen(QPen(SELECTION_COLOR, 1.5))
        painter.drawRect(map_rect(self._view_rect()))

    def _pan_to(self, event) -> None:
        self.view.centerOn(self.to_scene(event.position()))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._pan_to(event)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.LeftButton:
            self._pan_to(event)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        event.accept()
