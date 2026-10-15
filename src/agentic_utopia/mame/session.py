"""Start MAME with the bridge attached and hand back a connected server.

Every command that talks to the emulator does the same dance: listen first, launch
MAME, wait for bridge.lua to call back, and on failure show the MAME log. This is
that dance, once.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..config import BridgeConfig
from .bridge import BridgeServer
from .launcher import MameProcess, check_prerequisites


class SessionError(Exception):
    """MAME started but bridge.lua never connected. Carries the MAME log tail."""


@contextmanager
def mame_session(
    cfg: BridgeConfig,
    run_dir: Path,
    watch: dict[str, int] | None = None,
    ranges: tuple[tuple[int, int], ...] = (),
) -> Iterator[BridgeServer]:
    check_prerequisites(cfg)
    with BridgeServer(cfg.host, cfg.port) as server:
        cfg.port = server.port
        with MameProcess(cfg, run_dir, watch, ranges) as mame:
            try:
                server.accept(timeout=cfg.connect_timeout)
            except Exception as exc:
                raise SessionError(
                    f"bridge never connected: {exc}\nMAME exit code: {mame.poll()}\n"
                    f"MAME log tail ({mame.log_path}):\n{mame.tail_log()}"
                ) from exc
            yield server
