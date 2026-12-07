import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from diagram_editor.app import MainWindow  # noqa: E402


def double_click(widget, point) -> None:
    """Double-click the way a real mouse does: press, release, double-click, release.

    QTest.mouseDClick sends only the double-click event, which leaves the
    scene's mouse grab in place and hides bugs that depend on the full sequence.
    """
    local = QPointF(point)
    global_pos = QPointF(widget.mapToGlobal(point))
    sequence = [
        (QEvent.MouseButtonPress, Qt.LeftButton),
        (QEvent.MouseButtonRelease, Qt.NoButton),
        (QEvent.MouseButtonDblClick, Qt.LeftButton),
        (QEvent.MouseButtonRelease, Qt.NoButton),
    ]
    for kind, buttons in sequence:
        event = QMouseEvent(kind, local, global_pos, Qt.LeftButton, buttons, Qt.NoModifier)
        QApplication.sendEvent(widget, event)


def stub_dialogs(win):
    """Replace modal dialogs so tests never block; tests can override these."""
    win.prompts = []
    win.errors = []

    def ask_save_changes():
        win.prompts.append("save-changes")
        return QMessageBox.Discard

    win.ask_save_changes = ask_save_changes
    win.show_error = lambda title, message: win.errors.append((title, message))
    win.ask_open_path = lambda: pytest.fail("unexpected open dialog")
    win.ask_save_path = lambda: pytest.fail("unexpected save dialog")
    return win


@pytest.fixture
def make_window(qtbot):
    def make():
        win = stub_dialogs(MainWindow())
        qtbot.addWidget(win)
        win.show()
        qtbot.waitExposed(win)
        win.view.setFocus()
        return win

    return make


@pytest.fixture
def window(make_window):
    return make_window()


@pytest.fixture
def scene(window):
    return window.scene
