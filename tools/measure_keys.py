"""Step 4: keypad timing and disc/keypad interference, on the left controller.

    uv run python tools/measure_keys.py

Detector: the selected-item byte ($0189). A digit 1-9 sets it; Enter clears it to
0x14. The cursor is parked over open water first, so Enter never builds anything.
"""

from __future__ import annotations

import json

from agentic_utopia.mame.protocol import DISC_DIRECTIONS
from experiment import NO_SELECTION, SELECTED, press, run, steer_cardinal, wait

SIDE = "L"
WATER = (80, 80)  # integer pixels: cell (9, 9), open water below the left island
SETTLE = 12       # frames to wait before reading the result


def sel(io):
    return io[1][SELECTED[SIDE]] & 0xFF


def clear(io):
    """Get back to 'nothing selected' (Enter over water), and settle."""
    if sel(io) != NO_SELECTION:
        io = yield from press(io, SIDE, "Enter", 8)
        io = yield from wait(io, 8 + SETTLE)
    return io


def at_phase(io, phase):
    while io[0] % 3 != phase:
        io = yield {}
    return io


def experiment():
    io = yield {}
    io = yield from steer_cardinal(io, SIDE, *WATER)
    out = {"press_length": [], "gap_enter": [], "reselect": [], "disc": []}

    # 1. Shortest press that registers, from nothing selected, at each tick phase.
    for n in range(1, 9):
        for phase in range(3):
            for k in "479":
                io = yield from clear(io)
                io = yield from at_phase(io, phase)
                io = yield from press(io, SIDE, k, n)
                io = yield from wait(io, n + SETTLE)
                out["press_length"].append({"frames": n, "phase": phase, "key": k, "ok": sel(io) == int(k)})

    # 2. Digit then Enter (the build sequence): shortest release gap before Enter.
    for g in range(0, 9):
        for phase in range(3):
            io = yield from clear(io)
            io = yield from press(io, SIDE, "4", 8)
            io = yield from wait(io, 8 + g)
            io = yield from at_phase(io, phase)
            io = yield from press(io, SIDE, "Enter", 8)
            io = yield from wait(io, 8 + SETTLE)
            out["gap_enter"].append({"gap": g, "phase": phase, "ok": sel(io) == NO_SELECTION})

    # 3. With an item selected, what does another digit do? (4 selected, then k)
    for k in "123456789":
        for _ in range(2):
            io = yield from clear(io)
            io = yield from press(io, SIDE, "4", 8)
            io = yield from wait(io, 8 + SETTLE)
            io = yield from press(io, SIDE, k, 8)
            io = yield from wait(io, 8 + SETTLE)
            out["reselect"].append({"key": k, "got": sel(io)})

    # 4. Each digit key, and Enter, pressed while each disc direction is held.
    for d in DISC_DIRECTIONS:
        for k in "123456789":
            io = yield from steer_cardinal(io, SIDE, *WATER)
            io = yield from clear(io)
            io = yield from wait(io, 6, {"l_disc": d})
            io = yield from press(io, SIDE, k, 8)
            io = yield from wait(io, 8 + SETTLE)
            out["disc"].append({"disc": d, "key": k, "ok": sel(io) == int(k), "got": sel(io)})
            io = yield from wait(io, 1, {"l_disc": "NONE"})
        io = yield from steer_cardinal(io, SIDE, *WATER)
        io = yield from clear(io)
        io = yield from press(io, SIDE, "4", 8)
        io = yield from wait(io, 8 + SETTLE)
        io = yield from wait(io, 6, {"l_disc": d})
        io = yield from press(io, SIDE, "Enter", 8)
        io = yield from wait(io, 8 + SETTLE)
        out["disc"].append({"disc": d, "key": "Enter", "ok": sel(io) == NO_SELECTION, "got": sel(io)})
        io = yield from wait(io, 1, {"l_disc": "NONE"})
    return out


def summarise(out):
    print("press length (frames: registered / trials)")
    for n in range(1, 9):
        t = [r for r in out["press_length"] if r["frames"] == n]
        print(f"  {n}: {sum(r['ok'] for r in t)}/{len(t)}   by phase " +
              " ".join(f"{p}:{sum(r['ok'] for r in t if r['phase'] == p)}/{sum(1 for r in t if r['phase'] == p)}" for p in range(3)))
    from collections import Counter
    print("another digit with 4 selected -> selection becomes:")
    for k in "123456789":
        print(f"  {k}: " + ", ".join(f"{r['got']:#x}" for r in out["reselect"] if r["key"] == k))
    for name in ("gap_enter",):
        print(f"{name} (release frames between presses: registered / trials)")
        for g in range(0, 9):
            t = [r for r in out[name] if r["gap"] == g]
            print(f"  {g}: {sum(r['ok'] for r in t)}/{len(t)}")
    bad = [r for r in out["disc"] if not r["ok"]]
    print(f"disc + key: {len(out['disc']) - len(bad)}/{len(out['disc'])} registered correctly")
    for r in bad:
        print(f"  FAILED {r}")


if __name__ == "__main__":
    out, run_dir = run(experiment, rounds=3, seconds=120, tag="keys")
    (run_dir / "keys.json").write_text(json.dumps(out, indent=1))
    summarise(out)
    print(run_dir)
