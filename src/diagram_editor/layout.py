"""Automatic layered layout: boxes in columns, left to right, following the arrows.

Boxes that arrows join, directly or through other boxes, are laid out together
as one block. Separate blocks are stacked one under the other, and boxes with
no arrows go in rows of their own below.

Top to bottom is the same layout turned on its side: boxes in rows instead of
columns, with every arrow pointing to a box in a lower row.

This module knows nothing about Qt. It takes box sizes and arrows as plain
numbers and indices and returns where each box's centre should go.

Every arrow points to a box in a later column than the one it starts from,
except where a loop of arrows makes that impossible. To lay out a loop, the
layout treats one arrow of it as running the other way; that arrow is counted
in ``LayoutResult.backward_arrows`` and is drawn pointing back to the left.
Which arrow that is follows the overall flow of the diagram: a few arrows that
go against it, such as callbacks from the back of a platform to the front, are
the ones turned round, and the rest of the diagram keeps its layers.

Steps: break loops, put each box in the column after its latest predecessor,
order the boxes in each column to reduce crossing arrows, then stack the boxes
of each column with a gap between them.

An arrow that skips columns, or whose straight line would cross a box it has
nothing to do with, is given a route: a list of points to pass through. Each
such arrow reserves a lane in every column it crosses, a free strip between two
boxes (or above or below them all), and runs along it. The slanted parts of a
route lie in the empty gaps between columns, so a route never touches a box.
Arrows whose straight line is already clear get no route.

Boxes can be pinned. A block that holds pinned boxes is moved to best fit them, the
pinned boxes are put back exactly where they were, and the boxes of the block
that would be on top of them (or within a gap of them) slide along their column
to clear them. Arrows whose route or straight line now crosses a box are sent
round it. Blocks without a pinned box are stacked below everything else.

Regions keep their boxes together. Each region is laid out as a diagram of its own
(the boxes and inner regions directly in it, with the arrows between them) and then
stands in for a single box the size of its frame in the diagram around it, so no
other box or frame can come within a gap of it. An arrow into or out of a region
passes through its frame, and goes round the boxes between its box and the frame.

Arrow labels are given room too: each gap between columns is made wide enough
for the labels of the arrows that cross it, and ``choose_label_spots`` then
finds a place along each arrow where its label covers no box and no other label.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

LEFT_TO_RIGHT = "left-to-right"
TOP_TO_BOTTOM = "top-to-bottom"
DIRECTIONS = (LEFT_TO_RIGHT, TOP_TO_BOTTOM)

LAYER_GAP = 120.0
# Space between one block of connected boxes and the next below it.
BLOCK_GAP = 100.0
# Boxes without arrows share a row up to this wide, or as wide as the widest block if that is wider.
LOOSE_ROW_WIDTH = 1200.0
# Space kept on each side of a label that sits between two columns.
LABEL_MARGIN = 12.0
# Space kept between a label and the boxes and labels near it.
LABEL_CLEARANCE = 4.0
LABEL_CELL = 128.0
NODE_GAP = 40.0
SWEEPS = 12
# Distance between neighbouring lanes in a column, which carry arrows only.
LANE_GAP = 14.0
# How much clearance a straight arrow needs from the boxes it passes to stay straight.
CLEARANCE = 8.0


@dataclass(frozen=True)
class LayoutResult:
    # Centre of each box, in the order the sizes were given.
    centers: list[tuple[float, float]]
    # Arrows that point left (or stay in one column) because they close a loop.
    backward_arrows: int
    layers: list[int]
    # For each arrow, in the order given, the points it must pass through from
    # its source to its target; empty when a straight line is clear.
    routes: list[list[tuple[float, float]]]
    # What to add to a block's own coordinates to get the diagram's, when some
    # of its boxes are pinned; (0, 0) otherwise.
    offset: tuple[float, float] = (0.0, 0.0)


Pin = tuple[float, float]
Rect = tuple[float, float, float, float]  # left, top, right, bottom
# A region: the boxes in its frame, how far the frame stands off the boxes at
# the sides and bottom, how far above them (room for the title bar), how wide it
# is at least, and how far it stands off the frame of a region inside it at the
# sides and bottom, and above.
RegionSpec = tuple[list[int], float, float, float, float, float]


def layered_layout(
    sizes: list[tuple[float, float]],
    arrows: list[tuple[int, int]],
    label_sizes: list[tuple[float, float]] | None = None,
    spread: float = 1.0,
    direction: str = LEFT_TO_RIGHT,
    pins: dict[int, Pin] | None = None,
    regions: list[RegionSpec] | None = None,
    turn_hint: frozenset[tuple[int, int]] = frozenset(),
) -> LayoutResult:
    """Place boxes of the given (width, height) sizes. ``arrows`` are (source, target) indices.

    Each group of boxes joined by arrows, directly or through others, is laid
    out as a block of its own. The blocks are stacked one under the other, in
    the order of their first boxes, and boxes with no arrows at all are set
    aside in rows below them.

    ``label_sizes`` gives each arrow's label size, (0, 0) for none; the gaps
    between columns (rows, top to bottom) are widened to fit them. ``spread``
    scales every gap between columns. ``direction`` is LEFT_TO_RIGHT or TOP_TO_BOTTOM.

    ``pins`` maps boxes to a centre they must keep. Pinned boxes take part in
    the layout like any other (so the boxes they connect to end up on the right
    side of them), but each block that holds a pinned box is placed where its
    pinned boxes are, and the other boxes of the block are moved along their
    column to clear them. Blocks without a pinned box go below everything
    else. The result is in the diagram's own coordinates; nothing is
    re-centred.

    ``regions`` keep boxes together: each region's boxes are laid out as a unit,
    side by side with the other boxes and regions at its level, so that its
    frame (see ``RegionSpec``) holds no box that isn't in it, and frames overlap
    only where one region lies inside another. That takes regions whose boxes
    are either all in another region or in none of its boxes; of regions that
    cross, the first given is kept and the rest are ignored.

    ``turn_hint`` holds (source, target) pairs of boxes whose arrow is the one to
    turn round when a loop has to be opened and the layout has no better reason
    to choose, such as arrows that another layout of the same boxes turned.
    """
    count = len(sizes)
    labels = list(label_sizes or [])
    labels += [(0.0, 0.0)] * (len(arrows) - len(labels))
    if regions:
        result = _layout_regions(sizes, arrows, labels, spread, direction, pins or {}, regions)
        if result is not None:
            return result
    block_of, block_boxes, block_arrows = _group_blocks(count, arrows)

    if pins:
        return _layout_around_pins(
            sizes, arrows, labels, spread, direction, pins, block_of, block_boxes, block_arrows,
            turn_hint,
        )

    centers: list[tuple[float, float]] = [(0.0, 0.0)] * count
    layers = [0] * count
    routes: list[list[tuple[float, float]]] = [[] for _ in arrows]
    order = sorted(block_arrows, key=lambda b: block_boxes[b][0])
    backward, top, widest = _stack_blocks(
        order, block_boxes, block_arrows, sizes, arrows, labels, spread, direction,
        centers, layers, routes, 0.0, 0.0, turn_hint,
    )
    loose = [box for box in range(count) if block_of[box] not in block_arrows]
    _set_aside(sizes, loose, centers, top, widest)
    return LayoutResult(centers, backward, layers, routes)


def _group_blocks(count: int, arrows: list[tuple[int, int]]):
    """The block each box belongs to, the boxes of each block and the arrows of each block."""
    block_of = _connected_blocks(count, arrows)
    block_boxes: dict[int, list[int]] = {}
    for box in range(count):
        block_boxes.setdefault(block_of[box], []).append(box)
    block_arrows: dict[int, list[int]] = {}
    for number, (source, _) in enumerate(arrows):
        block_arrows.setdefault(block_of[source], []).append(number)
    return block_of, block_boxes, block_arrows


def _stack_blocks(
    order, block_boxes, block_arrows, sizes, arrows, labels, spread, direction,
    centers, layers, routes, top: float, left: float, turn_hint=frozenset(),
) -> tuple[int, float, float]:
    """Lay out each block of ``order`` and stack them one under the other from
    ``top``, their left edges at ``left``. Fills in ``centers``, ``layers`` and
    ``routes``; returns how many arrows point back, where the next block would
    start and how wide the widest block is."""
    backward = 0
    widest = 0.0
    for block in order:
        boxes = block_boxes[block]
        local = {box: i for i, box in enumerate(boxes)}
        numbers = block_arrows[block]
        result = _layout_block(
            [sizes[box] for box in boxes],
            [(local[arrows[n][0]], local[arrows[n][1]]) for n in numbers],
            [labels[n] for n in numbers],
            spread,
            direction,
            hint=_local_hint(turn_hint, local),
        )
        points = [
            (x - sizes[box][0] / 2, y - sizes[box][1] / 2)
            for box, (x, y) in zip(boxes, result.centers)
        ] + [
            (x + sizes[box][0] / 2, y + sizes[box][1] / 2)
            for box, (x, y) in zip(boxes, result.centers)
        ]
        points += [point for n, route in zip(numbers, result.routes) for point in route]
        block_left = min(x for x, _ in points)
        right = max(x for x, _ in points)
        shift = (left - block_left, top - min(y for _, y in points))
        for box, (x, y), layer in zip(boxes, result.centers, result.layers):
            centers[box] = (x + shift[0], y + shift[1])
            layers[box] = layer
        for n, route in zip(numbers, result.routes):
            routes[n] = [(x + shift[0], y + shift[1]) for x, y in route]
        backward += result.backward_arrows
        top += max(y for _, y in points) - min(y for _, y in points) + BLOCK_GAP
        widest = max(widest, right - block_left)
    return backward, top, widest


def _box_rect(size: tuple[float, float], center: tuple[float, float]) -> Rect:
    return (
        center[0] - size[0] / 2, center[1] - size[1] / 2,
        center[0] + size[0] / 2, center[1] + size[1] / 2,
    )


def _local_hint(hint, local: dict[int, int]) -> frozenset[tuple[int, int]]:
    """The pairs of ``hint`` that lie among the boxes numbered by ``local``, renumbered."""
    return frozenset(
        (local[source], local[target])
        for source, target in hint
        if source in local and target in local
    )


def _layout_around_pins(
    sizes, arrows, labels, spread, direction, pins, block_of, block_boxes, block_arrows,
    turn_hint=frozenset(),
) -> LayoutResult:
    """Layout with pinned boxes where they are; see ``layered_layout``."""
    count = len(sizes)
    centers: list[tuple[float, float]] = [(0.0, 0.0)] * count
    layers = [0] * count
    routes: list[list[tuple[float, float]]] = [[] for _ in arrows]
    for box, point in pins.items():
        centers[box] = point
    pinned_rects = {box: _box_rect(sizes[box], point) for box, point in pins.items()}

    order = sorted(block_arrows, key=lambda b: block_boxes[b][0])
    anchored = [b for b in order if any(box in pins for box in block_boxes[b])]
    free = [b for b in order if b not in anchored]

    backward = 0
    placed: list[Rect] = []  # boxes of blocks already placed around their pins
    for block in anchored:
        boxes = block_boxes[block]
        local = {box: i for i, box in enumerate(boxes)}
        numbers = block_arrows[block]
        result = _layout_block(
            [sizes[box] for box in boxes],
            [(local[arrows[n][0]], local[arrows[n][1]]) for n in numbers],
            [labels[n] for n in numbers],
            spread,
            direction,
            {local[box]: pins[box] for box in boxes if box in pins},
            [rect for box, rect in pinned_rects.items() if box not in local] + placed,
            _local_hint(turn_hint, local),
        )
        dx, dy = result.offset
        for box, (x, y), layer in zip(boxes, result.centers, result.layers):
            if box not in pins:
                centers[box] = (x + dx, y + dy)
                placed.append(_box_rect(sizes[box], centers[box]))
            layers[box] = layer
        for n, route in zip(numbers, result.routes):
            routes[n] = [(x + dx, y + dy) for x, y in route]
        backward += result.backward_arrows

    # A box that was moved to make room, or a pinned one the layout didn't expect
    # where it is, can leave an arrow's route over some other box.
    shown = {box: _box_rect(sizes[box], centers[box]) for box in pins}
    for block in anchored:
        for box in block_boxes[block]:
            shown[box] = _box_rect(sizes[box], centers[box])
    obstacles = _Obstacles(shown)
    for block in anchored:
        for n in block_arrows[block]:
            routes[n] = _clear_route(arrows[n], routes[n], centers, shown, obstacles)

    left, top = 0.0, 0.0
    bounds = list(shown.values())
    bounds += [(x, y, x, y) for block in anchored for n in block_arrows[block] for x, y in routes[n]]
    if bounds:
        left = min(r[0] for r in bounds)
        top = max(r[3] for r in bounds) + BLOCK_GAP
    stacked, top, widest = _stack_blocks(
        free, block_boxes, block_arrows, sizes, arrows, labels, spread, direction,
        centers, layers, routes, top, left, turn_hint,
    )
    loose = [
        box for box in range(count) if block_of[box] not in block_arrows and box not in pins
    ]
    _set_aside(sizes, loose, centers, top, widest, left)
    return LayoutResult(centers, backward + stacked, layers, routes)


def _avoid(sizes, columns, centers, lanes, extents, fixed: set[int], blocking: list[Rect]):
    """Move the boxes and lanes of each column up or down, as little as it takes,
    so none is within a box gap of a ``blocking`` rectangle that reaches across the
    column. Boxes in ``fixed`` are left out: they are among the rectangles."""
    count = len(sizes)
    centers = list(centers)
    lanes = dict(lanes)
    for column, (left, right) in zip(columns, extents):
        near = sorted(
            (top - NODE_GAP, bottom + NODE_GAP)
            for l, top, r, bottom in blocking
            if l - NODE_GAP < right and r + NODE_GAP > left
        )
        if not near:
            continue
        intervals: list[list[float]] = []
        for start, end in near:
            if intervals and start <= intervals[-1][1]:
                intervals[-1][1] = max(intervals[-1][1], end)
            else:
                intervals.append([start, end])
        nodes = [node for node in column if node not in fixed]
        items = []
        for i, node in enumerate(nodes):
            is_box = node < count
            height = sizes[node][1] if is_box else 0.0
            centre = centers[node][1] if is_box else lanes[node]
            if i + 1 < len(nodes):
                gap = NODE_GAP if is_box or nodes[i + 1] < count else LANE_GAP
            else:
                gap = 0.0
            items.append((centre, height, gap))
        for node, y in zip(nodes, _clear_of(items, [tuple(iv) for iv in intervals])):
            if node < count:
                centers[node] = (centers[node][0], y)
            else:
                lanes[node] = y
    return centers, lanes


def _clear_of(items: list[tuple[float, float, float]], intervals: list[tuple[float, float]]):
    """New centres for a column's ``items`` (centre, height, gap after), in order,
    keeping the order and the gaps and staying out of the blocked ``intervals``
    (sorted, apart). Neighbours that end up on the same side of an interval
    are kept together in a stack that sits as near as it can to where they were."""
    segments = []
    edge = -math.inf
    for start, end in intervals:
        segments.append((edge, start))
        edge = end
    segments.append((edge, math.inf))

    def segment_of(centre: float) -> int:
        j = 0
        while j < len(intervals) and centre >= intervals[j][1]:
            j += 1
        if j < len(intervals) and centre > intervals[j][0]:
            start, end = intervals[j]
            if end - centre < centre - start:
                j += 1
        return j

    wanted = []
    for centre, _, _ in items:
        wanted.append(max(wanted[-1] if wanted else 0, segment_of(centre)))
    members: list[list[int]] = [[] for _ in segments]
    for i, j in enumerate(wanted):
        members[j].append(i)

    result = [0.0] * len(items)
    carried: list[int] = []
    for (low, high), mine in zip(segments, members):
        group = carried + mine
        carried = []
        while group:
            offsets = []
            used = 0.0
            for i in group:
                offsets.append(used + items[i][1] / 2)
                used += items[i][1] + items[i][2]
            total = used - items[group[-1]][2]
            top = sum(items[i][0] - o for i, o in zip(group, offsets)) / len(group)
            top = max(top, low)
            if top + total > high:
                top = high - total
                if top < low - 1e-9:
                    carried.insert(0, group.pop())
                    continue
            for i, o in zip(group, offsets):
                result[i] = top + o
            break
    return result


DETOUR_MARGIN = 20.0


class _Obstacles:
    """Boxes, bucketed by area, to find the ones a line passes near quickly."""

    CELL = 256.0

    def __init__(self, shown: dict[int, Rect]) -> None:
        self._rects = shown
        self._cells: dict[tuple[int, int], list[int]] = {}
        for box, (left, top, right, bottom) in shown.items():
            for cell in self._cells_of(
                left - STRAIGHT_CLEARANCE, top - STRAIGHT_CLEARANCE,
                right + STRAIGHT_CLEARANCE, bottom + STRAIGHT_CLEARANCE,
            ):
                self._cells.setdefault(cell, []).append(box)

    def _cells_of(self, left, top, right, bottom):
        size = self.CELL
        for i in range(int(left // size), int(right // size) + 1):
            for j in range(int(top // size), int(bottom // size) + 1):
                yield i, j

    def _cells_along(self, start, end):
        """The cells a segment passes through."""
        size = self.CELL
        i, j = int(start[0] // size), int(start[1] // size)
        last_i, last_j = int(end[0] // size), int(end[1] // size)
        yield i, j
        dx, dy = end[0] - start[0], end[1] - start[1]
        step_i = 1 if dx > 0 else -1
        step_j = 1 if dy > 0 else -1
        next_x = ((i + (step_i > 0)) * size - start[0]) / dx if dx else math.inf
        next_y = ((j + (step_j > 0)) * size - start[1]) / dy if dy else math.inf
        every_x = size / abs(dx) if dx else math.inf
        every_y = size / abs(dy) if dy else math.inf
        for _ in range(abs(last_i - i) + abs(last_j - j)):
            if next_x < next_y:
                i += step_i
                next_x += every_x
            else:
                j += step_j
                next_y += every_y
            yield i, j

    def hits(self, start, end, skip: tuple[int, ...], margin: float) -> list[int]:
        """The boxes, other than ``skip``, that the segment from ``start`` to ``end``
        comes within ``margin`` of."""
        found: dict[int, None] = {}
        for cell in self._cells_along(start, end):
            for box in self._cells.get(cell, ()):
                if box in found or box in skip:
                    continue
                left, top, right, bottom = self._rects[box]
                if _segment_hits(
                    start, end, left - margin, top - margin, right + margin, bottom + margin
                ):
                    found[box] = None
        return list(found)

    def rect(self, box: int) -> Rect:
        return self._rects[box]


def _clear_route(arrow, route, centers, shown: dict[int, Rect], obstacles: _Obstacles):
    """``route`` if the arrow along it keeps clear of every box but its own two;
    otherwise a straight arrow if that is clear; otherwise a route round the
    boxes in the way. ``shown`` has the rectangle of every box that counts."""
    source, target = arrow
    # A bend inside either box isn't drawn (the arrow would double back into it).
    drawn = [
        p for p in route
        if not _inside(shown[source], p) and not _inside(shown[target], p)
    ]
    path = [centers[source], *drawn, centers[target]]
    margin = 2.0 if drawn else STRAIGHT_CLEARANCE
    legs = list(zip(path, path[1:]))
    blocked = [obstacles.hits(a, b, arrow, margin) for a, b in legs]
    if not any(blocked):
        return route
    # Go round what is in the way of each part of the route that is, keeping the rest.
    if drawn:
        fixed: list = []
        for i, ((a, b), hit) in enumerate(zip(legs, blocked)):
            if hit:
                bypass = _detour(a, b, arrow, obstacles)
                if bypass is None:
                    break
                fixed.extend(bypass)
            if i < len(legs) - 1:
                fixed.append(b)
        else:
            return fixed
    if not obstacles.hits(centers[source], centers[target], arrow, STRAIGHT_CLEARANCE):
        return []
    detour = _detour(centers[source], centers[target], arrow, obstacles)
    return route if detour is None else detour


def _inside(rect: Rect, point) -> bool:
    return rect[0] + 1 < point[0] < rect[2] - 1 and rect[1] + 1 < point[1] < rect[3] - 1


# Straight arrows keep this far from other boxes, which leaves room for the
# sideways shift of an arrow that has a partner going the other way.
STRAIGHT_CLEARANCE = CLEARANCE + 6.0
# How many boxes an arrow may have to go round before it is left as it is.
DETOUR_BOXES = 80


def _detour(start, end, skip, obstacles: _Obstacles):
    """The points an arrow from ``start`` to ``end`` bends through to go round the
    boxes in its way, by the shortest way round their corners; None if there is none."""
    considered = set(obstacles.hits(start, end, skip, STRAIGHT_CLEARANCE))
    for _ in range(3):
        if len(considered) > DETOUR_BOXES:
            return None
        grown = [
            (l - DETOUR_MARGIN, t - DETOUR_MARGIN, r + DETOUR_MARGIN, b + DETOUR_MARGIN)
            for l, t, r, b in map(obstacles.rect, considered)
        ]
        points = [start, end] + [
            corner
            for l, t, r, b in grown
            for corner in ((l, t), (r, t), (r, b), (l, b))
            if not any(o[0] < corner[0] < o[2] and o[1] < corner[1] < o[3] for o in grown)
        ]
        in_the_way: set[int] = set()
        found = _shortest_path(points, skip, obstacles, in_the_way)
        if found is not None:
            return found
        grew = len(considered)
        considered |= in_the_way
        if len(considered) == grew:
            return None
    return None


def _shortest_path(points, skip, obstacles: _Obstacles, in_the_way: set[int]):
    """The shortest way from ``points[0]`` to ``points[1]`` through the others,
    along lines that keep clear of every box (A*, checking a line only when it
    is the best one left to try). Boxes that stopped a line are added to ``in_the_way``."""
    end = points[1]
    count = len(points)
    reach = [math.hypot(x - end[0], y - end[1]) for x, y in points]
    came: dict[int, int] = {}
    done: set[int] = set()
    queue = [(reach[0], 0.0, 0, -1)]
    while queue:
        _, cost, here, from_ = heapq.heappop(queue)
        if here in done:
            continue
        if from_ >= 0:
            blocked = obstacles.hits(points[from_], points[here], skip, STRAIGHT_CLEARANCE)
            if blocked:
                in_the_way.update(blocked)
                continue
            came[here] = from_
        done.add(here)
        if here == 1:
            path = []
            node = came[1]
            while node != 0:
                path.append(points[node])
                node = came[node]
            return path[::-1]
        a = points[here]
        for there in range(1, count):
            if there not in done:
                length = math.hypot(a[0] - points[there][0], a[1] - points[there][1])
                heapq.heappush(
                    queue, (cost + length + reach[there], cost + length, there, here)
                )
    return None


def _frame_point(center, size, toward) -> tuple[float, float]:
    """Where the line from the middle of a frame toward ``toward`` leaves it."""
    dx, dy = toward[0] - center[0], toward[1] - center[1]
    if dx == 0 and dy == 0:
        return center
    scale = min(
        (size[0] / 2) / abs(dx) if dx else math.inf,
        (size[1] / 2) / abs(dy) if dy else math.inf,
    )
    return center[0] + dx * scale, center[1] + dy * scale


@dataclass
class _Cluster:
    """A region laid out as a unit. Positions are relative to the middle of its frame."""

    boxes: dict[int, tuple[float, float]]
    routes: dict[int, list[tuple[float, float]]]
    size: tuple[float, float]
    backward: int
    # Where the middle of the frame is, in the coordinates the boxes were laid out in.
    middle: tuple[float, float] = (0.0, 0.0)


def _layout_regions(
    sizes, arrows, labels, spread, direction, pins, regions: list[RegionSpec]
) -> LayoutResult | None:
    """Layout with every region's boxes kept together; None if no region can be kept."""
    count = len(sizes)
    kept: dict[frozenset[int], RegionSpec] = {}
    for spec in regions:
        members = frozenset(spec[0])
        if not members or members in kept:
            continue
        if any(
            other & members and not (other <= members or members <= other) for other in kept
        ):
            continue
        kept[members] = spec
    if not kept:
        return None

    # Which way loops of arrows are opened is a matter of the whole flow of the
    # diagram, which a region hides: all that shows of a box's arrows from outside
    # its region is that they go to the region. So the choice is made on the boxes
    # themselves first, and the regions are then asked to follow it.
    flat_edges, _ = _acyclic_edges(count, arrows)
    flat_turned = {n for n, (edge, arrow) in enumerate(zip(flat_edges, arrows)) if edge != arrow}

    # Each region sits inside the smallest region that holds all its boxes.
    parent: dict[frozenset[int], frozenset[int] | None] = {}
    for members in kept:
        holders = [other for other in kept if members < other]
        parent[members] = min(holders, key=len) if holders else None
    children: dict[frozenset[int] | None, list[frozenset[int]]] = {None: []}
    for members in kept:
        children.setdefault(members, [])
    for members in sorted(kept, key=min):
        children[parent[members]].append(members)

    def level(members, below, level_pins):
        """Lay out the boxes and regions directly inside ``members`` (every box,
        at the top) as nodes of a diagram of their own."""
        clusters = {child: build(child) for child in below}
        covered = set().union(*below) if below else set()
        nodes: list = [("region", child) for child in below]
        nodes += [("box", box) for box in sorted(members) if box not in covered]
        nodes.sort(key=lambda node: min(node[1]) if node[0] == "region" else node[1])
        node_of = {}
        for number, (kind, item) in enumerate(nodes):
            for box in (item if kind == "region" else [item]):
                node_of[box] = number
        node_sizes = [
            clusters[item].size if kind == "region" else sizes[item] for kind, item in nodes
        ]
        edge_arrows: dict[tuple[int, int], list[int]] = {}
        for number, (source, target) in enumerate(arrows):
            if source in node_of and target in node_of and node_of[source] != node_of[target]:
                edge_arrows.setdefault((node_of[source], node_of[target]), []).append(number)
        edges = list(edge_arrows)
        hint = frozenset(
            edge for edge in edges
            if 2 * sum(n in flat_turned for n in edge_arrows[edge]) > len(edge_arrows[edge])
        )
        edge_labels = [
            (max(labels[n][0] for n in edge_arrows[e]), max(labels[n][1] for n in edge_arrows[e]))
            for e in edges
        ]
        node_pins = {}
        for number, (kind, item) in enumerate(nodes):
            if kind == "box":
                if item in level_pins:
                    node_pins[number] = level_pins[item]
            else:
                fixed = [box for box in item if box in level_pins]
                if fixed:
                    node_pins[number] = (
                        sum(level_pins[b][0] - clusters[item].boxes[b][0] for b in fixed) / len(fixed),
                        sum(level_pins[b][1] - clusters[item].boxes[b][1] for b in fixed) / len(fixed),
                    )
        result = layered_layout(
            node_sizes, edges, edge_labels, spread, direction, node_pins or None,
            turn_hint=hint,
        )
        boxes: dict[int, tuple[float, float]] = {}
        routes: dict[int, list[tuple[float, float]]] = {}
        for (kind, item), (x, y) in zip(nodes, result.centers):
            if kind == "box":
                boxes[item] = (x, y)
            else:
                for box, (bx, by) in clusters[item].boxes.items():
                    boxes[box] = (x + bx, y + by)
                for n, route in clusters[item].routes.items():
                    routes[n] = [(x + px, y + py) for px, py in route]
        for edge, route in zip(edges, result.routes):
            # An arrow goes out of a region through its frame, on the side facing
            # the next point of the route (or the other end), and the route's
            # first and last points, which were the middle of the region's side,
            # are left out. How it gets from its box to the frame is for the end to settle.
            start_region = nodes[edge[0]][0] == "region"
            end_region = nodes[edge[1]][0] == "region"
            points = list(route[start_region : len(route) - end_region])
            centers_of = [result.centers[edge[0]], result.centers[edge[1]]]
            if start_region:
                toward = points[0] if points else centers_of[1]
                points.insert(0, _frame_point(centers_of[0], node_sizes[edge[0]], toward))
            if end_region:
                toward = points[-1] if points else centers_of[0]
                points.append(_frame_point(centers_of[1], node_sizes[edge[1]], toward))
            for n in edge_arrows[edge]:
                routes[n] = points
        backward = result.backward_arrows + sum(c.backward for c in clusters.values())
        inner = [
            (center, clusters[item].size)
            for (kind, item), center in zip(nodes, result.centers)
            if kind == "region"
        ]
        return boxes, routes, backward, inner

    def build(members: frozenset[int]) -> _Cluster:
        _, pad, top, min_width, inner_side, inner_top = kept[members]
        if all(box in pins for box in members):
            # Everything in it is held where it is, so the region is too: its
            # frame is wherever those boxes put it, and nothing is laid out inside.
            held = [build(child) for child in children[members]]
            boxes = {box: pins[box] for box in members}
            routes, backward = {}, 0
            inner = [(cluster.middle, cluster.size) for cluster in held]
        else:
            boxes, routes, backward, inner = level(members, children[members], {})
        lefts = [x - sizes[b][0] / 2 for b, (x, _) in boxes.items()]
        rights = [x + sizes[b][0] / 2 for b, (x, _) in boxes.items()]
        tops = [y - sizes[b][1] / 2 for b, (_, y) in boxes.items()]
        bottoms = [y + sizes[b][1] / 2 for b, (_, y) in boxes.items()]
        left, right = min(lefts) - pad, max(rights) + pad
        frame_top, frame_bottom = min(tops) - top, max(bottoms) + pad
        for (x, y), (width, height) in inner:
            left = min(left, x - width / 2 - inner_side)
            right = max(right, x + width / 2 + inner_side)
            frame_top = min(frame_top, y - height / 2 - inner_top)
            frame_bottom = max(frame_bottom, y + height / 2 + inner_side)
        right = max(right, left + min_width)
        middle = ((left + right) / 2, (frame_top + frame_bottom) / 2)
        return _Cluster(
            {b: (x - middle[0], y - middle[1]) for b, (x, y) in boxes.items()},
            {
                n: [(x - middle[0], y - middle[1]) for x, y in route]
                for n, route in routes.items()
            },
            (right - left, frame_bottom - frame_top),
            backward,
            middle,
        )

    boxes, routes, backward, _ = level(frozenset(range(count)), children[None], pins)
    centers = [boxes[box] for box in range(count)]
    for box, point in pins.items():
        centers[box] = point
    result_routes = [routes.get(n, []) for n in range(len(arrows))]

    shown = {box: _box_rect(sizes[box], centers[box]) for box in range(count)}
    obstacles = _Obstacles(shown)
    for n, arrow in enumerate(arrows):
        result_routes[n] = _clear_route(arrow, result_routes[n], centers, shown, obstacles)
    return LayoutResult(centers, backward, [0] * count, result_routes)


