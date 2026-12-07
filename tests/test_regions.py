import json

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest

from diagram_editor import document, items
from diagram_editor.document import DiagramFileError

from conftest import double_click
from test_interaction import drag, vp_point


def three_boxes(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(300, 0), "b")
    c = scene.add_box(QPointF(300, 200), "c")
    return a, b, c


def spot(box):
    return (box.pos().x(), box.pos().y())


def title_point(region):
    frame = region.frame()
    return QPointF(frame.right() - 20, frame.top() + items.REGION_TITLE_HEIGHT / 2)


# Creating

def test_a_region_frames_its_boxes_with_room_to_spare(scene):
    a, b, c = three_boxes(scene)
    region = scene.add_region([a, b], "Payments team")
    frame = region.frame()
    for box in (a, b):
        assert frame.contains(box.scene_rect())
    assert not frame.intersects(c.scene_rect())
    assert frame.left() < a.scene_rect().left() - 10
    assert frame.top() < a.scene_rect().top() - items.REGION_TITLE_HEIGHT
    assert region.name == "Payments team"
    assert region.members == [a, b]
    assert scene.regions() == [region]


def test_a_region_needs_boxes(scene):
    assert scene.add_region([]) is None
    assert scene.regions() == []


def test_the_frame_follows_its_boxes_when_they_move_or_grow(scene):
    a, b, _ = three_boxes(scene)
    region = scene.add_region([a, b], "team")
    before = region.frame()
    b.setPos(700, 100)
    assert region.frame().right() > before.right() + 300
    assert region.frame().contains(b.scene_rect())
    width = region.frame().width()
    a.name = "a much longer name that makes this box a good deal wider than before"
    assert region.frame().width() > width


def test_a_long_name_widens_the_frame(scene):
    a, _, _ = three_boxes(scene)
    region = scene.add_region([a], "x")
    narrow = region.frame().width()
    region.name = "A very long name for a region around a single box"
    assert region.frame().width() > narrow


def test_group_selected_names_the_new_region_straight_away(window):
    scene = window.scene
    a, b, c = three_boxes(scene)
    a.setSelected(True)
    b.setSelected(True)
    c.setSelected(False)
    window.group_action.trigger()
    region = scene.regions()[0]
    assert region.members == [a, b]
    assert region.label.is_editing()
    assert scene.selected_regions() == [region]
    QTest.keyClicks(window.view.viewport(), "Core")
    QTest.keyClick(window.view.viewport(), Qt.Key_Return)
    assert region.name == "Core"
    # Creating and naming is one step.
    assert scene.undo_stack.undoText() == "Add region “Core”"
    scene.undo()
    assert scene.regions() == []
    assert a.regions == [] and b.regions == []


def test_group_needs_selected_boxes(window):
    a, _, _ = three_boxes(window.scene)
    window.scene.clearSelection()
    assert not window.group_action.isEnabled()
    a.setSelected(True)
    assert window.group_action.isEnabled()


def test_regions_can_overlap_and_nest(scene):
    a, b, c = three_boxes(scene)
    inner = scene.add_region([a, b], "team")
    outer = scene.add_region([a, b, c], "zone")
    other = scene.add_region([b, c], "other team")
    assert outer.frame().contains(inner.frame())
    assert outer.frame().top() < inner.frame().top() - items.REGION_TITLE_HEIGHT / 2
    assert b.regions == [inner, outer, other]
    assert scene.nesting_height(outer) == 1 and scene.nesting_height(inner) == 0


# Dragging

def test_dragging_the_frame_moves_its_boxes(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-100, 0), "a")
    b = scene.add_box(center + QPointF(100, 0), "b")
    c = scene.add_box(center + QPointF(100, 300), "c")
    region = scene.add_region([a, b], "team")
    before = {box: spot(box) for box in (a, b, c)}
    drag(window, title_point(region), title_point(region) + QPointF(60, 90))
    for box in (a, b):
        assert spot(box) == pytest.approx((before[box][0] + 60, before[box][1] + 90), abs=2)
    assert spot(c) == before[c]
    assert region.frame().contains(a.scene_rect())


def test_dragging_the_border_moves_the_boxes_too(window):
    scene = window.scene
    a = scene.add_box(window.view.visible_center(), "a")
    region = scene.add_region([a], "team")
    frame = region.frame()
    grab = QPointF(frame.left() + 3, frame.center().y())
    assert scene.region_at(grab) is region
    start = spot(a)
    drag(window, grab, grab + QPointF(-80, 40))
    assert spot(a) == pytest.approx((start[0] - 80, start[1] + 40), abs=2)


