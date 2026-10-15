"""Step 5: the end-of-round economy, checked against 240 real round results.

Everything runs once per side when a round ends, in this order (PLAN.md section
2.4, corrected in section 7.6):

1. Income. Gold paid at the round end. Matches the disassembly exactly (240/240).
2. Population. The disassembly's rates with **base mortality 2.1%, not 1.1%**, and
   **no 4.0% fertility floor** (four schools took fertility to 3.8% and the census
   followed 3.8%).
   Within one person of the game every time (240/240), but exact only ~70% of the
   time: the game's internal arithmetic carries something this model doesn't see.
3. Round score. The disassembly's four parts, but each part is **rounded to the
   nearest whole number**, the census is the one **after** this round's growth (in
   whole hundreds), and the GDP part includes gold **earned during the round** (rain
   over crops, fishing over fish). 234/240 exact; the other 6 are each 1 point low.
4. Rebellion. The disassembly's thresholds, with **removal taking priority**: when
   both conditions hold, a rebel is removed if there is one, and nothing happens if
   there isn't. All non-random cases matched.

"Counts" here are what is actually on the map (squares and anchored boats), which
is what the game scores: the counts table in RAM doesn't drop when rebels or
weather destroy a building.
"""

from __future__ import annotations

from dataclasses import dataclass

FLAT_INCOME = 10
MAX_POPULATION = 9999


@dataclass(slots=True, frozen=True)
class Holdings:
    """What one side has on the map when the round ends."""

    factories: int = 0
    schools: int = 0
    hospitals: int = 0
    housing: int = 0
    crops: int = 0
    fishing_boats: int = 0
    forts: int = 0
    rebels: int = 0  # rebel squares on the island

    @classmethod
    def from_state(cls, state, side: str) -> "Holdings":
        """From a decoded game.state.GameState."""
        on = {}
        for sq in state.islands[side]:
            on[sq.contents] = on.get(sq.contents, 0) + 1
        boats = sum(1 for b in state.boats if b.owner == side and b.kind == "fishing_boat")
        cur = state.cursors.get(side)
        if cur is not None and cur.kind == "fishing_boat":
            boats += 1
        return cls(factories=on.get("factory", 0), schools=on.get("school", 0),
                   hospitals=on.get("hospital", 0), housing=on.get("housing", 0),
                   crops=on.get("crops", 0), fishing_boats=boats,
                   forts=on.get("fort", 0), rebels=on.get("rebels", 0))


def productivity_bonus(h: Holdings) -> int:
    return min(30, (h.schools + h.hospitals) * h.factories + h.hospitals)


def gdp_gold(h: Holdings, earned_in_round: int = 0) -> int:
    """Gold that counts as the round's GDP: end-of-round production plus what was
    earned during the round. The flat 10 is not GDP."""
    return 4 * h.factories + h.fishing_boats + productivity_bonus(h) + earned_in_round


def income(h: Holdings) -> int:
    """Gold paid at the end of the round. Exact on 240/240 rounds."""
    return gdp_gold(h) + FLAT_INCOME


#: Lowest fertility allowed, per mille. The disassembly says 40 (4.0%), but the
#: game followed 38 with four schools; nothing lower has been observed yet.
FERTILITY_FLOOR = 0


def rates_per_mille(h: Holdings) -> tuple[int, int]:
    """(fertility, mortality) in tenths of a percent."""
    fertility = max(FERTILITY_FLOOR, 50 + 3 * h.crops + 3 * h.hospitals + 1 * h.housing - 3 * h.schools)
    mortality = min(40, max(2, 21 - 3 * h.hospitals) + 1 * h.factories)
    return fertility, mortality


def population(pop: int, h: Holdings) -> int:
    """Next census. Within one person of the game on 240/240 rounds."""
    fertility, mortality = rates_per_mille(h)
    return min(MAX_POPULATION, pop + pop * fertility // 1000 - pop * mortality // 1000)


def _round_half_up(x: float) -> int:
    return int(x + 0.5)


def _food_units(h: Holdings) -> int:
    """(boats + crops) x 500 as the game computes it: a signed 16-bit word, which
    overflows above 65 (disassembly; unverified, and far beyond 29 squares)."""
    v = ((h.fishing_boats + h.crops) * 500) & 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


@dataclass(slots=True, frozen=True)
class RoundScore:
    housing: int
    gdp: int
    food: int
    welfare: int

    @property
    def total(self) -> int:
        return min(100, self.housing + self.gdp + self.food + self.welfare)


def round_score(h: Holdings, pop_after: int, earned_in_round: int = 0) -> RoundScore:
    """The round's score. Exact on 234/240 rounds; the rest are 1 point low."""
    hundreds = max(1, pop_after // 100)
    return RoundScore(
        housing=min(30, _round_half_up(h.housing * 500 / hundreds / 3)),
        gdp=min(30, _round_half_up(gdp_gold(h, earned_in_round) * 100 / hundreds / 12)),
        food=min(30, _round_half_up(_food_units(h) / hundreds / 3)),
        welfare=h.schools + h.hospitals,
    )


def rebellion(score: int, previous_score: int, rebels: int) -> int:
    """Change in rebels at the next round: -1, 0 or +1.

    An added rebel lands on a random square of the island (sometimes one that
    already has rebels, so the visible count may not rise).
    """
    if score > 70 or score > previous_score + 10:
        return -1 if rebels else 0
    if score < 30 or score < previous_score - 10:
        return 1
    return 0


@dataclass(slots=True, frozen=True)
class RoundResult:
    income: int
    population: int
    score: RoundScore
    rebels: int


def end_of_round(h: Holdings, pop: int, previous_score: int, earned_in_round: int = 0) -> RoundResult:
    """Everything the game does to one side when a round ends."""
    pop_after = population(pop, h)
    score = round_score(h, pop_after, earned_in_round)
    return RoundResult(income(h), pop_after, score, rebellion(score.total, previous_score, h.rebels))
