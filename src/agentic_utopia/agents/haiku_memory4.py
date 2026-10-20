"""haiku-memory-4: haiku-memory-2's memory plus what decisions led to, from Agent Engine.

The line so far: haiku-memory-2 split memory by kind (code-measured facts, cited rules,
similar past rounds); haiku-memory-3 moved it into Agent Engine, where vector search
over text found rounds that read alike rather than situations that were alike. This
one keeps haiku-memory-2's memory as it is and adds the decision-impact lessons
(impact_memory.py): what purchases, and runs of purchases, in the same situation led
to, from every logged game, computed by code. They live in Agent Engine as the custom
type ``decision_impact`` and are retrieved by **exact filters on the situation's tags**
(game length, phase, census band, schools against the opponent), then ranked by
similarity to the round's question: the retrieval haiku-memory-3 lacked.

Advised by code-planner-fish, like the other "-fa" agents (PLAN.md section 11). Every
kind of memory can still be switched off by spec, e.g. ``haiku-memory-4[impact]``.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..config import PROJECT_ROOT
from .haiku_memory2 import SWITCHES, HaikuMemory2

MEMORY_DIR = Path(os.environ.get("UTOPIA_HAIKU_MEMORY4_DIR", PROJECT_ROOT / "agent_memory" / "haiku-memory-4"))


class HaikuMemory4(HaikuMemory2):
    """haiku-memory-2's memory plus decision-impact lessons from Agent Engine."""

    name = "haiku-memory-4"
    FISH_ADVISOR = True
    switches = frozenset(SWITCHES)
    #: UTOPIA_IMPACT_BACKEND=file reads the same lessons from lessons.jsonl instead.
    IMPACT_BACKEND = os.environ.get("UTOPIA_IMPACT_BACKEND", "agentengine")

    def __init__(self, client=None, memory_dir: Path | None = None, switches=None) -> None:
        super().__init__(client, memory_dir or MEMORY_DIR, switches)
