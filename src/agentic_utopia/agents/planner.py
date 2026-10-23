"""Step 8a: the code-only planner, the comparison point for the LLM strategists.

At the start of each round it picks this round's purchases to maximise its own
**total score over the rest of the game**, not just this round's (that is greedy).

How: rollout planning, two levels deep. For every set of purchases it could make
this round (up to MAX_BUYS items, buying nothing included), it simulates the rest of
the game with the step 5 economy model and buys the set with the highest simulated
total. Because a set is valued by everything it enables later, the planner invests
when the income pays off, saves when a bigger purchase next round is worth more, and
stops investing near the end.

Depth matters (measured in simulation, 10 x 30 s): with greedy making the later
rounds' purchases (depth 1) the planner barely beat greedy (490 vs 488), because
greedy undervalues every plan that needs it to save. With the depth-1 planner making
the later purchases (depth 2) it scored 528: it saves in round 3 for a second house
in round 4, uses crops for food, and keeps its population low.

The simulator:
- Income, population and round score are the step 5 formulas (game/economy.py),
  written here float-tolerant so crops can be expected counts.
- Crops die at random (measured in step 8a, PLAN.md section 7.9): a third die at the
  end of their first round, the rest mostly within 3-5 rounds. Crops are tracked by
  age as expected counts using that survival curve.
- A predicted rebellion adds a rebel on a free square, or destroys a crop if none.
- One fishing boat at most (the harbour holds one, and the planner doesn't fish).
- Gold earned during rounds (rain, fishing) is ignored: it was 0 in 229/240 rounds.
  The fishing planner (code-planner-fish, below) adds the fishing gold it expects.

It re-plans every round from the real state, so the simulator's errors don't pile up.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass, replace

from ..game.economy import FLAT_INCOME, MAX_POPULATION
from ..game.rules import COSTS
from ..motor.commands import Anchor, ChaseFish, TakeBoat
from .base import Agent, Observation
from .baselines import LATE, harbour_free, purchase

ISLAND_SQUARES = 29
#: Most purchases planned for one round. A build takes 1.4-2.8 s, so a 30 s round
#: fits about 10; 5 keeps the search small and is rarely binding.
MAX_BUYS = 5
#: P(a crop of this age survives to the next round), from 27 crops over 3 seeds:
#: lived 1 round: 9, 2: 1, 3: 4, 4: 5, 5: 5, 6: 2, longer: 1.
CROP_SURVIVAL = (18 / 27, 17 / 18, 13 / 17, 8 / 13, 3 / 8, 1 / 3, 1 / 3)
ITEMS = ("factory", "school", "hospital", "housing", "crops", "fishing_boat")


@dataclass(frozen=True, slots=True)
class Sim:
    """What one island looks like at the start of a round, for planning."""

    factories: int = 0
    schools: int = 0
    hospitals: int = 0
    housing: int = 0
    forts: int = 0
    fishing_boats: int = 0
    crops: tuple[float, ...] = ()   # expected crops by age (0 = planted this round)
    rebels: float = 0
    gold: int = 100
    pop: float = 1000
    prev_score: int = 0
    fish_gold: float = 0  # gold a round from fishing while it owns a boat (code-planner-fish only)

    @property
    def crop_count(self) -> float:
        return sum(self.crops)

    @property
    def free(self) -> float:
        used = self.factories + self.schools + self.hospitals + self.housing + self.forts
        return ISLAND_SQUARES - used - self.crop_count - self.rebels


def _round_half_up(x: float) -> int:
    return int(x + 0.5)


def score_and_next(s: Sim) -> tuple[int, Sim]:
    """Score the round that ends with holdings ``s``, and the state the next round starts in."""
    prod = min(30, (s.schools + s.hospitals) * s.factories + s.hospitals)
    gdp_gold = 4 * s.factories + s.fishing_boats + prod + (s.fish_gold if s.fishing_boats else 0)
    crops = s.crop_count
    fert = 50 + 3 * crops + 3 * s.hospitals + s.housing - 3 * s.schools
    mort = min(40, max(2, 21 - 3 * s.hospitals) + s.factories)
    pop = min(MAX_POPULATION, s.pop + s.pop * fert / 1000 - s.pop * mort / 1000)
    hundreds = max(1, int(pop) // 100)
    score = min(100, min(30, _round_half_up(s.housing * 500 / hundreds / 3))
                + min(30, _round_half_up(gdp_gold * 100 / hundreds / 12))
                + min(30, _round_half_up((s.fishing_boats + crops) * 500 / hundreds / 3))
                + s.schools + s.hospitals)
    aged = tuple(n * CROP_SURVIVAL[min(age, len(CROP_SURVIVAL) - 1)] for age, n in enumerate(s.crops))
    rebels = s.rebels
    if score > 70 or score > s.prev_score + 10:
        rebels = max(0, rebels - 1)
    elif score < 30 or score < s.prev_score - 10:
        rebels += 1
        if s.free < 1 and aged:  # no free square: it lands on (destroys) a crop
            aged = (max(0, aged[0] - 1),) + aged[1:]
    nxt = replace(s, crops=(0.0,) + aged, rebels=rebels, gold=s.gold + gdp_gold + FLAT_INCOME,
                  pop=pop, prev_score=score)
    return score, nxt


def buy(s: Sim, items) -> Sim | None:
    """``s`` with ``items`` bought this round, or None if unaffordable or no room."""
    cost = sum(COSTS[i] for i in items)
    if cost > s.gold:
        return None
    counts = {i: items.count(i) for i in set(items)}
    builds = sum(n for i, n in counts.items() if i != "fishing_boat")
    # Expected crops and rebels can leave fewer than no free squares: buying nothing still works.
    if builds and builds > s.free + 1e-9:
        return None
    boats = counts.get("fishing_boat", 0)
    if boats and (boats > 1 or s.fishing_boats >= 1):
        return None
    crops = list(s.crops) or [0.0]
    crops[0] += counts.get("crops", 0)
    return replace(s, gold=s.gold - cost, factories=s.factories + counts.get("factory", 0),
                   schools=s.schools + counts.get("school", 0), hospitals=s.hospitals + counts.get("hospital", 0),
                   housing=s.housing + counts.get("housing", 0), fishing_boats=s.fishing_boats + boats,
                   crops=tuple(crops))


def greedy_round(s: Sim) -> Sim:
    """The follow-up policy: buy one item at a time while one raises this round's score."""
    for _ in range(MAX_BUYS):
        base, _ = score_and_next(s)
        best, best_gain = None, 0
        for item in ITEMS:
            t = buy(s, [item])
            if t is None:
                continue
            gain = score_and_next(t)[0] - base
            if gain > best_gain or (gain == best_gain and best is not None and gain > 0
                                    and COSTS[item] < COSTS[best[0]]):
                best, best_gain = (item, t), gain
        if best is None:
            break
        s = best[1]
    return s


