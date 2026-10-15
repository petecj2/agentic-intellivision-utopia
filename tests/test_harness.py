"""Step 7: captions, series arithmetic, replay/render launcher options, RAM fingerprints."""

from pathlib import Path

from agentic_utopia.config import BridgeConfig
from agentic_utopia.mame.launcher import bridge_env, build_argv
from agentic_utopia.play import ram_hash
from agentic_utopia.render import FPS, captions
from agentic_utopia.series import SeriesGame, SeriesReport


def test_captions_are_srt_at_game_time_divided_by_speedup():
    result = {"agents": {"L": "greedy", "R": "fisher"}, "command_log": [
        {"frame": int(FPS * 10), "side": "L", "what": "build crops at (5, 2)", "status": "succeeded", "reason": ""},
        {"frame": int(FPS * 20), "side": "R", "what": "anchor", "status": "failed", "reason": "not steering a boat"},
    ]}
    srt = captions(result, speedup=2).split("\n")
    assert srt[0] == "1" and srt[1].startswith("00:00:04,99") and srt[2] == "L (greedy): build crops at (5, 2)"
    assert srt[5].startswith("00:00:09,99") and "✗ not steering a boat" in srt[6]


def _report():
    r = SeriesReport("A", "B", 10, 30, "lockstep")
    r.games = [SeriesGame(400, "A", "B", {"L": 300, "R": 200}, "x"),
               SeriesGame(400, "B", "A", {"L": 250, "R": 260}, "x"),
               SeriesGame(405, "A", "B", {"L": 100, "R": 100}, "x"),
               SeriesGame(405, "B", "A", {"L": 300, "R": 100}, "x")]
    return r


def test_series_record_and_margins_follow_the_agent_across_seats():
    r = _report()
    assert r.record("A") == {"wins": 2, "draws": 1, "losses": 1}
    assert r.record("B") == {"wins": 1, "draws": 1, "losses": 2}
    assert r.margins("A") == [100, 10, 0, -200]


def test_series_seat_record_tallies_which_side_won():
    assert _report().seat_record() == {"L": 2, "R": 1, "draw": 1}


def test_series_text_reports_both_agents_and_the_seats():
    text = _report().text()
    assert "A " in text and "2W 1D 1L" in text and "left won 2, right won 1" in text


def test_replay_and_avi_reach_mame(tmp_path):
    log = tmp_path / "inputs.jsonl"
    log.write_text("")
    cfg = BridgeConfig(mame_bin=Path("/bin/mame"), replay=Path("relative/inputs.jsonl"), avi="render.avi")
    assert Path(bridge_env(cfg)["UTOPIA_BRIDGE_REPLAY"]).is_absolute()
    argv = build_argv(cfg, Path("relative/run"))
    assert argv[argv.index("-aviwrite") + 1] == "render.avi"
    assert Path(argv[argv.index("-snapshot_directory") + 1]).is_absolute()


def test_ram_hash_depends_on_contents_not_dict_order():
    a = {0x100: 1, 0x200: 2}
    assert ram_hash(a) == ram_hash({0x200: 2, 0x100: 1})
    assert ram_hash(a) != ram_hash({0x100: 1, 0x200: 3})
