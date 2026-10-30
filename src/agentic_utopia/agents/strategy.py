"""Step S (PLAN.md section 12): agents that choose a strategy and learn which ones work.

A **strategy** is what the executor does for a stretch of the game: how it builds its
economy (code-planner-fish's plan, or that plan with one lever changed), whether it
raids the opponent's fishing boat with a PT boat, and whether it sends rebels with gold
beyond a reserve. Step P found the levers; the executor is code-planner-fish carrying
them out.

The game has three **decision points**, rounds 1, 11 and 21. At each, the agent picks
one **arm** from that point's menu (``ARMS``), and it holds until the next point. After
the game, code works out what each choice was worth: the margin over the rest of the
game from that point on (its total gain minus the opponent's), and adds it to the
**strategy ledger**. Every later game chooses with the ledger in hand, so the agent
explores arms early and settles on the ones that pay. That is the learning curve step
C measures.

What memory keeps (``agent_memory/<spec>/``), all of it written by code:

| File | Memory | What it holds |
|---|---|---|
| ``ledger.jsonl`` | strategy ledger | each game's choices, the situation each was made in, and what each was worth |
| ``rounds.jsonl`` | calibration | every round it fished: gold earned, seconds out, boat lost (code-planner-fish-memory's); it plans with the measured fishing gold |
| ``ledger.jsonl`` (``forecast``) | calibration | its own forecast at each decision point against the final total |
| ``ledger.jsonl`` (``opponent``) | opponents in general | what the opponent did, as seen on the screen: rounds it fished, gold left idle, rebels landed |

Two choosers, the same memory:

- **strategy-memory** chooses by Thompson sampling: every arm's value is a normal
  posterior from its ledger entries, with the look-ahead's simulated difference as a
  prior worth one game; it samples each and takes the best. No model anywhere.
- **claude-strategy-memory** asks Claude (Haiku 5.5 by default, another with
  ``@claude:<model>``) at each decision point, showing it the menu, the ledger, the
  calibration, the opponent so far and the look-ahead. Three calls a game. If a call
  fails it falls back to the Thompson choice.

``UTOPIA_MEMORY_FROZEN=1`` evaluates a checkpoint: memory is read, never written, and
the code chooser takes the arm with the best posterior mean instead of sampling.
"""

from __future__ import annotations

import json
import math
import os
import random
import statistics
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from ..game.rules import COSTS
from ..motor.commands import BuyRebels
from .base import Observation
from .baselines import LATE
from .haiku import MODEL, call_cost
from .planner import buy, plan_round, rollout
from .planner_memory import FishingPlannerMemory
from .specs import memory_folder
from .probes import PTRaid, _rollout, plan_round_discounted, plan_round_with, schools_target

DECISIONS = (1, 11, 21)


@dataclass(frozen=True)
class Strategy:
    economy: str = "planner"   # planner | house | schools | discount
    pt_raid: bool = False
    rebels_per_round: int = 0
    rebels_reserve: int = 60


#: Each decision point's menu: arm name -> (strategy, what it does).
ARMS: dict[int, dict[str, tuple[Strategy, str]]] = {
    1: {
        "planner": (Strategy(), "code-planner-fish's own plan: factories, crops and a boat first"),
        "house-first": (Strategy(economy="house"), "a house in round 1 and a second by round 4, the plan otherwise"),
        "schools": (Strategy(economy="schools"), "at least 3 schools by round 10 (and 9 by 20 if kept), to hold the population down"),
        "discount": (Strategy(economy="discount"), "the plan with later rounds counting less (x0.97 a round): favours points now over income later"),
    },
    11: {
        "planner": (Strategy(), "code-planner-fish's own plan, fishing every round"),
        "schools": (Strategy(economy="schools"), "keep schools on a rising floor, 9 by round 20"),
        "pt-raid": (Strategy(pt_raid=True), "set aside 40 gold for a PT boat, then hunt the opponent's fishing boat instead of fishing"),
        "rebels": (Strategy(rebels_per_round=3), "up to 3 rebels a round onto the opponent with gold beyond a 60 reserve"),
    },
    21: {
        "planner": (Strategy(), "code-planner-fish's own plan, fishing every round"),
        "rebels-3": (Strategy(rebels_per_round=3), "up to 3 rebels a round onto the opponent, keeping 60 gold"),
        "rebels-5": (Strategy(rebels_per_round=5, rebels_reserve=30), "up to 5 rebels a round, keeping 30 gold"),
        "pt-raid": (Strategy(pt_raid=True), "hunt the opponent's fishing boat with a PT boat instead of fishing"),
        "rebels-3+pt-raid": (Strategy(pt_raid=True, rebels_per_round=3), "both: rebels with spare gold, then the PT raid"),
    },
}