def rollout(s: Sim, rounds_left: int, depth: int = 1) -> int:
    """Total score of ``rounds_left`` rounds starting at ``s`` (this round's purchases
    already made). Later rounds' purchases: greedy at depth 1, the depth-1 planner at
    depth 2, and so on."""
    total = 0
    for k in range(rounds_left):
        if k:
            if depth <= 1:
                s = greedy_round(s)
            else:
                items, _ = plan_round(s, rounds_left - k, depth=depth - 1)
                s = buy(s, list(items))
        score, s = score_and_next(s)
        total += score
    return total


def candidate_sets(s: Sim, max_buys: int = MAX_BUYS):
    """Every multiset of up to ``max_buys`` items affordable from ``s``."""
    for n in range(max_buys + 1):
        for items in itertools.combinations_with_replacement(ITEMS, n):
            if sum(COSTS[i] for i in items) <= s.gold:
                yield items


def plan_round(s: Sim, rounds_left: int, max_buys: int = MAX_BUYS, depth: int = 1) -> tuple[tuple[str, ...], int]:
    """This round's purchases maximising the simulated total, and that total."""
    best, best_total = (), -1
    for items in candidate_sets(s, max_buys):
        t = buy(s, list(items))
        if t is None:
            continue
        total = rollout(t, rounds_left, depth)
        # Ties: fewer purchases, then cheaper (keeps gold, wastes no build time).
        key = (total, -len(items), -sum(COSTS[i] for i in items))
        if key > (best_total, -len(best), -sum(COSTS[i] for i in best)):
            best, best_total = items, total
    return best, best_total


def sim_from(obs: Observation) -> Sim:
    """The planner's view of its own island right now."""
    st, side = obs.state, obs.side
    on = {}
    for sq in st.islands[side]:
        on[sq.contents] = on.get(sq.contents, 0) + 1
    boats = sum(1 for b in st.boats if b.owner == side and b.kind == "fishing_boat")
    cur = st.cursors.get(side)
    if cur is not None and cur.kind == "fishing_boat":  # out fishing: still ours (step 8b fix)
        boats += 1
    p = obs.me
    # Real crops of unknown age: treat them as one round old (past the riskiest round).
    crops = (0.0, float(on.get("crops", 0)))
    return Sim(factories=on.get("factory", 0), schools=on.get("school", 0), hospitals=on.get("hospital", 0),
               housing=on.get("housing", 0), forts=on.get("fort", 0), fishing_boats=boats, crops=crops,
               rebels=on.get("rebels", 0), gold=p.gold, pop=p.census, prev_score=p.last_score)


