import pytest
from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtTest import QTest

from diagram_editor import document
from diagram_editor.items import ARROW_PAIR_OFFSET

from conftest import double_click


def line_points(arrow, samples=50):
    start, end = arrow.endpoints()
    return [start + (end - start) * (i / samples) for i in range(samples + 1)]


def distance_between_parallel(a, b):
    """Perpendicular distance between two arrows' lines."""
    a_start, a_end = a.endpoints()
    b_start, _ = b.endpoints()
    line = QLineF(a_start, a_end)
    normal = QPointF(-line.dy(), line.dx()) / line.length()
    diff = b_start - a_start
    return abs(diff.x() * normal.x() + diff.y() * normal.y())


def on_border(rect, point, tol=0.5):
    return rect.adjusted(-tol, -tol, tol, tol).contains(point) and not rect.adjusted(
        tol, tol, -tol, -tol
    ).contains(point)


LAYOUTS = {
    "side by side": QPointF(400, 0),
    "stacked": QPointF(0, 250),
    "diagonal": QPointF(350, 260),
    "steep": QPointF(60, 300),
}


@pytest.mark.parametrize("where", LAYOUTS.values(), ids=LAYOUTS.keys())
def test_two_way_arrows_are_drawn_apart_with_readable_labels(scene, where):
    api = scene.add_box(QPointF(0, 0), "Order API")
    inventory = scene.add_box(where, "Inventory Service")
    there = scene.add_arrow(api, inventory, "reserve stock")
    back = scene.add_arrow(inventory, api, "stock.reserved")

    for arrow in (there, back):
        start, end = arrow.endpoints()
        assert on_border(arrow.source.scene_rect(), start)
        assert on_border(arrow.target.scene_rect(), end)

    assert distance_between_parallel(there, back) == pytest.approx(2 * ARROW_PAIR_OFFSET, abs=0.1)

    there_label = there.label.sceneBoundingRect()
    back_label = back.label.sceneBoundingRect()
    assert not there_label.intersects(back_label)
    # Neither label covers the other arrow's line.
    assert not any(there_label.contains(p) for p in line_points(back))
    assert not any(back_label.contains(p) for p in line_points(there))

    # Clicking a label or the middle of a line finds that arrow, not its partner.
    for arrow, label in ((there, there_label), (back, back_label)):
        assert scene.arrow_at(label.center()) is arrow
        start, end = arrow.endpoints()
        quarter = start + (end - start) * 0.25
        assert scene.arrow_at(quarter) is arrow


def test_single_arrow_stays_on_the_centre_line(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(400, 0), "b")
    arrow = scene.add_arrow(a, b, "x")
    start, end = arrow.endpoints()
    assert start.y() == pytest.approx(0) and end.y() == pytest.approx(0)


def test_pair_separates_when_formed_and_rejoins_when_broken(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(400, 0), "b")
    there = scene.add_arrow(a, b, "there")
    assert there.endpoints()[0].y() == pytest.approx(0)

    back = scene.add_arrow(b, a, "back")
    assert there.endpoints()[0].y() == pytest.approx(ARROW_PAIR_OFFSET)
    assert back.endpoints()[0].y() == pytest.approx(-ARROW_PAIR_OFFSET)

    scene.remove_arrow(back)
    assert there.endpoints()[0].y() == pytest.approx(0)
    assert there.label.sceneBoundingRect().center().y() == pytest.approx(0, abs=0.5)


def test_pair_stays_apart_while_boxes_move(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(400, 0), "b")
    there = scene.add_arrow(a, b)
    back = scene.add_arrow(b, a)
    for box, pos in ((b, QPointF(100, 300)), (a, QPointF(-300, -50))):
        box.setPos(pos)
        assert distance_between_parallel(there, back) == pytest.approx(2 * ARROW_PAIR_OFFSET, abs=0.1)


def test_pair_round_trips_through_a_file(window, make_window, tmp_path):
    scene = window.scene
    a = scene.add_box(QPointF(0, 0), "Order API")
    b = scene.add_box(QPointF(400, 0), "Inventory Service")
    scene.add_arrow(a, b, "reserve stock")
    scene.add_arrow(b, a, "stock.reserved")
    path = tmp_path / "pair.json"
    document.save_file(scene, path)

    other = make_window()
    assert other.load(path)
    there, back = other.scene.arrows()
    assert distance_between_parallel(there, back) == pytest.approx(2 * ARROW_PAIR_OFFSET, abs=0.1)
    assert not there.label.sceneBoundingRect().intersects(back.label.sceneBoundingRect())


def test_double_click_edits_each_label_of_a_pair(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-200, 0), "Order API")
    b = scene.add_box(center + QPointF(200, 0), "Inventory Service")
    there = scene.add_arrow(a, b, "reserve stock")
    back = scene.add_arrow(b, a, "stock.reserved")
    viewport = window.view.viewport()

    for arrow, new_text in ((there, "reserve"), (back, "reserved")):
        target = window.view.mapFromScene(arrow.label.sceneBoundingRect().center())
        double_click(viewport, target)
        assert arrow.label.is_editing()
        QTest.keyClicks(viewport, new_text)
        QTest.keyClick(viewport, Qt.Key_Return)

    assert (there.text, back.text) == ("reserve", "reserved")
    assert len(scene.boxes()) == 2
