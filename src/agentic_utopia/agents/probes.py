"""Step P (PLAN.md section 12): code-planner-fish with one strategy changed, no model.

Each probe asks whether one lever, hard-coded, beats code-planner-fish at 30 x 60 s.
If none does, a learner has nothing to learn toward; if one does, by how much says how
much room there is. Step H (section 12.1) chose them:

- probe-house-first: the opening. A house in round 1 and a second by round 4, where
  code-planner-fish has none until round 3 and about one by round 10.
- probe-schools: population control. At least 3 schools by round 10 and 9 by 20 (the
  games code-planner-fish won had 9.0 at round 20, the ones it lost 6.9).
- probe-discount: an optimistic simulator. Later rounds count for less in the
  look-ahead (x0.97 a round), so it values points now over income later; it forecasts
  12% high at round 1.
- probe-rebels: idle gold. From round 21, after its own purchases, rebels on the
  opponent's island with gold beyond a reserve; it ends games with 437 gold unspent.
- probe-pt-raid: fishing decides these games, and code-planner-fish fishes every
  round. A PT boat, and after its purchases each round it hunts the opponent's fishing
  boat instead of fishing (and fishes when there is nothing to hunt).

Everything else is code-planner-fish's: the same simulator, the same fishing.
"""

from __future__ import annotations

import math
from dataclasses import replace

from ..motor.commands import Anchor, BuyRebels, ChaseBoat, Launch, TakeBoat
from ..game.rules import COSTS
from .base import Observation
from .baselines import LATE, harbour_free
from .planner import FishingPlanner, Sim, buy, candidate_sets, greedy_round, plan_round, score_and_next


def _contains(items: tuple[str, ...], must: list[str]) -> bool:
    return all(items.count(i) >= must.count(i) for i in set(must))


def plan_round_with(s: Sim, rounds_left: int, must: list[str], depth: int) -> tuple[tuple[str, ...], int]:
    """plan_round over only the sets that include ``must``; plain plan_round if none of
    them can be bought."""
    best, best_total = None, -1
    for items in candidate_sets(s):
        if not _contains(items, must):
            continue
        t = buy(s, list(items))
        if t is None:
            continue
        total = _rollout(t, rounds_left, depth)
        key = (total, -len(items), -sum(COSTS[i] for i in items))
        if best is None or key > (best_total, -len(best), -sum(COSTS[i] for i in best)):
            best, best_total = items, total
    return (best, best_total) if best is not None else plan_round(s, rounds_left, depth=depth)


def _rollout(s: Sim, rounds_left: int, depth: int, discount: float = 1.0) -> float:
    """planner.rollout, with round k after this one weighted by ``discount`` ** k."""
    total = 0.0
    for k in range(rounds_left):
        if k:
            if depth <= 1:
                s = greedy_round(s)
            else:
                items, _ = plan_round_discounted(s, rounds_left - k, depth - 1, discount)
                s = buy(s, list(items)) or s
        score, s = score_and_next(s)
        total += score * discount ** k
    return total


def plan_round_discounted(s: Sim, rounds_left: int, depth: int, discount: float) -> tuple[tuple[str, ...], float]:
    best, best_total = (), -1.0
    for items in candidate_sets(s):
        t = buy(s, list(items))
        if t is None:
            continue
        total = _rollout(t, rounds_left, depth, discount)
        key = (total, -len(items), -sum(COSTS[i] for i in items))
        if key > (best_total, -len(best), -sum(COSTS[i] for i in best)):
            best, best_total = items, total
    return best, best_total


class HouseFirst(FishingPlanner):
    """code-planner-fish with a house in round 1 and a second by round 4."""

    name = "probe-house-first"

    def plan(self, sim, rounds_left, depth, obs):
        need = (obs.round <= 1 and sim.housing < 1) or (obs.round <= 4 and sim.housing < 2)
        if need and sim.gold >= COSTS["housing"]:
            return plan_round_with(sim, rounds_left, ["housing"], depth)
        return super().plan(sim, rounds_left, depth, obs)


def schools_target(rnd: int) -> int:
    """At least 3 schools by round 10 and 9 by round 20, rising evenly."""
    return math.ceil(0.3 * rnd) if rnd <= 10 else min(9, 3 + math.ceil(0.6 * (rnd - 10)))


class SchoolsFirst(FishingPlanner):
    """code-planner-fish that keeps its schools at or above schools_target."""

    name = "probe-schools"

    def plan(self, sim, rounds_left, depth, obs):
        if sim.schools < schools_target(obs.round) and sim.gold >= COSTS["school"]:
            return plan_round_with(sim, rounds_left, ["school"], depth)
        return super().plan(sim, rounds_left, depth, obs)


class Discounted(FishingPlanner):
    """code-planner-fish valuing round k ahead at DISCOUNT ** k."""

    name = "probe-discount"
    DISCOUNT = 0.97

    def plan(self, sim, rounds_left, depth, obs):
        items, total = plan_round_discounted(sim, rounds_left, depth, self.DISCOUNT)
        return items, round(_rollout(buy(sim, list(items)) or sim, rounds_left, depth))  # forecast undiscounted


