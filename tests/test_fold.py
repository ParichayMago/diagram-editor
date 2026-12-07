import json

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from diagram_editor import document
from diagram_editor.document import DiagramFileError

from test_interaction import drag, vp_point


def payments(scene):
    """Three boxes in a "Payments" region, one box and arrows to and inside it."""
    gateway = scene.add_box(QPointF(-400, 0), "gateway")
    ledger = scene.add_box(QPointF(0, 0), "ledger")
    refunds = scene.add_box(QPointF(300, 0), "refunds")
    cards = scene.add_box(QPointF(0, 200), "cards")
    into = scene.add_arrow(gateway, ledger, "charge")
    inside = scene.add_arrow(ledger, refunds, "refund")
    out = scene.add_arrow(cards, gateway, "report")
    region = scene.add_region([ledger, refunds, cards], "Payments")
    return region, gateway, ledger, refunds, cards, (into, inside, out)


def spots(boxes):
    return [(b.pos().x(), b.pos().y()) for b in boxes]


def test_folding_hides_boxes_and_leaves_a_bar(scene):
    region, gateway, ledger, refunds, cards, _ = payments(scene)
    frame = region.frame()
    before = spots([gateway, ledger, refunds, cards])
    scene.set_collapsed([region], True)
    assert region.collapsed and region.isVisible()
    assert not any(b.isVisible() for b in (ledger, refunds, cards))
    assert gateway.isVisible()
    bar = region.frame()
    assert bar.height() < frame.height() / 2 and bar.width() < frame.width()
    assert bar.center().x() == pytest.approx(frame.center().x(), abs=0.01)
    assert bar.center().y() == pytest.approx(frame.center().y(), abs=0.01)
    assert spots([gateway, ledger, refunds, cards]) == before


def test_unfolding_restores_frame_and_positions(scene):
    region, gateway, ledger, refunds, cards, _ = payments(scene)
    frame = region.frame()
    before = spots([gateway, ledger, refunds, cards])
    scene.set_collapsed([region], True)
    scene.set_collapsed([region], False)
    assert region.frame() == frame
    assert all(b.isVisible() for b in (ledger, refunds, cards))
    assert spots([gateway, ledger, refunds, cards]) == before


def test_fold_is_one_undo_step_with_a_name(scene):
    region = payments(scene)[0]
    scene.set_collapsed([region], True)
    assert scene.undo_stack.undoText() == "Fold “Payments”"
    scene.undo()
    assert not region.collapsed and all(b.isVisible() for b in region.members)
    assert scene.undo_stack.redoText() == "Fold “Payments”"
    scene.redo()
    assert region.collapsed and not region.members[0].isVisible()
    scene.set_collapsed([region], False)
    assert scene.undo_stack.undoText() == "Unfold “Payments”"


def test_arrows_to_hidden_boxes_end_at_the_bar(scene):
    region, gateway, ledger, refunds, cards, (into, inside, out) = payments(scene)
    straight = into.endpoints()
    scene.set_collapsed([region], True)
    bar = region.frame()
    start, tip = into.endpoints()
    assert bar.adjusted(-1, -1, 1, 1).contains(tip) and not bar.adjusted(2, 2, -2, -2).contains(tip)
    assert tip != straight[1]
    assert inside.endpoints() is None
    assert not inside.label.isVisible()
    assert into.label.isVisible() and out.label.isVisible()
    scene.set_collapsed([region], False)
    assert into.endpoints() == straight
    assert inside.endpoints() is not None and inside.label.isVisible()


def test_hidden_boxes_cannot_be_clicked_or_selected(scene):
    region, _, ledger, *_ = payments(scene)
    ledger.setSelected(True)
    scene.set_collapsed([region], True)
    assert scene.selected_boxes() == []
    assert scene.box_at(ledger.pos()) is None


def test_dragging_the_bar_moves_the_boxes(window):
    scene = window.scene
    region, gateway, ledger, refunds, cards, _ = payments(scene)
    scene.set_collapsed([region], True)
    bar = region.frame()
    before = spots([ledger, refunds, cards])
    center = bar.center()
    drag(window, QPointF(center.x(), bar.top() + 3), QPointF(center.x() + 120, bar.top() + 63))
    after = spots([ledger, refunds, cards])
    moved = [(x - 120, y - 60) for x, y in after]
    assert moved == [pytest.approx(p, abs=1.0) for p in before]
    assert region.frame().center().x() == pytest.approx(center.x() + 120, abs=1.0)
    scene.undo()
    assert spots([ledger, refunds, cards]) == before