def _connected_blocks(count: int, arrows: list[tuple[int, int]]) -> list[int]:
    """Number each box by the group of boxes it is joined to by arrows, in either direction."""
    parent = list(range(count))

    def find(box: int) -> int:
        while parent[box] != box:
            parent[box] = parent[parent[box]]
            box = parent[box]
        return box

    for source, target in arrows:
        parent[find(source)] = find(target)
    return [find(box) for box in range(count)]


def _set_aside(
    sizes: list[tuple[float, float]],
    loose: list[int],
    centers: list[tuple[float, float]],
    top: float,
    widest: float,
    origin: float = 0.0,
) -> None:
    """Lay boxes that have no arrows in rows from ``top`` down, starting at ``origin``,
    in the order given, starting a new row where the next box would pass the widest
    block or LOOSE_ROW_WIDTH."""
    if not loose:
        return
    limit = max(widest, LOOSE_ROW_WIDTH)
    left = 0.0
    row: list[int] = []

    def finish_row() -> None:
        nonlocal top, left
        height = max(sizes[box][1] for box in row)
        x = origin
        for box in row:
            centers[box] = (x + sizes[box][0] / 2, top + height / 2)
            x += sizes[box][0] + NODE_GAP
        top += height + NODE_GAP
        left = 0.0
        row.clear()

    for box in loose:
        if row and left + sizes[box][0] > limit:
            finish_row()
        row.append(box)
        left += sizes[box][0] + NODE_GAP
    finish_row()


