import json

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from diagram_editor import document, items
from diagram_editor.document import DiagramFileError
from diagram_editor.layout import _segment_hits, layered_layout


def spot(box):
    return (box.pos().x(), box.pos().y())


def make(scene, names, arrows, positions=None):
    boxes = {}
    for i, name in enumerate(names):
        at = (positions or {}).get(name, (i * 7.0, i * 3.0))
        boxes[name] = scene.add_box(QPointF(*at), name)
    for source, target in arrows:
        scene.add_arrow(boxes[source], boxes[target])
    return boxes


def assert_no_overlap(scene):
    rects = [box.scene_rect() for box in scene.boxes()]
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            assert not a.intersects(b), (a, b)


def assert_arrows_avoid_boxes(scene):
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


CHAIN = [("A", "B"), ("B", "C"), ("C", "D"), ("A", "D"), ("D", "E")]


def test_pinned_boxes_stay_exactly_where_they_are(scene):
    boxes = make(scene, "ABCDE", CHAIN, {"B": (123.456, -77.7), "D": (900.0, 400.25)})
    scene.set_pinned([boxes["B"], boxes["D"]], True)
    scene.auto_layout()
    assert spot(boxes["B"]) == (123.456, -77.7)
    assert spot(boxes["D"]) == (900.0, 400.25)
    assert_no_overlap(scene)
    assert_arrows_avoid_boxes(scene)
    # The rest was laid out: none of it is where it was dumped.
    assert spot(boxes["A"]) != (0.0, 0.0)


def test_unpinned_boxes_still_move_without_pins(scene):
    boxes = make(scene, "ABC", [("A", "B"), ("B", "C")])
    scene.auto_layout()
    assert boxes["A"].pos().x() < boxes["B"].pos().x() < boxes["C"].pos().x()


