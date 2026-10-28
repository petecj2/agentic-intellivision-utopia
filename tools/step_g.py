"""Step G (PLAN.md section 12): does what memory learns carry over? Run unattended.

    uv run python tools/step_g.py run OUT_DIR       # train, checkpoint, evaluate (hours)
    uv run python tools/step_g.py report OUT_DIR    # the results from what has finished

As step C (tools/curve.py), but each copy trains on a mix of opponents, one per seed in
turn (both seats each): code-planner-fish, which a PT raid exploits; code-planner-fish-wary,
which answers it; and greedy, which plays differently again. COPIES copies per arm, from
an empty memory. Checkpoints after 12, 24 and 48 games are frozen and evaluated on seeds
4000-4035 x both seats against code-planner-fish-wary (seen in training); checkpoint 0 and
the last also against two opponents it never trained on: code-planner (no fishing) and
code-planner-fish-noisy (wary, but buys a next-best plan in 30% of rounds).

The opponent-ledger comparison (after step G) runs it with
``G_ARMS=claude-strategy-memory,claude-strategy-memory-opp G_PREFIX=h``, under
``uv run --extra agentengine`` with ``UV_NO_SYNC=1`` so the games it starts keep the
Agent Engine SDK installed, and ``AGENTIC_MEMORY_BASE_URL`` at the local stack.
"""

from __future__ import annotations

import json
import os
import shutil
import statistics as st
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import curve  # noqa: E402
from curve import ROOT, games, guarded, paired, record, series  # noqa: E402

DRY = bool(os.environ.get("G_DRY"))
#: The arms to train (G_ARMS, comma-separated) and the copies' folder prefix (G_PREFIX).
ARMS = tuple(os.environ.get("G_ARMS", ",".join(curve.ARMS)).split(","))
COPIES = 1 if DRY else 2
CHECKPOINTS = (3,) if DRY else (12, 24, 48)
PREFIX = "gdry" if DRY else os.environ.get("G_PREFIX", "g")
TRAIN_SEED = 20000            # copy k trains on seeds TRAIN_SEED + 1000 k, 5 apart
TRAIN_OPPONENTS = ("code-planner-fish", "code-planner-fish-wary", "greedy")
EVAL_SEED, EVAL_SEEDS = 4000, 1 if DRY else 8
EVAL_PARALLEL, EVAL_JOBS = 4, 3
#: First seeds of the evaluation sets at checkpoint 0 and the last (the bake-off adds a second set).
EVAL_FIRSTS = (EVAL_SEED,)
SEEN, UNSEEN = "code-planner-fish-wary", ("code-planner", "code-planner-fish-noisy")


@guarded
def evaluate(out: Path, arm: str, copy: str, ck: int, opponent: str, first: int = EVAL_SEED) -> None:
    tag = f"eval-{arm}-{copy}-vs-{opponent}" + ("" if first == EVAL_SEED else f"-s{first}")
    d = series(out, tag, arm, opponent, EVAL_SEEDS, first,
               {"UTOPIA_MEMORY_COPY": copy, "UTOPIA_MEMORY_FROZEN": "1"}, EVAL_PARALLEL)
    record(out, kind="eval", arm=arm, copy=copy, ck=ck, opponent=opponent, first=first, dir=d)


@guarded
def train(out: Path, arm: str, k: int, evals: ThreadPoolExecutor, pending: list) -> None:
    copy = f"{PREFIX}{k}"
    folder = ROOT / "agent_memory" / f"{arm}-copy{copy}"
    seed, done = TRAIN_SEED + 1000 * k, 0
    for ck in CHECKPOINTS:
        while done < ck:  # one seed, both seats, against the next opponent in turn
            opponent = TRAIN_OPPONENTS[(done // 2) % len(TRAIN_OPPONENTS)]
            d = series(out, f"train-{arm}-{copy}-s{seed}-vs-{opponent}", arm, opponent, 1, seed,
                       {"UTOPIA_MEMORY_COPY": copy})
            record(out, kind="train", arm=arm, copy=copy, seed=seed, opponent=opponent, games=(done + 1, done + 2), dir=d)
            seed, done = seed + 5, done + 2
        snap = folder.with_name(f"{folder.name}-ck{ck}")
        if folder.exists() and not snap.exists():
            shutil.copytree(folder, snap)
        last = ck == CHECKPOINTS[-1]
        for opponent in (SEEN, *UNSEEN) if last else (SEEN,):
            for first in EVAL_FIRSTS if last else (EVAL_SEED,):
                pending.append(evals.submit(evaluate, out, arm, f"{copy}-ck{ck}", ck, opponent, first))


def run(out: Path, extra=None) -> None:
    """``extra(evals, pending)`` submits more evaluations to the same pool (the bake-off's)."""
    out.mkdir(parents=True, exist_ok=True)
    pending: list = []
    with ThreadPoolExecutor(EVAL_JOBS) as evals, ThreadPoolExecutor(len(ARMS) * COPIES) as trainers:
        if extra:
            extra(evals, pending)
        for arm in ARMS:  # checkpoint 0: an empty memory (no folder of that name exists)
            for opponent in (SEEN, *UNSEEN):
                for first in EVAL_FIRSTS:
                    pending.append(evals.submit(evaluate, out, arm, f"{PREFIX}ck0", 0, opponent, first))
        jobs = [trainers.submit(train, out, arm, k, evals, pending) for arm in ARMS for k in range(1, COPIES + 1)]
        for j in jobs:
            j.result()
        for p in list(pending):
            p.result()
    report(out)


def report(out: Path) -> None:
    rows = [json.loads(x) for x in (out / "manifest.jsonl").read_text().splitlines() if x.strip()]
    lines = ["Step G: frozen checkpoints, 8 seeds x both seats each, 30 x 60 s; margin seat-paired by seed, "
             f"pooled over copies; trained on {', '.join(TRAIN_OPPONENTS)} in turn", ""]
    for opponent in (SEEN, *UNSEEN):
        lines.append(f"against {opponent}{'' if opponent == SEEN else ' (never trained on)'}:")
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
    lines.append("training games, mean margin by opponent and half of training:")
    for arm in ARMS:
        for opponent in TRAIN_OPPONENTS:
            tr = [r for r in rows if r["kind"] == "train" and r["arm"] == arm and r["opponent"] == opponent and r["dir"]]
            half = CHECKPOINTS[-1] // 2
            parts = []
            for name, keep in (("first", lambda r: r["games"][1] <= half), ("second", lambda r: r["games"][1] > half)):
                m = [x["margin"] for r in tr if keep(r) for x in games(r["dir"], arm)]
                parts.append(f"{name} half {st.mean(m):+7.1f} ({len(m)} games)" if m else f"{name} half -")
            lines.append(f"  {arm:24} vs {opponent:24} " + "   ".join(parts))
    lines += ["", *(f"error: {r['job']} {r['args']}: {r['error']}" for r in rows if r["kind"] == "error")]
    text = "\n".join(lines)
    (out / "report.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    what, out = sys.argv[1], Path(sys.argv[2])
    run(out) if what == "run" else report(out)
