"""Step 8a: crop survival across rounds, over several seeds.

    uv run python tools/measure_crop_survival.py [--seeds 400,405,410] [--rounds 6]

Left plants crops on nine squares in round 1, then nothing. For every crop, records
the round whose end it died at (or that it survived), and whether the round-1 score
counted the crops that died at that round's end (from the food part: the step 5
model's food score with and without them).
"""

from __future__ import annotations

import argparse
import collections
import json

from agentic_utopia.motor.actuator import Actuator
from agentic_utopia.motor.commands import Build
from experiment import run

SQUARES = [(8, 3), (8, 4), (8, 5), (7, 4), (7, 5), (6, 4), (6, 5), (7, 6), (5, 4)]


def make(rounds):
    def experiment():
        io = yield {}
        act = Actuator("L")
        for sq in SQUARES:
            act.submit(Build("L", item="crops", square=sq))
        died, alive_before, scores = {}, set(), {}
        prev_done = 0
        while True:
            frame, words, state = io
            fields = act.step(frame, state) if not act.idle else {}
            crops = {(s.row, s.col) for s in state.islands["L"] if s.contents == "crops"}
            done = words[0x018E] & 0xFF
            if done != prev_done:  # a round just ended: who vanished in the last frames?
                for sq in alive_before - crops:
                    died.setdefault(sq, done)
                scores[done] = None
                prev_done = done
            for sq in alive_before - crops:
                died.setdefault(sq, done + 1 if (words[0x018D] & 0xFF) > 1 else done + 1)
            alive_before = crops if crops else alive_before - set(died)
            if done in scores and scores[done] is None and (words[0x018D] & 0xFF) > 1:
                scores[done] = state.players["L"].last_score
            if done >= rounds:
                break
            io = yield fields
        return {"died_at_end_of_round": {str(k): v for k, v in died.items()},
                "survived": [list(s) for s in SQUARES if s not in died], "scores": scores}
    return experiment


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="400,405,410")
    ap.add_argument("--rounds", type=int, default=6)
    a = ap.parse_args()
    lifetimes = collections.Counter()
    allout = {}
    for seed in map(int, a.seeds.split(",")):
        out, run_dir = run(make(a.rounds), rounds=a.rounds + 1, seconds=30, seed=seed, tag=f"cropsurv{seed}")
        allout[seed] = out
        for sq, r in out["died_at_end_of_round"].items():
            lifetimes[r] += 1
        lifetimes[f">{a.rounds}"] += len(out["survived"])
        print(f"seed {seed}: died at end of round {sorted(out['died_at_end_of_round'].values())}, "
              f"survived {len(out['survived'])}; round scores {out['scores']}", flush=True)
    print("crop lifetimes (rounds lived, all seeds):", dict(sorted(lifetimes.items(), key=lambda kv: str(kv[0]))))
    open(run_dir.parent / "crop_survival.json", "w").write(json.dumps(allout, indent=1))
