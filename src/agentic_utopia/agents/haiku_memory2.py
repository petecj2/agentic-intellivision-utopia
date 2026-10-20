"""Step 8b: haiku-memory-2. Memory split by kind, after MongoDB Agent Engine's memory types.

haiku-memory keeps one playbook that Haiku rewrites after every game, numbers and
rules together; it misquoted its own record (seat counts adding up to 21 of 20
games). This version splits memory the way Agent Engine does
(https://www.mongodb.com/docs/agentengine/add-features/memory-types/), kept as files
in the project (agent_memory/haiku-memory-2/):

- **Short-term**: the game as one conversation, as in haiku-memory.
- **Semantic, facts.json**: labelled facts measured from every game so far
  (fishing gold a round, crop deaths, second-house timing and results...).
  **Computed by code after each game; the model never writes a number here.**
- **Procedural, rules.md**: Haiku's rules of play. The reflection rewrites them, and
  must cite the facts behind each rule by label, e.g. ``[fishing.per_round]``.
- **Episodic, rounds.jsonl**: every round of every game: the situation (round,
  houses, food, gold, factories, the score gap, the opponent's houses), what was
  done, and what came of it. Each round's message gets the three most similar rounds
  from earlier games (one per game), so memory feeds the decision at hand, not only
  general lessons.

The rules prompt stays the shared domain knowledge (Agent Engine's taxonomic memory).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from ..config import PROJECT_ROOT
from .base import Observation
from .haiku import call_cost
from .haiku_memory import PLAYBOOK_WORDS, REFLECTION_SCHEMA, HaikuMemory, ledger_table

MEMORY_DIR = Path(os.environ.get("UTOPIA_HAIKU_MEMORY2_DIR", PROJECT_ROOT / "agent_memory" / "haiku-memory-2"))
SIMILAR = 3
NO_RULES = "(No rules yet: this is your first game.)"
CITE = re.compile(r"\[([a-z_]+\.[a-z0-9_]+)\]")

REFLECTION_PROMPT = f"""\
You are reviewing your games of Utopia, to improve your rules: the short set of rules of play you read before every game. \
You will get the rules you played under, the facts measured from all your games so far, your current rules, your recent \
changes to them, and the game you just played in detail.

The facts are computed by code from every game and are exact. You don't write facts: you write rules that use them.

Rewrite your rules so your next games go better:
- **Every rule cites the facts behind it by label in square brackets**, exactly as the facts table names them, \
e.g. "Send the boat out once purchases are done [fishing.per_round]". A rule no fact supports yet ends with [untested].
- Never restate a fact's number in a rule: cite its label instead, so the rule stays right as the facts update.
- Weigh all your games, not just the last one: one game is an anecdote. Change or reverse a rule only when the facts \
support it. Don't flip-flop: keep a recent change unless the facts against it are now clearly stronger.
- Rules must be general and actionable: what to do in which situation. No facts about one specific game.
- At most {PLAYBOOK_WORDS} words, as short bullet points under a few headings. Plain Markdown.

