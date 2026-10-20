"""haiku-memory-2, offline: code-computed facts, cited rules, and similar past rounds."""

import json

from agentic_utopia.agents.haiku_memory2 import (NO_RULES, HaikuMemory2, compute_facts, describe_round,
                                                 similar_rounds)

from test_haiku_memory import Client, obs, play_three_rounds


def agent(client, tmp_path):
    a = HaikuMemory2(client=client, memory_dir=tmp_path)
    a.reset("L", 3, 30, 400)
    a.set_mechanism("block")
    return a


class RulesClient(Client):
    """Reflection answers with rules citing one real and one made-up fact."""

    def create(self, **kw):
        r = super().create(**kw)
        if "playbook" in json.dumps(kw.get("output_config", {})):
            body = {"playbook": "- Fish after building [fishing.boats_lost]. Save rarely [made.up].",
                    "changes": "Cited facts."}
            r.content[0].text = json.dumps(body)
        return r


def test_a_game_writes_rounds_facts_and_rules(tmp_path):
    c = RulesClient()
    a = agent(c, tmp_path)
    assert a.playbook == NO_RULES
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    rounds = [json.loads(x) for x in (tmp_path / "rounds.jsonl").read_text().splitlines()]
    assert [r["round"] for r in rounds] == [1, 2, 3] and all(r["game"] == 1 and r["game_margin"] == 10 for r in rounds)
    assert rounds[0]["bought"] == ["crops"] and rounds[0]["houses"] == 0
    facts = json.loads((tmp_path / "facts.json").read_text())
    assert facts["record.overall"]["value"].startswith("won 1, lost 0")
    assert "[fishing.boats_lost]" in (tmp_path / "rules.md").read_text()
    note = a.notes[-1]
    assert note["citations"] == 2 and note["unknown_citations"] == ["made.up"]
    record = c.requests[-1]["messages"][0]["content"]
    assert "# Facts measured from all your games (exact)" in record and "| record.overall |" in record


def test_the_next_game_sees_facts_rules_and_similar_rounds(tmp_path):
    c = RulesClient()
    a = agent(c, tmp_path)
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    b = agent(c, tmp_path)
    b.act(obs(2, score=40, opp=35))
    req = c.requests[-1]
    memory = req["system"][1]["text"]
    assert "| record.overall |" in memory and "[fishing.boats_lost]" in memory
    message = req["messages"][-1]["content"]
    assert "MOST SIMILAR ROUNDS FROM YOUR EARLIER GAMES" in message and "Game 1, round" in message


def test_similar_rounds_are_nearest_and_one_per_game():
    base = dict(rounds_total=10, houses=1, food=2, factories=0, gold_start=60, gap=0, opp_houses=1,
                score=50, opponent_score=48, bought=[], game_margin=5)
    past = [dict(base, game=1, round=4), dict(base, game=1, round=5),
            dict(base, game=2, round=4, houses=3), dict(base, game=3, round=9, gold_start=300)]
    now = dict(base, round=4)
    near = similar_rounds(now, past, k=2)
    assert [(r["game"], r["round"]) for r in near] == [(1, 4), (2, 4)]
    assert "Game 1, round 4 of 10: you had 1 houses" in describe_round(near[0])


def test_facts_are_computed_not_written():
    games = [dict(game=1, seat="left", margin=10, boats_lost=0, rounds_departed=1, rebels_sent=0),
             dict(game=2, seat="right", margin=-20, boats_lost=1, rounds_departed=3, rebels_sent=0)]
    rounds = [dict(game=1, round=2, rounds_total=10, fished_frames=1200, fishing_gold=6, houses=2, score=40,
                   opponent_score=30, bought_count=1, gold_start=10),
              dict(game=2, round=2, rounds_total=10, fished_frames=1200, fishing_gold=2, houses=1, score=30,
                   opponent_score=35, bought_count=0, gold_start=70)]
    f = compute_facts(games, rounds)
    assert f["fishing.per_round"]["value"].startswith("4.0 gold a round fished (range 2 to 6)")
    assert f["record.right_seat"]["value"] == "won 0 of 1; mean margin -20.0"
    assert "won 1 of 1" in f["housing.second_house_by_round_6"]["value"]
    assert f["fishing.boats_lost"]["value"].startswith("a boat lost in 1 of 2 games")


