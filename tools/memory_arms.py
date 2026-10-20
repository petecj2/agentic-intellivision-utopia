"""Memory arms against the same opponent, paired game by game (PLAN.md section 11).

Finds every series against OPPONENT whose run folder starts with SINCE (a run-folder
timestamp prefix, e.g. 20261020-00), groups them by agent spec (each spec is one arm;
its series are its copies), and prints for each arm: its margin against the opponent,
its gain over the BASELINE arm on the same seed and seat with a 95% interval, how many
of those games it was ahead in, and its learning curve (each copy's first half of
games against its second half, against the baseline on the same games).

    uv run python tools/memory_arms.py 20261020-00 "haiku-memory-2-fa[]" [code-planner-fish]
"""

import glob
import json
import statistics as st
import sys
from collections import defaultdict


def ci(xs):
    m = st.mean(xs)
    if len(xs) < 2:
        return f"{m:+.1f}"
    se = st.stdev(xs) / len(xs) ** 0.5
    return f"{m:+.1f} ({m - 1.96 * se:+.1f} to {m + 1.96 * se:+.1f})"


def main() -> None:
    since, baseline = sys.argv[1], sys.argv[2]
    opponent = sys.argv[3] if len(sys.argv) > 3 else "code-planner-fish"
    arms = defaultdict(list)  # spec -> [copy: [((seed, seat), margin) in order]]
    for f in sorted(glob.glob(f"runs/{since}*-series-*/series.json")):
        s = json.load(open(f))
        a, b = s["summary"]["a"], s["summary"]["b"]
        if b != opponent:
            continue
        games = []
        for g in s["games"]:
            if g["error"]:
                continue
            seat = "L" if g["left"] == a else "R"
            games.append(((g["seed"], seat), g["final"][seat] - g["final"]["R" if seat == "L" else "L"]))
        arms[a].append(games)
    base = {k: m for copy in arms.get(baseline, []) for k, m in copy}
    print(f"against {opponent}; gains are game by game against {baseline!r} on the same seed and seat\n")
    print(f"{'arm':38} {'games':>5}  {'margin vs opponent':>26}  {'gain over baseline':>26}  ahead  "
          f"first half  second half")
    for arm in sorted(arms, key=lambda a: (a != baseline, a)):
        copies = arms[arm]
        margins = [m for c in copies for _, m in c]
        line = f"{arm:38} {len(margins):5d}  {ci(margins):>26}"
        if arm != baseline and base:
            gains = [m - base[k] for c in copies for k, m in c if k in base]
            early = [m - base[k] for c in copies for k, m in c[: len(c) // 2] if k in base]
            late = [m - base[k] for c in copies for k, m in c[len(c) // 2:] if k in base]
            line += (f"  {ci(gains):>26}  {sum(g > 0 for g in gains):2d}/{len(gains):<3d}"
                     f"  {st.mean(early):+9.1f}  {st.mean(late):+10.1f}")
        print(line)


if __name__ == "__main__":
    main()
