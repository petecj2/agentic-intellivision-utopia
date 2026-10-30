"""Step 8b: an LLM strategist. Claude Haiku 5.5 decides each round's plan.

Once per round (at its start) the strategist summarises what it can see, adds the
planner's suggestion (agents/planner.py), and asks Claude Haiku 5.5 for this round's
plan: what to buy, how many rebels to send, and whether to fish. The plan comes back
as JSON (structured outputs) and is carried out by the same motor commands every
other agent uses. The long rules prompt (haiku_prompt.py) is cached, so after the
first round only the round's state is paid at full price.

Timing is real: the decision runs in a background thread. In realtime the seat does
nothing until the answer arrives, so slow thinking costs game time; in lockstep the
game waits for the whole decision, however long. If the call fails (error, refusal,
unusable answer, or in realtime no answer within DECIDE_TIMEOUT of asking Haiku) the
seat falls back to the planner's suggestion for that round, and says so in its notes.

The planner's suggestion is worked out first and kept (``advice``), and the timeout
counts only the Haiku call: in the last 12 rounds of a 30-round game the planner
alone can take longer than the timeout, which used to fall back to an empty plan and
buy nothing for nine rounds (step 8b, the first 30x60 game).

Every decision is logged in ``notes`` (reason, plan, latency, tokens, cost), which
the match records under ``agent_notes``.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace

from ..game.rules import COSTS
from ..motor.commands import Anchor, ChaseFish, TakeBoat
from . import planner as P
from .base import Agent, Observation
from .baselines import LATE, harbour_free, purchase
from .haiku_prompt import PLAN_SCHEMA, SYSTEM_PROMPT, SYSTEM_PROMPT_FISH_ADVISOR

MODEL = "claude-haiku-5-5"
#: Dollars per million tokens (Claude API, prompts under 100K tokens; 5-minute cache writes).
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.20},
}
PRICE = PRICES[MODEL]
ITEMS = ("housing", "crops", "fishing_boat", "factory", "school", "hospital", "fort")


def call_cost(usage, model: str = MODEL) -> float:
    """Dollars for one response's usage on ``model`` (a local model costs nothing; OpenRouter
    reports its own cost, agents/openrouter.py)."""
    if getattr(usage, "cost", None) is not None:
        return float(usage.cost)
    price = PRICES.get(model)
    if price is None:
        return 0.0
    get = lambda k: getattr(usage, k, 0) or 0  # noqa: E731
    return (get("input_tokens") * price["input"] + get("output_tokens") * price["output"]
            + get("cache_creation_input_tokens") * price["cache_write"]
            + get("cache_read_input_tokens") * price["cache_read"]) / 1e6


def _island_line(obs: Observation, side: str) -> tuple[str, bool]:
    st = obs.state
    on: dict[str, int] = {}
    for sq in st.islands[side]:
        on[sq.contents] = on.get(sq.contents, 0) + 1
    boat = any(b.owner == side and b.kind == "fishing_boat" for b in st.boats)
    cur = st.cursors.get(side)
    boat = boat or (cur is not None and cur.kind == "fishing_boat")
    parts = [f"{k} {on.get(k, 0)}" for k in ("housing", "crops", "factory", "school", "hospital", "fort", "rebels")]
    return ", ".join(parts) + f", empty {on.get('empty', 0)}", boat


def round_message(obs: Observation, suggestion: tuple[str, ...], predicted_total: int,
                  score_if_nothing: int, history: list[dict]) -> str:
    """The round's state, as the strategist sees it (player's-eye view by default)."""
    me, them = obs.me, obs.opponent
    other = "R" if obs.side == "L" else "L"
    my_island, my_boat = _island_line(obs, obs.side)
    their_island, their_boat = _island_line(obs, other)
    lines = [
        f"Round {obs.round} of {obs.rounds_total} ({obs.seconds_per_round}-second rounds); "
        f"{obs.rounds_total - obs.round} more after this one. Seconds left in this round: {obs.timer}.",
        "",
        f"YOU ({'left' if obs.side == 'L' else 'right'} island): gold {me.gold}, census {me.census:,}, "
        f"last round's score {me.last_score}, total score {me.total_score}.",
        f"Your island: {my_island}. Fishing boat: {'yes' if my_boat else 'no'}"
        f"{'' if my_boat or harbour_free(obs) else ' (harbour blocked)'}.",
        f"If you buy nothing this round, this round's score will be about {score_if_nothing}.",
        "",
        f"OPPONENT ({'right' if obs.side == 'L' else 'left'} island): gold {them.gold}, "
        f"last round's score {them.last_score}, total score {them.total_score}"
        + (f", census {them.census:,}" if them.census is not None else "; census hidden") + ".",
        f"Their island: {their_island}. Fishing boat: {'yes' if their_boat else 'no'}.",
        "",
        f"CODE PLANNER'S SUGGESTION for this round: buy {list(suggestion) or 'nothing (save)'}; "
        f"predicted final total if you follow its plan: {predicted_total:,}.",
    ]
    if history:
        lines.append("")
        lines.append("YOUR LAST ROUNDS:")
        for h in history[-4:]:
            lines.append(f"- Round {h['round']}: bought {h['bought'] or 'nothing'}"
                         f"{', sent ' + str(h['rebels']) + ' rebels' if h['rebels'] else ''}"
                         f"{', fished' if h['fish'] else ''}; you then scored {h['score_after']}.")
    lines.append("")
    lines.append("Give this round's plan.")
    return "\n".join(lines)


class HaikuStrategist(Agent):
    """LLM strategist: Claude Haiku 5.5 picks each round's purchases, rebels and fishing,
    with the planner's suggestion as advice."""

    name = "haiku"
    MODEL = MODEL
    EFFORT = "medium"           # Claude Haiku 5.5's default
    MAX_TOKENS = 6000           # adaptive thinking + a short JSON answer
    DECIDE_TIMEOUT = 25.0       # seconds of waiting for Haiku (realtime only); then the planner's plan
    API_TIMEOUT = 120.0         # seconds per API attempt (the SDK retries twice), in any mode
    #: Advised by code-planner-fish (plans with fishing gold) instead of the code-planner.
    #: The "-fa" agents set it (PLAN.md section 11); the originals stay as they were.
    FISH_ADVISOR = False

    @property
    def system_prompt(self) -> str:
        return SYSTEM_PROMPT_FISH_ADVISOR if self.FISH_ADVISOR else SYSTEM_PROMPT

    def __init__(self, client=None) -> None:
        self._client = client   # injected in tests; created lazily otherwise

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self.blocking = True
        self.notes: list[dict] = []
        self.queue: list = []
        self.planned_round: int | None = None
        self.future: Future | None = None
        self.started: float = 0.0
        self.pending_note: dict | None = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="haiku")
        self.spent = 0.0
        self.advice: dict | None = None        # this round's planner suggestion, once worked out
        self.asked_at: float | None = None     # when this round's Haiku call started

    def set_mechanism(self, mechanism: str) -> None:
        self.blocking = mechanism != "realtime"

    @property
    def client(self):
        if self._client is None:
            import anthropic  # the first runtime dependency; only the LLM rung needs it

            # ANTHROPIC_API_KEY, loaded from .env by config. A call that hangs falls back to the
            # planner instead of stalling the game: one took 610 s at the default 10 minutes.
            self._client = anthropic.Anthropic(timeout=self.API_TIMEOUT)
        return self._client

    # -- the decision ----------------------------------------------------------

    def _plan_advice(self, obs: Observation) -> tuple[tuple[str, ...], int, int]:
        """The planner's suggestion for this round, kept in ``advice`` for any fallback."""
        sim = P.sim_from(obs)
        if self.FISH_ADVISOR:
            sim = replace(sim, fish_gold=P.fish_gold_for(obs.seconds_per_round))
        rounds_left = obs.rounds_total - obs.round + 1
        depth = P.Planner.DEPTH if rounds_left <= P.Planner.DEEP_WITHIN else 1
        suggestion, predicted = P.plan_round(sim, rounds_left, depth=depth)
        self.advice = {"round": obs.round, "suggestion": list(suggestion),
                       "predicted_total": obs.me.total_score + predicted}
        return suggestion, predicted, P.score_and_next(sim)[0]

    def _fallback_note(self, obs: Observation, why: str) -> dict:
        advice = self.advice if self.advice and self.advice["round"] == obs.round else {}
        return {"round": obs.round, "suggestion": advice.get("suggestion", []), "fallback": why}

    def _decide(self, obs: Observation) -> dict:
        """Runs in the background thread: planner advice, then one Haiku call."""
        suggestion, predicted, score_if_nothing = self._plan_advice(obs)
        history = [n for n in self.notes if "score_after" in n]
        message = round_message(obs, suggestion, obs.me.total_score + predicted, score_if_nothing, history)
        note = {"round": obs.round, "suggestion": list(suggestion), "predicted_total": obs.me.total_score + predicted}
        t0 = self.asked_at = time.monotonic()
        try:
            response = self.client.messages.create(
                model=self.MODEL,
                max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": self.system_prompt, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": message}],
                output_config={"effort": self.EFFORT, "format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
            )
        except Exception as exc:  # network, rate limit, auth...: this round falls back
            note.update(fallback=f"{type(exc).__name__}: {exc}", latency=time.monotonic() - t0,
                        request_id=getattr(getattr(exc, "response", None), "headers", {}).get("request-id"))
            return note
        note["latency"] = round(time.monotonic() - t0, 2)
        # Anthropic's request ID: traces this decision to one API request (console logs, support).
        note["request_id"] = getattr(response, "_request_id", None)
        u = response.usage
        note["usage"] = {k: getattr(u, k, 0) or 0 for k in
                         ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        note["cost"] = round(call_cost(u, self.MODEL), 6)
        if response.stop_reason != "end_turn":
            note["fallback"] = f"stop_reason {response.stop_reason}"
            return note
        text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
        try:
            plan = json.loads(text)
        except json.JSONDecodeError:
            note["fallback"] = f"unparseable answer: {text[:120]!r}"
            return note
        plan["buy"] = [i for i in plan.get("buy", []) if i in ITEMS]
        plan["rebels"] = max(0, min(2, int(plan.get("rebels", 0))))
        plan["fish"] = bool(plan.get("fish", False))
        note["plan"] = plan
        note["reason"] = str(plan.get("reason", ""))[:400]
        return note

    def _queue_plan(self, obs: Observation, note: dict) -> None:
        plan = note.get("plan")
        if plan is None:  # fall back to the planner's suggestion
            plan = {"buy": note["suggestion"], "rebels": 0, "fish": False}
        self.queue += [("buy", item) for item in plan["buy"]]
        self.queue += [("rebels", None)] * plan["rebels"]
        if plan["fish"]:
            self.queue += [("take_boat", None), ("fish", None)]
        note["executed"] = []
        self.notes.append(note)

    # -- each frame the seat is idle ---------------------------------------------

    def act(self, obs: Observation):
        if self.planned_round != obs.round:
            # The previous round has been scored: record what its plan actually did.
            if self.notes and "score_after" not in self.notes[-1]:
                done = self.notes[-1].get("executed", [])
                self.notes[-1].update(score_after=obs.me.last_score,
                                      bought=[e for e in done if e not in ("rebels", "take_boat", "fish")],
                                      rebels=done.count("rebels"), fish="fish" in done)
            self.planned_round = obs.round
            self.queue = []
            self.advice = self.asked_at = None
            self.future = self._pool.submit(self._decide, obs)
            self.started = time.monotonic()
            cur = obs.state.cursors.get(obs.side)
            if cur is not None and cur.kind == "fishing_boat":
                return Anchor(obs.side)  # last round's fishing boat: bring the cursor back first

        if self.future is not None:
            if self.blocking or self.future.done():  # lockstep: the game waits for the whole decision
                try:
                    note = self.future.result()
                except Exception as exc:
                    note = self._fallback_note(obs, f"decision failed: {type(exc).__name__}: {exc}")
            elif self.asked_at is not None and time.monotonic() - self.asked_at > self.DECIDE_TIMEOUT:
                note = self._fallback_note(obs, "timed out waiting for Haiku")
            else:
                return None  # still planning or thinking: real time passes
            self.future = None
            self.spent += note.get("cost", 0.0)
            self._queue_plan(obs, note)

        if obs.timer <= LATE:
            return None
        while self.queue:
            kind, item = self.queue.pop(0)
            cmd = None
            if kind == "buy":
                cmd = purchase(obs, item)
            elif kind == "rebels":
                cmd = purchase(obs, "rebels")
            elif kind == "take_boat":
                ours = [b for b in obs.state.boats if b.owner == obs.side and b.kind == "fishing_boat"]
                cmd = TakeBoat(obs.side) if ours else None
            elif kind == "fish":
                cur = obs.state.cursors.get(obs.side)
                if cur is not None and cur.kind == "fishing_boat":
                    budget = max(0, (obs.timer - 4) * 60)
                    seen = [0]

                    def stop(_state, budget=budget, seen=seen):
                        seen[0] += 1
                        return seen[0] >= budget

                    cmd = ChaseFish(obs.side, stop=stop)
            if cmd is not None:
                self.notes[-1]["executed"].append(item if kind == "buy" else kind)
                return cmd
        return None


class HaikuFishAdvisor(HaikuStrategist):
    """Plain haiku advised by code-planner-fish instead of the code-planner (PLAN.md section 11)."""

    name = "haiku-fa"
    FISH_ADVISOR = True
