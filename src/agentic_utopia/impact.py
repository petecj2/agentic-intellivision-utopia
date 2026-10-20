"""Decision-impact memory: what a decision, or a run of decisions, led to (PLAN.md section 11).

Every earlier memory stored what was done and how that round or game ended. This links
a decision in round k to what came after it, measured from every logged game
(runs/**/result.json), every player's included:

- **Island-rounds.** For each island and round: the situation at the round's start
  (gold, census, buildings, the opponent's buildings, the score so far), what was
  bought during the round (from the command log, by frame), whether it fished, the
  fishing gold it earned (gold arithmetic), and the round's score against the
  opponent's.
- **What happened next** (measured): the score gap (mine minus the opponent's round
  scores) in the next round, over the next 5 rounds, and to the end of the game.
- **Simulated impact** (the step 5 economy model, exact on 353 of 360 rounds): from the
  same starting state, the round played twice, with and without one purchase (one it
  made, or one more it could afford), and in both the depth-1 planner making every
  later choice, with fishing earning what it did. The difference in round scores,
  next round, over 5 rounds and to the end, is what that one purchase was worth if the
  rest of the game is played well. (Keeping the later purchases as logged instead
  biased it both ways: an extra purchase crowded out a later one, and a removed one
  left gold that nothing spent.) The simulator doesn't see pirates, rebels sent or the
  opponent's play; those are in the measured outcomes.
- **Runs of decisions.** Over windows of 10 rounds (30-round games) or 5 (10-round
  games): how many schools, houses, factories and boats it bought and how often it
  fished, and the gap over the window, the window after, and to the end.

Measured in step 11 (horizon check): one decision's effect shows up within about 5
rounds in a 10-round game and within about 3 in a 30-round one, where later play
catches up; the next round alone points the wrong way about a quarter of the time in
short games. So both horizons are kept, and runs of decisions carry the long games.

Situations are tagged the way the decision_impact memory type in Agent Engine is
(agentengine-memory/project-config.yaml): game_length, phase, census_band,
schools_gap (against the opponent), kind, choice, source.
"""

from __future__ import annotations

import glob
import json
from dataclasses import dataclass, field, replace
from pathlib import Path

from .agents import planner as P
from .config import PROJECT_ROOT
from .game import economy as eco
from .game.rules import COSTS

ITEMS = ("housing", "school", "factory", "crops", "fishing_boat", "hospital")
HORIZONS = (1, 5)  # plus "to the end of the game"


# -- reading the logs --------------------------------------------------------------------

def source_of(agent: str) -> str:
    if agent.startswith(("haiku", "cmd:")) or "@ollama:" in agent:
        return "llm" if "haiku" in agent else "other"
    if "planner" in agent:
        return "planner"
    return "other"


def phase_of(rnd: int, total: int) -> str:
    return "early" if rnd <= total / 3 else "middle" if rnd <= 2 * total / 3 else "late"


def census_band(census: float) -> str:
    return "under_1200" if census < 1200 else "1200_1600" if census <= 1600 else "over_1600"


def schools_gap(mine: int, theirs: int) -> str:
    return "behind" if mine < theirs else "level" if mine == theirs else "ahead"


@dataclass
class IslandRound:
    game: str
    side: str
    agent: str
    rnd: int
    total_rounds: int
    seconds: int
    start: dict             # gold, census, score (previous round), holdings
    opp_start: dict
    bought: list[str]
    fished: bool
    fishing_gold: int
    score: int
    opp_score: int
    tags: dict = field(default_factory=dict)
    outcome: dict = field(default_factory=dict)
    simulated: dict = field(default_factory=dict)


EMPTY = {"factory": 0, "school": 0, "hospital": 0, "housing": 0, "crops": 0, "fort": 0, "fishing_boat": 0,
         "pt_boat": 0, "rebels": 0}


def _holdings(h: dict) -> eco.Holdings:
    return eco.Holdings(factories=h["factory"], schools=h["school"], hospitals=h["hospital"], housing=h["housing"],
                        crops=h["crops"], fishing_boats=min(1, h["fishing_boat"]), forts=h["fort"],
                        rebels=h["rebels"])


def _purchase(what: str) -> str | None:
    if what.startswith("build "):
        return what.split(" ")[1]
    if what.startswith("launch "):
        return what.split(" ")[1]
    if what == "buy rebels":
        return "rebels"
    return None


