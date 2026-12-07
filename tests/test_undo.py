import json

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from diagram_editor import document
from diagram_editor.items import ARROW_PAIR_OFFSET

from conftest import double_click
from test_interaction import drag


def snapshot(scene):
    return document.to_dict(scene)


def press(window, key, modifiers=Qt.NoModifier):
    """Send a key to the canvas, going through the window's shortcuts like a real key press."""
    QTest.keyClick(window.view.viewport(), key, modifiers)


def undo_key(window):
    press(window, Qt.Key_Z, Qt.ControlModifier)


def redo_key(window):
    press(window, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)


@pytest.fixture
def active_window(window, qtbot):
    window.activateWindow()
    qtbot.waitActive(window)
    window.view.setFocus()
    return window


def build_order_api(scene):
    """Order API with five labelled arrows, one of them half of a two-way pair."""
    center = QPointF(0, 0)
    api = scene.add_box(center, "Order API")
    others = {
        name: scene.add_box(center + offset, name)
        for name, offset in [
            ("Gateway", QPointF(-400, 0)),
            ("Inventory Service", QPointF(400, 0)),
            ("Payments", QPointF(0, 250)),
            ("Orders DB", QPointF(0, -250)),
        ]
    }
    scene.add_arrow(others["Gateway"], api, "POST /orders")
    scene.add_arrow(api, others["Inventory Service"], "reserve stock")
    scene.add_arrow(others["Inventory Service"], api, "stock.reserved")
    scene.add_arrow(api, others["Payments"], "charge")
    scene.add_arrow(api, others["Orders DB"], "INSERT order")
    # An arrow not touching Order API, after the others in file order.
    scene.add_arrow(others["Payments"], others["Orders DB"], "payment row")
    return api, others


def test_ctrl_z_brings_back_a_deleted_box_with_its_arrows_and_labels(active_window):
    window = active_window
    scene = window.scene
    api, others = build_order_api(scene)
    before = snapshot(scene)
    assert len(api.arrows) == 5

    scene.clearSelection()
    api.setSelected(True)
    press(window, Qt.Key_Delete)
    assert api not in scene.boxes()
    assert len(scene.arrows()) == 1

    undo_key(window)
    assert snapshot(scene) == before
    assert len(api.arrows) == 5 and api in scene.boxes()
    # The restored two-way pair is drawn side by side again.
    there = next(a for a in api.arrows if a.text == "reserve stock")
    assert there.endpoints()[0].y() == pytest.approx(ARROW_PAIR_OFFSET)
    # And the restored arrows follow the box again.
    scene.move_boxes({api: QPointF(0, 60)})
    for arrow in api.arrows:
        end = arrow.endpoints()[0 if arrow.source is api else 1]
        assert api.scene_rect().adjusted(-1, -1, 1, 1).contains(end)
    undo_key(window)
    assert snapshot(scene) == before
    redo_key(window)
    assert api.pos() == QPointF(0, 60)
    undo_key(window)

    # Delete again: redo and Ctrl+Y redo the delete.
    scene.clearSelection()
    api.setSelected(True)
    press(window, Qt.Key_Delete)
    undo_key(window)
    assert snapshot(scene) == before
    redo_key(window)
    assert api not in scene.boxes() and len(scene.arrows()) == 1
    undo_key(window)
    press(window, Qt.Key_Y, Qt.ControlModifier)
    assert api not in scene.boxes()
    undo_key(window)
    assert snapshot(scene) == before


def test_every_kind_of_edit_undoes_and_redoes(active_window):
    window = active_window
    scene = window.scene
    viewport = window.view.viewport()
    center = window.view.visible_center()
    history = [snapshot(scene)]

    def step():
        history.append(snapshot(scene))
        assert history[-1] != history[-2]

    # Add a box by double-clicking the canvas and typing its name.
    double_click(viewport, window.view.mapFromScene(center + QPointF(-200, 0)))
    QTest.keyClicks(viewport, "api")
    press(window, Qt.Key_Return)
    step()
    a = scene.boxes()[0]
    # Add one from the toolbar and name it.
    window.add_box_action.trigger()
    QTest.keyClicks(viewport, "orders")
    press(window, Qt.Key_Return)
    step()
    b = scene.boxes()[1]
    scene.move_boxes({b: center + QPointF(200, 0)})
    step()
    # Connect them.
    drag(window, a.pos(), b.pos(), Qt.ShiftModifier)
    step()
    arrow = scene.arrows()[0]
    # Label the arrow.
    double_click(viewport, window.view.mapFromScene(arrow.label.sceneBoundingRect().center()))
    QTest.keyClicks(viewport, "POST /orders")
    press(window, Qt.Key_Return)
    step()
    # Rename a box.
    double_click(viewport, window.view.mapFromScene(a.pos()))
    QTest.keyClicks(viewport, "gateway")
    press(window, Qt.Key_Return)
    step()
    # Drag two selected boxes together.
    scene.clearSelection()
    a.setSelected(True)
    b.setSelected(True)
    drag(window, a.pos(), a.pos() + QPointF(0, 120))
    step()
    # Delete the arrow, then a box.
    scene.clearSelection()
    arrow.setSelected(True)
    press(window, Qt.Key_Delete)
    step()
    scene.clearSelection()
    b.setSelected(True)
    window.delete_action.trigger()
    step()

    for expected in reversed(history[:-1]):
        undo_key(window)
        assert snapshot(scene) == expected
    assert not window.undo_action.isEnabled()
    for expected in history[1:]:
        redo_key(window)
        assert snapshot(scene) == expected
    assert not window.redo_action.isEnabled()


