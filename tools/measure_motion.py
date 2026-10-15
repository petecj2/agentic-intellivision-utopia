"""Step 4: cursor motion, and the gap needed between releasing the disc and a key.

    uv run python tools/measure_motion.py
"""

from __future__ import annotations

import json
import math

from agentic_utopia.mame.protocol import DISC_DIRECTIONS
from experiment import CURSOR, NO_SELECTION, SELECTED, press, run, steer_cardinal, wait

CENTRE = (76, 48)   # open water between the islands: cell (5, 9)
WATER = (80, 80)    # cell (9, 9)


def pos(io, side):
    w = io[1]
    return w[CURSOR[side][0]], w[CURSOR[side][1]]


def sel(io):
    return io[1][SELECTED["L"]] & 0xFF


def experiment():
    io = yield {}
    out = {"release_gap": [], "motion": {}, "bounds": {}}

    # 1. Disc released, then r frames, then a key: does the key register?
    for r in range(0, 10):
        for _ in range(3):
            io = yield from steer_cardinal(io, "L", *WATER)
            if sel(io) != NO_SELECTION:
                io = yield from press(io, "L", "Enter", 8)
                io = yield from wait(io, 20)
            io = yield from wait(io, 20, {"l_disc": "Up"})
            if r == 0:  # release and press in the same packet
                io = yield {"l_disc": "NONE", "l_press": "4", "l_press_frames": 8}
            else:
                io = yield from wait(io, r, {"l_disc": "NONE"})
                io = yield from press(io, "L", "4", 8)
            io = yield from wait(io, 20)
            out["release_gap"].append({"gap": r, "ok": sel(io) == 4})

    # 2. Kinematics in each direction: hold 90 frames, then release and watch 30.
    for d in DISC_DIRECTIONS:
        io = yield from steer_cardinal(io, "L", *CENTRE)
        trace = [pos(io, "L")]
        io = yield {"l_disc": d}
        for _ in range(90):
            trace.append(pos(io, "L"))
            io = yield {}
        io = yield {"l_disc": "NONE"}
        for _ in range(30):
            trace.append(pos(io, "L"))
            io = yield {}
        out["motion"][d] = trace

    # 3. How far can each cursor go? Both at once, one direction at a time.
    for d in ("Left", "Right", "Up", "Down"):
        io = yield from steer_cardinal(io, "L", *CENTRE)
        io = yield from steer_cardinal(io, "R", *CENTRE)
        io = yield from wait(io, 900, {"l_disc": d, "r_disc": d})
        (lx, ly), (rx, ry) = pos(io, "L"), pos(io, "R")
        out["bounds"][d] = {"L": [lx >> 8, ly >> 8], "R": [rx >> 8, ry >> 8]}
        io = yield from wait(io, 1, {"l_disc": "NONE", "r_disc": "NONE"})
    return out


def summarise(out):
    print("disc released, then gap, then key (registered / trials)")
    for r in range(0, 10):
        t = [x for x in out["release_gap"] if x["gap"] == r]
        print(f"  {r}: {sum(x['ok'] for x in t)}/{len(t)}")
    print("\ndirection         px/frame  heading   first move  coast after release")
    for d, tr in out["motion"].items():
        xs = [x / 256 for x, _ in tr]
        ys = [y / 256 for _, y in tr]
        # steady speed over the last 60 held frames
        vx, vy = (xs[90] - xs[30]) / 60, (ys[90] - ys[30]) / 60
        first = next((i for i in range(1, 91) if (xs[i], ys[i]) != (xs[0], ys[0])), None)
        coast = math.hypot(xs[-1] - xs[90], ys[-1] - ys[90])
        heading = math.degrees(math.atan2(-vy, vx)) % 360
        print(f"  {d:<17} {math.hypot(vx, vy):6.3f}   {heading:6.1f}°   frame {first}     {coast:5.2f} px")
    print("\nbounds after holding 900 frames (integer pixels):")
    for d, b in out["bounds"].items():
        print(f"  {d:<6} L={b['L']}  R={b['R']}")


if __name__ == "__main__":
    out, run_dir = run(experiment, rounds=3, seconds=120, tag="motion")
    (run_dir / "motion.json").write_text(json.dumps(out))
    summarise(out)
    print(run_dir)
