"""Memory arms against the same opponent, paired game by game (PLAN.md section 11).

Finds every series against OPPONENT whose run folder starts with SINCE (a run-folder
timestamp prefix, e.g. 20261020-00), groups them by agent spec (each spec is one arm;
its series are its copies), and prints for each arm: its margin against the opponent,
its gain over the BASELINE arm on the same seed and seat with a 95% interval, how many
of those games it was ahead in, and its learning curve (each copy's first half of
games against its second half, against the baseline on the same games).

With --blocks N the curve is in blocks of N games instead of halves (games 1..N,
N+1..2N, ... of each copy, pooled over copies), and each copy gets its own line.

    uv run python tools/memory_arms.py 20261020-00 "haiku-memory-2-fa[]" [code-planner-fish]
    uv run python tools/memory_arms.py --blocks 8 20261021 "haiku-memory-2-fa[]"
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


def block_means(copies, base, size):
    """Mean gain over the baseline in each block of `size` games, pooled over copies."""
    blocks = defaultdict(list)
    for c in copies:
        for i, (k, m) in enumerate(c):
            if k in base:
                blocks[i // size].append(m - base[k])
    return [blocks[b] for b in sorted(blocks)]


def fmt_blocks(blocks):
    return "  ".join(f"{st.mean(g):+7.1f} ({len(g)})" for g in blocks)


def main() -> None:
    args = sys.argv[1:]
    size = 0
    if "--blocks" in args:
        i = args.index("--blocks")
        size = int(args[i + 1])
        del args[i:i + 2]
    since, baseline = args[0], args[1]
    opponent = args[2] if len(args) > 2 else "code-planner-fish"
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
    for copies in arms.values():
        copies.sort(key=lambda c: min((k[0] for k, _ in c), default=0))  # copy k has the k-th first seed
    base = {k: m for copy in arms.get(baseline, []) for k, m in copy}
    print(f"against {opponent}; gains are game by game against {baseline!r} on the same seed and seat\n")
    curve = f"gain by block of {size} games (games paired)" if size else "first half  second half"
    print(f"{'arm':38} {'games':>5}  {'margin vs opponent':>26}  {'gain over baseline':>26}  ahead  {curve}")
    for arm in sorted(arms, key=lambda a: (a != baseline, a)):
        copies = arms[arm]
        margins = [m for c in copies for _, m in c]
        line = f"{arm:38} {len(margins):5d}  {ci(margins):>26}"
        gains = [m - base[k] for c in copies for k, m in c if k in base]
        if arm != baseline and gains:  # an arm on other seeds has nothing to pair with
            early = [m - base[k] for c in copies for k, m in c[: len(c) // 2] if k in base]
            late = [m - base[k] for c in copies for k, m in c[len(c) // 2:] if k in base]
            line += f"  {ci(gains):>26}  {sum(g > 0 for g in gains):2d}/{len(gains):<3d}"
            if size:
                line += "  " + fmt_blocks(block_means(copies, base, size))
            else:
                line += f"  {st.mean(early):+9.1f}  {st.mean(late):+10.1f}"
        print(line)
        if size and arm != baseline and gains:
            for n, c in enumerate(copies, 1):
                print(f"{'  copy ' + str(n):38} {len(c):5d}  {'':26}  {'':26}  {'':5}  "
                      + fmt_blocks(block_means([c], base, size)))


if __name__ == "__main__":
    main()