def test_clicking_the_triangle_folds_and_unfolds(window):
    scene = window.scene
    region = payments(scene)[0]
    viewport = window.view.viewport()
    QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier, vp_point(window, region.toggle_rect().center()))
    assert region.collapsed
    QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier, vp_point(window, region.toggle_rect().center()))
    assert not region.collapsed
    assert scene.undo_stack.count() >= 2


def test_fold_action_follows_selection(window):
    scene = window.scene
    region = payments(scene)[0]
    assert not window.fold_action.isEnabled()
    scene.clearSelection()
    region.setSelected(True)
    assert window.fold_action.isEnabled() and window.fold_action.text() == "Fold Region"
    window.fold_action.trigger()
    assert region.collapsed
    assert window.fold_action.text() == "Unfold Region"
    window.fold_action.trigger()
    assert not region.collapsed


def test_deleting_a_folded_region_brings_its_boxes_back(scene):
    region, _, ledger, *_ = payments(scene)
    scene.set_collapsed([region], True)
    scene.clearSelection()
    region.setSelected(True)
    scene.delete_selected()
    assert ledger.isVisible()
    scene.undo()
    assert region.collapsed and not ledger.isVisible()


def test_nested_regions_fold_independently(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(300, 0), "b")
    c = scene.add_box(QPointF(600, 0), "c")
    inner = scene.add_region([a, b], "inner")
    outer = scene.add_region([a, b, c], "outer")
    full = outer.frame()

    scene.set_collapsed([inner], True)
    assert not a.isVisible() and c.isVisible()
    assert inner.isVisible() and outer.isVisible()
    assert outer.frame().contains(inner.frame()) and outer.frame().contains(c.scene_rect())

    scene.set_collapsed([outer], True)
    assert inner.collapsed and not inner.isVisible() and outer.isVisible()
    assert not c.isVisible()

    scene.set_collapsed([outer], False)
    assert inner.isVisible() and inner.collapsed and c.isVisible() and not a.isVisible()
    scene.set_collapsed([inner], False)
    assert outer.frame() == full


def test_layout_runs_while_folded(scene):
    region, gateway, ledger, refunds, cards, _ = payments(scene)
    scene.set_collapsed([region], True)
    scene.auto_layout()
    assert region.collapsed and not ledger.isVisible() and region.isVisible()
    scene.set_collapsed([region], False)
    frame = region.frame()
    assert all(frame.contains(b.scene_rect()) for b in (ledger, refunds, cards))
    assert not frame.intersects(gateway.scene_rect())


def test_show_all_ignores_hidden_boxes(window):
    scene = window.scene
    near = scene.add_box(QPointF(0, 0), "near")
    far = scene.add_box(QPointF(6000, 0), "far")
    region = scene.add_region([far], "far away")
    scene.set_collapsed([region], True)
    window.view.show_all()
    assert window.view.mapToScene(window.view.viewport().rect()).boundingRect().contains(
        region.frame()
    )
    scene.set_collapsed([region], False)
    window.view.show_all()
    assert window.view.zoom() < 1.0


def test_find_counts_boxes_in_folded_regions(window):
    scene = window.scene
    region, gateway, ledger, *_ = payments(scene)
    scene.set_collapsed([region], True)
    window.find_action.trigger()
    bar = window.find_bar
    QTest.keyClicks(bar.edit, "ledger")
    assert bar.matches == [] and bar.current is None
    assert bar.count_label.text() == "1 in folded regions"
    bar.edit.clear()
    QTest.keyClicks(bar.edit, "g")
    assert gateway in bar.matches and ledger not in bar.matches
    assert "folded" in bar.count_label.text()
    scene.set_collapsed([region], False)
    assert ledger in bar.matches