def _layout_block(
    sizes: list[tuple[float, float]],
    arrows: list[tuple[int, int]],
    label_sizes: list[tuple[float, float]],
    spread: float,
    direction: str,
    pins: dict[int, Pin] | None = None,
    obstacles: list[Rect] | None = None,
    hint: frozenset[tuple[int, int]] = frozenset(),
) -> LayoutResult:
    """Lay out one group of boxes that are all joined together.

    With ``pins`` (the diagram-coordinate centres some boxes must keep) the
    result's coordinates are the block's own: add ``offset`` to get the
    diagram's. The block is moved as a whole to best fit its pins, then the
    boxes that aren't pinned are moved along their column to stay clear of
    the pinned boxes and of ``obstacles``, rectangles in diagram coordinates.
    """
    if direction == TOP_TO_BOTTOM:
        turned = _layout_block(
            [(height, width) for width, height in sizes],
            arrows,
            [(height, width) for width, height in label_sizes],
            spread,
            LEFT_TO_RIGHT,
            {box: (y, x) for box, (x, y) in (pins or {}).items()},
            [(t, l, b, r) for l, t, r, b in obstacles or []],
            hint,
        )
        return LayoutResult(
            [(y, x) for x, y in turned.centers],
            turned.backward_arrows,
            turned.layers,
            [[(y, x) for x, y in route] for route in turned.routes],
            (turned.offset[1], turned.offset[0]),
        )
    count = len(sizes)
    arrow_edges, backward = _acyclic_edges(count, arrows, hint)
    layers = _assign_layers(count, list(dict.fromkeys(arrow_edges)))
    columns, chains = _order_columns(count, arrow_edges, layers)
    gaps = _column_gaps(layers, arrow_edges, label_sizes, spread)
    centers, lanes, extents = _place(sizes, columns, gaps)
    offset = (0.0, 0.0)
    if pins:
        offset = (
            sum(x - centers[box][0] for box, (x, _) in pins.items()) / len(pins),
            sum(y - centers[box][1] for box, (_, y) in pins.items()) / len(pins),
        )
        fixed = {box: (x - offset[0], y - offset[1]) for box, (x, y) in pins.items()}
        blocking = [
            (fixed[box][0] - sizes[box][0] / 2, fixed[box][1] - sizes[box][1] / 2,
             fixed[box][0] + sizes[box][0] / 2, fixed[box][1] + sizes[box][1] / 2)
            for box in fixed
        ] + [
            (l - offset[0], t - offset[1], r - offset[0], b - offset[1])
            for l, t, r, b in obstacles or []
        ]
        centers, lanes = _avoid(sizes, columns, centers, lanes, extents, set(fixed), blocking)
        for box, point in fixed.items():
            centers[box] = point
    routes = _route(
        sizes, arrows, arrow_edges, layers, columns, chains, centers, lanes, extents,
        always_near=set(pins or ()),
    )
    return LayoutResult(centers, backward, layers, routes, offset)


