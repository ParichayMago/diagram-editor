import json

import pytest
from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtTest import QTest

from diagram_editor import document
from diagram_editor.items import ARROW_PAIR_OFFSET

from test_interaction import drag


def build_checkout(window):
    scene = window.scene
    c = window.view.visible_center()
    checkout = scene.add_box(c + QPointF(-250, -150), "Checkout")
    fraud = scene.add_box(c + QPointF(-250, 150), "Fraud Check")
    audit = scene.add_box(c + QPointF(250, 150), "Audit Log")
    other = scene.add_arrow(fraud, audit, "payment.scored")
    arrow = scene.add_arrow(checkout, fraud, "score payment")
    scene.move_label(arrow, 0.7)
    scene.clearSelection()
    return checkout, fraud, audit, arrow, other


def grip(arrow, end):
    """A point on the arrowhead or tail, a little way in from the box edge."""
    start, tip = arrow.endpoints()
    line = QLineF(start, tip)
    unit = QPointF(line.dx(), line.dy()) / line.length()
    return tip - unit * 6 if end == "target" else start + unit * 6


def vp(window, point):
    return window.view.mapFromScene(point)


def test_dragging_the_head_onto_another_box_retargets_the_arrow(window):
    scene = window.scene
    checkout, fraud, audit, arrow, _ = build_checkout(window)
    order_before = scene.arrows()
    steps = scene.undo_stack.count()

    drag(window, grip(arrow, "target"), audit.pos())

    assert arrow.source is checkout and arrow.target is audit
    assert arrow.text == "score payment" and arrow.label_position == 0.7
    assert scene.arrows() == order_before
    assert arrow in audit.arrows and arrow not in fraud.arrows
    _, tip = arrow.endpoints()
    assert audit.scene_rect().adjusted(-1, -1, 1, 1).contains(tip)
    start, end = arrow.endpoints()
    label_center = arrow.label.sceneBoundingRect().center()
    assert (label_center - (start + (end - start) * 0.7)).manhattanLength() < 1
    assert scene.undo_stack.count() == steps + 1
    assert window.undo_action.text() == "&Undo Reconnect arrow to “Audit Log”"
    assert {b.name: b.pos() for b in scene.boxes()} == {
        "Checkout": checkout.pos(), "Fraud Check": fraud.pos(), "Audit Log": audit.pos(),
    }

    # It now follows Audit Log, not Fraud Check.
    scene.move_boxes({audit: audit.pos() + QPointF(100, 100)})
    _, tip = arrow.endpoints()
    assert audit.scene_rect().adjusted(-1, -1, 1, 1).contains(tip)


def test_dragging_the_tail_moves_the_start(window):
    scene = window.scene
    checkout, fraud, audit, arrow, _ = build_checkout(window)
    drag(window, grip(arrow, "source"), audit.pos())
    assert arrow.source is audit and arrow.target is fraud
    assert arrow.text == "score payment"
    assert arrow not in checkout.arrows


def test_reconnecting_undoes_and_redoes_and_is_saved(window, tmp_path):
    scene = window.scene
    checkout, fraud, audit, arrow, _ = build_checkout(window)
    before = document.to_dict(scene)
    assert scene.reconnect_arrow(arrow, "target", audit)
    after = document.to_dict(scene)
    scene.undo()
    assert document.to_dict(scene) == before
    assert arrow.target is fraud and arrow in fraud.arrows and arrow not in audit.arrows
    _, tip = arrow.endpoints()
    assert fraud.scene_rect().adjusted(-1, -1, 1, 1).contains(tip)
    scene.redo()
    assert document.to_dict(scene) == after

    path = tmp_path / "checkout.json"
    document.save_file(scene, path)
    entry = json.loads(path.read_text())["arrows"][1]
    assert entry == {
        "source": checkout.box_id, "target": audit.box_id,
        "label": "score payment", "label_position": 0.7,
    }


def test_preview_follows_the_pointer_and_highlights_the_box(window):
    scene = window.scene
    checkout, fraud, audit, arrow, _ = build_checkout(window)
    viewport = window.view.viewport()
    QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, vp(window, grip(arrow, "target")))
    empty = window.view.visible_center() + QPointF(0, 260)
    QTest.mouseMove(viewport, vp(window, empty))
    assert arrow.is_reconnecting()
    _, tip = arrow.endpoints()
    assert (tip - empty).manhattanLength() < 2
    assert not audit._drop_highlight and not fraud._drop_highlight

    QTest.mouseMove(viewport, vp(window, audit.pos()))
    assert audit._drop_highlight
    _, tip = arrow.endpoints()
    assert audit.scene_rect().adjusted(-1, -1, 1, 1).contains(tip)
    assert arrow.target is fraud  # nothing changes until the drop

    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, vp(window, audit.pos()))
    assert not audit._drop_highlight and not arrow.is_reconnecting()
    assert arrow.target is audit


