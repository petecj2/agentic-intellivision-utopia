"""The Haiku strategist, offline: a fake client stands in for the API (no calls, no cost)."""

import json
import threading
from types import SimpleNamespace

import pytest

from agentic_utopia.agents.base import Observation, player_view
from agentic_utopia.agents.haiku import MODEL, HaikuStrategist, call_cost, round_message
from agentic_utopia.agents.haiku_prompt import PLAN_SCHEMA, SYSTEM_PROMPT
from agentic_utopia.game.rules import HARBOUR
from agentic_utopia.game.state import Boat
from agentic_utopia.motor.commands import Build, BuyRebels, Launch, TakeBoat

from test_agents import state


def usage(inp=900, out=400, write=0, read=4500):
    return SimpleNamespace(input_tokens=inp, output_tokens=out, cache_creation_input_tokens=write,
                           cache_read_input_tokens=read)


def reply(plan, stop="end_turn"):
    text = plan if isinstance(plan, str) else json.dumps(plan)
    return SimpleNamespace(stop_reason=stop, usage=usage(), _request_id="req_test123",
                           content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)])


class FakeClient:
    def __init__(self, answer=None, error=None, gate=None):
        self.answer, self.error, self.gate, self.requests = answer, error, gate, []
        self.messages = self

    def create(self, **kw):
        self.requests.append(kw)
        if self.gate is not None:
            self.gate.wait(5)
        if self.error:
            raise self.error
        return self.answer


def obs(st, timer=28, rnd=1):
    return Observation(1000, "L", rnd, 10, 30, timer, st)


def agent(client, realtime=False):
    a = HaikuStrategist(client=client)
    a.reset("L", 10, 30, 400)
    a.set_mechanism("realtime" if realtime else "block")
    return a


def test_request_uses_haiku_cached_rules_structured_output():
    c = FakeClient(reply({"buy": ["crops"], "rebels": 0, "fish": False, "reason": "food first"}))
    a = agent(c)
    a.act(obs(state()))
    req = c.requests[0]
    assert req["model"] == MODEL == "claude-haiku-5-5"
    assert req["system"][0]["text"] == SYSTEM_PROMPT and req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert req["output_config"]["format"] == {"type": "json_schema", "schema": PLAN_SCHEMA}
    assert "thinking" not in req  # Haiku 5.5: adaptive by default


def test_the_plan_is_carried_out_in_order_then_rebels():
    c = FakeClient(reply({"buy": ["housing", "crops"], "rebels": 1, "fish": False, "reason": "x"}))
    a = agent(c)
    st = state(gold=200)
    first = a.act(obs(st))
    assert isinstance(first, Build) and first.item == "housing"
    assert isinstance(a.act(obs(st)), Build)
    assert isinstance(a.act(obs(st)), BuyRebels)
    assert a.act(obs(st)) is None
    note = a.notes[-1]
    assert note["reason"] == "x" and note["executed"] == ["housing", "crops", "rebels"]
    assert note["cost"] == pytest.approx(call_cost(usage()))
    assert note["request_id"] == "req_test123"


def test_fishing_takes_the_boat_out():
    c = FakeClient(reply({"buy": [], "rebels": 0, "fish": True, "reason": "fish"}))
    a = agent(c)
    st = state(boats=[Boat("L", "fishing_boat", *HARBOUR["L"])])
    assert isinstance(a.act(obs(st)), TakeBoat)


@pytest.mark.parametrize("client", [FakeClient(error=RuntimeError("network down")),
                                    FakeClient(reply("{}", stop="refusal")),
                                    FakeClient(reply("not json"))])
def test_a_failed_call_falls_back_to_the_planner(client):
    a = agent(client)
    cmd = a.act(obs(state()))
    assert "fallback" in a.notes[-1]
    assert isinstance(cmd, (Build, Launch))  # the planner's first suggestion


def test_unknown_items_are_dropped_and_rebels_clamped():
    c = FakeClient(reply({"buy": ["castle", "crops"], "rebels": 5, "fish": False, "reason": "x"}))
    a = agent(c)
    a.act(obs(state()))
    assert a.notes[-1]["plan"]["buy"] == ["crops"] and a.notes[-1]["plan"]["rebels"] == 2


def test_realtime_does_nothing_until_the_answer_arrives():
    gate = threading.Event()
    c = FakeClient(reply({"buy": ["crops"], "rebels": 0, "fish": False, "reason": "x"}), gate=gate)
    a = agent(c, realtime=True)
    st = state()
    assert a.act(obs(st)) is None
    gate.set()
    a.future.result(5)
    assert isinstance(a.act(obs(st)), Build)


