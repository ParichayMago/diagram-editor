import json

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from diagram_editor import app, document
from diagram_editor.document import DiagramFileError

from conftest import stub_dialogs


def build_order_flow(scene):
    api = scene.add_box(QPointF(-300, 0), "api-gateway")
    orders = scene.add_box(QPointF(0, 0), "orders-service")
    topic = scene.add_box(QPointF(0, 250.5), "order-events (Kafka) — é")
    scene.add_arrow(api, orders, "POST /orders")
    scene.add_arrow(orders, topic, "order.created")
    scene.add_arrow(topic, api)
    return api, orders, topic


def test_save_and_open_round_trip(window, make_window, tmp_path):
    build_order_flow(window.scene)
    path = tmp_path / "orders.json"
    document.save_file(window.scene, path)

    other = make_window()
    assert other.load(path)
    assert document.to_dict(other.scene) == document.to_dict(window.scene)
    names = [b.name for b in other.scene.boxes()]
    assert names == ["api-gateway", "orders-service", "order-events (Kafka) — é"]
    labels = {(a.source.name, a.target.name): a.text for a in other.scene.arrows()}
    assert labels[("api-gateway", "orders-service")] == "POST /orders"
    assert labels[("orders-service", "order-events (Kafka) — é")] == "order.created"
    # Arrows are attached to the loaded boxes, not just drawn in place.
    box = other.scene.boxes()[0]
    box.setPos(-600, 400)
    start, _ = box.arrows[0].endpoints()
    assert box.scene_rect().adjusted(-1, -1, 1, 1).contains(start)


def test_file_is_readable_json_with_stable_ids(scene, tmp_path):
    build_order_flow(scene)
    path = tmp_path / "orders.json"
    document.save_file(scene, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format"] == "diagram-editor" and data["version"] == 1
    assert [b["id"] for b in data["boxes"]] == ["box-1", "box-2", "box-3"]
    assert data["boxes"][2] == {
        "id": "box-3", "name": "order-events (Kafka) — é", "x": 0.0, "y": 250.5,
    }
    assert data["arrows"][0] == {"source": "box-1", "target": "box-2", "label": "POST /orders"}
    text = path.read_text(encoding="utf-8")
    assert "é" in text
    assert '    {"id": "box-2", "name": "orders-service", "x": 0.0, "y": 0.0},\n' in text
    assert list(tmp_path.iterdir()) == [path]

    # Re-saving after loading writes the same file.
    first = path.read_text(encoding="utf-8")
    document.load_file(scene, path)
    document.save_file(scene, path)
    assert path.read_text(encoding="utf-8") == first


def test_empty_diagram_saves_and_loads(scene, tmp_path):
    path = tmp_path / "empty.json"
    document.save_file(scene, path)
    assert json.loads(path.read_text())["boxes"] == []
    document.load_file(scene, path)
    assert scene.boxes() == []


def test_new_boxes_after_loading_get_unused_ids(scene):
    document.load_dict(scene, {
        "format": "diagram-editor", "version": 1,
        "boxes": [
            {"id": "box-1", "name": "a", "x": 0, "y": 0},
            {"id": "box-2", "name": "b", "x": 300, "y": 0},
        ],
        "arrows": [],
    })
    new = scene.add_box(QPointF(600, 0), "c")
    assert new.box_id not in {"box-1", "box-2"}


@pytest.mark.parametrize(
    "content, message",
    [
        ("{not json", "not valid JSON"),
        ("[]", "does not contain a diagram"),
        ('{"format": "other", "version": 1}', "not a diagram-editor diagram"),
        ('{"format": "diagram-editor", "version": 99}', "newer"),
        (
            '{"format": "diagram-editor", "version": 1, "boxes": [{"id": "a", "x": 0, "y": 0}],'
            ' "arrows": [{"source": "a", "target": "zzz"}]}',
            "does not exist",
        ),
        (
            '{"format": "diagram-editor", "version": 1, "boxes": [{"id": "a", "x": "left", "y": 0}]}',
            "no valid position",
        ),
        (
            '{"format": "diagram-editor", "version": 1, "boxes": ['
            '{"id": "a", "x": 0, "y": 0}, {"id": "a", "x": 1, "y": 0}]}',
            "reuses the id",
        ),
    ],
)
def test_bad_files_are_rejected_and_leave_the_diagram_alone(window, tmp_path, content, message):
    build_order_flow(window.scene)
    before = document.to_dict(window.scene)
    path = tmp_path / "bad.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(DiagramFileError, match=message):
        document.load_file(window.scene, path)
    assert document.to_dict(window.scene) == before

    assert not window.load(path)
    assert len(window.errors) == 1 and message in window.errors[0][1]
    assert document.to_dict(window.scene) == before


def test_save_failure_is_reported_and_keeps_unsaved_state(window, tmp_path):
    window.scene.add_box(QPointF(0, 0), "a")
    window.ask_save_path = lambda: tmp_path / "missing-dir" / "x.json"
    assert not window.save()
    assert window.errors and window.isWindowModified()


def test_edits_mark_the_window_modified_and_saving_clears_it(window, tmp_path):
    scene = window.scene
    assert not window.isWindowModified()
    assert window.windowTitle() == "Untitled[*] — Diagram Editor"

    a = scene.add_box(QPointF(0, 0), "a")
    assert window.isWindowModified()

    path = tmp_path / "flow.json"
    window.ask_save_path = lambda: path
    assert window.save()
    assert path.exists()
    assert not window.isWindowModified()
    assert window.windowTitle() == "flow.json[*] — Diagram Editor"

    # Later saves go to the same file without asking.
    window.ask_save_path = lambda: pytest.fail("should not ask again")
    b = scene.add_box(QPointF(300, 0), "b")
    assert window.isWindowModified()
    window.save_action.trigger()
    assert not window.isWindowModified()
    assert len(json.loads(path.read_text())["boxes"]) == 2

    # Each kind of edit counts as a change; selecting does not.
    edits = [
        lambda: a.setSelected(True),
        lambda: scene.move_boxes({a: QPointF(10, 10)}),
        lambda: scene.rename(a, "renamed"),
        lambda: scene.add_arrow(a, b),
        lambda: scene.rename(scene.arrows()[0], "GET /x"),
        lambda: scene.remove_arrow(scene.arrows()[0]),
        lambda: scene.remove_box(b),
    ]
    expected = [False, True, True, True, True, True, True]
    for edit, should_modify in zip(edits, expected):
        window.save()
        assert not window.isWindowModified()
        edit()
        assert window.isWindowModified() == should_modify


def test_clicking_a_box_without_moving_it_is_not_a_change(window):
    box = window.scene.add_box(window.view.visible_center(), "a")
    window.setWindowModified(False)
    viewport = window.view.viewport()
    QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier, window.view.mapFromScene(box.pos()))
    assert box.isSelected()
    assert not window.isWindowModified()


