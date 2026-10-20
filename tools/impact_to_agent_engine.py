"""Build the decision-impact lessons and load them into the local Agent Engine (PLAN.md section 11).

Reads agent_memory/decision-impact/{decisions,patterns}.jsonl (tools/impact_report.py
writes them), writes lessons.jsonl, and saves every lesson as a ``decision_impact``
memory under one scope. A new scope starts empty, so a rebuilt set goes to a new scope
(``--scope decision-impact-v2``) rather than mixing with the old one. Then retrieves
the lessons for two sample situations as a check.

    AGENTIC_MEMORY_BASE_URL=http://localhost:<oe-port> uv run --extra agentengine \\
        python tools/impact_to_agent_engine.py [--scope decision-impact-v1]
"""

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentic_utopia.impact_memory import ImpactStore, build  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="decision-impact-v1")
    ap.add_argument("--check-only", action="store_true", help="skip loading; only run the retrieval check")
    args = ap.parse_args()
    store = ImpactStore(os.environ.get("AGENTIC_MEMORY_BASE_URL", "http://localhost:55035"), args.scope)
    if not args.check_only:
        lessons = build()
        t0 = time.monotonic()
        for i, lesson in enumerate(lessons, 1):
            store.save(lesson)
        print(f"saved {len(lessons)} lessons to scope {args.scope!r} in {time.monotonic() - t0:.1f} s")
        time.sleep(10)  # new writes take seconds to become searchable
    for tags, query in (
            ({"game_length": 30, "phase": "middle", "census_band": "1200_1600", "schools_gap": "behind"},
             "round 15 of 30, census 1,450, 3 schools against the opponent's 6, 70 gold: a house or a school?"),
            ({"game_length": 10, "phase": "early", "census_band": "under_1200", "schools_gap": "level"},
             "round 2 of 10, 45 gold, one house, a fishing boat: buy a factory or a school?")):
        print(f"\n{tags} / {query}")
        for r in store.for_situation(tags, query):
            print(f"  [{r['tags']['kind']}, {r['tags']['choice']}, {r['score']:.2f}] {r['content'][:160]}")


if __name__ == "__main__":
    main()
