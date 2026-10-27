"""One match between two agents: setup, every round, game over.

Step 6 needs this to try the baselines against each other. Step 7's match harness
builds on it (seat swapping, many matches, MP4s, reports).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .agents.base import Agent, Observation
from .game.machine import GameMachine, GameView, Phase
from .game.setup import SetupDriver
from .game.state import decode
from .mame import protocol
from .mame.bridge import BridgeServer
from .mame.protocol import InputEvent
from .motor.actuator import Motor

AFTER_GAME_OVER = 30  # frames to wait for the final scores to land
#: A RAM checkpoint is kept for every frame that is a multiple of this (and seen).
CHECKPOINT_EVERY = 30


def ram_hash(words: dict[int, int]) -> str:
    """Short, order-independent-of-dict fingerprint of the shipped RAM."""
    import hashlib

    h = hashlib.blake2b(digest_size=8)
    for addr in sorted(words):
        h.update(addr.to_bytes(2, "little") + words[addr].to_bytes(2, "little"))
    return h.hexdigest()


@dataclass
class MatchResult:
    agents: dict[str, str]
    rounds: int
    seconds: int
    seed: int
    #: per round: {"round": n, "L": {...}, "R": {...}} read when the round's pause ends
    per_round: list[dict] = field(default_factory=list)
    final: dict[str, int] = field(default_factory=dict)
    commands: dict[str, dict[str, int]] = field(default_factory=dict)
    #: every finished command: frame, side, what, status, reason, frames taken
    command_log: list[dict] = field(default_factory=list)
    inputs: list[InputEvent] = field(default_factory=list)
    #: frame -> RAM fingerprint, every CHECKPOINT_EVERY frames that a state arrived on
    checkpoints: dict[int, str] = field(default_factory=dict)
    mechanism: str = ""
    view: str = "player"
    #: external agents' protocol problems, by side
    violations: dict[str, list[str]] = field(default_factory=dict)
    #: [round, start frame, end frame] for every round (for play-by-play timing)
    round_frames: list[list[int]] = field(default_factory=list)
    #: anything an agent chose to log, by side (the planner logs its plan and forecast each round)
    agent_notes: dict[str, list] = field(default_factory=dict)
    error: str | None = None

    @property
    def winner(self) -> str | None:
        if not self.final or self.final["L"] == self.final["R"]:
            return None
        return "L" if self.final["L"] > self.final["R"] else "R"

    def to_dict(self) -> dict:
        return {"agents": self.agents, "rounds": self.rounds, "seconds": self.seconds, "seed": self.seed,
                "mechanism": self.mechanism, "view": self.view,
                "per_round": self.per_round, "final": self.final, "winner": self.winner,
                "commands": self.commands, "violations": self.violations, "error": self.error,
                "round_frames": self.round_frames, "agent_notes": self.agent_notes,
                "command_log": self.command_log}


#: Seconds to wait for each frame from the bridge in lockstep (see run_match).
LOCKSTEP_STEP_TIMEOUT = 600.0


def run_match(server: BridgeServer, left: Agent, right: Agent, *, rounds: int, seconds: int,
              seed: int = 400, step_timeout: float = 30.0, on_round=None, view: str = "player") -> MatchResult:
    """``view``: what agents are shown, "player" (a player's-eye view, the default) or
    "full" (all of RAM); see agents.base.VIEWS. For every agent so far the two give
    identical games (PLAN.md section 7.10): none reads the opponent's hidden numbers."""
    from .agents.base import VIEWS, player_view

    if view not in VIEWS:
        raise ValueError(f"view must be one of {VIEWS}, got {view!r}")
    view_mode = view
    agents = {"L": left, "R": right}
    for side, agent in agents.items():
        agent.reset(side, rounds, seconds, seed)
        agent.opponent_name = agents["R" if side == "L" else "L"].name
    result = MatchResult({s: a.name for s, a in agents.items()}, rounds, seconds, seed)
    result.commands = {s: {"succeeded": 0, "failed": 0} for s in agents}
    result.view = view
    machine, motor = GameMachine(), Motor()
    driver = SetupDriver(rounds=rounds, seconds=seconds, title_enter_at=seed)
    seen_done: set[int] = set()
    game_over_at = None
    result.mechanism = server.wait_for_hello(timeout=step_timeout).mechanism
    if result.mechanism == "block":
        # Lockstep: the emulator only ever waits on us, so a slow frame is a loaded machine,
        # not a dead bridge. 16 lockstep 30-round games at once (each MAME spinning while
        # its agents think, two-level planning from round 19) passed 30 s (2026-10-20).
        step_timeout = max(step_timeout, LOCKSTEP_STEP_TIMEOUT)
    for agent in agents.values():
        if hasattr(agent, "set_mechanism"):  # external agents: block in lockstep only
            agent.set_mechanism(result.mechanism)
    try:
        while True:
            st = server.recv_state(timeout=step_timeout)
            result.inputs.extend(st.events)
            if st.frame % CHECKPOINT_EVERY == 0 and st.ram:
                result.checkpoints[st.frame] = ram_hash(st.ram)
            gv = GameView.from_raw(st.frame, st.raw)
            before = machine.phase
            for event in machine.update(gv):
                if event.kind == "round_started":
                    result.round_frames.append([event.round, event.frame, None])
                elif event.kind == "round_ended" and result.round_frames:
                    result.round_frames[-1][2] = event.frame
            state = decode(st.ram)
            if machine.phase == Phase.GAME_OVER:
                game_over_at = game_over_at or st.frame
                if st.frame - game_over_at >= AFTER_GAME_OVER:
                    result.final = {s: state.players[s].total_score for s in agents}
                    _record_round(result, gv.rounds_done, state)
                    break
                server.send(protocol.noop())
                continue
            if before == Phase.PAUSE and machine.phase == Phase.ROUND:
                _record_round(result, gv.rounds_done, state)
                if on_round:
                    on_round(result.per_round[-1])
            if machine.phase != Phase.ROUND:
                packet = driver.next_action(machine.phase, gv) if not driver.done else None
                server.send(packet or protocol.noop())
                continue
            for side, agent in agents.items():
                act = motor.sides[side]
                for cmd in act.done:
                    if id(cmd) not in seen_done:
                        seen_done.add(id(cmd))
                        result.commands[side][cmd.status] += 1
                        result.command_log.append({"frame": cmd.finished_at, "side": side, "what": cmd.describe(),
                                                   "status": cmd.status, "reason": cmd.reason, "frames": cmd.frames})
                        agent.on_result(cmd)
                if act.idle:
                    seen = player_view(state, side) if view_mode == "player" else state
                    obs = Observation(st.frame, side, gv.rounds_done + 1, gv.rounds_total,
                                      gv.seconds_per_round, gv.timer, seen)
                    cmd = agent.act(obs)
                    if cmd is not None:
                        motor.submit(cmd)
            server.send(motor.packet(st.frame, state))
    except Exception as exc:  # report, don't lose the partial result
        result.error = f"{type(exc).__name__}: {exc}"
    try:
        server.send(protocol.quit_())
    except Exception:
        pass
    for side, agent in agents.items():
        if hasattr(agent, "finish"):
            agent.finish(result.final)
        if getattr(agent, "violations", None):
            result.violations[side] = list(agent.violations)
        if getattr(agent, "notes", None):
            result.agent_notes[side] = list(agent.notes)
    return result


def _record_round(result: MatchResult, rnd: int, state) -> None:
    if result.per_round and result.per_round[-1]["round"] == rnd:
        return
    from .game.economy import Holdings

    def side(s, p):
        h = Holdings.from_state(state, s)
        pt = sum(1 for b in state.boats if b.owner == s and b.kind == "pt_boat")
        return {"score": p.last_score, "total": p.total_score, "gold": p.gold, "census": p.census,
                # what's on the map, so graphs can show why a curve bends
                "holdings": {"factory": h.factories, "school": h.schools, "hospital": h.hospitals,
                             "housing": h.housing, "crops": h.crops, "fort": h.forts,
                             "fishing_boat": h.fishing_boats, "pt_boat": pt, "rebels": h.rebels}}

    result.per_round.append({"round": rnd, **{s: side(s, p) for s, p in state.players.items()}})


def write_artifacts(result: MatchResult, run_dir: Path) -> None:
    (run_dir / "result.json").write_text(json.dumps(result.to_dict(), indent=1) + "\n")
    (run_dir / "checkpoints.json").write_text(json.dumps({str(k): v for k, v in result.checkpoints.items()}) + "\n")
    with (run_dir / "inputs.jsonl").open("w") as f:
        for e in result.inputs:
            f.write(json.dumps(e.to_dict()) + "\n")