def test_save_as_adds_suffix(window, tmp_path, monkeypatch):
    window.scene.add_box(QPointF(0, 0), "a")
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "flow"), "")
    )
    del window.ask_save_path  # use the real method with the patched dialog
    assert window.save_as()
    assert (tmp_path / "flow.json").exists()
    assert window.file_path == (tmp_path / "flow.json").resolve()


@pytest.mark.parametrize(
    "answer, closes, saved",
    [(QMessageBox.Cancel, False, False), (QMessageBox.Discard, True, False), (QMessageBox.Save, True, True)],
)
def test_closing_with_unsaved_changes_asks_first(window, tmp_path, answer, closes, saved):
    path = tmp_path / "flow.json"
    window.ask_save_path = lambda: path
    window.ask_save_changes = lambda: answer
    window.scene.add_box(QPointF(0, 0), "a")
    assert window.close() == closes
    assert path.exists() == saved
    if not closes:
        window.setWindowModified(False)


def test_closing_without_changes_does_not_ask(window):
    assert window.close()
    assert window.prompts == []


def test_open_and_new_ask_about_unsaved_changes(window, tmp_path):
    path = tmp_path / "flow.json"
    build_order_flow(window.scene)
    document.save_file(window.scene, path)
    window.new_action.trigger()
    assert window.prompts == ["save-changes"]
    assert window.scene.boxes() == []
    assert window.file_path is None and not window.isWindowModified()

    window.ask_open_path = lambda: path
    window.open_action.trigger()
    assert window.prompts == ["save-changes"]  # nothing unsaved, so no prompt
    assert len(window.scene.boxes()) == 3
    assert window.file_path == path.resolve()
    assert window.windowTitle() == "flow.json[*] — Diagram Editor"
    assert not window.isWindowModified()

    window.scene.add_box(QPointF(900, 900), "extra")
    window.ask_save_changes = lambda: QMessageBox.Cancel
    assert not window.open_diagram(path)
    assert len(window.scene.boxes()) == 4


def test_open_shows_whole_large_diagram(window, tmp_path):
    boxes = [
        {"id": f"b{i}", "name": f"service-{i}", "x": (i % 20) * 200, "y": (i // 20) * 120}
        for i in range(200)
    ]
    path = tmp_path / "big.json"
    path.write_text(json.dumps({"format": "diagram-editor", "version": 1, "boxes": boxes}))
    assert window.load(path)
    visible = window.view.mapToScene(window.view.viewport().rect()).boundingRect()
    assert visible.contains(window.scene.itemsBoundingRect())


def test_command_line_opens_named_file(qtbot, tmp_path):
    path = tmp_path / "orders.json"
    path.write_text(json.dumps({
        "format": "diagram-editor", "version": 1,
        "boxes": [{"id": "box-1", "name": "api-gateway", "x": 0, "y": 0}],
    }))
    win = app.create_window(["diagram-editor", str(path)])
    qtbot.addWidget(win)
    stub_dialogs(win)
    assert [b.name for b in win.scene.boxes()] == ["api-gateway"]
    assert win.file_path == path.resolve()
    assert not win.isWindowModified()


def test_command_line_with_missing_file_saves_there(qtbot, tmp_path):
    path = tmp_path / "new-flow.json"
    win = app.create_window(["diagram-editor", str(path)])
    qtbot.addWidget(win)
    stub_dialogs(win)
    assert win.scene.boxes() == [] and win.file_path == path.resolve()
    assert "new-flow.json" in win.windowTitle()
    win.scene.add_box(QPointF(0, 0), "a")
    assert win.save()
    assert json.loads(path.read_text())["boxes"][0]["name"] == "a"


def test_command_line_without_file_starts_empty(qtbot):
    win = app.create_window(["diagram-editor"])
    qtbot.addWidget(win)
    stub_dialogs(win)
    assert win.file_path is None and win.scene.boxes() == []
