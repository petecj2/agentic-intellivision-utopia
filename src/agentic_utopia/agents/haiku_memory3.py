"""Step 8b: haiku-memory-3. haiku-memory-2's design on MongoDB Atlas Agent Engine's memory SDK.

Same agent and same kinds of memory as haiku-memory-2, but the memory lives in Agent
Engine (``agent-engine-sdk-memory``; local mode: ``agentengine dev up`` in
agentengine-memory/ runs MongoDB, the memory server and its proxy in Docker), and
the agent sees only what Agent Engine retrieves:

- **Short-term**: every round's question and answer is recorded with ``record_turn``.
  Agent Engine's own background extraction (Claude Haiku 5.5, configured in
  agentengine-memory/project-config.yaml) turns these into semantic, episodic,
  procedural and taxonomic memories of its own.
- **Semantic**: the facts code measures after each game (haiku_memory2.compute_facts),
  saved with ``save_semantic(label=..., upsert=True)``.
- **Episodic**: every round (situation, what was done, what came of it) saved with
  ``save_episode`` after the game.
- **Rules**: Haiku's rules, rewritten by the reflection after each game. Meant for
  procedural memory, but the local HTTP backend can't update a procedure
  (``update_existing`` is "not supported by the HTTP memory backends", and names are
  unique, so a second ``save_procedure`` fails). So they are one semantic memory,
  label ``<scope>.rules``, which ``save_semantic(upsert=True)`` replaces; read with
  ``get_semantic`` at the start of each game and shown in the system prompt.
  Procedural memory stays a retrieval source, for what Agent Engine extracts itself.
- **Retrieval**: each round, ``build_context`` with a description of the situation
  as the query (Voyage embeddings and vector search over semantic, episodic and
  procedural memory, ranked and trimmed to a token budget) replaces haiku-memory-2's
  hand-written similarity formula and its whole-playbook system block.

Code still keeps its raw measurements locally (agent_memory/haiku-memory-3/: the
games ledger and round records it computes facts from, a copy of each version of the
rules, and every context Agent Engine returned), so we can see what it was shown.

Memory is scoped by ``user_id`` (``UTOPIA_AE_USER``, default "haiku-memory-3"): a new
value starts with empty memory. Fact labels and procedure names are unique across the
whole org, not per user (measured: a second user's ``save_semantic`` with the same
label is refused, upsert or not), so both are prefixed with the scope. If Agent Engine can't be reached, the agent still
plays, without memory, and says so in its notes.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from ..config import PROJECT_ROOT
from .base import Observation
from .haiku import call_cost
from .haiku_memory import PLAYBOOK_WORDS, REFLECTION_SCHEMA, ledger_table
from .haiku_memory2 import NO_RULES, REFLECTION_PROMPT, HaikuMemory2, compute_facts, describe_round, facts_table
from .haiku_prompt import SYSTEM_PROMPT

BASE_URL = os.environ.get("AGENTIC_MEMORY_BASE_URL", "http://localhost:55002")
#: The memory scope (Agent Engine user_id); UTOPIA_AE_USER overrides each agent's default.
USER = os.environ.get("UTOPIA_AE_USER")
CONTEXT_TOKENS = 1500
SOURCES = {"semantic", "episodic", "procedural"}
#: Agent Engine's vector indexes take a few seconds to show new writes.
INDEX_WAIT = 10.0


def situation(obs: Observation, f: dict) -> str:
    """The round's situation as a search query."""
    gap = f["gap"]
    standing = "level" if gap == 0 else f"{abs(gap)} {'ahead' if gap > 0 else 'behind'}"
    return (f"Round {obs.round} of {obs.rounds_total}: {f['houses']} houses, {f['food']} food items, "
            f"{f['factories']} factories, {obs.me.gold} gold, {standing}; opponent {f['opp_houses']} houses. "
            "What should I buy, save or fish this round?")


