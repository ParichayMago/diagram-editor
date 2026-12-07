"""Automatic layered layout: boxes in columns, left to right, following the arrows.

This module knows nothing about Qt. It takes box sizes and arrows as plain
numbers and indices and returns where each box's centre should go.

Every arrow points to a box in a later column than the one it starts from,
except where a loop of arrows makes that impossible. To lay out a loop, the
layout treats one arrow of it as running the other way; that arrow is counted
in ``LayoutResult.backward_arrows`` and is drawn pointing back to the left.

Steps: break loops, put each box in the column after its latest predecessor,
order the boxes in each column to reduce crossing arrows, then stack the boxes
of each column with a gap between them.

An arrow that skips columns, or whose straight line would cross a box it has
nothing to do with, is given a route: a list of points to pass through. Each
such arrow reserves a lane in every column it crosses, a free strip between two
boxes (or above or below them all), and runs along it. The slanted parts of a
route lie in the empty gaps between columns, so a route never touches a box.
Arrows whose straight line is already clear get no route.
"""

from __future__ import annotations

from dataclasses import dataclass

LAYER_GAP = 120.0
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


def layered_layout(
    sizes: list[tuple[float, float]], arrows: list[tuple[int, int]]
) -> LayoutResult:
    """Place boxes of the given (width, height) sizes. ``arrows`` are (source, target) indices."""
    count = len(sizes)
    if count == 0:
        return LayoutResult([], 0, [], [])

    arrow_edges, backward = _acyclic_edges(count, arrows)
    layers = _assign_layers(count, list(dict.fromkeys(arrow_edges)))
    columns, chains = _order_columns(count, arrow_edges, layers)
    centers, lanes, extents = _place(sizes, columns)
    routes = _route(sizes, arrows, arrow_edges, layers, columns, chains, centers, lanes, extents)
    return LayoutResult(centers, backward, layers, routes)


def _acyclic_edges(
    count: int, arrows: list[tuple[int, int]]
) -> tuple[list[tuple[int, int]], int]:
    """Each arrow's (left, right) pair with loops broken, plus how many arrows
    had to be turned round.

    Depth-first search starting from boxes nothing points at, so a loop is
    opened at the box furthest upstream. An arrow back to a box still being
    explored closes a loop; it is reversed.
    """
    outgoing: list[list[int]] = [[] for _ in range(count)]
    has_incoming = [False] * count
    for source, target in arrows:
        outgoing[source].append(target)
        has_incoming[target] = True

    roots = [i for i in range(count) if not has_incoming[i]]
    roots += [i for i in range(count) if has_incoming[i]]

    state = [0] * count  # 0 unvisited, 1 on the current path, 2 finished
    reversed_pairs: dict[tuple[int, int], int] = {}
    for root in roots:
        if state[root]:
            continue
        state[root] = 1
        stack = [(root, iter(outgoing[root]))]
        while stack:
            node, children = stack[-1]
            for child in children:
                if state[child] == 1:
                    key = (node, child)
                    reversed_pairs[key] = reversed_pairs.get(key, 0) + 1
                elif state[child] == 0:
                    state[child] = 1
                    stack.append((child, iter(outgoing[child])))
                    break
            else:
                state[node] = 2
                stack.pop()

    edges = [
        (target, source) if (source, target) in reversed_pairs else (source, target)
        for source, target in arrows
    ]
    return edges, sum(reversed_pairs.values())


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
    sizes: list[tuple[float, float]], columns: list[list[int]]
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
    for column in columns:
        width = max((sizes[node][0] for node in column if node < count), default=0.0)
        heights = [sizes[node][1] if node < count else 0.0 for node in column]
        gaps = [
            NODE_GAP if column[i] < count or column[i + 1] < count else LANE_GAP
            for i in range(len(column) - 1)
        ]
        top = -(sum(heights) + sum(gaps)) / 2
        for i, node in enumerate(column):
            middle = top + heights[i] / 2
            if node < count:
                centers[node] = (left + width / 2, middle)
            else:
                lanes[node] = middle
            top += heights[i] + (gaps[i] if i < len(gaps) else 0.0)
        extents.append((left, left + width))
        left += width + LAYER_GAP
    return centers, lanes, extents


def _route(
    sizes, arrows, edges, layers, columns, chains, centers, lanes, extents
) -> list[list[tuple[float, float]]]:
    """Routes for the arrows that need one: those that skip columns, or whose
    straight line passes too close to another box."""
    routes: list[list[tuple[float, float]]] = []
    for (source, target), (left, right), chain in zip(arrows, edges, chains):
        # Only boxes in the columns the line passes over can be in its way.
        low, high = sorted((layers[source], layers[target]))
        nearby = [n for column in columns[low : high + 1] for n in column if n < len(sizes)]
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