#: Default spread of an arm's value (points) at each decision point, until the ledger
#: has enough entries to measure it: whole games swing about 300 at 30 x 60 s.
SIGMA = {1: 300.0, 11: 200.0, 21: 130.0}
#: The look-ahead's prior counts as this many games of evidence.
PRIOR_GAMES = 1.0


def frozen() -> bool:
    return os.environ.get("UTOPIA_MEMORY_FROZEN", "") not in ("", "0")


# -- the executor -----------------------------------------------------------------


class StrategyPlayer(PTRaid):
    """code-planner-fish carrying out a Strategy. The PT raid is PTRaid's; the economy
    levers and rebels are the probes' (agents/probes.py)."""

    name = "strategy-player"

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.strategy = Strategy()
        self.rebels_round, self.rebels_sent = None, 0

    def plan(self, sim, rounds_left, depth, obs):
        st = self.strategy
        if st.pt_raid and self._wants_pt(obs) and sim.gold >= COSTS["pt_boat"]:
            sim = replace(sim, gold=sim.gold - COSTS["pt_boat"])  # the PT boat's gold, set aside
        if st.economy == "house":
            need = (obs.round <= 1 and sim.housing < 1) or (obs.round <= 4 and sim.housing < 2)
            if need and sim.gold >= COSTS["housing"]:
                return plan_round_with(sim, rounds_left, ["housing"], depth)
        elif st.economy == "schools":
            if sim.schools < schools_target(obs.round) and sim.gold >= COSTS["school"]:
                return plan_round_with(sim, rounds_left, ["school"], depth)
        elif st.economy == "discount":
            items, _ = plan_round_discounted(sim, rounds_left, depth, 0.97)
            return items, round(_rollout(_buy(sim, items), rounds_left, depth))
        return plan_round(sim, rounds_left, depth=depth)

    def _wants_pt(self, obs) -> bool:
        return self._prey(obs) and not any(b.owner == obs.side and b.kind == "pt_boat" for b in obs.state.boats)

    def after_purchases(self, obs: Observation):
        st = self.strategy
        if st.rebels_per_round and obs.timer > LATE:
            if self.rebels_round != obs.round:
                self.rebels_round, self.rebels_sent = obs.round, 0
            if self.rebels_sent < st.rebels_per_round and obs.me.gold - COSTS["rebels"] >= st.rebels_reserve:
                self.rebels_sent += 1
                return BuyRebels(obs.side)
        if st.pt_raid:
            return super().after_purchases(obs)
        if any(b.owner == obs.side and b.kind == "pt_boat" for b in obs.state.boats):
            return self._take_fishing_boat(obs)  # TakeBoat's nearest-boat default could pick the PT boat
        return None


def _buy(sim, items):
    return buy(sim, list(items)) or sim


# -- the situation, as anyone can see it on the screen ------------------------------


def _count(obs: Observation, side: str, contents: str) -> int:
    return sum(1 for sq in obs.state.islands[side] if sq.contents == contents)


