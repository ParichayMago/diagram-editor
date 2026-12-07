from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from diagram_editor.overview import OVERVIEW_MARGIN


def spread_out(scene, count=40):
    return [
        scene.add_box(QPointF(300 * (i % 10), 200 * (i // 10)), f"svc-{i}") for i in range(count)
    ]


def send(widget, kind, point, buttons=Qt.LeftButton):
    local = QPointF(point)
    event = QMouseEvent(
        kind, local, QPointF(widget.mapToGlobal(point)), Qt.LeftButton, buttons, Qt.NoModifier
    )
    QApplication.sendEvent(widget, event)


def test_overview_hidden_until_there_are_boxes(window):
    overview = window.view.overview
    assert not overview.isVisible()
    window.scene.add_box(QPointF(0, 0), "a")
    window.scene.changed.emit([])
    assert overview.isVisible()


def test_overview_sits_in_the_bottom_right_corner(window):
    spread_out(window.scene, 3)
    overview = window.view.overview
    viewport = window.view.viewport().geometry()
    assert overview.geometry().right() == viewport.right() - OVERVIEW_MARGIN
    assert overview.geometry().bottom() == viewport.bottom() - OVERVIEW_MARGIN


def test_toggle_hides_and_shows_overview(window):
    spread_out(window.scene, 3)
    window.overview_action.setChecked(False)
    assert not window.view.overview.isVisible()
    window.overview_action.setChecked(True)
    assert window.view.overview.isVisible()


def test_clicking_overview_pans_without_zooming(window):
    boxes = spread_out(window.scene)
    view, overview = window.view, window.view.overview
    view.zoom_by(2.0)
    zoom = view.zoom()
    target = boxes[39]
    scale, offset = overview._fit(overview._world())
    point = target.pos() * scale + offset
    send(overview, QEvent.MouseButtonPress, point.toPoint())
    center = view.visible_center()
    assert abs(center.x() - target.pos().x()) < 2 / scale
    assert abs(center.y() - target.pos().y()) < 2 / scale
    assert view.zoom() == zoom


def test_dragging_in_overview_keeps_panning(window):
    boxes = spread_out(window.scene)
    view, overview = window.view, window.view.overview
    view.zoom_by(2.0)
    scale, offset = overview._fit(overview._world())
    start = (boxes[0].pos() * scale + offset).toPoint()
    end = (boxes[9].pos() * scale + offset).toPoint()
    send(overview, QEvent.MouseButtonPress, start)
    send(overview, QEvent.MouseMove, end)
    assert abs(view.visible_center().x() - boxes[9].pos().x()) < 2 / scale


def test_overview_does_not_touch_the_diagram(window):
    boxes = spread_out(window.scene)
    window.scene.clearSelection()
    positions = [b.pos() for b in boxes]
    index = window.scene.undo_stack.index()
    overview = window.view.overview
    send(overview, QEvent.MouseButtonPress, QPointF(100, 70).toPoint())
    assert [b.pos() for b in boxes] == positions
    assert window.scene.undo_stack.index() == index
    assert window.scene.selected_boxes() == []


def test_overview_paints_after_finding_a_box(window):
    from PySide6.QtTest import QTest

    spread_out(window.scene)
    window.find_action.trigger()
    QTest.keyClicks(window.find_bar.edit, "svc-3")
    pixmap = window.view.overview.grab()
    assert not pixmap.isNull()