def test_one_undo_removes_a_box_that_was_added_and_named(active_window):
    window = active_window
    scene = window.scene
    double_click(window.view.viewport(), window.view.mapFromScene(window.view.visible_center()))
    QTest.keyClicks(window.view.viewport(), "auth-service")
    press(window, Qt.Key_Return)
    assert window.undo_action.text() == "&Undo Add box “auth-service”"
    undo_key(window)
    assert scene.boxes() == []
    redo_key(window)
    assert [b.name for b in scene.boxes()] == ["auth-service"]


def test_renaming_an_existing_box_is_its_own_step(scene):
    box = scene.add_box(QPointF(0, 0), "old")
    box.start_editing()
    box.label.setPlainText("new")
    box.label.finish_editing()
    assert scene.undo_stack.count() == 2
    scene.undo()
    assert box.name == "old" and box in scene.boxes()


def test_ctrl_z_while_typing_undoes_typing_not_the_diagram(active_window):
    window = active_window
    scene = window.scene
    box = scene.add_box(window.view.visible_center(), "orders")
    other = scene.add_box(window.view.visible_center() + QPointF(300, 0), "db")
    steps = scene.undo_stack.count()
    box.start_editing()
    press(window, Qt.Key_End)
    QTest.keyClicks(window.view.viewport(), "-service")
    undo_key(window)
    assert box.label.is_editing()
    assert box.name != "orders-service"
    assert other in scene.boxes()
    assert scene.undo_stack.count() == steps
    press(window, Qt.Key_Return)


def test_menu_names_what_will_be_undone(window):
    scene = window.scene
    assert not window.undo_action.isEnabled() and not window.redo_action.isEnabled()
    assert window.undo_action.text() == "&Undo"
    api, _ = build_order_api(scene)
    scene.clearSelection()
    api.setSelected(True)
    scene.delete_selected()
    assert window.undo_action.text() == "&Undo Delete “Order API”"
    window.undo_action.trigger()
    assert window.redo_action.text() == "&Redo Delete “Order API”"
    scene.move_boxes({api: QPointF(5, 5)})
    assert window.undo_action.text() == "&Undo Move “Order API”"
    assert not window.redo_action.isEnabled()
    edit_menu = next(a.menu() for a in window.menuBar().actions() if a.text() == "&Edit")
    assert window.undo_action in edit_menu.actions()
    assert window.redo_action in edit_menu.actions()


def test_undoing_back_to_the_saved_state_clears_unsaved_mark(window, tmp_path):
    scene = window.scene
    path = tmp_path / "flow.json"
    window.ask_save_path = lambda: path
    a = scene.add_box(QPointF(0, 0), "a")
    window.save()
    assert not window.isWindowModified()
    scene.move_boxes({a: QPointF(50, 0)})
    assert window.isWindowModified()
    window.undo_action.trigger()
    assert not window.isWindowModified()
    window.undo_action.trigger()
    assert window.isWindowModified()
    assert window.prompts == []


def test_opening_or_starting_new_clears_history(window, tmp_path):
    scene = window.scene
    build_order_api(scene)
    path = tmp_path / "flow.json"
    document.save_file(scene, path)
    assert window.load(path)
    assert not window.undo_action.isEnabled()
    assert not window.isWindowModified()
    scene.add_box(QPointF(900, 0), "x")
    window.new_diagram()
    assert not window.undo_action.isEnabled() and scene.boxes() == []


def test_restored_boxes_never_share_an_id_with_new_ones(scene, tmp_path):
    document.load_dict(scene, {
        "format": "diagram-editor", "version": 1,
        "boxes": [
            {"id": "box-1", "name": "a", "x": 0, "y": 0},
            {"id": "box-2", "name": "b", "x": 300, "y": 0},
        ],
    })
    a, b = scene.boxes()
    scene.remove_box(b)
    new = scene.add_box(QPointF(600, 0), "c")
    assert new.box_id not in ("box-1", "box-2")
    scene.undo()  # c goes
    scene.undo()  # b comes back
    assert [x.box_id for x in scene.boxes()] == ["box-1", "box-2"]
    # A box added now, while c waits in the discarded redo history, is also new.
    later = scene.add_box(QPointF(900, 0), "d")
    ids = [box.box_id for box in scene.boxes()]
    assert len(ids) == len(set(ids)) == 3
    assert later.box_id != new.box_id
    path = tmp_path / "ids.json"
    document.save_file(scene, path)
    document.load_file(scene, path)


def test_finishing_a_name_with_the_toolbar_delete_is_undone_in_order(window):
    scene = window.scene
    box = scene.add_box(QPointF(0, 0), "orders")
    box.start_editing()
    box.label.setPlainText("orders-service")
    scene.clearSelection()
    box.setSelected(True)
    window.delete_action.trigger()
    assert scene.boxes() == []
    scene.undo()
    assert [b.name for b in scene.boxes()] == ["orders-service"]
    scene.undo()
    assert [b.name for b in scene.boxes()] == ["orders"]


def test_saving_while_typing_keeps_the_name_and_it_can_be_undone(window, tmp_path):
    scene = window.scene
    path = tmp_path / "flow.json"
    window.ask_save_path = lambda: path
    box = scene.add_box(QPointF(0, 0), "orders")
    box.start_editing()
    box.label.setPlainText("orders-service")
    window.save()
    assert json.loads(path.read_text())["boxes"][0]["name"] == "orders-service"
    assert not window.isWindowModified()
    scene.undo()
    assert box.name == "orders" and window.isWindowModified()


def test_closing_while_typing_counts_as_unsaved(window):
    box = window.scene.add_box(QPointF(0, 0), "orders")
    window._set_clean(None)
    box.start_editing()
    box.label.setPlainText("orders-service")
    assert window.close()
    assert window.prompts == ["save-changes"]
