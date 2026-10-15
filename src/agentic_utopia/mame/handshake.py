"""Build step 1: prove the bridge round-trips and that each controller moves its own cursor.

The driver is shared by the real MAME path and the mock path, so a green mock run
exercises the same Python that faces the emulator.

Success criteria (PLAN.md section 7, step 1):

  1. bridge.lua connects; its hello reports every input bound on both controllers
     and the disc in digital mode.
  2. State packets arrive and the frame counter advances.
  3. RAM changes while nobody touches anything: emulation is running.
  4. Each controller moves its own cursor: some RAM words change only while the
     left disc is held, and others only while the right disc is held.
  5. Every input change comes back from bridge.lua, frame-stamped, for both sides.

Criterion 4 is decided by a differential tally rather than known addresses, which
step 3 has yet to find. The session alternates idle phases with phases where only
one disc is held. A word that moves in idle phases is background (timer, weather,
fish). A word that moves only in left-disc phases is driven by the left controller,
and likewise for the right. Those are also the first candidates for step 3's
cursor addresses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json

from . import protocol
from .bridge import BridgeServer
from .protocol import Hello, InputEvent

#: RAM sampled each game tick: 8-bit scratchpad and 16-bit system RAM (which holds
#: BACKTAB). $01F0-$01FF is the sound chip and STIC registers sit below $0100;
#: both are skipped so the probe has no side effects on hardware registers.
RAM_RANGES = ((0x0100, 0x01EF), (0x0200, 0x035F))

#: The game logic ticks at 20 Hz, i.e. every 3 frames.
SAMPLE_EVERY = 3


@dataclass(slots=True, frozen=True)
class Phase:
    name: str
    side: str | None = None   # which disc is held, None for idle
    disc: str | None = None


#: After the islands appear: idle, then one disc at a time, idle between each.
PHASES = (
    Phase("idle-1"),
    Phase("L-right", "L", "Right"),
    Phase("idle-2"),
    Phase("R-left", "R", "Left"),
    Phase("idle-3"),
    Phase("L-down", "L", "Down"),
    Phase("idle-4"),
    Phase("R-up", "R", "Up"),
    Phase("idle-5"),
)


@dataclass(slots=True)
class SessionPlan:
    """Frame timings. The setup timings are the ones that worked in step 0."""

    rounds: int = 10
    seconds: int = 30
    title_enter_at: int = 400
    key_gap: int = 40
    #: The islands were on screen by frame ~800 in step 0.
    play_starts_at: int = 800
    phase_frames: int = 90

    def setup_presses(self) -> list[tuple[int, str]]:
        """(frame, key) for title -> rounds -> turn length, all on the left keypad."""
        keys = ["Enter", *str(self.rounds), "Enter", *str(self.seconds), "Enter"]
        return [(self.title_enter_at + i * self.key_gap, k) for i, k in enumerate(keys)]

    def phase_at(self, frame: int) -> Phase | None:
        offset = frame - self.play_starts_at
        if offset < 0:
            return None
        index = offset // self.phase_frames
        return PHASES[index] if index < len(PHASES) else None

    @property
    def ends_at(self) -> int:
        return self.play_starts_at + len(PHASES) * self.phase_frames


@dataclass(slots=True)
class WordStats:
    """How one RAM word behaved within one phase."""

    first: int
    last: int
    changes: int = 0


@dataclass(slots=True)
class HandshakeReport:
    hello: Hello | None = None
    exchanges: int = 0
    first_frame: int = 0
    last_frame: int = 0
    max_frame_gap: int = 0
    samples: int = 0
    #: phase name -> address -> stats
    phases: dict[str, dict[int, WordStats]] = field(default_factory=dict)
    events: list[InputEvent] = field(default_factory=list)
    snapshots: int = 0
    lua_logs: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def frames_advanced(self) -> int:
        return self.last_frame - self.first_frame

    def _moved(self, predicate) -> set[int]:
        out: set[int] = set()
        for phase in PHASES:
            if predicate(phase):
                out |= {a for a, s in self.phases.get(phase.name, {}).items() if s.changes}
        return out

    @property
    def background(self) -> set[int]:
        return self._moved(lambda p: p.side is None)

    def driven_by(self, side: str) -> list[int]:
        """Words that moved only while ``side``'s disc was held."""
        other = "R" if side == "L" else "L"
        mine = self._moved(lambda p: p.side == side)
        theirs = self._moved(lambda p: p.side == other)
        return sorted(mine - theirs - self.background)

    def bridge_problems(self) -> list[str]:
        problems: list[str] = []
        if self.error:
            problems.append(self.error)
        if self.hello is None:
            problems.append("no hello packet: bridge.lua never identified itself")
            return problems
        if self.hello.protocol != protocol.PROTOCOL_VERSION:
            problems.append(
                f"protocol mismatch: Lua v{self.hello.protocol}, Python v{protocol.PROTOCOL_VERSION}"
            )
        for side, names in self.hello.missing_inputs().items():
            problems.append(f"side {side}: unbound inputs {', '.join(names)}")
        for side in protocol.SIDES:
            mode = self.hello.disc_mode.get(side, "unbound")
            if mode != "digital":
                problems.append(f"side {side}: disc emulation is {mode}, needs digital")
        if self.exchanges == 0:
            problems.append("no state packets received")
        elif self.frames_advanced <= 0:
            problems.append("frame counter never advanced: emulation is not running")
        return problems

    def game_problems(self) -> list[str]:
        problems: list[str] = []
        if self.samples and not self.background:
            problems.append("no RAM word changed in the idle phases: is the game running?")
        for side in protocol.SIDES:
            if self.samples and not self.driven_by(side):
                problems.append(f"no RAM word moved only with the {side} disc: its cursor did not move")
            if not any(e.side == side for e in self.events):
                problems.append(f"no input events came back for side {side}")
        return problems

    def verdict(self) -> tuple[bool, list[str]]:
        problems = self.bridge_problems() + self.game_problems()
        return (not problems, problems)