class Planner(Agent):
    """Multi-round lookahead: buys this round's set of purchases that maximises its
    simulated total score for the rest of the game (two-level rollout planning)."""

    name = "code-planner"
    #: Rollout depth (see the module doc): 2 found +40 points over depth 1 in simulation.
    DEPTH = 2
    #: Depth 2 costs grow fast with the rounds left (0.6 s a decision for 10 rounds,
    #: minutes for 30), so it is used only when this many rounds or fewer remain.
    DEEP_WITHIN = 12

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.planned_round = None
        self.queue: list[str] = []
        self.last_plan: dict = {}
        #: one entry per round: what it planned and the final total it forecast
        self.notes: list[dict] = []

    def act(self, obs: Observation):
        if obs.timer <= LATE:
            return None
        if self.planned_round != obs.round:
            self.planned_round = obs.round
            rounds_left = obs.rounds_total - obs.round + 1
            depth = self.DEPTH if rounds_left <= self.DEEP_WITHIN else 1
            items, total = plan_round(sim_from(obs), rounds_left, depth=depth)
            # Biggest-ticket items first, so a round end cuts off the cheap ones.
            self.queue = sorted(items, key=lambda i: -COSTS[i])
            self.last_plan = {"round": obs.round, "buy": list(items), "predicted_total": total, "depth": depth,
                              # its forecast of its final score: points so far plus the plan's
                              "forecast_final": obs.me.total_score + total}
            self.notes.append(self.last_plan)
        while self.queue:
            item = self.queue.pop(0)
            if item == "fishing_boat" and not harbour_free(obs):
                continue
            cmd = purchase(obs, item)
            if cmd is not None:
                return cmd
        return None


#: Fishing gold a round, measured by haiku-memory-2 (agent_memory/*/facts.json): about
#: 2.1-2.2 gold per 10 seconds out, 4.9 a round fished in 30 s rounds and 10.5 in 60 s
#: rounds, so roughly 8 seconds of each round go on buying and sailing out.
FISH_GOLD_PER_SECOND = 0.21
FISH_DEAD_SECONDS = 8


def fish_gold_for(seconds: int) -> float:
    """Fishing gold a round fished, for rounds of ``seconds``."""
    return FISH_GOLD_PER_SECOND * max(0, seconds - FISH_DEAD_SECONDS)


class FishingPlanner(Planner):
    """The code-planner, plus fishing: the control for the LLM strategists' one edge.

    Its simulator counts the fishing gold it expects in every round it owns a boat
    (as income and as GDP, as the game does), so it values a boat at what fishing
    earns; and after each round's purchases it takes the boat out and chases fish for
    the rest of the round, as the Haiku strategists do when they fish. Like them it
    rebuys a boat a pirate sinks, when the plan says so. No rebels.
    """

    name = "code-planner-fish"
    FLEE_PT = False  # run from the opponent's PT boat while fishing (code-planner-fish-wary)

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.fish_gold = fish_gold_for(seconds)
        self.fishing_round = None

    def act(self, obs: Observation):
        cur = obs.state.cursors.get(obs.side)
        steering = cur is not None and cur.kind == "fishing_boat"
        if self.planned_round != obs.round:
            if steering:
                return Anchor(obs.side)  # last round's boat: bring the cursor back before planning
            if obs.timer <= LATE:
                return None
            self.planned_round = obs.round
            rounds_left = obs.rounds_total - obs.round + 1
            depth = self.DEPTH if rounds_left <= self.DEEP_WITHIN else 1
            sim = replace(sim_from(obs), fish_gold=self.fish_gold)
            items, total = self.plan(sim, rounds_left, depth, obs)
            self.queue = sorted(items, key=lambda i: -COSTS[i])
            self.last_plan = {"round": obs.round, "buy": list(items), "predicted_total": total, "depth": depth,
                              "forecast_final": obs.me.total_score + total}
            self.notes.append(self.last_plan)
        if obs.timer <= LATE or steering and self.fishing_round == obs.round:
            return None
        while self.queue:
            item = self.queue.pop(0)
            if item == "fishing_boat" and not harbour_free(obs):
                continue
            cmd = purchase(obs, item)
            if cmd is not None:
                return cmd
        if self.fishing_round == obs.round:
            return None
        if not steering and (cmd := self.after_purchases(obs)) is not None:
            return cmd
        if steering:
            self.fishing_round = obs.round
            budget = max(0, (obs.timer - 4) * 60)
            seen = [0]

            def stop(_state, budget=budget, seen=seen):
                seen[0] += 1
                return seen[0] >= budget

            return ChaseFish(obs.side, stop=stop, flee_pt=self.FLEE_PT)
        if any(b.owner == obs.side and b.kind == "fishing_boat" for b in obs.state.boats):
            return TakeBoat(obs.side)
        return None

    def plan(self, sim: Sim, rounds_left: int, depth: int, obs: Observation) -> tuple[tuple[str, ...], int]:
        """This round's purchases and their simulated total (the probes in agents/probes.py
        change this)."""
        return plan_round(sim, rounds_left, depth=depth)

    def after_purchases(self, obs: Observation):
        """A command to run once this round's purchases are done, before fishing; None
        for none (the probes use it for rebels)."""
        return None

    def on_result(self, command):
        if isinstance(command, TakeBoat) and command.status == "failed":
            self.fishing_round = self.planned_round  # don't retry it all round


