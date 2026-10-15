"""Build step 2: which stage the game is in, from RAM alone.

    BOOT -> TITLE -> SETUP_ROUNDS -> SETUP_SECONDS -> ROUND <-> PAUSE -> GAME_OVER

``GameView`` decodes one state packet's raw words, statelessly. ``GameMachine``
follows the stages across packets and emits events for the transitions agents care
about (a round starting or ending, the game ending).

One stage needs history. The end-of-round pause looks like "timer 1, tick 0, at
least one round done", but so does the first tick of a round's last second. So the
machine enters PAUSE only when ``rounds_done`` actually increments, which is the
exact moment the game ends a round. A machine started with no history (joining
mid-game) falls back to the stateless reading for its first packet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from . import memory_map as mm
from .screen import decode_text


class Phase(StrEnum):
    BOOT = "boot"
    TITLE = "title"
    SETUP_ROUNDS = "setup_rounds"
    SETUP_SECONDS = "setup_seconds"
    ROUND = "round"
    PAUSE = "pause"
    GAME_OVER = "game_over"


@dataclass(slots=True, frozen=True)
class GameView:
    """One packet's game-level state. Everything here is a raw RAM fact."""

    frame: int
    rounds_total: int
    seconds_per_round: int
    timer: int
    tick: int
    rounds_done: int
    flag: int
    title_text: str

    @classmethod
    def from_raw(cls, frame: int, raw: dict[str, int]) -> "GameView":
        title = decode_text([raw.get(f"title{i}", 0) for i in range(len(mm.TITLE_WORDS))])
        return cls(
            frame=frame,
            rounds_total=raw.get("rounds_total", 0) & 0xFF,
            seconds_per_round=raw.get("seconds_per_round", 0) & 0xFF,
            timer=raw.get("timer", 0) & 0xFF,
            tick=raw.get("tick", 0) & 0xFF,
            rounds_done=raw.get("rounds_done", 0) & 0xFF,
            flag=raw.get("flag", 0) & 0xFF,
            title_text=title,
        )

    @property
    def rounds_left(self) -> int:
        """As the yellow number on screen: rounds not yet completed."""
        return max(0, self.rounds_total - self.rounds_done)

    def stateless_phase(self) -> Phase:
        """Best reading from this packet alone. Ambiguous for one tick per round."""
        if self.flag == mm.FLAG_GAME_OVER:
            return Phase.GAME_OVER
        if self.flag == mm.FLAG_SETUP:
            return Phase.SETUP_SECONDS if self.rounds_total else Phase.SETUP_ROUNDS
        if self.seconds_per_round == 0:
            return Phase.TITLE if self.title_text == "UTOPIA" else Phase.BOOT
        if self.timer == 0:
            # The turn length lands a frame before the timer is loaded; the round
            # has not started yet.
            return Phase.SETUP_SECONDS
        if self.timer == 1 and self.tick == 0 and self.rounds_done >= 1:
            return Phase.PAUSE
        return Phase.ROUND


@dataclass(slots=True, frozen=True)
class Event:
    frame: int
    kind: str  # "phase", "round_started", "round_ended", "game_over"
    phase: Phase
    round: int | None = None
    previous: Phase | None = None

    def to_dict(self) -> dict:
        d = {"frame": self.frame, "kind": self.kind, "phase": self.phase.value}
        if self.round is not None:
            d["round"] = self.round
        if self.previous is not None:
            d["previous"] = self.previous.value
        return d


@dataclass(slots=True)
class GameMachine:
    phase: Phase | None = None
    view: GameView | None = None
    events: list[Event] = field(default_factory=list)

    @property
    def round(self) -> int | None:
        """The round in play (1-based), or the one just ended during a pause."""
        if self.view is None or self.phase not in (Phase.ROUND, Phase.PAUSE, Phase.GAME_OVER):
            return None
        return self.view.rounds_done + (1 if self.phase == Phase.ROUND else 0)

    def update(self, view: GameView) -> list[Event]:
        """Feed one packet; returns the events it caused (also kept in ``events``)."""
        prev_view, prev_phase = self.view, self.phase
        candidate = view.stateless_phase()

        if prev_phase is None or prev_view is None:
            phase = candidate
        elif prev_phase == Phase.ROUND and candidate == Phase.PAUSE:
            # Only a real increment of rounds_done ends a round (see module doc).
            phase = Phase.PAUSE if view.rounds_done > prev_view.rounds_done else Phase.ROUND
        elif prev_phase == Phase.ROUND and view.rounds_done > prev_view.rounds_done:
            # Round ended between two packets and the game is already past the
            # stateless pause signature (can happen with sparse packets).
            phase = candidate if candidate != Phase.ROUND else Phase.PAUSE
        else:
            phase = candidate

        self.view = view
        new: list[Event] = []
        if phase != prev_phase:
            self.phase = phase
            new.append(Event(view.frame, "phase", phase, previous=prev_phase))
            if prev_phase == Phase.ROUND and phase in (Phase.PAUSE, Phase.GAME_OVER):
                new.append(Event(view.frame, "round_ended", phase, round=view.rounds_done))
            if phase == Phase.ROUND:
                new.append(Event(view.frame, "round_started", phase, round=view.rounds_done + 1))
            if phase == Phase.GAME_OVER:
                new.append(Event(view.frame, "game_over", phase, round=view.rounds_done))
        self.events.extend(new)
        return new
