import json
import random

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from diagram_editor import document, items
from diagram_editor.document import DiagramFileError

from test_region_layout import (
    assert_tidy, crossed_frames, order_diagram, random_diagram, strays,
)


def spots(boxes):
    return {key: (box.pos().x(), box.pos().y()) for key, box in boxes.items()}


def laid_out_order(scene, direction="left-to-right"):
    boxes = order_diagram(scene)
    scene.auto_layout(direction)
    return boxes


def region_named(scene, name):
    return next(r for r in scene.regions() if r.name == name)


# Pinning the region

def test_a_selected_region_can_be_pinned_and_unpinned(window):
    scene = window.scene
    laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.clearSelection()
    assert not window.pin_action.isEnabled()
    region.setSelected(True)
    assert window.pin_action.isEnabled() and window.pin_action.text() == "Pin"
    window.pin_action.trigger()
    assert region.pinned
    assert scene.undo_stack.undoText() == "Pin “Fulfilment team”"
    assert window.pin_action.text() == "Unpin"
    window.pin_action.trigger()
    assert not region.pinned
    assert scene.undo_stack.undoText() == "Unpin “Fulfilment team”"
    scene.undo()
    assert region.pinned
    scene.undo()
    assert not region.pinned


def test_pinning_the_region_does_not_pin_its_boxes_one_by_one(scene):
    boxes = laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.set_pinned([region], True)
    assert not any(box.pinned for box in boxes.values())
    assert all(scene.is_held(boxes[k]) for k in ("fulfil", "warehouse", "shipping"))
    assert not scene.is_held(boxes["orders"])


def test_boxes_and_regions_selected_together_are_pinned_together(scene):
    boxes = laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.clearSelection()
    region.setSelected(True)
    boxes["events"].setSelected(True)
    assert scene.pin_verb() == "Pin"
    scene.toggle_pin_selected()
    assert region.pinned and boxes["events"].pinned
    assert scene.undo_stack.undoText() == "Pin 2 items"
    scene.toggle_pin_selected()
    assert not region.pinned and not boxes["events"].pinned


def test_the_pin_verb_needs_every_selected_thing_pinned(scene):
    boxes = laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.set_pinned([region], True)
    scene.clearSelection()
    region.setSelected(True)
    assert scene.pin_verb() == "Unpin"
    boxes["events"].setSelected(True)
    assert scene.pin_verb() == "Pin"


# Layout

@pytest.mark.parametrize("direction", ["left-to-right", "top-to-bottom"])
def test_layout_leaves_a_pinned_region_and_everything_in_it_exactly_where_it_is(scene, direction):
    boxes = laid_out_order(scene, direction)
    region = region_named(scene, "Fulfilment team")
    scene.set_pinned([region], True)
    frame = region.frame()
    held = {k: boxes[k].pos() for k in ("fulfil", "warehouse", "shipping")}
    # Scramble everything else.
    rng = random.Random(7)
    for key, box in boxes.items():
        if key not in held:
            box.setPos(rng.uniform(-800, 800), rng.uniform(-800, 800))
    scene.auto_layout(direction)
    assert region.frame() == frame
    assert {k: boxes[k].pos() for k in held} == held
    assert_tidy(scene)
    # The others were laid out around it.
    assert not any(
        frame.intersects(box.scene_rect()) for key, box in boxes.items() if key not in held
    )


def test_a_box_added_to_a_pinned_region_later_is_held_too(scene):
    boxes = laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.set_pinned([region], True)
    frame = region.frame()
    extra = scene.add_box(QPointF(frame.center().x(), frame.bottom() + 60), "Returns")
    scene.add_to_region(region, [extra])
    assert not extra.pinned and scene.is_held(extra)
    grown = region.frame()
    assert grown.contains(extra.scene_rect()) and grown != frame
    at = (extra.pos().x(), extra.pos().y())
    scene.auto_layout()
    assert (extra.pos().x(), extra.pos().y()) == at
    assert region.frame() == grown
    assert strays(scene) == []


def test_taking_a_box_out_of_a_pinned_region_frees_it(scene):
    boxes = laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.set_pinned([region], True)
    scene.remove_from_regions([boxes["shipping"]])
    assert not scene.is_held(boxes["shipping"])
    assert scene.is_held(boxes["fulfil"])


def test_unpinning_the_region_lets_layout_move_it_again(scene):
    boxes = laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.set_pinned([region], True)
    scene.auto_layout("top-to-bottom")
    held = spots(boxes)
    scene.set_pinned([region], False)
    scene.auto_layout()
    assert spots(boxes) != held
    assert_tidy(scene)


def test_a_pinned_region_inside_an_unpinned_one(scene):
    boxes = order_diagram(scene)
    inner = region_named(scene, "Payments team")
    outer = scene.add_region(
        [boxes[k] for k in ("gateway", "cart", "orders", "payments", "fraud", "ledger")], "Money"
    )
    scene.auto_layout()
    scene.set_pinned([inner], True)
    frame = inner.frame()
    scene.auto_layout("top-to-bottom")
    assert inner.frame() == frame
    assert outer.frame().contains(frame)
    assert_tidy(scene)