def situation(obs: Observation) -> dict:
    other = "R" if obs.side == "L" else "L"
    return {"round": obs.round, "seat": "left" if obs.side == "L" else "right",
            "my_total": obs.me.total_score, "opp_total": obs.opponent.total_score,
            "gap": obs.me.total_score - obs.opponent.total_score,
            "my_gold": obs.me.gold, "opp_gold": obs.opponent.gold, "my_census": obs.me.census,
            "my_schools": _count(obs, obs.side, "school"), "opp_schools": _count(obs, other, "school"),
            "my_houses": _count(obs, obs.side, "housing"), "opp_houses": _count(obs, other, "housing"),
            "rebels_on_me": _count(obs, obs.side, "rebels")}


def look_ahead(obs: Observation, sim, rounds_left: int, depth: int) -> dict[str, int]:
    """For the economy arms at this point: the simulated total of this round's plan under
    the arm, minus code-planner-fish's own (so planner is 0 and the rest are <= 0 by
    construction: the simulator thinks the planner is right). Arms that act on the
    opponent aren't simulated: the simulator has no opponent."""
    _, base = plan_round(sim, rounds_left, depth=depth)
    out = {}
    for arm, (st, _) in ARMS[obs.round].items():
        if st.pt_raid or st.rebels_per_round:
            continue
        if st.economy == "planner":
            out[arm] = 0
        elif st.economy == "house":
            out[arm] = plan_round_with(sim, rounds_left, ["housing"], depth)[1] - base if sim.gold >= COSTS["housing"] else 0
        elif st.economy == "schools":
            out[arm] = plan_round_with(sim, rounds_left, ["school"], depth)[1] - base if sim.gold >= COSTS["school"] else 0
        elif st.economy == "discount":
            items, _ = plan_round_discounted(sim, rounds_left, depth, 0.97)
            out[arm] = rollout(_buy(sim, items), rounds_left, depth) - base
    return {a: round(v) for a, v in out.items()}


# -- the ledger ---------------------------------------------------------------------


def arm_stats(ledger: list[dict], point: int) -> dict[str, dict]:
    """Per arm at a decision point: games, mean value, sd, and by seat."""
    vals: dict[str, list[tuple[float, str]]] = {}
    for g in ledger:
        for d in g.get("decisions", []):
            if d["point"] == point and d.get("value") is not None:
                vals.setdefault(d["arm"], []).append((d["value"], d["situation"]["seat"]))
    out = {}
    for arm in ARMS[point]:
        v = vals.get(arm, [])
        xs = [x for x, _ in v]
        out[arm] = {"games": len(xs), "mean": round(statistics.mean(xs), 1) if xs else None,
                    "sd": round(statistics.stdev(xs), 1) if len(xs) > 1 else None,
                    "left": _mean([x for x, s in v if s == "left"]), "right": _mean([x for x, s in v if s == "right"])}
    return out


def _mean(xs):
    return round(statistics.mean(xs), 1) if xs else None


def pooled_sigma(ledger: list[dict], point: int) -> float:
    """The spread of values around their arm's mean at this point, once there are enough."""
    by: dict[str, list[float]] = {}
    for g in ledger:
        for d in g.get("decisions", []):
            if d["point"] == point and d.get("value") is not None:
                by.setdefault(d["arm"], []).append(d["value"])
    dev = [x - statistics.mean(v) for v in by.values() if len(v) > 1 for x in v]
    dof = sum(len(v) - 1 for v in by.values() if len(v) > 1)
    return math.sqrt(sum(d * d for d in dev) / dof) if dof >= 5 else SIGMA[point]


def posterior(stats: dict, prior: dict[str, float], sigma: float) -> dict[str, tuple[float, float]]:
    """Each arm's posterior mean and sd: the prior (the look-ahead, else 0) worth
    PRIOR_GAMES games, then the ledger."""
    out = {}
    for arm, s in stats.items():
        n, m = s["games"], s["mean"] or 0.0
        p = prior.get(arm, 0.0)
        out[arm] = ((PRIOR_GAMES * p + n * m) / (PRIOR_GAMES + n), sigma / math.sqrt(PRIOR_GAMES + n))
    return out


def thompson(post: dict[str, tuple[float, float]], rng: random.Random, greedy: bool = False) -> str:
    if greedy:
        return max(post, key=lambda a: post[a][0])
    return max(post, key=lambda a: rng.gauss(*post[a]))