def run_session(
    server: BridgeServer,
    plan: SessionPlan | None = None,
    *,
    step_timeout: float = 30.0,
    snapshots: bool = True,
) -> HandshakeReport:
    """Run setup, then the disc phases, sampling RAM every game tick."""
    plan = plan or SessionPlan()
    report = HandshakeReport()
    try:
        report.hello = server.wait_for_hello(timeout=step_timeout)
    except Exception as exc:
        report.error = f"{type(exc).__name__}: {exc}"
        return report

    presses = plan.setup_presses()
    current: Phase | None = None
    previous: dict[int, int] | None = None
    last_sample = -SAMPLE_EVERY
    last_frame: int | None = None

    while True:
        try:
            state = server.recv_state(timeout=step_timeout)
        except Exception as exc:
            report.error = f"{type(exc).__name__}: {exc} (after {report.exchanges} exchanges)"
            break
        report.exchanges += 1
        report.events.extend(state.events)
        if last_frame is None:
            report.first_frame = state.frame
        else:
            report.max_frame_gap = max(report.max_frame_gap, state.frame - last_frame)
        last_frame = report.last_frame = state.frame

        if state.frame >= plan.ends_at:
            break

        try:
            # Frame-based, not exchange-based: in realtime an exchange can span
            # several frames, so fire whatever is due.
            packet = protocol.noop()
            if presses and state.frame >= presses[0][0]:
                packet = protocol.action(l_press=presses.pop(0)[1])

            phase = plan.phase_at(state.frame)
            if phase != current:
                if current is not None and current.side and snapshots:
                    server.send(protocol.snap())
                    report.snapshots += 1
                # Release both discs, then hold the one this phase is about.
                discs = {"l_disc": protocol.NO_DISC, "r_disc": protocol.NO_DISC}
                if phase is not None and phase.side:
                    discs[f"{phase.side.lower()}_disc"] = phase.disc
                packet = {**packet, **discs}
                current = phase
                previous = None  # never count a change across a phase boundary

            if phase is not None and state.frame - last_sample >= SAMPLE_EVERY:
                last_sample = state.frame
                words: dict[int, int] = {}
                for lo, hi in RAM_RANGES:
                    server.send(protocol.read_range(lo, hi))
                    words |= server.recv_peek(timeout=step_timeout).as_dict()
                report.samples += 1
                _tally(report.phases.setdefault(phase.name, {}), previous, words)
                previous = words

            server.send(packet)
        except Exception as exc:
            report.error = f"{type(exc).__name__}: {exc} (at frame {state.frame})"
            break

    try:
        server.send(protocol.quit_())
    except Exception:
        pass
    report.lua_logs = [f"[{log.level}] {log.msg}" for log in server.drain_logs()]
    return report