def test_a_pinned_region_holding_pinned_boxes_and_another_pinned_region(scene):
    boxes = laid_out_order(scene)
    a = region_named(scene, "Orders team")
    b = region_named(scene, "Fulfilment team")
    scene.set_pinned([a, b, boxes["events"]], True)
    before = (a.frame(), b.frame(), boxes["events"].pos())
    scene.auto_layout()
    assert (a.frame(), b.frame(), boxes["events"].pos()) == before
    assert_tidy(scene)


def test_everything_pinned_by_region_means_nothing_moves(scene):
    boxes = laid_out_order(scene)
    scene.set_pinned(scene.regions(), True)
    for key in ("events", "inventory"):
        scene.set_pinned([boxes[key]], True)
    before = spots(boxes)
    scene.auto_layout("top-to-bottom")
    assert spots(boxes) == before


def test_laying_out_twice_with_a_pinned_region_changes_nothing(scene):
    boxes = laid_out_order(scene)
    scene.set_pinned([region_named(scene, "Payments team")], True)
    scene.auto_layout()
    first = spots(boxes)
    scene.auto_layout()
    assert spots(boxes) == first


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_random_diagrams_with_a_pinned_region(scene, seed):
    random_diagram(scene, seed, count=40, teams=4, nested=seed % 2 == 0)
    scene.auto_layout()
    top = [
        r for r in scene.regions()
        if not any(set(r.members) < set(o.members) for o in scene.regions())
    ]
    chosen = random.Random(seed).sample(top, 2)
    scene.set_pinned(chosen, True)
    held = {b: (b.pos().x(), b.pos().y()) for r in chosen for b in r.members}
    frames = {r: r.frame() for r in chosen}
    rng = random.Random(seed)
    for box in scene.boxes():
        if box not in held:
            box.setPos(rng.uniform(-900, 900), rng.uniform(-900, 900))
    scene.auto_layout()
    assert {b: (b.pos().x(), b.pos().y()) for b in held} == held
    assert {r: r.frame() for r in chosen} == frames
    assert_tidy(scene)


# Look

def render(scene, rect):
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    scene.render(painter, QRectF(image.rect()), rect)
    painter.end()
    return image