def _column_gaps(
    layers: list[int],
    edges: list[tuple[int, int]],
    label_sizes: list[tuple[float, float]],
    spread: float,
) -> list[float]:
    """The space after each column. A label sits in the gap its arrow crosses
    (the middle one, for an arrow that skips columns), so that gap fits its width."""
    gaps = [LAYER_GAP] * max(max(layers), 0)
    for (left, right), (width, _) in zip(edges, label_sizes):
        if width > 0:
            crossed = layers[left] + (layers[right] - layers[left] - 1) // 2
            gaps[crossed] = max(gaps[crossed], width + 2 * LABEL_MARGIN)
    return [gap * spread for gap in gaps]


def _acyclic_edges(
    count: int, arrows: list[tuple[int, int]], hint: frozenset[tuple[int, int]] = frozenset()
) -> tuple[list[tuple[int, int]], int]:
    """Each arrow's (left, right) pair with loops broken, plus how many arrows
    had to be turned round.

    Arrows can only be part of a loop inside a group of boxes that all reach
    each other, so each such group is put in a left-to-right order of its own
    and the arrows running against that order are the ones turned round. The
    order is chosen to turn as few arrows as it can, so a handful of arrows
    going against the flow of a big diagram stay the exceptions instead of
    deciding where everything else goes.
    """
    outgoing: list[list[int]] = [[] for _ in range(count)]
    for source, target in arrows:
        outgoing[source].append(target)

    group = _strongly_connected(count, outgoing)
    members: dict[int, list[int]] = {}
    for node in range(count):
        members.setdefault(group[node], []).append(node)

    position = [0] * count
    loops = [nodes for nodes in members.values() if len(nodes) > 1]
    if loops:
        # Every arrow of the diagram says which way the flow runs, not just the
        # ones within a loop.
        predecessors: list[list[int]] = [[] for _ in range(count)]
        for source, target in arrows:
            predecessors[target].append(source)
        height = _flow_heights(outgoing, predecessors)
        for nodes in loops:
            order = _order_group(nodes, outgoing, predecessors, group, height, hint)
            for place, node in enumerate(order):
                position[node] = place

    edges = []
    turned = 0
    for source, target in arrows:
        if group[source] == group[target] and position[source] > position[target]:
            edges.append((target, source))
            turned += 1
        else:
            edges.append((source, target))
    return edges, turned


