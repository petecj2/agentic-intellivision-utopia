"""The model league (PLAN.md section 12.1): the bake-off's best memory on four models, playing each other.

    uv run --extra agentengine python tools/model_league.py run OUT_DIR      # a round robin (hours)
    uv run python tools/model_league.py report OUT_DIR                       # the results so far

Every seat is claude-strategy-memory-recall reading the same memory: a frozen copy of
Haiku's recall memory after 48 bake-off games (copies h1 and h2, from
runs/bakeoff-20261028), so only the model that reads it and chooses differs. Each pair
of models plays seeds 4000-4035 from both seats with each memory copy (32 games), at
30 x 60 s.

Run it as the bake-off is run (Agent Engine up, ``UV_NO_SYNC=1``,
``AGENTIC_MEMORY_BASE_URL``), with Ollama serving qwen3.6:35b-a3b and
``OPENROUTER_API_KEY`` in .env for Liquid and Jev.
"""

from __future__ import annotations

import collections
import itertools
import json
import os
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
    "LFM2.5 24B": f"{BASE}@openrouter:liquid/lfm-2.5-24b-a2b",
    "Jev 1.13": f"{BASE}@jev:typesafe/jev-1.13",
}
COPIES = ("h1-ck48", "h2-ck48")
FIRST, SEEDS, PARALLEL, JOBS = 4000, 8, 4, 3
ENV = {"UTOPIA_MEMORY_FROZEN": "1", "UTOPIA_BRIDGE_WAIT_TIMEOUT": "5400"}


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


def report(out: Path) -> None:
    rows = [json.loads(x) for x in (out / "manifest.jsonl").read_text().splitlines() if x.strip()]
    # margin per seed for a over b (both seats, both copies), and each model's decision notes
    pair: dict[tuple[str, str], dict[int, list[int]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    notes: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:
        if r["kind"] != "match" or not r["dir"]:
            continue
        a, b = r["a"], r["b"]
        for f in sorted(Path(r["dir"]).glob("*/result.json")):
            x = json.loads(f.read_text())
            if x.get("error") or not x.get("final"):
                continue
            side = {MODELS[a]: None, MODELS[b]: None}
            for s, name in x["agents"].items():
                side[name] = s
            sa, sb = side[MODELS[a]], side[MODELS[b]]
            m = x["final"][sa] - x["final"][sb]
            pair[(a, b)][x["seed"]].append(m)
            pair[(b, a)][x["seed"]].append(-m)
            for label, s in ((a, sa), (b, sb)):
                notes[label] += [n for n in x["agent_notes"].get(s, []) if "chooser" in n]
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
        lat = [n["latency"] for n in used if n.get("latency") is not None]
        cost = sum(n.get("cost", 0) or 0 for n in ns)
        by: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
        for n in used:
            by[n.get("round", 0)][n.get("strategy", "?")] += 1
        falls = collections.Counter(str(n["fallback"])[:60] for n in ns if "fallback" in n)
        lines.append(f"  {a:<{w}} {len(used)}/{len(ns)} answered, median {st.median(lat) if lat else 0:.1f} s, "
                     f"${cost:.3f}" + (f"; fallbacks: {dict(falls.most_common(2))}" if falls else ""))
        lines.append("      " + "; ".join(f"r{p} " + ", ".join(f"{s} {k}" for s, k in c.most_common(3))
                                          for p, c in sorted(by.items())))
    lines += ["", *(f"error: {r['job']} {r['args']}: {r['error']}" for r in rows if r["kind"] == "error")]
    text = "\n".join(lines)
    (out / "report.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    what, out = sys.argv[1], Path(sys.argv[2])
    run(out) if what == "run" else report(out)
