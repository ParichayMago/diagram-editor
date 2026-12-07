from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from diagram_editor.items import BoxItem


def find_boxes(boxes: list[BoxItem], query: str) -> list[BoxItem]:
    """The boxes whose name contains ``query``, ignoring case.

    Names that start with the query come first; within each group boxes are in
    reading order (top to bottom, then left to right).
    """
    needle = query.strip().casefold()
    if not needle:
        return []
    hits = [box for box in boxes if needle in box.name.casefold()]
    hits.sort(
        key=lambda box: (
            not box.name.casefold().startswith(needle),
            box.pos().y(),
            box.pos().x(),
        )
    )
    return hits


class _QueryEdit(QLineEdit):
    def __init__(self, bar: FindBar) -> None:
        super().__init__(bar)
        self._bar = bar

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self._bar.step(-1 if event.modifiers() & Qt.ShiftModifier else 1)
            event.accept()
        elif key == Qt.Key_Escape:
            self._bar.close_bar()
            event.accept()
        else:
            super().keyPressEvent(event)


class FindBar(QWidget):
    """Type part of a box's name to outline the boxes that match and jump to one.

    Searching never moves boxes or touches the undo history.
    """

    def __init__(self, scene, view, parent=None) -> None:
        super().__init__(parent)
        self.scene = scene
        self.view = view
        self._matches: list[BoxItem] = []
        self._current: BoxItem | None = None
        self._folded = 0

        self.edit = _QueryEdit(self)
        self.edit.setPlaceholderText("Find a box by name")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._on_text_changed)
        self.count_label = QLabel(self)
        self.count_label.setMinimumWidth(70)
        self.previous_button = QToolButton(self, text="▲", toolTip="Previous match (Shift+Enter)")
        self.next_button = QToolButton(self, text="▼", toolTip="Next match (Enter)")
        self.close_button = QToolButton(self, text="✕", toolTip="Close (Esc)")
        self.previous_button.clicked.connect(lambda: self.step(-1))
        self.next_button.clicked.connect(lambda: self.step(1))
        self.close_button.clicked.connect(self.close_bar)
        for button in (self.previous_button, self.next_button, self.close_button):
            button.setFocusPolicy(Qt.NoFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.count_label)
        layout.addWidget(self.previous_button)
        layout.addWidget(self.next_button)
        layout.addWidget(self.close_button)

        self.scene.undo_stack.indexChanged.connect(self.refresh)
        self._update_count()
        self.hide()

    @property
    def matches(self) -> list[BoxItem]:
        return list(self._matches)

    @property
    def current(self) -> BoxItem | None:
        return self._current

    def open_bar(self) -> None:
        self.show()
        self.edit.setFocus()
        self.edit.selectAll()
        self.refresh()

    def close_bar(self) -> None:
        self._set_matches([])
        self.hide()
        self.view.setFocus()

    def refresh(self, *_args) -> None:
        """Re-run the search after the diagram changed, keeping the current match if it survives."""
        if not self.isVisible():
            return
        self._set_matches(self._search(self.edit.text()))

    def step(self, direction: int) -> None:
        self.refresh()
        if not self._matches:
            return
        if self._current in self._matches:
            index = (self._matches.index(self._current) + direction) % len(self._matches)
        else:
            index = 0 if direction > 0 else len(self._matches) - 1
        self._go_to(self._matches[index])

    def _on_text_changed(self, text: str) -> None:
        self._current = None
        self._set_matches(self._search(text))
        if self._matches:
            self._go_to(self._matches[0])

    def _search(self, text: str) -> list[BoxItem]:
        """The boxes on the canvas that match; boxes inside folded regions are only counted."""
        found = find_boxes(self.scene.boxes(), text)
        self._folded = sum(1 for box in found if not box.isVisible())
        return [box for box in found if box.isVisible()]

    def _set_matches(self, matches: list[BoxItem]) -> None:
        for box in self._matches:
            if box not in matches:
                box.set_search_match(False)
        for box in matches:
            box.set_search_match(True)
        self._matches = matches
        if self._current not in matches:
            self._current = None
        self._update_count()

    def _go_to(self, box: BoxItem) -> None:
        self._current = box
        self.scene.clearSelection()
        box.setSelected(True)
        self.view.reveal(box)
        self._update_count()

    def _update_count(self) -> None:
        if not self.edit.text().strip():
            text = ""
        elif not self._matches:
            text = "No match"
        elif self._current in self._matches:
            text = f"{self._matches.index(self._current) + 1} of {len(self._matches)}"
        else:
            text = f"{len(self._matches)} found"
        if self._folded and self.edit.text().strip():
            note = f"{self._folded} in folded regions"
            text = f"{text} · {note}" if self._matches else note
        self.count_label.setText(text)
