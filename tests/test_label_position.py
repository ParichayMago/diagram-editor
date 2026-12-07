import json

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from diagram_editor import document
from diagram_editor.document import DiagramFileError
from diagram_editor.items import ArrowLabel

from test_interaction import drag


def build_dispatch(scene, origin=QPointF(0, 0)):
    """Notification Service sits between the two boxes, over the middle of the arrow."""
    dispatch = scene.add_box(origin, "Warehouse Dispatch")
    notify = scene.add_box(origin + QPointF(0, 220), "Notification Service")
    carrier = scene.add_box(origin + QPointF(0, 440), "Carrier Gateway")
    arrow = scene.add_arrow(dispatch, carrier, "book pickup")
    return dispatch, notify, carrier, arrow


def label_center(arrow):
    return arrow.label.sceneBoundingRect().center()


def expected_center(arrow):
    start, end = arrow.endpoints()
    return start + (end - start) * arrow.label_position


def covered_by_box(scene, arrow):
    rect = arrow.label.sceneBoundingRect()
    return any(box.scene_rect().intersects(rect) for box in scene.boxes())


def test_label_behind_a_box_is_drawn_on_top_and_can_be_grabbed(scene):
    _, notify, _, arrow = build_dispatch(scene)
    center = label_center(arrow)
    assert notify.scene_rect().contains(center)
    assert arrow.label.isVisible()
    topmost = scene.items(center)[0]
    assert isinstance(topmost, ArrowLabel) and topmost.arrow is arrow


def test_dragging_a_label_slides_it_along_its_arrow(window):
    scene = window.scene
    origin = window.view.visible_center() + QPointF(0, -220)
    dispatch, notify, carrier, arrow = build_dispatch(scene, origin)
    window.view.centerOn(notify)
    before_boxes = {box: box.pos() for box in scene.boxes()}
    steps = scene.undo_stack.count()

    # Grab the label a little off its centre and drag it up and sideways;
    # it should follow along the arrow only.
    grab = label_center(arrow) + QPointF(10, 3)
    drag(window, grab, grab + QPointF(80, -115))

    assert arrow.label_position == pytest.approx(0.5 - 115 / (440 - 50), abs=0.02)
    assert (label_center(arrow) - expected_center(arrow)).manhattanLength() < 1
    assert label_center(arrow).x() == pytest.approx(origin.x(), abs=0.5)
    assert not covered_by_box(scene, arrow)
    assert {box: box.pos() for box in scene.boxes()} == before_boxes
    assert len(scene.boxes()) == 3
    assert scene.undo_stack.count() == steps + 1
    assert window.undo_action.text() == "&Undo Move arrow label"
    assert arrow.isSelected()


def test_label_keeps_its_place_along_the_arrow_when_boxes_move(scene):
    dispatch, _, carrier, arrow = build_dispatch(scene)
    scene.move_label(arrow, 0.2)
    for box, pos in ((carrier, QPointF(300, 600)), (dispatch, QPointF(-200, -100))):
        scene.move_boxes({box: pos})
        assert arrow.label_position == pytest.approx(0.2)
        assert (label_center(arrow) - expected_center(arrow)).manhattanLength() < 1


def test_dragging_past_the_ends_stops_at_the_ends(window):
    scene = window.scene
    origin = window.view.visible_center() + QPointF(0, -220)
    _, _, _, arrow = build_dispatch(scene, origin)
    grab = label_center(arrow)
    drag(window, grab, grab + QPointF(0, -400))
    assert arrow.label_position == 0.0
    grab = label_center(arrow)
    drag(window, grab, grab + QPointF(0, 900))
    assert arrow.label_position == 1.0


def test_clicking_a_label_selects_the_arrow_without_an_undo_step(window):
    scene = window.scene
    origin = window.view.visible_center() + QPointF(0, -220)
    _, notify, _, arrow = build_dispatch(scene, origin)
    scene.clearSelection()
    notify.setSelected(True)
    steps = scene.undo_stack.count()
    QTest.mouseClick(
        window.view.viewport(), Qt.LeftButton, Qt.NoModifier,
        window.view.mapFromScene(label_center(arrow)),
    )
    assert arrow.isSelected() and not notify.isSelected()
    assert scene.undo_stack.count() == steps


def test_moving_a_label_undoes_and_redoes(scene):
    _, _, _, arrow = build_dispatch(scene)
    scene.move_label(arrow, 0.15)
    scene.undo()
    assert arrow.label_position == 0.5
    assert (label_center(arrow) - expected_center(arrow)).manhattanLength() < 1
    scene.redo()
    assert arrow.label_position == 0.15
    assert (label_center(arrow) - expected_center(arrow)).manhattanLength() < 1


