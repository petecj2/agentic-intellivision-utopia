"""Step 2's end-to-end check: play a whole game with nobody at the controls.

Setup is driven closed-loop, then nothing is pressed until the game ends. The
stage machine's events are checked against what the setup asked for: the right
number of rounds, each the right length, each followed by a pause, then game over.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .game.machine import Event, GameMachine, GameView, Phase
from .game.memory_map import watch_addresses
from .game.state import decode
from .game.setup import SetupDriver, SetupError
from .mame import protocol
from .mame.bridge import BridgeServer
from .mame.protocol import InputEvent

FPS = 60  # the intv screen runs at ~59.92 Hz; near enough for length checks
#: How long to keep watching after game over, to see that it stays over.
AFTER_GAME_OVER = 120


@dataclass(slots=True)
class PhaseRun:
    rounds: int
    seconds: int
    events: list[Event] = field(default_factory=list)
    inputs: list[InputEvent] = field(default_factory=list)
    last_frame: int = 0
    max_frame_gap: int = 0
    #: (round, {side: (gold, census, last_score, total_score)}) as each pause ends
    scored: list[tuple[int, dict]] = field(default_factory=list)
    error: str | None = None

    def of_kind(self, kind: str) -> list[Event]:
        return [e for e in self.events if e.kind == kind]

    def round_lengths(self) -> list[int]:
        starts = {e.round: e.frame for e in self.of_kind("round_started")}
        ends = {e.round: e.frame for e in self.of_kind("round_ended")}
        return [ends[r] - starts[r] for r in sorted(starts) if r in ends]

    def pause_lengths(self) -> list[int]:
        out, began = [], None
        for e in self.of_kind("phase"):
            if e.phase == Phase.PAUSE:
                began = e.frame
            elif began is not None:
                out.append(e.frame - began)
                began = None
        return out

    def problems(self) -> list[str]:
        p: list[str] = []
        if self.error:
            p.append(self.error)
        order = [e.phase for e in self.of_kind("phase")]
        expected = [Phase.BOOT, Phase.TITLE, Phase.SETUP_ROUNDS, Phase.SETUP_SECONDS] + \
            [Phase.ROUND, Phase.PAUSE] * self.rounds + [Phase.GAME_OVER]
        if order != expected:
            p.append("stage sequence was " + " > ".join(order) + "; expected " + " > ".join(expected))
        started = [e.round for e in self.of_kind("round_started")]
        if started != list(range(1, self.rounds + 1)):
            p.append(f"rounds started: {started}, expected 1..{self.rounds}")
        want = self.seconds * FPS
        for n, length in enumerate(self.round_lengths(), 1):
            if abs(length - want) > FPS:  # within a second
                p.append(f"round {n} lasted {length} frames, expected ~{want}")
        if not self.of_kind("game_over"):
            p.append("never reached game over")
        return p


def run_game(
    server: BridgeServer,
    driver: SetupDriver,
    *,
    max_frames: int,
    step_timeout: float = 30.0,
    on_event=None,
) -> PhaseRun:
    run = PhaseRun(driver.rounds, driver.seconds)
    machine = GameMachine()
    server.wait_for_hello(timeout=step_timeout)
    game_over_at: int | None = None
    try:
        while True:
            state = server.recv_state(timeout=step_timeout)
            run.inputs.extend(state.events)
            if run.last_frame:
                run.max_frame_gap = max(run.max_frame_gap, state.frame - run.last_frame)
            run.last_frame = state.frame
            view = GameView.from_raw(state.frame, state.raw)
            was = machine.phase
            for event in machine.update(view):
                if event.kind == "phase" and was == Phase.PAUSE and state.ram:
                    g = decode(state.ram)
                    run.scored.append((view.rounds_done, {
                        s: (p.gold, p.census, p.last_score, p.total_score) for s, p in g.players.items()}))
                run.events.append(event)
                if on_event:
                    on_event(event, view)
                if event.kind == "game_over":
                    game_over_at = state.frame
            if state.frame >= max_frames:
                run.error = f"stopped at max_frames={max_frames} before the game ended"
                break
            if game_over_at is not None and state.frame - game_over_at >= AFTER_GAME_OVER:
                break
            server.send(driver.next_action(machine.phase, view) or protocol.noop())
    except SetupError as exc:
        run.error = f"setup failed: {exc}"
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc} (at frame {run.last_frame})"
    try:
        server.send(protocol.quit_())
    except Exception:
        pass
    return run


def max_frames_for(rounds: int, seconds: int) -> int:
    """A generous backstop: setup, every round, a 10 s allowance per pause."""
    return 1200 + rounds * (seconds + 10) * FPS + AFTER_GAME_OVER


def write_artifacts(run: PhaseRun, run_dir: Path) -> None:
    with (run_dir / "inputs.jsonl").open("w") as f:
        for e in run.inputs:
            f.write(json.dumps(e.to_dict()) + "\n")
    with (run_dir / "events.jsonl").open("w") as f:
        for e in run.events:
            f.write(json.dumps(e.to_dict()) + "\n")


def describe(event: Event, view: GameView) -> str | None:
    """One line per stage change, for printing as the game goes."""
    if event.kind != "phase":
        return None
    t = f"frame {event.frame:6d}  {event.phase.value:<14}"
    if event.phase == Phase.ROUND:
        t += f" round {view.rounds_done + 1}/{view.rounds_total}, {view.timer}s on the clock"
    elif event.phase == Phase.PAUSE:
        t += f" round {view.rounds_done}/{view.rounds_total} over"
    elif event.phase == Phase.SETUP_SECONDS:
        t += f" game took {view.rounds_total} rounds"
    return t


__all__ = ["PhaseRun", "run_game", "max_frames_for", "write_artifacts", "describe", "watch_addresses"]
