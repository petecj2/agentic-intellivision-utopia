"""Utopia RAM addresses, each with how it was established.

CP1610 word addresses, read with ``space:read_u16(addr)`` (PLAN.md section 7.1).
$0100-$01EF is 8-bit RAM: a value over 255 spans two bytes, low byte first.

Game-level words were found in step 2 and cross-checked on two setups (PLAN.md
section 7.3). The economy, building counts, island squares and sprite table were
found in step 3 against on-screen ground truth (side-button displays, end-of-round
SCORES/TOTALS screens, snapshots) and a survey that built on all 58 squares (PLAN.md
section 7.4). The *meaning* of the setup/game-over flag's values is inferred from
when they appear.
"""

from __future__ import annotations

#: Rounds chosen at setup ("TERM OF OFFICE"). 0 until the rounds entry is confirmed.
ROUNDS_TOTAL = 0x018F
#: Turn length in seconds. 0 until the first round starts.
SECONDS_PER_ROUND = 0x0190
#: Seconds left in the round, as on screen. Counts the setting down to 1, and
#: stays at 1 through the end-of-round pause.
TIMER = 0x018D
#: 20 Hz tick within the current second: cycles 0..19 in play, frozen at 0 in the pause.
TICK = 0x018C
#: Rounds completed. Increments the moment a round ends, before the pause.
ROUNDS_DONE = 0x018E
#: 0x4F during setup, 1 once the game is over, 0 otherwise.
FLAG = 0x0191
FLAG_SETUP = 0x4F
FLAG_GAME_OVER = 0x01

#: BACKTAB: 20 x 12 background cards. Row 7, columns 7-12 spell "UTOPIA" on the
#: title screen; the only thing that tells the title from the blank boot frames.
BACKTAB = 0x0200
BACKTAB_COLS = 20
BACKTAB_ROWS = 12
TITLE_WORDS = tuple(BACKTAB + 7 * BACKTAB_COLS + c for c in range(7, 13))


# --- Per-player economy (step 3). Index 0 = left / player 1, 1 = right / player 2.

#: Total score, 16-bit little-endian. Matches the Upper side button and TOTALS.
TOTAL_SCORE = (0x015D, 0x015F)
#: Last completed round's score, 8-bit (a round scores at most 100). Matches the
#: Lower-Right side button and the end-of-round SCORES screen.
LAST_SCORE = (0x0161, 0x0162)
#: Census (population), 16-bit LE. Matches the Lower-Left side button; starts 1000.
CENSUS = (0x0165, 0x0167)
#: Gold, 16-bit LE. Matches the status line.
GOLD = (0x016B, 0x016D)
#: Count of each item owned: COUNTS_BASE + 2 * (item - 1) + side, items 1-9.
#: Every build in step 3 incremented exactly the predicted byte.
COUNTS_BASE = 0x016F
#: Item selected on the keypad but not yet confirmed with Enter; 0x14 = none.
SELECTED_ITEM = (0x0189, 0x018A)
NO_SELECTION = 0x14

#: Keypad items, by key.
ITEMS = {1: "fort", 2: "factory", 3: "crops", 4: "school", 5: "hospital",
         6: "housing", 7: "rebels", 8: "pt_boat", 9: "fishing_boat"}

# --- The map (step 3) ---------------------------------------------------------

#: The 29 squares of each island as (row, col) BACKTAB cells. Exactly the GRAM
#: cells of the map; the survey built crops on every one (PLAN.md section 7.4).
ISLAND_SQUARES = (
    ((2, 2), (3, 1), (3, 2), (3, 3), (4, 1), (4, 2), (4, 3), (5, 1), (5, 2), (5, 3),
     (5, 4), (5, 5), (6, 3), (6, 4), (6, 5), (6, 6), (7, 4), (7, 5), (7, 6), (7, 7),
     (7, 8), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (8, 9), (8, 10), (8, 11)),
    ((2, 10), (2, 11), (2, 13), (2, 16), (3, 10), (3, 11), (3, 12), (3, 13), (3, 14),
     (3, 15), (3, 16), (4, 10), (4, 11), (4, 14), (4, 15), (4, 16), (4, 17), (5, 15),
     (5, 16), (5, 17), (5, 18), (6, 16), (6, 17), (6, 18), (7, 15), (7, 16), (7, 17),
     (7, 18), (8, 17)),
)
#: GRAM card numbers on the map. Buildings and boats use their item number; card 0
#: is solid land and 19-32 are coastline shapes (both: an empty square).
CARD_REBELS = 7
CARD_PT_BOAT = 8
CARD_FISHING_BOAT = 9
EMPTY_LAND_CARDS = frozenset({0, *range(19, 33)})
#: A boat card's foreground colour gives its owner: dark green = left, red = right.
OWNER_COLOUR = {4: 0, 2: 1}


def cursor_cell(x: int, y: int) -> tuple[int, int]:
    """The (row, col) a cursor at 8.8 fixed-point (x, y) builds on. 58/58 in the survey."""
    return ((y >> 8) - 4) >> 3, ((x >> 8) - 4) >> 3


# --- Moving objects (step 3) ----------------------------------------------------

#: Eight 8-word records, one per hardware sprite (MOB).
OBJECTS = 0x031D
OBJECT_SLOTS = 8
OBJECT_WORDS = 8
#: Record layout, as word offsets.
OBJ_ATTR, OBJ_TYPE, OBJ_X, OBJ_Y, OBJ_VELOCITY, OBJ_FLAGS = range(6)
#: Slots by role. The cursor slots carry a player's boat while it is controlled.
SLOT_WEATHER = (0, 1)
SLOT_CURSOR = (2, 3)
SLOT_PIRATE = (4, 5)
SLOT_FISH = (6, 7)
#: OBJ_TYPE values, labelled from annotated snapshots. 0 = slot empty.
OBJECT_KINDS = {
    0x5CB5: "cursor",
    0x5CBC: "fishing_boat",   # a controlled fishing boat, in its owner's cursor slot
    0x5CD3: "pt_boat",        # a controlled PT boat, likewise
    0x5CE4: "sinking_boat",   # a controlled fishing boat a pirate has hit (step 6);
                              # then the cursor returns to its start, boat gone
    0x5D08: "rain_cloud",
    0x5D11: "storm",          # tropical storm or hurricane; not yet told apart
    0x5CFB: "pirate",
    0x5CF2: "fish",
    0x5CEB: "pirate_slot_unknown",  # brief and stationary; unidentified (sinking?)
}


def watch_addresses() -> dict[str, int]:
    """Names and addresses bridge.lua ships in every state packet."""
    watch = {
        "rounds_total": ROUNDS_TOTAL,
        "seconds_per_round": SECONDS_PER_ROUND,
        "timer": TIMER,
        "tick": TICK,
        "rounds_done": ROUNDS_DONE,
        "flag": FLAG,
    }
    watch |= {f"title{i}": addr for i, addr in enumerate(TITLE_WORDS)}
    return watch