class LateRebels(FishingPlanner):
    """code-planner-fish that, from round FROM_ROUND, buys rebels for the opponent's
    island after its own purchases, up to PER_ROUND a round, keeping RESERVE gold."""

    name = "probe-rebels"
    FROM_ROUND = 21
    PER_ROUND = 3
    RESERVE = 60

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.rebels_round, self.rebels_sent = None, 0

    def after_purchases(self, obs: Observation):
        if obs.round < self.FROM_ROUND or obs.timer <= LATE:
            return None
        if self.rebels_round != obs.round:
            self.rebels_round, self.rebels_sent = obs.round, 0
        if self.rebels_sent >= self.PER_ROUND or obs.me.gold - COSTS["rebels"] < self.RESERVE:
            return None
        self.rebels_sent += 1
        return BuyRebels(obs.side)


class EarlyRebels(LateRebels):
    """probe-rebels from round 15 (rebels sweep)."""

    name = "probe-rebels-r15"
    FROM_ROUND = 15


class HeavyRebels(LateRebels):
    """probe-rebels with up to 5 a round (rebels sweep)."""

    name = "probe-rebels-x5"
    PER_ROUND = 5


class EarlyHeavyRebels(LateRebels):
    """probe-rebels from round 15, up to 5 a round, keeping 30 gold (rebels sweep)."""

    name = "probe-rebels-r15x5"
    FROM_ROUND = 15
    PER_ROUND = 5
    RESERVE = 30


class PTRaid(FishingPlanner):
    """code-planner-fish with a PT boat: after its purchases each round it takes the PT
    boat out and hunts the opponent's fishing boat until 4 s before the round ends,
    instead of fishing. While it has no PT boat and there is prey, it plans with the PT
    boat's 40 gold set aside, then launches it after the purchases (code-planner-fish
    spends nearly all its gold, so without the set-aside the raid rarely starts before
    the opponent stops buying boats). It fishes in any round with nothing to hunt."""

    name = "probe-pt-raid"
    RESERVE = 0
    FROM_ROUND = 2

    def plan(self, sim, rounds_left, depth, obs):
        wants_pt = (obs.round >= self.FROM_ROUND and self._prey(obs)
                    and not any(b.owner == obs.side and b.kind == "pt_boat" for b in obs.state.boats))
        if wants_pt and sim.gold >= COSTS["pt_boat"]:
            items, total = super().plan(replace(sim, gold=sim.gold - COSTS["pt_boat"]), rounds_left, depth, obs)
            return items, total
        return super().plan(sim, rounds_left, depth, obs)

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.raid_round = None

    @staticmethod
    def _other(obs):
        return "R" if obs.side == "L" else "L"

    def _prey(self, obs) -> bool:
        st, other = obs.state, self._other(obs)
        cur = st.cursors.get(other)
        return (cur is not None and cur.kind == "fishing_boat") or any(
            b.owner == other and b.kind == "fishing_boat" for b in st.boats)

    def act(self, obs: Observation):
        cur = obs.state.cursors.get(obs.side)
        if cur is not None and cur.kind == "pt_boat" and (self.planned_round != obs.round or obs.timer <= LATE + 1):
            return Anchor(obs.side)  # bring the cursor home before planning, and at the round's end
        return super().act(obs)

    def after_purchases(self, obs: Observation):
        st, side = obs.state, obs.side
        if obs.round < self.FROM_ROUND or obs.timer <= LATE + 2:
            return None
        cur = st.cursors.get(side)
        pt = [b for b in st.boats if b.owner == side and b.kind == "pt_boat"]
        steering_pt = cur is not None and cur.kind == "pt_boat"
        if steering_pt:
            if self.raid_round == obs.round or not self._prey(obs):
                return Anchor(side)  # the raid is over, or nothing to hunt
            self.raid_round = obs.round
            budget, seen = max(0, (obs.timer - 4) * 60), [0]

            def stop(state, budget=budget, seen=seen):
                seen[0] += 1
                return seen[0] >= budget

            return ChaseBoat(side, stop=stop)
        if self.raid_round == obs.round or not self._prey(obs):
            return self._take_fishing_boat(obs)
        if not pt:
            if obs.me.gold >= COSTS["pt_boat"] + self.RESERVE and harbour_free(obs):
                return Launch(side, kind="pt_boat")
            return self._take_fishing_boat(obs)
        return TakeBoat(side, cell=(pt[0].row, pt[0].col))

    def _take_fishing_boat(self, obs):
        """Take our fishing boat by its cell, so TakeBoat's nearest-boat default doesn't
        pick the PT boat; code-planner-fish then chases fish with it."""
        if self.fishing_round == obs.round:
            return None
        ours = [b for b in obs.state.boats if b.owner == obs.side and b.kind == "fishing_boat"]
        return TakeBoat(obs.side, cell=(ours[0].row, ours[0].col)) if ours else None
