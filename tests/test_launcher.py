from pathlib import Path

from agentic_utopia.config import BridgeConfig
from agentic_utopia.mame.launcher import bridge_env, build_argv


def cfg(**kw):
    return BridgeConfig(mame_bin=Path("/bin/mame"), **kw)


def test_watch_live_is_a_window_at_real_speed():
    argv = build_argv(cfg(), Path("/run"))
    assert argv[1] == "intv"
    assert "-window" in argv and "-video" not in argv
    assert argv[argv.index("-speed") + 1] == "1"


def test_headless_unthrottled():
    argv = build_argv(cfg(window=False, speed=0), Path("/run"))
    assert argv[argv.index("-video") + 1] == "none" and "-nothrottle" in argv


def test_per_run_directories_include_snapshots():
    argv = build_argv(cfg(), Path("/run"))
    for flag in ("-nvram_directory", "-cfg_directory", "-diff_directory", "-snapshot_directory"):
        assert argv[argv.index(flag) + 1].startswith("/run/")


def test_env_carries_config_and_watch_list():
    env = bridge_env(cfg(mechanism="block", press_frames=4), {"cursor_lx": 0x32F})
    assert env["UTOPIA_BRIDGE_MECHANISM"] == "block"
    assert env["UTOPIA_BRIDGE_PRESS_FRAMES"] == "4"
    assert env["UTOPIA_BRIDGE_WATCH"] == "cursor_lx:32f"
