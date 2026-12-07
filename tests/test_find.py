from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from diagram_editor.app import READABLE_ZOOM


def add_services(scene, names):
    return [scene.add_box(QPointF(300 * i, 0), name) for i, name in enumerate(names)]


def open_find(window):
    window.find_action.trigger()
    assert window.find_bar.isVisible()
    return window.find_bar


def view_center(window):
    return window.view.visible_center()


def test_ctrl_f_opens_the_bar_with_focus(window):
    QTest.keyClick(window.view, Qt.Key_F, Qt.ControlModifier)
    assert window.find_bar.isVisible()
    assert window.find_bar.edit.hasFocus()


def test_typing_outlines_matches_ignoring_case(window):
    boxes = add_services(window.scene, ["Payments", "orders", "pay-gateway", "auth"])
    bar = open_find(window)
    QTest.keyClicks(bar.edit, "PAY")
    assert [b.search_match for b in boxes] == [True, False, True, False]
    assert bar.count_label.text() == "1 of 2"
    QTest.keyClicks(bar.edit, "x")
    assert not any(b.search_match for b in boxes)
    assert bar.count_label.text() == "No match"


def test_typing_selects_and_centres_the_best_match(window):
    scene = window.scene
    a, b, c = add_services(scene, ["legacy-payments", "payments", "auth"])
    bar = open_find(window)
    QTest.keyClicks(bar.edit, "pay")
    assert bar.current is b
    assert scene.selected_boxes() == [b]
    assert view_center(window).x() - b.pos().x() < 1.0


def test_enter_and_shift_enter_step_through_matches(window):
    scene = window.scene
    a, b, c = add_services(scene, ["svc-a", "svc-b", "svc-c"])
    bar = open_find(window)
    QTest.keyClicks(bar.edit, "svc")
    assert bar.current is a
    QTest.keyClick(bar.edit, Qt.Key_Return)
    assert bar.current is b and scene.selected_boxes() == [b]
    QTest.keyClick(bar.edit, Qt.Key_Return)
    QTest.keyClick(bar.edit, Qt.Key_Return)
    assert bar.current is a
    QTest.keyClick(bar.edit, Qt.Key_Return, Qt.ShiftModifier)
    assert bar.current is c
    assert bar.count_label.text() == "3 of 3"


def test_zooms_in_only_when_too_small_to_read(window):
    a, b = add_services(window.scene, ["alpha", "beta"])
    bar = open_find(window)

    window.view.zoom_by(0.2)
    assert window.view.zoom() < READABLE_ZOOM
    QTest.keyClicks(bar.edit, "beta")
    assert window.view.zoom() == 1.0

    bar.edit.clear()
    window.view.zoom_by(0.8)
    zoom = window.view.zoom()
    assert zoom >= READABLE_ZOOM
    QTest.keyClicks(bar.edit, "alpha")
    assert window.view.zoom() == zoom


def test_search_leaves_boxes_and_undo_history_alone(window):
    scene = window.scene
    boxes = add_services(scene, ["one", "two"])
    positions = [b.pos() for b in boxes]
    index = scene.undo_stack.index()
    bar = open_find(window)
    QTest.keyClicks(bar.edit, "t")
    QTest.keyClick(bar.edit, Qt.Key_Return)
    assert [b.pos() for b in boxes] == positions
    assert scene.undo_stack.index() == index


def test_escape_closes_and_clears_outlines_but_keeps_selection(window):
    a, b = add_services(window.scene, ["alpha", "beta"])
    bar = open_find(window)
    QTest.keyClicks(bar.edit, "beta")
    QTest.keyClick(bar.edit, Qt.Key_Escape)
    assert not bar.isVisible()
    assert not a.search_match and not b.search_match
    assert window.scene.selected_boxes() == [b]
    assert window.view.hasFocus()


def test_outlines_follow_renames_and_deletes(window):
    scene = window.scene
    a, b = add_services(scene, ["alpha", "beta"])
    bar = open_find(window)
    QTest.keyClicks(bar.edit, "al")
    assert a.search_match
    scene.delete_selected()
    assert bar.matches == []
    scene.undo()
    assert bar.matches == [a]
    assert a.search_match


def test_new_diagram_drops_stale_matches(window):
    add_services(window.scene, ["alpha"])
    bar = open_find(window)
    QTest.keyClicks(bar.edit, "alpha")
    window.new_diagram()
    assert bar.matches == []
    assert bar.count_label.text() == "No match"