def test_fold_state_is_saved_and_restored(scene, tmp_path):
    region, gateway, ledger, refunds, cards, _ = payments(scene)
    scene.set_collapsed([region], True)
    data = document.to_dict(scene)
    assert data["regions"][0]["collapsed"] is True
    assert {b["name"]: (b["x"], b["y"]) for b in data["boxes"]}["ledger"] == (0.0, 0.0)

    path = tmp_path / "d.json"
    document.save_file(scene, path)
    document.load_file(scene, path)
    loaded = scene.regions()[0]
    assert loaded.collapsed and loaded.name == "Payments"
    names = {b.name: b for b in scene.boxes()}
    assert not names["ledger"].isVisible() and names["gateway"].isVisible()
    assert names["ledger"].pos() == QPointF(0, 0)
    assert not scene.undo_stack.canUndo()
    scene.set_collapsed([loaded], False)
    assert names["ledger"].isVisible()


def test_unfolded_regions_do_not_write_collapsed(scene):
    payments(scene)
    assert "collapsed" not in document.to_dict(scene)["regions"][0]


def test_collapsed_must_be_true_or_false(scene):
    payments(scene)
    data = json.loads(json.dumps(document.to_dict(scene)))
    data["regions"][0]["collapsed"] = "yes"
    with pytest.raises(DiagramFileError):
        document.validate(data)


def test_overview_skips_hidden_boxes(window):
    scene = window.scene
    region = payments(scene)[0]
    far = scene.add_box(QPointF(9000, 0), "far")
    scene.add_to_region(region, [far])
    overview = window.view.overview
    assert overview._world().contains(far.scene_rect())
    scene.set_collapsed([region], True)
    world = overview._world()
    assert world.contains(region.frame()) and not world.contains(far.scene_rect())
    assert not overview.grab().isNull()


def order_api_to_payments(scene):
    api = scene.add_box(QPointF(-500, 0), "Order API")
    other = scene.add_box(QPointF(-500, 300), "Audit")
    ledger = scene.add_box(QPointF(0, 0), "ledger")
    refunds = scene.add_box(QPointF(300, 0), "refunds")
    cards = scene.add_box(QPointF(0, 200), "cards")
    arrows = [
        scene.add_arrow(api, ledger, "charge"),
        scene.add_arrow(api, refunds, "refund"),
        scene.add_arrow(api, cards),
    ]
    region = scene.add_region([ledger, refunds, cards], "Payments")
    return region, api, other, (ledger, refunds, cards), arrows


def test_arrows_to_one_folded_region_are_drawn_as_one_with_a_count(scene):
    region, api, other, hidden, arrows = order_api_to_payments(scene)
    scene.set_collapsed([region], True)
    first, second, third = arrows
    assert first.bundle() == arrows and first.bundle_size() == 3
    assert first.endpoints() is not None
    assert second.endpoints() is None and third.endpoints() is None
    assert first._badge_text() == "×3" and not first._badge.isNull()
    assert not any(a.label.isVisible() for a in arrows)
    assert first.path().boundingRect().width() > 0 and second.path().isEmpty()


def test_tooltip_lists_where_the_connections_go(scene):
    region, api, other, hidden, arrows = order_api_to_payments(scene)
    assert arrows[0].toolTip() == ""
    scene.set_collapsed([region], True)
    lines = arrows[0].toolTip().splitlines()
    assert lines == [
        "3 connections:",
        "Order API → ledger  (charge)",
        "Order API → refunds  (refund)",
        "Order API → cards",
        "Click to list them all and jump to one.",
    ]
    scene.set_collapsed([region], False)
    assert arrows[0].toolTip() == "" and all(a.endpoints() is not None for a in arrows)
    assert arrows[0]._badge.isNull() and arrows[0].bundle_size() == 1


def test_a_single_arrow_to_a_folded_region_still_names_its_target(scene):
    region, api, other, (ledger, *_), arrows = order_api_to_payments(scene)
    audit = scene.add_arrow(other, ledger, "audit")
    scene.set_collapsed([region], True)
    assert audit.bundle_size() == 1 and audit._badge.isNull()
    assert audit.toolTip() == "Audit → ledger  (audit)\nClick to jump to it."
    assert audit.label.isVisible()


