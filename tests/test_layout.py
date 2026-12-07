import random

import pytest
from PySide6.QtCore import QPointF, QRectF

from diagram_editor import document, layout
from diagram_editor.layout import _segment_hits as segment_hits
from diagram_editor.layout import choose_label_spots, layered_layout

SIZE = (120.0, 50.0)


def rects(scene):
    return [box.scene_rect() for box in scene.boxes()]


def assert_no_overlap(scene):
    boxes = rects(scene)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not a.intersects(b), (a, b)


def tangle(scene, names, arrows, seed=1):
    """Boxes dumped at random on top of each other, joined by the given arrows."""
    rng = random.Random(seed)
    boxes = {
        name: scene.add_box(QPointF(rng.uniform(-50, 50), rng.uniform(-50, 50)), name)
        for name in names
    }
    for source, target in arrows:
        scene.add_arrow(boxes[source], boxes[target])
    return boxes


def test_every_box_is_right_of_the_boxes_pointing_at_it(scene):
    boxes = tangle(
        scene,
        "ABCDEFG",
        [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D"), ("D", "E"), ("A", "E"), ("F", "C"), ("G", "F")],
    )
    scene.auto_layout()
    for arrow in scene.arrows():
        assert arrow.source.scene_rect().right() < arrow.target.scene_rect().left()
    assert boxes["G"].scene_rect().right() < boxes["F"].scene_rect().left()
    assert_no_overlap(scene)


def test_unconnected_and_tall_boxes_do_not_overlap(scene):
    tangle(scene, [f"box {i}" for i in range(30)], [(f"box {i}", f"box {i + 3}") for i in range(20)])
    scene.add_box(QPointF(0, 0), "a much longer name than the others, which makes a wider box")
    scene.auto_layout()
    assert_no_overlap(scene)


def test_layers_follow_the_longest_path(scene):
    boxes = tangle(scene, "ABC", [("A", "B"), ("B", "C"), ("A", "C")])
    scene.auto_layout()
    xs = [boxes[n].pos().x() for n in "ABC"]
    assert xs[0] < xs[1] < xs[2]


def test_loops_still_place_every_box_without_overlap(scene):
    boxes = tangle(scene, "ABCD", [("A", "B"), ("B", "C"), ("C", "A"), ("C", "D"), ("D", "C")])
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout()
    assert_no_overlap(scene)
    # The loop A→B→C→A and the pair C↔D each need one arrow pointing back.
    assert len(notices) == 1 and notices[0].startswith("2 arrows")
    assert boxes["A"].pos().x() < boxes["B"].pos().x() < boxes["C"].pos().x() < boxes["D"].pos().x()


def test_layout_keeps_the_centre_of_the_diagram(scene):
    tangle(scene, "ABC", [("A", "B"), ("B", "C")])
    scene.add_box(QPointF(1000, 700), "far")

    def centre():
        bounds = None
        for box in scene.boxes():
            r = box.scene_rect()
            bounds = r if bounds is None else bounds.united(r)
        return bounds.center()

    old = centre()
    scene.auto_layout()
    new = centre()
    assert abs(new.x() - old.x()) < 0.01 and abs(new.y() - old.y()) < 0.01


def test_layout_is_one_undo_step(scene):
    tangle(scene, "ABCD", [("A", "B"), ("B", "C"), ("A", "D")])
    before = document.to_dict(scene)
    stack = scene.undo_stack
    count = stack.count()
    scene.auto_layout()
    assert stack.count() == count + 1
    assert stack.undoText() == "Layout"
    assert document.to_dict(scene) != before
    after = document.to_dict(scene)
    scene.undo()
    assert document.to_dict(scene) == before
    scene.redo()
    assert document.to_dict(scene) == after


def test_laying_out_twice_changes_nothing(scene):
    tangle(scene, "ABCD", [("A", "B"), ("B", "C"), ("A", "D")])
    scene.auto_layout()
    count = scene.undo_stack.count()
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout()
    assert scene.undo_stack.count() == count
    assert notices == ["The diagram is already laid out."]


def test_empty_diagram_is_a_no_op(scene):
    scene.auto_layout()
    assert scene.undo_stack.count() == 0


def test_layout_menu_item_and_shortcut(window, scene):
    tangle(scene, "AB", [("B", "A")])
    window.layout_action.trigger()
    a, b = scene.boxes()
    assert b.pos().x() < a.pos().x()
    assert scene.undo_stack.undoText() == "Layout"
    assert "Layout" in window.layout_action.text().replace("&", "")


def test_columns_are_ordered_so_arrows_do_not_cross():
    # Created in an order that would cross 0→3 with 1→2 if left as it is.
    result = layered_layout([SIZE] * 4, [(0, 3), (1, 2)])
    y = [c[1] for c in result.centers]
    assert (y[0] < y[1]) == (y[3] < y[2])


def test_large_deep_diagram_lays_out(scene):
    # A long chain must not hit Python's recursion limit.
    result = layered_layout([SIZE] * 3000, [(i, i + 1) for i in range(2999)])
    assert result.layers[-1] == 2999 and result.backward_arrows == 0


def drawn_points(arrow):
    """The points an arrow is drawn through: start, its bends, tip."""
    start, end = arrow.endpoints()
    return [start, *arrow._route()[1:-1], end]


def crosses(arrow, rect):
    points = drawn_points(arrow)
    box = rect.adjusted(-1, -1, 1, 1)
    return any(
        segment_hits(
            (a.x(), a.y()), (b.x(), b.y()), box.left(), box.top(), box.right(), box.bottom()
        )
        for a, b in zip(points, points[1:])
    )


def assert_no_arrow_crosses_a_box(scene):
    for arrow in scene.arrows():
        for box in scene.boxes():
            if box is arrow.source or box is arrow.target:
                continue
            assert not crosses(arrow, box.scene_rect()), (
                arrow.source.name, arrow.target.name, box.name
            )


def random_diagram(scene, boxes, arrows, seed, loops=False):
    rng = random.Random(seed)
    made = [scene.add_box(QPointF(rng.uniform(-300, 300), rng.uniform(-300, 300)), f"box {i}")
            for i in range(boxes)]
    while len(scene.arrows()) < arrows:
        a, b = rng.sample(range(boxes), 2)
        if not loops and a > b:
            a, b = b, a
        scene.add_arrow(made[a], made[b], f"l{len(scene.arrows())}")


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("loops", [False, True])
def test_no_arrow_runs_over_a_box_it_does_not_touch(scene, seed, loops):
    random_diagram(scene, 40, 61, seed, loops)
    scene.auto_layout()
    assert_no_overlap(scene)
    assert_no_arrow_crosses_a_box(scene)
    if not loops:
        for arrow in scene.arrows():
            assert arrow.source.scene_rect().right() < arrow.target.scene_rect().left()


def test_arrows_that_skip_columns_are_routed_around_boxes_between(scene):
    a, b, c, d = (scene.add_box(QPointF(0, 0), n) for n in "ABCD")
    scene.add_arrow(a, b)
    scene.add_arrow(b, c)
    scene.add_arrow(c, d)
    skipping = scene.add_arrow(a, d)
    scene.auto_layout()
    # B and C sit on the straight line from A to D.
    assert len(skipping.waypoints) >= 2
    assert not crosses(skipping, b.scene_rect()) and not crosses(skipping, c.scene_rect())
    assert all(not arrow.waypoints for arrow in scene.arrows() if arrow is not skipping)


def test_clear_arrows_stay_straight(scene):
    a, b, c = (scene.add_box(QPointF(0, 0), n) for n in "ABC")
    scene.add_arrow(a, b)
    scene.add_arrow(a, c)
    scene.auto_layout()
    assert all(not arrow.waypoints for arrow in scene.arrows())


def test_two_way_arrow_between_distant_columns_gets_two_routes(scene):
    boxes = [scene.add_box(QPointF(0, 0), n) for n in "ABCD"]
    for left, right in zip(boxes, boxes[1:]):
        scene.add_arrow(left, right)
    there = scene.add_arrow(boxes[0], boxes[3])
    back = scene.add_arrow(boxes[3], boxes[0])
    scene.auto_layout()
    assert there.waypoints and back.waypoints
    assert there.waypoints != back.waypoints
    assert_no_arrow_crosses_a_box(scene)
    # Both arrows end on their own boxes, pointing the right way.
    assert there.endpoints()[1].x() > there.endpoints()[0].x()
    assert back.endpoints()[1].x() < back.endpoints()[0].x()


def test_routes_are_undone_and_redone_with_the_layout(scene):
    random_diagram(scene, 12, 20, 3)
    before = document.to_dict(scene)
    scene.auto_layout()
    after = document.to_dict(scene)
    assert any("route" in a for a in after["arrows"])
    scene.undo()
    assert document.to_dict(scene) == before
    assert all(not a.waypoints for a in scene.arrows())
    scene.redo()
    assert document.to_dict(scene) == after


def test_laying_out_again_keeps_routes_and_changes_nothing(scene):
    random_diagram(scene, 20, 30, 2)
    scene.auto_layout()
    count = scene.undo_stack.count()
    scene.auto_layout()
    assert scene.undo_stack.count() == count


def test_relayout_drops_routes_that_are_no_longer_needed(scene):
    a, b, c = (scene.add_box(QPointF(0, 0), n) for n in "ABC")
    scene.add_arrow(a, b)
    scene.add_arrow(b, c)
    skipping = scene.add_arrow(a, c)
    scene.auto_layout()
    assert skipping.waypoints
    scene.remove_box(b)
    scene.auto_layout()
    assert skipping.waypoints == []


def test_routes_are_saved_and_loaded(scene, tmp_path):
    random_diagram(scene, 15, 25, 5)
    scene.auto_layout()
    routed = [a for a in scene.arrows() if a.waypoints]
    assert routed
    path = tmp_path / "d.json"
    document.save_file(scene, path)
    scene.clear_diagram()
    document.load_file(scene, path)
    reloaded = [a for a in scene.arrows() if a.waypoints]
    assert len(reloaded) == len(routed)
    assert_no_arrow_crosses_a_box(scene)


def test_bad_routes_are_rejected():
    data = {
        "format": "diagram-editor", "version": 1,
        "boxes": [{"id": "a", "x": 0, "y": 0}, {"id": "b", "x": 300, "y": 0}],
        "arrows": [{"source": "a", "target": "b", "route": [[1, 2, 3]]}],
    }
    with pytest.raises(document.DiagramFileError, match="route"):
        document.validate(data)


def test_label_slides_along_the_whole_route(scene):
    a, b, c = (scene.add_box(QPointF(0, 0), n) for n in "ABC")
    scene.add_arrow(a, b)
    scene.add_arrow(b, c)
    arrow = scene.add_arrow(a, c, "skip")
    scene.auto_layout()
    points = drawn_points(arrow)
    for fraction in (0.1, 0.5, 0.9):
        point = arrow._point_at(fraction)
        assert arrow.position_along(point) == pytest.approx(fraction, abs=0.01)
    assert arrow._point_at(0) == points[0] and arrow._point_at(1) == points[-1]


def test_reconnecting_a_routed_arrow_makes_it_straight_and_undo_restores_the_route(scene):
    a, b, c = (scene.add_box(QPointF(0, 0), n) for n in "ABC")
    scene.add_arrow(a, b)
    scene.add_arrow(b, c)
    arrow = scene.add_arrow(a, c)
    other = scene.add_box(QPointF(0, 500), "D")
    scene.auto_layout()
    route = [QPointF(p) for p in arrow.waypoints]
    assert route
    assert scene.reconnect_arrow(arrow, "target", other)
    assert arrow.waypoints == []
    scene.undo()
    assert arrow.waypoints == route


TIERS = [20, 20, 40, 50, 25, 25, 20]  # edge, gateways, APIs, services, queues, workers, databases


def platform(seed=0, callbacks=6):
    """A 200-box platform in seven tiers. Arrows run from a tier to the next
    (sometimes skipping one), plus a few callbacks from the back towards the front."""
    rng = random.Random(seed)
    tiers, start = [], 0
    for size in TIERS:
        tiers.append(list(range(start, start + size)))
        start += size
    arrows = set()
    for upper, lower in zip(tiers, tiers[1:]):
        for node in lower:  # everything has something pointing at it from the tier before
            arrows.add((rng.choice(upper), node))
        for node in upper:
            for _ in range(2):
                arrows.add((node, rng.choice(lower)))
    for upper, lower in zip(tiers, tiers[2:]):
        for _ in range(6):
            arrows.add((rng.choice(upper), rng.choice(lower)))
    forward = sorted(arrows)
    rng.shuffle(forward)
    onward: dict[int, list[int]] = {}
    for source, target in forward:
        onward.setdefault(source, []).append(target)
    back = set()
    while len(back) < callbacks:
        # A callback answers something it was reached from, so it closes a loop.
        target = rng.choice(tiers[0] + tiers[1] + tiers[2])
        reached, todo = {target}, [target]
        while todo:
            for nxt in onward.get(todo.pop(), []):
                if nxt not in reached:
                    reached.add(nxt)
                    todo.append(nxt)
        answering = sorted(reached & set(tiers[3] + tiers[5]))
        back.add((rng.choice(answering), target))
    arrows = forward + sorted(back)
    rng.shuffle(arrows)
    return tiers, arrows, back


@pytest.mark.parametrize("seed", range(16))
def test_a_few_callbacks_do_not_reshape_a_tiered_platform(seed):
    tiers, arrows, callbacks = platform(seed)
    result = layered_layout([SIZE] * 200, arrows)
    assert max(result.layers) + 1 == 7
    for tier, nodes in enumerate(tiers):
        assert {result.layers[n] for n in nodes} == {tier}
    assert result.backward_arrows == 6
    pointing_back = {
        arrow for arrow in arrows if result.layers[arrow[0]] >= result.layers[arrow[1]]
    }
    assert pointing_back == callbacks


def test_platform_in_the_editor_has_seven_columns(scene):
    tiers, arrows, callbacks = platform(1)
    boxes = [scene.add_box(QPointF(i, i), f"box-{i}") for i in range(200)]
    for source, target in arrows:
        scene.add_arrow(boxes[source], boxes[target], "callback" if (source, target) in callbacks else "")
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout()
    assert len({round(box.pos().x()) for box in boxes}) == 7
    assert notices and notices[0].startswith("6 arrows")
    assert_no_overlap(scene)
    for arrow in scene.arrows():
        is_callback = arrow.text == "callback"
        points = drawn_points(arrow)
        assert (points[-1].x() < points[0].x()) == is_callback


def visible_labels(scene):
    return [(a, a.label.sceneBoundingRect()) for a in scene.arrows() if a.text]


def label_collisions(scene):
    """(labels lying on a box, pairs of labels lying on each other)."""
    labels = visible_labels(scene)
    on_boxes = [
        (a.text, box.name)
        for a, rect in labels
        for box in scene.boxes()
        if rect.intersects(box.scene_rect())
    ]
    on_each_other = [
        (a.text, b.text)
        for i, (a, ra) in enumerate(labels)
        for b, rb in labels[i + 1:]
        if ra.intersects(rb)
    ]
    return on_boxes, on_each_other


def test_dragged_labels_do_not_stay_on_boxes_after_layout(scene):
    """A label dragged along its arrow keeps its fraction when the arrow gets much shorter."""
    boxes = {n: scene.add_box(QPointF(x, 0), n) for n, x in [
        ("Orders", 0), ("Warehouse Dispatch", 900), ("Payments", 0 + 5), ("Fraud Check", 1800)]}
    boxes["Payments"].setPos(QPointF(0, 400))
    pickup = scene.add_arrow(boxes["Orders"], boxes["Warehouse Dispatch"], "book pickup")
    score = scene.add_arrow(boxes["Payments"], boxes["Fraud Check"], "score payment")
    scene.add_arrow(boxes["Orders"], boxes["Payments"], "charge")
    pickup.set_label_position(0.97)
    score.set_label_position(0.04)
    scene.auto_layout()
    assert label_collisions(scene) == ([], [])
    assert 0.0 < pickup.label_position < 1.0


def test_labels_clear_of_boxes_and_each_other_in_a_busy_platform(scene):
    tiers, arrows, callbacks = platform(1)
    boxes = [scene.add_box(QPointF(i, i), f"service-{i}") for i in range(200)]
    words = ["POST /orders", "callback", "order.created", "reserve stock", "score payment",
             "GET /inventory/{sku}/availability", "ack", "book pickup"]
    for n, (source, target) in enumerate(arrows):
        text = "callback" if (source, target) in callbacks else words[n % len(words)]
        scene.add_arrow(boxes[source], boxes[target], text)
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout()
    assert label_collisions(scene) == ([], [])
    assert not any("label" in n for n in notices)


@pytest.mark.parametrize("seed", range(4))
def test_labels_stay_clear_in_random_diagrams_with_loops(scene, seed):
    random_diagram(scene, 40, 61, seed, loops=True)
    scene.auto_layout()
    assert label_collisions(scene) == ([], [])


def test_gap_between_columns_fits_the_label_between_them(scene):
    a = scene.add_box(QPointF(0, 0), "A")
    b = scene.add_box(QPointF(10, 0), "B")
    arrow = scene.add_arrow(a, b, "a rather long label for the arrow, much wider than the usual gap")
    scene.auto_layout()
    gap = b.scene_rect().left() - a.scene_rect().right()
    assert gap >= arrow.label.boundingRect().width()
    assert label_collisions(scene) == ([], [])


def test_label_placement_is_undone_with_the_layout(scene):
    tangle(scene, "ABCD", [("A", "B"), ("B", "C"), ("A", "D")])
    for arrow in scene.arrows():
        arrow.text = "label"
        arrow.set_label_position(0.9)
    before = [a.label_position for a in scene.arrows()]
    positions = [b.pos() for b in scene.boxes()]
    scene.auto_layout()
    scene.undo()
    assert [a.label_position for a in scene.arrows()] == before
    assert [b.pos() for b in scene.boxes()] == positions
    scene.redo()
    assert label_collisions(scene) == ([], [])


def test_relayout_with_labels_changes_nothing(scene):
    random_diagram(scene, 25, 40, 4)
    scene.auto_layout()
    count = scene.undo_stack.count()
    scene.auto_layout()
    assert scene.undo_stack.count() == count


def test_labels_with_no_clear_spot_are_counted_and_get_the_least_bad_one():
    box = (0.0, 0.0, 100.0, 50.0)
    on_box = (10.0, 10.0, 60.0, 30.0)
    mostly_off = (80.0, 10.0, 130.0, 30.0)
    chosen, unresolved = choose_label_spots([box], [[on_box, mostly_off], [(200.0, 0.0, 250.0, 20.0)], []])
    assert chosen == [1, 0, None]
    assert unresolved == 1


def test_labels_that_would_touch_are_kept_apart():
    free_a = [(0.0, 0.0, 50.0, 20.0), (0.0, 100.0, 50.0, 120.0)]
    free_b = [(0.0, 0.0, 50.0, 20.0)]
    chosen, unresolved = choose_label_spots([], [free_a, free_b])
    # b has only one place, so a, which has room to give way, takes its second.
    assert chosen == [1, 0] and unresolved == 0


# Top to bottom

from diagram_editor.layout import LEFT_TO_RIGHT, TOP_TO_BOTTOM  # noqa: E402

DIRECTIONS = [LEFT_TO_RIGHT, TOP_TO_BOTTOM]


def before(arrow, direction):
    """Whether an arrow's source lies wholly before its target in the layout direction."""
    a, b = arrow.source.scene_rect(), arrow.target.scene_rect()
    return a.right() < b.left() if direction == LEFT_TO_RIGHT else a.bottom() < b.top()


@pytest.mark.parametrize("direction", DIRECTIONS)
@pytest.mark.parametrize("seed", range(3))
def test_either_direction_gives_ordered_clear_layouts(scene, direction, seed):
    random_diagram(scene, 40, 61, seed)
    scene.auto_layout(direction)
    assert all(before(arrow, direction) for arrow in scene.arrows())
    assert_no_overlap(scene)
    assert_no_arrow_crosses_a_box(scene)
    assert label_collisions(scene) == ([], [])


@pytest.mark.parametrize("seed", range(3))
def test_top_to_bottom_with_loops_keeps_everything_clear(scene, seed):
    random_diagram(scene, 40, 61, seed, loops=True)
    scene.auto_layout(TOP_TO_BOTTOM)
    assert_no_overlap(scene)
    assert_no_arrow_crosses_a_box(scene)
    assert label_collisions(scene) == ([], [])


def test_top_to_bottom_puts_each_tier_in_a_row(scene):
    tiers, arrows, callbacks = platform(2)
    boxes = [scene.add_box(QPointF(i, i), f"box-{i}") for i in range(200)]
    for source, target in arrows:
        scene.add_arrow(boxes[source], boxes[target], "callback" if (source, target) in callbacks else "")
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout(TOP_TO_BOTTOM)
    assert len({round(box.pos().y()) for box in boxes}) == 7
    assert notices[0] == "6 arrows close loops, so they point back up."
    for arrow in scene.arrows():
        points = drawn_points(arrow)
        assert (points[-1].y() < points[0].y()) == (arrow.text == "callback")


def test_top_to_bottom_makes_a_wide_diagram_narrow(scene):
    """Twenty columns of eight boxes: far too wide left to right, much narrower top to bottom."""
    layers = [[scene.add_box(QPointF(0, 0), f"s{i}-{j}") for j in range(8)] for i in range(20)]
    for upper, lower in zip(layers, layers[1:]):
        for j, box in enumerate(lower):
            scene.add_arrow(upper[j], box, "reserve stock")
            scene.add_arrow(upper[(j + 1) % 8], box, "order.created")
    scene.auto_layout(LEFT_TO_RIGHT)
    wide = scene.itemsBoundingRect()
    scene.auto_layout(TOP_TO_BOTTOM)
    narrow = scene.itemsBoundingRect()
    assert narrow.width() < wide.width() / 3
    # The long side shrinks too: rows need room for a label's height, columns for its width.
    assert narrow.height() < wide.width() / 2


def test_row_gaps_fit_the_label_between_them(scene):
    a = scene.add_box(QPointF(0, 0), "A")
    b = scene.add_box(QPointF(0, 10), "B")
    arrow = scene.add_arrow(a, b, "a rather long label for the arrow, much wider than the box")
    scene.auto_layout(TOP_TO_BOTTOM)
    gap = b.scene_rect().top() - a.scene_rect().bottom()
    assert gap >= arrow.label.boundingRect().height()
    assert label_collisions(scene) == ([], [])


def test_layout_remembers_its_direction(scene):
    tangle(scene, "ABC", [("A", "B"), ("B", "C")])
    assert scene.layout_direction == LEFT_TO_RIGHT
    scene.auto_layout(TOP_TO_BOTTOM)
    assert scene.layout_direction == TOP_TO_BOTTOM
    # With no direction given, Layout runs the same way again.
    for box in scene.boxes():
        box.setPos(QPointF(box.pos().y(), box.pos().x()))
    scene.auto_layout()
    assert all(before(a, TOP_TO_BOTTOM) for a in scene.arrows())
    assert scene.layout_direction == TOP_TO_BOTTOM


def test_changing_direction_is_one_undo_step(scene):
    tangle(scene, "ABC", [("A", "B"), ("B", "C")])
    scene.auto_layout(LEFT_TO_RIGHT)
    before_state = document.to_dict(scene)
    count = scene.undo_stack.count()
    scene.auto_layout(TOP_TO_BOTTOM)
    assert scene.undo_stack.count() == count + 1
    assert scene.layout_direction == TOP_TO_BOTTOM
    scene.undo()
    assert scene.layout_direction == LEFT_TO_RIGHT
    assert document.to_dict(scene) == before_state
    scene.redo()
    assert scene.layout_direction == TOP_TO_BOTTOM


def test_direction_of_an_empty_diagram_can_be_chosen_and_undone(scene):
    scene.auto_layout(TOP_TO_BOTTOM)
    assert scene.layout_direction == TOP_TO_BOTTOM
    assert scene.undo_stack.undoText() == "Layout direction"
    scene.undo()
    assert scene.layout_direction == LEFT_TO_RIGHT


def test_laying_out_again_in_the_same_direction_changes_nothing(scene):
    random_diagram(scene, 25, 40, 4)
    scene.auto_layout(TOP_TO_BOTTOM)
    count = scene.undo_stack.count()
    scene.auto_layout(TOP_TO_BOTTOM)
    scene.auto_layout()
    assert scene.undo_stack.count() == count


def test_direction_is_saved_in_the_file_and_used_after_opening(scene, tmp_path):
    random_diagram(scene, 12, 18, 2)
    scene.auto_layout(TOP_TO_BOTTOM)
    path = tmp_path / "d.json"
    document.save_file(scene, path)
    assert '"layout_direction": "top-to-bottom"' in path.read_text()
    scene.clear_diagram()
    assert scene.layout_direction == LEFT_TO_RIGHT
    document.load_file(scene, path)
    assert scene.layout_direction == TOP_TO_BOTTOM
    scene.auto_layout()
    assert all(before(a, TOP_TO_BOTTOM) for a in scene.arrows())


def test_left_to_right_is_not_written_to_the_file(scene, tmp_path):
    random_diagram(scene, 6, 8, 1)
    scene.auto_layout(TOP_TO_BOTTOM)
    scene.auto_layout(LEFT_TO_RIGHT)
    path = tmp_path / "d.json"
    document.save_file(scene, path)
    assert "layout_direction" not in path.read_text()


def test_unknown_direction_in_a_file_is_rejected():
    data = {"format": "diagram-editor", "version": 1, "layout_direction": "sideways"}
    with pytest.raises(document.DiagramFileError, match="layout_direction"):
        document.validate(data)


def test_direction_menu_runs_layout_and_shows_the_current_direction(window, scene):
    tangle(scene, "ABC", [("A", "B"), ("B", "C")])
    actions = window.layout_direction_actions
    assert actions[LEFT_TO_RIGHT].isChecked()
    actions[TOP_TO_BOTTOM].trigger()
    assert all(before(a, TOP_TO_BOTTOM) for a in scene.arrows())
    assert actions[TOP_TO_BOTTOM].isChecked() and not actions[LEFT_TO_RIGHT].isChecked()
    scene.undo()
    assert actions[LEFT_TO_RIGHT].isChecked()
    window.layout_action.trigger()
    assert all(before(a, LEFT_TO_RIGHT) for a in scene.arrows())


def test_choosing_a_direction_marks_the_file_changed_and_saving_keeps_it(window, scene, tmp_path):
    tangle(scene, "AB", [("A", "B")])
    window.layout_direction_actions[TOP_TO_BOTTOM].trigger()
    assert window.isWindowModified()
    path = tmp_path / "d.json"
    assert window._write(path)
    reopened = window.load(path)
    assert reopened and window.scene.layout_direction == TOP_TO_BOTTOM
    assert window.layout_direction_actions[TOP_TO_BOTTOM].isChecked()


# Separate systems and loose boxes

SYSTEMS = {
    "shop": [("Web Storefront", "Order API"), ("Order API", "Payments"), ("Order API", "Inventory")],
    "support": [("Help Widget", "Ticket API"), ("Ticket API", "Agent Desk")],
    "reports": [("Nightly Job", "Warehouse"), ("Warehouse", "Dashboard"), ("Warehouse", "Exports")],
}
LOOSE = ["Planned Search", "Planned Chat", "Vendor ACME", "Planned Billing"]


def three_systems(scene, labels=True):
    rng = random.Random(7)
    names = [n for pairs in SYSTEMS.values() for pair in pairs for n in pair]
    names = list(dict.fromkeys(names)) + LOOSE
    boxes = {n: scene.add_box(QPointF(rng.uniform(-80, 80), rng.uniform(-80, 80)), n) for n in names}
    for pairs in SYSTEMS.values():
        for source, target in pairs:
            scene.add_arrow(boxes[source], boxes[target], "calls" if labels else "")
    return boxes


def band(boxes, names):
    """Top and bottom of the area the named boxes cover."""
    rects = [boxes[n].scene_rect() for n in names]
    return min(r.top() for r in rects), max(r.bottom() for r in rects)


def members(system):
    return list(dict.fromkeys(n for pair in SYSTEMS[system] for n in pair))


@pytest.mark.parametrize("direction", DIRECTIONS)
def test_each_system_is_a_block_of_its_own_one_under_the_other(scene, direction):
    boxes = three_systems(scene)
    scene.auto_layout(direction)
    bands = [band(boxes, members(system)) for system in SYSTEMS]
    for (_, bottom), (top, _) in zip(bands, bands[1:]):
        assert bottom < top, bands
    assert_no_overlap(scene)
    assert_no_arrow_crosses_a_box(scene)
    assert label_collisions(scene) == ([], [])
    # Every system's boxes line up with the first system's left edge.
    assert {round(min(boxes[n].scene_rect().left() for n in members(s)), 1) for s in SYSTEMS} == {
        round(min(boxes[n].scene_rect().left() for n in members("shop")), 1)
    }


def test_a_two_box_system_is_laid_out_straight(scene):
    boxes = three_systems(scene)
    scene.auto_layout(LEFT_TO_RIGHT)
    start, end = boxes["Web Storefront"].arrows[0].endpoints()
    assert start.y() == pytest.approx(end.y())
    assert boxes["Web Storefront"].pos().y() == pytest.approx(boxes["Order API"].pos().y())
    assert boxes["Help Widget"].pos().y() == pytest.approx(boxes["Ticket API"].pos().y())
    assert boxes["Web Storefront"].pos().x() < boxes["Order API"].pos().x()


def test_every_system_starts_in_its_own_first_column(scene):
    boxes = three_systems(scene)
    scene.auto_layout(LEFT_TO_RIGHT)
    assert boxes["Nightly Job"].pos().x() == pytest.approx(boxes["Help Widget"].pos().x(), abs=60)
    assert boxes["Nightly Job"].scene_rect().left() == pytest.approx(
        boxes["Web Storefront"].scene_rect().left()
    )
    assert boxes["Help Widget"].pos().x() < boxes["Ticket API"].pos().x() < boxes["Agent Desk"].pos().x()


@pytest.mark.parametrize("direction", DIRECTIONS)
def test_loose_boxes_are_set_aside_in_a_row_of_their_own(scene, direction):
    boxes = three_systems(scene)
    scene.auto_layout(direction)
    systems_bottom = max(band(boxes, members(s))[1] for s in SYSTEMS)
    loose_tops = {round(boxes[n].scene_rect().top(), 1) for n in LOOSE}
    assert len(loose_tops) == 1  # one row
    assert min(boxes[n].scene_rect().top() for n in LOOSE) > systems_bottom
    xs = [boxes[n].pos().x() for n in LOOSE]
    assert xs == sorted(xs)  # in the order they were made
    assert_no_overlap(scene)


def test_many_loose_boxes_wrap_instead_of_making_one_very_wide_row(scene):
    boxes = three_systems(scene)
    extra = [scene.add_box(QPointF(0, 0), f"Idea {i}") for i in range(30)]
    scene.auto_layout(LEFT_TO_RIGHT)
    left = min(b.scene_rect().left() for b in boxes.values())
    system_right = max(boxes[n].scene_rect().right() for s in SYSTEMS for n in members(s))
    loose = [boxes[n] for n in LOOSE] + extra
    assert len({round(b.pos().y()) for b in loose}) > 1
    limit = max(system_right - left, layout.LOOSE_ROW_WIDTH)
    assert max(b.scene_rect().right() for b in loose) - left <= limit + 1e-6
    assert_no_overlap(scene)


def test_only_loose_boxes_make_a_single_row(scene):
    made = [scene.add_box(QPointF(i, i), f"Idea {i}") for i in range(5)]
    scene.auto_layout()
    assert len({round(b.pos().y()) for b in made}) == 1
    assert_no_overlap(scene)


def test_one_connected_diagram_is_unchanged_by_blocks(scene):
    # Joined only through a box in the middle, so still one block.
    a, b, c = (scene.add_box(QPointF(0, 0), n) for n in "ABC")
    scene.add_arrow(a, b)
    scene.add_arrow(c, b)
    scene.auto_layout()
    assert a.pos().x() == pytest.approx(c.pos().x())
    assert a.pos().x() < b.pos().x()


def test_pure_layout_blocks_start_from_their_own_first_column():
    result = layered_layout([SIZE] * 7, [(0, 1), (1, 2), (3, 4), (5, 6)])
    assert result.layers == [0, 1, 2, 0, 1, 0, 1]
    ys = [round(y) for _, y in result.centers]
    assert ys[0] == ys[1] == ys[2] < ys[3] == ys[4] < ys[5] == ys[6]


def test_laying_out_systems_twice_changes_nothing(scene):
    three_systems(scene)
    scene.auto_layout()
    count = scene.undo_stack.count()
    scene.auto_layout()
    assert scene.undo_stack.count() == count


# A reply that points back to the caller

import itertools  # noqa: E402


@pytest.mark.parametrize("created", list(itertools.permutations(
    ["Web Storefront", "Order API", "Inventory Service"])))
def test_a_called_box_goes_after_its_caller_with_the_reply_pointing_back(scene, created):
    boxes = {n: scene.add_box(QPointF(i * 10, 0), n) for i, n in enumerate(created)}
    scene.add_arrow(boxes["Web Storefront"], boxes["Order API"], "POST /orders")
    request = scene.add_arrow(boxes["Order API"], boxes["Inventory Service"], "reserve stock")
    reply = scene.add_arrow(boxes["Inventory Service"], boxes["Order API"], "stock.reserved")
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout()
    xs = [boxes[n].pos().x() for n in ("Web Storefront", "Order API", "Inventory Service")]
    assert xs[0] < xs[1] < xs[2]
    assert before(request, LEFT_TO_RIGHT) and not before(reply, LEFT_TO_RIGHT)
    assert notices[0].startswith("1 arrow close")
    assert label_collisions(scene) == ([], [])


@pytest.mark.parametrize("created", list(itertools.permutations(range(5))))
def test_replies_do_not_pull_callees_ahead_of_their_callers(created):
    # 0 web -> 1 api <-> 2 inventory -> 4 stock db; 1 api <-> 3 payments
    names = {0: "web", 1: "api", 2: "inventory", 3: "payments", 4: "stock db"}
    rank = {box: i for i, box in enumerate(created)}
    arrows = [(0, 1), (1, 2), (2, 1), (2, 4), (1, 3), (3, 1)]
    result = layered_layout(
        [SIZE] * 5, [(rank[a], rank[b]) for a, b in arrows]
    )
    layer = {box: result.layers[rank[box]] for box in names}
    assert layer[0] == 0 and layer[1] == 1
    assert layer[2] == 2 and layer[3] == 2 and layer[4] == 3
    assert result.backward_arrows == 2


def test_a_loop_nothing_points_into_still_gets_an_order():
    result = layered_layout([SIZE] * 3, [(0, 1), (1, 2), (2, 0)])
    assert result.backward_arrows == 1
    assert sorted(result.layers) == [0, 1, 2]


@pytest.mark.parametrize(
    "direction, back",
    [("left-to-right", "to the left"), (TOP_TO_BOTTOM, "up")],
)
def test_one_arrow_closing_a_loop_is_reported_in_the_singular(scene, direction, back):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(5, 5), "b")
    c = scene.add_box(QPointF(9, 1), "c")
    for source, target in ((a, b), (b, c), (c, a)):
        scene.add_arrow(source, target)
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout(direction)
    assert notices == [f"1 arrow closes a loop, so it points back {back}."]


def test_several_arrows_closing_loops_are_reported_in_the_plural(scene):
    boxes = [scene.add_box(QPointF(i, i), f"b{i}") for i in range(6)]
    for i in (0, 3):
        for source, target in ((i, i + 1), (i + 1, i + 2), (i + 2, i)):
            scene.add_arrow(boxes[source], boxes[target])
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout()
    assert notices == ["2 arrows close loops, so they point back to the left."]
