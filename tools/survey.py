"""Step 3 survey: steer each cursor onto every square of its island and plant crops.

    uv run python tools/survey.py [--window]

Verifies, for both islands at once:
  * the islands are the GRAM cells of BACKTAB, 29 each, split by connectivity;
  * every one of them is buildable (crops at 3 gold: 29 x 3 = 87 of the 100 start);
  * the cursor-to-cell rule, cell = ((Y - 4) >> 3, (X - 4) >> 3) on the integer
    parts of the cursor's 8.8 coordinates;
  * a built square shows as GRAM card 3 (crops).

Steering is a crude closed loop (hold the disc along one axis until the cursor
reaches the cell centre, then the other axis). Step 4 owns the real primitive.
"""

from __future__ import annotations

import argparse
import json
import time

from agentic_utopia.config import RUNS_DIR, BridgeConfig
from agentic_utopia.game.machine import GameMachine, GameView, Phase
from agentic_utopia.game.memory_map import watch_addresses
from agentic_utopia.game.setup import SetupDriver
from agentic_utopia.mame import protocol
from agentic_utopia.mame.session import mame_session

CURSOR = {"L": (0x032F, 0x0330), "R": (0x0337, 0x0338)}
BACKTAB = 0x0200
CROPS = 3


def islands(backtab: list[int]) -> dict[str, list[tuple[int, int]]]:
    """GRAM cells, split into connected islands (8-connectivity), left one first."""
    cells = {(i // 20, i % 20) for i, w in enumerate(backtab[:220]) if w & 0x0800}
    groups = []
    while cells:
        stack, group = [cells.pop()], set()
        while stack:
            r, c = stack.pop()
            group.add((r, c))
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    n = (r + dr, c + dc)
                    if n in cells:
                        cells.remove(n)
                        stack.append(n)
        groups.append(sorted(group))
    groups.sort(key=lambda g: min(c for _, c in g))
    if len(groups) != 2:
        raise SystemExit(f"expected 2 islands, found {len(groups)}")
    return {"L": groups[0], "R": groups[1]}


def snake(cells):
    """Visit order: row by row, alternating direction, to keep moves short."""
    out = []
    for i, r in enumerate(sorted({r for r, _ in cells})):
        row = sorted(c for rr, c in cells if rr == r)
        out += [(r, c) for c in (row if i % 2 == 0 else reversed(row))]
    return out


def cell_of(x: int, y: int) -> tuple[int, int]:
    return ((y >> 8) - 4) >> 3, ((x >> 8) - 4) >> 3


class Surveyor:
    """One side's steer -> press 3 -> Enter -> verify loop."""

    def __init__(self, side: str, targets: list[tuple[int, int]]):
        self.side, self.targets = side, list(targets)
        self.state, self.since, self.disc = "steer", 0, "NONE"
        self.results: list[dict] = []

    def step(self, frame: int, words: dict[int, int]) -> dict:
        """Packet fields for this side ({} for no change)."""
        if not self.targets:
            return self._disc("NONE")
        r, c = self.targets[0]
        x, y = words[CURSOR[self.side][0]], words[CURSOR[self.side][1]]
        # Aim for the centre of the cell: integer coordinate 8*c + 8 (and 8*r + 8).
        tx, ty = (8 * c + 8) << 8, (8 * r + 8) << 8
        if self.state == "steer":
            dx, dy = tx - x, ty - y
            if abs(dx) > 0x180:
                return self._disc("Right" if dx > 0 else "Left")
            if abs(dy) > 0x180:
                return self._disc("Down" if dy > 0 else "Up")
            self.state, self.since = "settle", frame
            return self._disc("NONE")
        if self.state == "settle" and frame - self.since >= 6:
            if cell_of(x, y) != (r, c):  # drifted out: steer again
                self.state = "steer"
                return {}
            self.state, self.since = "press", frame
            self.at = (x, y)
            return {f"{self.side.lower()}_press": str(CROPS)}
        if self.state == "press" and frame - self.since >= 20:
            self.state, self.since = "confirm", frame
            return {f"{self.side.lower()}_press": "Enter"}
        if self.state == "confirm" and frame - self.since >= 30:
            card = words[BACKTAB + 20 * r + c]
            built = bool(card & 0x0800) and ((card >> 3) & 0x3F) == CROPS
            self.results.append({"cell": [r, c], "cursor": [self.at[0] >> 8, self.at[1] >> 8],
                                 "predicted": list(cell_of(*self.at)), "built": built, "frame": frame})
            self.targets.pop(0)
            self.state = "steer"
        return {}

    def _disc(self, d: str) -> dict:
        if d == self.disc:
            return {}
        self.disc = d
        return {f"{self.side.lower()}_disc": d}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", action="store_true", help="watch it live (realtime)")
    args = ap.parse_args()
    cfg = (BridgeConfig(port=0) if args.window
           else BridgeConfig(mechanism="block", speed=0, window=False, port=0))
    run_dir = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-survey"
    driver = SetupDriver(rounds=1, seconds=120)
    machine = GameMachine()
    surveyors: dict[str, Surveyor] = {}
    with mame_session(cfg, run_dir, watch_addresses()) as server:
        server.wait_for_hello()
        while True:
            state = server.recv_state()
            view = GameView.from_raw(state.frame, state.raw)
            machine.update(view)
            if machine.phase != Phase.ROUND:
                if machine.phase in (Phase.PAUSE, Phase.GAME_OVER) or (surveyors and machine.phase != Phase.ROUND):
                    break
                server.send(driver.next_action(machine.phase, view) or protocol.noop())
                continue
            server.send(protocol.read_range(0x0200, 0x035F))
            words = server.recv_peek().as_dict()
            if not surveyors:
                isl = islands([words[BACKTAB + i] for i in range(240)])
                surveyors = {s: Surveyor(s, snake(cells)) for s, cells in isl.items()}
                print("island sizes:", {s: len(c) for s, c in isl.items()})
            fields: dict = {}
            for s in surveyors.values():
                fields |= s.step(state.frame, words)
            if all(not s.targets for s in surveyors.values()):
                break
            server.send(protocol.action(**fields) if fields else protocol.noop())
        server.send(protocol.quit_())

    report = {s: v.results for s, v in surveyors.items()}
    (run_dir / "survey.json").write_text(json.dumps(report, indent=1))
    for s, results in report.items():
        built = sum(r["built"] for r in results)
        agree = sum(tuple(r["predicted"]) == tuple(r["cell"]) for r in results)
        print(f"{s}: {built}/{len(results)} squares built, cursor rule agreed {agree}/{len(results)}")
        for r in results:
            if not r["built"]:
                print(f"   NOT BUILT {r}")
    print(run_dir)


if __name__ == "__main__":
    main()
