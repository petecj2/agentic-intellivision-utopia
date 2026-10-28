"""The baseline agents' decisions, from hand-built game states."""

from agentic_utopia.agents.base import Observation
from agentic_utopia.agents.baselines import REGISTRY, FixedBuildOrder, Fisher, Greedy, Idle, RandomBuyer
from agentic_utopia.game import memory_map as mm
from agentic_utopia.game.rules import HARBOUR
from agentic_utopia.game.state import Boat, GameState, MovingObject, Player, Square
from agentic_utopia.motor.commands import Anchor, Build, ChaseFish, Launch, TakeBoat


def state(gold=100, squares=None, boats=(), cursor=("cursor", 42, 78), fish=(), pirates=()):
    squares = squares or {}
    counts = {n: 0 for n in mm.ITEMS.values()}
    players = {s: Player(s, gold if s == "L" else 100, 1000, 0, 0, dict(counts), None) for s in "LR"}
    islands = {s: [Square(r, c, squares.get((r, c), "empty")) for r, c in mm.ISLAND_SQUARES[i]]
               for i, s in enumerate("LR")}
    kind, x, y = cursor
    cur = MovingObject(2, kind, x, y, x << 8, y << 8)
    objs = [cur] + [MovingObject(6, "fish", fx, fy, fx << 8, fy << 8) for fx, fy in fish] \
        + [MovingObject(4, "pirate", px, py, px << 8, py << 8) for px, py in pirates]
    return GameState(players, islands, list(boats), objs, {"L": cur, "R": None})


def obs(st, timer=25):
    return Observation(1000, "L", 1, 10, 30, timer, st)


def make(cls):
    a = cls()
    a.reset("L", 10, 30, seed=7)
    return a


def test_registry_has_every_agent():
    assert set(REGISTRY) == {"idle", "random-buyer", "fixed-build-order", "fisher", "greedy", "code-planner", "code-planner-fish", "code-planner-fish-memory", "haiku", "haiku-memory", "haiku-memory-2", "haiku-memory-3", "haiku-memory-3a", "haiku-fa", "haiku-memory-2-fa", "haiku-memory-4", "claude-memory-2",
                             "probe-house-first", "probe-schools", "probe-discount", "probe-rebels", "probe-rebels-r15", "probe-rebels-x5", "probe-rebels-r15x5", "probe-pt-raid", "strategy-memory", "claude-strategy-memory", "code-planner-fish-wary", "code-planner-fish-noisy", "claude-strategy-memory-opp", "claude-strategy-memory-rules", "claude-strategy-memory-recall"}


def test_idle_never_acts():
    assert make(Idle).act(obs(state())) is None


def test_greedy_starts_with_the_biggest_score_gain():
    # A fishing boat is food like a crop (~17 points) plus 1 gold of GDP (+1): 18.
    assert isinstance(make(Greedy).act(obs(state())), Launch)
    # With a boat, food is already 17: a crop adds 13 (to the cap of 30), a house 17.
    boat = [Boat("L", "fishing_boat", *HARBOUR["L"])]
    cmd = make(Greedy).act(obs(state(boats=boat)))
    assert isinstance(cmd, Build) and cmd.item == "housing"
    cmd = make(Greedy).act(obs(state(gold=50, boats=boat)))  # can't afford a house
    assert isinstance(cmd, Build) and cmd.item == "crops"


def test_greedy_stops_buying_a_part_once_it_is_capped():
    sq = {(5, 2): "crops", (6, 4): "crops"}  # food already ~33 -> capped at 30
    taken = [Boat("L", "fishing_boat", *HARBOUR["L"])]
    cmd = make(Greedy).act(obs(state(squares=sq, boats=taken)))
    assert isinstance(cmd, Build) and cmd.item == "housing"


def test_greedy_does_nothing_late_in_the_round():
    assert make(Greedy).act(obs(state(), timer=2)) is None


def test_fixed_order_waits_for_the_next_item_and_builds_nearest():
    a = make(FixedBuildOrder)
    assert a.act(obs(state(gold=40))) is None             # housing costs 60: wait
    cmd = a.act(obs(state(gold=100)))
    assert isinstance(cmd, Build) and cmd.item == "housing"
    assert tuple(cmd.square) == (8, 4)                    # nearest to the cursor at (42, 78)
    assert isinstance(a.act(obs(state(gold=40))), Launch)  # then the fishing boat


def test_fixed_order_skips_a_boat_it_cannot_place():
    a = make(FixedBuildOrder)
    a.i = 1  # fishing boat next
    full = state(boats=[Boat("L", "fishing_boat", *HARBOUR["L"])])
    assert a.act(obs(full)) is None and a.next_item() == "factory"


def test_random_buyer_is_reproducible_by_seed():
    def picks():
        a = make(RandomBuyer)
        out = []
        for _ in range(3000):
            cmd = a.act(obs(state()))
            if cmd:
                out.append(cmd.describe())
        return out
    first = picks()
    assert first and first == picks()


def test_fisher_launches_first():
    assert isinstance(make(Fisher).act(obs(state(gold=30))), Launch)


def test_fisher_takes_its_boat_when_it_cannot_afford_a_building():
    st = state(gold=10, boats=[Boat("L", "fishing_boat", 6, 2)])
    assert isinstance(make(Fisher).act(obs(st)), TakeBoat)


def test_fisher_chases_while_steering_and_anchors_to_build_between_catches():
    a = make(Fisher)
    poor = state(gold=10, cursor=("fishing_boat", 30, 60))
    assert isinstance(a.act(obs(poor)), ChaseFish)
    rich_no_fish = state(gold=100, cursor=("fishing_boat", 30, 60), fish=[(90, 30)])
    assert isinstance(a.act(obs(rich_no_fish)), Anchor)
    rich_on_fish = state(gold=100, cursor=("fishing_boat", 30, 60), fish=[(33, 60)])
    assert isinstance(a.act(obs(rich_on_fish)), ChaseFish)  # don't leave a catch


def test_chase_fish_runs_from_a_pirate():
    cmd = ChaseFish("L")
    st = state(cursor=("fishing_boat", 60, 50), fish=[(80, 50)], pirates=[(70, 50)])
    fields = cmd.step(0, st)
    assert fields.get("disc") == "Left"  # away from the pirate, not toward the fish


def test_player_view_hides_only_the_opponents_private_numbers():
    from agentic_utopia.agents.base import player_view

    st = state(gold=77)
    seen = player_view(st, "L")
    me, them = seen.players["L"], seen.players["R"]
    assert me == st.players["L"]                                   # own numbers: side buttons
    assert them.gold == st.players["R"].gold                       # on screen for both
    assert them.census is None                                     # side buttons are private
    assert them.total_score == st.players["R"].total_score         # SCORES / TOTALS screens
    assert them.last_score == st.players["R"].last_score
    assert set(them.counts.values()) == {None} and them.selected is None
    assert seen.islands == st.islands and seen.boats == st.boats   # the whole map is visible
    assert seen.objects == st.objects
