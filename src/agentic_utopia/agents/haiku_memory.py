"""Step 8b: the Haiku strategist with memory, within a game and across games.

Within a game: one continuing conversation. Each round's request carries every
earlier round's question and Haiku's full answer (appended, never edited), so it
can see its own past plans and what came of them. The conversation stays cached.

Across games: a playbook of lessons, a Markdown file in the project
(agent_memory/haiku-memory/playbook.md), loaded into the system prompt after the
rules. When a game ends, one reflection call gets the game's record (per round:
its plan and reason, what was actually bought, its score and the opponent's, and how
much gold its fishing really earned) and rewrites the playbook. Every version is
kept in history/, with what changed and why, so we can see what it learned.

The reflection weighs every game, not just the last one. After each game the code
(not the model) appends a one-line summary to games.jsonl: seat, result, fishing
gold per round fished, how often it departed from the code planner or saved
against its advice. The reflection sees that whole ledger with totals, its own
recent change log, and the latest game in detail, and is told to change a lesson
only when the record across games supports it. (The first experiment's playbook
flip-flopped on single games: fishing became the default at v6 and was demoted at v8.)

Games that share a playbook must be played one after another: the parallel series
runner would race on the file.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from ..config import PROJECT_ROOT
from ..game import economy as eco
from ..game.rules import COSTS
from .base import Observation
from .haiku import HaikuStrategist, call_cost, round_message
from .haiku_prompt import PLAN_SCHEMA

#: Recent playbook changes shown to the reflection, so it can see its own flip-flops.
RECENT_CHANGES = 5

MEMORY_DIR = Path(os.environ.get("UTOPIA_HAIKU_MEMORY_DIR", PROJECT_ROOT / "agent_memory" / "haiku-memory"))
PLAYBOOK_WORDS = 500

EMPTY_PLAYBOOK = "(No lessons yet: this is your first game.)"

REFLECTION_PROMPT = f"""\
You are reviewing your games of Utopia, to improve your playbook: the short set of lessons you read before every game. \
You will get the rules you played under, your current playbook, the record of every game you have played with this \
playbook (one line each, with totals), your recent changes to the playbook, and the game you just played in detail.

Rewrite the playbook so your next games go better:
- **Weigh all your games, not just the last one.** One game is an anecdote: fish, pirates, storms, crop deaths and which \
island you get swing a game by 50 points or more. Change or reverse a lesson only when the record across games supports \
it, or when you measured that a number in the rules or the playbook is wrong.
- **Don't flip-flop.** If one of your recent changes made or reversed a lesson, keep it unless the evidence against it is \
now clearly stronger than the evidence that made you change it.
- **Tag every lesson with its evidence** in square brackets, from the games record: for example \
"[6 games: fishing averaged 4.2 gold a round fished]", "[won 3 of 4 games where I saved for the second house]", or \
"[untested]" for an idea you haven't tried enough.
- Prefer lessons backed by numbers you actually saw: what fishing really earned, which purchases moved your score, \
where the opponent pulled ahead.
- Lessons must be general. Every game's random events differ, so never write facts about a specific game.
- If the rules' estimates disagree with what you measured over several games, say so: trust your measurements.
- At most {PLAYBOOK_WORDS} words, as short bullet points under a few headings. Plain Markdown.

