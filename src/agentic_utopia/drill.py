"""Step 4's end-to-end check: both players run every macro at once, including
cases that must fail, and each outcome is checked against what is expected.

Expected failures come in two kinds: refused before any input (the precheck), and
attempted anyway (``attempt_anyway=True``) to confirm the game itself refuses.
"""

from __future__ import annotations

from dataclasses import dataclass

from .game.machine import GameMachine, GameView, Phase
from .game.rules import cell_centre
from .game.state import decode
from .mame import protocol
from .mame.bridge import BridgeServer
from .game.setup import SetupDriver
from .motor.actuator import Motor
from .motor.commands import Anchor, Build, BuyRebels, Command, Launch, SteerTo, TakeBoat


@dataclass
class WaitForRound(Command):
    """Not a game action: hold this side's queue until round ``n`` is under way."""

    n: int = 2

    def describe(self) -> str:
        return f"wait for round {self.n}"

    def run(self):
        io = yield {}
        while True:
            frame, state = io
            if self.reached(state):
                return
            io = yield {}

    reached = staticmethod(lambda state: False)  # replaced per drill with the machine's view


def at(row: int, col: int) -> dict:
    """SteerTo keyword arguments for the centre of a cell."""
    x, y = cell_centre(row, col)
    return {"x": x, "y": y}


def drill() -> list[tuple[Command, str]]:
    """(command, expected status). Left builds and sails; right too, plus rebels."""
    L, R = "L", "R"
    return [
        (Build(L, item="housing", square=(5, 2)), "succeeded"),            # 100 -> 40
        (Build(L, item="crops", square=(6, 4)), "succeeded"),              # 40 -> 37
        (Build(L, item="crops", square=(6, 4)), "failed"),                 # precheck: occupied
        (Build(L, item="crops", square=(6, 4), attempt_anyway=True), "failed"),   # game refuses
        (Build(L, item="crops", square=(3, 12), attempt_anyway=True), "failed"),  # R's island
        (Launch(L, kind="fishing_boat"), "succeeded"),                     # 37 -> 12
        (Launch(L, kind="fishing_boat"), "failed"),                        # precheck: harbour full
        (TakeBoat(L), "succeeded"),
        (SteerTo(L, **at(6, 0)), "succeeded"),                     # west, along open water
        (SteerTo(L, **at(2, 0)), "succeeded"),                     # then north
        (Anchor(L), "succeeded"),
        (Build(L, item="hospital", square=(5, 3), attempt_anyway=True), "failed"),  # 12 < 75

        (Launch(R, kind="pt_boat"), "succeeded"),                          # 100 -> 60
        (Build(R, item="school", square=(3, 13)), "succeeded"),            # 60 -> 25
        (Build(R, item="hospital", square=(3, 14)), "failed"),             # precheck: gold
        (Build(R, item="hospital", square=(3, 14), attempt_anyway=True), "failed"),  # game refuses
        (TakeBoat(R), "succeeded"),
        (SteerTo(R, **at(4, 19)), "succeeded"),                    # east of the harbour
        (SteerTo(R, **at(9, 19)), "succeeded"),                    # south along the edge
        (Anchor(R), "succeeded"),
        (Build(R, item="crops", square=(7, 17)), "succeeded"),             # 25 -> 22
        (BuyRebels(R), "failed"),                                          # precheck: 22 < 30
        (WaitForRound(R, n=2), "succeeded"),                               # +10 at round end
        (BuyRebels(R), "succeeded"),                                       # 32 -> 2
    ]


def run_drill(server: BridgeServer, *, seed: int = 400, step_timeout: float = 30.0, on_done=None):
    machine = GameMachine()
    driver = SetupDriver(rounds=2, seconds=90, title_enter_at=seed)
    motor = Motor()
    plan = drill()
    for command, _ in plan:
        if isinstance(command, WaitForRound):
            command.reached = (lambda n: lambda state: machine.phase == Phase.ROUND
                               and machine.view.rounds_done + 1 >= n)(command.n)
        motor.submit(command)
    reported: set[int] = set()
    server.wait_for_hello(timeout=step_timeout)
    error = None
    while True:
        st = server.recv_state(timeout=step_timeout)
        view = GameView.from_raw(st.frame, st.raw)
        machine.update(view)
        if machine.phase == Phase.GAME_OVER:
            error = "game ended before the drill finished"
            break
        if machine.phase != Phase.ROUND:
            packet = driver.next_action(machine.phase, view) if not driver.done else None
            server.send(packet or protocol.noop())
            continue
        server.send(motor.packet(st.frame, decode(st.ram)))
        for command, _ in plan:
            if command.status in ("succeeded", "failed") and id(command) not in reported:
                reported.add(id(command))
                if on_done:
                    on_done(command)
        if motor.idle:
            break
    server.send(protocol.quit_())
    return plan, error