def test_dropping_on_empty_canvas_puts_the_arrow_back(window):
    scene = window.scene
    checkout, fraud, audit, arrow, _ = build_checkout(window)
    before = document.to_dict(scene)
    points_before = arrow.endpoints()
    steps = scene.undo_stack.count()
    drag(window, grip(arrow, "target"), window.view.visible_center() + QPointF(0, 260))
    assert document.to_dict(scene) == before
    assert arrow.endpoints() == points_before
    assert scene.undo_stack.count() == steps
    assert len(scene.boxes()) == 3


def test_escape_cancels_a_drag(window):
    scene = window.scene
    checkout, fraud, audit, arrow, _ = build_checkout(window)
    viewport = window.view.viewport()
    QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, vp(window, grip(arrow, "target")))
    QTest.mouseMove(viewport, vp(window, audit.pos()))
    QTest.keyClick(viewport, Qt.Key_Escape)
    assert not arrow.is_reconnecting() and not audit._drop_highlight
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, vp(window, audit.pos()))
    assert arrow.target is fraud


def test_refused_drops_explain_why_and_change_nothing(window):
    scene = window.scene
    checkout, fraud, audit, arrow, other = build_checkout(window)
    notices = []
    scene.notice.connect(notices.append)
    before = document.to_dict(scene)

    # Head onto the box it starts from.
    drag(window, grip(arrow, "target"), checkout.pos())
    assert arrow.target is fraud
    # Fraud Check → Audit Log's head onto Fraud Check would be a loop too.
    drag(window, grip(other, "target"), fraud.pos())
    assert other.target is audit
    assert document.to_dict(scene) == before
    # Once Checkout → Audit Log exists, pointing Checkout → Fraud Check there
    # would duplicate it.
    scene.add_arrow(checkout, audit, "order.placed")
    before = document.to_dict(scene)
    drag(window, grip(arrow, "target"), audit.pos())
    assert arrow.target is fraud
    assert document.to_dict(scene) == before
    assert not scene.reconnect_arrow(arrow, "target", audit)
    assert notices == [
        "An arrow can't start and end at the same box.",
        "An arrow can't start and end at the same box.",
        "There is already an arrow from Checkout to Audit Log.",
    ]
    assert window.statusBar().currentMessage() == notices[-1]
    # Refused targets are never highlighted while dragging.
    viewport = window.view.viewport()
    QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, vp(window, grip(arrow, "target")))
    QTest.mouseMove(viewport, vp(window, checkout.pos()))
    assert not checkout._drop_highlight
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, vp(window, checkout.pos()))


def test_dropping_back_on_the_same_box_is_not_an_edit(window):
    scene = window.scene
    _, fraud, _, arrow, _ = build_checkout(window)
    steps = scene.undo_stack.count()
    drag(window, grip(arrow, "target"), fraud.pos())
    assert arrow.target is fraud and scene.undo_stack.count() == steps


def test_grabbing_the_middle_only_selects(window):
    scene = window.scene
    _, fraud, audit, arrow, _ = build_checkout(window)
    start, end = arrow.endpoints()
    middle = start + (end - start) * 0.3
    steps = scene.undo_stack.count()
    drag(window, middle, audit.pos())
    assert arrow.isSelected() and arrow.target is fraud
    assert scene.undo_stack.count() == steps


def test_reconnecting_into_or_out_of_a_two_way_pair_redraws_both(window):
    scene = window.scene
    checkout, fraud, audit, arrow, _ = build_checkout(window)
    other = scene.add_arrow(checkout, audit, "order.placed")
    back = scene.add_arrow(audit, checkout, "audit.ok")
    # other (Checkout → Audit Log) and back form a pair.
    assert other.endpoints()[0] != QLineF(checkout.pos(), audit.pos()).p1()
    scene.reconnect_arrow(back, "source", fraud)
    # The pair is broken: other goes straight between the centres again.
    start, end = other.endpoints()
    centre_line = QLineF(checkout.pos(), audit.pos())
    normal = QPointF(-centre_line.dy(), centre_line.dx()) / centre_line.length()
    offset = (start - checkout.pos()).x() * normal.x() + (start - checkout.pos()).y() * normal.y()
    assert offset == pytest.approx(0, abs=0.1)
    # And back, now Fraud Check → Checkout, pairs with arrow (Checkout → Fraud Check).
    start, _ = arrow.endpoints()
    centre_line = QLineF(checkout.pos(), fraud.pos())
    normal = QPointF(-centre_line.dy(), centre_line.dx()) / centre_line.length()
    offset = (start - checkout.pos()).x() * normal.x() + (start - checkout.pos()).y() * normal.y()
    assert offset == pytest.approx(ARROW_PAIR_OFFSET, abs=0.1)
    scene.undo()
    start, _ = arrow.endpoints()
    offset = (start - checkout.pos()).x() * normal.x() + (start - checkout.pos()).y() * normal.y()
    assert offset == pytest.approx(0, abs=0.1)


def test_selected_arrow_shows_end_handles(window):
    _, _, _, arrow, _ = build_checkout(window)
    arrow.setSelected(True)
    start, end = arrow.endpoints()
    for point in (start, end):
        assert arrow.boundingRect().contains(point + QPointF(4, 4))
