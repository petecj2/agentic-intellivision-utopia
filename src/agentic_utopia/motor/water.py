"""Routing a boat around the islands.

Boats can't sail over land, and steering straight at a target behind an island
just pushes the boat into the coast: the right harbour (row 4, col 18) opens only
upwards and along the right edge, so a boat aimed at fish to its lower left never
left it (measured in step 8b: 0 gold in whole rounds of fishing from the right seat).

The map is BACKTAB's grid: 20 columns by 11 rows of 8-pixel cells above the status
line, a cell (row, col) centred on pixel (8col + 8, 8row + 8) (``rules.cell_centre``).
Land is every island square of either side. ``next_waypoint`` steers straight when
the line to the target is clear of land, otherwise along the shortest water path
(breadth-first over cells), taking the farthest path point in clear sight.
"""

from __future__ import annotations

import math
from collections import deque

from ..game.rules import cell_centre

ROWS, COLS = 11, 20
#: Where a boat can be (measured, step 8b): the sea's edges, and the lowest row it can
#: still anchor in (commands.LOWEST_ANCHOR_Y; below that is the status line).
SEA_X = (8.0, 160.0)
SEA_Y = (9.0, 84.0)
#: Half the boat's footprint, in pixels: a line is clear if a box this size moved along it touches no land.
MARGIN = 3.0


def cell_of(x: float, y: float) -> tuple[int, int]:
    """The cell whose centre is nearest pixel (x, y), clamped to the map."""
    return (min(ROWS - 1, max(0, math.floor((y - 4) / 8))),
            min(COLS - 1, max(0, math.floor((x - 4) / 8))))


def clamp_to_sea(x: float, y: float) -> tuple[float, float]:
    """The nearest point a boat can reach to pixel (x, y), ignoring islands."""
    return min(SEA_X[1], max(SEA_X[0], x)), min(SEA_Y[1], max(SEA_Y[0], y))


def land_cells(state) -> frozenset[tuple[int, int]]:
    return frozenset((sq.row, sq.col) for side in state.islands for sq in state.islands[side])


def _on_land(x: float, y: float, land) -> bool:
    return any(cell_of(x + dx, y + dy) in land
               for dx in (-MARGIN, MARGIN) for dy in (-MARGIN, MARGIN))


def clear(a: tuple[float, float], b: tuple[float, float], land) -> bool:
    """True if a boat can sail the straight line from a to b without touching land."""
    n = max(1, int(math.dist(a, b)))
    return not any(_on_land(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, land)
                   for i in range(1, n + 1))


def path(start: tuple[int, int], goal: tuple[int, int], land) -> list[tuple[int, int]] | None:
    """Shortest water path of cells from start to goal (both included), or None.
    Diagonal steps only where both cells beside the corner are water."""
    if goal in land:
        return None
    prev = {start: None}
    todo = deque([start])
    while todo:
        cell = todo.popleft()
        if cell == goal:
            out = []
            while cell is not None:
                out.append(cell)
                cell = prev[cell]
            return out[::-1]
        r, c = cell
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            nxt = (r + dr, c + dc)
            if not (0 <= nxt[0] < ROWS and 0 <= nxt[1] < COLS) or nxt in prev or nxt in land:
                continue
            if dr and dc and ((r + dr, c) in land or (r, c + dc) in land):
                continue
            prev[nxt] = cell
            todo.append(nxt)
    return None


def route_length(boat: tuple[float, float], target: tuple[float, float], land) -> float:
    """Sailing distance in pixels (straight if clear, else along the water path); inf if unreachable."""
    if clear(boat, target, land):
        return math.dist(boat, target)
    cells = path(cell_of(*boat), cell_of(*target), land)
    if cells is None:
        return math.inf
    pts = [boat] + [cell_centre(*c) for c in cells[1:-1]] + [target]
    return sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))


def next_waypoint(boat: tuple[float, float], target: tuple[float, float], land) -> tuple[float, float] | None:
    """Where to steer now to reach target by water; None if there is no water path."""
    if clear(boat, target, land):
        return target
    cells = path(cell_of(*boat), cell_of(*target), land)
    if cells is None:
        return None
    pts = [cell_centre(*c) for c in cells[1:-1]] + [target]
    for p in reversed(pts):  # the farthest point along the path in clear sight
        if clear(boat, p, land):
            return p
    return pts[0]
