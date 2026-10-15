"""BACKTAB decoding: background cards to text.

Each BACKTAB word is one 8x8 card. Bit 11 set means a GRAM (game-defined) card,
which Utopia uses for the islands. Otherwise bits 3-10 are the GROM card number,
and GROM cards 1-94 are ASCII 33-126 (card 0 is a space). Verified in step 2 against
the title, setup, "TOTALS" and "FINAL SCORE" screens.
"""

from __future__ import annotations

from .memory_map import BACKTAB_COLS, BACKTAB_ROWS

GRAM_BIT = 0x0800
#: What a GRAM card decodes to in text.
GRAPHIC = "#"


def card_char(word: int) -> str:
    if word & GRAM_BIT:
        return GRAPHIC
    card = (word >> 3) & 0xFF
    return chr(card + 32) if 0 < card < 95 else " "


def decode_text(words: list[int]) -> str:
    return "".join(card_char(w) for w in words)


def decode_rows(backtab: list[int]) -> list[str]:
    """240 BACKTAB words to 12 rows of 20 characters."""
    if len(backtab) < BACKTAB_COLS * BACKTAB_ROWS:
        raise ValueError(f"need {BACKTAB_COLS * BACKTAB_ROWS} words, got {len(backtab)}")
    return [decode_text(backtab[r * BACKTAB_COLS:(r + 1) * BACKTAB_COLS]) for r in range(BACKTAB_ROWS)]
