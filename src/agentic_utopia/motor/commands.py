"""Verified macros: each command drives one side's inputs and confirms the result in RAM.

A command is stepped once per frame with the decoded game state and returns that
side's input fields (unprefixed: ``disc``, ``press``, ``press_frames``). It ends
``succeeded`` or ``failed`` with a reason. Preconditions the game would refuse
(gold, someone else's square, an occupied square, a full harbour) fail *before* any
input unless ``attempt_anyway`` is set, which exists to check the game refuses
them too.

Input rules, all measured in step 4 (PLAN.md section 7.5):
  * A key must be held at least 6 frames (two 20 Hz game reads); we use 8.
  * A key pressed while the disc is held is ignored, so every press releases the
    disc in the same packet (which works: gap 0 measured fine).
  * A digit pressed while an item is already selected clears the selection.
"""

from __future__ import annotations

import math
from collections.abc import Generator
from dataclasses import dataclass, field

from ..game import memory_map as mm
from ..game.rules import BOATS, BUILDINGS, COSTS, HARBOUR, KEYS, cell_centre
from ..game.state import GameState
from ..mame.protocol import NO_DISC
from . import steer, water

PRESS_FRAMES = 8
#: Frames to wait for the game to react to a key before calling it a failure.
REACT = 30
#: Steering gives up after this long, or after this long without moving.
STEER_TIMEOUT = 1200
STUCK_AFTER = 45
#: Arrived means within this many pixels of the target, and stopped.
ARRIVE_TOL = 2.5
#: Lowest pixel row a boat can anchor in: row 11 is the status line, which has no
#: water cell, so a boat down there can't be let go (step 6; the disassembly notes
#: boats can float off the bottom).
LOWEST_ANCHOR_Y = 84

Io = tuple[int, GameState]
Fields = dict[str, object]


class CommandFailed(Exception):
    pass


@dataclass
class Command:
    side: str
    attempt_anyway: bool = False
    status: str = "pending"  # pending, running, succeeded, failed
    reason: str = ""
    started_at: int | None = None
    finished_at: int | None = None
    detail: dict = field(default_factory=dict)

    _gen: Generator | None = field(default=None, repr=False)
    _held: str = field(default=NO_DISC, repr=False)

    # -- driving -------------------------------------------------------------

    def step(self, frame: int, state: GameState) -> Fields:
        if self.status in ("succeeded", "failed"):
            return {}
        try:
            if self._gen is None:
                self.status, self.started_at = "running", frame
                self._gen = self.run()
                next(self._gen)  # every run() opens with ``io = yield {}``
            fields = self._gen.send((frame, state))
        except StopIteration:
            self._finish(frame, "succeeded")
            return self._release()
        except CommandFailed as exc:
            self._finish(frame, "failed", str(exc))
            return self._release()
        if "disc" in fields:
            self._held = fields["disc"]
        return fields

    def _finish(self, frame: int, status: str, reason: str = "") -> None:
        self.status, self.reason, self.finished_at = status, reason, frame

    def _release(self) -> Fields:
        if self._held != NO_DISC:
            self._held = NO_DISC
            return {"disc": NO_DISC}
        return {}

    @property
    def frames(self) -> int | None:
        if self.started_at is None or self.finished_at is None:
            return None
        return self.finished_at - self.started_at

    def describe(self) -> str:
        return type(self).__name__

    # -- building blocks (used with ``io = yield from ...``) -------------------

    def run(self) -> Generator[Fields, Io, None]:
        raise NotImplementedError
        yield {}

    def _player(self, state: GameState):
        return state.players[self.side]

    def _cursor(self, state: GameState):
        return state.cursors.get(self.side)

    def _press(self, key: str) -> Generator[Fields, Io, Io]:
        """Release the disc and press ``key`` in one packet, then let it play out."""
        io = yield {"disc": NO_DISC, "press": key, "press_frames": PRESS_FRAMES}
        for _ in range(PRESS_FRAMES):
            io = yield {}
        return io

    def _until(self, io: Io, predicate, timeout: int, failure: str) -> Generator[Fields, Io, Io]:
        for _ in range(timeout):
            if predicate(io[1]):
                return io
            io = yield {}
        if predicate(io[1]):
            return io
        raise CommandFailed(failure)

    def _clear_selection(self, io: Io) -> Generator[Fields, Io, Io]:
        selected = self._player(io[1]).selected
        if selected is None:
            return io
        io = yield from self._press(KEYS[selected])  # a digit while selected clears it
        return (yield from self._until(io, lambda s: self._player(s).selected is None, REACT,
                                       f"could not clear the selected {selected}"))

    def _steer(self, io: Io, tx: float, ty: float) -> Generator[Fields, Io, Io]:
        """Steer the cursor (or the boat it carries) to integer pixel (tx, ty)."""
        held, last_pos, still, start = NO_DISC, None, 0, io[0]
        while True:
            frame, state = io
            cur = self._cursor(state)
            if cur is None:
                io = yield {}
                continue
            if frame - start > STEER_TIMEOUT:
                raise CommandFailed(f"steering timed out at ({cur.x}, {cur.y}) heading for ({tx}, {ty})")
            want = steer.choose(cur.x88, cur.y88, tx, ty, held)
            pos = (cur.x88, cur.y88)
            still = still + 1 if pos == last_pos else 0
            last_pos = pos
            if want == NO_DISC:
                if held != NO_DISC:
                    held = NO_DISC
                    io = yield {"disc": NO_DISC}
                    continue
                if still >= 6:  # stopped: check where we ended up
                    if abs(cur.x88 / 256 - tx) <= ARRIVE_TOL and abs(cur.y88 / 256 - ty) <= ARRIVE_TOL:
                        return io
                    want = steer.best_direction(tx - cur.x88 / 256, ty - cur.y88 / 256)
                else:
                    io = yield {}
                    continue
            elif held != NO_DISC and still >= STUCK_AFTER:
                raise CommandFailed(f"blocked at ({cur.x}, {cur.y}) heading for ({tx}, {ty})")
            if want != held:
                held = want
                io = yield {"disc": want}
            else:
                io = yield {}


