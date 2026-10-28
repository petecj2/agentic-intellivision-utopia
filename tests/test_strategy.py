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


# -- the opponent-conditioned ledger (agents/opponent_memory.py) --

from agentic_utopia.agents import opponent_memory as O  # noqa: E402


def opp_game(n, arm, value, opponent, fishes="yes", raid="untested", seat="left", point=11):
    return {"game": n, "seed": n, "seat": seat, "margin": value,
            "decisions": [{"point": point, "arm": arm, "value": value, "situation": {"seat": seat}}],
            "profile": {"opponent": opponent, "fishes": fishes, "answers_raid": raid}}


def opp_agent(tmp_path, games, answer, opponent="code-planner-fish-wary", **kw):
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(g) + "\n" for g in games))
    c = Client(answer)
    a = O.ClaudeOpponentMemory(memory_dir=tmp_path, client=c, store=O.FileLedger([r for g in games for r in O.records_of(g)]))
    a.reset("L", 30, 60, seed=5)
    a.opponent_name = opponent
    return a, c


def test_the_ledger_is_split_by_what_the_opponent_does(tmp_path):
    games = ([opp_game(i, "pt-raid", 400, "code-planner-fish", raid="no") for i in range(1, 7)]
             + [opp_game(i, "pt-raid", -150, "code-planner-fish-wary", raid="yes") for i in range(7, 13)]
             + [opp_game(i, "rebels", 60, "code-planner-fish-wary", raid="yes") for i in range(13, 15)])
    a, c = opp_agent(tmp_path, games, {"arm": "rebels", "reason": "raids lose here"})
    a.opp_fished = set(range(1, 11))
    stats, _ = a.point_stats(obs(rnd=11, rounds=30))
    assert a.level == "this opponent" and stats["pt-raid"]["games"] == 6 and stats["pt-raid"]["mean"] == -150
    assert a.profile["answers_raid"] == "yes" and a.profile["answers_raid_from"] == "past games"
    msg = a.message(obs(rnd=11, rounds=30), S.situation(obs(rnd=11, rounds=30)), {}, stats, {})
    assert "FOR THIS OPPONENT" in msg and "OVER EVERY OPPONENT (14 decisions" in msg
    assert "stops launching fishing boats" in msg


def test_an_unseen_opponent_is_matched_by_its_traits(tmp_path):
    games = [opp_game(i, "pt-raid", -150, "code-planner-fish-wary", raid="yes") for i in range(1, 7)]
    a, _ = opp_agent(tmp_path, games, {"arm": "planner", "reason": "-"}, opponent="code-planner-fish-noisy")
    a.opp_fished, a.my_pt_rounds = set(range(1, 21)), {11, 12, 13, 14}
    stats, _ = a.point_stats(obs(rnd=21, rounds=30))
    assert a.profile["answers_raid"] == "yes" and a.level == "every opponent"  # no round-21 records
    stats, _ = a.point_stats(obs(rnd=11, rounds=30))
    assert a.level in ("opponents like this one", "every opponent")


def test_buying_a_boat_under_a_raid_marks_it_as_not_answering(tmp_path):
    from agentic_utopia.game.state import Boat
    a, _ = opp_agent(tmp_path, [], {"arm": "planner", "reason": "-"})
    st = state(gold=100, boats=[Boat("L", "pt_boat", 2, 10)])
    a.act(Observation(1000, "L", 12, 30, 60, 50, st))
    poorer = replace(st, players={"L": st.players["L"], "R": replace(st.players["R"], gold=75)})
    a.act(Observation(1001, "L", 12, 30, 60, 50, poorer))
    assert a.launch_under_raid and a.game_profile()["answers_raid"] == "no"


def test_the_opponent_memory_records_its_profile_and_frozen_checkpoints_see_only_their_games(tmp_path, monkeypatch):
    a, _ = opp_agent(tmp_path, [], {"arm": "rebels", "reason": "-"})
    a.act(obs(rnd=11, rounds=30))
    a.finish({"L": 300, "R": 250})
    (row,) = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert row["profile"]["opponent"] == "code-planner-fish-wary" and (tmp_path / "scope.txt").read_text() == tmp_path.name
    assert len(a.store.records) == len(row["decisions"])
    monkeypatch.setenv("UTOPIA_MEMORY_FROZEN", "1")
    b = O.ClaudeOpponentMemory(memory_dir=tmp_path, client=Client({"arm": "planner", "reason": "-"}),
                               store=O.FileLedger(a.store.records + [{"tags": {"point": 1, "arm": "planner", "seat": "left"},
                                                                       "meta": {"value": 1, "game": 99}, "content": ""}]))
    b.reset("L", 30, 60, seed=6)
    b.opponent_name = "code-planner-fish-wary"
    assert b.games_known == 1 and all(r["meta"]["game"] <= 1 for r in b.store.find({"point": 1}) if r["meta"]["game"] <= b.games_known)


