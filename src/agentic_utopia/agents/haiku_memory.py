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
from . import planner as P
from .base import Observation
from .haiku import HaikuStrategist, call_cost, round_message
from .haiku_prompt import PLAN_SCHEMA, SYSTEM_PROMPT

MEMORY_DIR = Path(os.environ.get("UTOPIA_HAIKU_MEMORY_DIR", PROJECT_ROOT / "agent_memory" / "haiku-memory"))
PLAYBOOK_WORDS = 500

EMPTY_PLAYBOOK = "(No lessons yet: this is your first game.)"

REFLECTION_PROMPT = f"""\
You are reviewing a game of Utopia that you just played, to improve your playbook: the short set of lessons you \
read before every game. You will get the rules you played under, your current playbook, and the game's record.

Rewrite the playbook so your next games go better:
- Keep lessons that the evidence supports, fix ones it contradicts, add what this game taught you, drop what proved useless.
- Prefer lessons backed by numbers you actually saw (for example what your fishing really earned per round, \
which purchases moved your score, where the opponent pulled ahead).
- Lessons must be general. Every game's random events differ, so never write facts about a specific game \
(no "in this game the fish were near the harbour").
- If the rules' estimates disagree with what you measured, say so: trust your measurements.
- At most {PLAYBOOK_WORDS} words, as short bullet points under a few headings. Plain Markdown.

Return JSON: "playbook" (the full new playbook) and "changes" (one or two sentences: what changed and why)."""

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
            {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": f"# Your playbook (lessons from your earlier games)\n\n{self.playbook}",
             "cache_control": {"type": "ephemeral"}},
        ]

    # -- one round's decision: the conversation continues ---------------------------

    def _decide(self, obs: Observation) -> dict:
        self._close_previous_round(obs)
        sim = P.sim_from(obs)
        rounds_left = obs.rounds_total - obs.round + 1
        depth = P.Planner.DEPTH if rounds_left <= P.Planner.DEEP_WITHIN else 1
        suggestion, predicted = P.plan_round(sim, rounds_left, depth=depth)
        score_if_nothing = P.score_and_next(sim)[0]
        message = round_message(obs, suggestion, obs.me.total_score + predicted, score_if_nothing, history=[])
        note = {"round": obs.round, "suggestion": list(suggestion), "predicted_total": obs.me.total_score + predicted,
                "playbook_version": self.playbook_version}
        self.round_log[obs.round] = {"round": obs.round, "gold_start": obs.me.gold, "holdings_start": self._holdings(obs),
                                     "spent": 0, "bought": [], "suggestion": list(suggestion)}
        # Append-only: earlier turns are never edited, so cache and thinking stay valid.
        self.conversation.append({"role": "user", "content": message})
        t0 = time.monotonic()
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
        note["cost"] = round(call_cost(u), 6)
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
        last = max(self.round_log)
        rec = self.round_log[last]
        if "score" not in rec:  # the final round: its score is the final total minus the rest
            mine = final.get(self.side, 0)
            theirs = final.get("R" if self.side == "L" else "L", 0)
            rec["score"] = mine - sum(r.get("score", 0) for r in self.round_log.values() if r is not rec)
            rec["opponent_score"] = theirs - sum(r.get("opponent_score", 0) or 0 for r in self.round_log.values() if r is not rec)
        record = self._game_record(final)
        note = {"reflection": True, "playbook_version_before": self.playbook_version}
        t0 = time.monotonic()
        try:
            response = self.client.messages.create(
                model=self.MODEL, max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
                        {"type": "text", "text": REFLECTION_PROMPT}],
                messages=[{"role": "user", "content":
                           f"# Your current playbook\n\n{self.playbook}\n\n# The game you just played\n\n{record}"}],
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": REFLECTION_SCHEMA}},
            )
            note.update(latency=round(time.monotonic() - t0, 2), request_id=getattr(response, "_request_id", None),
                        cost=round(call_cost(response.usage), 6))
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