# --------------------------------------------------------------------------


@dataclass
class SteerTo(Command):
    x: float = 0
    y: float = 0

    def describe(self) -> str:
        return f"steer to ({self.x}, {self.y})"

    def run(self):
        io = yield {}
        io = yield from self._steer(io, self.x, self.y)
        cur = self._cursor(io[1])
        self.detail = {"at": [cur.x, cur.y], "cell": list(cur.cell)}


@dataclass
class Build(Command):
    item: str = "crops"
    square: tuple[int, int] = (0, 0)

    def describe(self) -> str:
        return f"build {self.item} at {tuple(self.square)}"

    def run(self):
        io = yield {}
        state = io[1]
        if self.item not in BUILDINGS:
            raise CommandFailed(f"{self.item} is not a building")
        own = mm.ISLAND_SQUARES[0 if self.side == "L" else 1]
        square = tuple(self.square)
        target = next((s for s in state.islands["L"] + state.islands["R"] if (s.row, s.col) == square), None)
        player = self._player(state)
        if not self.attempt_anyway:
            if square not in own:
                raise CommandFailed(f"{square} is not a square of {self.side}'s island")
            if target is not None and not target.empty:
                raise CommandFailed(f"{square} is occupied by {target.contents}")
            if player.gold < COSTS[self.item]:
                raise CommandFailed(f"{player.gold} gold is less than {self.item}'s {COSTS[self.item]}")
        gold, count = player.gold, player.counts[self.item]
        io = yield from self._clear_selection(io)
        io = yield from self._steer(io, *cell_centre(*square))
        io = yield from self._press(KEYS[self.item])
        io = yield from self._until(io, lambda s: self._player(s).selected == self.item, REACT,
                                    f"pressing {KEYS[self.item]} did not select {self.item}")
        io = yield from self._press("Enter")

        def built(s):
            # The count must rise: the square alone can't tell a new building from
            # one that was already there.
            sq = next((q for q in s.islands["L"] + s.islands["R"] if (q.row, q.col) == square), None)
            return self._player(s).counts[self.item] > count and sq is not None and sq.contents == self.item

        io = yield from self._until(io, built, REACT, f"the game did not build {self.item} at {square}")
        after = self._player(io[1])
        self.detail = {"gold": [gold, after.gold], "count": [count, after.counts[self.item]]}


