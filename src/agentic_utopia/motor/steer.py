"""Closed-loop steering of a cursor (or the boat it is carrying).

Measured in step 4 (PLAN.md section 7.5): the cursor moves at a constant 0.3125
px/frame in all 16 disc directions, starts about 7 frames after the disc is
pressed, and coasts about 0.94 px after release. So steer along the closest of the
16 headings, change heading only when it is clearly better (each change risks the
start-up delay again), and release a little before arriving.
"""

from __future__ import annotations

import math

from ..mame.protocol import DISC_DIRECTIONS, NO_DISC

#: Heading of each disc direction in degrees, counter-clockwise from Right, with
#: screen y pointing down (so Up is +90).
HEADINGS = {name: (90 - 22.5 * i) % 360 for i, name in enumerate(DISC_DIRECTIONS)}

#: Release when this close (px): the cursor coasts ~0.94 px.
RELEASE_AT = 1.25
#: Change heading only if the current one is off by more than this (degrees).
HYSTERESIS = 16.0


def best_direction(dx: float, dy: float) -> str:
    """The disc direction pointing closest to (dx, dy), screen coordinates."""
    angle = math.degrees(math.atan2(-dy, dx)) % 360
    return min(HEADINGS, key=lambda d: _diff(HEADINGS[d], angle))


def _diff(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def choose(x88: int, y88: int, tx: float, ty: float, held: str) -> str:
    """Disc direction to hold now to reach integer-pixel target (tx, ty)."""
    dx, dy = tx - x88 / 256, ty - y88 / 256
    if math.hypot(dx, dy) <= RELEASE_AT:
        return NO_DISC
    want = best_direction(dx, dy)
    if held in HEADINGS:
        angle = math.degrees(math.atan2(-dy, dx)) % 360
        if _diff(HEADINGS[held], angle) <= HYSTERESIS:
            return held
    return want
