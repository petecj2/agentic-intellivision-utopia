"""Drive the setup screens from the keypad, closed-loop.

Step 1 typed setup on fixed frames that happened to work. This waits for each
screen by its stage, types, confirms, and checks RAM took the number: the rounds
entry lands in ROUNDS_TOTAL on confirm, the seconds entry in SECONDS_PER_ROUND when
the first round starts.

Setup is always typed on the left controller: the game only takes it from player 1
(manual, and step 0 used only the left keypad).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..mame import protocol
from .machine import GameView, Phase

#: Ranges from the manual. Values outside them are refused here rather than
#: discovered as odd game behaviour.
ROUNDS_RANGE = (1, 50)
SECONDS_RANGE = (30, 120)


class SetupError(Exception):
    """The game did not take the setup that was typed."""


@dataclass(slots=True)
class SetupDriver:
    rounds: int = 10
    seconds: int = 30
    #: Frames between the start of one key press and the next. Presses last
    #: bridge.lua's press_frames (6); the rest is released time between keys.
    key_gap: int = 20
    #: Re-press Enter on the title if the game has not moved on after this long.
    retry_after: int = 120
    #: Earliest frame to press Enter on the title. The game has no hidden seed:
    #: everything random follows from input timing, and this first press is the
    #: earliest input (step 0). So this is the game's seed, chosen deliberately.
    title_enter_at: int = 400

    _queue: list[str] = field(default_factory=list)
    _typed_for: Phase | None = None
    _last_press: int = -10**9
    done: bool = False

    def __post_init__(self) -> None:
        lo, hi = ROUNDS_RANGE
        if not lo <= self.rounds <= hi:
            raise ValueError(f"rounds must be {lo}-{hi}, got {self.rounds}")
        lo, hi = SECONDS_RANGE
        if not lo <= self.seconds <= hi:
            raise ValueError(f"seconds must be {lo}-{hi}, got {self.seconds}")

    def next_action(self, phase: Phase, view: GameView) -> dict | None:
        """The packet to send now, or None for no change. Raises SetupError."""
        if self.done:
            return None
        if phase == Phase.SETUP_SECONDS and self._typed_for == Phase.SETUP_ROUNDS and not self._queue:
            if view.rounds_total != self.rounds:
                raise SetupError(f"typed {self.rounds} rounds, game took {view.rounds_total}")
        if phase == Phase.ROUND:
            if view.rounds_total != self.rounds or view.seconds_per_round != self.seconds:
                raise SetupError(
                    f"typed {self.rounds} x {self.seconds}s, game took "
                    f"{view.rounds_total} x {view.seconds_per_round}s"
                )
            self.done = True
            return None

        if (phase == Phase.TITLE and view.frame >= self.title_enter_at
                and view.frame - self._last_press >= self.retry_after):
            self._queue = ["Enter"]
            self._typed_for = Phase.TITLE
        elif phase in (Phase.SETUP_ROUNDS, Phase.SETUP_SECONDS) and self._typed_for != phase:
            number = self.rounds if phase == Phase.SETUP_ROUNDS else self.seconds
            self._queue = [*str(number), "Enter"]
            self._typed_for = phase

        if self._queue and view.frame - self._last_press >= self.key_gap:
            self._last_press = view.frame
            return protocol.action(l_press=self._queue.pop(0))
        return None
