"""The memory bake-off's two new structures (PLAN.md section 12.1, after the opponent ledger).

Every arm of the bake-off is the same Haiku strategist choosing an arm at rounds 1, 11
and 21 for code-planner-fish's executor; only what it remembers, and how it is shown,
changes:

| Agent | Memory |
|---|---|
| claude-strategy-memory | the strategy ledger, pooled over every opponent |
| claude-strategy-memory-opp | the ledger in Agent Engine, split by the opponent (opponent_memory.py) |
| **claude-strategy-memory-rules** | the pooled ledger plus rules Claude writes after every game, citing it |
| **claude-strategy-memory-recall** | no ledger: the past decisions most like this one, found by similarity search in Agent Engine |

**Rules** is procedural memory on top of the ledger: after each game a reflection call
reads the old rules, the ledger at each point, the opponents met and this game's
decisions with what they were worth, and rewrites the rules (at most 250 words, each
citing the ledger). The rules go into every decision. Like the opponent ledger it is
told who it is playing, so a rule can be about one opponent.

**Recall** is episodic memory, the way Agent Engine is mostly used: each decision is
saved as text (the situation, the opponent and what it visibly did, the arm, what it
was worth), and at a decision point the RECALL_K most similar decisions at that point
are retrieved by vector search on the situation's text, with no aggregate. It reuses
the opponent ledger's records (custom type ``strategy_ledger``, its own ``scope``), with
the whole situation in the text instead of a one-line summary.
"""

from __future__ import annotations

import json
import os
import time

from .haiku import call_cost
from .opponent_memory import TRAITS, ClaudeOpponentMemory, FileLedger, records_of
from .strategy import (ARMS, DECISIONS, STRATEGIST_PROMPT, ClaudeStrategyMemory, arm_stats, frozen, opponents,
                       situation)

RULES_WORDS = 250
RECALL_K = 12


# -- rules ----------------------------------------------------------------------------

REFLECT_PROMPT = STRATEGIST_PROMPT.split("\n\nHow to choose:")[0] + f"""

After each game you rewrite your rules: the advice you will read at every decision point \
of every later game, beside the ledger. Keep what the evidence still supports, change what \
it no longer does, and add what this game taught. Each rule cites the ledger numbers behind \
it (e.g. "[r11 pt-raid: 6 games, mean -50]"); a rule with no evidence is a guess, so say so. \
A rule can be about one opponent by name. Don't swing on one game: one game's value swings \
by a few hundred points. At most {RULES_WORDS} words, as a short list."""


