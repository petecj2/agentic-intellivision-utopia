"""Per-side command queues, merged into one packet per frame.

Each side runs at most one command at a time, in submission order. The two sides
are independent, so both players act at once, as in the real game.
"""

from __future__ import annotations

from collections import deque

from ..game.state import GameState
from ..mame import protocol
from .commands import Command


class Actuator:
    def __init__(self, side: str) -> None:
        self.side = side
        self.queue: deque[Command] = deque()
        self.done: list[Command] = []
        self.current: Command | None = None

    def submit(self, command: Command) -> Command:
        if command.side != self.side:
            raise ValueError(f"command for {command.side} submitted to {self.side}")
        self.queue.append(command)
        return command

    @property
    def idle(self) -> bool:
        return self.current is None and not self.queue

    def step(self, frame: int, state: GameState) -> dict:
        """This side's packet fields, prefixed ("l_disc", "r_press", ...)."""
        if self.current is None and self.queue:
            self.current = self.queue.popleft()
        if self.current is None:
            return {}
        fields = self.current.step(frame, state)
        if self.current.status in ("succeeded", "failed"):
            self.done.append(self.current)
            self.current = None
        p = self.side.lower()
        return {f"{p}_{k}": v for k, v in fields.items()}


class Motor:
    """Both sides' actuators."""

    def __init__(self) -> None:
        self.sides = {"L": Actuator("L"), "R": Actuator("R")}

    def submit(self, command: Command) -> Command:
        return self.sides[command.side].submit(command)

    @property
    def idle(self) -> bool:
        return all(a.idle for a in self.sides.values())

    def packet(self, frame: int, state: GameState) -> dict:
        fields: dict = {}
        for a in self.sides.values():
            fields |= a.step(frame, state)
        return protocol.action(**fields) if fields else protocol.noop()
