import random

import pytest
from PySide6.QtCore import QPointF, QRectF

from diagram_editor.layout import _segment_hits, layered_layout

NAMES = {
    "gateway": "API Gateway",
    "orders": "Order Service",
    "cart": "Cart Service",
    "payments": "Payment Service",
    "fraud": "Fraud Check",
    "ledger": "Ledger",
    "fulfil": "Fulfilment Service",
    "warehouse": "Warehouse",
    "shipping": "Shipping",
    "inventory": "Inventory Service",
    "events": "order-events",
}
FLOWS = [
    ("gateway", "orders", "POST /orders"),
    ("gateway", "cart", ""),
    ("cart", "orders", ""),
    ("orders", "payments", "charge"),
    ("payments", "fraud", "score"),
    ("fraud", "payments", ""),
    ("payments", "ledger", ""),
    ("orders", "events", "order.created"),
    ("events", "fulfil", ""),
    ("fulfil", "warehouse", "pick"),
    ("fulfil", "shipping", ""),
    ("warehouse", "inventory", "reserve"),
    ("orders", "inventory", "check stock"),
    ("payments", "events", "payment.done"),
]


def order_diagram(scene):
    boxes = {}
    rng = random.Random(3)
    for key, name in NAMES.items():
        boxes[key] = scene.add_box(QPointF(rng.uniform(-80, 80), rng.uniform(-80, 80)), name)
    for source, target, label in FLOWS:
        scene.add_arrow(boxes[source], boxes[target], label)
    scene.add_region([boxes[k] for k in ("gateway", "cart", "orders")], "Orders team")
    scene.add_region([boxes[k] for k in ("payments", "fraud", "ledger")], "Payments team")
    scene.add_region([boxes[k] for k in ("fulfil", "warehouse", "shipping")], "Fulfilment team")
    return boxes


def strays(scene):
    """(region, box) for every box that lies in a frame it doesn't belong to."""
    return [
        (region.name, box.name)
        for region in scene.regions()
        for box in scene.boxes()
        if box not in region.members and region.frame().intersects(box.scene_rect())
    ]


def crossed_frames(scene):
    """Pairs of regions whose frames overlap though neither lies inside the other."""
    found = []
    regions = scene.regions()
    for i, a in enumerate(regions):
        for b in regions[i + 1:]:
            if a.frame().intersects(b.frame()):
                x, y = set(a.members), set(b.members)
                if not (x <= y or y <= x):
                    found.append((a.name, b.name))
    return found


def assert_tidy(scene):
    assert strays(scene) == []
    assert crossed_frames(scene) == []
    rects = [box.scene_rect() for box in scene.boxes()]
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            assert not a.intersects(b)
    for region in scene.regions():
        for box in region.members:
            assert region.frame().contains(box.scene_rect())
    for arrow in scene.arrows():
        route = arrow._route()
        assert route is not None
        for box in scene.boxes():
            if box is arrow.source or box is arrow.target:
                continue
            r = box.scene_rect()
            for a, b in zip(route, route[1:]):
                assert not _segment_hits(
                    (a.x(), a.y()), (b.x(), b.y()), r.left(), r.top(), r.right(), r.bottom()
                ), (arrow.source.name, arrow.target.name, box.name)


def test_layout_is_needed_to_start_with(scene):
    order_diagram(scene)
    assert strays(scene)


@pytest.mark.parametrize("direction", ["left-to-right", "top-to-bottom"])
def test_each_team_stays_together_in_its_own_frame(scene, direction):
    boxes = order_diagram(scene)
    scene.auto_layout(direction)
    assert_tidy(scene)
    for region in scene.regions():
        assert {b.name for b in region.members} <= {b.name for b in boxes.values()}
    # Boxes of no team sit outside every frame.
    for key in ("events", "inventory"):
        assert not any(r.frame().intersects(boxes[key].scene_rect()) for r in scene.regions())


def test_no_frame_covers_another_regions_name(scene):
    order_diagram(scene)
    scene.auto_layout()
    for region in scene.regions():
        title = region.label.sceneBoundingRect()
        for other in scene.regions():
            if other is not region:
                assert not other.frame().intersects(title)
        for box in scene.boxes():
            assert not box.scene_rect().intersects(title)