@dataclass
class Launch(Command):
    kind: str = "fishing_boat"

    def describe(self) -> str:
        return f"launch {self.kind}"

    def run(self):
        io = yield {}
        state = io[1]
        if self.kind not in BOATS:
            raise CommandFailed(f"{self.kind} is not a boat")
        player = self._player(state)
        harbour = HARBOUR[self.side]
        in_harbour = [b for b in state.boats if (b.row, b.col) == harbour]
        if not self.attempt_anyway:
            blocking = [b for b in in_harbour
                        if not (self.kind == "pt_boat" and b.owner != self.side and b.kind == "fishing_boat")]
            if blocking:
                raise CommandFailed(f"harbour {harbour} is occupied by {blocking[0].owner}'s {blocking[0].kind}")
            if player.gold < COSTS[self.kind]:
                raise CommandFailed(f"{player.gold} gold is less than {self.kind}'s {COSTS[self.kind]}")
        gold, count = player.gold, player.counts[self.kind]
        io = yield from self._clear_selection(io)
        io = yield from self._press(KEYS[self.kind])
        io = yield from self._until(io, lambda s: self._player(s).selected == self.kind, REACT,
                                    f"pressing {KEYS[self.kind]} did not select {self.kind}")
        io = yield from self._press("Enter")
        io = yield from self._until(io, lambda s: self._player(s).counts[self.kind] > count, REACT,
                                    f"the game did not launch a {self.kind}")
        after = self._player(io[1])
        self.detail = {"gold": [gold, after.gold], "count": [count, after.counts[self.kind]]}


@dataclass
class BuyRebels(Command):
    """Rebels land at a random spot on the opponent's island (manual)."""

    def describe(self) -> str:
        return "buy rebels"

    def run(self):
        io = yield {}
        player = self._player(io[1])
        if not self.attempt_anyway and player.gold < COSTS["rebels"]:
            raise CommandFailed(f"{player.gold} gold is less than rebels' {COSTS['rebels']}")
        gold = player.gold
        other = "R" if self.side == "L" else "L"
        before = {(q.row, q.col) for q in io[1].islands[other] if q.contents == "rebels"}
        io = yield from self._clear_selection(io)
        io = yield from self._press(KEYS["rebels"])
        io = yield from self._until(io, lambda s: self._player(s).selected == "rebels", REACT,
                                    "pressing 7 did not select rebels")
        io = yield from self._press("Enter")
        io = yield from self._until(io, lambda s: self._player(s).gold <= gold - COSTS["rebels"], REACT,
                                    "the game did not take payment for rebels")
        io = yield from self._until(
            io, lambda s: {(q.row, q.col) for q in s.islands[other] if q.contents == "rebels"} - before,
            REACT * 4, "paid for rebels, but none appeared on the opponent's island")
        landed = {(q.row, q.col) for q in io[1].islands[other] if q.contents == "rebels"} - before
        self.detail = {"gold": [gold, self._player(io[1]).gold], "landed": sorted(landed)}


@dataclass
class TakeBoat(Command):
    """Put the cursor on one of our anchored boats and take control of it (key 0)."""

    cell: tuple[int, int] | None = None  # default: our boat nearest the cursor

    def describe(self) -> str:
        return f"take boat at {tuple(self.cell) if self.cell else 'nearest'}"

    def run(self):
        io = yield {}
        state = io[1]
        cur = self._cursor(state)
        if cur is not None and cur.kind in BOATS:
            raise CommandFailed(f"already steering a {cur.kind}")
        ours = [b for b in state.boats if b.owner == self.side]
        if self.cell is not None:
            boat = next((b for b in ours if (b.row, b.col) == tuple(self.cell)), None)
            if boat is None and not self.attempt_anyway:
                raise CommandFailed(f"no boat of {self.side}'s at {tuple(self.cell)}")
            cell = tuple(self.cell)
        else:
            if not ours:
                raise CommandFailed(f"{self.side} has no anchored boat")
            cx, cy = (cur.x, cur.y) if cur else (0, 0)
            boat = min(ours, key=lambda b: abs(cell_centre(b.row, b.col)[0] - cx) + abs(cell_centre(b.row, b.col)[1] - cy))
            cell = (boat.row, boat.col)
        io = yield from self._clear_selection(io)
        io = yield from self._steer(io, *cell_centre(*cell))
        io = yield from self._press("0")
        io = yield from self._until(io, lambda s: (c := self._cursor(s)) is not None and c.kind in BOATS, REACT,
                                    f"pressing 0 at {cell} did not take a boat")
        self.detail = {"cell": list(cell), "kind": self._cursor(io[1]).kind}


