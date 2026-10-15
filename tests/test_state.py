import json
from pathlib import Path

import pytest

from agentic_utopia.game import memory_map as mm
from agentic_utopia.game.state import decode

FIXTURE = Path(__file__).parent / "fixtures" / "ram_frames.jsonl"


def frames():
    out = {}
    for line in FIXTURE.read_text().splitlines():
        rec = json.loads(line)
        words = {}
        for key, blob in rec.items():
            if key in ("frame", "note"):
                continue
            base = int(key, 16)
            words |= {base + i // 4: int(blob[i:i + 4], 16) for i in range(0, len(blob), 4)}
        out[rec["note"]] = decode(words)
    return out


@pytest.fixture(scope="module")
def states():
    return frames()


def test_island_squares_are_29_each_and_disjoint():
    left, right = map(set, mm.ISLAND_SQUARES)
    assert len(left) == len(right) == 29 and not left & right


def test_cursor_cell_rule():
    # From step 3's builds: left housing went on (8, 4), right school on (3, 16).
    assert mm.cursor_cell(42 << 8, 0x4950) == (8, 4)
    assert mm.cursor_cell(0x8A40, 28 << 8) == (3, 16)


def test_economy_matches_the_screen(states):
    s = states["economy round 3"]
    # Status line read 34 / 45 gold in round 3; census 1064 / 1056 earlier in that round.
    assert (s.players["L"].gold, s.players["R"].gold) == (34, 45)
    assert s.players["L"].total_score == 83 and s.players["L"].last_score == 48
    assert s.players["R"].total_score == 1 and s.players["R"].last_score == 1


def test_scores_match_the_totals_screen(states):
    s = states["game 2 TOTALS screen"]
    assert (s.players["L"].total_score, s.players["R"].total_score) == (36, 34)
    assert (s.players["L"].last_score, s.players["R"].last_score) == (18, 17)


def test_building_counts_and_squares_agree(states):
    s = states["economy round 3"]
    left = {sq.contents for sq in s.islands["L"] if not sq.empty}
    assert left == {"housing", "crops"}
    assert s.players["L"].counts["housing"] == 1 and s.players["L"].counts["crops"] == 1
    assert s.players["L"].counts["fishing_boat"] == 1
    right = [sq.contents for sq in s.islands["R"] if not sq.empty]
    assert sorted(right) == ["rebels", "rebels", "school"]
    assert s.players["R"].counts["school"] == 1 and s.players["R"].counts["pt_boat"] == 1


def test_anchored_boats_have_owners(states):
    boats = {(b.owner, b.kind, b.row, b.col) for b in states["economy round 3"].boats}
    assert boats == {("L", "fishing_boat", 6, 2), ("R", "pt_boat", 4, 18)}


def test_controlled_boats_replace_the_cursors(states):
    s = states["both boats under control"]
    assert s.cursors["L"].kind == "fishing_boat" and s.cursors["R"].kind == "pt_boat"
    assert s.boats == []  # neither is a background card while steered


def test_weather_pirates_and_fish_by_slot(states):
    s = states["economy round 1 (pirates, fish, clouds)"]
    kinds = {o.slot: o.kind for o in s.objects}
    assert kinds[0] == kinds[1] == "rain_cloud"
    assert kinds[2] == kinds[3] == "cursor"
    assert kinds[4] == kinds[5] == "pirate"
    assert kinds[6] == kinds[7] == "fish"
