"""Harness for step 4 measurements: run a game and drive it from a generator.

An experiment is a generator function taking no arguments. Each frame of the round
it is sent ``(frame, words, state)`` (state = game.state.decode(words)) and yields
the packet fields for that frame (``{}`` for none). Setup is done for it. It ends by
returning (StopIteration); its return value is handed back by ``run``.

    def exp():
        frame, words, state = yield {}
        ...
        return results

Lockstep and headless by default, so measurements are frame-exact and fast.
"""

from __future__ import annotations

import time

from agentic_utopia.config import RUNS_DIR, BridgeConfig
from agentic_utopia.game.machine import GameMachine, GameView, Phase
from agentic_utopia.game.memory_map import watch_addresses
from agentic_utopia.game.setup import SetupDriver
from agentic_utopia.game.state import RAM_RANGES, decode
from agentic_utopia.mame import protocol
from agentic_utopia.mame.session import mame_session


CURSOR = {"L": (0x032F, 0x0330), "R": (0x0337, 0x0338)}
SELECTED = {"L": 0x0189, "R": 0x018A}
NO_SELECTION = 0x14


# Helpers follow one convention: they take the latest io = (frame, words, state),
# are driven with ``io = yield from helper(io, ...)``, and return the newest io.
# Experiments start with ``io = yield {}`` to get their first io.


def wait(io, n, fields=None):
    """Let n frames pass, sending ``fields`` on the first (default: nothing)."""
    for i in range(n):
        io = yield (fields or {}) if i == 0 else {}
    return io


def press(io, side, key, frames=6):
    """Pulse a key for ``frames`` and return as soon as it is sent."""
    p = side.lower()
    return (yield {f"{p}_press": key, f"{p}_press_frames": frames})


def steer_cardinal(io, side, tx, ty, tol=0x180):
    """Crude axis-by-axis steering of a cursor to integer pixel (tx, ty), then settle."""
    p, held = side.lower(), "NONE"
    while True:
        _, words, _ = io
        x, y = words[CURSOR[side][0]], words[CURSOR[side][1]]
        dx, dy = (tx << 8) - x, (ty << 8) - y
        want = ("Right" if dx > 0 else "Left") if abs(dx) > tol else \
               ("Down" if dy > 0 else "Up") if abs(dy) > tol else "NONE"
        fields = {f"{p}_disc": want} if want != held else {}
        held = want
        if want == "NONE":
            return (yield from wait(io, 8, fields))
        io = yield fields


def run(experiment, *, rounds: int = 1, seconds: int = 120, seed: int = 400, tag: str = "exp",
        window: bool = False):
    cfg = (BridgeConfig(port=0) if window
           else BridgeConfig(mechanism="block", speed=0, window=False, port=0))
    run_dir = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    driver = SetupDriver(rounds=rounds, seconds=seconds, title_enter_at=seed)
    machine = GameMachine()
    gen = experiment()
    started = False
    result = None
    with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
        server.wait_for_hello()
        while True:
            st = server.recv_state()
            view = GameView.from_raw(st.frame, st.raw)
            machine.update(view)
            if machine.phase != Phase.ROUND:
                if started and machine.phase == Phase.GAME_OVER:
                    raise RuntimeError("game ended before the experiment finished; give it more rounds")
                # Before the first round: setup. Between rounds: nothing, and the
                # experiment simply resumes when the next round starts.
                server.send((driver.next_action(machine.phase, view) if not started else None) or protocol.noop())
                continue
            try:
                if not started:
                    next(gen)
                    started = True
                fields = gen.send((st.frame, st.ram, decode(st.ram)))
            except StopIteration as stop:
                result = stop.value
                break
            server.send(protocol.action(**fields) if fields else protocol.noop())
        server.send(protocol.quit_())
    return result, run_dir