class HaikuMemory3(HaikuMemory2):
    """haiku-memory-2 with its memory in Atlas Agent Engine (local mode)."""

    name = "haiku-memory-3"
    #: The agent's memory scope in Agent Engine, and its local folder (agent_memory/<name>).
    default_user = "haiku-memory-3"

    def __init__(self, client=None, memory_dir: Path | None = None, memory=None) -> None:
        env_dir = os.environ.get(f"UTOPIA_{self.name.upper().replace('-', '_')}_DIR")
        super().__init__(client, memory_dir or env_dir or PROJECT_ROOT / "agent_memory" / self.name)
        self._memory = memory   # an agent_engine_sdk_memory.Memory; injected in tests

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.game = len(self._load_ledger()) + 1
        self.session = None
        self.memory_errors: list[str] = []
        try:
            from agent_engine_sdk_memory import Memory, MemoryRequestContext  # the agentengine extra

            memory = self._memory or Memory(base_url=BASE_URL)
            # Session IDs must be unique across scopes: the server keeps each session's turn
            # counter by org and session ID only, and reusing "game-1-seed500-L" in another
            # scope stopped snapshots (and so extraction) from ever being made.
            sid = f"{self.scope}-game-{self.game}-seed{seed}-{side}-{uuid.uuid4().hex[:8]}"
            self.session = memory.bind(MemoryRequestContext(user_id=self.scope, session_id=sid))
        except Exception as exc:  # no SDK or no server: play without memory
            self.memory_errors.append(f"connect: {type(exc).__name__}: {exc}")
        self.playbook = self._current_rules()

    @property
    def scope(self) -> str:
        return USER or self.default_user

    def label(self, name: str) -> str:
        return f"{self.scope}.{name}"

    def _ae(self, what: str, call):
        """One Agent Engine call; a failure is logged and the game goes on."""
        if self.session is None:
            return None
        try:
            return call()
        except Exception as exc:
            self.memory_errors.append(f"{what}: {type(exc).__name__}: {exc}"[:300])
            return None

    # -- what the model sees ---------------------------------------------------------

    def _load_playbook(self) -> str:  # the rules are in Agent Engine: fetched once bound (reset)
        return NO_RULES

    def _system(self) -> list[dict]:
        return [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": f"# Your rules (from your memory, written by you after earlier games)\n\n{self.playbook}",
                 "cache_control": {"type": "ephemeral"}}]

    def _round_context(self, obs: Observation) -> str:
        query = situation(obs, self._round_features(obs))
        t0 = time.monotonic()
        ctx = self._ae("build_context", lambda: self.session.build_context(
            query, enabled_sources=SOURCES, max_tokens=CONTEXT_TOKENS))
        text = ctx.formatted_context if ctx is not None else ""
        text = text if isinstance(text, str) else json.dumps(text)
        log = {"game": self.game, "round": obs.round, "query": query, "latency": round(time.monotonic() - t0, 3),
               "counts": getattr(getattr(ctx, "metadata", None), "memory_counts", None), "context": text}
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        with (self.memory_dir / "contexts.jsonl").open("a") as f:
            f.write(json.dumps(log) + "\n")
        if not text.strip():
            return ""
        return ("\n\nMEMORY: what Agent Engine retrieved from your earlier games for this situation "
                "(facts, past rounds and your rules):\n" + text)

    def _decide(self, obs: Observation) -> dict:
        n = len(self.conversation)
        note = super()._decide(obs)
        for msg in self.conversation[n:]:  # this round's question and answer, for extraction
            content = msg["content"]
            if not isinstance(content, str):
                content = next((b.text for b in content if getattr(b, "type", "") == "text"), "")
            self._ae("record_turn", lambda m=msg, c=content: self.session.record_turn(
                role=m["role"], content=c, metadata={"game": self.game, "round": obs.round}))
        return note

    # -- after the game ----------------------------------------------------------------

    def _current_rules(self) -> str:
        mem = self._ae("get_semantic", lambda: self.session.get_semantic(self.label("rules")))
        content = mem.get("content") if isinstance(mem, dict) else getattr(mem, "content", None)
        return content or NO_RULES

    def finish(self, final: dict) -> None:
        if not self.round_log:
            return
        self._close_final_round(final)
        record = self._game_record(final)
        summary = self._game_summary(final)
        games = self._load_ledger() + [summary]
        self._append_ledger(summary)
        episodes = self._episodes(summary["game"], summary["margin"])
        with (self.memory_dir / "rounds.jsonl").open("a") as f:
            f.writelines(json.dumps(e) + "\n" for e in episodes)
        self.facts = compute_facts(games, self.past_rounds + episodes)
        (self.memory_dir / "facts.json").write_text(json.dumps(self.facts, indent=1) + "\n")

        # Into Agent Engine: every round as an episode, every fact by label.
        for e in episodes:
            if e.get("score") is None:
                continue
            title = f"Game {e['game']}, round {e['round']} of {e['rounds_total']}: bought {e['bought'] or 'nothing'}"
            self._ae("save_episode", lambda e=e, title=title: self.session.save_episode(
                title=title, content=describe_round(e), tags=["round"],
                metadata={"game": e["game"], "round": e["round"], "margin": e["game_margin"]}))
        for label, fact in self.facts.items():
            self._ae("save_semantic", lambda label=label, fact=fact: self.session.save_semantic(
                label=self.label(label), text=f"{label}: {fact['value']} (evidence: {fact['evidence']})", upsert=True))

        rules_before = self._current_rules()
        note = {"reflection": True, "playbook_version_before": self.playbook_version}
        t0 = time.monotonic()
        try:
            response = self.client.messages.create(
                model=self.MODEL, max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
                        {"type": "text", "text": REFLECTION_PROMPT}],
                messages=[{"role": "user", "content":
                           f"# Facts measured from all your games (exact)\n\n{facts_table(self.facts)}\n\n"
                           f"# Every game, one line each\n\n{ledger_table(games)}\n\n"
                           f"# Your current rules\n\n{rules_before}\n\n"
                           f"# Your recent changes to the rules\n\n{self._recent_changes()}\n\n"
                           f"# The game you just played\n\n{record}"}],
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": REFLECTION_SCHEMA}},
            )
            note.update(latency=round(time.monotonic() - t0, 2), request_id=getattr(response, "_request_id", None),
                        cost=round(call_cost(response.usage), 6))
            text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
            out = json.loads(text)
            rules = str(out["playbook"]).strip()
            if len(rules.split()) > PLAYBOOK_WORDS * 1.3:
                rules = " ".join(rules.split()[: int(PLAYBOOK_WORDS * 1.3)]) + "\n\n(trimmed)"
            saved = self._ae("save_rules", lambda: self.session.save_semantic(
                label=self.label("rules"), text=rules, upsert=True))
            note["rules_saved"] = saved is not None
            self._save(rules, str(out.get("changes", "")), final)  # the local copy, for reading and diffing
            note.update(playbook_version_after=self.playbook_version, changes=out.get("changes", ""))
        except Exception as exc:
            note["error"] = f"{type(exc).__name__}: {exc}"
        note["memory_errors"] = self.memory_errors[:20]
        self.spent += note.get("cost", 0.0)
        self.notes.append(note)
        if self.session is not None:
            time.sleep(INDEX_WAIT)  # so the next game's first round can find this game's memories


