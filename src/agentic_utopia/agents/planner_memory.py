"""code-planner-fish-memory: the model-free memory arm (PLAN.md section 11).

The fishing planner plans with two numbers it can't know in advance: how much gold a
round of fishing earns, and how often a pirate sinks the boat. code-planner-fish uses
constants measured once from haiku-memory-2's games. This agent measures them from
**its own games** instead, keeps them in agent_memory/code-planner-fish-memory/, and
plans each new game with what it has learned. There is no model anywhere: if this arm
improves with games while code-planner-fish doesn't, memory helps without an LLM.

What it records, for each round it fished (all from the game itself):
- fishing gold: gold at the next round's start, minus the gold it started with, plus
  what it spent, minus the income its holdings pay (the same arithmetic as
  haiku-memory's measured facts);
- seconds out fishing, and whether the boat was lost.

What it plans with: gold per second out, and seconds out per round, each the measured
total blended with the constants as a prior worth a few rounds of evidence, less the
expected cost of replacing a sunk boat (25 gold times the measured loss rate).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..config import PROJECT_ROOT
from ..game import economy as eco
from ..game.rules import COSTS
from .base import Observation
from .planner import FISH_DEAD_SECONDS, FISH_GOLD_PER_SECOND, FishingPlanner

MEMORY_DIR = Path(os.environ.get("UTOPIA_PLANNER_MEMORY_DIR",
                                 PROJECT_ROOT / "agent_memory" / "code-planner-fish-memory"))
#: The constants count as this many rounds of evidence until its own outweigh them.
PRIOR_ROUNDS = 5
#: Prior boat-loss rate a round fished (haiku-memory-2: 8 boats in 155 short rounds).
PRIOR_LOSS = 0.05


def learned_fishing(rounds: list[dict], seconds: int) -> dict:
    """Gold per second out, seconds out a round, loss rate, and the net fishing gold a
    round to plan with, for rounds of ``seconds``, from the recorded rounds."""
    fished = [r for r in rounds if r.get("seconds_out", 0) >= 5 and r.get("fishing_gold") is not None]
    same = [r for r in fished if r.get("round_seconds") == seconds]
    prior_out = max(0, seconds - FISH_DEAD_SECONDS)
    rate = ((FISH_GOLD_PER_SECOND * prior_out * PRIOR_ROUNDS + sum(r["fishing_gold"] for r in fished))
            / (prior_out * PRIOR_ROUNDS + sum(r["seconds_out"] for r in fished)))
    out = (prior_out * PRIOR_ROUNDS + sum(r["seconds_out"] for r in same)) / (PRIOR_ROUNDS + len(same))
    loss = (PRIOR_LOSS * PRIOR_ROUNDS + sum(bool(r.get("boat_lost")) for r in fished)) / (PRIOR_ROUNDS + len(fished))
    return {"gold_per_second": round(rate, 4), "seconds_out": round(out, 1), "loss_rate": round(loss, 3),
            "fish_gold": round(max(0.0, rate * out - loss * COSTS["fishing_boat"]), 2), "rounds_seen": len(fished)}


class FishingPlannerMemory(FishingPlanner):
    """code-planner-fish that learns its fishing numbers from its own past games."""

    name = "code-planner-fish-memory"

    def __init__(self, memory_dir: Path | None = None) -> None:
        self.memory_dir = Path(memory_dir or MEMORY_DIR)

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        path = self.memory_dir / "rounds.jsonl"
        self.past = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
        self.learned = learned_fishing(self.past, seconds)
        self.fish_gold = self.learned["fish_gold"]
        self.log: dict[int, dict] = {}

    def act(self, obs: Observation):
        if obs.round not in self.log:
            self._close(obs)
            self.log[obs.round] = {"round": obs.round, "gold_start": obs.me.gold, "spent": 0, "frames_out": 0,
                                   "boat_lost": False}
        return super().act(obs)

    def _close(self, obs: Observation) -> None:
        prev = self.log.get(obs.round - 1)
        if prev is None or "fishing_gold" in prev:
            return
        income = eco.income(eco.Holdings.from_state(obs.state, obs.side))
        prev["fishing_gold"] = obs.me.gold - prev["gold_start"] + prev["spent"] - income

    def on_result(self, command):
        super().on_result(command)
        rec = self.log.get(self.planned_round)
        if rec is None:
            return
        what = command.describe()
        if what.startswith(("build ", "launch ")) and command.status == "succeeded":
            rec["spent"] += COSTS.get(what.split(" ")[1], 0)
        if what == "chase fish":
            rec["frames_out"] += command.frames or 0
            rec["boat_lost"] |= command.status == "failed"

    def finish(self, final: dict) -> None:
        """Record every fished round (the last round's gold is never seen) and the game."""
        rows = [{"round": r["round"], "round_seconds": self.seconds, "seconds_out": round(r["frames_out"] / 60, 1),
                 "fishing_gold": r.get("fishing_gold"), "boat_lost": r["boat_lost"]}
                for r in self.log.values() if r["frames_out"] > 0]
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        with (self.memory_dir / "rounds.jsonl").open("a") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)
        me = final.get(self.side, 0)
        them = final.get("R" if self.side == "L" else "L", 0)
        games = self.memory_dir / "games.jsonl"
        n = len(games.read_text().splitlines()) if games.exists() else 0
        with games.open("a") as f:
            f.write(json.dumps({"game": n + 1, "seat": "left" if self.side == "L" else "right", "seed": self.seed,
                                "rounds": self.rounds, "seconds": self.seconds, "you": me, "opponent": them,
                                "margin": me - them, "planned_with": self.learned}) + "\n")
        self.notes.append({"memory": True, "planned_with": self.learned, "rounds_recorded": len(rows)})