def test_population_control_facts_split_games_at_the_median():
    from agentic_utopia.agents.haiku_memory2 import compute_facts

    games, rounds = [], []
    for g, (schools, census, margin) in enumerate([(2, 2400, -600), (3, 2300, -300), (10, 1400, 80), (11, 1300, 120)], 1):
        games.append({"game": g, "seat": "left", "margin": margin, "rounds_departed": 0, "rebels_sent": 0, "boats_lost": 0})
        rounds.append({"game": g, "round": 20, "rounds_total": 30, "schools": schools, "census": census})
    facts = compute_facts(games, rounds)
    assert "under 10: won 0 of 2" in facts["schools.two_thirds"]["value"]
    assert "10 or more: won 2 of 2" in facts["schools.two_thirds"]["value"]
    assert "2,400" not in facts["census.two_thirds"]["value"] and "won 2 of 2" in facts["census.two_thirds"]["value"]


# -- memory switches (PLAN.md section 11) -----------------------------------------------

def switched(client, tmp_path, switches):
    a = HaikuMemory2(client=client, memory_dir=tmp_path, switches=switches)
    a.reset("L", 3, 30, 400)
    a.set_mechanism("block")
    return a


def test_with_every_switch_off_it_sees_no_memory_but_still_records(tmp_path):
    c = RulesClient()
    a = agent(c, tmp_path)
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    n = len(c.requests)
    b = switched(c, tmp_path, [])
    play_three_rounds(b)
    for req in c.requests[n:]:
        assert len(req["system"]) == 1  # the rules of the game only: no facts, no rules
        assert len(req["messages"]) == 1  # no conversation: one question a round
        assert "MOST SIMILAR ROUNDS" not in req["messages"][0]["content"]
    assert "YOUR LAST ROUNDS:" in c.requests[-1]["messages"][0]["content"]  # what plain haiku gets
    reflections = len([r for r in c.requests if "playbook" in json.dumps(r.get("output_config", {}))])
    b.finish({"L": 120, "R": 130})
    assert len([r for r in c.requests if "playbook" in json.dumps(r.get("output_config", {}))]) == reflections
    assert len((tmp_path / "rounds.jsonl").read_text().splitlines()) == 6  # still recorded


def test_each_switch_shows_only_its_own_memory(tmp_path):
    c = RulesClient()
    a = agent(c, tmp_path)
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    for switches, facts, rules, rounds in ((["facts"], True, False, False), (["rules"], False, True, False),
                                           (["rounds"], False, False, True)):
        b = switched(c, tmp_path, switches)
        b.act(obs(2, score=40, opp=35))
        req = c.requests[-1]
        memory = req["system"][1]["text"] if len(req["system"]) > 1 else ""
        assert ("| record.overall |" in memory) == facts and ("[fishing.boats_lost]" in memory) == rules
        assert ("MOST SIMILAR ROUNDS" in req["messages"][-1]["content"]) == rounds


def test_conversation_switch_keeps_the_game_as_one_conversation(tmp_path):
    c = RulesClient()
    b = switched(c, tmp_path, ["conversation"])
    play_three_rounds(b)
    assert len(c.requests[-1]["messages"]) == 5  # rounds 1-2 questions and answers, then round 3


def test_specs_name_switches_models_and_copies(monkeypatch):
    from agentic_utopia.agents.specs import build, is_extended, parse

    assert parse("haiku-memory-2-fa[facts,rules]@ollama:qwen3:4b") == ("haiku-memory-2-fa", "facts,rules", "ollama:qwen3:4b")
    assert is_extended("haiku-memory-2-fa[]") and not is_extended("haiku-memory-2-fa") and not is_extended("greedy")
    monkeypatch.setenv("UTOPIA_MEMORY_COPY", "2")
    a = build("haiku-memory-2-fa[facts,rules]")
    assert a.switches == {"facts", "rules"} and a.FISH_ADVISOR
    assert a.memory_dir.name == "haiku-memory-2-fa[facts,rules]-copy2"
    import pytest
    with pytest.raises(ValueError):
        build("haiku-memory-2-fa[sonar]")
    with pytest.raises(ValueError):
        build("haiku-fa[facts]")


