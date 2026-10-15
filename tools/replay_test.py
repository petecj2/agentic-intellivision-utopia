"""Step 7: does a match replay identically from its input log?

    uv run python tools/replay_test.py [--realtime] [--window] [--rounds 2] [--seconds 30]

Plays greedy vs fisher (lockstep, or realtime at 1x with --realtime), then replays
the log in lockstep and compares RAM checkpoints and final scores.
"""

from __future__ import annotations

import argparse
import time

from agentic_utopia.agents.baselines import REGISTRY
from agentic_utopia.config import RUNS_DIR, BridgeConfig
from agentic_utopia.game.memory_map import watch_addresses
from agentic_utopia.game.state import RAM_RANGES
from agentic_utopia.mame.session import mame_session
from agentic_utopia.play import run_match, write_artifacts
from agentic_utopia.replay import run_replay

ap = argparse.ArgumentParser()
ap.add_argument("--realtime", action="store_true")
ap.add_argument("--window", action="store_true")
ap.add_argument("--rounds", type=int, default=2)
ap.add_argument("--seconds", type=int, default=30)
ap.add_argument("--left", default="greedy")
ap.add_argument("--right", default="fisher")
args = ap.parse_args()

run_dir = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-replaytest-{'realtime' if args.realtime else 'lockstep'}"
if args.realtime:
    cfg = BridgeConfig(port=0, mechanism="realtime", speed=1.0, window=args.window)
else:
    cfg = BridgeConfig(port=0, mechanism="block", speed=0, window=False)
t = time.time()
with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
    result = run_match(server, REGISTRY[args.left](), REGISTRY[args.right](), rounds=args.rounds, seconds=args.seconds)
write_artifacts(result, run_dir)
print(f"match ({result.mechanism}): final {result.final}, {len(result.inputs)} input events, "
      f"{len(result.checkpoints)} checkpoints, error={result.error}, {time.time() - t:.0f}s")

rcfg = BridgeConfig(port=0, mechanism="block", speed=0, window=False, replay=run_dir / "inputs.jsonl")
t = time.time()
with mame_session(rcfg, run_dir / "replay", watch_addresses(), RAM_RANGES) as server:
    rep = run_replay(server, run_dir)
print(f"replay: final {rep.final}, compared {rep.compared} checkpoints, mismatches {len(rep.mismatches)}"
      f"{' first at frame ' + str(rep.mismatches[0]) if rep.mismatches else ''}, error={rep.error}, {time.time() - t:.0f}s")
print("IDENTICAL" if rep.identical else "DIFFERENT")
print(run_dir)
