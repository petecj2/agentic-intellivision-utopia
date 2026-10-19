"""Step 7: a series between two agents, every seed played from both seats.

The islands aren't identical (hurricanes start top left, nearer the left player),
so a fair comparison plays each seed twice with the seats swapped. A seed is the
frame Enter is pressed on the title screen, which fixes everything random in the
game (step 0), so the two games of a pair start from the same conditions.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from .agents.external import make_agent
from .config import BridgeConfig
from .game.memory_map import watch_addresses
from .game.state import RAM_RANGES
from .mame.session import mame_session
from .play import MatchResult, run_match, write_artifacts


@dataclass
class SeriesGame:
    seed: int
    left: str
    right: str
    final: dict[str, int]
    run_dir: str
    error: str | None = None

    def score_of(self, agent: str) -> int:
        return self.final["L"] if self.left == agent else self.final["R"]

    def margin_for(self, agent: str) -> int:
        """Agent's score minus the opponent's."""
        mine = self.score_of(agent)
        theirs = self.final["R"] if self.left == agent else self.final["L"]
        return mine - theirs


@dataclass
class SeriesReport:
    a: str
    b: str
    rounds: int
    seconds: int
    mechanism: str
    games: list[SeriesGame] = field(default_factory=list)

    def record(self, agent: str) -> dict[str, int]:
        w = d = l = 0
        for g in self.games:
            if g.error:
                continue
            m = g.margin_for(agent)
            w, d, l = w + (m > 0), d + (m == 0), l + (m < 0)
        return {"wins": w, "draws": d, "losses": l}

    def margins(self, agent: str) -> list[int]:
        return [g.margin_for(agent) for g in self.games if not g.error]

    def seat_record(self) -> dict[str, int]:
        """Across all games, which seat won: tells whether the left seat is favoured."""
        out = {"L": 0, "R": 0, "draw": 0}
        for g in self.games:
            if g.error:
                continue
            out["draw" if g.final["L"] == g.final["R"] else ("L" if g.final["L"] > g.final["R"] else "R")] += 1
        return out

    def summary(self) -> dict:
        ma = self.margins(self.a)
        return {
            "a": self.a, "b": self.b, "rounds": self.rounds, "seconds": self.seconds, "mechanism": self.mechanism,
            "games": len(self.games), "errors": sum(1 for g in self.games if g.error),
            "record": {self.a: self.record(self.a), self.b: self.record(self.b)},
            "mean_score": {x: statistics.mean([g.score_of(x) for g in self.games if not g.error] or [0]) for x in (self.a, self.b)},
            "mean_margin": {self.a: statistics.mean(ma) if ma else 0,
                            "sd": statistics.stdev(ma) if len(ma) > 1 else 0},
            "seats": self.seat_record(),
        }

    def to_dict(self) -> dict:
        return {"summary": self.summary(), "games": [g.__dict__ for g in self.games]}

    def text(self) -> str:
        s = self.summary()
        ra, rb = s["record"][self.a], s["record"][self.b]
        n = len(self.margins(self.a))
        se = s["mean_margin"]["sd"] / n ** 0.5 if n > 1 else 0
        lines = [
            f"{self.a} vs {self.b}: {s['games']} games ({s['games'] // 2} seeds x both seats), "
            f"{self.rounds} x {self.seconds}s, {self.mechanism}",
            f"  {self.a:<18} {ra['wins']}W {ra['draws']}D {ra['losses']}L   mean score {s['mean_score'][self.a]:.1f}",
            f"  {self.b:<18} {rb['wins']}W {rb['draws']}D {rb['losses']}L   mean score {s['mean_score'][self.b]:.1f}",
            f"  margin for {self.a}: {s['mean_margin'][self.a]:+.1f} per game (sd {s['mean_margin']['sd']:.1f}, "
            f"~95% interval {s['mean_margin'][self.a] - 1.96 * se:+.1f} to {s['mean_margin'][self.a] + 1.96 * se:+.1f})",
            f"  seats: left won {s['seats']['L']}, right won {s['seats']['R']}, draws {s['seats']['draw']}",
        ]
        if s["errors"]:
            lines.append(f"  {s['errors']} games ended in an error; see their run directories")
        return "\n".join(lines)


def _slug(spec: str) -> str:
    """A folder-safe name for an agent spec (``cmd:...`` specs hold paths and spaces)."""
    import re

    return re.sub(r"[^A-Za-z0-9_.-]+", "-", spec.split("/")[-1] if spec.startswith("cmd:") else spec)[:40]


def play_one(spec: dict) -> dict:
    """One game of a series, start to finish; top level so a process pool can run it.

    spec: game, left, right, seed, rounds, seconds, realtime, view, run_dir.
    """
    run_dir = Path(spec["run_dir"])
    cfg = (BridgeConfig(port=0, mechanism="realtime", speed=1.0, window=False) if spec["realtime"]
           else BridgeConfig(port=0, mechanism="block", speed=0, window=False))
    agent_l, close_l = make_agent(spec["left"], "L", run_dir)
    agent_r, close_r = make_agent(spec["right"], "R", run_dir)
    try:
        with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
            result = run_match(server, agent_l, agent_r, rounds=spec["rounds"], seconds=spec["seconds"],
                               seed=spec["seed"], view=spec["view"])
    finally:
        close_l()
        close_r()
    write_artifacts(result, run_dir)
    final = result.final or {"L": 0, "R": 0}
    winner = None if final["L"] == final["R"] else (spec["left"] if final["L"] > final["R"] else spec["right"])
    cost = sum(n.get("cost", 0) for notes in result.agent_notes.values() for n in notes if isinstance(n, dict))
    return {"game": spec["game"], "seed": spec["seed"], "left": spec["left"], "right": spec["right"],
            "final": final, "winner": winner, "run_dir": str(run_dir), "error": result.error,
            "llm_cost": round(cost, 5)}


def run_best_of_parallel(a: str, b: str, *, games: int, rounds: int, seconds: int, first_seed: int,
                         seed_spacing: int, series_dir: Path, realtime: bool, view: str = "player",
                         on_game=None) -> dict:
    """All ``games`` played at once (one process each); the majority wins. ``a`` takes the
    left island in game 1 and the islands alternate. Since every game is played, the
    result also says after which game the series was decided, in game order."""
    from concurrent.futures import ProcessPoolExecutor, as_completed

    specs = []
    for g in range(games):
        left, right = (a, b) if g % 2 == 0 else (b, a)
        specs.append({"game": g + 1, "left": left, "right": right, "seed": first_seed + seed_spacing * g,
                      "rounds": rounds, "seconds": seconds, "realtime": realtime, "view": view,
                      "run_dir": str(series_dir / f"game{g + 1}-{_slug(left)}-vs-{_slug(right)}")})
    results = {}
    with ProcessPoolExecutor(max_workers=games) as pool:
        futures = [pool.submit(play_one, s) for s in specs]
        for f in as_completed(futures):
            game = f.result()
            results[game["game"]] = game
            if on_game:
                on_game(game)
    played, wins, need, decided = [], {a: 0, b: 0}, games // 2 + 1, None
    for g in sorted(results):
        game = results[g]
        if game["winner"]:
            wins[game["winner"]] += 1
        game["series"] = dict(wins)
        if decided is None and max(wins.values()) >= need:
            decided = g
        played.append(game)
    champion = max(wins, key=wins.get) if max(wins.values()) >= need else None
    summary = {"format": f"best of {games}", "a": a, "b": b, "rounds": rounds, "seconds": seconds, "view": view,
               "mechanism": "realtime" if realtime else "lockstep", "parallel": True,
               "wins": wins, "champion": champion, "decided_after_game": decided,
               "llm_cost": round(sum(g["llm_cost"] for g in played), 5), "games": played}
    (series_dir / "bestof.json").write_text(json.dumps(summary, indent=1) + "\n")
    return summary


def run_best_of(a: str, b: str, *, games: int, rounds: int, seconds: int, first_seed: int,
                seed_spacing: int, series_dir: Path, on_game=None, view: str = "player") -> dict:
    """First to a majority of ``games`` wins. ``a`` takes the left island in game 1 and
    the islands alternate every game. Lockstep, headless, unthrottled."""
    need = games // 2 + 1
    wins = {a: 0, b: 0}
    played = []
    for g in range(games):
        if max(wins.values()) >= need:
            break
        left, right = (a, b) if g % 2 == 0 else (b, a)
        seed = first_seed + seed_spacing * g
        run_dir = series_dir / f"game{g + 1}-{_slug(left)}-vs-{_slug(right)}"
        cfg = BridgeConfig(port=0, mechanism="block", speed=0, window=False)
        agent_l, close_l = make_agent(left, "L", run_dir)
        agent_r, close_r = make_agent(right, "R", run_dir)
        try:
            with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
                result = run_match(server, agent_l, agent_r, rounds=rounds, seconds=seconds, seed=seed, view=view)
        finally:
            close_l()
            close_r()
        write_artifacts(result, run_dir)
        final = result.final or {"L": 0, "R": 0}
        winner = None if final["L"] == final["R"] else (left if final["L"] > final["R"] else right)
        if winner:
            wins[winner] += 1
        game = {"game": g + 1, "seed": seed, "left": left, "right": right, "final": final,
                "winner": winner, "series": dict(wins), "run_dir": str(run_dir), "error": result.error}
        played.append(game)
        if on_game:
            on_game(game)
    champion = max(wins, key=wins.get) if max(wins.values()) >= need else None
    summary = {"format": f"best of {games}", "a": a, "b": b, "rounds": rounds, "seconds": seconds, "view": view,
               "wins": wins, "champion": champion, "games": played}
    (series_dir / "bestof.json").write_text(json.dumps(summary, indent=1) + "\n")
    return summary


def run_series(a: str, b: str, seeds: list[int], *, rounds: int, seconds: int, realtime: bool,
               series_dir: Path, on_game=None, view: str = "player", workers: int = 1) -> SeriesReport:
    mechanism = "realtime" if realtime else "lockstep"
    report = SeriesReport(a, b, rounds, seconds, mechanism)
    if workers > 1:
        return _run_series_parallel(report, seeds, series_dir, on_game, view, workers, realtime)
    for seed in seeds:
        for left, right in ((a, b), (b, a)):
            run_dir = series_dir / f"seed{seed}-{_slug(left)}-vs-{_slug(right)}"
            cfg = (BridgeConfig(port=0, mechanism="realtime", speed=1.0, window=False) if realtime
                   else BridgeConfig(port=0, mechanism="block", speed=0, window=False))
            agent_l, close_l = make_agent(left, "L", run_dir)
            agent_r, close_r = make_agent(right, "R", run_dir)
            try:
                with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
                    result: MatchResult = run_match(server, agent_l, agent_r,
                                                    rounds=rounds, seconds=seconds, seed=seed, view=view)
            finally:
                close_l()
                close_r()
            write_artifacts(result, run_dir)
            game = SeriesGame(seed, left, right, result.final or {"L": 0, "R": 0}, str(run_dir), result.error)
            report.games.append(game)
            if on_game:
                on_game(game)
    (series_dir / "series.json").write_text(json.dumps(report.to_dict(), indent=1) + "\n")
    (series_dir / "report.txt").write_text(report.text() + "\n")
    return report


def _run_series_parallel(report: SeriesReport, seeds: list[int], series_dir: Path, on_game, view: str,
                         workers: int, realtime: bool) -> SeriesReport:
    """run_series with up to ``workers`` games at once, one process each. Only for agents
    that keep no memory between games: games sharing a memory folder must run in order."""
    from concurrent.futures import ProcessPoolExecutor, as_completed

    a, b = report.a, report.b
    specs = [{"game": i, "left": left, "right": right, "seed": seed, "rounds": report.rounds,
              "seconds": report.seconds, "realtime": realtime, "view": view,
              "run_dir": str(series_dir / f"seed{seed}-{_slug(left)}-vs-{_slug(right)}")}
             for i, (seed, (left, right)) in enumerate((seed, pair) for seed in seeds for pair in ((a, b), (b, a)))]
    done = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for f in as_completed([pool.submit(play_one, spec) for spec in specs]):
            g = f.result()
            done[g["game"]] = game = SeriesGame(g["seed"], g["left"], g["right"], g["final"], g["run_dir"], g["error"])
            if on_game:
                on_game(game)
    report.games = [done[i] for i in sorted(done)]
    (series_dir / "series.json").write_text(json.dumps(report.to_dict(), indent=1) + "\n")
    (series_dir / "report.txt").write_text(report.text() + "\n")
    return report
