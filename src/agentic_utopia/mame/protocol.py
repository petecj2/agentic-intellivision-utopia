"""Wire protocol between bridge.lua (client) and Python (server).

Newline-delimited JSON, ported from agentic-pac-man. Lua does I/O only; Python
decodes everything. Decoding is tolerant: unknown fields are ignored and missing
ones fall back to defaults.

Differences from Pac-Man:

* Two sides, ``L`` (left island, player 1) and ``R`` (right island, player 2).
* An action sets each side's held disc direction and/or pulses one key. Python ->
  Lua packets must stay flat (bridge.lua's decoder is flat-only), hence keys like
  ``l_disc`` and ``r_press`` rather than nested objects.
* RAM is 16-bit words, so a range read carries 4 hex digits per word.
* Every state packet carries the input changes bridge.lua applied since the last
  one, stamped with MAME's frame number. That is the replay log.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

PROTOCOL_VERSION = 1

SIDES = ("L", "R")

#: MAME's names for the 16 digital disc directions (step 0, PLAN.md section 7.1).
DISC_DIRECTIONS = (
    "Up", "Up-Up-Right", "Up-Right", "Right-Up-Right",
    "Right", "Right-Down-Right", "Down-Right", "Down-Down-Right",
    "Down", "Down-Down-Left", "Down-Left", "Left-Down-Left",
    "Left", "Left-Up-Left", "Up-Left", "Up-Up-Left",
)
NO_DISC = "NONE"

#: Keypad keys plus the three distinct side buttons.
KEYS = ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "Clear", "Enter",
        "Upper", "Lower-Left", "Lower-Right")

#: Every field bridge.lua should bind per controller.
ALL_INPUTS = frozenset(DISC_DIRECTIONS) | frozenset(KEYS)


class PacketType(StrEnum):
    # Lua -> Python
    HELLO = "hello"
    STATE = "state"
    PEEK = "peek"
    LOG = "log"
    BYE = "bye"
    # Python -> Lua
    ACTION = "action"
    READ = "read"
    SNAP = "snap"
    QUIT = "quit"


# --------------------------------------------------------------------------
# Lua -> Python
# --------------------------------------------------------------------------


@dataclass(slots=True)
class Hello:
    protocol: int = 0
    mame_version: str = "unknown"
    game: str = "unknown"
    mechanism: str = "unknown"
    press_frames: int = 0
    #: Per side: "digital", "analog" or "unbound". Must be "digital".
    disc_mode: dict[str, str] = field(default_factory=dict)
    #: Per side: the MAME field names bound.
    inputs: dict[str, list[str]] = field(default_factory=dict)
    api: dict[str, str] = field(default_factory=dict)

    def missing_inputs(self) -> dict[str, list[str]]:
        """Per side, the expected inputs bridge.lua failed to bind."""
        return {
            side: sorted(ALL_INPUTS - set(self.inputs.get(side, [])))
            for side in SIDES
            if ALL_INPUTS - set(self.inputs.get(side, []))
        }


@dataclass(slots=True, frozen=True)
class InputEvent:
    """One input change, applied by bridge.lua from ``frame`` onwards."""

    frame: int
    side: str
    name: str
    on: bool

    @classmethod
    def parse(cls, text: str) -> "InputEvent":
        # "frame side name value"; names contain hyphens but never spaces.
        frame, side, name, value = text.split(" ")
        return cls(int(frame), side, name, value == "1")

    def to_dict(self) -> dict[str, Any]:
        return {"frame": self.frame, "side": self.side, "input": self.name, "on": self.on}


@dataclass(slots=True)
class State:
    frame: int = 0
    raw: dict[str, int] = field(default_factory=dict)
    #: address -> word, for the RAM ranges bridge.lua was asked to ship (else empty)
    ram: dict[int, int] = field(default_factory=dict)
    disc: dict[str, str] = field(default_factory=dict)
    events: list[InputEvent] = field(default_factory=list)
    paused: bool = False


@dataclass(slots=True)
class Peek:
    """Reply to a range READ: 16-bit word values from ``base`` upwards."""

    frame: int = 0
    base: int = 0
    words: list[int] = field(default_factory=list)

    @classmethod
    def from_hex(cls, frame: int, base: int, blob: str) -> "Peek":
        if len(blob) % 4:
            raise ProtocolError(f"peek hex length {len(blob)} is not a whole number of words")
        return cls(frame, base, [int(blob[i:i + 4], 16) for i in range(0, len(blob), 4)])

    def as_dict(self) -> dict[int, int]:
        return {self.base + i: w for i, w in enumerate(self.words)}


@dataclass(slots=True)
class Log:
    level: str = "info"
    msg: str = ""


@dataclass(slots=True)
class Bye:
    reason: str = ""


Inbound = Hello | State | Peek | Log | Bye


class ProtocolError(Exception):
    """A packet that cannot be understood at all."""


def decode(line: str) -> Inbound:
    try:
        obj = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"not JSON: {line[:200]!r}") from exc
    if not isinstance(obj, dict):
        raise ProtocolError(f"expected a JSON object, got {type(obj).__name__}")

    match obj.get("type"):
        case PacketType.HELLO:
            return Hello(
                protocol=_as_int(obj.get("protocol"), 0),
                mame_version=str(obj.get("mame_version", "unknown")),
                game=str(obj.get("game", "unknown")),
                mechanism=str(obj.get("mechanism", "unknown")),
                press_frames=_as_int(obj.get("press_frames"), 0),
                disc_mode={str(k): str(v) for k, v in _as_dict(obj.get("disc_mode")).items()},
                inputs={
                    str(k): [str(n) for n in v] if isinstance(v, list) else []
                    for k, v in _as_dict(obj.get("inputs")).items()
                },
                api={str(k): str(v) for k, v in _as_dict(obj.get("api")).items()},
            )
        case PacketType.STATE:
            events = obj.get("events")
            return State(
                frame=_as_int(obj.get("frame"), 0),
                raw={str(k): _as_int(v, 0) for k, v in _as_dict(obj.get("raw")).items()},
                disc={str(k): str(v) for k, v in _as_dict(obj.get("disc")).items()},
                ram=_decode_ranges(_as_dict(obj.get("ram"))),
                events=[InputEvent.parse(e) for e in events] if isinstance(events, list) else [],
                paused=bool(obj.get("paused", False)),
            )
        case PacketType.PEEK:
            return Peek.from_hex(
                _as_int(obj.get("frame"), 0), _as_int(obj.get("base"), 0), str(obj.get("hex", ""))
            )
        case PacketType.LOG:
            return Log(level=str(obj.get("level", "info")), msg=str(obj.get("msg", "")))
        case PacketType.BYE:
            return Bye(reason=str(obj.get("reason", "")))
        case kind:
            raise ProtocolError(f"unknown packet type {kind!r}")


def _decode_ranges(ranges: dict[Any, Any]) -> dict[int, int]:
    """{"0100": hex, ...} -> {address: word}, 4 hex digits per word."""
    words: dict[int, int] = {}
    for base, blob in ranges.items():
        start = int(str(base), 16)
        blob = str(blob)
        if len(blob) % 4:
            raise ProtocolError(f"ram range {base} is not a whole number of words")
        for i in range(0, len(blob), 4):
            words[start + i // 4] = int(blob[i:i + 4], 16)
    return words


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError:
            return default
    return default


def _as_dict(value: Any) -> dict[Any, Any]:
    return value if isinstance(value, dict) else {}


# --------------------------------------------------------------------------
# Python -> Lua
# --------------------------------------------------------------------------


def encode(packet: dict[str, Any]) -> bytes:
    """One outbound packet, newline-terminated, no whitespace for the Lua parser."""
    return (json.dumps(packet, separators=(",", ":")) + "\n").encode("utf-8")


def action(
    *,
    l_disc: str | None = None,
    r_disc: str | None = None,
    l_press: str | None = None,
    r_press: str | None = None,
    l_press_frames: int | None = None,
    r_press_frames: int | None = None,
) -> dict[str, Any]:
    """Change held disc directions and/or pulse keys. Omitted means unchanged.

    A disc direction is held until changed (``NO_DISC`` releases it). A key is
    pulsed for ``*_press_frames`` (default: bridge.lua's ``press_frames``) and then
    released.
    """
    packet: dict[str, Any] = {"type": PacketType.ACTION.value}
    for name, n in (("l_press_frames", l_press_frames), ("r_press_frames", r_press_frames)):
        if n is not None:
            if n < 1:
                raise ValueError(f"{name} must be >= 1, got {n}")
            packet[name] = n
    for name, value, allowed in (
        ("l_disc", l_disc, DISC_DIRECTIONS + (NO_DISC,)),
        ("r_disc", r_disc, DISC_DIRECTIONS + (NO_DISC,)),
        ("l_press", l_press, KEYS),
        ("r_press", r_press, KEYS),
    ):
        if value is None:
            continue
        if value not in allowed:
            raise ValueError(f"{name}={value!r} is not one of {', '.join(allowed)}")
        packet[name] = value
    return packet


def noop() -> dict[str, Any]:
    """Advance with every input unchanged."""
    return {"type": PacketType.ACTION.value}


def read_range(lo: int, hi: int) -> dict[str, Any]:
    """Ask for every word in [lo, hi]. Answered with a PEEK; still owes an action."""
    if hi < lo:
        raise ValueError(f"hi ({hi:#x}) must be >= lo ({lo:#x})")
    return {"type": PacketType.READ.value, "lo": lo, "hi": hi}


def snap() -> dict[str, Any]:
    """Save a PNG snapshot into the run's snap directory. Still owes an action."""
    return {"type": PacketType.SNAP.value}


def quit_() -> dict[str, Any]:
    return {"type": PacketType.QUIT.value}
