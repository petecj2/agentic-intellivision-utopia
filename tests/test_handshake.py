from agentic_utopia.mame import mock
from agentic_utopia.mame.bridge import BridgeServer
from agentic_utopia.mame.handshake import PHASES, SessionPlan, run_session, write_artifacts


def run_mock(plan=None):
    with BridgeServer("127.0.0.1", 0) as server:
        mock.spawn("127.0.0.1", server.port)
        server.accept(timeout=10.0)
        return run_session(server, plan, step_timeout=10.0)


def test_setup_presses_type_rounds_and_seconds():
    keys = [k for _, k in SessionPlan(rounds=15, seconds=60).setup_presses()]
    assert keys == ["Enter", "1", "5", "Enter", "6", "0", "Enter"]


def test_mock_session_passes_and_finds_each_cursor():
    report = run_mock()
    assert report.verdict() == (True, [])
    assert report.driven_by("L") == [mock.CURSOR["L"][0], mock.CURSOR["L"][1]]
    assert report.driven_by("R") == [mock.CURSOR["R"][0], mock.CURSOR["R"][1]]
    assert mock.CLOCK in report.background


def test_every_press_and_release_comes_back_frame_stamped():
    plan = SessionPlan()
    report = run_mock(plan)
    enter = [e for e in report.events if e.name == "Enter" and e.side == "L"]
    assert [e.on for e in enter] == [True, False] * 3
    assert enter[1].frame - enter[0].frame == 6  # press_frames
    assert enter[0].frame == plan.title_enter_at


def test_a_cursor_moved_by_both_discs_is_not_credited_to_either():
    report = run_mock()
    # Fake a word that moved in an L phase and an R phase: it belongs to neither.
    from agentic_utopia.mame.handshake import WordStats
    for phase in PHASES:
        if phase.side:
            report.phases[phase.name][0x0200] = WordStats(0, 1, changes=1)
    assert 0x0200 not in report.driven_by("L") + report.driven_by("R")


def test_artifacts_include_the_replay_log(tmp_path):
    report = run_mock()
    write_artifacts(report, tmp_path)
    lines = (tmp_path / "inputs.jsonl").read_text().splitlines()
    assert len(lines) == len(report.events) > 0
    assert '"passed": true' in (tmp_path / "report.json").read_text()