def test_the_flow_still_runs_from_team_to_team(scene):
    boxes = order_diagram(scene)
    scene.auto_layout()
    orders, payments, fulfil = scene.regions()
    assert orders.frame().center().x() < payments.frame().center().x()
    assert boxes["gateway"].pos().x() < boxes["orders"].pos().x()


def test_laying_out_again_changes_nothing(scene):
    boxes = order_diagram(scene)
    scene.auto_layout()
    first = {k: (b.pos().x(), b.pos().y()) for k, b in boxes.items()}
    scene.auto_layout()
    assert {k: (b.pos().x(), b.pos().y()) for k, b in boxes.items()} == first


def test_layout_with_regions_is_one_undo_step(scene):
    boxes = order_diagram(scene)
    before = {k: (b.pos().x(), b.pos().y()) for k, b in boxes.items()}
    frames = [r.frame() for r in scene.regions()]
    depth = scene.undo_stack.index()
    scene.auto_layout()
    assert scene.undo_stack.index() == depth + 1
    scene.undo()
    assert {k: (b.pos().x(), b.pos().y()) for k, b in boxes.items()} == before
    assert [r.frame() for r in scene.regions()] == frames


def random_diagram(scene, seed, count=60, teams=4, nested=False):
    rng = random.Random(seed)
    boxes = [
        scene.add_box(QPointF(rng.uniform(-300, 300), rng.uniform(-300, 300)), f"service {i}")
        for i in range(count)
    ]
    for i in range(1, count):
        scene.add_arrow(boxes[rng.randrange(0, i)], boxes[i], "call" if rng.random() < 0.3 else "")
    for _ in range(count // 2):
        a, b = rng.sample(boxes, 2)
        scene.add_arrow(a, b)
    pool = boxes[:]
    rng.shuffle(pool)
    size = count // (teams + 2)
    groups = [pool[i * size:(i + 1) * size] for i in range(teams)]
    for i, group in enumerate(groups):
        scene.add_region(group, f"Team {i}")
    if nested:
        scene.add_region(groups[0] + groups[1], "Zone A")
        scene.add_region(groups[0][: size // 2], "Squad")
        scene.add_region(groups[2][:1], "Solo")
    return boxes


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
@pytest.mark.parametrize("direction", ["left-to-right", "top-to-bottom"])
def test_sixty_boxes_in_four_teams(scene, seed, direction):
    random_diagram(scene, seed)
    assert len(strays(scene)) > 20
    scene.auto_layout(direction)
    assert_tidy(scene)


@pytest.mark.parametrize("seed", range(10, 16))
def test_nested_regions_sit_inside_their_outer_region_and_nothing_else_does(scene, seed):
    random_diagram(scene, seed, count=50, nested=True)
    scene.auto_layout()
    assert_tidy(scene)
    by_name = {r.name: r for r in scene.regions()}
    assert by_name["Zone A"].frame().contains(by_name["Team 0"].frame())
    assert by_name["Zone A"].frame().contains(by_name["Team 1"].frame())
    assert by_name["Team 0"].frame().contains(by_name["Squad"].frame())
    assert not by_name["Zone A"].frame().intersects(by_name["Team 2"].frame())


def test_a_long_region_name_widens_the_frame_and_still_clears_its_neighbours(scene):
    boxes = order_diagram(scene)
    scene.regions()[1].name = "Payments and risk team, who own everything about taking money"
    scene.auto_layout()
    assert_tidy(scene)
    assert scene.regions()[1].frame().width() > 400


def test_a_wide_inner_frame_stays_inside_its_outer_frame(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(0, 300), "b")
    inner = scene.add_region([a], "An inner region with a name much wider than its single box")
    outer = scene.add_region([a, b], "outer")
    assert outer.frame().contains(inner.frame())
    c = scene.add_box(QPointF(900, 0), "c")
    scene.add_arrow(a, c)
    scene.auto_layout()
    assert outer.frame().contains(inner.frame())
    assert strays(scene) == []


def test_arrows_between_teams_do_not_cross_other_boxes(scene):
    order_diagram(scene)
    scene.auto_layout("top-to-bottom")
    assert_tidy(scene)


def test_regions_that_cross_do_not_stop_the_rest_being_kept_together(scene):
    boxes = order_diagram(scene)
    # Shares a box with each of two teams and holds a box of neither.
    cross = scene.add_region([boxes["cart"], boxes["fraud"]], "Cross-team guild")
    scene.auto_layout()
    kept = [r for r in scene.regions() if r is not cross]
    for region in kept:
        assert [box for box in scene.boxes()
                if box not in region.members and region.frame().intersects(box.scene_rect())] == []
    rects = [box.scene_rect() for box in scene.boxes()]
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            assert not a.intersects(b)


def test_two_regions_with_the_same_boxes_share_their_place(scene):
    boxes = order_diagram(scene)
    twin = scene.add_region([boxes["gateway"], boxes["cart"], boxes["orders"]], "Same people")
    scene.auto_layout()
    assert twin.frame() == scene.regions()[0].frame()
    assert strays(scene) == []


def test_a_region_around_a_single_box(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(1, 1), "b")
    scene.add_arrow(a, b)
    region = scene.add_region([a], "solo")
    scene.auto_layout()
    assert not region.frame().intersects(b.scene_rect())
    assert region.frame().contains(a.scene_rect())


def test_boxes_with_no_arrows_are_kept_in_their_region(scene):
    boxes = [scene.add_box(QPointF(i * 10, i * 10), f"b{i}") for i in range(8)]
    region = scene.add_region(boxes[:3], "three")
    scene.auto_layout()
    assert strays(scene) == []
    assert all(region.frame().contains(b.scene_rect()) for b in boxes[:3])


def test_one_pinned_box_in_a_region_stays_and_the_frame_is_built_around_it(scene):
    boxes = order_diagram(scene)
    scene.set_pinned([boxes["payments"]], True)
    boxes["payments"].setPos(2500, -1200)
    scene.auto_layout()
    assert (boxes["payments"].pos().x(), boxes["payments"].pos().y()) == (2500.0, -1200.0)
    assert_tidy(scene)


def test_pinned_boxes_in_different_regions_and_outside_any(scene):
    boxes = order_diagram(scene)
    for key, at in (("orders", (-3000, 0)), ("shipping", (3000, 500)), ("events", (0, 2500))):
        boxes[key].setPos(*at)
    scene.set_pinned([boxes["orders"], boxes["shipping"], boxes["events"]], True)
    scene.auto_layout("top-to-bottom")
    assert (boxes["orders"].pos().x(), boxes["orders"].pos().y()) == (-3000.0, 0.0)
    assert (boxes["shipping"].pos().x(), boxes["shipping"].pos().y()) == (3000.0, 500.0)
    assert (boxes["events"].pos().x(), boxes["events"].pos().y()) == (0.0, 2500.0)
    assert_tidy(scene)


def test_the_layout_without_regions_is_unchanged(scene):
    order = order_diagram(scene)
    for region in scene.regions():
        scene.remove_from_regions(region.members)
    assert scene.regions() == []
    scene.auto_layout()
    first = {k: (b.pos().x(), b.pos().y()) for k, b in order.items()}
    # Same as a diagram that never had regions.
    other = type(scene)()
    again = {}
    rng = random.Random(3)
    for key, name in NAMES.items():
        again[key] = other.add_box(QPointF(rng.uniform(-80, 80), rng.uniform(-80, 80)), name)
    for source, target, label in FLOWS:
        other.add_arrow(again[source], again[target], label)
    other.auto_layout()
    assert {k: (b.pos().x(), b.pos().y()) for k, b in again.items()} == first


def test_layered_layout_keeps_region_boxes_together():
    sizes = [(120.0, 50.0)] * 8
    arrows = [(0, 4), (1, 5), (2, 6), (3, 7), (0, 1), (4, 5)]
    regions = [([0, 1, 2, 3], 22.0, 50.0, 100.0, 16.0, 32.0)]
    result = layered_layout(sizes, arrows, regions=regions)
    xs = [result.centers[i][0] for i in range(4)]
    ys = [result.centers[i][1] for i in range(4)]
    left, right = min(xs) - 60 - 22, max(xs) + 60 + 22
    top, bottom = min(ys) - 25 - 50, max(ys) + 25 + 22
    for i in range(4, 8):
        x, y = result.centers[i]
        assert not (left < x + 60 and x - 60 < right and top < y + 25 and y - 25 < bottom)


def test_a_big_diagram_with_many_regions_is_laid_out_in_reasonable_time(scene):
    import time

    random_diagram(scene, 5, count=200, teams=8)
    started = time.time()
    scene.auto_layout()
    assert time.time() - started < 20
    assert strays(scene) == []
    assert crossed_frames(scene) == []


STOREFRONT = ["Web Storefront", "Order API", "Cart Service", "Inventory Service", "order-events", "Payments"]


def storefront(scene, names=STOREFRONT, replies=True):
    """A region that holds the entry point of the diagram, and two things only
    its Order API calls: a service that answers back, and a queue."""
    boxes = {
        name: scene.add_box(QPointF(i * 20, i * 10), name) for i, name in enumerate(names)
    }
    scene.add_arrow(boxes["Web Storefront"], boxes["Order API"], "POST /orders")
    scene.add_arrow(boxes["Web Storefront"], boxes["Cart Service"])
    scene.add_arrow(boxes["Cart Service"], boxes["Order API"])
    scene.add_arrow(boxes["Order API"], boxes["Inventory Service"], "check stock")
    if replies:
        scene.add_arrow(boxes["Inventory Service"], boxes["Order API"], "stock level")
    scene.add_arrow(boxes["Order API"], boxes["order-events"], "order.created")
    scene.add_arrow(boxes["order-events"], boxes["Payments"])
    region = scene.add_region(
        [boxes[n] for n in ("Web Storefront", "Order API", "Cart Service")], "Orders team"
    )
    return boxes, region


@pytest.mark.parametrize("seed", [None, 0, 1, 2, 3, 4, 5])
def test_a_box_only_a_regions_box_calls_goes_after_the_frame_whatever_the_creation_order(scene, seed):
    names = STOREFRONT[:]
    if seed is not None:
        random.Random(seed).shuffle(names)
    boxes, region = storefront(scene, names)
    scene.auto_layout()
    frame = region.frame()
    inventory = boxes["Inventory Service"].scene_rect()
    assert inventory.left() > frame.right()
    # Beside the queue the same box calls, in the column after the frame.
    assert boxes["order-events"].pos().x() == pytest.approx(boxes["Inventory Service"].pos().x())
    assert boxes["Web Storefront"].pos().x() < boxes["Order API"].pos().x()
    assert_tidy(scene)


def test_the_arrows_to_and_from_that_box_stay_clear_of_the_title_bar(scene):
    boxes, region = storefront(scene)
    scene.auto_layout()
    frame = region.frame()
    from diagram_editor.items import REGION_TITLE_HEIGHT

    title_bar = QRectF(frame.left(), frame.top(), frame.width(), REGION_TITLE_HEIGHT)
    for arrow in scene.arrows():
        route = arrow._route()
        for a, b in zip(route, route[1:]):
            assert not (
                title_bar.intersects(QRectF(a, b).normalized().adjusted(-0.5, -0.5, 0.5, 0.5))
                and max(a.y(), b.y()) < title_bar.bottom() + 1
            ), (arrow.source.name, arrow.target.name)


def test_the_same_goes_top_to_bottom(scene):
    boxes, region = storefront(scene)
    scene.auto_layout("top-to-bottom")
    assert boxes["Inventory Service"].scene_rect().top() > region.frame().bottom()
    assert boxes["Inventory Service"].pos().y() == pytest.approx(boxes["order-events"].pos().y())


def test_a_region_does_not_change_which_way_a_loop_is_opened(scene):
    """Without the region, the same arrows are turned."""
    boxes, region = storefront(scene)
    scene.remove_from_regions(region.members)
    scene.auto_layout()
    flat = {n: b.pos().x() for n, b in boxes.items()}
    assert flat["Order API"] < flat["Inventory Service"]
    assert flat["Web Storefront"] < flat["Order API"]


def test_turn_hint_decides_which_arrow_of_a_two_way_pair_is_turned():
    sizes = [(120.0, 50.0)] * 2
    forward = layered_layout(sizes, [(0, 1), (1, 0)], turn_hint=frozenset({(1, 0)}))
    assert forward.centers[0][0] < forward.centers[1][0]
    backward = layered_layout(sizes, [(0, 1), (1, 0)], turn_hint=frozenset({(0, 1)}))
    assert backward.centers[0][0] > backward.centers[1][0]