#: Where Anchor tries again when 0 won't let go: where it is, then up, up-left, up-right.
ANCHOR_NUDGES = ((0, 0), (0, -8), (-8, -8), (8, -8))


@dataclass
class Anchor(Command):
    """Let go of the boat being steered (key 0); it anchors where it is."""

    def describe(self) -> str:
        return "anchor"

    def run(self):
        io = yield {}
        cur = self._cursor(io[1])
        if cur is None or cur.kind not in BOATS:
            raise CommandFailed("not steering a boat")
        if cur.y > LOWEST_ANCHOR_Y:  # off the bottom of the map: come back up first
            io = yield from self._steer(io, cur.x, LOWEST_ANCHOR_Y - 4)
            cur = self._cursor(io[1])
        kind = cur.kind
        # Some spots won't take an anchor (seen 2026-10-19: a boat at (98, 82) refused 8
        # times, and the agent bought nothing that round). Then nudge it into open water
        # and try again; a boat that anchors at once is unaffected.
        for i, (dx, dy) in enumerate(ANCHOR_NUDGES):
            if i:
                try:
                    io = yield from self._steer(io, cur.x + dx, cur.y + dy)
                except CommandFailed:
                    pass  # blocked that way: press 0 where it is, then try the next nudge
            cur = self._cursor(io[1])
            cell = cur.cell
            io = yield from self._press("0")
            try:
                io = yield from self._until(io, lambda s: (c := self._cursor(s)) is not None and c.kind == "cursor",
                                            REACT, f"pressing 0 did not let go of the boat at ({cur.x}, {cur.y}), "
                                            f"cell {cur.cell}")
                break
            except CommandFailed:
                if i == len(ANCHOR_NUDGES) - 1:
                    raise
        boats = [b for b in io[1].boats if b.owner == self.side and b.kind == kind]
        self.detail = {"kind": kind, "steered_cell": list(cell),
                       "anchored_cells": [[b.row, b.col] for b in boats]}


@dataclass
class ChaseFish(Command):
    """Follow the nearest school of fish with the fishing boat being steered.

    Measured in step 6: fishing pays 1 gold about every 158 frames while the boat
    sits ~3 px from the school (the boat a little to its left); fish move about as
    fast as a boat (0.09-0.19 px/frame) and sometimes jump elsewhere; a pirate that
    reaches the boat sinks it. So: aim 3 px left of the fish nearest by water, sail
    round the islands to it (motor/water.py; straight at it, the right seat's boat
    never left its harbour), stop when there, and run from any pirate within
    ``flee_within`` pixels, never into land.

    Runs until ``stop(state)`` is true (succeeded), or the boat is lost (failed).
    """

    stop: object = None  # callable(GameState) -> bool; None means chase forever
    flee_within: float = 20.0
    #: Also run from the opponent's PT boat while they steer it (code-planner-fish-wary).
    flee_pt: bool = False
    aim_offset: float = -3.0
    close_enough: float = 2.5

    def describe(self) -> str:
        return "chase fish"

    @staticmethod
    def _flee(boat, threat, land) -> str:
        """The direction most directly away from the pirate that isn't into land."""
        away = math.atan2(boat[1] - threat[1], boat[0] - threat[0])
        best, best_score = steer.best_direction(boat[0] - threat[0], boat[1] - threat[1]), -2.0
        for name, heading in steer.HEADINGS.items():
            a = math.radians(heading)
            dx, dy = math.cos(a), -math.sin(a)  # headings are compass-style: 90 = up, y grows down
            if not water.clear(boat, (boat[0] + 8 * dx, boat[1] + 8 * dy), land):
                continue
            score = math.cos(math.atan2(dy, dx) - away)
            if score > best_score:
                best, best_score = name, score
        return best

    def run(self):
        io = yield {}
        cur = self._cursor(io[1])
        if cur is None or cur.kind != "fishing_boat":
            raise CommandFailed("not steering a fishing boat")
        held = NO_DISC
        self.detail = {"gold_start": self._player(io[1]).gold}
        while True:
            frame, state = io
            cur = self._cursor(state)
            if cur is None or cur.kind != "fishing_boat":
                self.detail["gold_end"] = self._player(state).gold
                raise CommandFailed(f"lost the boat ({cur.kind if cur else 'no cursor'})")
            if self.stop is not None and self.stop(state):
                self.detail["gold_end"] = self._player(state).gold
                return
            boat = (cur.x88 / 256, cur.y88 / 256)
            land = water.land_cells(state)
            want = NO_DISC
            pirates = [(o.x88 / 256, o.y88 / 256) for o in state.of_kind("pirate")]
            pt = state.cursors.get("R" if self.side == "L" else "L") if self.flee_pt else None
            if pt is not None and pt.kind == "pt_boat":
                pirates.append((pt.x88 / 256, pt.y88 / 256))
            threat = min(pirates, key=lambda p: math.dist(p, boat), default=None)
            if threat and math.dist(threat, boat) < self.flee_within:
                want = self._flee(boat, threat, land)
            else:
                # The school nearest by water, not as the crow flies: islands are in the way.
                # Schools also drift past the sea's edges; aim for the nearest point a boat can reach.
                aims = [water.clamp_to_sea(o.x88 / 256 + self.aim_offset, o.y88 / 256)
                        for o in state.of_kind("fish")]
                aims = [(water.route_length(boat, a, land), a) for a in aims]
                aims = [(d, a) for d, a in aims if d < math.inf]
                if aims:
                    d, aim = min(aims)
                    if d > self.close_enough:
                        way = water.next_waypoint(boat, aim, land) or aim
                        want = steer.best_direction(way[0] - boat[0], way[1] - boat[1])
            if want != held:
                held = want
                io = yield {"disc": want}
            else:
                io = yield {}


