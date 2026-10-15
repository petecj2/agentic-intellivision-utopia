"""Game rules the action layer needs: costs, and where boats appear.

Costs are from the manual; those marked verified matched a gold change in step 3
or 4. Harbour cells are where a launched boat's card appeared in step 3.
"""

from __future__ import annotations

COSTS = {
    "fort": 50,
    "factory": 40,
    "crops": 3,          # verified
    "school": 35,        # verified
    "hospital": 75,
    "housing": 60,       # verified
    "rebels": 30,
    "pt_boat": 40,       # verified
    "fishing_boat": 25,  # verified
}

#: Keypad key for each item.
KEYS = {"fort": "1", "factory": "2", "crops": "3", "school": "4", "hospital": "5",
        "housing": "6", "rebels": "7", "pt_boat": "8", "fishing_boat": "9"}

BUILDINGS = ("fort", "factory", "crops", "school", "hospital", "housing")
BOATS = ("pt_boat", "fishing_boat")

#: (row, col) where each side's launched boat appears.
HARBOUR = {"L": (6, 2), "R": (4, 18)}


def cell_centre(row: int, col: int) -> tuple[int, int]:
    """Integer pixel position whose cursor cell is (row, col), in its middle."""
    return 8 * col + 8, 8 * row + 8
