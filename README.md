Diagram editor: a desktop editor for large diagrams that can lay themselves out.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Run

```sh
.venv/bin/diagram-editor                 # start with an empty diagram
.venv/bin/diagram-editor orders.json     # open orders.json (created on first save if missing)
.venv/bin/python -m diagram_editor orders.json
```

## Using it

- **Add a box**: double-click empty canvas, or press Ctrl+B / click *Add Box*. Type the name, then Enter.
- **Rename**: double-click a box. Enter or Esc finishes.
- **Label an arrow** with what travels over it (`POST /orders`, `order.created`): double-click the arrow. The label sits at the arrow's midpoint and follows it; clear the text to remove it. Labels are drawn above boxes, so one whose arrow passes behind a box stays visible: drag it along its arrow to a clear spot. It keeps that spot (as a fraction of the way along the arrow) when boxes move and when the diagram is saved.
- **Move**: drag a box. Drag on empty canvas to select several, then drag them together.
- **Connect**: Shift-drag from one box to another, or switch to *Connect* mode (C) and drag. Esc goes back to *Select*. Arrows going both ways between two boxes are drawn side by side, each with its own label.
- **Reconnect**: drag an arrow's head or tail onto another box. The arrow keeps its label and label position. The box it would attach to is outlined while you drag; dropping on empty canvas or pressing Esc puts the arrow back. An end can't be dropped where it would loop back to the same box or duplicate an existing arrow.
- **Layout**: *Edit ▸ Layout*, the *Layout* toolbar button or Ctrl+L arranges the whole diagram in columns from left to right, or in rows from top to bottom: pick the direction in *Edit ▸ Layout Direction*, which lays the diagram out that way at once. The direction is saved in the diagram's file, so Layout on that diagram keeps running the same way (left to right unless you choose otherwise); choosing it is an undoable edit. Boxes that arrows join, directly or through others, are laid out together as one block. Separate systems become blocks of their own, stacked one under the other with their left edges lined up, and boxes with no arrows at all are set aside in a row (or rows, past 1,200 wide) below them. Within a block, every arrow points to a box in a later column (or lower row) and no boxes overlap. Boxes in each column are ordered to keep arrows from crossing. An arrow that skips columns, or whose straight line would run over another box, is routed through the free lanes between boxes instead, so no arrow crosses a box it isn't attached to. Columns are spaced to fit the labels of the arrows between them, and every label is moved to a place along its arrow where it covers no box and no other label (labels you dragged are moved too); if some can't be kept clear, the status bar says how many. Regions are kept together: Layout lays out each region's boxes as a unit, in a frame that holds no other box, and places the unit among the boxes and regions at its level like a box of its own (a region inside another is laid out inside it), so frames overlap only where one region lies inside another; an arrow that leaves a region goes out through its frame. Regions don't change which arrows are turned back to open a loop: that is decided on the boxes themselves, so a box that only a region's box calls (and that answers back) goes after the region's frame, as it would after the box. Regions whose boxes only partly overlap another region's can't both be kept together: the one created first is, and the other's frame may cover other boxes. A region with several pinned boxes is placed to fit them, and if they aren't where its layout puts them its frame stretches to hold them. The diagram keeps its centre, and the view zooms out to show all of it. It is one undo step. Boxes you drag afterwards keep their arrows' bends where Layout put them, so run Layout again to reroute; reconnecting an arrow makes it straight. Arrows that form a loop can't all point right; Layout turns the ones that go against the overall flow of the diagram (a callback from a worker back to a gateway, say), so a handful of them don't reshape everything else, and the status bar says how many point back.
- **Pin**: select boxes and press Ctrl+P, click *Pin*, use *Edit ▸ Pin* or right-click a box, to keep Layout from moving them; do the same on pinned boxes to unpin them. A pinned box is tinted amber and carries a drawing pin in its corner. Layout leaves pinned boxes exactly where they are and arranges the rest around them: boxes that are joined to a pinned box are laid out with it, so what it points to ends up after it and what points to it before it, and they are moved along their column to stay clear of it. Arrows that would cross a box on the way are routed round it. A system with no pinned box goes below everything else, and with any box pinned the diagram is not re-centred. You can pin a region too: select its frame (alone or with boxes) and pin as above. Layout then leaves the frame and every box in it exactly where it is, including boxes you add to the region later, and arranges everything else around it; a pinned frame is tinted amber with a pin on its title bar. Taking a box out of a pinned region frees it; unpinning the region frees them all. The boxes of a pinned region aren't marked as pinned themselves: the region holds them. Arrows between boxes of a pinned region keep their bends and their labels where you left them; other labels keep clear of those, and arrows that leave the region are still laid out. You can still drag a pinned box or region yourself, and it stays pinned where you drop it. The pin is saved in the file and pinning or unpinning is an undoable edit. Arrows to or from pinned boxes may point whichever way the pins dictate; Layout doesn't move a pinned box to make them point right.
- **Regions**: select boxes and press Ctrl+G (or the *Group into Region* toolbar button, *Edit ▸ Group into Region*, or right-click a box) to frame them in a region, such as a team or a network zone, and type its name on the bar along the top of the frame. The frame always fits its boxes, so it follows them when they move or grow. Drag the frame by its border or title bar to move all its boxes (and the bends of the arrows between them) in one undoable step; the inside of the frame is left for what is in it, so you can still drag-select, add boxes and double-click there. Double-click the frame to rename it. A box can be in several regions, and a region holding all the boxes of another is drawn larger around it. To add boxes to a region, select them together with the region's frame and choose *Edit ▸ Add to Selected Region*; *Remove from Region* takes selected boxes out of their regions (a region left with no boxes is deleted). Deleting a region (select its frame, Delete) leaves its boxes; deleting a box takes it out of its regions. Membership is what you set: dragging a box across a frame doesn't change it, the frame just stretches to fit. Layout keeps regions together (see *Layout*).
- **Delete**: select boxes or arrows and press Delete. Deleting a box removes its arrows.
- **Undo / redo**: Ctrl+Z and Ctrl+Shift+Z (or Ctrl+Y), or the *Edit* menu, which names the step. Every change is undoable: adding, naming, moving, connecting, labelling and deleting. Undoing a delete brings back the boxes with all their arrows and labels. While you are typing a name, Ctrl+Z undoes the typing. Opening a file or starting a new diagram starts a fresh history.
- **Zoom**: Ctrl+scroll wheel, Ctrl+= / Ctrl+- / Ctrl+0.
- **Files**: *File* menu or Ctrl+N (new), Ctrl+O (open), Ctrl+S (save), Ctrl+Shift+S (save as). You're asked before unsaved changes are thrown away.