def _strongly_connected(count: int, outgoing: list[list[int]]) -> list[int]:
    """Number each box by its group of boxes that can all reach each other (Tarjan)."""
    index = [-1] * count
    low = [0] * count
    on_stack = [False] * count
    group = [-1] * count
    path: list[int] = []
    counter = 0
    groups = 0
    for root in range(count):
        if index[root] != -1:
            continue
        index[root] = low[root] = counter
        counter += 1
        path.append(root)
        on_stack[root] = True
        work = [(root, iter(outgoing[root]))]
        while work:
            node, children = work[-1]
            for child in children:
                if index[child] == -1:
                    index[child] = low[child] = counter
                    counter += 1
                    path.append(child)
                    on_stack[child] = True
                    work.append((child, iter(outgoing[child])))
                    break
                if on_stack[child]:
                    low[node] = min(low[node], index[child])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    while True:
                        member = path.pop()
                        on_stack[member] = False
                        group[member] = groups
                        if member == node:
                            break
                    groups += 1
    return group


FLOW_ROUNDS = 300
MIN_TURN_COST = 0.1
# What turning an arrow costs when the caller says it is the one to turn: less than any other.
HINT_TURN_COST = 0.05
ENTRY_NUDGE = 0.01
FLOW_COST_SLOPE = 0.3
FLOW_REWEIGHT_EVERY = 20
FLOW_BUDGET = 4_000_000

