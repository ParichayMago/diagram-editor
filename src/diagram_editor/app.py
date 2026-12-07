from __future__ import annotations

import sys

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPainter
from PySide6.QtWidgets import QApplication, QGraphicsView, QMainWindow, QToolBar

from diagram_editor.scene import DiagramScene, Mode

MIN_ZOOM = 0.1
MAX_ZOOM = 5.0
ZOOM_STEP = 1.15
NEW_BOX_OFFSET = 30.0


class DiagramView(QGraphicsView):
    def __init__(self, scene: DiagramScene, parent=None) -> None:
        super().__init__(scene, parent)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setBackgroundBrush(QColor("#f7f8fa"))
        scene.mode_changed.connect(self._on_mode_changed)
        self.centerOn(0, 0)

    def zoom(self) -> float:
        return self.transform().m11()

    def zoom_by(self, factor: float) -> None:
        target = min(MAX_ZOOM, max(MIN_ZOOM, self.zoom() * factor))
        factor = target / self.zoom()
        self.scale(factor, factor)

    def reset_zoom(self) -> None:
        self.resetTransform()

    def visible_center(self) -> QPointF:
        return self.mapToScene(self.viewport().rect().center())

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoom_by(ZOOM_STEP if delta > 0 else 1 / ZOOM_STEP)
            event.accept()
            return
        super().wheelEvent(event)

    def _on_mode_changed(self, mode: Mode) -> None:
        if mode == Mode.CONNECT:
            self.setDragMode(QGraphicsView.NoDrag)
            self.viewport().setCursor(Qt.CrossCursor)
        else:
            self.setDragMode(QGraphicsView.RubberBandDrag)
            self.viewport().unsetCursor()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Diagram Editor")
        self.resize(1200, 800)

        self.scene = DiagramScene(self)
        self.view = DiagramView(self.scene, self)
        self.setCentralWidget(self.view)

        self._build_toolbar()
        self.scene.mode_changed.connect(self._on_mode_changed)
        self._on_mode_changed(self.scene.mode)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Tools", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.add_box_action = QAction("Add Box", self)
        self.add_box_action.setShortcut(QKeySequence("Ctrl+B"))
        self.add_box_action.setToolTip("Add a box in the middle of the view (Ctrl+B)")
        self.add_box_action.triggered.connect(self.add_box_in_view)
        toolbar.addAction(self.add_box_action)

        toolbar.addSeparator()

        modes = QActionGroup(self)
        self.select_action = QAction("Select", self, checkable=True)
        self.select_action.setToolTip("Select and move boxes (Esc)")
        self.select_action.triggered.connect(lambda: self.scene.set_mode(Mode.SELECT))
        self.connect_action = QAction("Connect", self, checkable=True)
        self.connect_action.setToolTip(
            "Drag from one box to another to connect them (C, or hold Shift)"
        )
        self.connect_action.triggered.connect(lambda: self.scene.set_mode(Mode.CONNECT))
        for action in (self.select_action, self.connect_action):
            modes.addAction(action)
            toolbar.addAction(action)

        toolbar.addSeparator()

        self.delete_action = QAction("Delete", self)
        self.delete_action.setToolTip("Delete the selected boxes and arrows (Delete)")
        self.delete_action.triggered.connect(self.scene.delete_selected)
        toolbar.addAction(self.delete_action)

        toolbar.addSeparator()

        zoom_in = QAction("Zoom In", self)
        zoom_in.setShortcuts([QKeySequence("Ctrl+="), QKeySequence("Ctrl++")])
        zoom_in.triggered.connect(lambda: self.view.zoom_by(ZOOM_STEP))
        zoom_out = QAction("Zoom Out", self)
        zoom_out.setShortcut(QKeySequence("Ctrl+-"))
        zoom_out.triggered.connect(lambda: self.view.zoom_by(1 / ZOOM_STEP))
        zoom_reset = QAction("Actual Size", self)
        zoom_reset.setShortcut(QKeySequence("Ctrl+0"))
        zoom_reset.triggered.connect(self.view.reset_zoom)
        for action in (zoom_in, zoom_out, zoom_reset):
            toolbar.addAction(action)

    def add_box_in_view(self):
        pos = self.view.visible_center()
        while self.scene.box_at(pos) is not None:
            pos += QPointF(NEW_BOX_OFFSET, NEW_BOX_OFFSET)
        self.view.setFocus()
        return self.scene.add_box(pos, edit=True)

    def _on_mode_changed(self, mode: Mode) -> None:
        self.select_action.setChecked(mode == Mode.SELECT)
        self.connect_action.setChecked(mode == Mode.CONNECT)
        if mode == Mode.CONNECT:
            hint = "Connect: drag from one box to another. Esc or C to go back to Select."
        else:
            hint = (
                "Double-click the canvas to add a box, double-click a box or arrow to "
                "label it, Shift-drag between boxes to connect them."
            )
        self.statusBar().showMessage(hint)


def main(argv: list[str] | None = None) -> int:
    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("Diagram Editor")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