def load_games(pattern: str = "runs/**/result.json") -> list[dict]:
    """Every usable logged game, once: complete, with buildings each round and a command log.
    Lockstep games between code agents replay identically, so repeats are dropped."""
    games, seen = [], set()
    for f in sorted(glob.glob(str(PROJECT_ROOT / pattern), recursive=True)):
        try:
            r = json.load(open(f))
        except (OSError, json.JSONDecodeError):
            continue
        pr = r.get("per_round") or []
        if (r.get("error") or r.get("rounds") not in (10, 30) or len(pr) != r["rounds"]
                or not r.get("command_log") or not r.get("round_frames")
                or any("holdings" not in p["L"] for p in pr)):
            continue
        key = (r["agents"]["L"], r["agents"]["R"], r["seed"], r["rounds"], r["seconds"],
               tuple(r.get("final", {}).get(s) for s in "LR"))
        if key in seen:
            continue
        seen.add(key)
        r["_file"] = f
        games.append(r)
    return games


def island_rounds(r: dict) -> list[IslandRound]:
    """One record per island and round, with situation, decision and round result."""
    total, pr, frames = r["rounds"], r["per_round"], r["round_frames"]
    starts = [f[1] for f in frames]
    out = []
    for side in "LR":
        other = "R" if side == "L" else "L"
        for k in range(1, total + 1):
            lo = starts[k - 1] if k - 1 < len(starts) else None
            hi = starts[k] if k < len(starts) else float("inf")
            if lo is None:
                break
            cmds = [c for c in r["command_log"] if c["side"] == side and lo <= c["frame"] < hi]
            bought = [p for c in cmds if c["status"] == "succeeded" and (p := _purchase(c["what"]))]
            fished = sum(c.get("frames") or 0 for c in cmds if c["what"] == "chase fish") >= 300
            prev = pr[k - 2] if k > 1 else None
            start = ({"gold": prev[side]["gold"], "census": prev[side]["census"], "score": prev[side]["score"],
                      "total": prev[side]["total"], "holdings": prev[side]["holdings"]} if prev else
                     {"gold": 100, "census": 1000, "score": 0, "total": 0, "holdings": dict(EMPTY)})
            opp = ({"total": prev[other]["total"], "holdings": prev[other]["holdings"]} if prev else
                   {"total": 0, "holdings": dict(EMPTY)})
            end = pr[k - 1][side]
            spent = sum(COSTS.get(b, 0) for b in bought)
            fish_gold = end["gold"] - (start["gold"] - spent) - eco.income(_holdings(end["holdings"]))
            ir = IslandRound(game=r["_file"], side=side, agent=r["agents"][side], rnd=k, total_rounds=total,
                             seconds=r["seconds"], start=start, opp_start=opp, bought=bought, fished=fished,
                             fishing_gold=max(0, fish_gold), score=end["score"], opp_score=pr[k - 1][other]["score"])
            ir.tags = {"game_length": total, "phase": phase_of(k, total), "census_band": census_band(start["census"]),
                       "schools_gap": schools_gap(start["holdings"]["school"], opp["holdings"]["school"]),
                       "source": source_of(ir.agent)}
            out.append(ir)
    return out


def measured_outcomes(rounds: list[IslandRound]) -> None:
    """The score gap that followed each round's decision: next round, 5 rounds, to the end."""
    by_island: dict[tuple, list[IslandRound]] = {}
    for ir in rounds:
        by_island.setdefault((ir.game, ir.side), []).append(ir)
    for rs in by_island.values():
        rs.sort(key=lambda x: x.rnd)
        gaps = [x.score - x.opp_score for x in rs]
        for i, ir in enumerate(rs):
            ir.outcome = {"next": gaps[i], **{f"h{h}": sum(gaps[i:i + h]) for h in HORIZONS if h > 1},
                          "end": sum(gaps[i:]), "rounds_left": len(gaps) - i}


# -- simulated impact ------------------------------------------------------------------

def _sim(start: dict) -> P.Sim:
    h = start["holdings"]
    return P.Sim(factories=h["factory"], schools=h["school"], hospitals=h["hospital"], housing=h["housing"],
                 forts=h["fort"], fishing_boats=min(1, h["fishing_boat"]), crops=(0.0, float(h["crops"])),
                 rebels=h["rebels"], gold=start["gold"], pop=start["census"], prev_score=start["score"])


def _buy_what_fits(s: P.Sim, items: list[str]) -> P.Sim:
    """Buy ``items`` in order, skipping any that no longer fit (gold, squares, one boat)."""
    for item in items:
        if item not in ITEMS:
            continue
        t = P.buy(s, [item])
        if t is not None:
            s = t
    return s


def replay(start: dict, plan: list[list[str]], fishing: list[int]) -> list[int]:
    """Round scores from ``start``, buying ``plan[i]`` in the i-th round, with fishing gold."""
    s, scores = _sim(start), []
    for items, fish in zip(plan, fishing):
        s = _buy_what_fits(s, items)
        score, s = P.score_and_next(replace(s, fish_gold=fish if s.fishing_boats else 0))
        scores.append(score)
    return scores