def plan_round_without(s: Sim, rounds_left: int, item: str, depth: int = 1) -> tuple[tuple[str, ...], int]:
    """plan_round over only the sets that don't buy ``item``."""
    best, best_total = (), -1
    for items in candidate_sets(s):
        if item in items:
            continue
        t = buy(s, list(items))
        if t is None:
            continue
        total = rollout(t, rounds_left, depth)
        key = (total, -len(items), -sum(COSTS[i] for i in items))
        if key > (best_total, -len(best), -sum(COSTS[i] for i in best)):
            best, best_total = items, total
    return best, best_total


class WaryFishingPlanner(FishingPlanner):
    """code-planner-fish that answers a PT raid (PLAN.md section 12, step G): while the
    opponent has a PT boat on the water it buys no fishing boats and runs from the PT boat while fishing.
    Once the PT boat is gone it plays as code-planner-fish again. It stays
    deterministic. code-planner-fish rebuys a sunk boat every round, which is what
    probe-pt-raid's +599 a game exploits."""

    name = "code-planner-fish-wary"
    FLEE_PT = True

    @staticmethod
    def threatened(obs: Observation) -> bool:
        other = "R" if obs.side == "L" else "L"
        cur = obs.state.cursors.get(other)
        return (cur is not None and cur.kind == "pt_boat") or any(
            b.owner == other and b.kind == "pt_boat" for b in obs.state.boats)

    def plan(self, sim: Sim, rounds_left: int, depth: int, obs: Observation) -> tuple[tuple[str, ...], int]:
        if not self.threatened(obs):
            return super().plan(sim, rounds_left, depth, obs)
        return plan_round_without(sim, rounds_left, "fishing_boat", depth=depth)


def ranked_sets(s: Sim, rounds_left: int, depth: int = 1, without: str | None = None) -> list[tuple[tuple[str, ...], int]]:
    """Every affordable set (none with ``without``) and its simulated total, best first,
    in plan_round's order (ties: fewer purchases, then cheaper)."""
    scored = []
    for items in candidate_sets(s):
        if without is not None and without in items:
            continue
        t = buy(s, list(items))
        if t is not None:
            total = rollout(t, rounds_left, depth)
            scored.append(((total, -len(items), -sum(COSTS[i] for i in items)), items, total))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [(items, total) for _, items, total in scored]


class NoisyWaryPlanner(WaryFishingPlanner):
    """code-planner-fish-wary that doesn't always find the best plan (PLAN.md section 12,
    step G): in a NOISE share of rounds it buys one of its TOP next-best sets instead,
    at random. A stand-in for an opponent who plays well but not exactly, and isn't the
    same game twice. Its dice are seeded from the match seed and its side, so a game
    replays."""

    name = "code-planner-fish-noisy"
    NOISE = 0.3
    TOP = 5

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.rng = random.Random(f"{seed}-{side}-noisy")

    def plan(self, sim: Sim, rounds_left: int, depth: int, obs: Observation) -> tuple[tuple[str, ...], int]:
        if self.rng.random() >= self.NOISE:
            return super().plan(sim, rounds_left, depth, obs)
        ranked = ranked_sets(sim, rounds_left, depth, "fishing_boat" if self.threatened(obs) else None)
        return self.rng.choice(ranked[1:self.TOP + 1] or ranked)
