"""Step 8a: the agent wire protocol (v1), for agents in other processes or languages.

Newline-delimited JSON over TCP. The host listens; the agent connects (spawned by
the host with UTOPIA_AGENT_HOST / UTOPIA_AGENT_PORT / UTOPIA_AGENT_SIDE in its
environment, or started by hand).

    agent -> host   {"type": "hello", "protocol": 1, "name": "my-agent"}
    host  -> agent  {"type": "start", "side": "L", "rounds": 10, "seconds": 30, "seed": 400}
    host  -> agent  {"type": "observe", "id": 7, ...the game state, see observation()...}
    agent -> host   {"type": "command", "id": 7, "cmd": "build", "item": "housing", "square": [5, 2]}
    host  -> agent  {"type": "result", "what": "build housing at (5, 2)", "status": "succeeded", "reason": ""}
    host  -> agent  {"type": "bye", "final": {"L": 527, "R": 488}}

Commands (``cmd``):
    build       item (fort|factory|crops|school|hospital|housing), square [row, col]
    launch      kind (fishing_boat|pt_boat)
    rebels      (no arguments) rebels land on the opponent's island
    take_boat   cell [row, col] or null for our boat nearest the cursor
    anchor      (no arguments)
    steer       x, y: integer pixels
    chase_fish  until_gold (stop once gold reaches it) and/or seconds (stop after)
    wait        frames (default 30): nothing now; the host asks again after that long

The host asks (``observe``) only when the seat has nothing running. In lockstep it
waits for the answer; in realtime it doesn't, so a slow agent loses its own time but
never stalls the other seat.

These helpers turn the host's objects into wire JSON and back. They are also what
lets a Python agent rebuild an Observation and reuse a built-in agent unchanged
(examples/builtin_agent.py), which is how the protocol is checked: the same agent
plays the same game in or out of process.
"""

from __future__ import annotations

from typing import Any

from ..game.state import Boat, GameState, MovingObject, Player, Square
from ..motor import commands as mc
from .base import Observation

PROTOCOL = 1
#: Frames the host waits before asking again after a ``wait`` without ``frames``.
DEFAULT_WAIT = 30


class WireError(Exception):
    """A packet that doesn't follow the protocol."""


def _player(p: Player) -> dict:
    return {"gold": p.gold, "census": p.census, "total_score": p.total_score, "last_score": p.last_score,
            "counts": p.counts, "selected": p.selected}


def observation(obs: Observation, request_id: int) -> dict:
    st = obs.state
    other = "R" if obs.side == "L" else "L"
    return {
        "type": "observe", "id": request_id, "frame": obs.frame, "side": obs.side,
        "round": obs.round, "rounds_total": obs.rounds_total, "seconds_per_round": obs.seconds_per_round,
        "timer": obs.timer,
        "players": {s: _player(st.players[s]) for s in ("L", "R")},
        "me": obs.side, "opponent": other,
        "islands": {s: [[q.row, q.col, q.contents] for q in st.islands[s]] for s in ("L", "R")},
        "boats": [[b.owner, b.kind, b.row, b.col] for b in st.boats],
        "objects": [[o.slot, o.kind, o.x88, o.y88] for o in st.objects],
        "cursors": {s: (None if c is None else [c.slot, c.kind, c.x88, c.y88]) for s, c in st.cursors.items()},
    }


def to_observation(msg: dict) -> Observation:
    """Rebuild an Observation from an ``observe`` packet (for Python agents)."""
    players = {s: Player(s, p["gold"], p["census"], p["total_score"], p["last_score"], dict(p["counts"]),
                         p["selected"]) for s, p in msg["players"].items()}
    islands = {s: [Square(r, c, contents) for r, c, contents in sq] for s, sq in msg["islands"].items()}
    boats = [Boat(owner, kind, r, c) for owner, kind, r, c in msg["boats"]]
    objects = [MovingObject(slot, kind, x >> 8, y >> 8, x, y) for slot, kind, x, y in msg["objects"]]
    by_slot = {o.slot: o for o in objects}
    cursors = {s: (None if c is None else by_slot.get(c[0], MovingObject(c[0], c[1], c[2] >> 8, c[3] >> 8, c[2], c[3])))
               for s, c in msg["cursors"].items()}
    state = GameState(players, islands, boats, objects, cursors)
    return Observation(msg["frame"], msg["side"], msg["round"], msg["rounds_total"], msg["seconds_per_round"],
                       msg["timer"], state)


def command_to_wire(cmd: mc.Command | None, wait_frames: int = 1) -> dict:
    """A host-side Command as wire fields (for Python agents answering ``observe``)."""
    if cmd is None:
        return {"cmd": "wait", "frames": wait_frames}
    if isinstance(cmd, mc.Build):
        return {"cmd": "build", "item": cmd.item, "square": list(cmd.square)}
    if isinstance(cmd, mc.Launch):
        return {"cmd": "launch", "kind": cmd.kind}
    if isinstance(cmd, mc.BuyRebels):
        return {"cmd": "rebels"}
    if isinstance(cmd, mc.TakeBoat):
        return {"cmd": "take_boat", "cell": list(cmd.cell) if cmd.cell else None}
    if isinstance(cmd, mc.Anchor):
        return {"cmd": "anchor"}
    if isinstance(cmd, mc.SteerTo):
        return {"cmd": "steer", "x": cmd.x, "y": cmd.y}
    if isinstance(cmd, mc.ChaseFish):
        raise WireError("ChaseFish with a Python stop condition can't cross the wire; send until_gold / seconds")
    raise WireError(f"no wire form for {type(cmd).__name__}")


def command_from_wire(side: str, msg: dict, frame: int) -> tuple[mc.Command | None, int]:
    """(command, frames to wait) from a ``command`` packet. Raises WireError."""
    cmd = msg.get("cmd")
    try:
        if cmd == "wait":
            return None, max(1, int(msg.get("frames", DEFAULT_WAIT)))
        if cmd == "build":
            return mc.Build(side, item=str(msg["item"]), square=tuple(int(v) for v in msg["square"])), 0
        if cmd == "launch":
            return mc.Launch(side, kind=str(msg["kind"])), 0
        if cmd == "rebels":
            return mc.BuyRebels(side), 0
        if cmd == "take_boat":
            cell = msg.get("cell")
            return mc.TakeBoat(side, cell=tuple(int(v) for v in cell) if cell else None), 0
        if cmd == "anchor":
            return mc.Anchor(side), 0
        if cmd == "steer":
            x, y = float(msg["x"]), float(msg["y"])
            return mc.SteerTo(side, x=int(x) if x.is_integer() else x, y=int(y) if y.is_integer() else y), 0
        if cmd == "chase_fish":
            until_gold = msg.get("until_gold")
            seconds = msg.get("seconds")
            budget = int(float(seconds) * 60) if seconds is not None else None
            return mc.ChaseFish(side, stop=_chase_stop(side, until_gold, budget)), 0
    except (KeyError, TypeError, ValueError) as exc:
        raise WireError(f"bad {cmd!r} command: {exc}") from exc
    raise WireError(f"unknown command {cmd!r}")


def _chase_stop(side: str, until_gold: Any, budget: int | None):
    """Stop once gold reaches ``until_gold``, or after ``budget`` frames (the condition
    is checked once per frame while the chase runs)."""
    seen = [0]

    def stop(state: GameState) -> bool:
        seen[0] += 1
        if until_gold is not None and state.players[side].gold >= int(until_gold):
            return True
        return budget is not None and seen[0] >= budget

    return stop