def play_on(start: dict, first: list[str], fishing: list[int]) -> list[int] | None:
    """Round scores from ``start``: ``first`` bought this round, then the depth-1 planner
    choosing every later round; fishing earns what it did. None if ``first`` doesn't fit."""
    s = _sim(start)
    s = P.buy(s, [i for i in first if i in ITEMS])
    if s is None:
        return None
    scores, n = [], len(fishing)
    for k, fish in enumerate(fishing):
        if k:
            s = P.buy(s, list(P.plan_round(s, n - k, depth=1)[0]))
        score, s = P.score_and_next(replace(s, fish_gold=fish if s.fishing_boats else 0))
        scores.append(score)
    return scores


def simulate_alternatives(rs: list[IslandRound]) -> list[dict]:
    """For each round of one island: what each purchase made, or one more it could
    afford, was worth by the next round, 5 rounds and the end, with good later play."""
    rs = sorted(rs, key=lambda x: x.rnd)
    out = []
    for i, ir in enumerate(rs):
        fishing = [x.fishing_gold for x in rs[i:]]
        bought = [b for b in ir.bought if b in ITEMS]
        actual = play_on(ir.start, bought, fishing)
        alts = {}
        for item in ITEMS:
            if actual is None:
                break
            if item in bought:  # the round without it
                without = list(bought)
                without.remove(item)
                other, key = play_on(ir.start, without, fishing), f"bought_{item}"
                d = None if other is None else [a - b for a, b in zip(actual, other)]
            else:  # the round with one more
                other, key = play_on(ir.start, bought + [item], fishing), f"add_{item}"
                d = None if other is None else [b - a for a, b in zip(actual, other)]
            if d is not None:
                alts[key] = {"next": d[0], **{f"h{h}": sum(d[:h]) for h in HORIZONS if h > 1}, "end": sum(d)}
        out.append(alts)
    return out


def _simulate_island(rs: list[IslandRound]) -> list[dict]:
    return simulate_alternatives(rs)


# -- runs of decisions -----------------------------------------------------------------------

def window_records(rounds: list[IslandRound]) -> list[dict]:
    """Runs of decisions: what an island bought over a window, and what followed."""
    by_island: dict[tuple, list[IslandRound]] = {}
    for ir in rounds:
        by_island.setdefault((ir.game, ir.side), []).append(ir)
    out = []
    for rs in by_island.values():
        rs.sort(key=lambda x: x.rnd)
        total = rs[0].total_rounds
        w = 10 if total == 30 else 5
        gaps = [x.score - x.opp_score for x in rs]
        for s in range(0, total - w + 1, w // 2):
            win = rs[s:s + w]
            first = win[0]
            bought = [b for x in win for b in x.bought]
            out.append({
                "game": first.game, "side": first.side, "agent": first.agent, "start_round": first.rnd,
                "window": w, "tags": {**first.tags, "kind": "pattern"},
                "counts": {"school": bought.count("school"), "housing": bought.count("housing"),
                           "factory": bought.count("factory"), "fishing_boat": bought.count("fishing_boat"),
                           "hospital": bought.count("hospital"), "rounds_fished": sum(x.fished for x in win)},
                "opp_schools_gap_end": win[-1].start["holdings"]["school"] - win[-1].opp_start["holdings"]["school"],
                "census_change": (rs[s + w].start["census"] if s + w < len(rs) else win[-1].start["census"])
                - first.start["census"],
                "outcome": {"window": sum(gaps[s:s + w]), "after": sum(gaps[s + w:s + 2 * w]), "end": sum(gaps[s:])},
            })
    return out


# -- everything -----------------------------------------------------------------------------

def extract(pattern: str = "runs/**/result.json", workers: int = 16) -> tuple[list[IslandRound], list[dict], int]:
    from concurrent.futures import ProcessPoolExecutor

    games = load_games(pattern)
    islands: list[list[IslandRound]] = []
    for g in games:
        rs = island_rounds(g)
        islands += [sorted([x for x in rs if x.side == side], key=lambda x: x.rnd) for side in "LR"]
    with ProcessPoolExecutor(workers) as pool:
        for rs, sims in zip(islands, pool.map(_simulate_island, islands, chunksize=4)):
            for ir, sim in zip(rs, sims):
                ir.simulated = sim
    rounds = [ir for rs in islands for ir in rs]
    measured_outcomes(rounds)
    return rounds, window_records(rounds), len(games)


def save(rounds: list[IslandRound], windows: list[dict], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "decisions.jsonl").open("w") as f:
        for ir in rounds:
            f.write(json.dumps({"game": ir.game, "side": ir.side, "agent": ir.agent, "round": ir.rnd,
                                "tags": ir.tags, "start": ir.start, "bought": ir.bought, "fished": ir.fished,
                                "fishing_gold": ir.fishing_gold, "score": ir.score, "opp_score": ir.opp_score,
                                "outcome": ir.outcome, "simulated": ir.simulated}) + "\n")
    with (folder / "patterns.jsonl").open("w") as f:
        f.writelines(json.dumps(w) + "\n" for w in windows)
