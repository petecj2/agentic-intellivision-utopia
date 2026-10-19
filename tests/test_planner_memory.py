"""code-planner-fish-memory: the model-free memory arm learns its fishing numbers."""

import pytest

from agentic_utopia.agents.planner import fish_gold_for
from agentic_utopia.agents.planner_memory import FishingPlannerMemory, learned_fishing


def test_with_no_games_it_plans_with_the_constants_less_expected_losses():
    out = learned_fishing([], 30)
    assert out["gold_per_second"] == pytest.approx(0.21) and out["seconds_out"] == 22
    assert out["fish_gold"] == pytest.approx(fish_gold_for(30) - 0.05 * 25, abs=0.01)


def test_its_own_rounds_outweigh_the_prior():
    poor = [{"round_seconds": 30, "seconds_out": 20, "fishing_gold": 1, "boat_lost": True}] * 40
    out = learned_fishing(poor, 30)
    assert out["gold_per_second"] < 0.08 and out["loss_rate"] > 0.8 and out["fish_gold"] == 0


def test_it_remembers_across_games(tmp_path):
    a = FishingPlannerMemory(memory_dir=tmp_path)
    a.reset("L", 10, 30, seed=1)
    a.log = {3: {"round": 3, "gold_start": 40, "spent": 0, "frames_out": 1200, "boat_lost": False, "fishing_gold": 9}}
    a.finish({"L": 550, "R": 520})
    b = FishingPlannerMemory(memory_dir=tmp_path)
    b.reset("R", 10, 30, seed=2)
    assert b.learned["rounds_seen"] == 1 and b.learned["gold_per_second"] > 0.21
    assert (tmp_path / "games.jsonl").read_text().count('"margin": 30') == 1