Return JSON: "playbook" (the full new rules) and "changes" (one or two sentences: what changed and which facts made you change it)."""


def _pct(n: int, d: int) -> str:
    return f"{n} of {d}"


def _mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def compute_facts(games: list[dict], rounds: list[dict]) -> dict[str, dict]:
    """Labelled facts from the games ledger and the round records. Each: value, evidence."""
    facts: dict[str, dict] = {}

    def fact(label: str, value: str, evidence: str) -> None:
        facts[label] = {"value": value, "evidence": evidence}

    n = len(games)
    if not n:
        return facts
    fact("record.overall", f"won {sum(g['margin'] > 0 for g in games)}, lost {sum(g['margin'] < 0 for g in games)}; "
         f"mean margin {_mean(g['margin'] for g in games):+.1f}", f"{n} games")
    for seat in ("left", "right"):
        on = [g for g in games if g["seat"] == seat]
        if on:
            fact(f"record.{seat}_seat", f"won {_pct(sum(g['margin'] > 0 for g in on), len(on))}; "
                 f"mean margin {_mean(g['margin'] for g in on):+.1f}", f"{len(on)} games")

    fished = [r for r in rounds if r.get("fished_frames", 0) >= 5 * 60 and r.get("fishing_gold") is not None]
    if fished:
        gold = [r["fishing_gold"] for r in fished]
        fact("fishing.per_round", f"{_mean(gold):.1f} gold a round fished (range {min(gold)} to {max(gold)}); "
             f"worth about {_mean(gold) * 100 / 10 / 12:.1f} GDP points at census 1,000", f"{len(fished)} rounds")
        first = [r["fishing_gold"] for r in fished if r["round"] == 1]
        later = [r["fishing_gold"] for r in fished if r["round"] > 1]
        if first and later:
            fact("fishing.round_1", f"{_mean(first):.1f} gold in round 1 vs {_mean(later):.1f} in later rounds",
                 f"{len(first)} + {len(later)} rounds")
        by_secs = [(r["fishing_gold"], r["fished_frames"] / 60) for r in fished]
        fact("fishing.per_10_seconds", f"{sum(g for g, _ in by_secs) / sum(s for _, s in by_secs) * 10:.1f} gold "
             f"per 10 seconds out", f"{len(fished)} rounds")
    lost = [g for g in games if g.get("boats_lost")]
    fact("fishing.boats_lost", f"a boat lost in {_pct(len(lost), n)} games "
         f"({sum(g['boats_lost'] for g in games)} boats)", f"{n} games")

    deaths = [r["crops_died"] for r in rounds if r.get("crops_died") is not None and r.get("crops_before", 0) > 0]
    if deaths:
        before = [r["crops_before"] for r in rounds if r.get("crops_died") is not None and r.get("crops_before", 0) > 0]
        fact("crops.deaths_per_round", f"{_mean(deaths):.1f} crops die per round (of {_mean(before):.1f} held)",
             f"{len(deaths)} rounds")

    by_game: dict[int, list[dict]] = {}
    for r in rounds:
        by_game.setdefault(r["game"], []).append(r)
    margin = {g["game"]: g["margin"] for g in games}
    early, late = [], []
    for gid, rs in by_game.items():
        if gid not in margin:
            continue
        second = min((r["round"] for r in rs if r.get("houses", 0) >= 2), default=None)  # round it started with 2
        (early if second is not None and second <= 7 else late).append(margin[gid])
    if early or late:
        fact("housing.second_house_by_round_6",
             f"second house bought by round 6: won {_pct(sum(m > 0 for m in early), len(early))} "
             f"(mean {_mean(early):+.1f}); later or never: won {_pct(sum(m > 0 for m in late), len(late))} "
             f"(mean {_mean(late):+.1f})", f"{len(early) + len(late)} games")

    saves = [r for r in rounds if r.get("bought_count") == 0 and r.get("gold_start", 0) >= 25 and r.get("score") is not None]
    buys = [r for r in rounds if r.get("bought_count", 0) > 0 and r.get("score") is not None]
    if saves and buys:
        fact("saving.round_margin", f"rounds saving (nothing bought, 25+ gold): mean round margin vs opponent "
             f"{_mean(r['score'] - r['opponent_score'] for r in saves):+.1f}; rounds buying: "
             f"{_mean(r['score'] - r['opponent_score'] for r in buys):+.1f}", f"{len(saves)} + {len(buys)} rounds")
        nxt = {(r["game"], r["round"]): r for r in rounds}
        after = [nxt[(r["game"], r["round"] + 1)]["score"] - r["score"] for r in saves
                 if (r["game"], r["round"] + 1) in nxt and nxt[(r["game"], r["round"] + 1)].get("score") is not None]
        if after:
            fact("saving.next_round", f"after a saving round, your next round scored {_mean(after):+.1f} more",
                 f"{len(after)} rounds")

    if n >= 4:
        cut = sorted(g["rounds_departed"] for g in games)[n // 2]
        few = [g["margin"] for g in games if g["rounds_departed"] < cut]
        many = [g["margin"] for g in games if g["rounds_departed"] >= cut]
        if few and many:
            fact("planner.departures", f"games departing from the planner in under {cut} rounds: mean margin "
                 f"{_mean(few):+.1f}; {cut} or more: {_mean(many):+.1f}", f"{len(few)} + {len(many)} games")
    # Population control (PLAN.md section 7.12: the 30-round blowouts had too few schools and a
    # runaway census). Measured two-thirds of the way through each game, split at the median.
    for label, key, what in (("schools.two_thirds", "schools", "schools"), ("census.two_thirds", "census", "census")):
        at = {}
        for gid, rs in by_game.items():
            if gid not in margin:
                continue
            mark = max(1, round(rs[0]["rounds_total"] * 2 / 3))
            r = min(rs, key=lambda r: abs(r["round"] - mark))
            if r.get(key) is not None:
                at[gid] = r[key]
        if len(at) >= 4:
            cut = sorted(at.values())[len(at) // 2]
            low = [margin[g] for g, v in at.items() if v < cut]
            high = [margin[g] for g, v in at.items() if v >= cut]
            if low and high:
                fact(label, f"{what} two-thirds of the way through a game: under {cut:,}: won "
                     f"{_pct(sum(m > 0 for m in low), len(low))} (mean margin {_mean(low):+.1f}); {cut:,} or more: won "
                     f"{_pct(sum(m > 0 for m in high), len(high))} (mean margin {_mean(high):+.1f})",
                     f"{len(low) + len(high)} games")
    sent = [g["margin"] for g in games if g["rebels_sent"]]
    fact("rebels.sent", f"rebels sent in {_pct(len(sent), n)} games" +
         (f" (mean margin {_mean(sent):+.1f})" if sent else ""), f"{n} games")
    finals = [r["score"] - r["opponent_score"] for r in rounds
              if r.get("round") == r.get("rounds_total") and r.get("score") is not None]
    if finals:
        fact("endgame.final_round", f"mean final-round margin vs opponent {_mean(finals):+.1f}", f"{len(finals)} games")
    return facts


def facts_table(facts: dict[str, dict]) -> str:
    if not facts:
        return "(No facts yet: no games played.)"
    lines = ["| Label | Fact | Evidence |", "|---|---|---|"]
    lines += [f"| {k} | {v['value']} | {v['evidence']} |" for k, v in facts.items()]
    return "\n".join(lines)


# -- episodic: similar rounds -----------------------------------------------------------

def _distance(a: dict, b: dict) -> float:
    """How different two situations are; about 1 per meaningful difference."""
    return (abs(a["round"] / a["rounds_total"] - b["round"] / b["rounds_total"]) * 5
            + abs(a["houses"] - b["houses"]) * 1.5
            + abs(min(a["food"], 3) - min(b["food"], 3))
            + abs(a["gold_start"] - b["gold_start"]) / 30
            + abs(a["factories"] - b["factories"])
            + abs(a["gap"] - b["gap"]) / 25
            + abs(a["opp_houses"] - b["opp_houses"]) * 0.5)


def similar_rounds(now: dict, past: list[dict], k: int = SIMILAR) -> list[dict]:
    """The k nearest past rounds, at most one per game, that have an outcome."""
    done = [r for r in past if r.get("score") is not None]
    best: dict[int, tuple[float, dict]] = {}
    for r in done:
        d = _distance(now, r)
        if r["game"] not in best or d < best[r["game"]][0]:
            best[r["game"]] = (d, r)
    return [r for _, r in sorted(best.values(), key=lambda t: t[0])[:k]]


def describe_round(r: dict) -> str:
    gap = r["gap"]
    standing = "level" if gap == 0 else f"{abs(gap)} {'ahead' if gap > 0 else 'behind'}"
    fished = r.get("fished_frames", 0) >= 300
    did = (f"bought {r['bought'] or 'nothing'}" + (", fished" if fished else ""))
    fishing = f" (fishing earned {r['fishing_gold']})" if fished and r.get("fishing_gold") is not None else ""
    result = "won" if r["game_margin"] > 0 else "lost" if r["game_margin"] < 0 else "drawn"
    return (f"- Game {r['game']}, round {r['round']} of {r['rounds_total']}: you had {r['houses']} houses, "
            f"{r['food']} food items, {r['factories']} factories, {r['gold_start']} gold, {standing}; "
            f"opponent {r['opp_houses']} houses. You {did}{fishing}. That round you scored {r['score']} vs "
            f"{r['opponent_score']}. Game {result} by {abs(r['game_margin'])}.")


#: The kinds of memory haiku-memory-2 can be given, each switchable (PLAN.md section 11):
#: "conversation": the whole game so far as one conversation (off: only a summary of
#:     its last 4 rounds, as plain haiku gets);
#: "facts": the facts measured by code from earlier games;
#: "rules": its own rules, rewritten after each game (off: no reflection call);
#: "rounds": the 3 most similar rounds from earlier games, each round;
#: "impact": decision-impact lessons for the round's situation, from every logged game
#:     (impact_memory.py): what purchases and runs of purchases like these led to.
SWITCHES = ("conversation", "facts", "rules", "rounds", "impact")


def parse_switches(text: str) -> frozenset[str]:
    """``"facts,rules"`` -> {"facts", "rules"}; ``""`` -> no memory at all."""
    on = frozenset(x.strip() for x in text.split(",") if x.strip())
    unknown = on - set(SWITCHES)
    if unknown:
        raise ValueError(f"unknown memory switch(es) {sorted(unknown)}; choose from {', '.join(SWITCHES)}")
    return on


class HaikuMemory2(HaikuMemory):
    """Haiku with memory split by kind: code-measured facts, its own rules citing
    them, and the most similar rounds from earlier games each round. Each kind can be
    switched off (``switches``) to find out which of them helps."""

    name = "haiku-memory-2"
    #: The kinds of memory it plays with: all but "impact" by default (haiku-memory-2 as
    #: it was; haiku-memory-4 adds it). Whatever is switched off is still recorded
    #: (rounds, facts, the ledger) but never shown to the model.
    switches: frozenset[str] = frozenset(SWITCHES) - {"impact"}
    #: Where "impact" reads lessons: None for UTOPIA_IMPACT_BACKEND (default "file").
    IMPACT_BACKEND: str | None = None

    def __init__(self, client=None, memory_dir: Path | None = None, switches=None) -> None:
        super().__init__(client, memory_dir or MEMORY_DIR)
        if switches is not None:
            self.switches = frozenset(switches)

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.past_rounds = self._load_rounds()
        self.facts = self._load_facts()

    # -- files ---------------------------------------------------------------------

    @property
    def playbook_path(self) -> Path:  # the rules: what the reflection rewrites
        return self.memory_dir / "rules.md"

    def _load_playbook(self) -> str:
        return self.playbook_path.read_text() if self.playbook_path.exists() else NO_RULES

    def _load_rounds(self) -> list[dict]:
        path = self.memory_dir / "rounds.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []

    def _load_facts(self) -> dict:
        path = self.memory_dir / "facts.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def _system(self) -> list[dict]:
        parts = []
        if "facts" in self.switches:
            parts.append(f"# Facts measured from your earlier games (computed by code: exact)\n\n{facts_table(self.facts)}")
        if "rules" in self.switches:
            parts.append(f"# Your rules (written by you after earlier games)\n\n{self.playbook}")
        system = [{"type": "text", "text": self.system_prompt, "cache_control": {"type": "ephemeral"}}]
        if parts:
            system.append({"type": "text", "text": "\n\n".join(parts), "cache_control": {"type": "ephemeral"}})
        return system

    def _add_question(self, message: str) -> None:
        if "conversation" in self.switches:
            return super()._add_question(message)
        # No conversation: this round's question alone, with a summary of its last 4
        # rounds (what plain haiku gets), and a fresh exchange each round.
        done = [r for k, r in sorted(self.round_log.items()) if "score" in r]
        if done:
            lines = [f"- Round {r['round']}: bought {[b for b in r.get('bought', []) if b != 'rebels'] or 'nothing'}"
                     f"{', sent ' + str(r['bought'].count('rebels')) + ' rebels' if 'rebels' in r.get('bought', []) else ''}"
                     f"{', fished' if r.get('fished_frames', 0) >= 300 else ''}; you then scored {r['score']}."
                     for r in done[-4:]]
            summary = "YOUR LAST ROUNDS:\n" + "\n".join(lines)
            ask = "Give this round's plan."
            message = (message.replace(ask, f"{summary}\n\n{ask}", 1) if ask in message
                       else f"{message}\n\n{summary}")
        self.conversation = [{"role": "user", "content": message}]

    # -- each round: record the situation, recall similar ones ----------------------------

    def _round_features(self, obs: Observation) -> dict:
        st, me = obs.state, obs.side
        other = "R" if me == "L" else "L"
        count = lambda side, kind: sum(1 for sq in st.islands[side] if sq.contents == kind)  # noqa: E731
        boat = any(b.owner == me and b.kind == "fishing_boat" for b in st.boats)
        cur = st.cursors.get(me)
        boat = boat or (cur is not None and cur.kind == "fishing_boat")
        return {"rounds_total": obs.rounds_total, "houses": count(me, "housing"), "crops": count(me, "crops"),
                "food": count(me, "crops") + int(boat), "factories": count(me, "factory"),
                "schools": count(me, "school"),
                "census": obs.me.census, "gap": obs.me.total_score - obs.opponent.total_score,
                "opp_houses": count(other, "housing")}

    def _round_context(self, obs: Observation) -> str:
        return self._similar_rounds_context(obs) + self._impact_context(obs)

    def _impact_context(self, obs: Observation) -> str:
        """Decision-impact lessons for this round's situation (the "impact" switch)."""
        if "impact" not in self.switches:
            return ""
        from ..impact_memory import impact_source, situation_tags

        st, me = obs.state, obs.side
        other = "R" if me == "L" else "L"
        schools = lambda side: sum(1 for sq in st.islands[side] if sq.contents == "school")  # noqa: E731
        tags = situation_tags(obs.rounds_total, obs.round, obs.me.census, schools(me), schools(other))
        advice = self.advice if self.advice and self.advice["round"] == obs.round else {}
        houses = sum(1 for sq in st.islands[me] if sq.contents == "housing")
        query = (f"round {obs.round} of {obs.rounds_total}, {obs.me.gold} gold, census {obs.me.census:,}, {houses} houses, "
                 f"{schools(me)} schools against the opponent's {schools(other)}; the planner suggests "
                 f"{', '.join(advice.get('suggestion', [])) or 'saving'}: what did choices like these lead to?")
        try:
            if getattr(self, "_impact", None) is None:
                self._impact = impact_source(self.IMPACT_BACKEND)
            lessons = self._impact.for_situation(tags, query)
        except Exception as exc:  # the round goes ahead without them, and says so
            self._impact_note = f"impact lessons unavailable: {type(exc).__name__}: {exc}"
            return ""
        self._impact_note = [f"{x['tags']['kind']}:{x['tags']['choice']}" for x in lessons]
        if not lessons:
            return ""
        nearest = any(x.get("exact") is False for x in lessons)
        return ("\n\nWHAT DECISIONS LIKE THIS ONE LED TO (from every logged game, computed by code: 'worth' is "
                "simulated with good play afterwards; 'measured' is what actually followed, which also reflects how "
                "well those games were already going)"
                + (". No lessons for exactly your situation: these are for the nearest one, and each says which"
                   if nearest else "") + ":\n" + "\n".join(f"- {x['content']}" for x in lessons))

    def _similar_rounds_context(self, obs: Observation) -> str:
        if not self.past_rounds or "rounds" not in self.switches:
            return ""
        now = {"round": obs.round, "gold_start": obs.me.gold, **self._round_features(obs)}
        near = similar_rounds(now, self.past_rounds)
        if not near:
            return ""
        return ("\n\nMOST SIMILAR ROUNDS FROM YOUR EARLIER GAMES (situation, what you did, what came of it):\n"
                + "\n".join(describe_round(r) for r in near))

    # -- after the game: record, measure, then reflect on the rules ----------------------

    def _episodes(self, game: int, margin: int) -> list[dict]:
        out = []
        recs = [self.round_log[r] for r in sorted(self.round_log)]
        for i, rec in enumerate(recs):
            nxt = recs[i + 1] if i + 1 < len(recs) else None
            bought = rec.get("bought", [])
            died = (rec["crops"] + bought.count("crops") - nxt["crops"]) if nxt and "crops" in rec else None
            out.append({"game": game, "round": rec["round"], "rounds_total": rec.get("rounds_total", self.rounds),
                        "seat": "left" if self.side == "L" else "right",
                        **{k: rec.get(k) for k in ("houses", "crops", "food", "factories", "schools", "census", "gap",
                                                   "opp_houses", "gold_start", "score", "opponent_score",
                                                   "fishing_gold")},
                        "fished_frames": rec.get("fished_frames", 0),
                        "bought": bought, "bought_count": len(bought),
                        "rebels": bought.count("rebels"), "crops_before": rec.get("crops"),
                        "crops_died": max(0, died) if died is not None else None,
                        "boat_lost": bool(rec.get("boat_lost")), "game_margin": margin})
        return out

    def finish(self, final: dict) -> None:
        if not self.round_log:
            return
        self._close_final_round(final)
        record = self._game_record(final)
        summary = self._game_summary(final)
        games = self._load_ledger() + [summary]
        self._append_ledger(summary)
        episodes = self._episodes(summary["game"], summary["margin"])
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        with (self.memory_dir / "rounds.jsonl").open("a") as f:
            f.writelines(json.dumps(e) + "\n" for e in episodes)
        self.facts = compute_facts(games, self.past_rounds + episodes)
        (self.memory_dir / "facts.json").write_text(json.dumps(self.facts, indent=1) + "\n")

        if "rules" not in self.switches:  # no rules to write: no reflection call
            return
        note = {"reflection": True, "playbook_version_before": self.playbook_version}
        t0 = time.monotonic()
        try:
            response = self.client.messages.create(
                model=self.MODEL, max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": self.system_prompt, "cache_control": {"type": "ephemeral"}},
                        {"type": "text", "text": REFLECTION_PROMPT}],
                messages=[{"role": "user", "content":
                           f"# Facts measured from all your games (exact)\n\n{facts_table(self.facts)}\n\n"
                           f"# Every game, one line each\n\n{ledger_table(games)}\n\n"
                           f"# Your current rules\n\n{self.playbook}\n\n"
                           f"# Your recent changes to the rules\n\n{self._recent_changes()}\n\n"
                           f"# The game you just played\n\n{record}"}],
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": REFLECTION_SCHEMA}},
            )
            note.update(latency=round(time.monotonic() - t0, 2), request_id=getattr(response, "_request_id", None),
                        cost=round(call_cost(response.usage, self.MODEL), 6))
            text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
            out = json.loads(text)
            rules = str(out["playbook"]).strip()
            words = len(rules.split())
            if words > PLAYBOOK_WORDS * 1.3:
                rules = " ".join(rules.split()[: int(PLAYBOOK_WORDS * 1.3)]) + "\n\n(trimmed)"
            cited = CITE.findall(rules)
            note["citations"] = len(cited)
            note["unknown_citations"] = sorted({c for c in cited if c not in self.facts})
            self._save(rules, str(out.get("changes", "")), final)
            note.update(playbook_version_after=self.playbook_version, changes=out.get("changes", ""), words=words)
        except Exception as exc:  # a failed reflection keeps the old rules; the facts still update
            note["error"] = f"{type(exc).__name__}: {exc}"
        self.spent += note.get("cost", 0.0)
        self.notes.append(note)


class ClaudeMemory2(HaikuMemory2):
    """haiku-memory-2 under a name that fits any Claude model: Claude Haiku 5.5 by default,
    another with ``@claude:<model>`` (agents/specs.py). Its memory folder is named after
    its spec, so it never shares haiku-memory-2's."""

    name = "claude-memory-2"

    def __init__(self, client=None, memory_dir: Path | None = None, switches=None) -> None:
        from .specs import memory_folder

        super().__init__(client, memory_dir or memory_folder(self.name), switches)


class HaikuMemory2FishAdvisor(HaikuMemory2):
    """haiku-memory-2 advised by code-planner-fish (PLAN.md section 11), with its own memory."""

    name = "haiku-memory-2-fa"
    FISH_ADVISOR = True

    def __init__(self, client=None, memory_dir: Path | None = None, switches=None) -> None:
        super().__init__(client, memory_dir or Path(os.environ.get(
            "UTOPIA_HAIKU_MEMORY2_FA_DIR", PROJECT_ROOT / "agent_memory" / "haiku-memory-2-fa")), switches)
