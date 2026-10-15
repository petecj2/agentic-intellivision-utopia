"""The step 8a agent wire protocol and the external-agent adapter."""

import json
import socket
import threading

import pytest

from agentic_utopia.agents import wire
from agentic_utopia.agents.base import Observation
from agentic_utopia.agents.external import ExternalAgent
from agentic_utopia.game import memory_map as mm
from agentic_utopia.game.state import Boat, GameState, MovingObject, Player, Square
from agentic_utopia.motor import commands as mc


def observation():
    counts = {n: 0 for n in mm.ITEMS.values()}
    players = {"L": Player("L", 77, 1033, 48, 48, dict(counts, housing=1), None),
               "R": Player("R", 20, 1036, 35, 35, dict(counts), "school")}
    islands = {s: [Square(r, c, "crops" if (r, c) == (5, 2) else "empty") for r, c in mm.ISLAND_SQUARES[i]]
               for i, s in enumerate("LR")}
    cur = MovingObject(2, "cursor", 42, 78, 42 << 8, 78 << 8)
    objs = [cur, MovingObject(6, "fish", 10, 20, 10 << 8, 20 << 8)]
    st = GameState(players, islands, [Boat("L", "fishing_boat", 6, 2)], objs, {"L": cur, "R": None})
    return Observation(1234, "L", 3, 10, 30, 17, st)


def test_observation_round_trips_through_json():
    obs = observation()
    back = wire.to_observation(json.loads(json.dumps(wire.observation(obs, 9))))
    assert back.state.players == obs.state.players
    assert back.state.islands == obs.state.islands
    assert back.state.boats == obs.state.boats
    assert back.state.cursors["L"] == obs.state.cursors["L"]
    assert (back.frame, back.round, back.timer) == (1234, 3, 17)


@pytest.mark.parametrize("cmd", [
    mc.Build("L", item="housing", square=(5, 2)), mc.Launch("L", kind="pt_boat"), mc.BuyRebels("L"),
    mc.TakeBoat("L", cell=(6, 2)), mc.TakeBoat("L"), mc.Anchor("L"), mc.SteerTo("L", x=40, y=60),
])
def test_commands_round_trip(cmd):
    back, wait = wire.command_from_wire("L", wire.command_to_wire(cmd), frame=0)
    assert type(back) is type(cmd) and back.describe() == cmd.describe() and wait == 0


def test_wait_and_chase_fish():
    assert wire.command_from_wire("L", {"cmd": "wait", "frames": 12}, 0) == (None, 12)
    cmd, _ = wire.command_from_wire("L", {"cmd": "chase_fish", "seconds": 0.05}, 0)
    st = observation().state
    assert [cmd.stop(st) for _ in range(3)] == [False, False, True]  # 3 frames
    cmd, _ = wire.command_from_wire("L", {"cmd": "chase_fish", "until_gold": 77}, 0)
    assert cmd.stop(st)


@pytest.mark.parametrize("bad", [{"cmd": "dance"}, {"cmd": "build", "item": "housing"}, {"cmd": "steer", "x": "left"}])
def test_bad_commands_are_wire_errors(bad):
    with pytest.raises(wire.WireError):
        wire.command_from_wire("L", bad, 0)


def peer(script):
    """An ExternalAgent wired to a fake agent that answers each observe with script(msg)."""
    host_end, agent_end = socket.socketpair()
    stream = agent_end.makefile("rw", encoding="utf-8")

    def run():
        for line in stream:
            msg = json.loads(line)
            if msg["type"] == "observe":
                reply = script(msg)
                if reply == "hang up":
                    agent_end.close()
                    return
                if reply is not None:
                    stream.write(reply if isinstance(reply, str) else json.dumps(reply) + "\n")
                    stream.flush()

    threading.Thread(target=run, daemon=True).start()
    agent = ExternalAgent(host_end, "cmd:test", decide_timeout=2.0)
    agent.reset("L", 10, 30, 400)
    return agent


def test_lockstep_waits_for_the_answer():
    agent = peer(lambda m: {"type": "command", "id": m["id"], "cmd": "build", "item": "crops", "square": [5, 2]})
    cmd = agent.act(observation())
    assert isinstance(cmd, mc.Build) and cmd.item == "crops"


def test_a_wait_reply_holds_further_questions():
    agent = peer(lambda m: {"type": "command", "id": m["id"], "cmd": "wait", "frames": 50})
    obs = observation()
    assert agent.act(obs) is None and agent._wait_until == obs.frame + 50


def test_a_malformed_reply_is_a_violation_not_a_crash():
    agent = peer(lambda m: "this is not json\n" + json.dumps({"type": "command", "id": m["id"], "cmd": "dance"}) + "\n")
    assert agent.act(observation()) is None
    assert any("not JSON" in v for v in agent.violations) and any("dance" in v for v in agent.violations)


def test_an_agent_that_hangs_up_goes_quiet():
    agent = peer(lambda m: "hang up")
    assert agent.act(observation()) is None and agent.closed
    assert agent.act(observation()) is None


def test_realtime_doesnt_wait():
    gate = threading.Event()

    def slow(m):
        gate.wait(2)
        return {"type": "command", "id": m["id"], "cmd": "anchor"}

    agent = peer(slow)
    agent.set_mechanism("realtime")
    assert agent.act(observation()) is None  # asked; no answer yet; game goes on
    gate.set()
    import time
    for _ in range(50):
        cmd = agent.act(observation())
        if cmd is not None:
            break
        time.sleep(0.02)
    assert isinstance(cmd, mc.Anchor)
