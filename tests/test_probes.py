from dataclasses import replace

from agentic_utopia.agents import planner as P
from agentic_utopia.agents import probes


def start(**kw):
    return replace(P.Sim(gold=100, pop=1000, fish_gold=P.fish_gold_for(60)), **kw)


def test_house_first_plans_a_house_in_round_one_where_the_planner_does_not():
    s = start()
    plain, _ = P.plan_round(s, 30, depth=1)
    forced, _ = probes.plan_round_with(s, 30, ["housing"], depth=1)
    assert "housing" not in plain and "housing" in forced


def test_schools_target_rises_to_3_by_round_10_and_9_by_round_20():
    assert [probes.schools_target(r) for r in (1, 5, 10, 15, 20, 30)] == [1, 2, 3, 6, 9, 9]


def test_without_a_discount_the_probe_planner_matches_the_planner():
    s = start(gold=150, housing=1, factories=1)
    assert probes.plan_round_discounted(s, 8, 2, 1.0)[0] == P.plan_round(s, 8, depth=2)[0]

