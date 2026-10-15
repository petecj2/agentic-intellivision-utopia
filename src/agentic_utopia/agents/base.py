"""The agent interface.

An agent is asked for its next command whenever its side's command queue is idle
during a round. It answers with a motor command (motor.commands) or None (nothing
for now; it will be asked again next frame). Long-running behaviour, such as
chasing fish, is a long-running command with a stop condition, so an agent never
needs per-frame control.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..game.state import GameState
from ..motor.commands import Command


@dataclass(slots=True, frozen=True)
class Observation:
    frame: int
    side: str
    round: int            # 1-based, the round in play
    rounds_total: int
    seconds_per_round: int
    timer: int            # seconds left in this round
    state: GameState

    @property
    def me(self):
        return self.state.players[self.side]

    @property
    def opponent(self):
        return self.state.players["R" if self.side == "L" else "L"]


class Agent:
    """Base class. Subclasses set ``name`` and implement ``act``."""

    name = "agent"

    def reset(self, side: str, rounds: int, seconds: int, seed: int = 0) -> None:
        self.side, self.rounds, self.seconds, self.seed = side, rounds, seconds, seed

    def act(self, obs: Observation) -> Command | None:
        raise NotImplementedError

    def on_result(self, command: Command) -> None:
        """Told when one of its commands finishes (succeeded or failed)."""
