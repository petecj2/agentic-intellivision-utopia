"""A stand-in for bridge.lua, so the Python half of step 1 can be tested without MAME.

Speaks bridge.lua's wire protocol and fakes just enough of Utopia to make the
handshake meaningful: a clock word that ticks on its own, and two cursors whose
coordinates move only while their own side's disc is held.

What it proves: framing, packet decode, range reads, snapshots, the input-event
log, the phase schedule and the differential tally. What it cannot prove: that
MAME's Lua API binds, or anything about real Utopia RAM. Its hello says it is a mock.
"""

from __future__ import annotations

import json
import socket
import threading
from dataclasses import dataclass, field

from .protocol import ALL_INPUTS, DISC_DIRECTIONS, KEYS, NO_DISC, PROTOCOL_VERSION

#: Fake addresses, chosen inside the ranges the handshake samples.
CLOCK = 0x0110
CURSOR = {"L": (0x0120, 0x0121), "R": (0x0122, 0x0123)}

#: (dx, dy) per game tick for the four cardinal directions; enough for the mock.
_STEP = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}


@dataclass
class FakeUtopia:
    frame: int = 0
    press_frames: int = 6
    ram: dict[int, int] = field(default_factory=dict)
    disc: dict[str, str] = field(default_factory=lambda: {"L": NO_DISC, "R": NO_DISC})
    press: dict[str, tuple[str, int] | None] = field(default_factory=lambda: {"L": None, "R": None})
    applied: dict[tuple[str, str], int] = field(default_factory=dict)
    events: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.ram[CLOCK] = 0
        for side, (ax, ay) in CURSOR.items():
            self.ram[ax], self.ram[ay] = (40 if side == "L" else 120), 50

    def apply_inputs(self) -> None:
        """Same contract as bridge.lua: re-apply every input, log only changes."""
        for side in ("L", "R"):
            p = self.press[side]
            if p and self.frame >= p[1]:
                self.press[side] = p = None
            for name in sorted(ALL_INPUTS):
                on = int(name == self.disc[side]) if name in DISC_DIRECTIONS else int(bool(p) and p[0] == name)
                if self.applied.get((side, name), 0) != on:
                    self.events.append(f"{self.frame} {side} {name} {on}")
                    self.applied[(side, name)] = on

    def tick(self) -> None:
        self.frame += 1
        if self.frame % 60 == 0:
            self.ram[CLOCK] = (self.ram[CLOCK] + 1) & 0xFFFF
        if self.frame % 3 == 0:  # the 20 Hz game tick
            for side, (ax, ay) in CURSOR.items():
                dx, dy = _STEP.get(self.disc[side], (0, 0))
                self.ram[ax] = (self.ram[ax] + dx) & 0xFFFF
                self.ram[ay] = (self.ram[ay] + dy) & 0xFFFF


class MockMame:
    """Connects to the bridge server and plays the role of bridge.lua."""

    def __init__(self, host: str, port: int) -> None:
        self.host, self.port = host, port
        self.game = FakeUtopia()
        self._sock: socket.socket | None = None
        self._buf = bytearray()
        self.stopped = False

    def connect(self, timeout: float = 10.0) -> None:
        self._sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def _send(self, packet: dict) -> None:
        assert self._sock is not None
        try:
            self._sock.sendall((json.dumps(packet, separators=(",", ":")) + "\n").encode())
        except OSError:
            self.stopped = True  # the server hangs up right after `quit`, as with bridge.lua

    def _recv_line(self, timeout: float) -> str | None:
        assert self._sock is not None
        self._sock.settimeout(timeout)
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                line = self._buf[:nl]
                del self._buf[: nl + 1]
                return line.decode().strip()
            try:
                chunk = self._sock.recv(65536)
            except (socket.timeout, OSError):
                return None
            if not chunk:
                return None
            self._buf.extend(chunk)

    def run(self, max_frames: int = 100_000, timeout: float = 10.0) -> None:
        names = sorted(ALL_INPUTS)
        self._send({
            "type": "hello", "protocol": PROTOCOL_VERSION, "mame_version": "mock-0.0",
            "game": "intv (mock)", "mechanism": "mock", "press_frames": self.game.press_frames,
            "disc_mode": {"L": "digital", "R": "digital"},
            "inputs": {"L": names, "R": names}, "api": {"machine": "mock"},
        })
        g = self.game
        for _ in range(max_frames):
            if self.stopped:
                return
            g.tick()
            events, g.events = g.events, []
            self._send({"type": "state", "frame": g.frame, "raw": {}, "disc": dict(g.disc),
                        "events": events, "paused": False})
            # Answer reads and snaps inline until the owed action arrives.
            while True:
                line = self._recv_line(timeout)
                if line is None:
                    return
                act = json.loads(line)
                kind = act.get("type")
                if kind == "quit":
                    self._send({"type": "bye", "reason": "quit requested"})
                    self.stopped = True
                    return
                if kind == "read":
                    words = "".join(f"{g.ram.get(a, 0):04x}" for a in range(act["lo"], act["hi"] + 1))
                    self._send({"type": "peek", "frame": g.frame, "base": act["lo"], "hex": words})
                    continue
                if kind == "snap":
                    self._send({"type": "log", "level": "info", "msg": f"snapshot at frame {g.frame}"})
                    continue
                if kind == "action":
                    for side, prefix in (("L", "l_"), ("R", "r_")):
                        if (d := act.get(prefix + "disc")) is not None:
                            g.disc[side] = d
                        if (k := act.get(prefix + "press")) in KEYS:
                            g.press[side] = (k, g.frame + g.press_frames)
                    g.apply_inputs()
                break
            g.apply_inputs()

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None


def spawn(host: str, port: int, **kwargs) -> threading.Thread:
    """Run a MockMame in a daemon thread. Used by the CLI and the tests."""

    def _target() -> None:
        mock = MockMame(host, port)
        try:
            mock.connect()
            mock.run(**kwargs)
        finally:
            mock.close()

    thread = threading.Thread(target=_target, name="mock-mame", daemon=True)
    thread.start()
    return thread
