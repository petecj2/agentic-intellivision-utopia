"""Step C (PLAN.md section 12): the learning curve, run unattended.

    uv run python tools/curve.py run OUT_DIR       # train, checkpoint, evaluate (hours)
    uv run python tools/curve.py report OUT_DIR    # the curve from what has finished

Each arm (strategy-memory, claude-strategy-memory) trains COPIES copies side by side,
each on its own stream of games against code-planner-fish (both seats a seed, one game
after another, since a copy's games share its memory). After 8, 16, 32 and 64 games
the copy's memory folder is copied to a checkpoint (``<folder>-ckN``), and that
checkpoint, frozen (UTOPIA_MEMORY_FROZEN=1: read, never written), plays the evaluation
seeds against code-planner-fish while training goes on. Checkpoint 0 is an empty
memory, once per arm. Every checkpoint plays the same seeds, so the seeds cancel and
the curve is memory's. The last checkpoints (and 0) also play code-planner-fish-wary,
which answers a PT raid: what is learned against code-planner-fish, tried on an
opponent that adapts (step G's first test).

OUT_DIR gets manifest.jsonl (one line per finished series) and every series' log.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import statistics as st
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARMS = ("strategy-memory", "claude-strategy-memory")
DRY = bool(os.environ.get("CURVE_DRY"))  # a few games end to end, in their own folders
COPIES = 1 if DRY else 4
CHECKPOINTS = (2,) if DRY else (8, 16, 32, 64)
PREFIX = "dry" if DRY else "c"
TRAIN_SEED = 10000          # copy k trains on seeds TRAIN_SEED + 1000 k, 5 apart
EVAL_SEED, EVAL_SEEDS = 4000, 1 if DRY else 8
EVAL_PARALLEL, EVAL_JOBS = 4, 2
OPPONENT, WARY = "code-planner-fish", "code-planner-fish-wary"
RX = "--rounds 30 --seconds 60".split()

lock = threading.Lock()


def series(out: Path, tag: str, a: str, b: str, seeds: int, first: int, env: dict, parallel: int = 1) -> str | None:
    log = out / f"{tag}.log"
    cmd = ["uv", "run", "utopia-agent", "series", a, b, "--seeds", str(seeds), "--first-seed", str(first), *RX]
    if parallel > 1:
        cmd += ["--parallel", str(parallel)]
    with log.open("w") as f:
        rc = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUNBUFFERED": "1", **env}).returncode
    m = re.search(r"^series dir\s+(\S+)", log.read_text(), re.M)
    return m.group(1) if m else None


def record(out: Path, **row) -> None:
    with lock, (out / "manifest.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")


def guarded(fn):
    def run(out, *a, **kw):
        try:
            return fn(out, *a, **kw)
        except Exception as exc:  # logged; the rest of the run goes on
            record(out, kind="error", job=fn.__name__, args=[str(x) for x in a], error=repr(exc))
    return run


@guarded
def evaluate(out: Path, arm: str, copy: str, ck: int, opponent: str = OPPONENT) -> None:
    tag = f"eval-{arm}-{copy}-ck{ck}-vs-{opponent}"
    d = series(out, tag, arm, opponent, EVAL_SEEDS, EVAL_SEED,
               {"UTOPIA_MEMORY_COPY": copy, "UTOPIA_MEMORY_FROZEN": "1"}, EVAL_PARALLEL)
    record(out, kind="eval", arm=arm, copy=copy, ck=ck, opponent=opponent, dir=d)


@guarded
def train(out: Path, arm: str, k: int, evals: ThreadPoolExecutor, pending: list) -> None:
    copy = f"{PREFIX}{k}"
    folder = ROOT / "agent_memory" / f"{arm}-copy{copy}"
    seed, done = TRAIN_SEED + 1000 * k, 0
    for ck in CHECKPOINTS:
        n = (ck - done) // 2
        d = series(out, f"train-{arm}-{copy}-to{ck}", arm, OPPONENT, n, seed, {"UTOPIA_MEMORY_COPY": copy})
        record(out, kind="train", arm=arm, copy=copy, games=(done + 1, ck), dir=d)
        seed, done = seed + 5 * n, ck
        snap = folder.with_name(f"{folder.name}-ck{ck}")
        if folder.exists() and not snap.exists():
            shutil.copytree(folder, snap)
        pending.append(evals.submit(evaluate, out, arm, f"{copy}-ck{ck}", ck))
    pending.append(evals.submit(evaluate, out, arm, f"{copy}-ck{CHECKPOINTS[-1]}", CHECKPOINTS[-1], WARY))


def run(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    pending: list = []
    with ThreadPoolExecutor(EVAL_JOBS) as evals, ThreadPoolExecutor(len(ARMS) * COPIES) as trainers:
        for arm in ARMS:  # checkpoint 0: an empty memory (no folder named "ck0" exists)
            pending.append(evals.submit(evaluate, out, arm, f"{PREFIX}ck0", 0))
            pending.append(evals.submit(evaluate, out, arm, f"{PREFIX}ck0", 0, WARY))
        jobs = [trainers.submit(train, out, arm, k, evals, pending) for arm in ARMS for k in range(1, COPIES + 1)]
        for j in jobs:
            j.result()
        for p in list(pending):
            p.result()
    report(out)


# -- the report ---------------------------------------------------------------------


def games(d: str, arm: str) -> list[dict]:
    rows = []
    for f in Path(d).glob("*/result.json"):
        r = json.loads(f.read_text())
        if r.get("error"):
            continue
        s = "L" if r["agents"]["L"] == arm else "R"
        o = "R" if s == "L" else "L"
        rows.append({"seed": r["seed"], "margin": r["final"][s] - r["final"][o], "won": r["final"][s] > r["final"][o],
                     "arms": [n.get("strategy") for n in r.get("agent_notes", {}).get(s, []) if "strategy" in n]})
    return rows


def paired(rows: list[dict]) -> str:
    by: dict = {}
    for r in rows:
        by.setdefault(r["seed"], []).append(r["margin"])
    xs = [st.mean(v) for v in by.values()]
    if len(xs) < 2:
        return f"{len(rows)} games"
    m, se = st.mean(xs), st.stdev(xs) / len(xs) ** 0.5
    won = sum(r["won"] for r in rows)
    return f"{m:+7.1f} ({m - 1.96 * se:+.1f} to {m + 1.96 * se:+.1f})  won {won}/{len(rows)}"


def report(out: Path) -> None:
    rows = [json.loads(x) for x in (out / "manifest.jsonl").read_text().splitlines() if x.strip()]
    errors = [r for r in rows if r["kind"] == "error"]
    lines = ["Step C: frozen checkpoints, 8 seeds x both seats each, 30 x 60 s; margin seat-paired by seed, "
             "pooled over copies", ""]
    for opponent in (OPPONENT, WARY):
        lines.append(f"against {opponent}:")
        for arm in ARMS:
            for ck in (0, *CHECKPOINTS):
                ev = [r for r in rows if r["kind"] == "eval" and r["arm"] == arm and r["ck"] == ck
                      and r["opponent"] == opponent and r["dir"]]
                if not ev:
                    continue
                g = [x for r in ev for x in games(r["dir"], arm)]
                choices: dict = {}
                for x in g:
                    for i, a in enumerate(x["arms"]):
                        choices.setdefault(i, {}).setdefault(a, 0)
                        choices[i][a] += 1
                top = "; ".join(f"r{(1, 11, 21)[i]} " + ", ".join(f"{a} {n}" for a, n in sorted(c.items(), key=lambda kv: -kv[1])[:2])
                                for i, c in sorted(choices.items()))
                lines.append(f"  {arm:24} ck{ck:<3} copies {len(ev)}  {paired(g)}   {top}")
        lines.append("")
    lines += [f"error: {r['job']} {r['args']}: {r['error']}" for r in errors]
    text = "\n".join(lines)
    (out / "report.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    what, out = sys.argv[1], Path(sys.argv[2])
    run(out) if what == "run" else report(out)
