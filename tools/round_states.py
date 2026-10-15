"""Recover per-round state for a past match by replaying it (replays are exact).

    uv run python tools/round_states.py RUN_DIR [-o out.json]

Records, for each round end and both sides, what play.py records today: score,
total, gold, census and holdings (buildings, boats, rebels on the map). Read at the
same moment play.py reads it: as the next round starts, and 30 frames after game
over. Checks the replay is the same game and that score/total/census match the
match's own per-round log.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from agentic_utopia.config import BridgeConfig
from agentic_utopia.game.machine import GameMachine, GameView, Phase
from agentic_utopia.game.memory_map import watch_addresses
from agentic_utopia.game.state import RAM_RANGES, decode
from agentic_utopia.mame import protocol
from agentic_utopia.mame.session import mame_session
from agentic_utopia.play import AFTER_GAME_OVER, MatchResult, _record_round

ap = argparse.ArgumentParser()
ap.add_argument("run")
ap.add_argument("-o", "--output")
args = ap.parse_args()
run_dir = Path(args.run).resolve()
original = json.loads((run_dir / "result.json").read_text())

cfg = BridgeConfig(port=0, mechanism="block", speed=0, window=False, replay=run_dir / "inputs.jsonl")
rec = MatchResult(original["agents"], original["rounds"], original["seconds"], original["seed"])
machine, game_over_at = GameMachine(), None
with mame_session(cfg, run_dir / "round_states", watch_addresses(), RAM_RANGES) as server:
    server.wait_for_hello()
    while True:
        st = server.recv_state()
        view = GameView.from_raw(st.frame, st.raw)
        before = machine.phase
        machine.update(view)
        state = decode(st.ram)
        if machine.phase == Phase.GAME_OVER:
            game_over_at = game_over_at or st.frame
            if st.frame - game_over_at >= AFTER_GAME_OVER:
                _record_round(rec, view.rounds_done, state)
                break
        elif before == Phase.PAUSE and machine.phase == Phase.ROUND:
            _record_round(rec, view.rounds_done, state)
        server.send(protocol.noop())
    server.send(protocol.quit_())

mismatch = [r["round"] for r, o in zip(rec.per_round, original["per_round"])
            if any(r[s][k] != o[s][k] for s in "LR" for k in ("score", "total", "census"))]
print(f"{len(rec.per_round)} rounds recovered; matches the match's own log: {not mismatch and len(rec.per_round) == len(original['per_round'])}"
      + (f" (differs in rounds {mismatch})" if mismatch else ""))
out = Path(args.output) if args.output else run_dir / "round_states.json"
out.write_text(json.dumps({"agents": original["agents"], "rounds": original["rounds"], "seconds": original["seconds"],
                           "seed": original["seed"], "final": original["final"], "per_round": rec.per_round}, indent=1))
print(out)