def test_bundles_are_per_direction_and_per_outside_box(scene):
    region, api, other, (ledger, refunds, cards), arrows = order_api_to_payments(scene)
    back = scene.add_arrow(refunds, api, "receipt")
    audit = scene.add_arrow(other, cards)
    scene.set_collapsed([region], True)
    assert back.bundle() == [back] and audit.bundle() == [audit]
    assert arrows[0].bundle_size() == 3
    # Going both ways, the two lines are drawn side by side.
    forward, backward = arrows[0].endpoints(), back.endpoints()
    assert forward[0] != backward[1] and forward[1] != backward[0]


def test_bundle_follows_arrows_added_deleted_and_reconnected(scene):
    region, api, other, (ledger, refunds, cards), arrows = order_api_to_payments(scene)
    scene.set_collapsed([region], True)
    extra = scene.add_arrow(other, ledger)
    assert arrows[0].bundle_size() == 3 and extra.bundle_size() == 1

    scene.remove_arrow(arrows[1])
    assert arrows[0].bundle_size() == 2 and arrows[0]._badge_text() == "×2"
    scene.undo()
    assert arrows[0].bundle_size() == 3 and arrows[1].endpoints() is None

    scene.reconnect_arrow(arrows[2], "source", other)
    assert arrows[0].bundle_size() == 2
    assert extra.bundle() == [arrows[2], extra]
    assert arrows[2].endpoints() is not None and extra.endpoints() is None


def test_arrows_to_a_folded_region_cannot_be_selected_or_edited(scene):
    region, api, other, hidden, arrows = order_api_to_payments(scene)
    arrows[0].setSelected(True)
    scene.set_collapsed([region], True)
    assert scene.selectedItems() == []
    assert not arrows[0].flags() & arrows[0].GraphicsItemFlag.ItemIsSelectable
    arrows[0].start_editing()
    assert not arrows[0].label.is_editing()
    scene.set_collapsed([region], False)
    assert arrows[0].flags() & arrows[0].GraphicsItemFlag.ItemIsSelectable


def test_hovering_the_badge_shows_the_tooltip_text(window):
    scene = window.scene
    region, api, other, hidden, arrows = order_api_to_payments(scene)
    scene.set_collapsed([region], True)
    badge_center = arrows[0]._badge.center()
    assert scene.arrow_at(badge_center) is arrows[0]