def test_a_region_drag_is_one_undo_step_that_moves_arrows_bends_too(window):
    scene = window.scene
    center = window.view.visible_center()
    a = scene.add_box(center + QPointF(-100, 0), "a")
    b = scene.add_box(center + QPointF(100, 0), "b")
    c = scene.add_box(center + QPointF(100, 300), "c")
    inside = scene.add_arrow(a, b)
    inside.set_waypoints([center + QPointF(0, -60), center + QPointF(20, -60)])
    leaving = scene.add_arrow(b, c)
    leaving.set_waypoints([center + QPointF(150, 100)])
    region = scene.add_region([a, b], "team")
    depth = scene.undo_stack.index()
    bends = [QPointF(p) for p in inside.waypoints]
    away = [QPointF(p) for p in leaving.waypoints]
    start = {box: spot(box) for box in (a, b)}

    drag(window, title_point(region), title_point(region) + QPointF(0, 120))

    assert scene.undo_stack.index() == depth + 1
    assert scene.undo_stack.undoText() == "Move region “team”"
    assert inside.waypoints[0].y() == pytest.approx(bends[0].y() + 120, abs=2)
    assert leaving.waypoints == away
    scene.undo()
    assert {box: spot(box) for box in (a, b)} == start
    assert inside.waypoints == bends
    scene.redo()
    assert spot(a)[1] == pytest.approx(start[a][1] + 120, abs=2)


def test_a_click_on_a_frame_selects_it_without_moving_anything(window):
    scene = window.scene
    a = scene.add_box(window.view.visible_center(), "a")
    region = scene.add_region([a], "team")
    scene.clearSelection()
    depth = scene.undo_stack.index()
    point = title_point(region)
    QTest.mouseClick(window.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp_point(window, point))
    assert region.isSelected()
    assert scene.undo_stack.index() == depth


def test_the_inside_of_a_frame_is_left_for_what_is_in_it(window):
    scene = window.scene
    a = scene.add_box(window.view.visible_center() + QPointF(-150, 0), "a")
    b = scene.add_box(window.view.visible_center() + QPointF(150, 0), "b")
    region = scene.add_region([a, b], "team")
    gap = QPointF(window.view.visible_center().x(), a.pos().y() + 10)
    assert region.frame().contains(gap)
    assert scene.region_at(gap) is None
    # Double-clicking there adds a box, as on the open canvas.
    double_click(window.view.viewport(), vp_point(window, gap))
    assert len(scene.boxes()) == 3
    QTest.keyClick(window.view.viewport(), Qt.Key_Escape)


def test_double_clicking_the_frame_renames_the_region(window):
    scene = window.scene
    a = scene.add_box(window.view.visible_center(), "a")
    region = scene.add_region([a], "old")
    double_click(window.view.viewport(), vp_point(window, title_point(region)))
    assert len(scene.boxes()) == 1
    assert region.label.is_editing()
    QTest.keyClicks(window.view.viewport(), "new")
    QTest.keyClick(window.view.viewport(), Qt.Key_Return)
    assert region.name == "new"
    assert scene.undo_stack.undoText() == "Rename region"
    scene.undo()
    assert region.name == "old"


# Membership

def test_add_to_region_and_remove_from_region(window):
    scene = window.scene
    a, b, c = three_boxes(scene)
    region = scene.add_region([a, b], "team")
    scene.clearSelection()
    c.setSelected(True)
    assert not window.add_to_region_action.isEnabled()
    region.setSelected(True)
    assert window.add_to_region_action.isEnabled()
    window.add_to_region_action.trigger()
    assert region.members == [a, b, c] and c.regions == [region]
    assert region.frame().contains(c.scene_rect())
    assert scene.undo_stack.undoText() == "Add 1 box to “team”"
    assert not window.add_to_region_action.isEnabled()

    scene.clearSelection()
    b.setSelected(True)
    assert window.remove_from_region_action.isEnabled()
    window.remove_from_region_action.trigger()
    assert region.members == [a, c] and b.regions == []
    scene.undo()
    assert region.members == [a, b, c] and b.regions == [region]
    scene.undo()
    assert region.members == [a, b]


