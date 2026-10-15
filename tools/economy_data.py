"""Step 5 data: play randomised build programs and record every end-of-round scoring.

    uv run python tools/economy_data.py [--games 8] [--rounds 10] [--seconds 30]

Each side buys whatever its (randomly weighted) program wants next whenever it can
afford it, on a random free square of its own island, through the step 4 macros.
For every round end and side it records the state just before scoring (the frame
the round ends) and just after (the frame the pause ends), to
runs/<id>-economy/rounds.jsonl. Lockstep and headless.
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import time

from agentic_utopia.config import RUNS_DIR, BridgeConfig
from agentic_utopia.game.machine import GameMachine, GameView, Phase
from agentic_utopia.game.memory_map import ITEMS, watch_addresses
from agentic_utopia.game.rules import BOATS, BUILDINGS, COSTS, HARBOUR
from agentic_utopia.game.setup import SetupDriver
from agentic_utopia.game.state import RAM_RANGES, decode
from agentic_utopia.mame import protocol
from agentic_utopia.mame.session import mame_session
from agentic_utopia.motor.actuator import Motor
from agentic_utopia.motor.commands import Build, Launch

CHOICES = BUILDINGS + BOATS


def snapshot(state, side):
    p = state.players[side]
    squares: dict[str, int] = {}
    for sq in state.islands[side]:
        squares[sq.contents] = squares.get(sq.contents, 0) + 1
    boats: dict[str, int] = {}
    for b in state.boats:
        if b.owner == side:
            boats[b.kind] = boats.get(b.kind, 0) + 1
    cur = state.cursors.get(side)
    if cur is not None and cur.kind in BOATS:
        boats[cur.kind] = boats.get(cur.kind, 0) + 1
    return {"gold": p.gold, "census": p.census, "last_score": p.last_score, "total_score": p.total_score,
            "counts": p.counts, "squares": squares, "boats": boats}


class Program:
    """Buys the next wanted item whenever affordable."""

    def __init__(self, side, rng):
        self.side, self.rng = side, rng
        self.weights = {c: rng.choice([0, 1, 2, 4]) for c in CHOICES}
        if not any(self.weights.values()):
            self.weights["crops"] = 1
        self.want = self._pick()

    def _pick(self):
        items, w = zip(*self.weights.items())
        return self.rng.choices(items, w)[0]

    def next_command(self, state, timer):
        if timer <= 4:  # not worth starting something the round end will cut off
            return None
        p = state.players[self.side]
        if p.gold < COSTS[self.want]:
            return None
        item, self.want = self.want, self._pick()
        if item in BOATS:
            harbour = HARBOUR[self.side]
            if any((b.row, b.col) == harbour for b in state.boats):
                return None
            return Launch(self.side, kind=item)
        free = state.free_squares(self.side)
        if not free:
            return None
        sq = self.rng.choice(free)
        return Build(self.side, item=item, square=(sq.row, sq.col))


def play(game, rounds, seconds, seed, out):
    rng = random.Random(seed)
    cfg = BridgeConfig(mechanism="block", speed=0, window=False, port=0)
    run_dir = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-economy-g{game}"
    driver = SetupDriver(rounds=rounds, seconds=seconds, title_enter_at=400 + seed)
    machine, motor = GameMachine(), Motor()
    programs = {s: Program(s, rng) for s in "LR"}
    pre = None
    post_due = None  # frame at which to take the after-scoring snapshot
    #: Gold and census are updated a few frames after the pause ends (step 3), so
    #: the after snapshot waits this long, with both programs held back meanwhile.
    POST_DELAY = 20
    #: Scoring happens on the very frame the round ends, so the before-scoring
    #: snapshot comes from a few frames earlier.
    recent = collections.deque(maxlen=8)
    #: Gold earned during the round (rain over crops, fishing over fish): every
    #: frame-to-frame increase while in play. Purchases only ever decrease gold.
    earned = {"L": 0, "R": 0}
    last_gold = None
    with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
        server.wait_for_hello()
        while True:
            st = server.recv_state()
            view = GameView.from_raw(st.frame, st.raw)
            before = machine.phase
            events = machine.update(view)
            state = decode(st.ram) if st.ram else None
            for e in events:
                if e.kind == "round_ended":
                    f0, early = recent[0]
                    snaps = {s: snapshot(early, s) | {"earned": earned[s]} for s in "LR"}
                    pre = (e.round, f0, snaps)
                if e.kind == "round_started":
                    earned = {"L": 0, "R": 0}
                if e.kind == "phase" and before == Phase.PAUSE and pre is not None:
                    post_due = st.frame + POST_DELAY
            recent.append((st.frame, state))
            if state is not None and machine.phase == Phase.ROUND and post_due is None:
                gold = {s: state.players[s].gold for s in "LR"}
                if last_gold is not None:
                    for s in "LR":
                        earned[s] += max(0, gold[s] - last_gold[s])
                last_gold = gold
            else:
                last_gold = None
            if post_due is not None and st.frame >= post_due:
                rnd, f0, snaps = pre
                for s in "LR":
                    out.write(json.dumps({"game": game, "seed": seed, "round": rnd, "side": s,
                                          "weights": programs[s].weights, "frames": [f0, st.frame],
                                          "pre": snaps[s], "post": snapshot(state, s)}) + "\n")
                out.flush()
                pre = post_due = None
                if machine.phase == Phase.GAME_OVER:
                    break
            if machine.phase == Phase.GAME_OVER and pre is None:
                break
            if machine.phase != Phase.ROUND:
                packet = driver.next_action(machine.phase, view) if not driver.done else None
                server.send(packet or protocol.noop())
                continue
            for s, prog in programs.items():
                if motor.sides[s].idle and post_due is None:
                    cmd = prog.next_command(state, view.timer)
                    if cmd:
                        motor.submit(cmd)
            server.send(motor.packet(st.frame, state))
        server.send(protocol.quit_())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=8)
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--first-seed", type=int, default=1)
    args = ap.parse_args()
    out_dir = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-economy"
    out_dir.mkdir(parents=True)
    with (out_dir / "rounds.jsonl").open("w") as out:
        for g in range(args.games):
            t = time.time()
            play(g, args.rounds, args.seconds, args.first_seed + g, out)
            print(f"game {g} done in {time.time() - t:.0f}s", flush=True)
    print(out_dir)


if __name__ == "__main__":
    main()
