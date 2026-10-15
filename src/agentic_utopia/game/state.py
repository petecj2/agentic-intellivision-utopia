"""Step 3: decode RAM into the whole game state an agent sees.

Input is a word map (address -> 16-bit value) covering the scratchpad
($0100-$01EF) and system RAM ($0200-$035F), as bridge.lua ships with
UTOPIA_BRIDGE_RANGES set. Everything is decoded here, in Python, so it can be
tested without the emulator (agentic-pac-man's rule).

The game-level stage still comes from ``machine.GameMachine``; this module is
the per-player and per-map detail around it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import memory_map as mm

SIDES = ("L", "R")

#: RAM ranges the decoder needs, for bridge.lua.
RAM_RANGES = ((0x0100, 0x01EF), (0x0200, 0x035F))


def _u8(words: dict[int, int], addr: int) -> int:
    return words.get(addr, 0) & 0xFF


def _u16le(words: dict[int, int], addr: int) -> int:
    return _u8(words, addr) | (_u8(words, addr + 1) << 8)


def _card(word: int) -> int | None:
    """GRAM card number of a BACKTAB word, or None for a GROM (text) card."""
    return (word >> 3) & 0x3F if word & 0x0800 else None


def _colour(word: int) -> int:
    """Foreground colour of a BACKTAB card in colour-stack mode: bits 0-2 and 12."""
    return (word & 0x7) | ((word >> 9) & 0x8)


@dataclass(slots=True, frozen=True)
class Player:
    side: str
    gold: int
    census: int
    total_score: int
    last_score: int
    #: item name -> count owned (as the game counts them)
    counts: dict[str, int]
    #: item name selected on the keypad and awaiting Enter, or None
    selected: str | None


@dataclass(slots=True, frozen=True)
class Square:
    row: int
    col: int
    #: "empty", an item name ("fort", "crops", ...), "rebels", or "card<n>"
    contents: str

    @property
    def empty(self) -> bool:
        return self.contents == "empty"


@dataclass(slots=True, frozen=True)
class Boat:
    """An anchored boat: a background card on a water cell."""

    owner: str | None  # "L", "R", or None if the colour is unrecognised
    kind: str          # "fishing_boat" or "pt_boat"
    row: int
    col: int


@dataclass(slots=True, frozen=True)
class MovingObject:
    slot: int
    kind: str
    #: Integer pixel coordinates (the 8.8 values' high bytes) and the 8.8 originals.
    x: int
    y: int
    x88: int
    y88: int

    @property
    def cell(self) -> tuple[int, int]:
        return mm.cursor_cell(self.x88, self.y88)


@dataclass(slots=True, frozen=True)
class GameState:
    players: dict[str, Player]
    islands: dict[str, list[Square]]
    boats: list[Boat]
    objects: list[MovingObject]
    #: Per side: the cursor (or the boat it is steering), or None.
    cursors: dict[str, MovingObject | None] = field(default_factory=dict)

    def free_squares(self, side: str) -> list[Square]:
        return [s for s in self.islands[side] if s.empty]

    def of_kind(self, kind: str) -> list[MovingObject]:
        return [o for o in self.objects if o.kind == kind]


def decode(words: dict[int, int]) -> GameState:
    players = {}
    for i, side in enumerate(SIDES):
        counts = {name: _u8(words, mm.COUNTS_BASE + 2 * (item - 1) + i) for item, name in mm.ITEMS.items()}
        sel = _u8(words, mm.SELECTED_ITEM[i])
        players[side] = Player(
            side=side,
            gold=_u16le(words, mm.GOLD[i]),
            census=_u16le(words, mm.CENSUS[i]),
            total_score=_u16le(words, mm.TOTAL_SCORE[i]),
            last_score=_u8(words, mm.LAST_SCORE[i]),
            counts=counts,
            selected=mm.ITEMS.get(sel) if sel != mm.NO_SELECTION else None,
        )

    islands = {}
    for i, side in enumerate(SIDES):
        squares = []
        for r, c in mm.ISLAND_SQUARES[i]:
            card = _card(words.get(mm.BACKTAB + r * mm.BACKTAB_COLS + c, 0))
            if card is None or card in mm.EMPTY_LAND_CARDS:
                contents = "empty" if card is not None else "card?"
            elif card == mm.CARD_REBELS:
                contents = "rebels"
            elif card in mm.ITEMS:
                contents = mm.ITEMS[card]
            else:
                contents = f"card{card}"
            squares.append(Square(r, c, contents))
        islands[side] = squares

    land = set(mm.ISLAND_SQUARES[0]) | set(mm.ISLAND_SQUARES[1])
    boats = []
    for idx in range(mm.BACKTAB_COLS * (mm.BACKTAB_ROWS - 1)):  # the bottom row is the status line
        r, c = divmod(idx, mm.BACKTAB_COLS)
        if (r, c) in land:
            continue
        w = words.get(mm.BACKTAB + idx, 0)
        card = _card(w)
        if card in (mm.CARD_FISHING_BOAT, mm.CARD_PT_BOAT):
            owner = mm.OWNER_COLOUR.get(_colour(w))
            boats.append(Boat(SIDES[owner] if owner is not None else None, mm.ITEMS[card], r, c))

    objects = []
    for k in range(mm.OBJECT_SLOTS):
        base = mm.OBJECTS + k * mm.OBJECT_WORDS
        t = words.get(base + mm.OBJ_TYPE, 0)
        if t == 0:
            continue
        x88, y88 = words.get(base + mm.OBJ_X, 0), words.get(base + mm.OBJ_Y, 0)
        objects.append(MovingObject(k, mm.OBJECT_KINDS.get(t, f"type{t:04x}"), x88 >> 8, y88 >> 8, x88, y88))
    by_slot = {o.slot: o for o in objects}
    cursors = {side: by_slot.get(mm.SLOT_CURSOR[i]) for i, side in enumerate(SIDES)}

    return GameState(players, islands, boats, objects, cursors)