Return JSON: "playbook" (the full new playbook) and "changes" (one or two sentences: what changed and why, citing the evidence)."""

REFLECTION_SCHEMA = {
    "type": "object",
    "properties": {"playbook": {"type": "string"}, "changes": {"type": "string"}},
    "required": ["playbook", "changes"],
    "additionalProperties": False,
}


class HaikuMemory(HaikuStrategist):
    """Haiku strategist that remembers: the whole game as one conversation, and a
    playbook of lessons it rewrites after every game."""

    name = "haiku-memory"

    def __init__(self, client=None, memory_dir: Path | None = None) -> None:
        super().__init__(client)
        self.memory_dir = Path(memory_dir or MEMORY_DIR)

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.conversation: list[dict] = []
        self.round_log: dict[int, dict] = {}   # round -> record for the reflection
        self.playbook = self._load_playbook()
        self.playbook_version = self._version()

    # -- playbook files ----------------------------------------------------------

    @property
    def playbook_path(self) -> Path:
        return self.memory_dir / "playbook.md"

    def _load_playbook(self) -> str:
        return self.playbook_path.read_text() if self.playbook_path.exists() else EMPTY_PLAYBOOK

    def _version(self) -> int:
        hist = self.memory_dir / "history"
        return len(list(hist.glob("v*.md"))) if hist.exists() else 0

    def _system(self) -> list[dict]:
        return [
            {"type": "text", "text": self.system_prompt, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": f"# Your playbook (lessons from your earlier games)\n\n{self.playbook}",
             "cache_control": {"type": "ephemeral"}},
        ]

    # -- one round's decision: the conversation continues ---------------------------

    def _add_question(self, message: str) -> None:
        """This round's question joins the game's conversation (subclasses may start afresh).
        Append-only: earlier turns are never edited, so cache and thinking stay valid."""
        self.conversation.append({"role": "user", "content": message})

    def _decide(self, obs: Observation) -> dict:
        self._close_previous_round(obs)
        suggestion, predicted, score_if_nothing = self._plan_advice(obs)
        message = round_message(obs, suggestion, obs.me.total_score + predicted, score_if_nothing, history=[])
        message += self._round_context(obs)
        note = {"round": obs.round, "suggestion": list(suggestion), "predicted_total": obs.me.total_score + predicted,
                "playbook_version": self.playbook_version}
        if getattr(self, "_impact_note", None) is not None:  # which impact lessons it saw (haiku-memory-2's switch)
            note["impact"], self._impact_note = self._impact_note, None
        self.round_log[obs.round] = {"round": obs.round, "gold_start": obs.me.gold, "holdings_start": self._holdings(obs),
                                     "spent": 0, "bought": [], "suggestion": list(suggestion),
                                     **self._round_features(obs)}
        self._add_question(message)
        t0 = self.asked_at = time.monotonic()
        try:
            response = self.client.messages.create(
                model=self.MODEL, max_tokens=self.MAX_TOKENS, system=self._system(),
                messages=self.conversation, cache_control={"type": "ephemeral"},
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
            )
        except Exception as exc:
            note.update(fallback=f"{type(exc).__name__}: {exc}", latency=round(time.monotonic() - t0, 2),
                        request_id=getattr(getattr(exc, "response", None), "headers", {}).get("request-id"))
            return note  # the unanswered question stays; the next round's follows it
        note["latency"] = round(time.monotonic() - t0, 2)
        note["request_id"] = getattr(response, "_request_id", None)
        u = response.usage
        note["usage"] = {k: getattr(u, k, 0) or 0 for k in
                         ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        note["cost"] = round(call_cost(u, self.MODEL), 6)
        self.conversation.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "end_turn":
            note["fallback"] = f"stop_reason {response.stop_reason}"
            return note
        text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
        try:
            plan = json.loads(text)
        except json.JSONDecodeError:
            note["fallback"] = f"unparseable answer: {text[:120]!r}"
            return note
        plan["buy"] = [i for i in plan.get("buy", []) if i in COSTS and i != "rebels" and i != "pt_boat"]
        plan["rebels"] = max(0, min(2, int(plan.get("rebels", 0))))
        plan["fish"] = bool(plan.get("fish", False))
        note["plan"], note["reason"] = plan, str(plan.get("reason", ""))[:400]
        self.round_log[obs.round].update(plan=plan, reason=note["reason"])
        return note

    def _round_context(self, obs: Observation) -> str:
        """Extra memory for this round's message (subclasses)."""
        return ""

    def _round_features(self, obs: Observation) -> dict:
        """Extra fields recorded for this round (subclasses)."""
        return {}

    def on_result(self, command) -> None:
        """Count what actually got bought, for the fishing-gold arithmetic."""
        what = command.describe()
        item = what.split(" ")[1] if what.startswith(("build ", "launch ")) else ("rebels" if what == "buy rebels" else None)
        if item and command.status == "succeeded" and self.planned_round in self.round_log:
            rec = self.round_log[self.planned_round]
            rec["spent"] += COSTS.get(item, 0)
            rec["bought"].append(item)
        if what == "chase fish" and self.planned_round in self.round_log:
            rec = self.round_log[self.planned_round]
            rec["fished_frames"] = rec.get("fished_frames", 0) + (command.frames or 0)
            if command.status == "failed":
                rec["boat_lost"] = True

    def _holdings(self, obs: Observation) -> dict:
        h = eco.Holdings.from_state(obs.state, obs.side)
        return {"factories": h.factories, "schools": h.schools, "hospitals": h.hospitals, "fishing_boats": h.fishing_boats}

    def _close_previous_round(self, obs: Observation) -> None:
        """Now the last round is scored: its score, the opponent's, and its fishing gold."""
        prev = self.round_log.get(obs.round - 1)
        if prev is None or "score" in prev:
            return
        prev["score"] = obs.me.last_score
        prev["opponent_score"] = obs.opponent.last_score
        income = eco.income(eco.Holdings(**self._holdings(obs)))
        prev["fishing_gold"] = obs.me.gold - prev["gold_start"] + prev["spent"] - income

    # -- after the game: reflect and rewrite the playbook ----------------------------

    def finish(self, final: dict) -> None:
        if not self.round_log:
            return
        self._close_final_round(final)
        record = self._game_record(final)
        games = self._load_ledger() + [self._game_summary(final)]
        self._append_ledger(games[-1])
        note = {"reflection": True, "playbook_version_before": self.playbook_version}
        t0 = time.monotonic()
        try:
            response = self.client.messages.create(
                model=self.MODEL, max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": self.system_prompt, "cache_control": {"type": "ephemeral"}},
                        {"type": "text", "text": REFLECTION_PROMPT}],
                messages=[{"role": "user", "content":
                           f"# Your current playbook\n\n{self.playbook}\n\n"
                           f"# Every game you have played with this playbook\n\n{ledger_table(games)}\n\n"
                           f"# Your recent changes to the playbook\n\n{self._recent_changes()}\n\n"
                           f"# The game you just played\n\n{record}"}],
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": REFLECTION_SCHEMA}},
            )
            note.update(latency=round(time.monotonic() - t0, 2), request_id=getattr(response, "_request_id", None),
                        cost=round(call_cost(response.usage, self.MODEL), 6))
            text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
            out = json.loads(text)
            playbook = str(out["playbook"]).strip()
            words = len(playbook.split())
            if words > PLAYBOOK_WORDS * 1.3:
                playbook = " ".join(playbook.split()[: int(PLAYBOOK_WORDS * 1.3)]) + "\n\n(trimmed)"
            self._save(playbook, str(out.get("changes", "")), final)
            note.update(playbook_version_after=self.playbook_version, changes=out.get("changes", ""), words=words)
        except Exception as exc:  # a failed reflection keeps the old playbook
            note["error"] = f"{type(exc).__name__}: {exc}"
        self.spent += note.get("cost", 0.0)
        self.notes.append(note)

    def _close_final_round(self, final: dict) -> None:
        """The final round's score is the final total minus the rest (no next round reports it)."""
        rec = self.round_log[max(self.round_log)]
        if "score" not in rec:
            mine = final.get(self.side, 0)
            theirs = final.get("R" if self.side == "L" else "L", 0)
            rec["score"] = mine - sum(r.get("score", 0) for r in self.round_log.values() if r is not rec)
            rec["opponent_score"] = theirs - sum(r.get("opponent_score", 0) or 0 for r in self.round_log.values() if r is not rec)

    def _game_record(self, final: dict) -> str:
        me = final.get(self.side, 0)
        them = final.get("R" if self.side == "L" else "L", 0)
        lines = [f"{self.rounds} rounds of {self.seconds} seconds. You played the "
                 f"{'left' if self.side == 'L' else 'right'} island. Final score: you {me}, opponent {them} "
                 f"({'you won' if me > them else 'you lost' if me < them else 'a draw'} by {abs(me - them)}).", "",
                 "| Round | Your plan | Bought | Fished | Fishing gold | Your score | Opponent | Code planner suggested |",
                 "|---|---|---|---|---|---|---|---|"]
        for r in sorted(self.round_log):
            rec = self.round_log[r]
            plan = rec.get("plan")
            plan_txt = (f"{plan['buy']}{' + ' + str(plan['rebels']) + ' rebels' if plan['rebels'] else ''}"
                        f"{' + fish' if plan['fish'] else ''}: {rec.get('reason', '')}") if plan else "(fell back to the code planner)"
            fished = f"{rec.get('fished_frames', 0) / 60:.0f}s" + (" (boat lost)" if rec.get("boat_lost") else "")
            lines.append(f"| {r} | {plan_txt} | {rec['bought'] or '-'} | {fished} | {rec.get('fishing_gold', '?')} | "
                         f"{rec.get('score', '?')} | {rec.get('opponent_score', '?')} | {rec['suggestion'] or 'save'} |")
        return "\n".join(lines)

    # -- the games ledger: evidence across games, computed by code -----------------------

    @property
    def ledger_path(self) -> Path:
        return self.memory_dir / "games.jsonl"

    def _load_ledger(self) -> list[dict]:
        if not self.ledger_path.exists():
            return []
        return [json.loads(line) for line in self.ledger_path.read_text().splitlines() if line.strip()]

    def _append_ledger(self, row: dict) -> None:
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a") as f:
            f.write(json.dumps(row) + "\n")

    def _recent_changes(self) -> str:
        path = self.memory_dir / "changes.md"
        lines = path.read_text().splitlines() if path.exists() else []
        return "\n".join(lines[-RECENT_CHANGES:]) or "(none yet)"

    def _game_summary(self, final: dict) -> dict:
        """One game in numbers, for the ledger."""
        me = final.get(self.side, 0)
        them = final.get("R" if self.side == "L" else "L", 0)
        recs = [self.round_log[r] for r in sorted(self.round_log)]
        fished = [r for r in recs if r.get("fished_frames", 0) >= 5 * 60]  # out for 5 s or more
        planned = [r for r in recs if r.get("plan")]
        departed = [r for r in planned if sorted(r["plan"]["buy"]) != sorted(r["suggestion"])]
        saved = [r for r in planned if not r["plan"]["buy"] and r["suggestion"]]
        return {
            "game": len(self._load_ledger()) + 1, "playbook_version": self.playbook_version,
            "seat": "left" if self.side == "L" else "right", "rounds": self.rounds, "seconds": self.seconds,
            "you": me, "opponent": them, "margin": me - them,
            "rounds_fished": len(fished), "fishing_gold": sum(r.get("fishing_gold", 0) or 0 for r in fished),
            "boats_lost": sum(1 for r in recs if r.get("boat_lost")),
            "rounds_departed": len(departed), "rounds_saved_against_advice": len(saved),
            "rebels_sent": sum(r["plan"]["rebels"] for r in planned),
            "fallbacks": len(recs) - len(planned),
        }

    def _save(self, playbook: str, changes: str, final: dict) -> None:
        hist = self.memory_dir / "history"
        hist.mkdir(parents=True, exist_ok=True)
        self.playbook_version += 1
        stamp = time.strftime("%Y-%m-%d %H:%M")
        me = final.get(self.side, 0)
        them = final.get("R" if self.side == "L" else "L", 0)
        header = (f"<!-- version {self.playbook_version}, written {stamp} after a game it "
                  f"{'won' if me > them else 'lost' if me < them else 'drew'} {me}-{them} -->\n")
        (hist / f"v{self.playbook_version:03d}.md").write_text(header + playbook + "\n")
        with (self.memory_dir / "changes.md").open("a") as f:
            f.write(f"- v{self.playbook_version} ({stamp}, {me}-{them}): {changes}\n")
        self.playbook_path.write_text(playbook + "\n")
        self.playbook = playbook


