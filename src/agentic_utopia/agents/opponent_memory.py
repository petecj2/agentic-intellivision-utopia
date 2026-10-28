"""claude-strategy-memory-opp: the strategy ledger conditioned on the opponent (PLAN.md section 12, after step G).

Step G's ledger pooled every opponent, so an arm was valued by its average over the
mix: the PT raid's wins against code-planner-fish kept it on the menu against opponents
that answer it. This agent keeps each decision with what the opponent turned out to do,
and at each decision point looks up the decisions made against opponents like this one.

**The opponent's profile**, from what a player sees on the screen:

| Trait | Values | How it is seen |
|---|---|---|
| ``opponent`` | its name | who sits across (``Agent.opponent_name``); a person knows who they are playing |
| ``fishes`` | yes, no | it was out in a fishing boat in at least half the rounds before my first PT boat (a raid sinks its boat, so later rounds say more about the raid than about the opponent) |
| ``answers_raid`` | yes, no, untested | while my PT boat was on the water: bought a fishing boat (its gold fell by exactly 25, the only thing that costs that) (no), or sat out RAID_ROUNDS rounds of it without one (yes) |

At a decision point the profile is this game's so far; a trait this game hasn't shown
yet (all of them at round 1) comes from earlier games against the same opponent, the
most common value. A record's profile is the whole game's.

**The ledger in Agent Engine**: a custom memory type, ``strategy_ledger``
(agentengine-memory/project-config.yaml), one record per decision, tagged by the scope
(the memory folder), decision point, arm, seat and the opponent's profile; the value is
in its metadata. Retrieval is by exact tags, most specific first: this opponent and its
traits, then the traits alone, then whether it fishes, then every opponent; the first
level with at least MIN_RECORDS decisions is the one Claude is told to weigh, beside the
every-opponent row. ``ledger.jsonl`` keeps the same records, and
``UTOPIA_LEDGER_BACKEND=file`` reads them from it instead, with the same filters.

A frozen checkpoint (a copy of the folder) keeps reading its training scope from
``scope.txt`` and only the games its own ledger.jsonl holds, so a checkpoint sees the
memory as it was.
"""

from __future__ import annotations

import json
import os
import statistics
from collections import Counter
from pathlib import Path

from ..game.rules import COSTS
from .base import Observation
from .strategy import ARMS, SIGMA, ClaudeStrategyMemory, frozen

TYPE = "strategy_ledger"
#: Rounds of my PT boat on the water without a launch that count as answering the raid.
RAID_ROUNDS = 3
#: Decisions a level of the ledger needs before Claude is told to weigh it.
MIN_RECORDS = 6
TRAITS = ("fishes", "answers_raid")
BASE_URL = "http://localhost:55006"


# -- the store ------------------------------------------------------------------------


class LedgerStore:
    """The ledger records in Agent Engine (local stack), through the SDK's transport with
    ``user_id`` in the body, as ImpactStore (impact_memory.py; agentengine-memory/README.md)."""

    def __init__(self, base_url: str, scope: str) -> None:
        from agent_engine_sdk_memory import Memory
        from agent_engine_sdk_memory import _direct_crud as dc

        client = Memory(base_url=base_url)._require_client()
        self._t, self.scope = client._t, scope
        self._url = f"{client._base}{dc._TYPES_SUFFIX}/{TYPE}"

    def _post(self, path: str, body: dict) -> dict:
        resp = self._t.post(path, {**body, "user_id": self.scope}, retry=False)
        return self._t.json_object(resp, f"{TYPE} request")

    def save(self, record: dict) -> None:
        self._post(self._url, {"content": record["content"], "tags": {**record["tags"], "scope": self.scope},
                               "contextual_metadata": record["meta"]})

    def find(self, tags: dict) -> list[dict]:
        got = self._post(f"{self._url}/retrieve", {"query": "strategy decision and what it was worth",
                                                   "tags": {**tags, "scope": self.scope}, "top_k": 100})
        return [{"tags": r["tags"], "meta": r.get("contextual_metadata") or {}, "content": r.get("content", "")}
                for r in got["results"] if r.get("user_id") == self.scope]

    def similar(self, query: str, tags: dict, top_k: int) -> list[dict]:
        """The records matching the tags, most similar to the query first (Agent Engine's vector ranking)."""
        got = self._post(f"{self._url}/retrieve", {"query": query, "tags": {**tags, "scope": self.scope},
                                                   "top_k": min(100, top_k)})
        return [{"tags": r["tags"], "meta": r.get("contextual_metadata") or {}, "content": r.get("content", "")}
                for r in got["results"] if r.get("user_id") == self.scope]


