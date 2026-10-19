"""Does memory help? Paired analysis of memory series against a no-memory control (PLAN.md section 11).

Each memory series is one copy of a memory agent learning over its games, in order.
The control series plays the same seeds and seats without memory. For every game of
a memory series, the gain is its margin minus the control's margin on the same seed
and seat. Prints the overall paired gain with a 95% interval, and the learning curve:
the gain over each copy's first half of games against its second half.

    uv run python tools/memory_curve.py CONTROL_SERIES_DIR MEMORY_SERIES_DIR [MEMORY_SERIES_DIR ...]
"""

import json
import statistics as st
import sys


def margins(series_dir: str) -> tuple[str, list[tuple[tuple[int, str], int]]]:
    """(agent a, [((seed, seat), margin for a)]) in the order the games were played."""
    s = json.load(open(f"{series_dir}/series.json"))
    a, b = s["summary"]["a"], s["summary"]["b"]
    out = []
    for i, g in enumerate(s["games"]):
        if g["error"]:
            continue
        if a == b:  # a mirror match (the control): games alternate left, right for each seed
            seat = "L" if i % 2 == 0 else "R"
        else:
            seat = "L" if g["left"] == a else "R"
        out.append(((g["seed"], seat), g["final"][seat] - g["final"]["R" if seat == "L" else "L"]))
    return a, out


def interval(xs: list[float]) -> str:
    if len(xs) < 2:
        return f"{st.mean(xs):+.1f} (n={len(xs)})"
    se = st.stdev(xs) / len(xs) ** 0.5
    return f"{st.mean(xs):+.1f} a game (95% {st.mean(xs) - 1.96 * se:+.1f} to {st.mean(xs) + 1.96 * se:+.1f}, n={len(xs)})"


def main() -> None:
    control_name, control = margins(sys.argv[1])
    ctrl = dict(control)
    gains, early, late = [], [], []
    for d in sys.argv[2:]:
        name, games = margins(d)
        g = [m - ctrl[k] for k, m in games if k in ctrl]
        half = len(g) // 2
        early += g[:half]
        late += g[half:]
        gains += g
        print(f"{name} copy {d.rsplit('/', 1)[-1]}: {len(g)} games, gain {interval(g)}; "
              f"first half {st.mean(g[:half]):+.1f}, second half {st.mean(g[half:]):+.1f}")
    print(f"\nall copies vs {control_name} (no memory), game by game: gain {interval(gains)}, "
          f"ahead in {sum(x > 0 for x in gains)} of {len(gains)}")
    print(f"learning curve: first halves {interval(early)}; second halves {interval(late)}")


if __name__ == "__main__":
    main()
