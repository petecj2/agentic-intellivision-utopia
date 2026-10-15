"""Step 3 boat experiment: launch, take control, sail, anchor; record RAM throughout.

    uv run python tools/boats.py

Left launches a fishing boat, right a PT boat. Each then steers its cursor onto its
boat in the harbour (found as BACKTAB card 9 / 8), presses 0 to take it, sails it
right/left and down, and presses 0 again to anchor. Right also builds housing, so
its score words get a value above 1 to be checked against. 2 rounds x 60 s.
Writes runs/<id>-boats/ram.jsonl in tools/record_ram.py's format.
"""

from __future__ import annotations

import json
import time

from agentic_utopia.config import RUNS_DIR, BridgeConfig
from agentic_utopia.game.machine import GameMachine, GameView, Phase
from agentic_utopia.game.memory_map import watch_addresses
from agentic_utopia.game.setup import SetupDriver
from agentic_utopia.mame import protocol
from agentic_utopia.mame.session import mame_session

from survey import BACKTAB, CURSOR, cell_of

RANGES = ((0x0100, 0x01EF), (0x0200, 0x035F))


def find_card(words, card, cols):
    for i in range(220):
        w = words[BACKTAB + i]
        if w & 0x0800 and ((w >> 3) & 0x3F) == card and (i % 20) in cols:
            return i // 20, i % 20
    return None


class Side:
    """A tiny step list per side: ('press', key) / ('steer', cell or callable) / ('hold', disc, n)."""

    def __init__(self, side, steps):
        self.side, self.steps, self.since, self.disc = side, list(steps), None, "NONE"
        self.log = []

    def step(self, frame, words):
        if not self.steps:
            return self._disc("NONE")
        kind, *arg = self.steps[0]
        p = self.side.lower()
        if self.since is None:
            self.since = frame
            self.log.append((frame, kind, arg))
        age = frame - self.since
        if kind == "press":
            if age == 0:
                return {f"{p}_press": arg[0]}
            if age >= 20:
                self._next()
            return {}
        if kind == "wait":
            if age >= arg[0]:
                self._next()
            return {}
        if kind == "hold":
            if age >= arg[1]:
                self._next()
                return self._disc("NONE")
            return self._disc(arg[0])
        if kind == "steer":
            target = arg[0](words) if callable(arg[0]) else arg[0]
            if target is None:
                self._next()
                return {}
            r, c = target
            x, y = words[CURSOR[self.side][0]], words[CURSOR[self.side][1]]
            dx, dy = ((8 * c + 8) << 8) - x, ((8 * r + 8) << 8) - y
            if abs(dx) > 0x180:
                return self._disc("Right" if dx > 0 else "Left")
            if abs(dy) > 0x180:
                return self._disc("Down" if dy > 0 else "Up")
            if cell_of(x, y) == (r, c):
                self._next()
            return self._disc("NONE")
        raise ValueError(kind)

    def _next(self):
        self.steps.pop(0)
        self.since = None

    def _disc(self, d):
        if d == self.disc:
            return {}
        self.disc = d
        return {f"{self.side.lower()}_disc": d}


def main() -> None:
    cfg = BridgeConfig(mechanism="block", speed=0, window=False, port=0)
    run_dir = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-boats"
    driver = SetupDriver(rounds=2, seconds=60)
    machine = GameMachine()
    left = Side("L", [
        ("press", "9"), ("press", "Enter"), ("wait", 30),
        ("steer", lambda w: find_card(w, 9, range(0, 10))),
        ("press", "0"), ("wait", 20),
        ("hold", "Right", 120), ("hold", "Down", 90), ("wait", 60),
        ("press", "0"), ("wait", 60),
        ("hold", "Up", 40),  # cursor again, not the boat?
    ])
    right = Side("R", [
        ("press", "8"), ("press", "Enter"), ("wait", 30),
        ("steer", lambda w: find_card(w, 8, range(10, 20))),
        ("press", "0"), ("wait", 20),
        ("hold", "Left", 120), ("hold", "Down", 90), ("wait", 60),
        ("press", "0"), ("wait", 60),
        ("steer", (3, 14)), ("press", "6"), ("press", "Enter"),  # housing on land
    ])
    with mame_session(cfg, run_dir, watch_addresses()) as server, (run_dir / "ram.jsonl").open("w") as out:
        server.wait_for_hello()
        while True:
            state = server.recv_state()
            view = GameView.from_raw(state.frame, state.raw)
            machine.update(view)
            if machine.phase == Phase.GAME_OVER:
                break
            words, rec = {}, {"frame": state.frame}
            if state.frame % 3 == 0:
                for lo, hi in RANGES:
                    server.send(protocol.read_range(lo, hi))
                    peek = server.recv_peek()
                    words |= peek.as_dict()
                    rec[f"{lo:04x}"] = "".join(f"{w:04x}" for w in peek.words)
                out.write(json.dumps(rec) + "\n")
            if machine.phase != Phase.ROUND or not words:
                packet = driver.next_action(machine.phase, view) if machine.phase != Phase.ROUND else None
                server.send(packet or protocol.noop())
                continue
            fields = left.step(state.frame, words) | right.step(state.frame, words)
            server.send(protocol.action(**fields) if fields else protocol.noop())
        server.send(protocol.quit_())
    for s in (left, right):
        print(s.side, [(f, k, a if not a or not callable(a[0]) else "fn") for f, k, a in s.log])
    print(run_dir)


if __name__ == "__main__":
    main()
