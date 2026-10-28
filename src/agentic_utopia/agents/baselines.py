"""Step 6: the baseline ladder. Code-only agents, weakest first.

    idle               never acts
    random-buyer       now and then buys a random affordable thing, anywhere legal
    fixed-build-order  the manual's tips as a fixed list: housing early, a factory,
                       a fishing boat in round 1, hospitals late
    fisher             one fishing boat, chasing fish whenever it isn't building
    greedy             buys whatever raises this round's score most (economy model)
"""

from __future__ import annotations

import math
import random

from ..game import economy as eco
from ..game.rules import BOATS, BUILDINGS, COSTS, HARBOUR, cell_centre
from ..motor.commands import Anchor, Build, BuyRebels, ChaseFish, Command, Launch, TakeBoat
from .base import Agent, Observation

#: Don't start a purchase this close to the round end: it would finish after scoring.
LATE = 3


def nearest_free_square(obs: Observation):
    free = obs.state.free_squares(obs.side)
    if not free:
        return None
    cur = obs.state.cursors.get(obs.side)
    cx, cy = (cur.x, cur.y) if cur else (0, 0)
    return min(free, key=lambda s: math.dist(cell_centre(s.row, s.col), (cx, cy)))


def harbour_free(obs: Observation) -> bool:
    return not any((b.row, b.col) == HARBOUR[obs.side] for b in obs.state.boats)


def purchase(obs: Observation, item: str, rng: random.Random | None = None) -> Command | None:
    """A command buying ``item``, or None if it can't be placed now."""
    if obs.me.gold < COSTS[item]:
        return None
    if item in BOATS:
        return Launch(obs.side, kind=item) if harbour_free(obs) else None
    if item == "rebels":
        return BuyRebels(obs.side)
    if rng is not None:
        free = obs.state.free_squares(obs.side)
        square = rng.choice(free) if free else None
    else:
        square = nearest_free_square(obs)
    if square is None:
        return None
    return Build(obs.side, item=item, square=(square.row, square.col))


class Idle(Agent):
    """Never acts: the floor every other agent must beat."""

    name = "idle"

    def act(self, obs):
        return None


class RandomBuyer(Agent):
    """Roughly every two seconds, buys a random affordable item on a random square."""

    name = "random-buyer"
    ITEMS = BUILDINGS + BOATS + ("rebels",)

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.rng = random.Random(seed * 2 + (side == "R"))

    def act(self, obs):
        if obs.timer <= LATE or self.rng.random() > 1 / 120:
            return None
        affordable = [i for i in self.ITEMS if COSTS[i] <= obs.me.gold]
        if not affordable:
            return None
        return purchase(obs, self.rng.choice(affordable), self.rng)


class FixedBuildOrder(Agent):
    """The manual's tips, in order; then a repeating tail. Waits until it can afford
    the next item rather than skipping it (except a boat it can't place)."""

    name = "fixed-build-order"
    OPENING = ["housing", "fishing_boat", "factory", "crops", "crops", "factory", "school",
               "housing", "crops", "hospital", "factory", "hospital", "housing", "hospital"]
    TAIL = ["crops", "hospital", "housing", "factory", "school", "crops"]

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.i = 0

    def next_item(self):
        return self.OPENING[self.i] if self.i < len(self.OPENING) else self.TAIL[(self.i - len(self.OPENING)) % len(self.TAIL)]

    def act(self, obs):
        if obs.timer <= LATE:
            return None
        item = self.next_item()
        if item in BOATS and not harbour_free(obs):
            self.i += 1  # can't place it now; move on
            return None
        cmd = purchase(obs, item)
        if cmd is not None:
            self.i += 1
        return cmd


class Fisher(Agent):
    """One fishing boat, chasing fish whenever it isn't building. Builds between
    catches: when it can afford its next building and no fish is right alongside."""

    name = "fisher"
    BUILD = ["housing", "crops", "crops", "housing", "school", "factory", "hospital", "crops"]
    NEAR_FISH = 6.0

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.i = 0

    def next_build(self):
        return self.BUILD[self.i % len(self.BUILD)]

    def wants_to_build(self, state) -> bool:
        return (state.players[self.side].gold >= COSTS[self.next_build()]
                and bool(state.free_squares(self.side)))

    def fish_alongside(self, state) -> bool:
        cur = state.cursors.get(self.side)
        return cur is not None and any(math.dist((cur.x, cur.y), (f.x, f.y)) <= self.NEAR_FISH
                                       for f in state.of_kind("fish"))

    def act(self, obs):
        st, cur = obs.state, obs.state.cursors.get(obs.side)
        steering = cur is not None and cur.kind == "fishing_boat"
        anchored = [b for b in st.boats if b.owner == obs.side and b.kind == "fishing_boat"]
        if steering:
            if self.wants_to_build(st) and obs.timer > LATE and not self.fish_alongside(st):
                return Anchor(obs.side)
            return ChaseFish(obs.side, stop=lambda s: self.wants_to_build(s) and not self.fish_alongside(s))
        if cur is not None and cur.kind != "cursor":
            return None  # mid-sinking; wait for the cursor
        if not anchored:
            return purchase(obs, "fishing_boat")  # the first boat, or a replacement
        if self.wants_to_build(st) and obs.timer > LATE:
            cmd = purchase(obs, self.next_build())
            if cmd is not None:
                self.i += 1
                return cmd
        return TakeBoat(obs.side)

    def on_result(self, command):
        pass


