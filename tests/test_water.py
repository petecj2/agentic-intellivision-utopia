"""Boat routing around the islands (motor/water.py), on the real map."""

import math

from agentic_utopia.game.rules import HARBOUR, cell_centre
from agentic_utopia.motor import water

# BACKTAB rows 0-10 as measured in step 8b: L/R = island squares.
MAP = """\
....................
....................
..L.......RR.R..R...
.LLL......RRRRRRR...
.LLL......RR..RRRR..
.LLLLL.........RRRR.
...LLLL.........RRR.
....LLLLL......RRRR.
...LLL.LLLLL.....R..
....................
....................
"""
LAND = frozenset((r, c) for r, line in enumerate(MAP.splitlines()) for c, ch in enumerate(line) if ch in "LR")


def test_map_has_both_islands():
    assert sum(1 for line in MAP.splitlines() for ch in line if ch == "L") == 29
    assert sum(1 for line in MAP.splitlines() for ch in line if ch == "R") == 29
    assert HARBOUR["L"] not in LAND and HARBOUR["R"] not in LAND


def test_cell_of_inverts_cell_centre():
    for r in range(water.ROWS):
        for c in range(water.COLS):
            assert water.cell_of(*cell_centre(r, c)) == (r, c)


def test_straight_line_into_the_island_is_not_clear():
    boat = cell_centre(*HARBOUR["R"])  # (152, 40)
    assert not water.clear(boat, (100, 70), LAND)
    assert water.clear(boat, (152, 12), LAND)  # straight up is open water


def test_right_harbour_routes_out_not_into_the_coast():
    boat = cell_centre(*HARBOUR["R"])
    fish = (100.0, 76.0)  # lower left, behind the right island: where the boat used to stick
    way = water.next_waypoint(boat, fish, LAND)
    # Not straight at it (that's into the coast): out along the right edge, which boats do sail down.
    assert way is not None and way[0] >= boat[0]
    assert water.clear(boat, way, LAND)
    assert water.route_length(boat, fish, LAND) > math.dist(boat, fish)


def test_route_reaches_target_by_following_waypoints():
    pos, fish = cell_centre(*HARBOUR["R"]), (100.0, 82.0)
    for _ in range(30):
        way = water.next_waypoint(pos, fish, LAND)
        assert water.clear(pos, way, LAND)
        pos = way
        if pos == fish:
            break
    assert pos == fish


def test_clear_target_is_steered_at_directly():
    boat = cell_centre(*HARBOUR["L"])
    assert water.next_waypoint(boat, (24.0, 84.0), LAND) == (24.0, 84.0)  # straight down the channel


def test_unreachable_target():
    assert water.path((0, 0), (3, 2), LAND) is None  # an island square
    assert water.route_length((12.0, 12.0), cell_centre(3, 2), LAND) == math.inf


def test_clamp_to_sea():
    assert water.clamp_to_sea(1.0, 95.0) == (8.0, 84.0)
    assert water.clamp_to_sea(50.0, 40.0) == (50.0, 40.0)
