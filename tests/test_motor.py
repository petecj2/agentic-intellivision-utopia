"""The action layer against a small simulated game that follows step 4's measured rules."""


import pytest

from agentic_utopia.game import memory_map as mm
from agentic_utopia.game.rules import COSTS, KEYS, cell_centre
from agentic_utopia.game.state import Boat, GameState, MovingObject, Player, Square
from agentic_utopia.motor import steer
from agentic_utopia.motor.actuator import Motor
from agentic_utopia.motor.commands import Anchor, Build, BuyRebels, Launch, SteerTo, TakeBoat

ITEM_BY_KEY = {v: k for k, v in KEYS.items()}


class SimGame:
    """One side (L) of Utopia, per the step 4 measurements: cursor 0.3125 px/frame,
    keys need >= 6 frames with the disc released, a digit while selected clears it,
    Enter builds/launches if legal."""

    def __init__(self, gold=100):
        self.x, self.y = 42.0, 78.0
        self.disc = "NONE"
        self.key, self.key_left, self.key_held = None, 0, 0
        self.selected = None
        self.gold = gold
        self.counts = {name: 0 for name in mm.ITEMS.values()}
        self.squares = {sq: "empty" for sq in mm.ISLAND_SQUARES[0] + mm.ISLAND_SQUARES[1]}
        self.boats = []
        self.carrying = None
        self.frame = 0
        self.presses = []  # (frame, key, registered)

    def apply(self, fields):
        if "l_disc" in fields:
            self.disc = fields["l_disc"]
        if "l_press" in fields:
            self.key, self.key_left, self.key_held = fields["l_press"], fields.get("l_press_frames", 6), 0

    def tick(self):
        self.frame += 1
        if self.disc != "NONE":
            import math
            a = math.radians(steer.HEADINGS[self.disc])
            self.x = min(160, max(8, self.x + 0.3125 * math.cos(a)))
            self.y = min(96, max(8, self.y - 0.3125 * math.sin(a)))
        if self.key:
            if self.disc == "NONE":
                self.key_held += 1
            self.key_left -= 1
            if self.key_left <= 0:
                ok = self.key_held >= 6
                self.presses.append((self.frame, self.key, ok))
                if ok:
                    self._register(self.key)
                self.key = None

    def _register(self, key):
        cell = mm.cursor_cell(int(self.x * 256), int(self.y * 256))
        if key == "0":
            if self.carrying:
                self.boats.append(Boat("L", self.carrying, *cell))
                self.carrying = None
            else:
                boat = next((b for b in self.boats if (b.row, b.col) == cell and b.owner == "L"), None)
                if boat:
                    self.boats.remove(boat)
                    self.carrying = boat.kind
            return
        if key == "Enter":
            item, self.selected = self.selected, None
            if item is None or self.gold < COSTS[item]:
                return
            if item in ("pt_boat", "fishing_boat"):
                self.boats.append(Boat("L", item, 6, 2))
            elif item == "rebels":
                self.squares[(5, 15)] = "rebels"
            elif cell in mm.ISLAND_SQUARES[0] and self.squares[cell] == "empty":
                self.squares[cell] = item
            else:
                return
            self.gold -= COSTS[item]
            self.counts[item] += 1
            return
        self.selected = None if self.selected else ITEM_BY_KEY.get(key)

    def state(self):
        p = Player("L", self.gold, 1000, 0, 0, dict(self.counts), self.selected)
        q = Player("R", 100, 1000, 0, 0, {n: 0 for n in mm.ITEMS.values()}, None)
        islands = {s: [Square(r, c, self.squares[(r, c)]) for r, c in mm.ISLAND_SQUARES[i]]
                   for i, s in enumerate("LR")}
        kind = self.carrying or "cursor"
        cur = MovingObject(2, kind, int(self.x), int(self.y), int(self.x * 256), int(self.y * 256))
        return GameState({"L": p, "R": q}, islands, list(self.boats), [cur], {"L": cur, "R": None})