@dataclass
class ChaseBoat(Command):
    """Steer our PT boat onto the opponent's fishing boat, which sinks it (manual: a PT
    boat "sinks the opponent's fishing boats by moving onto them").

    The target is the opponent's fishing boat it is steering, else its nearest anchored
    one; the PT boat sails round the islands to it (motor/water.py). Runs until
    ``stop(state)`` is true (succeeded); ``detail["sinks"]`` counts the times a target
    went down while we chased it. Fails if we aren't steering a PT boat.
    """

    stop: object = None  # callable(GameState) -> bool; None means chase forever

    def describe(self) -> str:
        return "chase boat"

    def _target(self, state: GameState, boat):
        other = "R" if self.side == "L" else "L"
        cur = state.cursors.get(other)
        if cur is not None and cur.kind == "fishing_boat":
            return cur.x88 / 256, cur.y88 / 256
        anchored = [cell_centre(b.row, b.col) for b in state.boats if b.owner == other and b.kind == "fishing_boat"]
        return min(anchored, key=lambda p: math.dist(p, boat), default=None)

    def run(self):
        io = yield {}
        cur = self._cursor(io[1])
        if cur is None or cur.kind != "pt_boat":
            raise CommandFailed("not steering a PT boat")
        held = NO_DISC
        other = "R" if self.side == "L" else "L"
        self.detail = {"sinks": 0}
        was_sinking = False
        anchored = None
        while True:
            frame, state = io
            cur = self._cursor(state)
            if cur is None or cur.kind != "pt_boat":
                raise CommandFailed(f"lost the PT boat ({cur.kind if cur else 'no cursor'})")
            if self.stop is not None and self.stop(state):
                return
            theirs = state.cursors.get(other)
            sinking = theirs is not None and theirs.kind == "sinking_boat"
            if sinking and not was_sinking:
                self.detail["sinks"] += 1
            was_sinking = sinking
            boat = (cur.x88 / 256, cur.y88 / 256)
            now = [cell_centre(b.row, b.col) for b in state.boats if b.owner == other and b.kind == "fishing_boat"]
            if anchored is not None and len(now) < len(anchored) and any(math.dist(p, boat) < 10 for p in anchored):
                self.detail["sinks"] += 1  # an anchored boat went down beside us
            anchored = now
            target = self._target(state, boat)
            want = NO_DISC
            if target is not None:
                land = water.land_cells(state)
                aim = water.clamp_to_sea(*target)
                way = water.next_waypoint(boat, aim, land) or aim
                if math.dist(way, boat) > 0.5:
                    want = steer.best_direction(way[0] - boat[0], way[1] - boat[1])
            if want != held:
                held = want
                io = yield {"disc": want}
            else:
                io = yield {}