def _tally(stats: dict[int, WordStats], previous: dict[int, int] | None, words: dict[int, int]) -> None:
    for addr, value in words.items():
        s = stats.get(addr)
        if s is None:
            stats[addr] = WordStats(first=value, last=value)
            continue
        if previous is not None and previous.get(addr) != value:
            s.changes += 1
        s.last = value


def write_artifacts(report: HandshakeReport, run_dir: Path) -> None:
    """inputs.jsonl (the replay log) and report.json."""
    run_dir.mkdir(parents=True, exist_ok=True)
    with (run_dir / "inputs.jsonl").open("w") as f:
        for e in report.events:
            f.write(json.dumps(e.to_dict()) + "\n")
    passed, problems = report.verdict()
    summary = {
        "passed": passed,
        "problems": problems,
        "exchanges": report.exchanges,
        "frames": [report.first_frame, report.last_frame],
        "max_frame_gap": report.max_frame_gap,
        "samples": report.samples,
        "background_words": len(report.background),
        "driven_by": {side: [f"{a:04x}" for a in report.driven_by(side)] for side in protocol.SIDES},
        "input_events": len(report.events),
    }
    (run_dir / "report.json").write_text(json.dumps(summary, indent=2) + "\n")


def format_report(report: HandshakeReport) -> str:
    lines: list[str] = []
    h = report.hello
    if h is not None:
        lines.append(f"MAME         {h.mame_version}   game={h.game}")
        lines.append(f"protocol     v{h.protocol} (Python v{protocol.PROTOCOL_VERSION})")
        lines.append(f"mechanism    {h.mechanism}   press_frames={h.press_frames}")
        lines.append("disc mode    " + ", ".join(f"{s}={h.disc_mode.get(s, '?')}" for s in protocol.SIDES))
        lines.append("inputs       " + ", ".join(f"{s}={len(h.inputs.get(s, []))} bound" for s in protocol.SIDES))
        lines.append("")
    lines.append(
        f"exchanges    {report.exchanges}   frames {report.first_frame} -> {report.last_frame} "
        f"({report.frames_advanced} advanced, largest gap {report.max_frame_gap})"
    )
    lines.append(f"RAM samples  {report.samples}   input events {len(report.events)}   snapshots {report.snapshots}")
    lines.append("")
    lines.append(f"background   {len(report.background)} words change with no input (timer, weather, fish...)")
    for side in protocol.SIDES:
        addrs = report.driven_by(side)
        lines.append(f"{side} disc only {len(addrs)} words")
        for addr in addrs[:12]:
            lines.append("    " + _describe(report, addr, side))
        if len(addrs) > 12:
            lines.append(f"    ... and {len(addrs) - 12} more")
    lines.append("")
    if report.lua_logs:
        lines.append("Lua reported:")
        lines.extend(f"  {entry}" for entry in report.lua_logs)
        lines.append("")
    passed, problems = report.verdict()
    lines.append("PASS: bridge round-trips and each controller moves its own cursor" if passed else "FAIL")
    lines.extend(f"  - {p}" for p in problems)
    return "\n".join(lines)


def _describe(report: HandshakeReport, addr: int, side: str) -> str:
    """One word's values through each phase that held this side's disc."""
    parts = []
    for phase in PHASES:
        if phase.side == side:
            s = report.phases.get(phase.name, {}).get(addr)
            if s:
                parts.append(f"{phase.name}: {s.first:04x}->{s.last:04x} ({s.changes} changes)")
    return f"${addr:04x}  " + "; ".join(parts)