class Greedy(Agent):
    """One-round lookahead: buy whatever raises this round's predicted score most,
    using the step 5 economy model. Ties go to the cheaper item."""

    name = "greedy"
    CANDIDATES = BUILDINGS + ("fishing_boat",)

    def act(self, obs):
        if obs.timer <= LATE:
            return None
        h = eco.Holdings.from_state(obs.state, obs.side)
        pop = obs.me.census
        base = eco.round_score(h, eco.population(pop, h)).total
        best, best_gain = None, 0
        for item in self.CANDIDATES:
            if COSTS[item] > obs.me.gold:
                continue
            if item == "fishing_boat" and not harbour_free(obs):
                continue
            if item in BUILDINGS and not obs.state.free_squares(obs.side):
                continue
            h2 = _add(h, item)
            gain = eco.round_score(h2, eco.population(pop, h2)).total - base
            if gain > best_gain or (gain == best_gain and best is not None and gain > 0 and COSTS[item] < COSTS[best]):
                best, best_gain = item, gain
        return purchase(obs, best) if best else None


def _add(h: eco.Holdings, item: str) -> eco.Holdings:
    field = {"factory": "factories", "school": "schools", "hospital": "hospitals", "housing": "housing",
             "crops": "crops", "fishing_boat": "fishing_boats", "fort": "forts"}[item]
    values = {f: getattr(h, f) for f in h.__dataclass_fields__}
    values[field] += 1
    return eco.Holdings(**values)


REGISTRY = {cls.name: cls for cls in (Idle, RandomBuyer, FixedBuildOrder, Fisher, Greedy)}


def _register_more() -> None:
    """Agents defined in other modules (imported late: they import this one)."""
    from .haiku import HaikuFishAdvisor, HaikuStrategist
    from .haiku_memory import HaikuMemory
    from .haiku_memory2 import ClaudeMemory2, HaikuMemory2, HaikuMemory2FishAdvisor
    from .haiku_memory3 import HaikuMemory3, HaikuMemory3a
    from .haiku_memory4 import HaikuMemory4
    from .planner import FishingPlanner, NoisyWaryPlanner, Planner, WaryFishingPlanner
    from .planner_memory import FishingPlannerMemory
    from .probes import (Discounted, EarlyHeavyRebels, EarlyRebels, HeavyRebels, HouseFirst, LateRebels, PTRaid,
                         SchoolsFirst)

    REGISTRY[Planner.name] = Planner
    REGISTRY[FishingPlanner.name] = FishingPlanner
    REGISTRY[WaryFishingPlanner.name] = WaryFishingPlanner
    REGISTRY[NoisyWaryPlanner.name] = NoisyWaryPlanner
    REGISTRY[FishingPlannerMemory.name] = FishingPlannerMemory
    REGISTRY[HaikuStrategist.name] = HaikuStrategist
    REGISTRY[HaikuMemory.name] = HaikuMemory
    REGISTRY[HaikuMemory2.name] = HaikuMemory2
    REGISTRY[ClaudeMemory2.name] = ClaudeMemory2
    REGISTRY[HaikuMemory3.name] = HaikuMemory3
    REGISTRY[HaikuMemory3a.name] = HaikuMemory3a
    REGISTRY[HaikuFishAdvisor.name] = HaikuFishAdvisor
    REGISTRY[HaikuMemory2FishAdvisor.name] = HaikuMemory2FishAdvisor
    REGISTRY[HaikuMemory4.name] = HaikuMemory4
    for probe in (HouseFirst, SchoolsFirst, Discounted, LateRebels, EarlyRebels, HeavyRebels, EarlyHeavyRebels, PTRaid):
        REGISTRY[probe.name] = probe
    from .memory_variants import ClaudeStrategyRecall, ClaudeStrategyRules
    from .opponent_memory import ClaudeOpponentMemory
    from .strategy import ClaudeStrategyMemory, StrategyMemory
    for cls in (StrategyMemory, ClaudeStrategyMemory, ClaudeOpponentMemory, ClaudeStrategyRules, ClaudeStrategyRecall):
        REGISTRY[cls.name] = cls


_register_more()
