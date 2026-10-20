"""Decision-impact extraction, on a hand-built two-round log (no games needed)."""

from agentic_utopia import impact

H0 = dict(impact.EMPTY)


def game():
    h1 = {**H0, "housing": 1, "crops": 1}
    h2 = {**H0, "housing": 1, "crops": 2}
    side = lambda score, total, gold, h: {"score": score, "total": total, "gold": gold, "census": 1030, "holdings": h}  # noqa: E731
    return {"_file": "g1", "rounds": 10, "seconds": 30, "seed": 1, "agents": {"L": "haiku-fa", "R": "code-planner"},
            "round_frames": [[1, 100, 200], [2, 300, 400]],
            "command_log": [{"frame": 110, "side": "L", "what": "build housing at (8, 4)", "status": "succeeded"},
                            {"frame": 120, "side": "L", "what": "build crops at (8, 3)", "status": "succeeded"},
                            {"frame": 130, "side": "L", "what": "chase fish", "status": "succeeded", "frames": 400},
                            {"frame": 310, "side": "L", "what": "build crops at (7, 3)", "status": "succeeded"},
                            {"frame": 320, "side": "L", "what": "build school at (7, 4)", "status": "failed"}],
            "per_round": [{"round": 1, "L": side(40, 40, 52, h1), "R": side(30, 30, 50, H0)},
                          {"round": 2, "L": side(45, 85, 70, h2), "R": side(35, 65, 60, H0)}]}


def test_island_rounds_read_situation_purchases_and_fishing_gold():
    rs = [x for x in impact.island_rounds(game()) if x.side == "L"]
    assert [x.bought for x in rs] == [["housing", "crops"], ["crops"]]  # the failed school isn't counted
    assert rs[0].fished and not rs[1].fished
    assert rs[0].start["gold"] == 100 and rs[1].start["gold"] == 52
    # 52 = 100 - 63 spent + income + fishing: income with a house and a crop is the flat 10
    assert rs[0].fishing_gold == 52 - (100 - 63) - 10
    assert rs[1].tags == {"game_length": 10, "phase": "early", "census_band": "under_1200",
                          "schools_gap": "level", "source": "llm"}


def test_outcomes_and_simulated_value_cover_every_horizon():
    rs = [x for x in impact.island_rounds(game()) if x.side == "L"]
    impact.measured_outcomes(rs)
    assert rs[0].outcome["next"] == 10 and rs[0].outcome["end"] == 20
    sims = impact.simulate_alternatives(rs)
    assert set(sims[0]["bought_housing"]) == {"next", "h5", "end"}
    assert sims[0]["bought_housing"]["next"] > 0  # the house scored that round
    assert "add_school" in sims[0]  # house + crop + school = 98 of the 100 gold
    assert "add_hospital" not in sims[0]  # 63 + 75 > 100