def run(game, *commands, limit=6000):
    motor = Motor()
    for c in commands:
        motor.submit(c)
    for _ in range(limit):
        game.apply(motor.packet(game.frame, game.state()))
        game.tick()
        if motor.idle:
            return commands
    raise AssertionError("commands did not finish")


# --- steering ------------------------------------------------------------------

@pytest.mark.parametrize("dx, dy, want", [(1, 0, "Right"), (0, -1, "Up"), (-1, 1, "Down-Left"),
                                          (2, -1, "Right-Up-Right"), (0, 1, "Down")])
def test_best_direction_is_the_nearest_of_16(dx, dy, want):
    assert steer.best_direction(dx, dy) == want


def test_release_just_before_arriving_to_allow_for_the_coast():
    assert steer.choose(100 << 8, 50 << 8, 101, 50, "Right") == "NONE"
    assert steer.choose(100 << 8, 50 << 8, 110, 50, "NONE") == "Right"


def test_hysteresis_keeps_a_good_enough_heading():
    # Target slightly below the Right axis: keep Right rather than flip to Right-Down-Right.
    assert steer.choose(100 << 8, 50 << 8, 130, 54, "Right") == "Right"


# --- macros in the simulated game ------------------------------------------------

def test_build_steers_presses_and_confirms():
    g = SimGame()
    (cmd,) = run(g, Build("L", item="housing", square=(5, 2)))
    assert cmd.status == "succeeded", cmd.reason
    assert g.squares[(5, 2)] == "housing" and g.gold == 40
    # Every key went in with the disc released and was held long enough.
    assert g.presses and all(ok for _, _, ok in g.presses)


def test_build_clears_a_stale_selection_first():
    g = SimGame()
    g.selected = "school"
    (cmd,) = run(g, Build("L", item="crops", square=(6, 4)))
    assert cmd.status == "succeeded" and g.squares[(6, 4)] == "crops"


@pytest.mark.parametrize("square, gold, reason", [((3, 12), 100, "not a square of L"),
                                                   ((5, 2), 10, "less than")])
def test_build_prechecks_fail_without_input(square, gold, reason):
    g = SimGame(gold=gold)
    (cmd,) = run(g, Build("L", item="housing", square=square))
    assert cmd.status == "failed" and reason in cmd.reason
    assert g.presses == []


def test_build_on_an_occupied_square_attempted_anyway_is_refused_by_the_game():
    g = SimGame()
    g.squares[(6, 4)] = "crops"
    (cmd,) = run(g, Build("L", item="crops", square=(6, 4), attempt_anyway=True))
    assert cmd.status == "failed" and g.gold == 100


def test_launch_then_harbour_full():
    g = SimGame()
    first, second = run(g, Launch("L", kind="fishing_boat"), Launch("L", kind="fishing_boat"))
    assert first.status == "succeeded" and g.gold == 75
    assert second.status == "failed" and "harbour" in second.reason


def test_take_boat_steer_and_anchor():
    g = SimGame()
    cmds = run(g, Launch("L", kind="fishing_boat"), TakeBoat("L"),
               SteerTo("L", x=cell_centre(6, 0)[0], y=cell_centre(6, 0)[1]), Anchor("L"))
    assert [c.status for c in cmds] == ["succeeded"] * 4, [c.reason for c in cmds]
    assert [(b.row, b.col) for b in g.boats] == [(6, 0)]


def test_anchor_without_a_boat_fails():
    (cmd,) = run(SimGame(), Anchor("L"))
    assert cmd.status == "failed" and "not steering" in cmd.reason


def test_rebels_report_where_they_landed():
    g = SimGame()
    (cmd,) = run(g, BuyRebels("L"))
    assert cmd.status == "succeeded" and cmd.detail["landed"] == [(5, 15)]