def test_boxes_are_arranged_around_a_pinned_box(scene):
    boxes = make(scene, "ABCD", [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")])
    scene.auto_layout()
    middle = boxes["B"]
    scene.set_pinned([middle], True)
    pin = spot(middle)
    scene.auto_layout()
    assert spot(middle) == pin
    assert boxes["A"].pos().x() < middle.pos().x() < boxes["D"].pos().x()
    assert_no_overlap(scene)
    assert_arrows_avoid_boxes(scene)


def test_a_box_pinned_in_a_column_makes_the_others_move_aside(scene):
    boxes = make(scene, "ABCDE", [("A", "B"), ("A", "C"), ("A", "D"), ("B", "E"), ("C", "E"), ("D", "E")])
    scene.auto_layout()
    # B, C and D share a column. Pin C well away from where it is, on top of D.
    column_x = boxes["C"].pos().x()
    target = QPointF(column_x, boxes["D"].pos().y())
    boxes["C"].setPos(target)
    scene.set_pinned([boxes["C"]], True)
    scene.auto_layout()
    assert boxes["C"].pos() == target
    assert not boxes["D"].scene_rect().intersects(boxes["C"].scene_rect())
    assert not boxes["B"].scene_rect().intersects(boxes["C"].scene_rect())
    assert_no_overlap(scene)
    assert_arrows_avoid_boxes(scene)


def test_pinned_boxes_in_the_way_of_an_arrow_are_gone_round(scene):
    boxes = make(scene, "ABC", [("A", "C")], {"A": (0, 0), "B": (400, 0), "C": (800, 0)})
    scene.set_pinned([boxes["A"], boxes["B"], boxes["C"]], True)
    scene.auto_layout()
    assert [spot(boxes[n]) for n in "ABC"] == [(0.0, 0.0), (400.0, 0.0), (800.0, 0.0)]
    arrow = scene.arrows()[0]
    assert arrow.waypoints
    assert_arrows_avoid_boxes(scene)


def test_pins_that_disagree_with_the_arrows_still_hold(scene):
    boxes = make(scene, "ABC", [("A", "B"), ("B", "C")], {"A": (500, 0), "B": (0, 0), "C": (-500, 100)})
    scene.set_pinned(list(boxes.values()), True)
    before = {n: spot(b) for n, b in boxes.items()}
    scene.auto_layout()
    assert {n: spot(b) for n, b in boxes.items()} == before
    assert_arrows_avoid_boxes(scene)


def test_everything_pinned_means_nothing_moves(scene):
    boxes = make(scene, "ABCDE", CHAIN, {"A": (0, 0), "B": (300, 100), "C": (600, -100), "D": (900, 0), "E": (1200, 50)})
    scene.set_pinned(list(boxes.values()), True)
    before = {n: spot(b) for n, b in boxes.items()}
    scene.auto_layout()
    assert {n: spot(b) for n, b in boxes.items()} == before


def test_pins_hold_when_laying_out_top_to_bottom(scene):
    boxes = make(scene, "ABCDE", CHAIN, {"C": (-321.5, 654.0)})
    scene.set_pinned([boxes["C"]], True)
    scene.auto_layout("top-to-bottom")
    assert spot(boxes["C"]) == (-321.5, 654.0)
    assert boxes["A"].pos().y() < boxes["B"].pos().y() < boxes["C"].pos().y()
    assert_no_overlap(scene)
    assert_arrows_avoid_boxes(scene)


def test_a_pinned_box_with_no_arrows_stays_and_the_others_keep_clear(scene):
    boxes = make(scene, ["a", "b", "c", "d", "x", "y"], [("a", "b"), ("c", "d")], {"x": (100.0, 30.0)})
    scene.set_pinned([boxes["x"]], True)
    scene.auto_layout()
    assert spot(boxes["x"]) == (100.0, 30.0)
    assert_no_overlap(scene)


def test_systems_without_a_pinned_box_go_below_the_ones_with(scene):
    boxes = make(
        scene, "ABCD", [("A", "B"), ("C", "D")],
        {"A": (0, 0), "B": (400, 0), "C": (5, 5), "D": (6, 6)},
    )
    scene.set_pinned([boxes["A"], boxes["B"]], True)
    scene.auto_layout()
    pinned_bottom = max(boxes[n].scene_rect().bottom() for n in "AB")
    assert min(boxes[n].scene_rect().top() for n in "CD") > pinned_bottom
    assert_no_overlap(scene)


def test_two_systems_each_with_a_pin_do_not_overlap(scene):
    boxes = make(
        scene, "ABCDEF", [("A", "B"), ("B", "C"), ("D", "E"), ("E", "F")],
        {"B": (0, 0), "E": (100, 80)},
    )
    scene.set_pinned([boxes["B"], boxes["E"]], True)
    scene.auto_layout()
    assert_no_overlap(scene)
    assert_arrows_avoid_boxes(scene)


def test_layout_does_not_recentre_a_diagram_with_pins(scene):
    boxes = make(scene, "ABC", [("A", "B"), ("B", "C")], {"A": (5000, 5000), "B": (5300, 5000), "C": (5600, 5000)})
    scene.set_pinned([boxes["B"]], True)
    scene.auto_layout()
    assert spot(boxes["B"]) == (5300.0, 5000.0)
    assert boxes["A"].pos().x() > 3000


def test_layout_with_pins_is_one_undo_step_that_puts_everything_back(scene):
    boxes = make(scene, "ABCDE", CHAIN, {"B": (123.0, 45.0)})
    scene.set_pinned([boxes["B"]], True)
    before = {n: spot(b) for n, b in boxes.items()}
    depth = scene.undo_stack.index()
    scene.auto_layout()
    assert scene.undo_stack.index() == depth + 1
    scene.undo()
    assert {n: spot(b) for n, b in boxes.items()} == before
    assert boxes["B"].pinned
    assert all(not arrow.waypoints for arrow in scene.arrows())


def test_laying_out_again_changes_nothing(scene):
    boxes = make(scene, "ABCDE", CHAIN, {"B": (123.0, 45.0)})
    scene.set_pinned([boxes["B"]], True)
    scene.auto_layout()
    first = {n: spot(b) for n, b in boxes.items()}
    notices = []
    scene.notice.connect(notices.append)
    scene.auto_layout()
    assert {n: spot(b) for n, b in boxes.items()} == first
    assert notices == ["The diagram is already laid out."]


def test_layered_layout_pins_are_respected_for_every_block():
    sizes = [(120.0, 50.0)] * 6
    arrows = [(0, 1), (1, 2), (3, 4), (4, 5)]
    pins = {1: (10.0, 20.0), 4: (-400.0, 90.0)}
    result = layered_layout(sizes, arrows, pins=pins)
    assert result.centers[1] == (10.0, 20.0)
    assert result.centers[4] == (-400.0, 90.0)


# Pinning and unpinning

def test_pin_and_unpin_are_undoable_edits(scene):
    box = scene.add_box(QPointF(0, 0), "api")
    scene.set_pinned([box], True)
    assert box.pinned and scene.undo_stack.undoText() == "Pin “api”"
    scene.undo()
    assert not box.pinned
    scene.redo()
    assert box.pinned
    scene.set_pinned([box], False)
    assert not box.pinned and scene.undo_stack.undoText() == "Unpin “api”"


def test_pinning_what_is_already_pinned_is_not_an_edit(scene):
    box = scene.add_box(QPointF(0, 0), "api")
    scene.set_pinned([box], True)
    depth = scene.undo_stack.index()
    scene.set_pinned([box], True)
    assert scene.undo_stack.index() == depth


def test_toggle_pins_the_selection_then_unpins_it(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(300, 0), "b")
    scene.set_pinned([a], True)
    a.setSelected(True)
    b.setSelected(True)
    assert scene.pin_verb() == "Pin"
    scene.toggle_pin_selected()
    assert a.pinned and b.pinned
    assert scene.undo_stack.undoText() == "Pin “b”"
    assert scene.pin_verb() == "Unpin"
    scene.toggle_pin_selected()
    assert not a.pinned and not b.pinned
    scene.undo()
    assert a.pinned and b.pinned


def test_toggle_with_nothing_selected_does_nothing(scene):
    scene.add_box(QPointF(0, 0), "a").setSelected(False)
    depth = scene.undo_stack.index()
    scene.toggle_pin_selected()
    assert scene.undo_stack.index() == depth


def test_deleting_and_undoing_keeps_the_pin(scene):
    box = scene.add_box(QPointF(0, 0), "a")
    scene.set_pinned([box], True)
    scene.remove_box(box)
    scene.undo()
    assert box.pinned


def test_the_pin_action_follows_the_selection(window):
    scene = window.scene
    box = scene.add_box(QPointF(0, 0), "a")
    assert window.pin_action.isEnabled() and window.pin_action.text() == "Pin"
    window.pin_action.trigger()
    assert box.pinned and window.pin_action.text() == "Unpin"
    scene.clearSelection()
    assert not window.pin_action.isEnabled()
    window.pin_action.trigger()
    assert box.pinned
    box.setSelected(True)
    window.pin_action.trigger()
    assert not box.pinned and window.pin_action.text() == "Pin"


def test_a_pinned_box_can_still_be_moved_by_hand(scene):
    box = scene.add_box(QPointF(0, 0), "a")
    scene.set_pinned([box], True)
    scene.move_boxes({box: QPointF(50, 60)})
    assert spot(box) == (50.0, 60.0) and box.pinned


# What a pinned box looks like

def render(scene, rect):
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    scene.render(painter, QRectF(image.rect()), rect)
    painter.end()
    return image


def test_a_pinned_box_looks_different(scene):
    box = scene.add_box(QPointF(0, 0), "api")
    scene.clearSelection()
    area = box.scene_rect().adjusted(-10, -10, 10, 10)
    plain = render(scene, area)
    scene.set_pinned([box], True)
    pinned = render(scene, area)
    assert plain != pinned
    # The box is tinted, and a pin sits in the top right corner.
    centre = pinned.pixelColor(int(area.width() / 2), int(area.height() - 16))
    assert centre.name() == items.PINNED_FILL.name()
    assert plain.pixelColor(int(area.width() / 2), int(area.height() - 16)).name() == items.BOX_FILL.name()
    head = box.scene_rect().topRight() - area.topLeft() + QPointF(-12, 11)
    assert pinned.pixelColor(int(head.x()), int(head.y())).name() == items.PINNED_BORDER.name()
    assert plain.pixelColor(int(head.x()), int(head.y())).name() == items.BOX_FILL.name()


def test_unpinning_restores_the_look(scene):
    box = scene.add_box(QPointF(0, 0), "api")
    scene.clearSelection()
    area = box.scene_rect().adjusted(-10, -10, 10, 10)
    plain = render(scene, area)
    scene.set_pinned([box], True)
    scene.undo()
    assert render(scene, area) == plain


# Saving

def test_pins_are_saved_and_loaded(scene, make_window, tmp_path):
    boxes = make(scene, "ABC", [("A", "B"), ("B", "C")])
    scene.set_pinned([boxes["B"]], True)
    path = tmp_path / "pins.json"
    document.save_file(scene, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["boxes"][1]["pinned"] is True
    assert "pinned" not in data["boxes"][0] and "pinned" not in data["boxes"][2]
    assert '"y": 3.0, "pinned": true}' in path.read_text(encoding="utf-8")

    other = make_window()
    assert other.load(path)
    assert [box.pinned for box in other.scene.boxes()] == [False, True, False]
    assert document.to_dict(other.scene) == document.to_dict(scene)
    assert not other.scene.undo_stack.canUndo()


def test_a_file_without_pins_is_written_as_before(scene, tmp_path):
    make(scene, "AB", [("A", "B")])
    path = tmp_path / "plain.json"
    document.save_file(scene, path)
    assert "pinned" not in path.read_text(encoding="utf-8")


def test_a_reloaded_pin_still_holds_through_layout(scene, make_window, tmp_path):
    boxes = make(scene, "ABCDE", CHAIN, {"C": (321.0, -123.0)})
    scene.set_pinned([boxes["C"]], True)
    path = tmp_path / "pins.json"
    document.save_file(scene, path)
    other = make_window()
    other.load(path)
    other.scene.auto_layout()
    assert spot(other.scene.boxes()[2]) == (321.0, -123.0)


def test_pinning_marks_the_diagram_as_changed(window, tmp_path):
    box = window.scene.add_box(QPointF(0, 0), "a")
    window.save_as = None
    document.save_file(window.scene, tmp_path / "d.json")
    window.scene.undo_stack.setClean()
    assert not window.isWindowModified()
    window.scene.set_pinned([box], True)
    assert window.isWindowModified()
    window.scene.undo()
    assert not window.isWindowModified()


@pytest.mark.parametrize("value", ["yes", 1, None, []])
def test_a_pinned_that_is_not_true_or_false_is_refused(scene, value):
    data = {
        "format": "diagram-editor", "version": 1,
        "boxes": [{"id": "box-1", "name": "a", "x": 0, "y": 0, "pinned": value}],
        "arrows": [],
    }
    with pytest.raises(DiagramFileError, match="Box 1 has a \"pinned\""):
        document.load_dict(scene, data)


@pytest.mark.parametrize("seed", [204, 5, 33, 55, 82, 106, 126, 300, 301, 302])
@pytest.mark.parametrize("direction", ["left-to-right", "top-to-bottom"])
def test_random_diagrams_keep_their_pins_and_stay_clear(scene, seed, direction):
    import random

    rng = random.Random(seed)
    count = rng.randint(3, 70)
    boxes = [
        scene.add_box(QPointF(rng.uniform(-50, 50), rng.uniform(-50, 50)), f"b{i}")
        for i in range(count)
    ]
    for _ in range(rng.randint(0, int(count * 1.5))):
        source, target = rng.sample(boxes, 2)
        scene.add_arrow(source, target, "label" if rng.random() < 0.5 else "")
    chosen = rng.sample(boxes, rng.randint(1, min(6, count)))
    cells = rng.sample([(i, j) for i in range(8) for j in range(6)], len(chosen))
    for box, (i, j) in zip(chosen, cells):
        box.setPos(i * 220 - 800 + rng.uniform(-20, 20), j * 160 - 400 + rng.uniform(-20, 20))
    scene.set_pinned(chosen, True)
    pins = {box: box.pos() for box in chosen}

    scene.auto_layout(direction)

    assert {box: box.pos() for box in chosen} == pins
    assert_no_overlap(scene)
    assert_arrows_avoid_boxes(scene)