def calibration(ledger: list[dict]) -> dict:
    """Its forecast at each decision point against the final total: the mean error."""
    out = {}
    for point in DECISIONS:
        errs = [d["forecast_error"] for g in ledger for d in g.get("decisions", [])
                if d["point"] == point and d.get("forecast_error") is not None]
        out[point] = {"games": len(errs), "mean_overforecast": _mean(errs)}
    return out


def opponents(ledger: list[dict]) -> dict:
    """What opponents have done, as seen on the screen, averaged over past games."""
    obs = [g["opponent"] for g in ledger if g.get("opponent")]
    if not obs:
        return {"games": 0}
    keys = obs[-1].keys()
    return {"games": len(obs), **{k: _mean([o[k] for o in obs if o.get(k) is not None]) for k in keys}}


# -- the agents ---------------------------------------------------------------------


class StrategyMemory(StrategyPlayer, FishingPlannerMemory):
    """Chooses an arm at rounds 1, 11 and 21 by Thompson sampling over its strategy
    ledger, plays it with code-planner-fish's executor, and records what it was worth."""

    name = "strategy-memory"

    def __init__(self, memory_dir: Path | None = None) -> None:
        # Its own folder by spec (agent_memory/strategy-memory[-copyN]), not the fishing planner's.
        super().__init__(memory_dir or memory_folder(self.name))

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        path = self.memory_dir / "ledger.jsonl"
        self.ledger = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
        self.decisions: list[dict] = []
        self.opp_fished: set[int] = set()
        self.opp_gold: dict[int, int] = {}
        self.opp_pt_seen = False

    def act(self, obs: Observation):
        other = "R" if obs.side == "L" else "L"
        cur = obs.state.cursors.get(other)
        if cur is not None and cur.kind == "fishing_boat":
            self.opp_fished.add(obs.round)
        if cur is not None and cur.kind == "pt_boat" or any(b.owner == other and b.kind == "pt_boat" for b in obs.state.boats):
            self.opp_pt_seen = True
        self.opp_gold.setdefault(obs.round, obs.opponent.gold)
        return super().act(obs)

    def plan(self, sim, rounds_left, depth, obs):
        if obs.round in ARMS and not any(d["point"] == obs.round for d in self.decisions):
            self._decide(obs, sim, rounds_left, depth)
        items, total = super().plan(sim, rounds_left, depth, obs)
        for d in self.decisions:
            if d["point"] == obs.round:
                d["forecast_final"] = obs.me.total_score + total
        return items, total

    def _decide(self, obs, sim, rounds_left, depth) -> None:
        sit = situation(obs)
        ahead = look_ahead(obs, sim, rounds_left, depth)
        stats, self.sigma = self.point_stats(obs)
        post = posterior(stats, ahead, self.sigma)
        rng = random.Random(f"{self.seed}-{obs.side}-{len(self.ledger)}-{obs.round}")
        sampled = thompson(post, rng, greedy=frozen())
        arm, note = self.choose(obs, sit, ahead, stats, post, sampled)
        st = ARMS[obs.round][arm][0]
        if obs.round == 21:  # the late menu is about levers: the economy carries on
            st = replace(st, economy=self.strategy.economy)
        self.strategy = st
        d = {"point": obs.round, "arm": arm, "situation": sit, "look_ahead": ahead, "thompson": sampled,
             "start_total": obs.me.total_score, "start_opp_total": obs.opponent.total_score, **note}
        self.decisions.append(d)
        self.notes.append({"round": obs.round, "strategy": arm, "settings": asdict(st), **note})

    def point_stats(self, obs) -> tuple[dict, float]:
        """Each arm's ledger record at this decision point, and one game's spread."""
        return arm_stats(self.ledger, obs.round), pooled_sigma(self.ledger, obs.round)

    def choose(self, obs, sit, ahead, stats, post, sampled) -> tuple[str, dict]:
        """The code chooser: the Thompson sample."""
        return sampled, {"chooser": "thompson",
                         "posterior": {a: [round(m, 1), round(s, 1)] for a, (m, s) in post.items()}}

    def on_result(self, command):
        super().on_result(command)
        rec = self.log.get(self.planned_round)
        if rec is not None and command.describe() == "buy rebels" and command.status == "succeeded":
            rec["spent"] += COSTS["rebels"]

    def finish(self, final: dict) -> None:
        other = "R" if self.side == "L" else "L"
        me, them = final.get(self.side, 0), final.get(other, 0)
        for d in self.decisions:
            d["value"] = (me - d["start_total"]) - (them - d["start_opp_total"])
            if "forecast_final" in d:
                d["forecast_error"] = d["forecast_final"] - me
        opponent = {"rounds_fished": len(self.opp_fished), "gold_r20": self.opp_gold.get(20),
                    "gold_r30": self.opp_gold.get(30), "pt_boat_seen": int(self.opp_pt_seen)}
        self.notes.append({"memory": not frozen(), "decisions": [{k: d.get(k) for k in ("point", "arm", "value")}
                                                                for d in self.decisions]})
        if frozen():
            return
        super().finish(final)
        with (self.memory_dir / "ledger.jsonl").open("a") as f:
            f.write(json.dumps({"game": len(self.ledger) + 1, "seed": self.seed,
                                "seat": "left" if self.side == "L" else "right", "you": me, "opponent_total": them,
                                "margin": me - them, "decisions": self.decisions, "opponent": opponent}) + "\n")