class FileLedger:
    """The same records from ledger.jsonl, chosen by the same exact tags."""

    def __init__(self, records: list[dict]) -> None:
        self.records = records

    def save(self, record: dict) -> None:
        self.records.append(record)

    def find(self, tags: dict) -> list[dict]:
        return [r for r in self.records if all(r["tags"].get(k) == v for k, v in tags.items())]

    def similar(self, query: str, tags: dict, top_k: int) -> list[dict]:
        """No embeddings here: the matching records sharing the most words with the query."""
        words = set(query.lower().split())
        found = self.find(tags)
        found.sort(key=lambda r: -len(words & set(r["content"].lower().split())))
        return found[:top_k]


def records_of(game: dict) -> list[dict]:
    """A ledger.jsonl game's decisions as store records."""
    prof = game.get("profile") or {}
    out = []
    for d in game.get("decisions", []):
        if d.get("value") is None:
            continue
        tags = {"point": d["point"], "arm": d["arm"], "seat": game["seat"],
                "opponent": prof.get("opponent", "unknown"),
                "fishes": prof.get("fishes", "no"), "answers_raid": prof.get("answers_raid", "untested")}
        out.append({"tags": tags, "meta": {"value": d["value"], "game": game["game"], "seed": game["seed"],
                                           "margin": game["margin"]},
                    "content": describe(tags, d["value"])})
    return out


def describe(tags: dict, value: float) -> str:
    raid = {"yes": "stops launching boats while a PT boat is out", "no": "keeps launching boats into a PT raid",
            "untested": "not raided"}[tags["answers_raid"]]
    return (f"Round {tags['point']}, {tags['seat']} seat: chose {tags['arm']} against {tags['opponent']} "
            f"({'fishes' if tags['fishes'] == 'yes' else 'does not fish'}, {raid}); worth {value:+.0f} from there to the end.")


def stats_of(records: list[dict], point: int) -> dict[str, dict]:
    """Per arm: games, mean value, sd and by seat, as strategy.arm_stats."""
    out = {}
    for arm in ARMS[point]:
        v = [(r["meta"]["value"], r["tags"]["seat"]) for r in records if r["tags"]["arm"] == arm]
        xs = [x for x, _ in v]
        mean = lambda ys: round(statistics.mean(ys), 1) if ys else None  # noqa: E731
        out[arm] = {"games": len(xs), "mean": mean(xs), "sd": round(statistics.stdev(xs), 1) if len(xs) > 1 else None,
                    "left": mean([x for x, s in v if s == "left"]), "right": mean([x for x, s in v if s == "right"])}
    return out


def spread(records: list[dict], point: int) -> float:
    by: dict[str, list[float]] = {}
    for r in records:
        by.setdefault(r["tags"]["arm"], []).append(r["meta"]["value"])
    dev = [x - statistics.mean(v) for v in by.values() if len(v) > 1 for x in v]
    dof = sum(len(v) - 1 for v in by.values() if len(v) > 1)
    return (sum(d * d for d in dev) / dof) ** 0.5 if dof >= 5 else SIGMA[point]


# -- the agent ------------------------------------------------------------------------


