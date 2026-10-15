"""Step 8a: how long do crops last? (The manual says about 3 rounds.)

    uv run python tools/measure_crops.py [--rounds 8] [--seconds 30]

Left builds crops on three squares early in round 1 and then does nothing; every
frame, the contents of those squares are logged against the round. Rebels can also
remove crops, so each disappearance is reported with what replaced it.
"""

from __future__ import annotations

import argparse
import json

from agentic_utopia.motor.actuator import Actuator
from agentic_utopia.motor.commands import Build
from experiment import run

SQUARES = [(8, 4), (8, 5), (7, 4)]  # near the left cursor's start


def make(rounds):
    def experiment():
        io = yield {}
        act = Actuator("L")
        for sq in SQUARES:
            act.submit(Build("L", item="crops", square=sq))
        planted = {}
        events = []
        last = {}
        rnd_seen = None
        while True:
            frame, words, state = io
            if not act.idle:
                fields = act.step(frame, state)
            else:
                fields = {}
            contents = {(s.row, s.col): s.contents for s in state.islands["L"] if (s.row, s.col) in SQUARES}
            done = words[0x018E] & 0xFF  # rounds completed
            for sq, c in contents.items():
                if c == "crops" and sq not in planted:
                    planted[sq] = (frame, done + 1)
                if sq in last and last[sq] != c:
                    events.append({"frame": frame, "round": done + 1, "square": list(sq), "from": last[sq], "to": c,
                                   "timer": words[0x018D] & 0xFF})
                last[sq] = c
            if done >= rounds - 1 and (words[0x018D] & 0xFF) <= 2:
                return {"planted": {str(k): v for k, v in planted.items()}, "events": events}
            io = yield fields
    return experiment


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--seconds", type=int, default=30)
    a = ap.parse_args()
    out, run_dir = run(make(a.rounds), rounds=a.rounds, seconds=a.seconds, tag="crops")
    (run_dir / "crops.json").write_text(json.dumps(out, indent=1))
    print("planted:", out["planted"])
    for e in out["events"]:
        print(f"  round {e['round']} (timer {e['timer']:2d}s)  square {tuple(e['square'])}: {e['from']} -> {e['to']}")
    print(run_dir)
