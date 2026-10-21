"""Where code-planner-fish loses points (PLAN.md section 12, step H).

Reads every logged game of AGENT at ROUNDS x SECONDS (default code-planner-fish,
30 x 60 s) and reports, for its side: round scores by phase and how far each part of
the score falls short of its cap, boats launched and lost to pirates, gold left
unspent, census against schools, rebels on its island, its own forecast against the
result, and what separates the games it won from the games it lost.

    uv run python tools/headroom.py [AGENT] [ROUNDS] [SECONDS]
"""

import glob
import json
import statistics as st
import sys

from agentic_utopia.game.economy import Holdings, round_score

KEYS = {"factory": "factories", "school": "schools", "hospital": "hospitals", "housing": "housing",
        "crops": "crops", "fort": "forts", "fishing_boat": "fishing_boats", "rebels": "rebels"}


def holdings(h: dict) -> Holdings:
    return Holdings(**{KEYS[k]: v for k, v in h.items() if k in KEYS})


def mean(xs):
    xs = [x for x in xs if x is not None]
    return st.mean(xs) if xs else float("nan")


def ci(xs):
    m, se = st.mean(xs), st.stdev(xs) / len(xs) ** 0.5
    return f"{m:+.1f} ({m - 1.96 * se:+.1f} to {m + 1.96 * se:+.1f})"


def corr(xs, ys):
    mx, my = st.mean(xs), st.mean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5


def game(r: dict, s: str) -> dict:
    o = "R" if s == "L" else "L"
    pr, n = r["per_round"], r["rounds"]
    third = n // 3
    g = {"margin": r["final"][s] - r["final"][o], "final": r["final"][s], "opp": r["final"][o]}
    scores = [p[s]["score"] for p in pr]
    g["at_100"] = sum(x >= 100 for x in scores)
    for name, lo, hi in (("early", 0, third), ("middle", third, 2 * third), ("late", 2 * third, n)):
        g[f"score_{name}"] = mean(scores[lo:hi])
        g[f"gold_{name}"] = mean(p[s]["gold"] for p in pr[lo:hi])
    short = {"housing": [], "food": [], "gdp": []}
    for p in pr:
        sc = round_score(holdings(p[s]["holdings"]), p[s]["census"])
        short["housing"].append(30 - sc.housing)
        short["food"].append(30 - sc.food)
        if p[s]["score"] < 100:  # GDP from the score itself: fishing gold is part of it
            short["gdp"].append(30 - max(0, min(30, p[s]["score"] - sc.housing - sc.food - sc.welfare)))
    for k, v in short.items():
        g[f"short_{k}"] = mean(v)
    g["welfare"] = mean(p[s]["holdings"]["school"] + p[s]["holdings"]["hospital"] for p in pr)
    log = [c for c in r.get("command_log", []) if c["side"] == s]
    g["boats_launched"] = sum(1 for c in log if c["what"] == "launch fishing_boat" and c["status"] == "succeeded")
    g["boats_lost"] = sum(1 for c in log if c["what"].startswith("chase fish") and "lost the boat" in c["reason"])
    g["rounds_no_boat"] = sum(1 for p in pr if p[s]["holdings"]["fishing_boat"] == 0)
    for k in (third, 2 * third, n):
        g[f"census_r{k}"] = pr[k - 1][s]["census"]
        g[f"schools_r{k}"] = pr[k - 1][s]["holdings"]["school"]
    g["opp_census_r30"] = pr[n - 1][o]["census"]
    g["rebels_mean"] = mean(p[s]["holdings"]["rebels"] for p in pr)
    notes = {x["round"]: x for x in (r.get("agent_notes") or {}).get(s, []) if "forecast_final" in x}
    for k in (1, third + 1, 2 * third + 1):
        g[f"forecast_err_r{k}"] = notes[k]["forecast_final"] - r["final"][s] if k in notes else None
    return g


def main() -> None:
    agent = sys.argv[1] if len(sys.argv) > 1 else "code-planner-fish"
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    seconds = int(sys.argv[3]) if len(sys.argv) > 3 else 60
    games, opponents = [], {}
    for f in glob.glob("runs/**/result.json", recursive=True):
        if "_interrupted" in f:
            continue
        r = json.load(open(f))
        if r.get("rounds") != rounds or r.get("seconds") != seconds or r.get("error"):
            continue
        for s in "LR":
            if r["agents"][s] == agent and r["agents"]["R" if s == "L" else "L"] != agent:
                games.append(game(r, s))
                o = r["agents"]["R" if s == "L" else "L"]
                opponents[o] = opponents.get(o, 0) + 1
    if not games:
        sys.exit(f"no {rounds} x {seconds} s games of {agent}")
    won, lost = [g for g in games if g["margin"] > 0], [g for g in games if g["margin"] < 0]
    print(f"{agent}, {rounds} x {seconds} s: {len(games)} games "
          f"({', '.join(f'{k} {v}' for k, v in sorted(opponents.items(), key=lambda kv: -kv[1]))})")
    print(f"won {len(won)}, lost {len(lost)}; margin {ci([g['margin'] for g in games])}; "
          f"mean score {mean(g['final'] for g in games):.0f} of {100 * rounds}\n")
    print(f"{'measure':28} {'all':>9} {'won':>9} {'lost':>9}   corr. with margin")
    for k in games[0]:
        if k in ("margin", "final", "opp"):
            continue
        vals = [(g[k], g["margin"]) for g in games if g[k] is not None]
        c = corr(*zip(*vals)) if len(vals) > 2 and len({v for v, _ in vals}) > 1 else float("nan")
        print(f"{k:28} {mean(g[k] for g in games):9.1f} {mean(g[k] for g in won):9.1f} "
              f"{mean(g[k] for g in lost):9.1f}   {c:+.2f}")


if __name__ == "__main__":
    main()