def test_removing_the_last_box_deletes_the_region_and_undo_brings_it_back(scene):
    a, b, _ = three_boxes(scene)
    region = scene.add_region([a], "solo")
    other = scene.add_region([a, b], "pair")
    scene.remove_from_regions([a])
    assert scene.regions() == [other] and other.members == [b]
    assert a.regions == []
    assert scene.undo_stack.undoText().startswith("Remove 1 box from regions")
    scene.undo()
    assert scene.regions() == [region, other]
    assert set(a.regions) == {region, other} and other.members == [a, b]


# Deleting

def test_deleting_a_region_leaves_its_boxes(scene):
    a, b, _ = three_boxes(scene)
    arrow = scene.add_arrow(a, b)
    region = scene.add_region([a, b], "team")
    scene.clearSelection()
    region.setSelected(True)
    scene.delete_selected()
    assert scene.regions() == []
    assert scene.boxes()[:2] == [a, b] and scene.arrows() == [arrow]
    assert a.regions == [] and b.regions == []
    assert scene.undo_stack.undoText() == "Delete region “team”"
    scene.undo()
    assert scene.regions() == [region] and region.members == [a, b]
    assert a.regions == [region]
    assert region.scene() is scene


def test_deleting_a_box_takes_it_out_of_its_regions(scene):
    a, b, c = three_boxes(scene)
    team = scene.add_region([a, b], "team")
    zone = scene.add_region([b, c], "zone")
    scene.remove_box(b)
    assert team.members == [a] and zone.members == [c]
    assert team.frame().contains(a.scene_rect())
    scene.undo()
    assert team.members == [a, b] and zone.members == [b, c]
    assert set(b.regions) == {team, zone}
    assert team.frame().contains(b.scene_rect())


def test_deleting_a_regions_only_box_deletes_the_region_and_undo_restores_its_place(scene):
    a, b, c = three_boxes(scene)
    first = scene.add_region([b], "first")
    second = scene.add_region([a], "second")
    third = scene.add_region([c], "third")
    scene.remove_box(a)
    assert scene.regions() == [first, third]
    scene.undo()
    assert scene.regions() == [first, second, third]
    assert second.members == [a] and a.regions == [second]
    assert second.scene() is scene
    scene.redo()
    assert scene.regions() == [first, third] and a.scene() is None


def test_deleting_a_box_and_its_region_together(scene):
    a, b, _ = three_boxes(scene)
    region = scene.add_region([a], "solo")
    scene.clearSelection()
    a.setSelected(True)
    region.setSelected(True)
    scene.delete_selected()
    assert a not in scene.boxes()
    assert scene.regions() == []
    scene.undo()
    assert scene.regions() == [region] and a in scene.boxes()


def test_clearing_the_diagram_removes_regions(scene):
    a, _, _ = three_boxes(scene)
    scene.add_region([a], "x")
    scene.clear_diagram()
    assert scene.regions() == [] and scene.boxes() == []


# Layout

def test_layout_keeps_frames_around_their_boxes(scene):
    a, b, c = three_boxes(scene)
    scene.add_arrow(a, b)
    scene.add_arrow(b, c)
    region = scene.add_region([a, c], "team")
    scene.auto_layout()
    assert region.frame().contains(a.scene_rect()) and region.frame().contains(c.scene_rect())
    scene.undo()
    assert region.frame().contains(a.scene_rect()) and region.frame().contains(c.scene_rect())


# Look

def render(scene, rect):
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    scene.render(painter, QRectF(image.rect()), rect)
    painter.end()
    return image


