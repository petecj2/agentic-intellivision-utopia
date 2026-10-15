"""Helpers for analysing tools/record_ram.py recordings (step 3 probing)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentic_utopia.game.screen import decode_rows  # noqa: E402


def load(path):
    """Yield (frame, words) where words maps address -> 16-bit value."""
    for line in open(path):
        rec = json.loads(line)
        words = {}
        for key, blob in rec.items():
            if key == "frame":
                continue
            base = int(key, 16)
            for i in range(0, len(blob), 4):
                words[base + i // 4] = int(blob[i:i + 4], 16)
        yield rec["frame"], words


def rows(words):
    return decode_rows([words[0x200 + i] for i in range(240)])