def test_deleted_arrow_comes_back_with_its_label_where_it_was(scene):
    _, _, _, arrow = build_dispatch(scene)
    scene.move_label(arrow, 0.2)
    scene.remove_arrow(arrow)
    assert arrow.label.scene() is None
    scene.undo()
    assert arrow.label.scene() is scene and arrow.label.isVisible()
    assert arrow.label_position == 0.2
    assert (label_center(arrow) - expected_center(arrow)).manhattanLength() < 1


def test_label_position_is_saved_and_opened(window, make_window, tmp_path):
    scene = window.scene
    _, _, _, arrow = build_dispatch(scene)
    plain = scene.add_arrow(scene.boxes()[1], scene.boxes()[2], "notify")
    scene.move_label(arrow, 0.2)
    path = tmp_path / "dispatch.json"
    document.save_file(scene, path)

    data = json.loads(path.read_text())
    assert data["arrows"][0]["label_position"] == 0.2
    # Labels left in the middle add nothing to the file.
    assert "label_position" not in data["arrows"][1]

    other = make_window()
    assert other.load(path)
    loaded, loaded_plain = other.scene.arrows()
    assert loaded.label_position == pytest.approx(0.2)
    assert loaded_plain.label_position == 0.5
    assert (label_center(loaded) - expected_center(loaded)).manhattanLength() < 1
    assert not covered_by_box(other.scene, loaded)
    assert plain.text == loaded_plain.text


def test_files_without_label_positions_still_open(scene):
    document.load_dict(scene, {
        "format": "diagram-editor", "version": 1,
        "boxes": [
            {"id": "a", "name": "a", "x": 0, "y": 0},
            {"id": "b", "name": "b", "x": 400, "y": 0},
        ],
        "arrows": [{"source": "a", "target": "b", "label": "x"}],
    })
    assert scene.arrows()[0].label_position == 0.5


@pytest.mark.parametrize("bad", [1.5, -0.1, "middle", True])
def test_bad_label_positions_are_rejected(scene, bad):
    with pytest.raises(DiagramFileError, match="label position"):
        document.load_dict(scene, {
            "format": "diagram-editor", "version": 1,
            "boxes": [
                {"id": "a", "name": "a", "x": 0, "y": 0},
                {"id": "b", "name": "b", "x": 400, "y": 0},
            ],
            "arrows": [{"source": "a", "target": "b", "label": "x", "label_position": bad}],
        })


def test_unlabelled_arrow_behind_a_box_does_not_get_in_the_way(window):
    scene = window.scene
    origin = window.view.visible_center() + QPointF(0, -220)
    dispatch, notify, carrier = (
        scene.add_box(origin + QPointF(0, y), name) for y, name in
        ((0, "Warehouse Dispatch"), (220, "Notification Service"), (440, "Carrier Gateway"))
    )
    arrow = scene.add_arrow(dispatch, carrier)
    assert not arrow.label.isVisible()
    start = notify.pos()
    drag(window, start, start + QPointF(250, 0))
    assert notify.pos() == start + QPointF(250, 0)


def test_two_way_pair_labels_moved_along_stay_on_their_own_side(scene):
    a = scene.add_box(QPointF(0, 0), "Order API")
    b = scene.add_box(QPointF(500, 0), "Inventory Service")
    there = scene.add_arrow(a, b, "reserve stock")
    back = scene.add_arrow(b, a, "stock.reserved")
    scene.move_label(there, 0.25)
    scene.move_label(back, 0.75)
    # Both labels now sit near the same end of the pair, one on each side.
    assert label_center(there).x() == pytest.approx(label_center(back).x(), abs=1)
    assert label_center(there).y() > 0 > label_center(back).y()
    assert not there.label.sceneBoundingRect().intersects(back.label.sceneBoundingRect())


def test_double_click_on_a_moved_label_still_edits_it(window):
    from conftest import double_click

    scene = window.scene
    origin = window.view.visible_center() + QPointF(0, -220)
    _, _, _, arrow = build_dispatch(scene, origin)
    scene.move_label(arrow, 0.2)
    double_click(window.view.viewport(), window.view.mapFromScene(label_center(arrow)))
    assert arrow.label.is_editing()
    QTest.keyClicks(window.view.viewport(), "book carrier pickup")
    QTest.keyClick(window.view.viewport(), Qt.Key_Return)
    assert arrow.text == "book carrier pickup"
    assert arrow.label_position == 0.2
    assert (label_center(arrow) - expected_center(arrow)).manhattanLength() < 1
