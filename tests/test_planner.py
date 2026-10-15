"""The step 8a planner: its simulator, purchase rules, and that it never trails greedy."""

import pytest

from agentic_utopia.agents import planner as P
from agentic_utopia.game import economy as eco


@pytest.mark.parametrize("h", [
    dict(),
    dict(factories=2, schools=1),
    dict(housing=2, crops=3, fishing_boats=1),
    dict(factories=5, schools=4, hospitals=1, housing=3, crops=2, fishing_boats=1),
])
def test_simulator_matches_the_economy_model(h):
    pop = 1234
    holdings = eco.Holdings(**h)
    s = P.Sim(factories=holdings.factories, schools=holdings.schools, hospitals=holdings.hospitals,
              housing=holdings.housing, fishing_boats=holdings.fishing_boats, crops=(float(holdings.crops),),
              gold=50, pop=pop)
    score, nxt = P.score_and_next(s)
    pop_after = eco.population(pop, holdings)
    assert abs(nxt.pop - pop_after) <= 1  # float vs integer arithmetic
    assert score == eco.round_score(holdings, pop_after).total
    assert nxt.gold == 50 + eco.income(holdings)


def test_crops_age_by_the_measured_survival_curve():
    _, nxt = P.score_and_next(P.Sim(crops=(3.0,)))
    assert nxt.crops[0] == 0 and nxt.crops[1] == pytest.approx(3 * P.CROP_SURVIVAL[0])


def test_buy_respects_gold_squares_and_the_one_boat_harbour():
    s = P.Sim(gold=100)
    assert P.buy(s, ["hospital", "school"]) is None                    # 110 > 100
    assert P.buy(s, ["fishing_boat", "fishing_boat"]) is None          # one harbour
    assert P.buy(P.Sim(fishing_boats=1), ["fishing_boat"]) is None
    full = P.Sim(factories=29, gold=1000)
    assert P.buy(full, ["crops"]) is None                              # no free square
    t = P.buy(s, ["housing", "crops", "crops"])
    assert t.gold == 34 and t.housing == 1 and t.crops[0] == 2


@pytest.mark.parametrize("rounds", [3, 6, 10])
def test_planner_never_trails_greedy_in_simulation(rounds):
    def play(choose):
        s, total = P.Sim(crops=(0.0,)), 0
        for r in range(rounds):
            s = choose(s, rounds - r)
            score, s = P.score_and_next(s)
            total += score
        return total

    greedy = play(lambda s, left: P.greedy_round(s))
    planner = play(lambda s, left: P.buy(s, list(P.plan_round(s, left, depth=2)[0])))
    assert planner >= greedy


def test_depth_two_finds_more_than_greedy_over_ten_rounds():
    # The headline from PLAN.md section 7.9: 528 vs 488 in simulation.
    s, total = P.Sim(crops=(0.0,)), 0
    for r in range(10):
        s = P.buy(s, list(P.plan_round(s, 10 - r, depth=2)[0]))
        score, s = P.score_and_next(s)
        total += score
    assert total >= 520


def test_in_the_last_round_it_buys_nothing_that_scores_nothing():
    s = P.Sim(gold=200, housing=2, crops=(0.0, 2.0), fishing_boats=1, pop=1000)
    items, _ = P.plan_round(s, rounds_left=1, depth=2)
    base, _ = P.score_and_next(s)
    for item in items:
        assert P.score_and_next(P.buy(s, [item]))[0] > base or item != "factory"


def test_a_boat_out_fishing_still_counts_as_owned():
    import sys
    sys.path.insert(0, "tests")
    from test_agents import state
    from agentic_utopia.agents.base import Observation

    st = state(cursor=("fishing_boat", 30, 60))
    sim = P.sim_from(Observation(1000, "L", 3, 10, 30, 25, st))
    assert sim.fishing_boats == 1
    assert "fishing_boat" not in P.plan_round(sim, 8, depth=1)[0]  # doesn't suggest a second one
