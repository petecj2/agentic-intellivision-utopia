"""The economy model against 240 real end-of-round results (tools/economy_data.py)."""

import collections
import json
from pathlib import Path

import pytest

from agentic_utopia.game import economy as eco

FIXTURE = Path(__file__).parent / "fixtures" / "economy_rounds.jsonl"


def holdings(snap):
    sq, boats = snap["squares"], snap["boats"]
    return eco.Holdings(factories=sq.get("factory", 0), schools=sq.get("school", 0),
                        hospitals=sq.get("hospital", 0), housing=sq.get("housing", 0),
                        crops=sq.get("crops", 0), fishing_boats=boats.get("fishing_boat", 0),
                        forts=sq.get("fort", 0), rebels=sq.get("rebels", 0))


@pytest.fixture(scope="module")
def rounds():
    rows = [json.loads(line) for line in FIXTURE.read_text().splitlines()]
    for r in rows:
        r["h"] = holdings(r["pre"])
        paid = r["post"]["gold"] - r["pre"]["gold"]
        # The collector's tally includes this round's own payment; the rest is
        # gold earned during the round.
        r["earned_in_round"] = r["pre"]["earned"] - paid
    return rows


def test_income_is_exact(rounds):
    assert all(eco.income(r["h"]) == r["post"]["gold"] - r["pre"]["gold"] for r in rounds)


def test_population_is_within_one_person(rounds):
    errors = [eco.population(r["pre"]["census"], r["h"]) - r["post"]["census"] for r in rounds]
    assert max(map(abs, errors)) <= 1
    assert sum(e == 0 for e in errors) >= 160  # ~70% exact; a regression would drop this


def test_fertility_has_no_four_percent_floor():
    # Four schools: 5.0% - 1.2% = 3.8% fertility; the game followed 3.8% (1136 -> 1155).
    # With a 4.0% floor the model said 1158; without it, 1156 (the usual +-1).
    assert abs(eco.population(1136, eco.Holdings(schools=4, fishing_boats=1)) - 1155) <= 1


def test_round_score_matches_234_of_240_and_misses_by_one(rounds):
    diffs = [eco.round_score(r["h"], r["post"]["census"], r["earned_in_round"]).total - r["post"]["last_score"]
             for r in rounds]
    assert sum(d == 0 for d in diffs) == 234
    assert set(diffs) <= {0, -1}


def test_total_score_accumulates(rounds):
    by_side = collections.defaultdict(list)
    for r in rounds:
        by_side[(r["game"], r["side"])].append(r)
    for rs in by_side.values():
        total = 0
        for r in sorted(rs, key=lambda r: r["round"]):
            total += r["post"]["last_score"]
            assert r["post"]["total_score"] == total


def test_rebellion_rule(rounds):
    by_side = collections.defaultdict(dict)
    for r in rounds:
        by_side[(r["game"], r["side"])][r["round"]] = r
    checked = 0
    for rs in by_side.values():
        prev = 0
        for k in sorted(rs):
            if k + 1 not in rs:
                break
            score = rs[k]["post"]["last_score"]
            before, after = rs[k]["pre"]["squares"].get("rebels", 0), rs[k + 1]["pre"]["squares"].get("rebels", 0)
            change = eco.rebellion(score, prev, before)
            if change != 1:  # an added rebel lands at random and may hit an existing one
                assert after - before == change
                checked += 1
            prev = score
    assert checked > 50


def test_score_parts_round_half_up_and_cap():
    h = eco.Holdings(housing=1, fishing_boats=1)
    s = eco.round_score(h, 1000)
    assert (s.housing, s.gdp, s.food, s.welfare) == (17, 1, 17, 0)  # 16.67, 0.83, 16.67
    assert s.total == 35  # the round 1 score step 3 saw and the old formula called 32
    big = eco.Holdings(housing=20, crops=20, factories=10, schools=10, hospitals=10)
    assert eco.round_score(big, 1000).total == 100


def test_food_overflow_goes_negative_as_in_the_disassembly():
    assert eco._food_units(eco.Holdings(crops=66)) < 0
    assert eco._food_units(eco.Holdings(crops=65)) > 0


def test_end_of_round_puts_it_together():
    r = eco.end_of_round(eco.Holdings(factories=1, schools=1), pop=1000, previous_score=0)
    assert r.income == 4 + 1 + 10
    assert r.population == 1000 + 47 - 22
    assert r.rebels == 1  # a low score breeds a rebel
