"""Reading and writing diagram files.

A diagram is stored as UTF-8 JSON::

    {
      "format": "diagram-editor",
      "version": 1,
      "boxes": [{"id": "box-1", "name": "api-gateway", "x": 0.0, "y": 0.0}],
      "arrows": [{"source": "box-1", "target": "box-2", "label": "POST /orders",
                  "label_position": 0.25,
                  "route": [[-180.0, 0.0], [-60.0, 90.0]]}]
    }

Box positions are the box centres. ``label_position`` is how far along its
arrow a label sits, from 0 at the start to 1 at the tip; it is left out when
the label is in the middle (0.5), so older files and diffs stay unchanged.
``layout_direction`` ("top-to-bottom") says which way Layout runs; it is left
out for the default, left to right. ``route`` lists the points an arrow bends through, as set by Layout; it is left
out for straight arrows. A box that Layout must leave where it is has
``"pinned": true``; it is left out for boxes that aren't pinned. ``regions`` lists
the named frames drawn around groups of boxes, each as ``{"name": ..., "boxes":
[box ids]}``, with ``"pinned": true`` when Layout must leave the frame and its
boxes where they are and ``"collapsed": true`` when the region is folded to a
bar (its boxes keep their positions); it is left out when there are none. Box ids are kept across saves, and items
are written in the order they were created, so re-saving a diagram after a
small edit gives a small diff.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF

from diagram_editor.items import DEFAULT_LABEL_POSITION
from diagram_editor.layout import DIRECTIONS, LEFT_TO_RIGHT
from diagram_editor.scene import DiagramScene

FORMAT_NAME = "diagram-editor"
FORMAT_VERSION = 1
FILE_SUFFIX = ".json"


class DiagramFileError(Exception):
    """A diagram file could not be read or written."""


def to_dict(scene: DiagramScene) -> dict[str, Any]:
    data: dict[str, Any] = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "boxes": [_box_dict(box) for box in scene.boxes()],
        "arrows": [_arrow_dict(arrow) for arrow in scene.arrows()],
    }
    if scene.layout_direction != LEFT_TO_RIGHT:
        data["layout_direction"] = scene.layout_direction
    if scene.regions():
        order = scene.boxes()
        data["regions"] = [_region_dict(region, order) for region in scene.regions()]
    return data


def _box_dict(box) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": box.box_id,
        "name": box.name,
        "x": round(box.pos().x(), 2),
        "y": round(box.pos().y(), 2),
    }
    if box.pinned:
        entry["pinned"] = True
    return entry


def _region_dict(region, order) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": region.name,
        "boxes": [box.box_id for box in order if box in region.members],
    }
    if region.pinned:
        entry["pinned"] = True
    if region.collapsed:
        entry["collapsed"] = True
    return entry


def _arrow_dict(arrow) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "source": arrow.source.box_id,
        "target": arrow.target.box_id,
        "label": arrow.text,
    }
    position = round(arrow.label_position, 3)
    if position != DEFAULT_LABEL_POSITION:
        entry["label_position"] = position
    if arrow.waypoints:
        entry["route"] = [[round(p.x(), 2), round(p.y(), 2)] for p in arrow.waypoints]
    return entry


def to_json(data: dict[str, Any]) -> str:
    """Format a diagram with one box or arrow per line, so edits diff line by line."""

    def dump(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False)

    def items(key: str) -> str:
        entries = data.get(key, [])
        if not entries:
            return "[]"
        return "[\n" + ",\n".join(f"    {dump(entry)}" for entry in entries) + "\n  ]"

    direction = (
        f'  "layout_direction": {dump(data["layout_direction"])},\n'
        if "layout_direction" in data
        else ""
    )
    regions = f',\n  "regions": {items("regions")}' if data.get("regions") else ""
    return (
        "{\n"
        f'  "format": {dump(data["format"])},\n'
        f'  "version": {dump(data["version"])},\n'
        f"{direction}"
        f'  "boxes": {items("boxes")},\n'
        f'  "arrows": {items("arrows")}'
        f"{regions}\n"
        "}\n"
    )


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DiagramFileError(message)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate(data: Any) -> None:
    """Raise DiagramFileError unless ``data`` is a diagram this version can load."""
    _require(isinstance(data, dict), "The file does not contain a diagram.")
    _require(data.get("format") == FORMAT_NAME, "The file is not a diagram-editor diagram.")
    version = data.get("version")
    _require(_is_number(version), "The file has no format version.")
    _require(
        version <= FORMAT_VERSION,
        f"The file uses format version {version}, which is newer than this "
        f"program supports ({FORMAT_VERSION}).",
    )
    _require(
        data.get("layout_direction", LEFT_TO_RIGHT) in DIRECTIONS,
        f'"layout_direction" must be one of {", ".join(DIRECTIONS)}.',
    )
    boxes = data.get("boxes", [])
    arrows = data.get("arrows", [])
    _require(isinstance(boxes, list), '"boxes" must be a list.')
    _require(isinstance(arrows, list), '"arrows" must be a list.')

    ids: set[str] = set()
    for i, box in enumerate(boxes, start=1):
        where = f"Box {i}"
        _require(isinstance(box, dict), f"{where} is not an object.")
        box_id = box.get("id")
        _require(isinstance(box_id, str) and box_id != "", f"{where} has no id.")
        _require(box_id not in ids, f'{where} reuses the id "{box_id}".')
        ids.add(box_id)
        _require(isinstance(box.get("name", ""), str), f"{where} has a name that is not text.")
        _require(
            _is_number(box.get("x")) and _is_number(box.get("y")),
            f"{where} has no valid position.",
        )
        _require(
            isinstance(box.get("pinned", False), bool), f'{where} has a "pinned" that is not true or false.'
        )

    regions = data.get("regions", [])
    _require(isinstance(regions, list), '"regions" must be a list.')
    for i, region in enumerate(regions, start=1):
        where = f"Region {i}"
        _require(isinstance(region, dict), f"{where} is not an object.")
        _require(isinstance(region.get("name", ""), str), f"{where} has a name that is not text.")
        members = region.get("boxes")
        _require(
            isinstance(members, list) and len(members) > 0,
            f'{where} has no boxes; "boxes" must list at least one box id.',
        )
        for box_id in members:
            _require(
                isinstance(box_id, str) and box_id in ids,
                f'{where} lists a box that does not exist ("{box_id}").',
            )
        _require(len(set(members)) == len(members), f"{where} lists a box more than once.")
        _require(
            isinstance(region.get("pinned", False), bool),
            f'{where} has a "pinned" that is not true or false.',
        )
        _require(
            isinstance(region.get("collapsed", False), bool),
            f'{where} has a "collapsed" that is not true or false.',
        )

    for i, arrow in enumerate(arrows, start=1):
        where = f"Arrow {i}"
        _require(isinstance(arrow, dict), f"{where} is not an object.")
        for end in ("source", "target"):
            _require(
                arrow.get(end) in ids,
                f'{where} points to a box that does not exist ({end} "{arrow.get(end)}").',
            )
        _require(
            arrow["source"] != arrow["target"], f"{where} connects a box to itself."
        )
        _require(
            isinstance(arrow.get("label", ""), str), f"{where} has a label that is not text."
        )
        position = arrow.get("label_position", DEFAULT_LABEL_POSITION)
        _require(
            _is_number(position) and 0 <= position <= 1,
            f"{where} has a label position that is not between 0 and 1.",
        )
        route = arrow.get("route", [])
        _require(
            isinstance(route, list)
            and all(
                isinstance(p, list) and len(p) == 2 and all(_is_number(c) for c in p)
                for p in route
            ),
            f"{where} has a route that is not a list of [x, y] points.",
        )


def load_dict(scene: DiagramScene, data: Any) -> None:
    """Replace the scene's contents with ``data``. The scene is untouched if it is invalid."""
    validate(data)
    scene.clear_diagram()
    scene._set_layout_direction(data.get("layout_direction", LEFT_TO_RIGHT))
    by_id = {}
    for box in data.get("boxes", []):
        by_id[box["id"]] = scene.add_box(
            QPointF(box["x"], box["y"]),
            box.get("name", ""),
            box_id=box["id"],
            select=False,
            pinned=box.get("pinned", False),
        )
    for arrow in data.get("arrows", []):
        added = scene.add_arrow(
            by_id[arrow["source"]],
            by_id[arrow["target"]],
            arrow.get("label", ""),
            arrow.get("label_position", DEFAULT_LABEL_POSITION),
        )
        if added is not None and arrow.get("route"):
            added.set_waypoints(QPointF(x, y) for x, y in arrow["route"])
    folded = []
    for region in data.get("regions", []):
        added = scene.add_region(
            [by_id[box_id] for box_id in region["boxes"]],
            region.get("name", ""),
            pinned=region.get("pinned", False),
        )
        if added is not None and region.get("collapsed", False):
            folded.append(added)
    if folded:
        scene._apply_collapsed(folded, True)
    # Opening a file is not an edit; it starts a fresh history.
    scene.undo_stack.clear()


def load_file(scene: DiagramScene, path: str | os.PathLike) -> None:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise DiagramFileError(f"Could not read {path}: {error}") from error
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise DiagramFileError(
            f"The file is not valid JSON (line {error.lineno}, column {error.colno})."
        ) from error
    load_dict(scene, data)


def save_file(scene: DiagramScene, path: str | os.PathLike) -> None:
    """Write the diagram, replacing the file only once the new contents are fully written."""
    path = Path(path)
    text = to_json(to_dict(scene))
    temp_path = path.with_name(f".{path.name}.saving")
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except OSError as error:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise DiagramFileError(f"Could not save {path}: {error}") from error