class HaikuMemory3a(HaikuMemory3):
    """haiku-memory-3, with Agent Engine left to link decisions to their consequences.

    The game conversation used to end at the final round's plan, so Agent Engine's
    extracted episodes said "outcome not stated". This variant ends every game with a
    result turn: the final score and, round by round, what the island had, bought,
    fished and scored against the opponent, answered by Haiku's reflection on the game
    (a snapshot only takes whole user/assistant exchanges). Linking a decision to what
    followed is then up to Agent Engine's extraction, on its default prompts (custom
    ones are not applied by the local server). Code adds no analysis.
    """

    name = "haiku-memory-3a"
    default_user = "haiku-memory-3a"

    def result_turn(self, final: dict) -> str:
        me = final.get(self.side, 0)
        them = final.get("R" if self.side == "L" else "L", 0)
        verdict = f"you won by {me - them}" if me > them else f"you lost by {them - me}" if me < them else "a draw"
        lines = [f"GAME OVER. Final score: you {me}, opponent {them} ({verdict}).", "", "What happened, round by round:"]
        for r in sorted(self.round_log):
            rec = self.round_log[r]
            fished = rec.get("fished_frames", 0) >= 5 * 60
            gold = rec.get("fishing_gold")
            fishing = (f"fished (earned {gold} gold)" if gold is not None else "fished") if fished else "did not fish"
            lines.append(f"- Round {r}: started with {rec['gold_start']} gold, {rec.get('houses', '?')} houses, "
                         f"{rec.get('food', '?')} food items; bought {rec['bought'] or 'nothing'}; {fishing}"
                         f"{'; boat lost' if rec.get('boat_lost') else ''}; scored {rec.get('score', '?')} "
                         f"vs the opponent's {rec.get('opponent_score', '?')}.")
        return "\n".join(lines)

    def finish(self, final: dict) -> None:
        if not self.round_log:
            return super().finish(final)
        self._close_final_round(final)
        self._ae("record_turn", lambda: self.session.record_turn(
            role="user", content=self.result_turn(final), metadata={"game": self.game, "result": True}))
        super().finish(final)
        # Answer it: a snapshot only takes whole user/assistant exchanges (measured: a trailing
        # user turn was left out of the game's snapshot), and Haiku's own reflection on the
        # game is more for the extraction to link decisions to outcomes with.
        note = self.notes[-1] if self.notes and self.notes[-1].get("reflection") else {}
        reply = note.get("changes") or "Noted the result."
        self._ae("record_turn", lambda: self.session.record_turn(
            role="assistant", content=f"Looking back on this game: {reply}", metadata={"game": self.game, "result": True}))
