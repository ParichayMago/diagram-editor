from PySide6.QtCore import QPointF, QRectF

from diagram_editor.items import BOX_MIN_WIDTH, boundary_point


def on_border(rect: QRectF, point: QPointF, tol: float = 0.5) -> bool:
    inside = rect.adjusted(-tol, -tol, tol, tol).contains(point)
    near_edge = (
        abs(point.x() - rect.left()) < tol
        or abs(point.x() - rect.right()) < tol
        or abs(point.y() - rect.top()) < tol
        or abs(point.y() - rect.bottom()) < tol
    )
    return inside and near_edge


def test_boundary_point_hits_the_nearest_edge():
    rect = QRectF(-50, -20, 100, 40)
    assert boundary_point(rect, QPointF(500, 0)) == QPointF(50, 0)
    assert boundary_point(rect, QPointF(0, -500)) == QPointF(0, -20)
    corner = boundary_point(rect, QPointF(100, 100))
    assert corner == QPointF(20, 20)


def test_box_has_name_and_grows_to_fit_it(scene):
    box = scene.add_box(QPointF(0, 0), "orders-service")
    assert box.name == "orders-service"
    width_before = box.rect().width()
    box.name = "a much longer name for the payments reconciliation service"
    assert box.rect().width() > max(width_before, BOX_MIN_WIDTH)
    assert box.rect().contains(box.label.mapRectToParent(box.label.boundingRect()))


def test_arrow_stays_attached_when_either_box_moves(scene):
    a = scene.add_box(QPointF(0, 0), "api")
    b = scene.add_box(QPointF(400, 0), "db")
    arrow = scene.add_arrow(a, b)
    assert arrow is not None

    for box, new_pos in ((a, QPointF(-300, 250)), (b, QPointF(200, -400))):
        box.setPos(new_pos)
        start, end = arrow.endpoints()
        assert on_border(a.scene_rect(), start)
        assert on_border(b.scene_rect(), end)
        path_rect = arrow.path().boundingRect()
        assert path_rect.adjusted(-1, -1, 1, 1).contains(start)
        assert path_rect.adjusted(-1, -1, 1, 1).contains(end)


def test_arrow_follows_box_resize(scene):
    a = scene.add_box(QPointF(0, 0), "api")
    b = scene.add_box(QPointF(600, 0), "db")
    arrow = scene.add_arrow(a, b)
    a.name = "api gateway with a very long descriptive name"
    start, _ = arrow.endpoints()
    assert on_border(a.scene_rect(), start)
    assert arrow.path().boundingRect().left() >= a.scene_rect().right() - 1


def test_no_self_or_duplicate_arrows(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(300, 0), "b")
    assert scene.add_arrow(a, a) is None
    assert scene.add_arrow(a, b) is not None
    assert scene.add_arrow(a, b) is None
    assert scene.add_arrow(b, a) is not None
    assert len(scene.arrows()) == 2


def test_deleting_a_box_removes_its_arrows(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(300, 0), "b")
    c = scene.add_box(QPointF(600, 0), "c")
    scene.add_arrow(a, b)
    keep = scene.add_arrow(c, a)
    scene.add_arrow(b, c)
    scene.clearSelection()
    b.setSelected(True)
    scene.delete_selected()
    assert set(scene.boxes()) == {a, c}
    assert scene.arrows() == [keep]
    assert a.arrows == [keep] and c.arrows == [keep]


def test_overlapping_boxes_hide_the_arrow(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(300, 0), "b")
    arrow = scene.add_arrow(a, b, "order.created")
    b.setPos(10, 5)
    assert arrow.path().isEmpty()
    assert not arrow.label.isVisible()
    b.setPos(300, 0)
    assert not arrow.path().isEmpty()
    assert arrow.label.isVisible()


def test_arrow_label_stays_at_midpoint_and_is_clickable(scene):
    a = scene.add_box(QPointF(0, 0), "api")
    b = scene.add_box(QPointF(400, 0), "orders")
    arrow = scene.add_arrow(a, b, "POST /orders")
    assert arrow.text == "POST /orders"
    for box, pos in ((a, QPointF(-250, 300)), (b, QPointF(500, -200))):
        box.setPos(pos)
        start, end = arrow.endpoints()
        label_rect = arrow.label.sceneBoundingRect()
        assert (label_rect.center() - (start + end) / 2).manhattanLength() < 1
        assert arrow.boundingRect().contains(label_rect)
        assert arrow.shape().contains(label_rect.topLeft() + QPointF(2, 2))
        assert arrow.shape().contains(label_rect.center())

    arrow.text = "a considerably longer label for the order events topic"
    start, end = arrow.endpoints()
    label_rect = arrow.label.sceneBoundingRect()
    assert (label_rect.center() - (start + end) / 2).manhattanLength() < 1
    assert arrow.boundingRect().contains(label_rect)