# Sifting costs about the square of the group's size for every pass.
SIFT_BUDGET = 20_000_000


def _order_group(
    nodes: list[int],
    outgoing: list[list[int]],
    incoming: list[list[int]],
    group: list[int],
    flow: list[float],
    hint: frozenset[tuple[int, int]] = frozenset(),
) -> list[int]:
    """Order a group of boxes so that few arrows between them run backwards,
    given how far downstream each box of the diagram is."""
    local = {node: i for i, node in enumerate(nodes)}
    arcs = [
        (local[node], local[child])
        for node in nodes
        for child in outgoing[node]
        if group[child] == group[node]
    ]
    successors: list[list[int]] = [[] for _ in nodes]
    predecessors: list[list[int]] = [[] for _ in nodes]
    for source, target in arcs:
        successors[source].append(target)
        predecessors[target].append(source)
    nudge = _entry_nudge(nodes, successors, incoming, group)
    height = [flow[node] + nudge[i] for i, node in enumerate(nodes)]
    order = sorted(range(len(nodes)), key=lambda node: (height[node], node))

    # Turning an arrow round costs more the better it fits the flow: an arrow
    # the flow carries forward costs over 1, one running against it costs
    # little. So when loops have to be opened, it is the arrows going against
    # the flow of the diagram that get turned, even where turning an ordinary
    # arrow instead would also have broken the loops and been just as few.
    def cost(source: int, target: int) -> float:
        if (nodes[source], nodes[target]) in hint:
            return HINT_TURN_COST
        return max(MIN_TURN_COST, 1 + FLOW_COST_SLOPE * (height[target] - height[source]))

    out_cost = [[cost(s, t) for t in successors[s]] for s in range(len(nodes))]
    in_cost = [[cost(s, t) for s in predecessors[t]] for t in range(len(nodes))]
    passes = SIFT_BUDGET // (len(nodes) ** 2)
    _sift(order, successors, predecessors, out_cost, in_cost, passes)
    return [nodes[i] for i in order]


def _entry_nudge(
    nodes: list[int],
    successors: list[list[int]],
    incoming: list[list[int]],
    group: list[int],
) -> list[float]:
    """A small amount, growing with how many arrows a box is from where the
    rest of the diagram enters the group, to add to its height.

    Boxes that call each other look the same to the flow, but one of them is
    reached first: the one the arrows from outside the group lead to. That one
    goes ahead, and the box it calls gets the reply arrow turned back at it.
    The total is far below the gap between tiers, so it only settles ties.
    """
    entries = [
        i for i, node in enumerate(nodes)
        if any(group[parent] != group[node] for parent in incoming[node])
    ]
    distance = [0] * len(nodes)
    if entries:
        distance = [-1] * len(nodes)
        for i in entries:
            distance[i] = 0
        queue = list(entries)
        for i in queue:
            for child in successors[i]:
                if distance[child] < 0:
                    distance[child] = distance[i] + 1
                    queue.append(child)
    longest = max(distance) + 1
    return [ENTRY_NUDGE * d / longest for d in distance]