class ClaudeOpponentMemory(ClaudeStrategyMemory):
    """claude-strategy-memory with its ledger in Agent Engine, retrieved for opponents like this one."""

    name = "claude-strategy-memory-opp"

    def __init__(self, memory_dir: Path | None = None, client=None, store=None) -> None:
        super().__init__(memory_dir, client)
        self._store = store

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        scope_file = self.memory_dir / "scope.txt"
        if not scope_file.exists() and not frozen():
            self.memory_dir.mkdir(parents=True, exist_ok=True)
            scope_file.write_text(self.memory_dir.name)
        self.scope = scope_file.read_text().strip() if scope_file.exists() else self.memory_dir.name
        self.games_known = len(self.ledger)  # a checkpoint sees only the games it holds
        self.my_pt_rounds: set[int] = set()
        self.launch_under_raid = False
        self.opp_gold_prev: int | None = None
        self.rounds_seen: set[int] = set()

    @property
    def store(self):
        if self._store is None:
            if os.environ.get("UTOPIA_LEDGER_BACKEND", "agentengine") == "file":
                self._store = FileLedger([r for g in self.ledger for r in records_of(g)])
            else:
                self._store = LedgerStore(os.environ.get("AGENTIC_MEMORY_BASE_URL", BASE_URL), self.scope)
        return self._store

    def act(self, obs: Observation):
        me, other = obs.side, "R" if obs.side == "L" else "L"
        self.rounds_seen.add(obs.round)
        cur = obs.state.cursors.get(me)
        if (cur is not None and cur.kind == "pt_boat") or any(b.owner == me and b.kind == "pt_boat" for b in obs.state.boats):
            self.my_pt_rounds.add(obs.round)
            pt_out = True
        else:
            pt_out = False
        gold = obs.opponent.gold
        if pt_out and self.opp_gold_prev is not None and self.opp_gold_prev - gold == COSTS["fishing_boat"]:
            self.launch_under_raid = True  # it bought a fishing boat while my PT boat was out
        self.opp_gold_prev = gold
        return super().act(obs)

    # -- the profile --

    def _fishes(self, upto: int) -> str:
        """Whether it fished in at least half the rounds before ``upto`` and before my first PT boat."""
        end = min([upto, *self.my_pt_rounds])
        played = [r for r in self.rounds_seen if r < end]
        if len(played) < 3:
            return "unknown"
        return "yes" if len([r for r in self.opp_fished if r < end]) * 2 >= len(played) else "no"

    def profile_now(self, rnd: int) -> dict:
        """This game's traits so far ("unknown" where it hasn't shown them)."""
        fishes = self._fishes(rnd)
        if self.launch_under_raid:
            raid = "no"
        elif len([r for r in self.my_pt_rounds if r < rnd]) >= RAID_ROUNDS:
            raid = "yes"
        else:
            raid = "unknown"
        return {"opponent": self.opponent_name or "unknown", "fishes": fishes, "answers_raid": raid}

    def profile_history(self) -> dict:
        """Earlier games against this opponent: how many, and each trait's most common
        value (answers_raid only from games that tested it)."""
        past = [g["profile"] for g in self.ledger[:self.games_known]
                if g.get("profile", {}).get("opponent") == (self.opponent_name or "unknown")]
        out = {"games": len(past)}
        for t in TRAITS:
            vals = [p[t] for p in past if p.get(t) not in (None, "untested")]
            if vals:
                out[t] = Counter(vals).most_common(1)[0][0]
        return out

    def expected_profile(self, rnd: int) -> dict:
        now, hist = self.profile_now(rnd), self.profile_history()
        out = {"opponent": now["opponent"]}
        for t in TRAITS:
            out[t] = now[t] if now[t] != "unknown" else hist.get(t, "unknown")
            out[f"{t}_from"] = "this game" if now[t] != "unknown" else "past games" if t in hist else None
        return out

    def game_profile(self) -> dict:
        fishes = self._fishes(max(self.rounds_seen, default=0) + 1)
        return {"opponent": self.opponent_name or "unknown",
                "fishes": "no" if fishes == "unknown" else fishes,
                "answers_raid": "no" if self.launch_under_raid else
                "yes" if len(self.my_pt_rounds) >= RAID_ROUNDS else "untested"}

    # -- the ledger, conditioned --

    def levels(self, prof: dict) -> list[tuple[str, dict]]:
        """Tag filters from most to least specific, using only the traits that are known."""
        known = {t: prof[t] for t in TRAITS if prof.get(t) not in (None, "unknown")}
        out = [("this opponent", {"opponent": prof["opponent"], **known})]
        if known:
            out.append(("opponents like this one", dict(known)))
        if "fishes" in known and len(known) > 1:
            out.append(("opponents that fish" if known["fishes"] == "yes" else "opponents that don't fish",
                        {"fishes": known["fishes"]}))
        out.append(("every opponent", {}))
        return out

    def point_stats(self, obs):
        prof = self.expected_profile(obs.round)
        self.profile, self.level_rows = prof, []
        chosen = None
        for label, tags in self.levels(prof):
            try:
                recs = [r for r in self.store.find({"point": obs.round, **tags})
                        if r["meta"].get("game", 0) <= self.games_known]
            except Exception as exc:  # Agent Engine down: the pooled ledger from the file
                self.store_error = f"{type(exc).__name__}: {exc}"[:200]
                recs = [r for g in self.ledger for r in records_of(g)
                        if r["tags"]["point"] == obs.round and all(r["tags"].get(k) == v for k, v in tags.items())]
            self.level_rows.append((label, tags, recs))
            if chosen is None and (len(recs) >= MIN_RECORDS or not tags):
                chosen = (label, recs)
        self.level, self.sigma = chosen[0], spread(chosen[1], obs.round)
        return stats_of(chosen[1], obs.round), self.sigma

    def message(self, obs, sit, ahead, stats, post) -> str:
        text = super().message(obs, sit, ahead, stats, post)
        text = text.replace("MENU AND LEDGER (", f"MENU AND LEDGER FOR {self.level.upper()} (", 1)
        prof = self.profile
        desc = {"fishes": {"yes": "fishes most rounds", "no": "rarely or never fishes", "unknown": "fishing not yet seen"},
                "answers_raid": {"yes": "stops launching fishing boats while your PT boat is out",
                                 "no": "keeps launching fishing boats into a PT raid", "unknown": "not yet raided"}}
        hist = self.profile_history()
        lines = ["", f"THE OPPONENT: {prof['opponent']} ({hist['games']} earlier games against it in your memory). "
                 + "; ".join(f"{desc[t][prof[t]]}" + (f" (from {prof[t + '_from']})" if prof.get(t + "_from") else "")
                             for t in TRAITS) + "."]
        if self.level != "every opponent":
            pooled = next(recs for label, _, recs in self.level_rows if label == "every opponent")
            lines.append(f"FOR COMPARISON, THE LEDGER OVER EVERY OPPONENT ({len(pooled)} decisions at this point):")
            for arm, s in stats_of(pooled, obs.round).items():
                lines.append(f"- {arm}: " + (f"{s['games']} games, mean {s['mean']:+.0f}" if s["games"] else "never tried"))
        lines.append("The ledger above is for " + self.level + (
            ": what arms were worth against opponents that behave as this one does. An arm that "
            "acts on the opponent can pay against one and lose against another, so weigh this "
            "before the every-opponent row." if self.level != "every opponent" else
            ": there aren't yet enough decisions against opponents like this one to separate them."))
        return text + "\n" + "\n".join(lines)

    def choose(self, obs, sit, ahead, stats, post, sampled):
        arm, note = super().choose(obs, sit, ahead, stats, post, sampled)
        note.update({"ledger_level": self.level, "profile": {t: self.profile[t] for t in ("opponent", *TRAITS)},
                     "records": {label: len(recs) for label, _, recs in self.level_rows}})
        if getattr(self, "store_error", None):
            note["store_error"] = self.store_error
        return arm, note

    def finish(self, final: dict) -> None:
        prof = self.game_profile()
        super().finish(final)  # the ledger.jsonl line (unless frozen)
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
            for r in records_of(game):
                self.store.save(r)
        except Exception as exc:  # ledger.jsonl keeps them all the same
            self.notes.append({"store_error": f"{type(exc).__name__}: {exc}"[:200]})
