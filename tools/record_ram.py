"""Record RAM every game tick through a whole short game, for step 2 analysis.

    uv run python tools/record_ram.py [--rounds 2] [--seconds 30] [--frames 8000]
                                      [--script SCRIPT]

SCRIPT lines (frames are absolute; '#' comments):
    <frame> <L|R> press <key>             pulse a key (bridge press_frames)
    <frame> <L|R> disc <direction> <n>    hold a disc direction for n frames

Lockstep and headless, so it runs far faster than real time. Writes
runs/<id>-record/ram.jsonl (one line per tick: frame plus hex for each RAM range)
and a snapshot every --snap-every frames as ground truth for labelling.
"""

from __future__ import annotations

import argparse
import json
import time

from agentic_utopia.config import RUNS_DIR, BridgeConfig
from agentic_utopia.mame import protocol
from agentic_utopia.mame.handshake import RAM_RANGES, SAMPLE_EVERY, SessionPlan
from agentic_utopia.mame.session import mame_session


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--frames", type=int, default=8000)
    ap.add_argument("--snap-every", type=int, default=120)
    ap.add_argument("--press", action="append", default=[],
                    help="extra 'frame:side:key' presses, e.g. 7000:L:Enter")
    ap.add_argument("--script", default=None, help="schedule file (see module doc)")
    args = ap.parse_args()

    run_dir = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-record"
    cfg = BridgeConfig(mechanism="block", speed=0, window=False, port=0)
    # (frame, packet-fields) events, merged per frame.
    events: list[tuple[int, dict]] = [
        (f, {"l_press": k}) for f, k in SessionPlan(rounds=args.rounds, seconds=args.seconds).setup_presses()
    ]
    for spec in args.press:
        f, side, key = spec.split(":")
        events.append((int(f), {f"{side.lower()}_press": key}))
    if args.script:
        for line in open(args.script):
            w = line.split("#")[0].split()
            if not w:
                continue
            f, side, kind = int(w[0]), w[1].lower(), w[2]
            if kind == "press":
                events.append((f, {f"{side}_press": w[3]}))
            elif kind == "disc":
                events.append((f, {f"{side}_disc": w[3]}))
                events.append((f + int(w[4]), {f"{side}_disc": "NONE"}))
            else:
                raise SystemExit(f"bad script line: {line!r}")
    events.sort(key=lambda e: e[0])

    with mame_session(cfg, run_dir) as server, (run_dir / "ram.jsonl").open("w") as out:
        server.wait_for_hello()
        last = -SAMPLE_EVERY
        while True:
            state = server.recv_state()
            if state.frame >= args.frames:
                break
            if state.frame % args.snap_every == 0:
                server.send(protocol.snap())
            if state.frame - last >= SAMPLE_EVERY:
                last = state.frame
                rec = {"frame": state.frame}
                for lo, hi in RAM_RANGES:
                    server.send(protocol.read_range(lo, hi))
                    peek = server.recv_peek()
                    rec[f"{lo:04x}"] = "".join(f"{w:04x}" for w in peek.words)
                out.write(json.dumps(rec) + "\n")
            fields: dict = {}
            while events and state.frame >= events[0][0]:
                fields |= events.pop(0)[1]
            server.send(protocol.action(**fields) if fields else protocol.noop())
        server.send(protocol.quit_())
    print(run_dir)


if __name__ == "__main__":
    main()
