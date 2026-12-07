import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from diagram_editor.scene import Mode


def vp_point(window, scene_pos: QPointF) -> QPoint:
    return window.view.mapFromScene(scene_pos)


def drag(window, start: QPointF, end: QPointF, modifier=Qt.NoModifier) -> None:
    viewport = window.view.viewport()
    a, b = vp_point(window, start), vp_point(window, end)
    QTest.mousePress(viewport, Qt.LeftButton, modifier, a)
    steps = 5
    for i in range(1, steps + 1):
        p = a + (b - a) * (i / steps)
        QTest.mouseMove(viewport, p)
    QTest.mouseRelease(viewport, Qt.LeftButton, modifier, b)


def test_double_click_canvas_creates_box_and_typing_names_it(window, qtbot):
    scene = window.scene
    viewport = window.view.viewport()
    pos = window.view.visible_center()
    QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, vp_point(window, pos))
    assert len(scene.boxes()) == 1
    box = scene.boxes()[0]
    assert box.label.is_editing()

    QTest.keyClicks(viewport, "auth-service")
    QTest.keyClick(viewport, Qt.Key_Return)
    assert box.name == "auth-service"
    assert not box.label.is_editing()


def test_double_click_box_renames_it(window):
    scene = window.scene
    box = scene.add_box(window.view.visible_center(), "old")
    viewport = window.view.viewport()
    QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, vp_point(window, box.pos()))
    assert len(scene.boxes()) == 1
    assert box.label.is_editing()
    QTest.keyClicks(viewport, "new")
    QTest.keyClick(viewport, Qt.Key_Escape)
    assert box.name == "new"
    assert not box.label.is_editing()


def test_delete_key_while_editing_edits_text_not_box(window):
    scene = window.scene
    box = scene.add_box(window.view.visible_center(), "abc", edit=True)
    viewport = window.view.viewport()
    QTest.keyClick(viewport, Qt.Key_End)
    QTest.keyClick(viewport, Qt.Key_Backspace)
    assert box.name == "ab"
    assert scene.boxes() == [box]
    QTest.keyClick(viewport, Qt.Key_Return)
    QTest.keyClick(viewport, Qt.Key_Delete)
    assert scene.boxes() == []


def test_dragging_a_box_moves_it_and_its_arrow(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-200, 0), "a")
    b = scene.add_box(center + QPointF(200, 0), "b")
    arrow = scene.add_arrow(a, b)
    _, end_before = arrow.endpoints()

    drag(window, b.pos(), b.pos() + QPointF(0, 150))
    assert abs(b.pos().y() - (center.y() + 150)) < 2
    _, end_after = arrow.endpoints()
    assert end_after.y() > end_before.y() + 50
    assert b.scene_rect().adjusted(-1, -1, 1, 1).contains(end_after)


def test_shift_drag_between_boxes_connects_them(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-200, 0), "a")
    b = scene.add_box(center + QPointF(200, 0), "b")
    drag(window, a.pos(), b.pos(), Qt.ShiftModifier)
    arrows = scene.arrows()
    assert len(arrows) == 1
    assert arrows[0].source is a and arrows[0].target is b
    assert a.pos() == center + QPointF(-200, 0)
    assert not any(type(i).__name__ == "QGraphicsLineItem" for i in scene.items())


def test_connect_mode_drag_connects_and_drop_on_canvas_does_nothing(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-200, 0), "a")
    b = scene.add_box(center + QPointF(200, 0), "b")
    window.connect_action.trigger()
    assert scene.mode == Mode.CONNECT

    drag(window, a.pos(), center + QPointF(0, 200))
    assert scene.arrows() == []
    drag(window, b.pos(), a.pos())
    assert [(x.source, x.target) for x in scene.arrows()] == [(b, a)]

    QTest.keyClick(window.view.viewport(), Qt.Key_Escape)
    assert scene.mode == Mode.SELECT
    assert window.select_action.isChecked()


def test_double_click_arrow_edits_its_label(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-200, 0), "api")
    b = scene.add_box(center + QPointF(200, 0), "orders")
    arrow = scene.add_arrow(a, b)
    viewport = window.view.viewport()

    QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, vp_point(window, center))
    assert len(scene.boxes()) == 2
    assert arrow.label.is_editing()
    QTest.keyClicks(viewport, "POST /orders")
    QTest.keyClick(viewport, Qt.Key_Return)
    assert arrow.text == "POST /orders"
    assert not arrow.label.is_editing()

    # Double-clicking the label text, away from the line itself, edits it again.
    label_rect = arrow.label.sceneBoundingRect()
    off_line = QPointF(label_rect.left() + 4, label_rect.top() + 3)
    assert not arrow.path().contains(off_line)
    QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, vp_point(window, off_line))
    assert arrow.label.is_editing()
    QTest.keyClicks(viewport, "order.created")
    QTest.keyClick(viewport, Qt.Key_Escape)
    assert arrow.text == "order.created"
    assert len(scene.boxes()) == 2


def test_label_moves_with_arrow_when_box_is_dragged(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-200, 0), "api")
    b = scene.add_box(center + QPointF(200, 0), "orders")
    arrow = scene.add_arrow(a, b, "POST /orders")
    drag(window, b.pos(), b.pos() + QPointF(0, 200))
    start, end = arrow.endpoints()
    mid = (start + end) / 2
    assert arrow.label.sceneBoundingRect().center().y() == pytest.approx(mid.y(), abs=0.5)
    assert arrow.label.sceneBoundingRect().center().x() == pytest.approx(mid.x(), abs=0.5)


def test_add_box_action_does_not_stack_boxes(window):
    first = window.add_box_in_view()
    window.view.setFocus()
    second = window.add_box_in_view()
    assert first.pos() != second.pos()
    assert second.label.is_editing()
    assert not first.label.is_editing()