class ClaudeStrategyRules(ClaudeStrategyMemory):
    """claude-strategy-memory plus rules Claude rewrites after every game."""

    name = "claude-strategy-memory-rules"

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        path = self.memory_dir / "rules.md"
        self.rules = path.read_text().strip() if path.exists() else ""

    def message(self, obs, sit, ahead, stats, post) -> str:
        text = super().message(obs, sit, ahead, stats, post)
        return (text + f"\n\nTHE OPPONENT: {self.opponent_name or 'unknown'}."
                + "\n\nYOUR RULES (written by you after earlier games):\n"
                + (self.rules or "(none yet: this is your first game)"))

    def ledger_text(self) -> str:
        lines = []
        for point in DECISIONS:
            lines.append(f"Round {point}:")
            for arm, s in arm_stats(self.ledger, point).items():
                lines.append(f"- {arm}: " + (f"{s['games']} games, mean {s['mean']:+.0f} (left {s['left']}, right {s['right']})"
                                             if s["games"] else "never tried"))
        by: dict[str, list[int]] = {}
        for g in self.ledger:
            by.setdefault(g.get("opponent_name", "unknown"), []).append(g["margin"])
        lines.append("Games by opponent: " + "; ".join(f"{o} {len(m)} games, mean margin {sum(m) / len(m):+.0f}"
                                                      for o, m in sorted(by.items())))
        opp = opponents(self.ledger)
        if opp["games"]:
            lines.append(f"Opponents on average: rounds fished {opp['rounds_fished']}, used a PT boat in "
                         f"{opp['pt_boat_seen']} of games.")
        return "\n".join(lines)

    def finish(self, final: dict) -> None:
        super().finish(final)  # the ledger line (unless frozen)
        if frozen():
            return
        path = self.memory_dir / "ledger.jsonl"
        lines = path.read_text().splitlines()
        game = json.loads(lines[-1])
        game["opponent_name"] = self.opponent_name or "unknown"
        lines[-1] = json.dumps(game)
        path.write_text("\n".join(lines) + "\n")
        self.ledger.append(game)
        self.reflect(game)

    def reflect(self, game: dict) -> None:
        this = "; ".join(f"round {d['point']} {d['arm']}: worth {d['value']:+.0f}" for d in game["decisions"])
        content = (f"YOUR RULES NOW:\n{self.rules or '(none yet)'}\n\nTHE LEDGER AFTER {len(self.ledger)} GAMES:\n"
                   f"{self.ledger_text()}\n\nTHE GAME JUST PLAYED: against {game['opponent_name']}, {game['seat']} seat, "
                   f"margin {game['margin']:+d}. {this}. The opponent fished {game['opponent']['rounds_fished']} "
                   f"rounds{', used a PT boat' if game['opponent']['pt_boat_seen'] else ''}.\n\nWrite your new rules.")
        schema = {"type": "object", "properties": {"rules": {"type": "string"}},
                  "required": ["rules"], "additionalProperties": False}
        note: dict = {"reflection": self.MODEL}
        t0 = time.monotonic()
        try:
            r = self.client.messages.create(
                model=self.MODEL, max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": REFLECT_PROMPT}],
                messages=[{"role": "user", "content": content}],
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": schema}})
            text = next((b.text for b in r.content if getattr(b, "type", "") == "text"), "")
            rules = str(json.loads(text)["rules"]).strip()
        except Exception as exc:  # the old rules stay
            note["reflection_failed"] = f"{type(exc).__name__}: {exc}"[:300]
            self.notes.append(note)
            return
        note.update({"latency": round(time.monotonic() - t0, 2), "cost": round(call_cost(r.usage, self.MODEL), 6),
                     "words": len(rules.split())})
        hist = self.memory_dir / "history"
        hist.mkdir(exist_ok=True)
        (hist / f"v{len(self.ledger):03d}.md").write_text(rules + "\n")
        (self.memory_dir / "rules.md").write_text(rules + "\n")
        self.rules = rules
        self.notes.append(note)


# -- recall ---------------------------------------------------------------------------


def situation_text(point: int, seat: str, opponent: str, sit: dict, fished: str) -> str:
    """A decision point's situation in words: what the query and every record share."""
    return (f"Round {point} of 30, {seat} seat, against {opponent}. Score you {sit['my_total']}, opponent "
            f"{sit['opp_total']} (gap {sit['gap']:+d}). Gold you {sit['my_gold']}, opponent {sit['opp_gold']}. "
            f"Census {sit['my_census']}. Schools you {sit['my_schools']}, opponent {sit['opp_schools']}. Houses you "
            f"{sit['my_houses']}, opponent {sit['opp_houses']}. Rebels on your island {sit['rebels_on_me']}. "
            f"The opponent {fished}.")


def _fished(prof: dict) -> str:
    raid = {"yes": "stopped launching fishing boats while a PT boat was out",
            "no": "kept launching fishing boats into a PT raid", "untested": "was not raided",
            "unknown": "has not been raided yet"}[prof.get("answers_raid", "unknown")]
    fish = {"yes": "fishes most rounds", "no": "rarely or never fishes",
            "unknown": "has not shown whether it fishes"}[prof.get("fishes", "unknown")]
    return f"{fish} and {raid}"


def recall_records(game: dict) -> list[dict]:
    """records_of, with the whole situation and the outcome as the text."""
    prof = game.get("profile") or {}
    out = []
    for r, d in zip(records_of(game), [d for d in game.get("decisions", []) if d.get("value") is not None]):
        sit = situation_text(d["point"], game["seat"], r["tags"]["opponent"], d["situation"], _fished(prof))
        r["content"] = (f"{sit} You chose {d['arm']}. It was worth {d['value']:+.0f} from there to the end; "
                        f"the game ended {game['margin']:+d}.")
        out.append(r)
    return out


class ClaudeStrategyRecall(ClaudeOpponentMemory):
    """The Haiku strategist with no ledger: the most similar past decisions, from Agent Engine."""

    name = "claude-strategy-memory-recall"

    @property
    def store(self):
        if self._store is None:
            if os.environ.get("UTOPIA_LEDGER_BACKEND", "agentengine") == "file":
                self._store = FileLedger([r for g in self.ledger for r in recall_records(g)])
            else:
                return super().store
        return self._store

    def point_stats(self, obs):
        stats, sigma = super().point_stats(obs)  # the profile, and the ledger the fallback chooser samples
        prof = self.profile
        query = situation_text(obs.round, "left" if obs.side == "L" else "right", prof["opponent"],
                               self._sit, _fished({t: prof[t] for t in TRAITS}))
        self.query, self.recalled = query, []
        try:
            found = self.store.similar(query, {"point": obs.round}, RECALL_K * 4)
            self.recalled = [r for r in found if r["meta"].get("game", 0) <= self.games_known][:RECALL_K]
        except Exception as exc:  # nothing recalled; the round goes ahead
            self.store_error = f"{type(exc).__name__}: {exc}"[:200]
        return stats, sigma

    def _decide(self, obs, sim, rounds_left, depth) -> None:
        self._sit = situation(obs)
        super()._decide(obs, sim, rounds_left, depth)

    def message(self, obs, sit, ahead, stats, post) -> str:
        lines = [f"DECISION POINT: round {obs.round} of {obs.rounds_total}. Games in your memory: {self.games_known}.",
                 *(["This game is an evaluation: nothing from it will be remembered, so don't explore; choose "
                    "the arm you believe is best."] if frozen() else []), "", "MENU:"]
        for arm, (_, what) in ARMS[obs.round].items():
            sim = f" Look-ahead {ahead[arm]:+d} against the planner." if arm in ahead else ""
            lines.append(f"- {arm}: {what}.{sim}")
        lines += ["", f"YOUR SITUATION: {self.query}", "",
                  f"PAST DECISIONS MOST LIKE THIS ONE ({len(self.recalled)}, found by similarity to the situation; "
                  "value = your points gained from that point to the end minus the opponent's):"]
        lines += [f"- {r['content']}" for r in self.recalled] or ["(none: nothing in memory yet)"]
        return "\n".join(lines)

    def choose(self, obs, sit, ahead, stats, post, sampled):
        arm, note = super().choose(obs, sit, ahead, stats, post, sampled)
        note["recalled"] = len(self.recalled)
        note["recalled_arms"] = [r["tags"]["arm"] for r in self.recalled]
        return arm, note

    def finish(self, final: dict) -> None:
        # As the opponent ledger, but saving the recall records.
        prof = self.game_profile()
        ClaudeStrategyMemory.finish(self, final)
        self.notes.append({"opponent_profile": prof})
        if frozen():
            return
        path = self.memory_dir / "ledger.jsonl"
        lines = path.read_text().splitlines()
        game = json.loads(lines[-1])
        game["profile"] = prof
        lines[-1] = json.dumps(game)
        path.write_text("\n".join(lines) + "\n")
        try:
            for r in recall_records(game):
                self.store.save(r)
        except Exception as exc:
            self.notes.append({"store_error": f"{type(exc).__name__}: {exc}"[:200]})

