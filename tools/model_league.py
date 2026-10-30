"""The model league (PLAN.md section 12.1): the bake-off's best memory on four models, playing each other.

    uv run --extra agentengine python tools/model_league.py run OUT_DIR      # a round robin (hours)
    uv run python tools/model_league.py report OUT_DIR                       # the results so far
    uv run python tools/model_league.py rows OUT_DIR DEST_DIR                # the dashboard's datasets

Every seat is claude-strategy-memory-recall reading the same memory: a frozen copy of
Haiku's recall memory after 48 bake-off games (copies h1 and h2, from
runs/bakeoff-20261028), so only the model that reads it and chooses differs. Each pair
of models plays seeds 4000-4035 from both seats with each memory copy (32 games), at
30 x 60 s.

Run it as the bake-off is run (Agent Engine up, ``UV_NO_SYNC=1``,
``AGENTIC_MEMORY_BASE_URL``), with Ollama serving qwen3.6:35b-a3b and Liquid's
LFM2.5-24B-A2B (``ollama pull hf.co/LiquidAI/LFM2.5-24B-A2B-GGUF:Q8_0``), and
``OPENROUTER_API_KEY`` in .env for Jev.
"""

from __future__ import annotations

import collections
import itertools
import json
import os
import re
import shutil
import statistics as st
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from curve import ROOT, games, guarded, record, series  # noqa: E402

BASE = "claude-strategy-memory-recall"
MODELS = {  # label: spec
    "Haiku 5.5": BASE,
    "qwen3.6 35B": f"{BASE}@ollama:qwen3.6:35b-a3b",
    # Liquid's Q8_0 build, local: on OpenRouter its reasoning (3,700-8,600 tokens a decision here) can't be
    # capped or turned off and the endpoint stops at 8,192, so most answers came back empty.
    "LFM2.5 24B": f"{BASE}@ollama:hf.co/LiquidAI/LFM2.5-24B-A2B-GGUF:Q8_0",
    "Jev 1.13": f"{BASE}@jev:typesafe/jev-1.13",
}
COPIES = ("h1-ck48", "h2-ck48")
FIRST, SEEDS, PARALLEL, JOBS = 4000, 8, 4, 3
ENV = {"UTOPIA_MEMORY_FROZEN": "1", "UTOPIA_BRIDGE_WAIT_TIMEOUT": "7200", "UTOPIA_OLLAMA_TIMEOUT": "3600"}


def seats(x: dict) -> dict[str, str]:
    """{label: side} for a game. result.json names both seats after the base agent, so each side is
    known by the model its decisions record (the "chooser" in its notes)."""
    from agentic_utopia.agents.specs import parse
    from agentic_utopia.agents.strategy import ClaudeStrategyMemory

    model = {label: (parse(spec)[2] or f"x:{ClaudeStrategyMemory.MODEL}").split(":", 1)[1] for label, spec in MODELS.items()}
    out = {}
    for side, notes in x.get("agent_notes", {}).items():
        chooser = next((n["chooser"] for n in notes if "chooser" in n), None)
        for label, m in model.items():
            if chooser == m:
                out[label] = side
    return out


def folder(spec: str, copy: str) -> Path:
    from agentic_utopia.agents.specs import memory_folder

    os.environ["UTOPIA_MEMORY_COPY"] = copy
    try:
        return memory_folder(spec)
    finally:
        del os.environ["UTOPIA_MEMORY_COPY"]


def give_memory() -> None:
    """Every model's folder for each copy: Haiku's frozen memory, copied (it names Haiku's Agent Engine scope)."""
    for copy in COPIES:
        src = folder(BASE, copy)
        for spec in MODELS.values():
            dst = folder(spec, copy)
            if dst != src and not dst.exists():
                shutil.copytree(src, dst)


@guarded
def play(out: Path, a: str, b: str, copy: str) -> None:
    tag = f"league-{a}-vs-{b}-{copy}".replace(" ", "")
    d = series(out, tag, MODELS[a], MODELS[b], SEEDS, FIRST, {**ENV, "UTOPIA_MEMORY_COPY": copy}, PARALLEL)
    record(out, kind="match", a=a, b=b, copy=copy, dir=d)


