"""Step 7: play a recorded match back from its input log, and check it is the same game.

bridge.lua's replay mode sets every input from the match's inputs.jsonl on the
frame it was logged; Python only watches. The replay is the same game if its RAM
checkpoints and final scores match the original's. Replays run in lockstep, so
they can be shown at any speed, or rendered to video, without changing the game.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .game.machine import GameMachine, GameView, Phase
from .game.state import decode
from .mame import protocol
from .mame.bridge import BridgeServer
from .play import AFTER_GAME_OVER, CHECKPOINT_EVERY, ram_hash


@dataclass
class ReplayResult:
    final: dict[str, int] = field(default_factory=dict)
    compared: int = 0
    mismatches: list[int] = field(default_factory=list)
    original_final: dict[str, int] = field(default_factory=dict)
    last_frame: int = 0
    error: str | None = None

    @property
    def identical(self) -> bool:
        return (self.error is None and self.compared > 0 and not self.mismatches
                and self.final == self.original_final)


def load_match(run_dir: Path) -> tuple[dict, dict[int, str]]:
    result = json.loads((run_dir / "result.json").read_text())
    cps = json.loads((run_dir / "checkpoints.json").read_text()) if (run_dir / "checkpoints.json").exists() else {}
    return result, {int(k): v for k, v in cps.items()}


def run_replay(server: BridgeServer, run_dir: Path, *, step_timeout: float = 30.0, on_phase=None,
               before_step=None) -> ReplayResult:
    """``before_step(frame)`` runs before each frame is let through; since the replay
    is lockstep, blocking in it holds emulation (render uses this for backpressure)."""
    original, checkpoints = load_match(run_dir)
    out = ReplayResult(original_final=original.get("final", {}))
    machine = GameMachine()
    game_over_at = None
    server.wait_for_hello(timeout=step_timeout)
    try:
        while True:
            st = server.recv_state(timeout=step_timeout)
            out.last_frame = st.frame
            if st.frame % CHECKPOINT_EVERY == 0 and st.frame in checkpoints and st.ram:
                out.compared += 1
                if ram_hash(st.ram) != checkpoints[st.frame]:
                    out.mismatches.append(st.frame)
            view = GameView.from_raw(st.frame, st.raw)
            for event in machine.update(view):
                if on_phase and event.kind == "phase":
                    on_phase(event, view)
            if machine.phase == Phase.GAME_OVER:
                game_over_at = game_over_at or st.frame
                if st.frame - game_over_at >= AFTER_GAME_OVER:
                    state = decode(st.ram)
                    out.final = {s: p.total_score for s, p in state.players.items()}
                    break
            if before_step:
                before_step(st.frame)
            server.send(protocol.noop())
    except Exception as exc:
        out.error = f"{type(exc).__name__}: {exc}"
    try:
        server.send(protocol.quit_())
    except Exception:
        pass
    return out
