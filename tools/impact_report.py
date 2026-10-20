"""Decision-impact report: which decisions and runs of decisions mattered, from every logged game.

Extracts the decision-impact records (src/agentic_utopia/impact.py) into
agent_memory/decision-impact/ and writes report.md there: how well the simulator
reproduces the logged games, then the decisions and runs with the biggest measured or
simulated impact, by situation, with how many cases each rests on. No API cost.

    uv run python tools/impact_report.py
"""

import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentic_utopia.config import PROJECT_ROOT  # noqa: E402
from agentic_utopia.impact import ITEMS, extract, replay, save  # noqa: E402

OUT = PROJECT_ROOT / "agent_memory" / "decision-impact"
MIN_N = 15


def mean(xs):
    return st.mean(xs) if xs else float("nan")


def ci(xs):
    if len(xs) < 2:
        return ""
    se = st.stdev(xs) / len(xs) ** 0.5
    return f"{mean(xs) - 1.96 * se:+.1f} to {mean(xs) + 1.96 * se:+.1f}"


def main() -> None:
    rounds, windows, n_games = extract()
    save(rounds, windows, OUT)
    lines = [f"# Decision-impact report\n", f"{n_games} games, {len(rounds):,} island-rounds, {len(windows):,} windows "
             f"(every player; repeats of identical code-vs-code games dropped).\n"]
    by_src = defaultdict(int)
    for ir in rounds:
        by_src[ir.tags["source"]] += 1
    lines.append("Island-rounds by source: " + ", ".join(f"{k} {v:,}" for k, v in sorted(by_src.items())) + ".\n")

    # Fidelity: replaying what was actually done should give the logged round scores.
    errs1, errs5 = [], []
    by_island = defaultdict(list)
    for ir in rounds:
        by_island[(ir.game, ir.side)].append(ir)
    for rs in by_island.values():
        rs.sort(key=lambda x: x.rnd)
        sim = replay(rs[0].start, [x.bought for x in rs], [x.fishing_gold for x in rs])
        for i, x in enumerate(rs):
            errs1.append(abs(sim[i] - x.score))
    lines.append("## How well the simulator replays the logged games\n")
    lines.append(f"Replaying each island's logged purchases from round 1: mean round-score error "
                 f"{mean(errs1):.1f} points, exact in {sum(e == 0 for e in errs1) / len(errs1):.0%} of rounds, "
                 f"within 5 in {sum(e <= 5 for e in errs1) / len(errs1):.0%}. (Errors build up over a game: crop "
                 f"deaths are random, and the simulator doesn't see pirates or rebels.)\n")

    # Simulated value of one purchase, by game length, phase and item.
    lines.append("## What one purchase was worth (simulated)\n")
    lines.append("From the round's real starting state, the round played with and without one purchase (one it "
                 "made, or one more it could afford), the depth-1 planner choosing every later round in both. "
                 "Points to the island; *flips* = the next round and the game's end point opposite ways. Because "
                 "the planner plays the rest, the planner's own choices tend to look right: read the split table "
                 "below for where the LLMs differed.\n")
    lines.append("| Game | Phase | Purchase | n | Next round | 5 rounds | To the end | Flips |")
    lines.append("|---|---|---|---|---|---|---|---|")
    groups = defaultdict(list)
    for ir in rounds:
        for key, d in ir.simulated.items():
            item = key.split("_", 1)[1]
            groups[(ir.tags["game_length"], ir.tags["phase"], item)].append(d)
    rows = []
    for (gl, ph, item), ds in groups.items():
        if len(ds) < MIN_N:
            continue
        flips = sum(1 for d in ds if d["next"] * d["end"] < 0) / len(ds)
        rows.append((gl, ["early", "middle", "late"].index(ph), item, ph, len(ds), mean([d["next"] for d in ds]),
                     mean([d["h5"] for d in ds]), mean([d["end"] for d in ds]), flips))
    for gl, _, item, ph, n, a, b, c, f in sorted(rows):
        lines.append(f"| {gl} | {ph} | {item} | {n:,} | {a:+.1f} | {b:+.1f} | {c:+.1f} | {f:.0%} |")
    lines.append("")

    # Made against one more, by source.
    lines.append("### Purchases made against one more, by whose games (simulated, to the end)\n")
    lines.append("*Made*: what a purchase it made was worth (the round without it). *One more*: what adding one it "
                 "could afford would have been worth. Cells with fewer than 10 cases are left out.\n")
    lines.append("| Game | Phase | Purchase | Made: planner | Made: LLM | One more: planner | One more: LLM |")
    lines.append("|---|---|---|---|---|---|---|")
    split = defaultdict(list)
    for ir in rounds:
        for key, d in ir.simulated.items():
            kind, item = key.split("_", 1)
            split[(ir.tags["game_length"], ir.tags["phase"], item, kind, ir.tags["source"])].append(d["end"])
    for gl in (10, 30):
        for ph in ("early", "middle", "late"):
            for item in ("housing", "school", "factory", "fishing_boat", "crops"):
                cells = []
                for kind in ("bought", "add"):
                    for src in ("planner", "llm"):
                        xs = split[(gl, ph, item, kind, src)]
                        cells.append(f"{mean(xs):+.1f} ({len(xs)})" if len(xs) >= 10 else "")
                if any(cells):
                    lines.append(f"| {gl} | {ph} | {item} | " + " | ".join(cells) + " |")
    lines.append("")

    # Schools and housing by situation in long games (the 30-round failure).
    lines.append("## Schools and housing in 30-round games, by situation (simulated, to the end)\n")
    lines.append("| Phase | Census | Schools vs opponent | School: n, to the end | Housing: n, to the end |")
    lines.append("|---|---|---|---|---|")
    sit = defaultdict(lambda: defaultdict(list))
    for ir in rounds:
        if ir.tags["game_length"] != 30:
            continue
        for key, d in ir.simulated.items():
            item = key.split("_", 1)[1]
            if item in ("school", "housing"):
                sit[(ir.tags["phase"], ir.tags["census_band"], ir.tags["schools_gap"])][item].append(d["end"])
    for k in sorted(sit, key=lambda k: (["early", "middle", "late"].index(k[0]), k[1], k[2])):
        sc, ho = sit[k]["school"], sit[k]["housing"]
        if len(sc) + len(ho) < MIN_N:
            continue
        lines.append(f"| {k[0]} | {k[1]} | {k[2]} | {len(sc)}, {mean(sc):+.1f} | {len(ho)}, {mean(ho):+.1f} |")
    lines.append("")

    # Measured: within the same situation, rounds that bought X against rounds that didn't.
    lines.append("## What followed, measured: bought it against didn't, in the same situation\n")
    lines.append("Within each situation (game length, phase, census band, schools against the opponent), the score "
                 "gap that followed rounds that bought the item minus rounds that didn't, weighted by situation. "
                 "Measured, so it includes pirates, rebels and the opponent, and also how good a game it already "
                 "was: read it beside the simulated table.\n")
    lines.append("| Game | Purchase | Rounds that bought it | Next round | 5 rounds | To the end |")
    lines.append("|---|---|---|---|---|---|")
    for gl in (10, 30):
        for item in ITEMS + ("fished",):
            cells = defaultdict(lambda: ([], []))
            for ir in rounds:
                if ir.tags["game_length"] != gl:
                    continue
                did = ir.fished if item == "fished" else item in ir.bought
                key = (ir.tags["phase"], ir.tags["census_band"], ir.tags["schools_gap"])
                cells[key][0 if did else 1].append(ir.outcome)
            diffs, weight = defaultdict(float), 0
            for yes, no in cells.values():
                if len(yes) < 5 or len(no) < 5:
                    continue
                w = len(yes)
                for h in ("next", "h5", "end"):
                    diffs[h] += w * (mean([o[h] for o in yes]) - mean([o[h] for o in no]))
                weight += w
            if weight >= MIN_N:
                lines.append(f"| {gl} | {'fishing' if item == 'fished' else item} | {weight:,} | "
                             f"{diffs['next'] / weight:+.1f} | {diffs['h5'] / weight:+.1f} | {diffs['end'] / weight:+.1f} |")
    lines.append("")

    # Runs of decisions.
    lines.append("## Runs of decisions (measured)\n")
    lines.append("Windows of 10 rounds (30-round games) or 5 (10-round games). The score gap over the window, over "
                 "the window after it, and from the window's start to the end of the game.\n")
    for gl in (30, 10):
        lines.append(f"### {gl}-round games\n")
        lines.append("| Window starts | What it did in the window | n | Gap over the window | The window after | To the end |")
        lines.append("|---|---|---|---|---|---|")
        for feature, bands in (("school", ((0, 0), (1, 2), (3, 99))), ("housing", ((0, 0), (1, 1), (2, 99))),
                               ("fishing_boat", ((0, 1), (2, 99))), ("rounds_fished", ((0, 0), (1, 4), (5, 99)))):
            for ph in ("early", "middle", "late"):
                for lo, hi in bands:
                    ws = [w for w in windows if w["tags"]["game_length"] == gl and w["tags"]["phase"] == ph
                          and lo <= w["counts"][feature] <= hi]
                    if len(ws) < MIN_N:
                        continue
                    label = {"school": "schools", "housing": "houses", "fishing_boat": "boats bought",
                             "rounds_fished": "rounds fished"}[feature]
                    rng = f"{lo}" if lo == hi else f"{lo}+" if hi == 99 else f"{lo}-{hi}"
                    lines.append(f"| {ph} | {rng} {label} | {len(ws)} | {mean([w['outcome']['window'] for w in ws]):+.1f} | "
                                 f"{mean([w['outcome']['after'] for w in ws]):+.1f} | {mean([w['outcome']['end'] for w in ws]):+.1f} |")
        lines.append("")
    report = "\n".join(lines) + "\n"
    (OUT / "report.md").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