def test_round_message_shows_the_planner_and_hides_the_opponents_score():
    st = player_view(state(gold=77), "L")
    text = round_message(obs(st, rnd=3), ("housing", "crops"), 528, 45, [])
    assert "Round 3 of 10" in text and "gold 77" in text and "census hidden" in text and "total score" in text
    assert "buy ['housing', 'crops']" in text and "528" in text


def test_next_round_records_what_the_last_plan_did():
    c = FakeClient(reply({"buy": ["crops"], "rebels": 0, "fish": False, "reason": "x"}))
    a = agent(c)
    st = state()
    a.act(obs(st, rnd=1))
    a.act(obs(st, rnd=1))
    a.act(obs(st, rnd=2))
    assert a.notes[0]["bought"] == ["crops"] and "score_after" in a.notes[0]


def slow_planner(monkeypatch, seconds):
    """The planner taking longer than the Haiku timeout, as in the last 12 rounds of a 30-round game."""
    import time
    from agentic_utopia.agents import planner as P

    real = P.sim_from  # once per decision (plan_round itself recurses)

    def slow(*args, **kw):
        time.sleep(seconds)
        return real(*args, **kw)

    monkeypatch.setattr(P, "sim_from", slow)


def test_lockstep_waits_for_a_slow_planner_instead_of_buying_nothing(monkeypatch):
    slow_planner(monkeypatch, 0.3)
    c = FakeClient(reply({"buy": ["crops"], "rebels": 0, "fish": False, "reason": "x"}))
    a = agent(c)
    a.DECIDE_TIMEOUT = 0.05
    cmd = a.act(obs(state()))
    assert "fallback" not in a.notes[-1] and isinstance(cmd, Build) and cmd.item == "crops"


def test_realtime_timeout_counts_only_the_haiku_call(monkeypatch):
    import time

    slow_planner(monkeypatch, 0.3)
    c = FakeClient(reply({"buy": ["crops"], "rebels": 0, "fish": False, "reason": "x"}))
    a = agent(c, realtime=True)
    a.DECIDE_TIMEOUT = 0.2
    st = state()
    assert a.act(obs(st)) is None
    time.sleep(0.25)                     # past the timeout, but still planning: keep waiting
    assert a.act(obs(st)) is None or a.future is None
    a.future and a.future.result(5)
    assert a.act(obs(st)) is not None and "fallback" not in a.notes[-1]


def test_realtime_timeout_falls_back_to_the_planners_plan_not_nothing():
    import time

    gate = threading.Event()             # Haiku never answers in time
    c = FakeClient(reply({"buy": ["crops"], "rebels": 0, "fish": False, "reason": "x"}), gate=gate)
    a = agent(c, realtime=True)
    a.DECIDE_TIMEOUT = 0.1
    st = state()
    assert a.act(obs(st)) is None
    while a.asked_at is None:
        time.sleep(0.01)
    time.sleep(0.15)
    cmd = a.act(obs(st))
    gate.set()
    note = a.notes[-1]
    assert note["fallback"] == "timed out waiting for Haiku" and note["suggestion"]
    assert isinstance(cmd, (Build, Launch))


def test_fish_advisor_agents_get_code_planner_fish_advice_and_their_own_prompt():
    from agentic_utopia.agents.haiku import HaikuFishAdvisor
    from agentic_utopia.agents.haiku_prompt import SYSTEM_PROMPT_FISH_ADVISOR

    c = FakeClient(reply({"buy": [], "rebels": 0, "fish": False, "reason": "x"}))
    plain, fa = agent(c), HaikuFishAdvisor(client=c)
    fa.reset("L", 10, 30, 400)
    fa.set_mechanism("block")
    assert "fishing_boat" not in plain._plan_advice(obs(state()))[0]
    assert "fishing_boat" in fa._plan_advice(obs(state()))[0]  # code-planner-fish opens with a boat
    fa.act(obs(state()))
    assert c.requests[-1]["system"][0]["text"] == SYSTEM_PROMPT_FISH_ADVISOR
    assert "one edge over the code planner" not in SYSTEM_PROMPT_FISH_ADVISOR


def test_memory_fish_advisor_keeps_its_own_memory_folder():
    from agentic_utopia.agents.haiku_memory2 import MEMORY_DIR, HaikuMemory2FishAdvisor

    a = HaikuMemory2FishAdvisor(client=FakeClient())
    assert a.FISH_ADVISOR and a.memory_dir != MEMORY_DIR and a.memory_dir.name == "haiku-memory-2-fa"
