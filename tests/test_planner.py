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


def test_buying_nothing_works_on_an_overfull_island():
    # Rebels and expected crops can push free squares below zero (a crash in round 28 of a 30 x 60 game)
    s = P.Sim(factories=10, schools=10, hospitals=5, housing=4, crops=(0.0,), rebels=2, gold=0)
    assert s.free < 0 and P.buy(s, []) is not None
    assert P.rollout(s, 3, depth=2) >= 0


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


# -- code-planner-fish -------------------------------------------------------------

def _fish_obs(st, timer=28, rnd=1, rounds=10):
    from agentic_utopia.agents.base import Observation
    return Observation(1000, "L", rnd, rounds, 30, timer, st)


def _fishing_planner():
    a = P.FishingPlanner()
    a.reset("L", 10, 30, seed=7)
    return a


def test_without_fishing_gold_the_simulator_is_unchanged():
    # The code-planner's own plans can't change: fish_gold is 0 for it, and an int.
    s = P.Sim(factories=2, fishing_boats=1, crops=(0.0, 1.0), gold=60)
    score, nxt = P.score_and_next(s)
    assert isinstance(nxt.gold, int) and nxt.gold == 60 + 4 * 2 + 1 + 10


def test_fishing_gold_counts_as_income_and_gdp_only_with_a_boat():
    s = P.Sim(factories=1, fishing_boats=1, gold=0, fish_gold=4.6)
    score_fish, nxt_fish = P.score_and_next(s)
    score_none, nxt_none = P.score_and_next(P.Sim(factories=1, fishing_boats=1, gold=0))
    assert nxt_fish.gold == pytest.approx(nxt_none.gold + 4.6)
    assert score_fish >= score_none
    no_boat = P.Sim(factories=1, gold=0, fish_gold=4.6)
    assert P.score_and_next(no_boat)[1].gold == P.score_and_next(P.Sim(factories=1, gold=0))[1].gold


def test_fishing_planner_expects_more_from_longer_rounds():
    a, b = P.FishingPlanner(), P.FishingPlanner()
    a.reset("L", 10, 30)
    b.reset("L", 30, 60)
    assert 4 < a.fish_gold < 5.5 and 9.5 < b.fish_gold < 12  # measured: 4.9 and 10.5 a round fished


def test_fishing_planner_buys_a_boat_in_round_one():
    import sys
    sys.path.insert(0, "tests")
    from test_agents import state

    a = _fishing_planner()
    a.act(_fish_obs(state()))
    assert "fishing_boat" in a.last_plan["buy"]


def test_fishing_planner_takes_its_boat_out_once_the_purchases_are_done():
    import sys
    sys.path.insert(0, "tests")
    from test_agents import state
    from agentic_utopia.game.rules import HARBOUR
    from agentic_utopia.game.state import Boat
    from agentic_utopia.motor.commands import ChaseFish, TakeBoat

    a = _fishing_planner()
    a.planned_round, a.queue = 1, []
    boat = Boat("L", "fishing_boat", *HARBOUR["L"])
    assert isinstance(a.act(_fish_obs(state(boats=[boat]))), TakeBoat)
    cmd = a.act(_fish_obs(state(cursor=("fishing_boat", 30, 60))))
    assert isinstance(cmd, ChaseFish)
    assert a.act(_fish_obs(state(cursor=("fishing_boat", 30, 60)))) is None  # once a round


def test_fishing_planner_anchors_last_rounds_boat_before_planning():
    import sys
    sys.path.insert(0, "tests")
    from test_agents import state
    from agentic_utopia.motor.commands import Anchor

    a = _fishing_planner()
    a.planned_round = 1
    assert isinstance(a.act(_fish_obs(state(cursor=("fishing_boat", 30, 60)), rnd=2)), Anchor)
    assert a.planned_round == 1  # plans once the cursor is back


def test_the_wary_planner_buys_no_boat_while_a_pt_boat_is_out():
    from agentic_utopia.agents.base import Observation
    from agentic_utopia.game.state import Boat
    from test_agents import state
    s = P.Sim(gold=100, pop=1000, fish_gold=P.fish_gold_for(60))
    plain, _ = P.plan_round(s, 30)
    assert "fishing_boat" in plain
    a = P.WaryFishingPlanner()
    a.reset("L", 30, 60, seed=1)
    calm = Observation(0, "L", 1, 30, 60, 55, state())
    raided = Observation(0, "L", 1, 30, 60, 55, state(boats=[Boat("R", "pt_boat", 2, 10)]))
    assert a.plan(s, 30, 1, calm)[0] == plain
    assert "fishing_boat" not in a.plan(s, 30, 1, raided)[0]


def test_the_noisy_planner_sometimes_buys_a_next_best_set_and_replays_by_seed():
    from agentic_utopia.agents.base import Observation
    from test_agents import state
    s = P.Sim(gold=100, pop=1000, fish_gold=P.fish_gold_for(60))
    best, _ = P.plan_round(s, 30)
    ranked = P.ranked_sets(s, 30)
    assert ranked[0][0] == best
    obs = Observation(0, "L", 1, 30, 60, 55, state())

    def plans(seed):
        a = P.NoisyWaryPlanner()
        a.reset("L", 30, 60, seed=seed)
        return [a.plan(s, 30, 1, obs)[0] for _ in range(20)]
    first = plans(4000)
    assert first == plans(4000)
    assert best in first and any(p != best for p in first)
    assert all(p in [r[0] for r in ranked[:6]] for p in first)