STRATEGIST_PROMPT = """You are the strategist for one island in Intellivision Utopia, a two-player \
island-economy game, playing 30 rounds of 60 seconds. Each round scores up to 100: housing, food \
and GDP (each up to 30, divided by the population in hundreds) plus 1 a school or hospital. Gold \
buys buildings, boats, rebels (30 gold: they land on the opponent's island and stir unrest there) \
and PT boats (40 gold: they sink the opponent's fishing boats on contact). The higher final total \
wins.

A code executor plays every round for you: code-planner-fish, which simulates the rest of the \
game to choose purchases and fishes after them. It is strong; its simulator thinks its own plan \
is best and has no opponent in it. You choose its strategy at three decision points, rounds 1, 11 \
and 21, from a menu of arms. Your choice holds until the next point.

What you get at each point:
- the menu, with what each arm does;
- the strategy ledger: for each arm at this point, the games it was chosen and its mean value, \
where value = your points gained from this point to the end minus the opponent's (by seat too);
- the look-ahead: for economy arms, how much the simulator says the arm costs against the \
planner's own plan this round (it never favours an arm over the planner, and it has no opponent);
- calibration: how far your forecast has overshot the final total at this point;
- the opponent: what opponents have done in past games, and this one so far;
- your situation now.

How to choose: you play a long series of games and the ledger is your memory of them. Choosing \
planner at every point is code-planner-fish's own play: against an opponent as good, it is worth \
about 0 on average, so the only way to finish ahead is to find arms that are better, and the \
only way to find them is to try them. The ledger learns nothing about an arm you never choose. A single game's value \
swings by the spread shown (one sd), so a mean from 2 or 3 games says little; an arm with few \
games may be better than it looks. Early on, try arms the ledger knows little about; as \
evidence builds, settle on the arms that have paid, and keep checking close calls. Weigh the \
opponent: an arm that acts on the opponent depends on what they do. Answer with the arm's name \
exactly and one or two sentences of reasoning."""


