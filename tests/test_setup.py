import pytest

from agentic_utopia.game import memory_map as mm
from agentic_utopia.game.machine import GameView, Phase
from agentic_utopia.game.setup import SetupDriver, SetupError


def v(frame, **raw):
    base = {"rounds_total": 0, "seconds_per_round": 0, "timer": 0, "tick": 0, "rounds_done": 0, "flag": 0}
    return GameView.from_raw(frame, base | raw)


def presses(driver, phase, frames, **raw):
    out = []
    for f in frames:
        packet = driver.next_action(phase, v(f, **raw))
        if packet:
            out.append((f, packet["l_press"]))
    return out


def test_title_enter_waits_for_the_seed_frame():
    d = SetupDriver(rounds=2, seconds=30, title_enter_at=450)
    assert presses(d, Phase.TITLE, range(0, 460)) == [(450, "Enter")]


def test_title_enter_is_retried_if_the_game_ignores_it():
    d = SetupDriver(title_enter_at=0, retry_after=100)
    assert [f for f, _ in presses(d, Phase.TITLE, range(0, 250))] == [0, 100, 200]


def test_rounds_are_typed_digit_by_digit_then_confirmed_with_gaps():
    d = SetupDriver(rounds=15, seconds=60, key_gap=20)
    got = presses(d, Phase.SETUP_ROUNDS, range(1000, 1100), flag=mm.FLAG_SETUP)
    assert got == [(1000, "1"), (1020, "5"), (1040, "Enter")]


def test_seconds_entry_follows_and_is_checked_at_round_start():
    d = SetupDriver(rounds=3, seconds=45)
    presses(d, Phase.SETUP_ROUNDS, range(0, 100), flag=mm.FLAG_SETUP)
    got = presses(d, Phase.SETUP_SECONDS, range(100, 200), flag=mm.FLAG_SETUP, rounds_total=3)
    assert [k for _, k in got] == ["4", "5", "Enter"]
    assert d.next_action(Phase.ROUND, v(300, rounds_total=3, seconds_per_round=45, timer=45)) is None
    assert d.done


def test_a_rounds_mismatch_is_caught_on_the_next_screen():
    d = SetupDriver(rounds=3, seconds=45)
    presses(d, Phase.SETUP_ROUNDS, range(0, 100), flag=mm.FLAG_SETUP)
    with pytest.raises(SetupError, match="typed 3 rounds, game took 4"):
        d.next_action(Phase.SETUP_SECONDS, v(100, flag=mm.FLAG_SETUP, rounds_total=4))


def test_a_seconds_mismatch_is_caught_when_the_round_starts():
    d = SetupDriver(rounds=3, seconds=45)
    with pytest.raises(SetupError):
        d.next_action(Phase.ROUND, v(0, rounds_total=3, seconds_per_round=40, timer=40))


@pytest.mark.parametrize("kw", [{"rounds": 0}, {"rounds": 51}, {"seconds": 29}, {"seconds": 121}])
def test_out_of_range_setup_is_refused(kw):
    with pytest.raises(ValueError):
        SetupDriver(**kw)
