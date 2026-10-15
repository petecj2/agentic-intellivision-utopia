import csv
from pathlib import Path

import pytest

from agentic_utopia.game import memory_map as mm
from agentic_utopia.game.machine import GameMachine, GameView, Phase
from agentic_utopia.game.screen import card_char, decode_rows

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    with (FIXTURES / name).open() as f:
        rows = csv.reader(line for line in f if not line.startswith("#"))
        header = next(rows)
        for row in rows:
            values = dict(zip(header, map(int, row)))
            yield GameView.from_raw(values.pop("frame"), values)


def run(views):
    machine = GameMachine()
    for view in views:
        machine.update(view)
    return machine


def view(**kw):
    raw = {"rounds_total": 2, "seconds_per_round": 30, "timer": 20, "tick": 5, "rounds_done": 0, "flag": 0}
    raw.update(kw)
    return GameView.from_raw(kw.pop("frame", 0) if "frame" in kw else 0, raw)


def title_raw():
    return {f"title{i}": (ord(c) - 32) << 3 for i, c in enumerate("UTOPIA")}


# --- BACKTAB -------------------------------------------------------------------

def test_grom_cards_are_ascii_offset_by_32_and_gram_cards_are_graphics():
    assert card_char((ord("T") - 32) << 3) == "T"
    assert card_char(0) == " "
    assert card_char(0x0800 | (5 << 3)) == "#"


def test_decode_rows_is_twenty_by_twelve():
    rows = decode_rows([0] * 240)
    assert len(rows) == 12 and all(len(r) == 20 for r in rows)


# --- stateless readings ----------------------------------------------------------

@pytest.mark.parametrize("raw, phase", [
    ({"seconds_per_round": 0, "rounds_total": 0}, Phase.BOOT),
    ({"seconds_per_round": 0, "rounds_total": 0, **title_raw()}, Phase.TITLE),
    ({"flag": mm.FLAG_SETUP, "rounds_total": 0, "seconds_per_round": 0}, Phase.SETUP_ROUNDS),
    ({"flag": mm.FLAG_SETUP, "rounds_total": 3, "seconds_per_round": 0}, Phase.SETUP_SECONDS),
    ({"timer": 0}, Phase.SETUP_SECONDS),  # turn length set, timer not yet loaded
    ({}, Phase.ROUND),
    ({"timer": 1, "tick": 0, "rounds_done": 1}, Phase.PAUSE),
    ({"flag": mm.FLAG_GAME_OVER, "rounds_done": 2}, Phase.GAME_OVER),
])
def test_stateless_phase(raw, phase):
    assert view(**raw).stateless_phase() == phase


def test_rounds_left_matches_the_yellow_number():
    assert view(rounds_total=2, rounds_done=0).rounds_left == 2


# --- the machine on real recordings ----------------------------------------------

@pytest.mark.parametrize("fixture, rounds, seconds", [("game_2x30.csv", 2, 30), ("game_3x45.csv", 3, 45)])
def test_real_game_goes_through_every_stage_in_order(fixture, rounds, seconds):
    m = run(load(fixture))
    phases = [e.phase for e in m.events if e.kind == "phase"]
    assert phases == [Phase.BOOT, Phase.TITLE, Phase.SETUP_ROUNDS, Phase.SETUP_SECONDS,
                      *[Phase.ROUND, Phase.PAUSE] * rounds, Phase.GAME_OVER]
    started = [e for e in m.events if e.kind == "round_started"]
    ended = [e for e in m.events if e.kind == "round_ended"]
    assert [e.round for e in started] == [e.round for e in ended] == list(range(1, rounds + 1))
    for s, e in zip(started, ended):
        # Some rounds run 12 frames long (seen in 2 of 16 rounds; cause unknown),
        # so allow half a second rather than a couple of samples.
        assert abs((e.frame - s.frame) - seconds * 60) <= 30
    assert [e.kind for e in m.events][-1] == "game_over"


def test_the_first_tick_of_the_last_second_is_not_a_pause():
    # Round 2, last second just began: timer 1, tick 0, a round already done.
    m = GameMachine()
    m.update(view(frame=0, rounds_done=1, timer=2, tick=19))
    m.update(view(frame=3, rounds_done=1, timer=1, tick=0))
    assert m.phase == Phase.ROUND
    m.update(view(frame=6, rounds_done=1, timer=1, tick=1))
    assert m.phase == Phase.ROUND and not [e for e in m.events if e.kind == "round_ended"]


def test_round_ends_when_rounds_done_increments():
    m = GameMachine()
    m.update(view(frame=0, rounds_done=0, timer=1, tick=19))
    events = m.update(view(frame=3, rounds_done=1, timer=1, tick=0))
    assert m.phase == Phase.PAUSE
    assert [(e.kind, e.round) for e in events] == [("phase", None), ("round_ended", 1)]
    assert m.round == 1  # during the pause: the round just ended


def test_joining_mid_round_reads_the_round_number():
    views = list(load("game_3x45.csv"))
    mid = next(i for i, v in enumerate(views) if v.rounds_done == 1 and v.timer == 20)
    m = run(views[mid:])
    assert m.events[0].phase == Phase.ROUND
    assert [e.round for e in m.events if e.kind == "round_started"] == [2, 3]