def many_links(scene, count=15):
    api = scene.add_box(QPointF(-600, 0), "Order API")
    services = [scene.add_box(QPointF(300 * (i % 5), 150 * (i // 5)), f"svc-{i}") for i in range(count)]
    for service in services:
        scene.add_arrow(api, service)
    region = scene.add_region(services, "Payments")
    return region, api, services


def test_tooltip_is_capped_but_the_list_has_every_connection(scene):
    region, api, services = many_links(scene)
    scene.set_collapsed([region], True)
    arrow = scene.arrows()[0]
    lines = arrow.toolTip().splitlines()
    assert lines[0] == "15 connections:" and "… and 3 more" in lines
    choices = scene.connection_choices(arrow)
    assert [text for text, _ in choices] == [f"Order API → svc-{i}" for i in range(15)]


def test_picking_a_connection_unfolds_selects_and_shows_the_service(window):
    scene = window.scene
    region, api, services = many_links(scene)
    scene.set_collapsed([region], True)
    window.view.zoom_by(0.2)
    arrow = scene.arrows()[0]
    chosen = dict(scene.connection_choices(arrow))["Order API → svc-13"]
    chosen()
    target = services[13]
    assert not region.collapsed and target.isVisible()
    assert scene.selected_boxes() == [target]
    center = window.view.visible_center()
    assert abs(center.x() - target.pos().x()) <= 2 and abs(center.y() - target.pos().y()) <= 2
    assert window.view.zoom() == 1.0
    assert scene.undo_stack.undoText() == "Show “svc-13”"
    scene.undo()
    assert region.collapsed and not target.isVisible()


def test_picking_keeps_other_folded_regions_folded(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(300, 0), "b")
    c = scene.add_box(QPointF(600, 0), "c")
    src = scene.add_box(QPointF(-400, 0), "src")
    arrow = scene.add_arrow(src, a)
    inner = scene.add_region([a, b], "inner")
    outer = scene.add_region([a, b, c], "outer")
    unrelated = scene.add_region([src], "other")
    scene.set_collapsed([inner, outer, unrelated], True)
    scene.reveal_box(a)
    assert not inner.collapsed and not outer.collapsed and unrelated.collapsed
    assert a.isVisible() and src.fold_target() is unrelated


def test_clicking_the_badge_pops_up_the_list(window, monkeypatch):
    scene = window.scene
    region, api, services = many_links(scene, 4)
    scene.set_collapsed([region], True)
    arrow = scene.arrows()[0]
    seen = {}

    def fake_exec(menu):
        seen["texts"] = [a.text() for a in menu.actions() if not a.isSeparator()]
        return [a for a in menu.actions() if a.text() == "Order API → svc-2"][0]

    monkeypatch.setattr(scene, "run_menu", lambda menu, pos: fake_exec(menu))
    QTest.mouseClick(
        window.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp_point(window, arrow._badge.center())
    )
    assert seen["texts"][0] == "4 connections: pick one to show its service"
    assert seen["texts"][1:] == [f"Order API → svc-{i}" for i in range(4)]
    assert not region.collapsed and scene.selected_boxes() == [services[2]]


def test_dismissing_the_list_changes_nothing(window, monkeypatch):
    scene = window.scene
    region, api, services = many_links(scene, 3)
    scene.set_collapsed([region], True)
    arrow = scene.arrows()[0]
    count = scene.undo_stack.count()
    monkeypatch.setattr(scene, "run_menu", lambda menu, pos: None)
    QTest.mouseClick(
        window.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp_point(window, arrow._badge.center())
    )
    assert region.collapsed and scene.undo_stack.count() == count


def test_clicking_a_single_arrow_to_a_folded_region_offers_its_target(window, monkeypatch):
    scene = window.scene
    region, api, other, (ledger, *_), arrows = order_api_to_payments(scene)
    audit = scene.add_arrow(other, ledger, "audit")
    scene.set_collapsed([region], True)
    start, end = audit.endpoints()
    middle = (start + end) / 2
    monkeypatch.setattr(
        scene, "run_menu", lambda menu, pos: [x for x in menu.actions() if "audit" in x.text()][0]
    )
    QTest.mouseClick(window.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp_point(window, middle))
    assert not region.collapsed and scene.selected_boxes() == [ledger]


def test_connections_between_two_folded_regions_offer_both_services(scene):
    a = scene.add_box(QPointF(0, 0), "a")
    b = scene.add_box(QPointF(400, 0), "b")
    arrow = scene.add_arrow(a, b, "link")
    left = scene.add_region([a], "left")
    right = scene.add_region([b], "right")
    scene.set_collapsed([left, right], True)
    (text, submenu), = scene.connection_choices(arrow)
    assert text == "a → b  (link)"
    assert [t for t, _ in submenu] == ["Show “a”", "Show “b”"]
    dict(submenu)["Show “b”"]()
    assert not right.collapsed and left.collapsed and scene.selected_boxes() == [b]


def test_clicking_a_folded_arrows_label_lists_connections_too(window, monkeypatch):
    scene = window.scene
    region, api, other, (ledger, *_), arrows = order_api_to_payments(scene)
    audit = scene.add_arrow(other, ledger, "audit")
    scene.set_collapsed([region], True)
    label_center = audit.label.sceneBoundingRect().center()
    shown = []
    monkeypatch.setattr(
        scene, "run_menu", lambda menu, pos: shown.append([a.text() for a in menu.actions()]) or None
    )
    before = audit.label_position
    drag(window, label_center, label_center + QPointF(40, 0))
    QTest.mouseClick(window.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp_point(window, label_center))
    assert shown and shown[-1][-1] == "Audit → ledger  (audit)"
    assert audit.label_position == before


def view_center(window):
    c = window.view.visible_center()
    return c.x(), c.y()


def one_pixel(window):
    """Centring rounds to whole screen pixels, so views match to within one."""
    return 2.0 / window.view.zoom()


def test_undoing_a_jump_puts_the_view_and_selection_back(window):
    scene = window.scene
    region, api, services = many_links(scene)
    scene.set_collapsed([region], True)
    scene.clearSelection()
    api.setSelected(True)
    window.view.zoom_by(0.2)
    window.view.centerOn(QPointF(-300, 40))
    zoom_before, center_before = window.view.zoom(), view_center(window)
    arrow = scene.arrows()[0]

    dict(scene.connection_choices(arrow))["Order API → svc-13"]()
    target = services[13]
    zoom_after, center_after = window.view.zoom(), view_center(window)
    assert zoom_after == 1.0 and scene.selected_boxes() == [target]

    scene.undo()
    assert region.collapsed and not target.isVisible()
    assert window.view.zoom() == zoom_before
    assert view_center(window) == pytest.approx(center_before, abs=one_pixel(window))
    assert scene.selected_boxes() == [api]

    scene.redo()
    assert not region.collapsed and scene.selected_boxes() == [target]
    assert window.view.zoom() == zoom_after
    assert view_center(window) == pytest.approx(center_after, abs=one_pixel(window))

    scene.undo()
    scene.redo()
    scene.undo()
    assert window.view.zoom() == zoom_before
    assert view_center(window) == pytest.approx(center_before, abs=one_pixel(window))


def test_other_undo_steps_leave_the_view_alone(window):
    scene = window.scene
    region, api, services = many_links(scene)
    scene.set_collapsed([region], True)
    window.view.zoom_by(0.5)
    window.view.centerOn(QPointF(700, 500))
    zoom, center = window.view.zoom(), view_center(window)
    scene.undo()
    assert not region.collapsed
    assert window.view.zoom() == zoom and view_center(window) == pytest.approx(center, abs=one_pixel(window))


def test_jumping_between_two_folded_ends_and_undoing(window, monkeypatch):
    scene = window.scene
    a = scene.add_box(QPointF(0, 0), "orders")
    a2 = scene.add_box(QPointF(0, 150), "carts")
    b = scene.add_box(QPointF(1500, 0), "ledger")
    b2 = scene.add_box(QPointF(1500, 150), "refunds")
    scene.add_arrow(a, b, "charge")
    scene.add_arrow(a2, b2, "refund")
    shop = scene.add_region([a, a2], "Shop")
    payments = scene.add_region([b, b2], "Payments")
    scene.set_collapsed([shop, payments], True)
    arrow = scene.arrows()[0]
    assert arrow.bundle_size() == 2 and arrow._badge_text() == "×2"
    window.view.zoom_by(0.3)
    window.view.centerOn(shop.frame().center())
    zoom, center = window.view.zoom(), view_center(window)
    tooltip = arrow.toolTip()

    picked = {}

    def pick_ledger(menu):
        entries = [x for x in menu.actions() if not x.isSeparator() and x.isEnabled()]
        assert [x.text() for x in entries] == ["orders → ledger  (charge)", "carts → refunds  (refund)"]
        submenu = entries[0].menu()
        assert [x.text() for x in submenu.actions()] == ["Show “orders”", "Show “ledger”"]
        picked["menu"] = True
        return submenu.actions()[1]

    monkeypatch.setattr(scene, "run_menu", lambda menu, pos: pick_ledger(menu))
    QTest.mouseClick(
        window.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp_point(window, arrow._badge.center())
    )
    assert picked
    assert not payments.collapsed and shop.collapsed
    assert scene.selected_boxes() == [b] and b.isVisible() and not a.isVisible()
    assert window.view.zoom() == 1.0
    assert view_center(window) == pytest.approx((b.pos().x(), b.pos().y()), abs=one_pixel(window))
    # The connection now runs from the folded Shop to the open ledger box.
    assert scene.arrows()[0].endpoints() is not None and scene.arrows()[0].bundle_size() == 1
    assert scene.arrows()[1].toolTip() != tooltip

    scene.undo()
    assert payments.collapsed and shop.collapsed
    assert not b.isVisible() and scene.selected_boxes() == []
    assert window.view.zoom() == zoom
    assert view_center(window) == pytest.approx(center, abs=one_pixel(window))
    assert arrow.bundle_size() == 2 and arrow.toolTip() == tooltip
    assert not arrow._badge.isNull()

    scene.redo()
    assert not payments.collapsed and shop.collapsed and scene.selected_boxes() == [b]
    assert window.view.zoom() == 1.0