## File format

Diagrams are saved as readable JSON, so they diff well in version control:

```json
{
  "format": "diagram-editor",
  "version": 1,
  "boxes": [
    {"id": "box-1", "name": "api-gateway", "x": -300.0, "y": 0.0},
    {"id": "box-2", "name": "orders-service", "x": 0.0, "y": 0.0}
  ],
  "arrows": [
    {"source": "box-1", "target": "box-2", "label": "POST /orders"}
  ]
}
```

`x` and `y` are the centre of the box. A box Layout must leave where it is also has `"pinned": true` after `"y"`; it is left out for boxes that aren't pinned. A diagram with regions also has a top-level `"regions"` list after `"arrows"`, each `{"name": "Payments team", "boxes": ["box-1", "box-2"]}` naming the boxes the frame surrounds, plus `"pinned": true` for a region Layout must leave where it is; it is left out when there are none. A diagram laid out top to bottom also has `"layout_direction": "top-to-bottom"` after `"version"`; it is left out for the default, left to right. An arrow routed by Layout also has `"route"`, a list of `[x, y]` points it bends through; it is left out for straight arrows. An arrow whose label has been dragged away from the middle also has `"label_position"`, from 0 at the arrow's start to 1 at its tip; it is left out for labels in the middle. Box ids stay the same across saves, and items keep their order, so a small edit produces a small diff.

## Tests

```sh
.venv/bin/python -m pytest
```
