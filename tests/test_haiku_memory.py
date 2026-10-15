"""Haiku with memory, offline (fake client): the game as one conversation, and the playbook."""

import json
from types import SimpleNamespace

from agentic_utopia.agents.base import Observation
from agentic_utopia.agents.haiku_memory import EMPTY_PLAYBOOK, HaikuMemory
from agentic_utopia.motor.commands import Build

from test_agents import state


def usage():
    return SimpleNamespace(input_tokens=500, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=3000)


class Client:
    """Answers round requests with a plan, and the reflection with a playbook."""

    def __init__(self, fail_reflection=False):
        self.requests, self.fail_reflection = [], fail_reflection
        self.messages = self

    def create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw, default=lambda o: "<sdk object>")))
        reflecting = "playbook" in json.dumps(kw.get("output_config", {}))
        if reflecting and self.fail_reflection:
            raise RuntimeError("reflection failed")
        body = ({"playbook": "## Fishing\n- My fishing earned little: build first.", "changes": "Fishing downgraded."}
                if reflecting else {"buy": ["crops"], "rebels": 0, "fish": False, "reason": "food"})
        return SimpleNamespace(stop_reason="end_turn", usage=usage(), _request_id="req_x",
                               content=[SimpleNamespace(type="text", text=json.dumps(body))])


def obs(rnd, gold=100, score=0, opp=0):
    st = state(gold=gold)
    st.players["L"].__class__  # Player is frozen; rebuild with scores
    from dataclasses import replace
    st = replace(st, players={"L": replace(st.players["L"], last_score=score, total_score=score * (rnd - 1)),
                              "R": replace(st.players["R"], last_score=opp, total_score=opp * (rnd - 1))})
    return Observation(1000 * rnd, "L", rnd, 3, 30, 28, st)


def agent(client, tmp_path):
    a = HaikuMemory(client=client, memory_dir=tmp_path)
    a.reset("L", 3, 30, 400)
    a.set_mechanism("block")
    return a


def play_three_rounds(a):
    for rnd, (score, opp) in enumerate([(0, 0), (40, 35), (45, 50)], start=1):
        o = obs(rnd, score=score, opp=opp)
        cmd = a.act(o)
        if isinstance(cmd, Build):
            cmd.status = "succeeded"
            a.on_result(cmd)
        a.act(o)


def test_the_game_is_one_growing_conversation(tmp_path):
    c = Client()
    a = agent(c, tmp_path)
    play_three_rounds(a)
    sizes = [len(r["messages"]) for r in c.requests]
    assert sizes == [1, 3, 5]  # user / user,assistant,user / ...
    assert [m["role"] for m in c.requests[-1]["messages"]] == ["user", "assistant", "user", "assistant", "user"]


def test_the_playbook_is_a_second_cached_system_block(tmp_path):
    (tmp_path / "playbook.md").write_text("- Save for the second house.\n")
    c = Client()
    a = agent(c, tmp_path)
    a.act(obs(1))
    system = c.requests[0]["system"]
    assert len(system) == 2 and "Save for the second house" in system[1]["text"]
    assert all(b["cache_control"] == {"type": "ephemeral"} for b in system)


def test_reflection_rewrites_the_playbook_and_keeps_history(tmp_path):
    c = Client()
    a = agent(c, tmp_path)
    assert a.playbook == EMPTY_PLAYBOOK
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    assert "My fishing earned little" in (tmp_path / "playbook.md").read_text()
    assert (tmp_path / "history" / "v001.md").exists()
    assert "Fishing downgraded" in (tmp_path / "changes.md").read_text()
    record = c.requests[-1]["messages"][0]["content"]
    assert "Final score: you 130, opponent 120 (you won by 10)" in record
    assert "| 2 |" in record and "Fishing gold" in record
    assert a.notes[-1]["reflection"] and a.notes[-1]["playbook_version_after"] == 1


def test_a_failed_reflection_keeps_the_old_playbook(tmp_path):
    (tmp_path / "playbook.md").write_text("- Old lesson.\n")
    a = agent(Client(fail_reflection=True), tmp_path)
    play_three_rounds(a)
    a.finish({"L": 100, "R": 120})
    assert (tmp_path / "playbook.md").read_text() == "- Old lesson.\n"
    assert "error" in a.notes[-1]


def test_the_ledger_carries_evidence_across_games(tmp_path):
    c = Client()
    for final in ({"L": 130, "R": 120}, {"L": 100, "R": 125}):
        a = agent(c, tmp_path)
        play_three_rounds(a)
        a.finish(final)
    rows = [json.loads(line) for line in (tmp_path / "games.jsonl").read_text().splitlines()]
    assert [r["game"] for r in rows] == [1, 2] and [r["margin"] for r in rows] == [10, -25]
    assert rows[1]["playbook_version"] == 1 and rows[0]["seat"] == "left"
    record = c.requests[-1]["messages"][0]["content"]
    assert "# Every game you have played with this playbook" in record
    assert "Totals over 2 games: won 1, lost 1; mean margin -7.5." in record
    assert "- v1 (" in record  # its own recent change log, to see flip-flops
    assert "Weigh all your games" in c.requests[-1]["system"][1]["text"]


def test_a_failed_reflection_still_records_the_game(tmp_path):
    a = agent(Client(fail_reflection=True), tmp_path)
    play_three_rounds(a)
    a.finish({"L": 100, "R": 120})
    assert json.loads((tmp_path / "games.jsonl").read_text())["margin"] == -20
