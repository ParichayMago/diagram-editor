from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPainter, QTransform
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGraphicsView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from diagram_editor import document
from diagram_editor.find import FindBar
from diagram_editor.items import BoxItem
from diagram_editor.layout import LEFT_TO_RIGHT, TOP_TO_BOTTOM
from diagram_editor.overview import Overview
from diagram_editor.scene import DiagramScene, Mode

MIN_ZOOM = 0.1
MAX_ZOOM = 5.0
ZOOM_STEP = 1.15
# Below this zoom a box's name is too small to read; jumping to a box zooms in to actual size.
READABLE_ZOOM = 0.6
NEW_BOX_OFFSET = 30.0
SHOW_ALL_MARGIN = 40.0
STATUS_TIMEOUT_MS = 5000
FILE_FILTER = "Diagrams (*.json);;All files (*)"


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
        self.overview = Overview(self)
        self.overview.place()
        scene.attach_view(self)

    def zoom(self) -> float:
        return self.transform().m11()

    def zoom_by(self, factor: float) -> None:
        target = min(MAX_ZOOM, max(MIN_ZOOM, self.zoom() * factor))
        factor = target / self.zoom()
        self.scale(factor, factor)

    def reset_zoom(self) -> None:
        self.resetTransform()

    def show_all(self) -> None:
        """Centre on the diagram, zooming out if it doesn't fit at actual size."""
        self.reset_zoom()
        bounds = QRectF()
        for item in self.scene().items():
            if item.isVisible():
                bounds = bounds.united(item.sceneBoundingRect())
        if bounds.isEmpty():
            self.centerOn(0, 0)
            return
        bounds = bounds.adjusted(
            -SHOW_ALL_MARGIN, -SHOW_ALL_MARGIN, SHOW_ALL_MARGIN, SHOW_ALL_MARGIN
        )
        viewport = self.viewport().rect()
        if bounds.width() > viewport.width() or bounds.height() > viewport.height():
            self.fitInView(bounds, Qt.KeepAspectRatio)
            if self.zoom() < MIN_ZOOM:
                self.zoom_by(1.0)
        self.centerOn(bounds.center())

    def view_state(self):
        """The zoom and the point at the centre of the view, to come back to with restore_view_state."""
        return QTransform(self.transform()), self.visible_center()

    def restore_view_state(self, state) -> None:
        transform, center = state
        self.setTransform(transform)
        self.centerOn(center)

    def reveal(self, box: BoxItem) -> None:
        """Centre on ``box``, zooming in to actual size only if its name is too small to read."""
        if self.zoom() < READABLE_ZOOM:
            self.reset_zoom()
        self.centerOn(box.scene_rect().center())

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        # Anything that changes what the view shows (scrolling, zoom, resize) repaints it.
        self.overview.update()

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
        self.resize(1200, 800)
        self.file_path: Path | None = None

        self.scene = DiagramScene(self)
        self.view = DiagramView(self.scene, self)
        self.find_bar = FindBar(self.scene, self.view)
        central = QWidget(self)
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.find_bar)
        column.addWidget(self.view, 1)
        self.setCentralWidget(central)

        self._hint = QLabel(self)
        self.statusBar().addWidget(self._hint, 1)

        self._build_file_menu()
        self._build_edit_menu()
        self._build_view_menu()
        self._build_toolbar()
        self.scene.mode_changed.connect(self._on_mode_changed)
        self._on_mode_changed(self.scene.mode)
        self.scene.notice.connect(self._show_notice)
        self.scene.reveal_requested.connect(self.view.reveal)
        # Unsaved changes are whatever lies between the saved point in the undo
        # history and now, so undoing back to the saved state clears the mark.
        self.scene.undo_stack.cleanChanged.connect(self._on_clean_changed)
        self._update_title()

    # Files

    def _build_file_menu(self) -> None:
        menu = self.menuBar().addMenu("&File")
        self.new_action = QAction("&New", self, shortcut=QKeySequence.New)
        self.new_action.triggered.connect(self.new_diagram)
        self.open_action = QAction("&Open…", self, shortcut=QKeySequence.Open)
        self.open_action.triggered.connect(lambda: self.open_diagram())
        self.save_action = QAction("&Save", self, shortcut=QKeySequence.Save)
        self.save_action.triggered.connect(self.save)
        self.save_as_action = QAction("Save &As…", self, shortcut=QKeySequence("Ctrl+Shift+S"))
        self.save_as_action.triggered.connect(self.save_as)
        self.quit_action = QAction("&Quit", self, shortcut=QKeySequence.Quit)
        self.quit_action.triggered.connect(self.close)
        for action in (self.new_action, self.open_action):
            menu.addAction(action)
        menu.addSeparator()
        for action in (self.save_action, self.save_as_action):
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(self.quit_action)

    # Edit menu

    def _build_edit_menu(self) -> None:
        menu = self.menuBar().addMenu("&Edit")
        stack = self.scene.undo_stack

        self.undo_action = QAction("&Undo", self, shortcut=QKeySequence.Undo)
        self.undo_action.triggered.connect(self.scene.undo)
        redo_keys = [QKeySequence(QKeySequence.Redo)]
        if QKeySequence("Ctrl+Y") not in redo_keys:
            redo_keys.append(QKeySequence("Ctrl+Y"))
        if QKeySequence("Ctrl+Shift+Z") not in redo_keys:
            redo_keys.append(QKeySequence("Ctrl+Shift+Z"))
        self.redo_action = QAction("&Redo", self)
        self.redo_action.setShortcuts(redo_keys)
        self.redo_action.triggered.connect(self.scene.redo)

        # Bound methods rather than lambdas, so Qt drops the connections when
        # the window is destroyed before the stack.
        stack.indexChanged.connect(self._refresh_undo_actions)
        stack.cleanChanged.connect(self._refresh_undo_actions)
        self._refresh_undo_actions()

        self.find_action = QAction("&Find Box…", self)
        self.find_action.setShortcut(QKeySequence("Ctrl+F"))
        self.find_action.setToolTip("Jump to a box by typing part of its name (Ctrl+F)")
        self.find_action.triggered.connect(self.find_bar.open_bar)

        self.layout_action = QAction("&Layout", self)
        self.layout_action.setShortcut(QKeySequence("Ctrl+L"))
        self.layout_action.setToolTip(
            "Arrange all boxes following the arrows, in the diagram's layout direction (Ctrl+L)"
        )
        self.layout_action.triggered.connect(lambda: self.layout_diagram())

        # Choosing a direction lays the diagram out that way at once, and the
        # diagram remembers it, so Layout from then on runs the same way.
        direction_group = QActionGroup(self)
        self.layout_direction_actions = {}
        for direction, text in (
            (LEFT_TO_RIGHT, "&Left to Right"),
            (TOP_TO_BOTTOM, "&Top to Bottom"),
        ):
            action = QAction(text, self, checkable=True)
            action.triggered.connect(lambda _checked=False, d=direction: self.layout_diagram(d))
            direction_group.addAction(action)
            self.layout_direction_actions[direction] = action
        self.scene.layout_direction_changed.connect(self._show_layout_direction)
        self._show_layout_direction(self.scene.layout_direction)

        self.delete_menu_action = QAction("&Delete", self)
        self.delete_menu_action.triggered.connect(self.scene.delete_selected)

        self.pin_action = QAction("Pin", self)
        self.pin_action.setShortcut(QKeySequence("Ctrl+P"))
        self.pin_action.triggered.connect(self.scene.toggle_pin_selected)
        self.scene.selectionChanged.connect(self._refresh_pin_action)
        stack.indexChanged.connect(self._refresh_pin_action)
        self._refresh_pin_action()

        self.group_action = QAction("&Group into Region", self)
        self.group_action.setShortcut(QKeySequence("Ctrl+G"))
        self.group_action.triggered.connect(self.scene.group_selected)
        self.fold_action = QAction("Fold Region", self)
        self.fold_action.setShortcut(QKeySequence("Ctrl+Shift+F"))
        self.fold_action.triggered.connect(self.scene.toggle_fold_selected)
        self.add_to_region_action = QAction("&Add to Selected Region", self)
        self.add_to_region_action.triggered.connect(self.scene.add_selected_to_region)
        self.remove_from_region_action = QAction("&Remove from Region", self)
        self.remove_from_region_action.triggered.connect(self.scene.remove_selected_from_regions)
        self.group_action.setToolTip(
            "Frame the selected boxes in a region you can name and drag (Ctrl+G)"
        )
        self.add_to_region_action.setToolTip(
            "Add the selected boxes to the selected region (select a region's frame and the boxes)"
        )
        self.scene.selectionChanged.connect(self._refresh_region_actions)
        stack.indexChanged.connect(self._refresh_region_actions)
        self._refresh_region_actions()

        menu.addAction(self.undo_action)
        menu.addAction(self.redo_action)
        menu.addSeparator()
        menu.addAction(self.delete_menu_action)
        menu.addSeparator()
        menu.addAction(self.find_action)
        menu.addSeparator()
        menu.addAction(self.pin_action)
        menu.addSeparator()
        menu.addAction(self.group_action)
        menu.addAction(self.add_to_region_action)
        menu.addAction(self.remove_from_region_action)
        menu.addAction(self.fold_action)
        menu.addAction(self.layout_action)
        direction_menu = menu.addMenu("Layout &Direction")
        for action in self.layout_direction_actions.values():
            direction_menu.addAction(action)

    def _build_view_menu(self) -> None:
        menu = self.menuBar().addMenu("&View")
        self.overview_action = QAction("Show &Overview", self, checkable=True)
        self.overview_action.setShortcut(QKeySequence("Ctrl+M"))
        self.overview_action.setToolTip(
            "A small map of the whole diagram in the corner of the canvas (Ctrl+M)"
        )
        self.overview_action.setChecked(self.view.overview.wanted)
        self.overview_action.toggled.connect(self.view.overview.set_wanted)
        menu.addAction(self.overview_action)

    def _refresh_pin_action(self, *_args) -> None:
        items = self.scene.selected_pinnable()
        verb = self.scene.pin_verb()
        self.pin_action.setText(verb)
        self.pin_action.setEnabled(bool(items))
        self.pin_action.setToolTip(
            f"{verb} the selected boxes and regions: Layout leaves pinned boxes, and "
            "the frame and boxes of a pinned region, where they are (Ctrl+P)"
        )

    def _refresh_region_actions(self, *_args) -> None:
        self.group_action.setEnabled(bool(self.scene.selected_boxes()))
        self.add_to_region_action.setEnabled(self.scene.can_add_to_region())
        self.remove_from_region_action.setEnabled(self.scene.can_remove_from_regions())
        self.fold_action.setText(self.scene.fold_verb())
        self.fold_action.setEnabled(bool(self.scene.selected_regions()))
        self.fold_action.setToolTip(
            "Fold the selected region to a bar with its name, or open it again; "
            "its boxes stay where they are (Ctrl+Shift+F)"
        )

    def _show_layout_direction(self, direction: str) -> None:
        self.layout_direction_actions[direction].setChecked(True)

    def layout_diagram(self, direction: str | None = None) -> None:
        self.scene.auto_layout(direction)
        self.view.show_all()

    def _refresh_undo_actions(self, *_args) -> None:
        stack = self.scene.undo_stack
        undo_text, redo_text = stack.undoText(), stack.redoText()
        self.undo_action.setText(f"&Undo {undo_text}" if undo_text else "&Undo")
        self.redo_action.setText(f"&Redo {redo_text}" if redo_text else "&Redo")
        self.undo_action.setEnabled(stack.canUndo())
        self.redo_action.setEnabled(stack.canRedo())

    def _show_notice(self, message: str) -> None:
        self.statusBar().showMessage(message, STATUS_TIMEOUT_MS)

    def _on_clean_changed(self, clean: bool) -> None:
        self.setWindowModified(not clean)

    def _update_title(self) -> None:
        name = self.file_path.name if self.file_path else "Untitled"
        self.setWindowTitle(f"{name}[*] — Diagram Editor")

    def _set_clean(self, path: Path | None) -> None:
        self.file_path = path
        self.scene.undo_stack.setClean()
        self.setWindowModified(False)
        self._update_title()

    def new_diagram(self) -> bool:
        if not self.maybe_save():
            return False
        self.scene.clear_diagram()
        self.find_bar.refresh()
        self.view.reset_zoom()
        self.view.centerOn(0, 0)
        self._set_clean(None)
        return True

    def open_diagram(self, path: str | os.PathLike | None = None) -> bool:
        """Open ``path``, or ask for a file. Returns True if a diagram was loaded."""
        if not self.maybe_save():
            return False
        if path is None:
            path = self.ask_open_path()
            if path is None:
                return False
        return self.load(path)

    def load(self, path: str | os.PathLike) -> bool:
        """Load ``path`` without asking about unsaved changes."""
        path = Path(path)
        try:
            document.load_file(self.scene, path)
        except document.DiagramFileError as error:
            self.show_error(f"Could not open {path.name}", str(error))
            return False
        self._set_clean(path.resolve())
        self.find_bar.refresh()
        self.view.show_all()
        self.statusBar().showMessage(f"Opened {path}", STATUS_TIMEOUT_MS)
        return True

    def start_new_file(self, path: str | os.PathLike) -> None:
        """Begin an empty diagram that will be saved to ``path``."""
        self.scene.clear_diagram()
        self._set_clean(Path(path).resolve())
        self.statusBar().showMessage(
            f"{path} does not exist yet; it will be created when you save.",
            STATUS_TIMEOUT_MS,
        )

    def save(self) -> bool:
        if self.file_path is None:
            return self.save_as()
        return self._write(self.file_path)

    def save_as(self) -> bool:
        path = self.ask_save_path()
        if path is None:
            return False
        return self._write(path)

    def _write(self, path: Path) -> bool:
        self.scene.commit_editing()
        try:
            document.save_file(self.scene, path)
        except document.DiagramFileError as error:
            self.show_error(f"Could not save {path.name}", str(error))
            return False
        self._set_clean(Path(path).resolve())
        self.statusBar().showMessage(f"Saved {path}", STATUS_TIMEOUT_MS)
        return True

    def maybe_save(self) -> bool:
        """Offer to save unsaved changes. Returns False if the user cancelled."""
        self.scene.commit_editing()
        if not self.isWindowModified():
            return True
        answer = self.ask_save_changes()
        if answer == QMessageBox.Save:
            return self.save()
        return answer == QMessageBox.Discard

    def closeEvent(self, event) -> None:
        if self.maybe_save():
            event.accept()
        else:
            event.ignore()

    # Dialogs, kept separate so tests can replace them.

    def _dialog_dir(self) -> str:
        return str(self.file_path.parent) if self.file_path else str(Path.cwd())

    def ask_open_path(self) -> Path | None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Diagram", self._dialog_dir(), FILE_FILTER
        )
        return Path(path) if path else None

    def ask_save_path(self) -> Path | None:
        start = str(self.file_path) if self.file_path else str(
            Path(self._dialog_dir()) / f"untitled{document.FILE_SUFFIX}"
        )
        path, _ = QFileDialog.getSaveFileName(self, "Save Diagram", start, FILE_FILTER)
        if not path:
            return None
        path = Path(path)
        if not path.suffix:
            path = path.with_suffix(document.FILE_SUFFIX)
        return path

    def ask_save_changes(self):
        name = self.file_path.name if self.file_path else "Untitled"
        return QMessageBox.warning(
            self,
            "Unsaved Changes",
            f"Save changes to {name} before continuing?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )

    def show_error(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)

    # Editing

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

        toolbar.addAction(self.pin_action)
        toolbar.addAction(self.group_action)
        toolbar.addAction(self.layout_action)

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
        self._hint.setText(hint)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="diagram-editor", description="Draw architecture diagrams."
    )
    parser.add_argument(
        "file",
        nargs="?",
        help="diagram to open; if it does not exist it is created when you save",
    )
    # Qt removes the options it understands (such as -platform) before this runs.
    return parser.parse_args(argv[1:])


def create_window(argv: list[str]) -> MainWindow:
    """Show the main window, opening the file named on the command line if any."""
    args = parse_args(argv)
    window = MainWindow()
    window.show()
    if args.file:
        if Path(args.file).exists():
            window.load(args.file)
        else:
            window.start_new_file(args.file)
    return window


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if any(arg in ("-h", "--help") for arg in argv[1:]):
        parse_args(argv)  # prints usage and exits, without needing a display
    app = QApplication(argv)
    app.setApplicationName("Diagram Editor")
    window = create_window(app.arguments())  # noqa: F841 - keeps the window alive
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
