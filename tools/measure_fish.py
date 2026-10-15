"""Step 6: how fishing pays. Chase fish with a fishing boat and log every gold gain.

    uv run python tools/measure_fish.py

Left launches a fishing boat, takes it, and then each frame steers at the nearest
fish, stopping (disc released) once within STOP_AT pixels. Every frame logs the
boat, the fish, whether the boat is moving, and gold; analysis pairs each gold
increase with the boat-to-fish offset at that moment.
"""

from __future__ import annotations

import json
import math

from agentic_utopia.motor import steer
from agentic_utopia.motor.actuator import Actuator
from agentic_utopia.motor.commands import Launch, TakeBoat
from experiment import run

STOP_AT = 3.0


def experiment():
    io = yield {}
    act = Actuator("L")
    act.submit(Launch("L", kind="fishing_boat"))
    act.submit(TakeBoat("L"))
    while not act.idle:
        frame, words, state = io
        io = yield act.step(frame, state)
    log, held = [], "NONE"
    for _ in range(60 * 200):
        frame, words, state = io
        boat = state.cursors["L"]
        fish = state.of_kind("fish")
        gold = state.players["L"].gold
        rec = {"f": frame, "gold": gold, "boat": [boat.x88, boat.y88] if boat else None,
               "boat_kind": boat.kind if boat else None,
               "fish": [[o.slot, o.x88, o.y88] for o in fish],
               "pirates": [[o.x88, o.y88] for o in state.of_kind("pirate")], "held": held}
        log.append(rec)
        want = "NONE"
        if boat is not None and boat.kind == "fishing_boat" and fish:
            near = min(fish, key=lambda o: math.hypot(o.x88 - boat.x88, o.y88 - boat.y88))
            d = math.hypot(near.x88 - boat.x88, near.y88 - boat.y88) / 256
            if d > STOP_AT:
                want = steer.best_direction((near.x88 - boat.x88) / 256, (near.y88 - boat.y88) / 256)
        fields = {"l_disc": want} if want != held else {}
        held = want
        io = yield fields
    return log


def analyse(log):
    gains, prev = [], None
    for i, rec in enumerate(log):
        if prev is not None and rec["gold"] > prev["gold"] and rec["boat"] and rec["fish"]:
            bx, by = rec["boat"]
            near = min(rec["fish"], key=lambda o: math.hypot(o[1] - bx, o[2] - by))
            moving = log[i - 1]["boat"] != rec["boat"]
            gains.append({"f": rec["f"], "gain": rec["gold"] - prev["gold"],
                          "dx": round((near[1] - bx) / 256, 1), "dy": round((near[2] - by) / 256, 1), "moving": moving})
        prev = rec
    print(f"gold gains: {len(gains)} over {len(log) / 60:.0f} s; total {sum(g['gain'] for g in gains)}")
    for g in gains[:40]:
        print("  ", g)
    # fish speed
    by_slot = {}
    for rec in log:
        for s, x, y in rec["fish"]:
            by_slot.setdefault(s, []).append((rec["f"], x / 256, y / 256))
    for s, tr in by_slot.items():
        steps = [math.hypot(b[1] - a[1], b[2] - a[2]) / max(1, b[0] - a[0]) for a, b in zip(tr, tr[1:]) if b[0] - a[0] <= 3]
        moving = [v for v in steps if v > 0]
        if moving:
            print(f"fish slot {s}: moving {len(moving)}/{len(steps)} frames, mean speed {sum(moving)/len(moving):.3f} px/frame, max {max(moving):.3f}")
    # distance over time while 'stopped near'
    close = sum(1 for r in log if r["boat"] and r["fish"] and min(math.hypot(o[1] - r["boat"][0], o[2] - r["boat"][1]) for o in r["fish"]) / 256 <= 6)
    print(f"frames with a fish within 6 px: {close}/{len(log)}")


if __name__ == "__main__":
    log, run_dir = run(experiment, rounds=2, seconds=120, tag="fish")
    (run_dir / "fish.json").write_text(json.dumps(log))
    analyse(log)
    print(run_dir)
