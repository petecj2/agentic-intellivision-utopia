"""The agent interface.

An agent is asked for its next command whenever its side's command queue is idle
during a round. It answers with a motor command (motor.commands) or None (nothing
for now; it will be asked again next frame). Long-running behaviour, such as
chasing fish, is a long-running command with a stop condition, so an agent never
needs per-frame control.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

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


#: What an agent may see. "full": everything decoded from RAM. "player": what a
#: human player could see, i.e. the whole screen (both islands, boats, fish, pirates,
#: both players' gold, the clock), their OWN census (side buttons), and BOTH players'
#: last-round scores and totals, which the end-of-round SCORES and TOTALS screens show
#: everyone. Hidden: the opponent's census, building counts and selected item. The motor commands always see everything: they are the
#: player's hands and eyes confirming a building appeared, not decisions.
VIEWS = ("full", "player")


def player_view(state: GameState, side: str) -> GameState:
    """``state`` as the player on ``side`` could see it (see VIEWS)."""
    other = "R" if side == "L" else "L"
    them = state.players[other]
    hidden = replace(them, census=None, counts={k: None for k in them.counts}, selected=None)
    return replace(state, players={side: state.players[side], other: hidden})


class Agent:
    """Base class. Subclasses set ``name`` and implement ``act``."""

    name = "agent"
    #: The other seat's agent name, set by the match before play: who it is playing, as a
    #: person knows who sits across (claude-strategy-memory-opp uses it). None if unknown.
    opponent_name: str | None = None

    def reset(self, side: str, rounds: int, seconds: int, seed: int = 0) -> None:
        self.side, self.rounds, self.seconds, self.seed = side, rounds, seconds, seed

    def act(self, obs: Observation) -> Command | None:
        raise NotImplementedError

    def on_result(self, command: Command) -> None:
        """Told when one of its commands finishes (succeeded or failed)."""