class ClaudeStrategyMemory(StrategyMemory):
    """strategy-memory with Claude choosing the arm at each decision point."""

    name = "claude-strategy-memory"
    MODEL = MODEL
    EFFORT = "medium"
    MAX_TOKENS = 6000
    API_TIMEOUT = 120.0

    def __init__(self, memory_dir: Path | None = None, client=None) -> None:
        super().__init__(memory_dir)
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(timeout=self.API_TIMEOUT)
        return self._client

    def message(self, obs, sit, ahead, stats, post) -> str:
        sigma = self.sigma
        lines = [f"DECISION POINT: round {obs.round} of {obs.rounds_total}. Games in your memory: {len(self.ledger)}.",
                 *(["This game is an evaluation: nothing from it will be remembered, so don't explore; choose "
                    "the arm you believe is best."] if frozen() else []),
                 "", "MENU AND LEDGER (value = your points gained from here to the end minus the opponent's):"]
        for arm, (_, what) in ARMS[obs.round].items():
            s = stats[arm]
            rec = (f"{s['games']} games, mean {s['mean']:+.0f} (left {s['left']}, right {s['right']})"
                   if s["games"] else "never tried")
            sim = f"; look-ahead {ahead[arm]:+d} against the planner" if arm in ahead else ""
            lines.append(f"- {arm}: {what}. Ledger: {rec}{sim}.")
        lines.append(f"Spread of one game's value at this point: about {sigma:.0f} (one sd).")
        cal = calibration(self.ledger)[obs.round]
        if cal["games"]:
            lines.append(f"\nCALIBRATION: at this point your forecast has overshot the final total by "
                         f"{cal['mean_overforecast']:+.0f} on average ({cal['games']} games).")
        opp = opponents(self.ledger)
        if opp["games"]:
            lines.append(f"\nOPPONENTS IN PAST GAMES ({opp['games']}): rounds they fished {opp['rounds_fished']}, "
                         f"gold idle at round 20 {opp['gold_r20']}, at round 30 {opp['gold_r30']}, "
                         f"share of games they used a PT boat {opp['pt_boat_seen']}.")
        lines.append(f"\nTHIS GAME SO FAR: you {sit['my_total']}, opponent {sit['opp_total']} (gap {sit['gap']:+d}); "
                     f"you sit on the {sit['seat']} island. Gold: you {sit['my_gold']}, opponent {sit['opp_gold']}. "
                     f"Your census {sit['my_census']}. Schools: you {sit['my_schools']}, opponent {sit['opp_schools']}. "
                     f"Houses: you {sit['my_houses']}, opponent {sit['opp_houses']}. Rebels on your island: "
                     f"{sit['rebels_on_me']}. Rounds the opponent has fished: {len(self.opp_fished)} of {obs.round - 1}.")
        return "\n".join(lines)

    def choose(self, obs, sit, ahead, stats, post, sampled):
        arms = list(ARMS[obs.round])
        schema = {"type": "object", "properties": {"arm": {"type": "string", "enum": arms},
                                                   "reason": {"type": "string"}},
                  "required": ["arm", "reason"], "additionalProperties": False}
        note = {"chooser": self.MODEL, "thompson_would": sampled}
        content = self.message(obs, sit, ahead, stats, post)
        t0 = time.monotonic()
        try:
            r = self.client.messages.create(
                model=self.MODEL, max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": STRATEGIST_PROMPT}],
                messages=[{"role": "user", "content": content}],
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": schema}})
        except Exception as exc:  # the round goes ahead with the code chooser's arm
            note["fallback"] = f"{type(exc).__name__}: {exc}"[:300]
            return sampled, note
        note["latency"] = round(time.monotonic() - t0, 2)
        if getattr(r.usage, "local_model_s", None):  # a local model: its compute time, queueing left out
            note["model_s"] = round(r.usage.local_model_s, 2)
            note["output_tokens"] = r.usage.local_output_tokens
        note["request_id"] = getattr(r, "_request_id", None)
        note["cost"] = round(call_cost(r.usage, self.MODEL), 6)
        text = next((b.text for b in r.content if getattr(b, "type", "") == "text"), "")
        try:
            answer = json.loads(text)
            arm = answer["arm"] if answer.get("arm") in arms else None
        except (json.JSONDecodeError, KeyError, TypeError):
            arm, answer = None, {}
        if arm is None:
            note["fallback"] = f"unusable answer: {text[:120]!r}"
            return sampled, note
        note["reason"] = str(answer.get("reason", ""))[:400]
        return arm, note
