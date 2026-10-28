"""The memory bake-off (PLAN.md section 12.1): the same Haiku strategist with different memory. Run unattended.

    uv run --extra agentengine python tools/bakeoff.py run OUT_DIR      # train, checkpoint, evaluate (a day or more)
    uv run python tools/bakeoff.py report OUT_DIR                       # the results from what has finished

Every arm chooses at rounds 1, 11 and 21 for code-planner-fish's executor and trains as
step G does (tools/step_g.py): 2 copies, 48 games on code-planner-fish,
code-planner-fish-wary and greedy in turn, seeds 21000/22000 up, frozen checkpoints at
12, 24 and 48. Only the memory differs:

| Arm | Memory |
|---|---|
| none | claude-strategy-memory with an empty memory (its checkpoint 0, evaluated twice) |
| pooled ledger | claude-strategy-memory |
| split ledger | claude-strategy-memory-opp (ledger in Agent Engine, split by the opponent) |
| ledger + rules | claude-strategy-memory-rules (Claude rewrites its rules after every game) |
| recall | claude-strategy-memory-recall (no ledger: similar past decisions from Agent Engine) |

The pooled and split arms were trained in the opponent-ledger run (PRIOR, same seeds,
opponents and code), so they aren't retrained; this run trains the other two, and
evaluates every arm's empty memory and 48-game checkpoints on a second set of 8 seeds
(4040-4075, both seats) beside the first (4000-4035), so each comparison has 16 seeds.

Run it with the local Agent Engine stack up, ``UV_NO_SYNC=1`` and
``AGENTIC_MEMORY_BASE_URL`` set, as step_g.py's docstring says.
"""

from __future__ import annotations

import collections
import json
import os
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import step_g  # noqa: E402
from curve import ROOT, games  # noqa: E402

PRIOR = ROOT / "runs" / "opp-ledger-20261027"
TRAINED = ("claude-strategy-memory", "claude-strategy-memory-opp")
NEW = tuple(os.environ.get("BAKEOFF_ARMS", "claude-strategy-memory-rules,claude-strategy-memory-recall").split(","))
SECOND = step_g.EVAL_SEED + 5 * step_g.EVAL_SEEDS  # 4040
LABELS = {"none": "none (empty memory)", "claude-strategy-memory": "pooled ledger",
          "claude-strategy-memory-opp": "split ledger", "claude-strategy-memory-rules": "ledger + rules",
          "claude-strategy-memory-recall": "recall (Agent Engine)"}


def extend(out: Path):
    """The second seed set for the arms PRIOR trained, and a second run of the empty memory."""
    def submit(evals, pending):
        base = "claude-strategy-memory"
        if step_g.DRY:  # one game pair is enough to see the jobs run
            pending.append(evals.submit(step_g.evaluate, out, base, "gdryck0b", 0, step_g.SEEN, SECOND))
            return
        for opponent in (step_g.SEEN, *step_g.UNSEEN):
            for first in (step_g.EVAL_SEED, SECOND):
                pending.append(evals.submit(step_g.evaluate, out, base, "hck0b", 0, opponent, first))
            for arm in TRAINED:
                pending.append(evals.submit(step_g.evaluate, out, arm, "hck0", 0, opponent, SECOND))
                for k in range(1, step_g.COPIES + 1):
                    pending.append(evals.submit(step_g.evaluate, out, arm, f"h{k}-ck48", 48, opponent, SECOND))
    return submit


def run(out: Path) -> None:
    step_g.ARMS, step_g.PREFIX = NEW, "gdry" if step_g.DRY else "h"
    step_g.EVAL_FIRSTS = (step_g.EVAL_SEED, SECOND)
    step_g.run(out, extra=extend(out))
    report(out)


def rows_of(out: Path) -> list[dict]:
    rows = []
    for d in (PRIOR, out):
        p = d / "manifest.jsonl"
        if p.exists():
            rows += [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    return rows


def by_seed(rows, arm, ck, opponent, copy=None) -> dict[int, float]:
    """The margin per seed (both seats, every copy), for one arm and checkpoint."""
    by: dict[int, list[int]] = collections.defaultdict(list)
    for r in rows:
        if (r["kind"] == "eval" and r["arm"] == arm and r["ck"] == ck and r["opponent"] == opponent and r["dir"]
                and (copy is None or r["copy"] == copy)):
            for g in games(r["dir"], arm):
                by[g["seed"]].append(g["margin"])
    return {s: st.mean(v) for s, v in by.items()}


def ci(xs: list[float]) -> str:
    if len(xs) < 2:
        return f"{len(xs)} seeds"
    m, se = st.mean(xs), st.stdev(xs) / len(xs) ** 0.5
    return f"{m:+7.1f} ({m - 1.96 * se:+.1f} to {m + 1.96 * se:+.1f})"


def diff(a: dict, b: dict) -> str:
    d = [a[s] - b[s] for s in a if s in b]
    return f"{ci(d)} ahead {sum(x > 0 for x in d)}/{len(d)}" if d else "-"


def report(out: Path) -> None:
    rows = rows_of(out)
    arms = (*TRAINED, *NEW)
    lines = ["Memory bake-off: the same Haiku strategist, different memory; frozen checkpoints, 30 x 60 s, margin per "
             "seed (both seats, copies pooled), 95% interval over seeds; differences paired by seed", ""]
    for opponent in (step_g.SEEN, *step_g.UNSEEN):
        lines.append(f"against {opponent}{'' if opponent == step_g.SEEN else ' (never trained on)'}:")
        none = by_seed(rows, "claude-strategy-memory", 0, opponent)  # hck0 and hck0b: both empty
        pooled = by_seed(rows, "claude-strategy-memory", 48, opponent)
        lines.append(f"  {LABELS['none']:24} {ci(list(none.values()))}  ({len(none)} seeds)")
        for arm in arms:
            m = by_seed(rows, arm, 48, opponent)
            if not m:
                continue
            vs_pooled = "" if arm == "claude-strategy-memory" else f"   vs pooled {diff(m, pooled)}"
            lines.append(f"  {LABELS[arm]:24} {ci(list(m.values()))}  ({len(m)} seeds)   vs none {diff(m, none)}{vs_pooled}")
        lines.append("")
    lines.append("the curve against code-planner-fish-wary (first seed set), by checkpoint:")
    for arm in arms:
        parts = []
        for ck in (0, *step_g.CHECKPOINTS):
            m = by_seed([r for r in rows if r.get("first", step_g.EVAL_SEED) == step_g.EVAL_SEED and
                         r.get("copy") != "hck0b"], arm, ck, step_g.SEEN)
            parts.append(f"ck{ck} {st.mean(m.values()):+.0f}" if m else f"ck{ck} -")
        lines.append(f"  {LABELS[arm]:24} " + "  ".join(parts))
    cost = 0.0
    for r in rows:
        if r.get("dir") and r.get("arm") in arms:
            for f in Path(r["dir"]).glob("*/result.json"):
                for notes in json.loads(f.read_text()).get("agent_notes", {}).values():
                    cost += sum(n.get("cost", 0) or 0 for n in notes)
    lines += ["", f"Haiku cost so far (every arm, both runs): ${cost:.2f}",
              *(f"error: {r['job']} {r['args']}: {r['error']}" for r in rows if r["kind"] == "error")]
    text = "\n".join(lines)
    (out / "report.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    what, out = sys.argv[1], Path(sys.argv[2])
    run(out) if what == "run" else report(out)