def test_fishing_is_judged_before_my_raid_began(tmp_path):
    a, _ = opp_agent(tmp_path, [], {"arm": "planner", "reason": "-"})
    a.rounds_seen = set(range(1, 31))
    a.opp_fished = set(range(1, 12))      # fished until my PT boat sank its boat
    a.my_pt_rounds = set(range(11, 31))
    assert a.game_profile()["fishes"] == "yes" and a.profile_now(21)["fishes"] == "yes"
    a.my_pt_rounds = set()
    assert a.game_profile()["fishes"] == "no"


# -- the bake-off's rules and recall memories (agents/memory_variants.py) --

from agentic_utopia.agents import memory_variants as V  # noqa: E402


def test_the_rules_memory_rewrites_its_rules_and_reads_them_next_game(tmp_path):
    c = Client({"arm": "schools", "reason": "-", "rules": "- Try schools early [r1 schools: 1 game, +50]."})
    a = V.ClaudeStrategyRules(memory_dir=tmp_path, client=c)
    a.opponent_name = "code-planner-fish-wary"
    play_one(a, {"L": 300, "R": 250})
    assert (tmp_path / "rules.md").read_text().startswith("- Try schools early")
    assert (tmp_path / "history" / "v001.md").exists()
    (row,) = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert row["opponent_name"] == "code-planner-fish-wary"
    reflect = c.requests[-1]["messages"][0]["content"]
    assert "THE LEDGER AFTER 1 GAMES" in reflect and "code-planner-fish-wary 1 games, mean margin +50" in reflect
    b = V.ClaudeStrategyRules(memory_dir=tmp_path, client=Client({"arm": "planner", "reason": "-"}))
    b.reset("L", 3, 60, seed=6)
    b.opponent_name = "greedy"
    o = obs()
    b.sigma = 300
    msg = b.message(o, S.situation(o), {}, S.arm_stats(b.ledger, 1), {})
    assert "YOUR RULES" in msg and "Try schools early" in msg and "THE OPPONENT: greedy" in msg


def test_a_frozen_rules_memory_neither_reflects_nor_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("UTOPIA_MEMORY_FROZEN", "1")
    c = Client({"arm": "planner", "reason": "-", "rules": "x"})
    play_one(V.ClaudeStrategyRules(memory_dir=tmp_path, client=c), {"L": 300, "R": 250})
    assert not (tmp_path / "rules.md").exists() and len(c.requests) == 1


def recall_game(n, arm, value, opponent, gap):
    o = obs(rnd=11, rounds=30, total=1000 + gap, opp_total=1000)
    return {"game": n, "seed": n, "seat": "left", "margin": value,
            "decisions": [{"point": 11, "arm": arm, "value": value, "situation": S.situation(o)}],
            "profile": {"opponent": opponent, "fishes": "yes", "answers_raid": "yes"}}


def test_the_recall_memory_shows_similar_past_decisions_and_no_ledger(tmp_path):
    games = [recall_game(i, "pt-raid", -150, "code-planner-fish-wary", 40) for i in range(1, 4)] + \
            [recall_game(i, "rebels", 200, "greedy", -300) for i in range(4, 6)]
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(g) + "\n" for g in games))
    store = O.FileLedger([r for g in games for r in V.recall_records(g)])
    c = Client({"arm": "rebels", "reason": "-"})
    a = V.ClaudeStrategyRecall(memory_dir=tmp_path, client=c, store=store)
    a.reset("L", 30, 60, seed=5)
    a.opponent_name = "code-planner-fish-wary"
    o = obs(rnd=11, rounds=30, total=1040, opp_total=1000)
    a._sit = S.situation(o)
    a.point_stats(o)
    assert len(a.recalled) == 5 and "code-planner-fish-wary" in a.recalled[0]["content"]
    assert "You chose pt-raid. It was worth -150" in a.recalled[0]["content"]
    msg = a.message(o, a._sit, {}, {}, {})
    assert "PAST DECISIONS MOST LIKE THIS ONE (5" in msg and "Ledger:" not in msg and "mean" not in msg


def test_the_recall_memory_saves_its_decisions_as_situations(tmp_path):
    store = O.FileLedger([])
    a = V.ClaudeStrategyRecall(memory_dir=tmp_path, client=Client({"arm": "planner", "reason": "-"}), store=store)
    a.opponent_name = "greedy"
    play_one(a, {"L": 300, "R": 250})
    (r,) = store.records
    assert r["content"].startswith("Round 1 of 30, left seat, against greedy.") and "worth +50" in r["content"]
    assert r["meta"]["game"] == 1