def test_a_pinned_frame_looks_pinned(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    region = scene.add_region([a], "team")
    scene.clearSelection()
    area = region.frame().adjusted(-10, -10, 10, 10)
    plain = render(scene, area)
    scene.set_pinned([region], True)
    pinned = render(scene, area)
    assert plain != pinned

    def at(image, point):
        p = point - area.topLeft()
        return image.pixelColor(int(p.x()), int(p.y())).name()

    frame = region.frame()
    inside = QPointF(frame.left() + 8, frame.bottom() - 8)
    assert at(pinned, inside) != at(plain, inside)
    # The pin head sits at the right end of the title bar.
    head = QPointF(frame.right() - 16, frame.top() + items.REGION_TITLE_HEIGHT / 2 - 2)
    assert at(pinned, head) == items.PINNED_BORDER.name()
    assert at(plain, head) != items.PINNED_BORDER.name()
    # The boxes inside don't look pinned: the frame holds them.
    assert not a.pinned
    scene.undo()
    assert render(scene, area) == plain


# Saving

def test_a_pinned_region_is_saved_and_loaded(scene, make_window, tmp_path):
    laid_out_order(scene)
    scene.set_pinned([region_named(scene, "Fulfilment team")], True)
    path = tmp_path / "pinned.json"
    document.save_file(scene, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    flags = {r["name"]: r.get("pinned") for r in data["regions"]}
    assert flags == {"Orders team": None, "Payments team": None, "Fulfilment team": True}
    assert all("pinned" not in b for b in data["boxes"])
    line = next(
        l for l in path.read_text(encoding="utf-8").splitlines() if "Fulfilment team" in l
    )
    assert line.strip().rstrip(",").endswith('"pinned": true}')

    other = make_window()
    assert other.load(path)
    loaded = {r.name: r.pinned for r in other.scene.regions()}
    assert loaded == {"Orders team": False, "Payments team": False, "Fulfilment team": True}
    assert document.to_dict(other.scene) == document.to_dict(scene)
    assert not other.scene.undo_stack.canUndo()
    # The loaded pin still holds.
    region = region_named(other.scene, "Fulfilment team")
    frame = region.frame()
    other.scene.auto_layout("top-to-bottom")
    assert region.frame() == frame


def test_regions_that_are_not_pinned_are_written_as_before(scene, tmp_path):
    laid_out_order(scene)
    path = tmp_path / "plain.json"
    document.save_file(scene, path)
    assert "pinned" not in path.read_text(encoding="utf-8")


def test_pinning_a_region_marks_the_diagram_as_changed(window):
    scene = window.scene
    laid_out_order(scene)
    scene.undo_stack.setClean()
    assert not window.isWindowModified()
    scene.set_pinned([scene.regions()[0]], True)
    assert window.isWindowModified()
    scene.undo()
    assert not window.isWindowModified()


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_a_region_pinned_that_is_not_true_or_false_is_refused(scene, value):
    data = {
        "format": "diagram-editor", "version": 1,
        "boxes": [{"id": "box-1", "name": "a", "x": 0, "y": 0}],
        "arrows": [],
        "regions": [{"name": "x", "boxes": ["box-1"], "pinned": value}],
    }
    with pytest.raises(DiagramFileError, match='Region 1 has a "pinned"'):
        document.load_dict(scene, data)


def test_deleting_and_undoing_keeps_a_regions_pin(scene):
    laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    scene.set_pinned([region], True)
    scene.clearSelection()
    region.setSelected(True)
    scene.delete_selected()
    scene.undo()
    assert region.pinned and region in scene.regions()


# Arrows inside a pinned region

def fulfilment_with_pickup(scene):
    """The order diagram, laid out, with a pickup step the user dragged under Warehouse
    and an arrow to it whose label they placed by hand."""
    boxes = laid_out_order(scene)
    region = region_named(scene, "Fulfilment team")
    warehouse = boxes["warehouse"]
    boxes["shipping"].setPos(boxes["shipping"].pos() + QPointF(0, 160))
    pickup = scene.add_box(warehouse.pos() + QPointF(0, 100), "Book pickup")
    scene.add_to_region(region, [pickup])
    arrow = scene.add_arrow(warehouse, pickup, "book pickup")
    arrow.set_label_position(0.3)
    scene.add_arrow(boxes["fulfil"], pickup, "request")
    return boxes, region, pickup, arrow


def label_spot(arrow):
    return arrow.label.sceneBoundingRect()


def test_arrows_between_the_boxes_of_a_pinned_region_stay_as_they_were(scene):
    boxes, region, pickup, arrow = fulfilment_with_pickup(scene)
    bend = [QPointF(boxes["warehouse"].pos().x() + 70, boxes["warehouse"].pos().y() + 60)]
    arrow.set_waypoints(bend)
    scene.set_pinned([region], True)
    frame = region.frame()
    before = {
        a: ([QPointF(p) for p in a.waypoints], a.label_position, label_spot(a))
        for a in scene.arrows() if a.source in region.members and a.target in region.members
    }
    assert len(before) == 4
    scene.auto_layout()
    scene.auto_layout("top-to-bottom")
    assert region.frame() == frame
    for a, (waypoints, position, spot) in before.items():
        assert a.waypoints == waypoints
        assert a.label_position == position
        assert label_spot(a) == spot


def test_the_arrow_the_user_bent_and_labelled_is_left_alone_even_when_layout_would_route_it_elsewhere(scene):
    boxes, region, pickup, arrow = fulfilment_with_pickup(scene)
    scene.set_pinned([region], True)
    straight = list(arrow.waypoints)
    position = arrow.label_position
    rect = label_spot(arrow)
    scene.auto_layout()
    assert arrow.waypoints == straight == []
    assert arrow.label_position == position == 0.3
    assert label_spot(arrow) == rect
    assert not any(
        region.frame().intersects(box.scene_rect()) for box in scene.boxes()
        if box not in region.members
    )


def test_arrows_leaving_a_pinned_region_are_still_laid_out(scene):
    boxes, region, pickup, arrow = fulfilment_with_pickup(scene)
    scene.set_pinned([region], True)
    for key, box in boxes.items():
        if key not in ("fulfil", "warehouse", "shipping"):
            box.setPos(box.pos() + QPointF(1500, -900))
    incoming = next(a for a in scene.arrows() if a.source is boxes["events"])
    incoming.label_position = 0.9
    scene.auto_layout()
    assert incoming.label_position != 0.9 or incoming.waypoints
    assert_tidy(scene)


def test_other_labels_keep_clear_of_a_label_in_a_pinned_region(scene):
    boxes, region, pickup, arrow = fulfilment_with_pickup(scene)
    scene.set_pinned([region], True)
    scene.auto_layout()
    kept = label_spot(arrow)
    for other in scene.arrows():
        if other is not arrow and other.text and other.label.isVisible():
            assert not label_spot(other).intersects(kept)


def test_the_kept_arrows_and_labels_come_back_with_undo_and_redo(scene):
    boxes, region, pickup, arrow = fulfilment_with_pickup(scene)
    scene.set_pinned([region], True)
    scene.auto_layout()
    scene.undo()
    assert arrow.waypoints == [] and arrow.label_position == 0.3
    scene.redo()
    assert arrow.waypoints == [] and arrow.label_position == 0.3


def test_arrows_in_a_region_that_is_not_pinned_are_laid_out_as_before(scene):
    boxes, region, pickup, arrow = fulfilment_with_pickup(scene)
    scene.auto_layout()
    assert_tidy(scene)


def test_arrows_between_two_pinned_boxes_outside_a_pinned_region_are_still_routed(scene):
    boxes = laid_out_order(scene)
    scene.set_pinned([boxes["orders"], boxes["payments"]], True)
    scene.auto_layout()
    assert_tidy(scene)
