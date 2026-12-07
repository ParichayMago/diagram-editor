import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

from diagram_editor.app import MainWindow  # noqa: E402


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