# -- the impact switch and haiku-memory-4 ---------------------------------------------------

def lessons_file(tmp_path):
    import json as _json
    path = tmp_path / "lessons.jsonl"
    rows = [{"tags": {"game_length": 10, "phase": "middle", "census_band": "under_1200", "schools_gap": "level",
                      "kind": "decision", "choice": "school", "source": "all"},
             "content": "10-round game, middle rounds: one more school cost -40 by the end.",
             "stats": {"more": {"n": 50, "end": -40}}},
            {"tags": {"game_length": 30, "phase": "middle", "census_band": "under_1200", "schools_gap": "level",
                      "kind": "decision", "choice": "school", "source": "all"},
             "content": "30-round lesson that must not be shown in a 10-round game.", "stats": {"made": {"n": 50}}},
            {"tags": {"game_length": 10, "phase": "middle", "census_band": "any", "schools_gap": "any",
                      "kind": "pattern", "choice": "housing", "source": "all"},
             "content": "10-round game, middle rounds, runs: 2 or more houses +16 to the end.",
             "stats": {"0": {"end": -7}, "2 or more": {"end": 16}}}]
    path.write_text("".join(_json.dumps(r) + "\n" for r in rows))
    return path


def test_impact_switch_shows_the_lessons_for_this_situation(tmp_path):
    from agentic_utopia.impact_memory import FileLessons

    c = RulesClient()
    a = switched(c, tmp_path / "mem", ["impact"])
    a._impact = FileLessons(lessons_file(tmp_path))
    a.act(obs(2, score=40, opp=35))  # round 2 of 3: a short game's middle
    message = c.requests[-1]["messages"][-1]["content"]
    assert "WHAT DECISIONS LIKE THIS ONE LED TO" in message
    assert "one more school cost -40" in message and "2 or more houses +16" in message
    assert "must not be shown" not in message
    assert a.notes[-1]["impact"] == ["decision:school", "pattern:housing"]


def test_impact_switch_off_or_unavailable_shows_nothing(tmp_path):
    c = RulesClient()
    a = switched(c, tmp_path / "mem", ["facts"])
    a.act(obs(2, score=40, opp=35))
    assert "WHAT DECISIONS LIKE THIS ONE LED TO" not in c.requests[-1]["messages"][-1]["content"]

    class Down:
        def for_situation(self, tags, query):
            raise ConnectionError("agent engine down")

    b = switched(c, tmp_path / "mem2", ["impact"])
    b._impact = Down()
    b.act(obs(2, score=40, opp=35))
    assert "WHAT DECISIONS LIKE THIS ONE LED TO" not in c.requests[-1]["messages"][-1]["content"]
    assert "agent engine down" in b.notes[-1]["impact"]  # the round goes ahead, and says so


def test_haiku_memory_4_is_memory_2_plus_impact_from_agent_engine(tmp_path):
    from agentic_utopia.agents.haiku_memory2 import SWITCHES, HaikuMemory2
    from agentic_utopia.agents.haiku_memory4 import HaikuMemory4

    a = HaikuMemory4(client=RulesClient(), memory_dir=tmp_path)
    assert a.switches == set(SWITCHES) and "impact" in a.switches and a.FISH_ADVISOR
    assert a.IMPACT_BACKEND == "agentengine" and a.memory_dir == tmp_path
    assert "impact" not in HaikuMemory2.switches  # haiku-memory-2 stays as it was


def test_situation_tags_use_the_nearer_game_length():
    from agentic_utopia.impact_memory import situation_tags

    assert situation_tags(12, 1, 1000, 1, 2) == {"game_length": 10, "phase": "early", "census_band": "under_1200",
                                                 "schools_gap": "behind"}
    assert situation_tags(30, 25, 1700, 5, 5)["phase"] == "late" and situation_tags(25, 1, 1, 0, 0)["game_length"] == 30
