"""Spawn and tear down the MAME subprocess. Ported from agentic-pac-man."""

from __future__ import annotations

import os
import subprocess
import zlib
from pathlib import Path
from types import TracebackType

from ..config import BRIDGE_LUA, CART_CRC32, BridgeConfig


class MameNotFound(Exception):
    pass


class RomNotFound(Exception):
    pass


def check_prerequisites(cfg: BridgeConfig) -> None:
    """Fail early, with something actionable, rather than mid-handshake."""
    if cfg.mame_bin is None:
        raise MameNotFound("MAME not found. `brew install mame`, or set MAME_BIN=/path/to/mame")
    missing = [p for p in (cfg.cart_path, cfg.bios_path) if not p.is_file()]
    if missing:
        raise RomNotFound(
            "missing: " + ", ".join(str(p) for p in missing) + "\n\n"
            "The cartridge and BIOS are copyrighted and not distributed with this project.\n"
            "See PLAN.md section 7.1 for where step 0 got them and their checksums."
        )


def cart_crc_ok(cfg: BridgeConfig) -> bool:
    return zlib.crc32(cfg.cart_path.read_bytes()) == CART_CRC32


def build_argv(cfg: BridgeConfig, run_dir: Path) -> list[str]:
    """The MAME command line.

    nvram/cfg/diff go into the run directory so nothing leaks between runs. snap
    goes there too, so snapshots and any -aviwrite output land with the run.
    """
    assert cfg.mame_bin is not None, "call check_prerequisites() first"
    run_dir = Path(run_dir).resolve()  # MAME runs with the run dir as its cwd
    argv = [
        str(cfg.mame_bin),
        "intv",
        "-rompath", str(cfg.rom_dir),
        "-cart", str(cfg.cart_path),
        "-autoboot_script", str(BRIDGE_LUA),
        "-autoboot_delay", "0",
        "-nvram_directory", str(run_dir / "nvram"),
        "-cfg_directory", str(run_dir / "cfg"),
        "-diff_directory", str(run_dir / "diff"),
        "-snapshot_directory", str(run_dir / "snap"),
        "-skip_gameinfo",
    ]
    argv += ["-nothrottle"] if cfg.speed <= 0 else ["-speed", f"{cfg.speed:g}"]
    argv += ["-window", "-nomaximize"] if cfg.window else ["-video", "none"]
    if not cfg.sound:
        argv += ["-sound", "none"]
    if cfg.avi:
        argv += ["-aviwrite", cfg.avi]
    return argv


def bridge_env(
    cfg: BridgeConfig,
    watch: dict[str, int] | None = None,
    ranges: tuple[tuple[int, int], ...] = (),
) -> dict[str, str]:
    """-autoboot_script takes no arguments, so config reaches Lua by environment."""
    env = os.environ | {
        "UTOPIA_BRIDGE_HOST": cfg.host,
        "UTOPIA_BRIDGE_PORT": str(cfg.port),
        "UTOPIA_BRIDGE_MECHANISM": cfg.mechanism,
        "UTOPIA_BRIDGE_FRAME_SKIP": str(cfg.frame_skip),
        "UTOPIA_BRIDGE_PRESS_FRAMES": str(cfg.press_frames),
    }
    if watch:
        env["UTOPIA_BRIDGE_WATCH"] = ",".join(f"{n}:{a:x}" for n, a in watch.items())
    if ranges:
        env["UTOPIA_BRIDGE_RANGES"] = ",".join(f"{lo:x}-{hi:x}" for lo, hi in ranges)
    if cfg.segment_frames:
        env["UTOPIA_BRIDGE_SEGMENT_FRAMES"] = str(cfg.segment_frames)
    if cfg.replay:
        env["UTOPIA_BRIDGE_REPLAY"] = str(Path(cfg.replay).resolve())  # MAME runs in the run dir
    return env


class MameProcess:
    """A running MAME, torn down on context exit."""

    def __init__(
        self,
        cfg: BridgeConfig,
        run_dir: Path,
        watch: dict[str, int] | None = None,
        ranges: tuple[tuple[int, int], ...] = (),
    ) -> None:
        self.cfg = cfg
        self.run_dir = Path(run_dir).resolve()
        self.watch = watch
        self.ranges = ranges
        self.argv = build_argv(cfg, self.run_dir)
        self.log_path = run_dir / "mame.log"
        self._proc: subprocess.Popen[bytes] | None = None
        self._log = None

    def start(self) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._log = self.log_path.open("wb")
        self._proc = subprocess.Popen(
            self.argv,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=bridge_env(self.cfg, self.watch, self.ranges),
            cwd=str(self.run_dir),
        )

    def poll(self) -> int | None:
        return self._proc.poll() if self._proc else None

    def tail_log(self, lines: int = 25) -> str:
        if not self.log_path.is_file():
            return "(no MAME log)"
        text = self.log_path.read_text(errors="replace").splitlines()
        return "\n".join(text[-lines:]) or "(MAME log is empty)"

    def stop(self, timeout: float = 5.0) -> None:
        if self._proc is not None and self._proc.poll() is None:
            # bridge.lua exits MAME itself after `quit`; give it a moment first.
            try:
                self._proc.wait(timeout)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout)
        if self._log is not None:
            self._log.close()
            self._log = None

    def __enter__(self) -> "MameProcess":
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()