def _flow_heights(
    successors: list[list[int]], predecessors: list[list[int]]
) -> list[float]:
    """How far downstream each box is.

    Wants every arrow to lead to a number one higher than where it starts.
    Settles the numbers by repeatedly setting each box to the weighted average
    of what its arrows ask for. Arrows that are far from getting what they want
    count for less on each round, so the few arrows against the flow end up
    ignored instead of dragging their neighbours out of place.
    """
    count = len(successors)
    arcs = sum(len(s) for s in successors)
    rounds = max(1, min(FLOW_ROUNDS, FLOW_BUDGET // max(arcs, 1)))
    height = [0.0] * count
    weight_in = [[1.0] * len(p) for p in predecessors]
    weight_out = [[1.0] * len(s) for s in successors]
    for round_number in range(rounds):
        for node in range(count):
            total = weight_sum = 0.0
            for parent, weight in zip(predecessors[node], weight_in[node]):
                total += weight * (height[parent] + 1)
                weight_sum += weight
            for child, weight in zip(successors[node], weight_out[node]):
                total += weight * (height[child] - 1)
                weight_sum += weight
            if weight_sum:
                height[node] = total / weight_sum
        if round_number % FLOW_REWEIGHT_EVERY == FLOW_REWEIGHT_EVERY - 1:
            for source in range(count):
                for i, target in enumerate(successors[source]):
                    miss = abs(height[target] - height[source] - 1)
                    weight_out[source][i] = 1 / max(miss, 0.25)
            for target in range(count):
                for i, source in enumerate(predecessors[target]):
                    miss = abs(height[target] - height[source] - 1)
                    weight_in[target][i] = 1 / max(miss, 0.25)
    return height


def _sift(
    order: list[int],
    successors: list[list[int]],
    predecessors: list[list[int]],
    out_cost: list[list[float]],
    in_cost: list[list[float]],
    passes: int,
) -> None:
    """Move each box to the place in the order where turning round the arrows
    that then run backwards costs least.

    Repeats until a whole pass changes nothing. A box only moves when that
    strictly helps, so the result doesn't depend on tie-breaking noise.
    """
    for _ in range(passes):
        improved = False
        for node in list(order):
            here = order.index(node)
            rest = order[:here] + order[here + 1 :]
            place = {other: i for i, other in enumerate(rest)}
            # costs[k]: what turning arrows round costs if the box goes in front
            # of rest[k]. An arrow into the box from rest[p] runs backwards
            # unless p < k; an arrow out of it to rest[p] runs backwards unless p >= k.
            change = [0.0] * (len(rest) + 2)
            baseline = 0.0
            for parent, cost in zip(predecessors[node], in_cost[node]):
                baseline += cost
                change[place[parent] + 1] -= cost
            for child, cost in zip(successors[node], out_cost[node]):
                change[place[child] + 1] += cost
            costs = []
            running = baseline
            for k in range(len(rest) + 1):
                running += change[k]
                costs.append(running)
            best = min(range(len(costs)), key=lambda k: (round(costs[k], 9), k != here))
            if round(costs[best], 9) < round(costs[here], 9):
                order[:] = rest[:best] + [node] + rest[best:]
                improved = True
        if not improved:
            break


def _assign_layers(count: int, edges: list[tuple[int, int]]) -> list[int]:
    """Each box goes one column right of its furthest-right predecessor."""
    successors: list[list[int]] = [[] for _ in range(count)]
    waiting = [0] * count
    for source, target in edges:
        successors[source].append(target)
        waiting[target] += 1
    layers = [0] * count
    ready = [i for i in range(count) if waiting[i] == 0]
    while ready:
        node = ready.pop()
        for target in successors[node]:
            layers[target] = max(layers[target], layers[node] + 1)
            waiting[target] -= 1
            if waiting[target] == 0:
                ready.append(target)
    return layers


def _order_columns(
    count: int, edges: list[tuple[int, int]], layers: list[int]
) -> tuple[list[list[int]], list[list[int]]]:
    """Order the boxes in each column, and make a lane for every arrow that skips columns.

    Ids at or above ``count`` are invisible stand-ins, one per column an arrow
    crosses. They are ordered along with the boxes so arrows that skip columns
    don't cross more than they need to. Returns the columns and, for each
    arrow, its stand-ins from left to right.
    """
    column_count = max(layers) + 1
    columns: list[list[int]] = [[] for _ in range(column_count)]
    for node in range(count):
        columns[layers[node]].append(node)

    next_id = count
    links: list[tuple[int, int]] = []  # between adjacent columns only
    layer_of = {node: layers[node] for node in range(count)}
    chains: list[list[int]] = []
    for source, target in edges:
        previous = source
        chain = []
        for layer in range(layers[source] + 1, layers[target]):
            dummy = next_id
            next_id += 1
            layer_of[dummy] = layer
            columns[layer].append(dummy)
            chain.append(dummy)
            links.append((previous, dummy))
            previous = dummy
        links.append((previous, target))
        chains.append(chain)

    above: dict[int, list[int]] = {}
    below: dict[int, list[int]] = {}
    for source, target in links:
        below.setdefault(source, []).append(target)
        above.setdefault(target, []).append(source)

    best = [list(column) for column in columns]
    best_crossings = _crossings(columns, links, layer_of)
    for sweep in range(SWEEPS):
        if best_crossings == 0:
            break
        if sweep % 2 == 0:
            for index in range(1, column_count):
                _sort_by_neighbours(columns, index, index - 1, above)
        else:
            for index in range(column_count - 2, -1, -1):
                _sort_by_neighbours(columns, index, index + 1, below)
        crossings = _crossings(columns, links, layer_of)
        if crossings < best_crossings:
            best_crossings = crossings
            best = [list(column) for column in columns]
    return best, chains


def _sort_by_neighbours(
    columns: list[list[int]], index: int, fixed: int, neighbours: dict[int, list[int]]
) -> None:
    """Reorder a column by the average position of each box's neighbours in ``fixed``.

    Boxes with no neighbours there keep their current position as their key.
    The sort is stable, so ties keep the order boxes were created in.
    """
    position = {node: i for i, node in enumerate(columns[fixed])}
    keys = {}
    for i, node in enumerate(columns[index]):
        near = neighbours.get(node)
        keys[node] = sum(position[n] for n in near) / len(near) if near else i
    columns[index].sort(key=keys.__getitem__)


def _crossings(
    columns: list[list[int]], links: list[tuple[int, int]], layer_of: dict[int, int]
) -> int:
    position = {}
    for column in columns:
        for i, node in enumerate(column):
            position[node] = i
    by_layer: dict[int, list[tuple[int, int]]] = {}
    for source, target in links:
        by_layer.setdefault(layer_of[source], []).append((position[source], position[target]))
    total = 0
    for pairs in by_layer.values():
        pairs.sort()
        # Two links cross when their upper ends are in one order and their
        # lower ends in the other: count inversions of the lower ends.
        size = max(p[1] for p in pairs) + 2
        tree = [0] * size
        seen = 0
        for _, lower in pairs:
            index = lower + 1
            not_above = 0
            while index > 0:
                not_above += tree[index]
                index -= index & -index
            total += seen - not_above
            seen += 1
            index = lower + 1
            while index < size:
                tree[index] += 1
                index += index & -index
    return total


def _place(
    sizes: list[tuple[float, float]], columns: list[list[int]], gaps: list[float]
) -> tuple[list[tuple[float, float]], dict[int, float], list[tuple[float, float]]]:
    """Coordinates for the boxes, the vertical position of each lane, and the
    left and right edge of each column.

    Lanes take no height of their own but are kept clear of boxes like any
    neighbour, and sit closer to each other than boxes do.
    """
    count = len(sizes)
    centers = [(0.0, 0.0)] * count
    lanes: dict[int, float] = {}
    extents: list[tuple[float, float]] = []
    left = 0.0
    for layer, column in enumerate(columns):
        width = max((sizes[node][0] for node in column if node < count), default=0.0)
        heights = [sizes[node][1] if node < count else 0.0 for node in column]
        spaces = [
            NODE_GAP if column[i] < count or column[i + 1] < count else LANE_GAP
            for i in range(len(column) - 1)
        ]
        top = -(sum(heights) + sum(spaces)) / 2
        for i, node in enumerate(column):
            middle = top + heights[i] / 2
            if node < count:
                centers[node] = (left + width / 2, middle)
            else:
                lanes[node] = middle
            top += heights[i] + (spaces[i] if i < len(spaces) else 0.0)
        extents.append((left, left + width))
        left += width + (gaps[layer] if layer < len(gaps) else 0.0)
    return centers, lanes, extents


def _route(
    sizes, arrows, edges, layers, columns, chains, centers, lanes, extents, always_near=frozenset()
) -> list[list[tuple[float, float]]]:
    """Routes for the arrows that need one: those that skip columns, or whose
    straight line passes too close to another box."""
    routes: list[list[tuple[float, float]]] = []
    for (source, target), (left, right), chain in zip(arrows, edges, chains):
        # Only boxes in the columns the line passes over can be in its way.
        low, high = sorted((layers[source], layers[target]))
        nearby = [n for column in columns[low : high + 1] for n in column if n < len(sizes)]
        nearby += [n for n in always_near if n not in nearby]
        if _line_is_clear(sizes, centers, nearby, source, target):
            routes.append([])
            continue
        # Out of the left box along its row to the column's edge, along each
        # lane through the columns between, then in along the right box's row.
        points = [(extents[layers[left]][1], centers[left][1])]
        for dummy, layer in zip(chain, range(layers[left] + 1, layers[right])):
            lane = lanes[dummy]
            points.append((extents[layer][0], lane))
            points.append((extents[layer][1], lane))
        points.append((extents[layers[right]][0], centers[right][1]))
        points = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
        routes.append(points if left == source else points[::-1])
    return routes


def _line_is_clear(sizes, centers, nearby: list[int], source: int, target: int) -> bool:
    start, end = centers[source], centers[target]
    for node in nearby:
        if node in (source, target):
            continue
        cx, cy = centers[node]
        half_w = sizes[node][0] / 2 + CLEARANCE
        half_h = sizes[node][1] / 2 + CLEARANCE
        if _segment_hits(start, end, cx - half_w, cy - half_h, cx + half_w, cy + half_h):
            return False
    return True


def _segment_hits(start, end, left, top, right, bottom) -> bool:
    """Whether the segment from ``start`` to ``end`` touches the rectangle (Liang-Barsky)."""
    entering, leaving = 0.0, 1.0
    dx, dy = end[0] - start[0], end[1] - start[1]
    for delta, distance in (
        (-dx, start[0] - left),
        (dx, right - start[0]),
        (-dy, start[1] - top),
        (dy, bottom - start[1]),
    ):
        if delta == 0:
            if distance < 0:
                return False
        else:
            t = distance / delta
            if delta < 0:
                entering = max(entering, t)
            else:
                leaving = min(leaving, t)
            if entering > leaving:
                return False
    return True


class _Grid:
    """Rectangles bucketed by area, to find the ones near a given rectangle quickly."""

    def __init__(self) -> None:
        self._cells: dict[tuple[int, int], list[Rect]] = {}

    @staticmethod
    def _cells_of(rect: Rect):
        left, top, right, bottom = rect
        for i in range(int(left // LABEL_CELL), int(right // LABEL_CELL) + 1):
            for j in range(int(top // LABEL_CELL), int(bottom // LABEL_CELL) + 1):
                yield i, j

    def add(self, rect: Rect) -> None:
        for cell in self._cells_of(rect):
            self._cells.setdefault(cell, []).append(rect)

    def overlap(self, rect: Rect) -> float:
        """Total area of ``rect`` covered by the rectangles in the grid (some twice, at worst)."""
        left, top, right, bottom = rect
        total = 0.0
        seen = set()
        for cell in self._cells_of(rect):
            for other in self._cells.get(cell, ()):
                if id(other) in seen:
                    continue
                seen.add(id(other))
                width = min(right, other[2]) - max(left, other[0])
                height = min(bottom, other[3]) - max(top, other[1])
                if width > 0 and height > 0:
                    total += width * height
        return total


def _grown(rect: Rect, by: float) -> Rect:
    return rect[0] - by, rect[1] - by, rect[2] + by, rect[3] + by


def choose_label_spots(
    boxes: list[Rect], candidates: list[list[Rect]]
) -> tuple[list[int | None], int]:
    """Pick where each arrow's label goes.

    ``candidates[i]`` lists the places arrow i's label could sit, best first
    (empty for an arrow without a label). Returns, for each arrow, the index of
    the place chosen (None if it has none), and how many labels could not be
    given a place clear of every box and every other label; those get the
    place that covers least.

    Arrows with the fewest places clear of boxes choose first, since they have
    the least room to give way.
    """
    box_grid = _Grid()
    for box in boxes:
        box_grid.add(_grown(box, LABEL_CLEARANCE))

    clear: dict[int, list[int]] = {}
    for i, places in enumerate(candidates):
        if places:
            clear[i] = [k for k, place in enumerate(places) if not box_grid.overlap(place)]

    chosen: list[int | None] = [None] * len(candidates)
    label_grid = _Grid()
    unresolved = 0
    order = sorted(clear, key=lambda i: (not clear[i], len(clear[i]), i))
    for i in order:
        places = candidates[i]
        pick = next(
            (k for k in clear[i] if not label_grid.overlap(_grown(places[k], LABEL_CLEARANCE))),
            None,
        )
        if pick is None:
            unresolved += 1
            pick = min(
                range(len(places)),
                key=lambda k: (
                    box_grid.overlap(places[k])
                    + label_grid.overlap(_grown(places[k], LABEL_CLEARANCE)),
                    k,
                ),
            )
        chosen[i] = pick
        label_grid.add(places[pick])
    return chosen, unresolved
