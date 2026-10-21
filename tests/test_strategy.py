"""Step S's strategy agents, offline: the ledger, the choosers and the executor's levers."""

import json
import random
from dataclasses import replace
from types import SimpleNamespace

from agentic_utopia.agents import strategy as S
from agentic_utopia.agents.base import Observation
from agentic_utopia.motor.commands import BuyRebels

from test_agents import state


def obs(rnd=1, gold=100, total=0, opp_total=0, rounds=3):
    st = state(gold=gold)
    st = replace(st, players={"L": replace(st.players["L"], total_score=total),
                              "R": replace(st.players["R"], total_score=opp_total)})
    return Observation(1000 * rnd, "L", rnd, rounds, 60, 55, st)


def game(arm, value, seat="left", point=1):
    return {"decisions": [{"point": point, "arm": arm, "value": value, "situation": {"seat": seat}}]}


def test_arm_stats_count_each_arm_by_seat():
    ledger = [game("planner", 10), game("planner", 30, "right"), game("schools", -50)]
    st = S.arm_stats(ledger, 1)
    assert st["planner"] == {"games": 2, "mean": 20.0, "sd": 14.1, "left": 10.0, "right": 30.0}
    assert st["schools"]["games"] == 1 and st["house-first"]["games"] == 0


def test_the_posterior_starts_at_the_look_ahead_and_moves_to_the_ledger():
    stats = S.arm_stats([game("house-first", 100)] * 9, 1)
    post = S.posterior(stats, {"house-first": -50, "planner": 0}, 300.0)
    assert post["house-first"][0] == (1 * -50 + 9 * 100) / 10
    assert post["planner"] == (0.0, 300.0)
    assert S.thompson(post, random.Random(1), greedy=True) == "house-first"


def test_pooled_sigma_waits_for_enough_games():
    assert S.pooled_sigma([game("planner", 0)] * 3, 1) == S.SIGMA[1]
    ledger = [game("planner", v) for v in (0, 100, 0, 100)] + [game("schools", v) for v in (0, 100, 0, 100)]
    assert 50 < S.pooled_sigma(ledger, 1) < 60


def test_the_executor_sends_rebels_with_gold_beyond_the_reserve():
    a = S.StrategyPlayer()
    a.reset("L", 30, 60, seed=1)
    a.strategy = S.Strategy(rebels_per_round=2, rebels_reserve=60)
    assert isinstance(a.after_purchases(obs(rnd=21, gold=100, rounds=30)), BuyRebels)
    assert isinstance(a.after_purchases(obs(rnd=21, gold=100, rounds=30)), BuyRebels)
    assert a.after_purchases(obs(rnd=21, gold=100, rounds=30)) is None      # 2 a round
    assert a.after_purchases(obs(rnd=22, gold=70, rounds=30)) is None       # 70 - 15 < 60


def play_one(agent, final):
    agent.reset("L", 3, 60, seed=5)
    agent.act(obs())
    agent.finish(final)


def test_strategy_memory_chooses_at_round_one_and_records_what_it_was_worth(tmp_path):
    a = S.StrategyMemory(memory_dir=tmp_path)
    play_one(a, {"L": 300, "R": 250})
    (row,) = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    (d,) = row["decisions"]
    assert d["point"] == 1 and d["arm"] in S.ARMS[1] and d["value"] == 50 and row["margin"] == 50
    assert d["look_ahead"]["planner"] == 0 and "forecast_error" in d
    b = S.StrategyMemory(memory_dir=tmp_path)
    b.reset("L", 3, 60, seed=6)
    assert S.arm_stats(b.ledger, 1)[d["arm"]]["games"] == 1


def test_a_frozen_checkpoint_reads_memory_but_never_writes_it(tmp_path, monkeypatch):
    monkeypatch.setenv("UTOPIA_MEMORY_FROZEN", "1")
    play_one(S.StrategyMemory(memory_dir=tmp_path), {"L": 300, "R": 250})
    assert not (tmp_path / "ledger.jsonl").exists()


class Client:
    def __init__(self, answer=None, fail=False):
        self.answer, self.fail, self.requests = answer, fail, []
        self.messages = self

    def create(self, **kw):
        self.requests.append(kw)
        if self.fail:
            raise RuntimeError("down")
        u = SimpleNamespace(input_tokens=900, output_tokens=200, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(stop_reason="end_turn", usage=u, _request_id="req_s",
                               content=[SimpleNamespace(type="text", text=json.dumps(self.answer))])


def test_claude_chooses_the_arm_and_sees_the_ledger(tmp_path):
    (tmp_path / "ledger.jsonl").write_text(json.dumps(game("schools", -80)) + "\n")
    c = Client({"arm": "house-first", "reason": "untried"})
    a = S.ClaudeStrategyMemory(memory_dir=tmp_path, client=c)
    play_one(a, {"L": 300, "R": 250})
    msg = c.requests[0]["messages"][0]["content"]
    assert "schools" in msg and "1 games, mean -80" in msg and "house-first" in msg and "never tried" in msg
    assert a.decisions[0]["arm"] == "house-first" and a.decisions[0]["reason"] == "untried"


def test_claude_failing_falls_back_to_the_thompson_choice(tmp_path):
    a = S.ClaudeStrategyMemory(memory_dir=tmp_path, client=Client(fail=True))
    play_one(a, {"L": 300, "R": 250})
    d = a.decisions[0]
    assert d["arm"] == d["thompson"] and "fallback" in d


def test_each_strategy_agent_keeps_its_own_folder(monkeypatch):
    monkeypatch.setenv("UTOPIA_MEMORY_COPY", "3")
    assert S.StrategyMemory().memory_dir.name == "strategy-memory-copy3"
    assert S.ClaudeStrategyMemory(client=Client()).memory_dir.name == "claude-strategy-memory-copy3"