def run(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    give_memory()
    with ThreadPoolExecutor(JOBS) as pool:
        jobs = [pool.submit(play, out, a, b, c) for a, b in itertools.combinations(MODELS, 2) for c in COPIES]
        for j in jobs:
            j.result()
    report(out)


def ci(xs: list[float]) -> str:
    if len(xs) < 2:
        return f"{xs[0]:+.0f}" if xs else "-"
    m, se = st.mean(xs), st.stdev(xs) / len(xs) ** 0.5
    return f"{m:+.0f} ({m - 1.96 * se:+.0f} to {m + 1.96 * se:+.0f})"


def results(out: Path) -> list[dict]:
    """One record per finished game: both models, their seats, the memory copy, the seed and the margin."""
    man = out / "manifest.jsonl"
    rows = [json.loads(x) for x in man.read_text().splitlines() if x.strip()] if man.exists() else []
    seen = set()
    for r in rows:  # finished series, and series still running (their folders are in the logs)
        if r["kind"] == "match" and r["dir"]:
            seen.add((r["a"], r["b"], r["copy"], r["dir"]))
    for log in out.glob("league-*.log"):
        m = re.search(r"^series dir\s+(\S+)", log.read_text(), re.M)
        if m:
            for a, b in itertools.combinations(MODELS, 2):
                for c in COPIES:
                    if log.name == f"league-{a}-vs-{b}-{c}.log".replace(" ", ""):
                        seen.add((a, b, c, m.group(1)))
    games_ = []
    for a, b, copy, d in sorted(seen):
        for f in sorted(Path(d).glob("*/result.json")):
            x = json.loads(f.read_text())
            if x.get("error") or not x.get("final"):
                continue
            side = seats(x)
            if a not in side or b not in side:
                continue
            sa, sb = side[a], side[b]
            games_.append({"a": a, "b": b, "copy": copy, "seed": x["seed"], "a_seat": sa,
                           "margin": x["final"][sa] - x["final"][sb], "path": str(f)})
    return games_


def mci(xs: list[float]) -> tuple[float, float, float]:
    m = st.mean(xs)
    se = st.stdev(xs) / len(xs) ** 0.5 if len(xs) > 1 else 0.0
    return round(m, 1), round(m - 1.96 * se, 1), round(m + 1.96 * se, 1)


def decision_notes(out: Path) -> dict[str, list[dict]]:
    """Each model's decision notes from every game, found by the seat it played."""
    notes: dict[str, list[dict]] = collections.defaultdict(list)
    for g in results(out):
        x = json.loads(Path(g["path"]).read_text())
        side = seats(x)
        for label in (g["a"], g["b"]):
            notes[label] += [n for n in x["agent_notes"].get(side[label], []) if "chooser" in n]
    return notes


def latencies(ns: list[dict]) -> list[float]:
    """Seconds each answered decision took (fallbacks left out)."""
    return [n["latency"] for n in ns if "fallback" not in n and n.get("latency") is not None]


def model_times(label: str, ns: list[dict]) -> list[float]:
    """Seconds of the model's own time per answered decision. A hosted model (Haiku, Jev) is asked straight
    away, so that is the whole round trip; a local one queues behind other games' requests, so it is Ollama's
    compute time (reading the prompt and writing the answer), recorded only from 30 Oct 18:40 on."""
    used = [n for n in ns if "fallback" not in n]
    if "@ollama:" in MODELS[label]:
        return [n["model_s"] for n in used if n.get("model_s") is not None]
    return latencies(used)


def dataset_rows(out: Path) -> dict[str, list[dict]]:
    """The dashboard's three datasets: standings, head to head, and margins by seat and memory copy."""
    gs = results(out)
    persp = []  # every game from both models' side
    for g in gs:
        persp.append({"model": g["a"], "opponent": g["b"], "seat": g["a_seat"], "copy": g["copy"], "seed": g["seed"], "m": g["margin"]})
        persp.append({"model": g["b"], "opponent": g["a"], "seat": "R" if g["a_seat"] == "L" else "L", "copy": g["copy"],
                      "seed": g["seed"], "m": -g["margin"]})

    def rec(ps):
        ms = [p["m"] for p in ps]
        m, lo, hi = mci(ms)
        return {"games": len(ms), "wins": sum(x > 0 for x in ms), "losses": sum(x < 0 for x in ms),
                "draws": sum(x == 0 for x in ms), "margin": m, "low": lo, "high": hi}
    notes = decision_notes(out)
    standings = [{"model": a, **rec([p for p in persp if p["model"] == a]),
                  "latency_s": round(st.median(lat), 1) if (lat := latencies(notes.get(a, []))) else None,
                  "model_s": round(st.median(mt), 1) if (mt := model_times(a, notes.get(a, []))) else None,
                  "model_s_decisions": len(model_times(a, notes.get(a, [])))}
                 for a in MODELS if any(p["model"] == a for p in persp)]
    h2h = [{"model": a, "opponent": b, **rec(ps)} for a in MODELS for b in MODELS
           if a != b and (ps := [p for p in persp if p["model"] == a and p["opponent"] == b])]
    splits = []
    for a in MODELS:
        for split, key, vals in (("seat", "seat", (("L", "left seat"), ("R", "right seat"))),
                                 ("copy", "copy", ((COPIES[0], "memory copy 1"), (COPIES[1], "memory copy 2")))):
            for v, label in vals:
                ps = [p for p in persp if p["model"] == a and p[key] == v]
                if ps:
                    splits.append({"model": a, "split": split, "value": label, **rec(ps)})
    return {"league_standings": standings, "league_h2h": h2h, "league_splits": splits}


def effects(out: Path) -> list[str]:
    """Do seats or memory copies matter? Paired: the same pairing, seed and copy from both seats; the same
    pairing, seed and seat with each copy."""
    gs = results(out)
    key = {(g["a"], g["b"], g["copy"], g["seed"], g["a_seat"]): g["margin"] for g in gs}
    seat = [key[(a, b, c, s, "L")] - key[(a, b, c, s, "R")] for (a, b, c, s, st_) in key if st_ == "L" and (a, b, c, s, "R") in key]
    copy = [key[(a, b, COPIES[0], s, se)] - key[(a, b, COPIES[1], s, se)] for (a, b, c, s, se) in key
            if c == COPIES[0] and (a, b, COPIES[1], s, se) in key]
    left_won = sum((g["margin"] > 0) == (g["a_seat"] == "L") for g in gs if g["margin"] != 0)
    out_ = ["seats and memory copies:"]
    if gs:
        out_.append(f"  the left seat won {left_won} of {sum(g['margin'] != 0 for g in gs)} games")
    if len(seat) > 1:
        m, lo, hi = mci([x / 2 for x in seat])
        out_.append(f"  left seat's edge (half the paired swing, same pairing, seed and copy): {m:+.1f} ({lo:+.1f} to {hi:+.1f}), {len(seat)} pairs")
    if len(copy) > 1:
        m, lo, hi = mci(copy)
        out_.append(f"  copy 1 minus copy 2, for the first-named model (same pairing, seed and seat): {m:+.1f} ({lo:+.1f} to {hi:+.1f}), {len(copy)} pairs")
    return out_


def report(out: Path) -> None:
    man = out / "manifest.jsonl"
    rows = [json.loads(x) for x in man.read_text().splitlines() if x.strip()] if man.exists() else []
    # margin per seed for a over b (both seats, both copies), and each model's decision notes
    pair: dict[tuple[str, str], dict[int, list[int]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    for g in results(out):
        a, b, m = g["a"], g["b"], g["margin"]
        pair[(a, b)][g["seed"]].append(m)
        pair[(b, a)][g["seed"]].append(-m)
    notes = decision_notes(out)
    labels = list(MODELS)
    lines = ["Model league: claude-strategy-memory-recall on four models, every seat reading Haiku's frozen "
             "48-game recall memory; 30 x 60 s, seeds 4000-4035 x both seats x 2 memory copies; margin of the row "
             "model over the column model per seed, 95% interval over seeds", ""]
    w = max(len(x) for x in labels) + 2
    lines.append(" " * w + "".join(f"{c:>26}" for c in labels))
    for a in labels:
        cells = []
        for b in labels:
            per = pair.get((a, b))
            cells.append("" if a == b else ci([st.mean(v) for v in per.values()]) if per else "-")
        lines.append(f"{a:<{w}}" + "".join(f"{c:>26}" for c in cells))
    lines += ["", "each model against the other three (mean of its pairings, games pooled):"]
    for a in labels:
        ms = [m for b in labels if b != a for v in pair.get((a, b), {}).values() for m in v]
        won = sum(m > 0 for m in ms)
        lines.append(f"  {a:<{w}} {st.mean(ms):+7.1f} a game over {len(ms)} games, won {won}" if ms else f"  {a:<{w}} -")
    lines += ["", "decisions: model answers used (the rest fell back to the code chooser), latency, cost, top choices:"]
    for a in labels:
        ns = notes.get(a, [])
        if not ns:
            continue
        used = [n for n in ns if "fallback" not in n]
        lat = latencies(ns)
        cost = sum(n.get("cost", 0) or 0 for n in ns)
        by: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
        for n in used:
            by[n.get("round", 0)][n.get("strategy", "?")] += 1
        falls = collections.Counter(str(n["fallback"])[:60] for n in ns if "fallback" in n)
        mt = model_times(a, ns)
        lines.append(f"  {a:<{w}} {len(used)}/{len(ns)} answered, median {st.median(lat) if lat else 0:.1f} s "
                     f"(model's own {f'{st.median(mt):.1f} s over {len(mt)}' if mt else 'not recorded'}), "
                     f"${cost:.3f}" + (f"; fallbacks: {dict(falls.most_common(2))}" if falls else ""))
        lines.append("      " + "; ".join(f"r{p} " + ", ".join(f"{s} {k}" for s, k in c.most_common(3))
                                          for p, c in sorted(by.items())))
    lines += ["", *effects(out)]
    lines += ["", *(f"error: {r['job']} {r['args']}: {r['error']}" for r in rows if r["kind"] == "error")]
    text = "\n".join(lines)
    (out / "report.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    what, out = sys.argv[1], Path(sys.argv[2])
    if what == "run":
        run(out)
    elif what == "rows":
        dest = Path(sys.argv[3])
        dest.mkdir(parents=True, exist_ok=True)
        for name, data in dataset_rows(out).items():
            (dest / f"{name}.json").write_text(json.dumps(data, indent=0))
            print(name, len(data))
    else:
        report(out)