def test_a_region_is_drawn_as_a_tinted_frame_with_its_name_on_a_bar(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    scene.clearSelection()
    area = QRectF(-200, -150, 400, 300)
    plain = render(scene, area)
    region = scene.add_region([a], "Payments")
    scene.clearSelection()
    framed = render(scene, area)
    frame = region.frame()

    def at(image, point):
        p = point - area.topLeft()
        return image.pixelColor(int(p.x()), int(p.y())).name()

    inside = QPointF(frame.left() + 10, frame.bottom() - 10)
    assert at(plain, inside) == "#ffffff" and at(framed, inside) != "#ffffff"
    bar = QPointF(frame.right() - 10, frame.top() + 6)
    assert at(framed, bar) != at(framed, inside)
    # Something is drawn where the name is.
    name = region.label.sceneBoundingRect()
    dark = [
        (x, y)
        for x in range(int(name.left()), int(name.right()))
        for y in range(int(name.top()), int(name.bottom()))
        if framed.pixelColor(int(x - area.left()), int(y - area.top())).lightness() < 120
    ]
    assert dark


# Saving

def test_regions_are_saved_and_loaded(scene, make_window, tmp_path):
    a, b, c = three_boxes(scene)
    scene.add_region([c, a], "Team “Pay” é")
    scene.add_region([a, b, c], "")
    path = tmp_path / "regions.json"
    document.save_file(scene, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["regions"] == [
        {"name": "Team “Pay” é", "boxes": ["box-1", "box-3"]},
        {"name": "", "boxes": ["box-1", "box-2", "box-3"]},
    ]
    text = path.read_text(encoding="utf-8")
    assert '  "regions": [\n    {"name": "Team “Pay” é", "boxes": ["box-1", "box-3"]},\n' in text

    other = make_window()
    assert other.load(path)
    regions = other.scene.regions()
    boxes = other.scene.boxes()
    assert [r.name for r in regions] == ["Team “Pay” é", ""]
    assert regions[0].members == [boxes[0], boxes[2]]
    assert boxes[0].regions == regions
    assert document.to_dict(other.scene) == document.to_dict(scene)
    assert not other.scene.undo_stack.canUndo()
    document.save_file(other.scene, tmp_path / "again.json")
    assert (tmp_path / "again.json").read_text(encoding="utf-8") == text
    # And the loaded frame follows its boxes.
    boxes[2].setPos(900, 900)
    assert regions[0].frame().contains(boxes[2].scene_rect())


def test_a_diagram_without_regions_is_written_as_before(scene, tmp_path):
    three_boxes(scene)
    path = tmp_path / "plain.json"
    document.save_file(scene, path)
    assert "regions" not in path.read_text(encoding="utf-8")


def test_moved_boxes_are_saved_with_the_region_still_around_them(scene, make_window, tmp_path):
    a, b, _ = three_boxes(scene)
    region = scene.add_region([a, b], "team")
    scene.move_boxes({a: QPointF(-400, -400)})
    path = tmp_path / "moved.json"
    document.save_file(scene, path)
    other = make_window()
    other.load(path)
    reloaded = other.scene.regions()[0]
    assert reloaded.frame() == region.frame()


def test_regions_survive_pins_and_layout_direction_in_the_same_file(scene, make_window, tmp_path):
    a, b, _ = three_boxes(scene)
    scene.set_pinned([a], True)
    scene.add_region([a, b], "team")
    scene.auto_layout("top-to-bottom")
    path = tmp_path / "all.json"
    document.save_file(scene, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["layout_direction"] == "top-to-bottom" and data["boxes"][0]["pinned"]
    assert data["regions"][0]["boxes"] == ["box-1", "box-2"]


def test_creating_a_region_marks_the_diagram_as_changed(window, tmp_path):
    a, _, _ = three_boxes(window.scene)
    window.scene.undo_stack.setClean()
    assert not window.isWindowModified()
    window.scene.add_region([a], "x")
    assert window.isWindowModified()
    window.scene.undo()
    assert not window.isWindowModified()


def broken(**region):
    return {
        "format": "diagram-editor", "version": 1,
        "boxes": [{"id": "box-1", "name": "a", "x": 0, "y": 0}],
        "arrows": [], "regions": [region],
    }


@pytest.mark.parametrize(
    "region, message",
    [
        ({"name": "x", "boxes": []}, "Region 1 has no boxes"),
        ({"name": "x"}, "Region 1 has no boxes"),
        ({"name": "x", "boxes": ["box-9"]}, 'Region 1 lists a box that does not exist ("box-9")'),
        ({"name": "x", "boxes": ["box-1", "box-1"]}, "Region 1 lists a box more than once"),
        ({"name": 5, "boxes": ["box-1"]}, "Region 1 has a name that is not text"),
    ],
)
def test_bad_regions_are_refused_and_leave_the_diagram_alone(scene, region, message):
    a, _, _ = three_boxes(scene)
    with pytest.raises(DiagramFileError, match=message.replace("(", r"\(").replace(")", r"\)")):
        document.load_dict(scene, broken(**region))
    assert a in scene.boxes()


def test_regions_must_be_a_list(scene):
    data = broken(name="x", boxes=["box-1"])
    data["regions"] = {"name": "x"}
    with pytest.raises(DiagramFileError, match='"regions" must be a list'):
        document.load_dict(scene, data)