def ledger_table(games: list[dict]) -> str:
    """Every game as a row, then totals: what the reflection weighs its lessons against."""
    lines = ["| Game | Playbook | Seat | You | Opponent | Margin | Rounds fished | Fishing gold | Gold a round fished "
             "| Boats lost | Rounds departing from the planner | Rounds saving against its advice | Rebels sent |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in games:
        per = f"{g['fishing_gold'] / g['rounds_fished']:.1f}" if g["rounds_fished"] else "-"
        lines.append(f"| {g['game']} | v{g['playbook_version']} | {g['seat']} | {g['you']} | {g['opponent']} | "
                     f"{g['margin']:+d} | {g['rounds_fished']} | {g['fishing_gold']} | {per} | {g['boats_lost']} | "
                     f"{g['rounds_departed']} | {g['rounds_saved_against_advice']} | {g['rebels_sent']} |")
    n = len(games)
    wins = sum(g["margin"] > 0 for g in games)
    fished = sum(g["rounds_fished"] for g in games)
    lines += ["", f"Totals over {n} game{'s' if n != 1 else ''}: won {wins}, lost {sum(g['margin'] < 0 for g in games)}; "
              f"mean margin {sum(g['margin'] for g in games) / n:+.1f}."]
    for seat in ("left", "right"):
        on = [g for g in games if g["seat"] == seat]
        if on:
            lines.append(f"- As the {seat} island: {len(on)} games, won {sum(g['margin'] > 0 for g in on)}, "
                         f"mean margin {sum(g['margin'] for g in on) / len(on):+.1f}.")
    if fished:
        lines.append(f"- Fishing: {fished} rounds fished, {sum(g['fishing_gold'] for g in games)} gold, "
                     f"{sum(g['fishing_gold'] for g in games) / fished:.1f} gold a round fished.")
    if n >= 4:  # did departing from the planner pay? split at the median
        cut = sorted(g["rounds_departed"] for g in games)[n // 2]
        few = [g for g in games if g["rounds_departed"] < cut]
        many = [g for g in games if g["rounds_departed"] >= cut]
        if few and many:
            lines.append(f"- Games departing from the planner in fewer than {cut} rounds: mean margin "
                         f"{sum(g['margin'] for g in few) / len(few):+.1f} ({len(few)} games); in {cut} or more: "
                         f"{sum(g['margin'] for g in many) / len(many):+.1f} ({len(many)} games).")
    return "\n".join(lines)
