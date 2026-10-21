"""Command line entry point. argparse, stdlib only, as in agentic-pac-man.

    utopia-agent doctor           # is MAME here, are the cartridge and BIOS here
    utopia-agent mock-handshake   # step 1 with no emulator: the Python half
    utopia-agent handshake        # step 1 for real: both controllers, live or headless
    utopia-agent phases           # step 2: a whole unattended game, stage by stage
    utopia-agent actions          # step 4: every verified macro, both players at once
    utopia-agent play             # one match: live window, --lockstep --speed N, --headless, --record
    utopia-agent replay RUN       # play a past match back in a window, at any --speed
    utopia-agent render RUN       # a past match to MP4, --speedup N, with agents' commands as subtitles
    utopia-agent series           # A vs B over several seeds, both seats each, with a report
    utopia-agent agents           # the agents that exist
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .config import BRIDGE_LUA, MECHANISMS, RUNS_DIR, BridgeConfig, find_mame
from .mame import mock
from .mame.bridge import BridgeServer
from . import phases
from .game.machine import Phase
from .game.memory_map import watch_addresses
from .game.state import RAM_RANGES
from .game.setup import SetupDriver
from .mame.handshake import SessionPlan, format_report, run_session, write_artifacts
from .mame.session import SessionError, mame_session
from .mame.launcher import (
    MameNotFound,
    MameProcess,
    RomNotFound,
    build_argv,
    cart_crc_ok,
    check_prerequisites,
)


def new_run_dir(tag: str) -> Path:
    """A fresh folder. Two runs started in the same second (two series launched together)
    used to share one, and wrote their games into each other's folders."""
    stamp, n = time.strftime('%Y%m%d-%H%M%S'), 1
    while True:
        path = RUNS_DIR / f"{stamp}-{tag}{'' if n == 1 else f'-{n}'}"
        try:
            path.mkdir(parents=True)
            return path
        except FileExistsError:
            n += 1


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = BridgeConfig()
    ok = True
    print("agentic-utopia doctor\n")
    mame = find_mame()
    print(f"  MAME          {mame or 'NOT FOUND'}")
    ok &= mame is not None
    for label, path in (("cartridge", cfg.cart_path), ("BIOS", cfg.bios_path)):
        present = path.is_file()
        print(f"  {label:<13} {path}{'' if present else '  MISSING'}")
        ok &= present
    if cfg.cart_path.is_file():
        good = cart_crc_ok(cfg)
        print(f"  cart CRC      {'ok' if good else 'WRONG (expected f9e0789e)'}")
        ok &= good
    print(f"  bridge.lua    {BRIDGE_LUA}{'' if BRIDGE_LUA.is_file() else '  MISSING'}")
    ok &= BRIDGE_LUA.is_file()
    print(f"  python        {sys.version.split()[0]}")
    if mame and cfg.bios_path.is_file():
        print(f"\n  Verify the BIOS MAME's way:  {mame} -rompath {cfg.rom_dir} -verifyroms intv")
    print("\nready" if ok else "\nnot ready: see above")
    return 0 if ok else 1


def _plan(args: argparse.Namespace) -> SessionPlan:
    return SessionPlan(rounds=args.rounds, seconds=args.seconds)


def cmd_mock_handshake(args: argparse.Namespace) -> int:
    with BridgeServer("127.0.0.1", 0) as server:
        mock.spawn("127.0.0.1", server.port)
        server.accept(timeout=10.0)
        report = run_session(server, _plan(args), step_timeout=10.0)
    print(format_report(report))
    print("\n(mock run: proves the Python half only - no MAME, no real RAM)")
    return 0 if report.verdict()[0] else 1


def cmd_handshake(args: argparse.Namespace) -> int:
    cfg = BridgeConfig(
        port=args.port,
        mechanism=args.mechanism,
        speed=args.speed,
        sound=args.sound,
        window=not args.headless,
    )
    try:
        check_prerequisites(cfg)
    except (MameNotFound, RomNotFound) as exc:
        print(exc, file=sys.stderr)
        return 1

    run_dir = new_run_dir("handshake")
    print(f"run dir      {run_dir}")
    # Listen before MAME starts: bridge.lua connects out as soon as it boots.
    with BridgeServer(cfg.host, cfg.port) as server:
        cfg.port = server.port
        mame = MameProcess(cfg, run_dir)
        print(f"launching    {' '.join(build_argv(cfg, run_dir))}\n")
        with mame:
            try:
                server.accept(timeout=cfg.connect_timeout)
            except Exception as exc:
                print(f"bridge never connected: {exc}\n", file=sys.stderr)
                print(f"MAME exit code: {mame.poll()}", file=sys.stderr)
                print(f"MAME log tail ({mame.log_path}):\n{mame.tail_log()}", file=sys.stderr)
                return 1
            report = run_session(server, _plan(args), step_timeout=cfg.step_timeout)

    write_artifacts(report, run_dir)
    print(format_report(report))
    print(f"\nreplay log   {run_dir / 'inputs.jsonl'}")
    print(f"snapshots    {run_dir / 'snap'}")
    return 0 if report.verdict()[0] else 1


def cmd_phases(args: argparse.Namespace) -> int:
    cfg = BridgeConfig(port=args.port, mechanism=args.mechanism, speed=args.speed,
                       sound=args.sound, window=not args.headless)
    try:
        driver = SetupDriver(rounds=args.rounds, seconds=args.seconds, title_enter_at=args.seed)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    run_dir = new_run_dir("phases")
    print(f"run dir      {run_dir}")
    print(f"game         {args.rounds} rounds x {args.seconds}s, seed (title Enter frame) {args.seed}\n")

    def show(event, view):
        line = phases.describe(event, view)
        if line:
            print(line, flush=True)

    try:
        with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
            run = phases.run_game(server, driver, step_timeout=cfg.step_timeout, on_event=show,
                                  max_frames=phases.max_frames_for(args.rounds, args.seconds))
    except (MameNotFound, RomNotFound, SessionError) as exc:
        print(exc, file=sys.stderr)
        return 1
    phases.write_artifacts(run, run_dir)

    print()
    print("round lengths  " + ", ".join(f"{n / 60:.2f}s" for n in run.round_lengths()))
    print("pause lengths  " + ", ".join(f"{n / 60:.2f}s" for n in run.pause_lengths()))
    print(f"largest gap    {run.max_frame_gap} frames between state packets")
    for rnd, players in run.scored:
        print(f"after round {rnd}  " + "   ".join(
            f"{side}: gold {g} census {c} round {ls} total {t}" for side, (g, c, ls, t) in players.items()))
    problems = run.problems()
    print("\nPASS: every stage seen, in order, with the setup the game was given" if not problems else "\nFAIL")
    for p in problems:
        print(f"  - {p}")
    print(f"\nevents       {run_dir / 'events.jsonl'}\nreplay log   {run_dir / 'inputs.jsonl'}")
    return 0 if not problems else 1


def cmd_actions(args: argparse.Namespace) -> int:
    from .drill import run_drill

    cfg = (BridgeConfig(port=0, sound=args.sound) if not args.headless
           else BridgeConfig(port=0, mechanism="block", speed=0, window=False))
    run_dir = new_run_dir("actions")
    print(f"run dir      {run_dir}\n")
    expected = {}

    def show(cmd):
        want = expected[id(cmd)]
        mark = "ok " if cmd.status == want else "BAD"
        took = f"{cmd.frames / 60:5.2f}s" if cmd.frames is not None else "     "
        why = f"  ({cmd.reason})" if cmd.reason else ""
        print(f"  {mark} {cmd.side} {took}  {cmd.status:<9} {cmd.describe()}{why}  {cmd.detail or ''}", flush=True)

    try:
        with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
            import agentic_utopia.drill as d
            original = d.drill

            def recorded():
                plan = original()
                expected.update({id(c): want for c, want in plan})
                return plan

            d.drill = recorded
            plan, error = run_drill(server, seed=args.seed, on_done=show)
            d.drill = original
    except (MameNotFound, RomNotFound, SessionError) as exc:
        print(exc, file=sys.stderr)
        return 1
    bad = [c for c, want in plan if c.status != want]
    print()
    if error:
        print(f"FAIL: {error}")
    elif bad:
        print(f"FAIL: {len(bad)} of {len(plan)} commands did not end as expected")
    else:
        print(f"PASS: all {len(plan)} commands ended as expected")
    return 0 if not (bad or error) else 1


def cmd_agents(args: argparse.Namespace) -> int:
    from .agents.baselines import REGISTRY

    for name, cls in REGISTRY.items():
        doc = (cls.__doc__ or "").strip().splitlines()
        print(f"  {name:<18} {doc[0] if doc else ''}")
    return 0


def _check_agents(*specs: str) -> bool:
    from .agents.baselines import REGISTRY

    from .agents.specs import build, is_extended

    for spec in specs:
        if is_extended(spec):
            try:
                build(spec)
            except ValueError as exc:
                print(exc, file=sys.stderr)
                return False
            continue
        if spec not in REGISTRY and not spec.startswith("cmd:"):
            print(f"unknown agent {spec!r}; see `utopia-agent agents`, or use cmd:<command>", file=sys.stderr)
            return False
    return True


def _label(spec: str) -> str:
    import re

    return "external" if spec.startswith("cmd:") else re.sub(r"[^A-Za-z0-9_.-]+", "-", spec)


def cmd_play(args: argparse.Namespace) -> int:
    from .agents.external import ExternalAgentError, make_agent
    from .play import run_match, write_artifacts

    if not _check_agents(args.left, args.right):
        return 2
    if args.headless:
        cfg = BridgeConfig(port=0, mechanism="block", speed=0, window=False)
        mode = "headless, lockstep, unthrottled"
    elif args.lockstep:
        cfg = BridgeConfig(port=0, mechanism="block", speed=args.speed, sound=args.sound)
        mode = f"window, lockstep, {'unthrottled' if args.speed <= 0 else f'{args.speed:g}x'}"
    else:
        cfg = BridgeConfig(port=0, mechanism="realtime", speed=args.speed, sound=args.sound)
        mode = f"window, realtime, {args.speed:g}x"
        if args.speed != 1:
            print(f"NOTE: realtime at {args.speed:g}x makes every agent's thinking time cost {args.speed:g}x as many\n"
                  "      game frames. Fine for code agents; unfair to slow ones. Use --lockstep to watch fast fairly,\n"
                  "      or play at 1x and `render --speedup` afterwards.\n")
    run_dir = new_run_dir(f"play-{_label(args.left)}-vs-{_label(args.right)}")
    print(f"run dir      {run_dir}")
    print(f"match        {args.left} (left) vs {args.right} (right), {args.rounds} x {args.seconds}s, seed {args.seed}")
    print(f"mode         {mode}\n")

    def show(r):
        print(f"  round {r['round']:2d}   L {r['L']['score']:3d} (total {r['L']['total']:4d}, gold {r['L']['gold']:3d}, census {r['L']['census']:4d})"
              f"   R {r['R']['score']:3d} (total {r['R']['total']:4d}, gold {r['R']['gold']:3d}, census {r['R']['census']:4d})", flush=True)

    closers = []
    try:
        left, close = make_agent(args.left, "L", run_dir); closers.append(close)
        right, close = make_agent(args.right, "R", run_dir); closers.append(close)
        with mame_session(cfg, run_dir, watch_addresses(), RAM_RANGES) as server:
            result = run_match(server, left, right, rounds=args.rounds, seconds=args.seconds,
                               seed=args.seed, on_round=show, view=args.view)
    except (MameNotFound, RomNotFound, SessionError, ExternalAgentError) as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        for close in closers:
            close()
    if result.per_round:
        show(result.per_round[-1])
    write_artifacts(result, run_dir)
    print()
    if result.error:
        print(f"ERROR: {result.error}")
        return 1
    w = result.winner
    print(f"final        L {result.final['L']}  R {result.final['R']}  -> "
          + (f"{result.agents[w]} ({w}) wins" if w else "draw"))
    print(f"commands     L {result.commands['L']}  R {result.commands['R']}")
    for side, problems in result.violations.items():
        print(f"protocol     {side}: {len(problems)} problem(s), e.g. {problems[0]}")
    if args.record:
        return _render(run_dir, Path(args.record), args.speedup)
    return 0


def _render(run_dir: Path, out: Path, speedup: float) -> int:
    from .render import RenderError, render

    print(f"\nrendering    {out} (replaying the match from its input log{f', {speedup:g}x' if speedup != 1 else ''})")
    try:
        r = render(run_dir, out, speedup=speedup)
    except (RenderError, SessionError) as exc:
        print(f"render failed: {exc}", file=sys.stderr)
        return 1
    same = "identical to the original" if r.replay.identical else (
        f"DIFFERS from the original ({len(r.replay.mismatches)} of {r.replay.compared} checkpoints)")
    print(f"video        {r.path}  ({r.seconds:.0f}s, {r.path.stat().st_size / 1e6:.1f} MB); replay {same}")
    print(f"             {r.segments} segments, at most {r.peak_pending} unconverted at once (~{r.peak_pending * 250} MB scratch)")
    return 0 if r.replay.identical else 1


def _match_dir(arg: str) -> Path | None:
    p = Path(arg)
    if not p.is_dir():
        p = RUNS_DIR / arg
    return p if (p / "inputs.jsonl").exists() and (p / "result.json").exists() else None


def cmd_replay(args: argparse.Namespace) -> int:
    from .replay import run_replay

    run_dir = _match_dir(args.run)
    if run_dir is None:
        print(f"{args.run}: not a match directory (needs inputs.jsonl and result.json)", file=sys.stderr)
        return 2
    window = not args.headless
    cfg = BridgeConfig(port=0, mechanism="block", speed=args.speed if window else 0, window=window,
                       sound=args.sound, replay=run_dir / "inputs.jsonl")
    print(f"replaying    {run_dir}  ({'window, ' + (f'{args.speed:g}x' if args.speed > 0 else 'unthrottled') if window else 'headless'})")

    def show(event, view):
        line = phases.describe(event, view)
        if line:
            print(line, flush=True)

    try:
        with mame_session(cfg, run_dir / "replay", watch_addresses(), RAM_RANGES) as server:
            rep = run_replay(server, run_dir, on_phase=show)
    except (MameNotFound, RomNotFound, SessionError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"\nfinal        {rep.final}  (original {rep.original_final})")
    print(f"checkpoints  {rep.compared - len(rep.mismatches)}/{rep.compared} match")
    print("IDENTICAL: the replay is the same game" if rep.identical else "DIFFERENT: the replay diverged")
    return 0 if rep.identical else 1


def cmd_render(args: argparse.Namespace) -> int:
    run_dir = _match_dir(args.run)
    if run_dir is None:
        print(f"{args.run}: not a match directory (needs inputs.jsonl and result.json)", file=sys.stderr)
        return 2
    out = Path(args.output) if args.output else run_dir / (f"match-{args.speedup:g}x.mp4" if args.speedup != 1 else "match.mp4")
    return _render(run_dir, out, args.speedup)


SEED_SPACING = 5


def cmd_bestof(args: argparse.Namespace) -> int:
    from .series import run_best_of

    if not _check_agents(args.a, args.b):
        return 2
    series_dir = new_run_dir(f"bestof{args.games}-{_label(args.a)}-vs-{_label(args.b)}")
    print(f"series dir   {series_dir}")
    mode = ("realtime at 1x" if args.realtime else "lockstep, as fast as possible") + \
           (f", all {args.games} games in parallel" if args.parallel else "")
    print(f"best of {args.games}  {args.a} vs {args.b}, {args.rounds} x {args.seconds}s, "
          f"{args.a} left in game 1, islands alternate; headless, {mode}\n")

    def show(g):
        s = g["series"]
        print(f"  game {g['game']}  {g['left']:>18} (L) {g['final']['L']:5d} - {g['final']['R']:<5d} (R) {g['right']:<18}"
              f"  -> {g['winner'] or 'draw'}   series {args.a} {s[args.a]} - {s[args.b]} {args.b}"
              + (f"  ERROR {g['error']}" if g["error"] else ""), flush=True)

    def show_done(g):  # parallel games finish in any order: no running series score yet
        print(f"  game {g['game']} done  {g['left']:>14} (L) {g['final']['L']:5d} - {g['final']['R']:<5d} (R) {g['right']:<14}"
              f"  -> {g['winner'] or 'draw'}" + (f"   LLM ${g['llm_cost']:.4f}" if g.get("llm_cost") else "")
              + (f"  ERROR {g['error']}" if g["error"] else ""), flush=True)

    try:
        if args.parallel:
            from .series import run_best_of_parallel

            summary = run_best_of_parallel(args.a, args.b, games=args.games, rounds=args.rounds, seconds=args.seconds,
                                           first_seed=args.first_seed, seed_spacing=SEED_SPACING,
                                           series_dir=series_dir, realtime=args.realtime, view=args.view,
                                           on_game=show_done)
        elif args.realtime:
            print("--realtime needs --parallel for now (sequential realtime series aren't wired up)", file=sys.stderr)
            return 2
        else:
            summary = run_best_of(args.a, args.b, games=args.games, rounds=args.rounds, seconds=args.seconds,
                                  first_seed=args.first_seed, seed_spacing=SEED_SPACING, series_dir=series_dir,
                                  on_game=show, view=args.view)
    except (MameNotFound, RomNotFound, SessionError) as exc:
        print(exc, file=sys.stderr)
        return 1
    w = summary["wins"]
    print(f"\n{summary['champion'] or 'no champion'} wins the series {max(w.values())}-{min(w.values())}"
          + (f" (decided after game {summary['decided_after_game']})" if summary.get("decided_after_game") else ""))
    if summary.get("llm_cost"):
        print(f"LLM cost     ${summary['llm_cost']:.4f}")
    print(f"data         {series_dir / 'bestof.json'}")
    return 0


def cmd_series(args: argparse.Namespace) -> int:
    from .series import run_series

    if not _check_agents(args.a, args.b):
        return 2
    # Adjacent title frames sometimes give the same game (402 = 403, 407 = 408 in step 7),
    # so seeds are spaced 5 frames apart and never adjacent.
    seeds = [args.first_seed + SEED_SPACING * i for i in range(args.seeds)]
    # A frozen strategy agent (UTOPIA_MEMORY_FROZEN=1) reads its memory and never writes it.
    from .agents.strategy import frozen
    writes = [x for x in (args.a, args.b) if "memory" in x and not (frozen() and "strategy-memory" in x)]
    if args.parallel > 1 and writes:
        print("memory agents share files across games, so their games must run in order: drop --parallel",
              file=sys.stderr)
        return 2
    series_dir = new_run_dir(f"series-{_label(args.a)}-vs-{_label(args.b)}")
    print(f"series dir   {series_dir}")
    print(f"series       {args.a} vs {args.b}: seeds {seeds[0]}..{seeds[-1]}, both seats, "
          f"{args.rounds} x {args.seconds}s, {'realtime' if args.realtime else 'lockstep'}\n")

    def show(g):
        print(f"  seed {g.seed}  {g.left:>18} (L) {g.final['L']:4d} - {g.final['R']:<4d} (R) {g.right:<18}"
              + (f"  ERROR {g.error}" if g.error else ""), flush=True)

    try:
        report = run_series(args.a, args.b, seeds, rounds=args.rounds, seconds=args.seconds,
                            realtime=args.realtime, series_dir=series_dir, on_game=show, view=args.view,
                            workers=args.parallel)
    except (MameNotFound, RomNotFound, SessionError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print()
    print(report.text())
    print(f"\nreport       {series_dir / 'report.txt'}\ndata         {series_dir / 'series.json'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="utopia-agent", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check MAME, cartridge, BIOS").set_defaults(func=cmd_doctor)

    def add_plan_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--rounds", type=int, default=10, help="term of office entered at setup")
        p.add_argument("--seconds", type=int, default=30, help="turn length entered at setup")

    mock_p = sub.add_parser("mock-handshake", help="step 1 against a fake bridge.lua (no MAME)")
    add_plan_args(mock_p)
    mock_p.set_defaults(func=cmd_mock_handshake)

    real_p = sub.add_parser("handshake", help="step 1: both controllers against real MAME")
    add_plan_args(real_p)
    real_p.add_argument("--port", type=int, default=8901, help="0 picks a free port")
    real_p.add_argument("--mechanism", default="realtime", choices=list(MECHANISMS))
    real_p.add_argument("--speed", type=float, default=1.0, help="0 = unthrottled (use with block)")
    real_p.add_argument("--sound", action="store_true")
    real_p.add_argument("--headless", action="store_true", help="no window (-video none)")
    real_p.set_defaults(func=cmd_handshake)

    ph = sub.add_parser("phases", help="step 2: play an unattended game and check every stage")
    ph.add_argument("--rounds", type=int, default=2)
    ph.add_argument("--seconds", type=int, default=30)
    ph.add_argument("--seed", type=int, default=400, help="frame to press Enter on the title")
    ph.add_argument("--port", type=int, default=0, help="0 picks a free port")
    ph.add_argument("--mechanism", default="realtime", choices=list(MECHANISMS))
    ph.add_argument("--speed", type=float, default=1.0, help="0 = unthrottled (use with block)")
    ph.add_argument("--sound", action="store_true")
    ph.add_argument("--headless", action="store_true", help="no window (-video none)")
    ph.set_defaults(func=cmd_phases)

    ac = sub.add_parser("actions", help="step 4: run every verified macro for both players")
    ac.add_argument("--seed", type=int, default=400, help="frame to press Enter on the title")
    ac.add_argument("--headless", action="store_true", help="lockstep, no window, unthrottled")
    ac.add_argument("--sound", action="store_true")
    ac.set_defaults(func=cmd_actions)

    sub.add_parser("agents", help="list the agents").set_defaults(func=cmd_agents)
    pl = sub.add_parser("play", help="step 6: one match between two agents")
    pl.add_argument("--left", default="greedy")
    pl.add_argument("--right", default="idle")
    pl.add_argument("--rounds", type=int, default=10)
    pl.add_argument("--seconds", type=int, default=30)
    pl.add_argument("--seed", type=int, default=400, help="frame to press Enter on the title")
    pl.add_argument("--headless", action="store_true", help="lockstep, no window, unthrottled")
    pl.add_argument("--lockstep", action="store_true",
                    help="window, but the game waits for each decision: any --speed is fair")
    pl.add_argument("--speed", type=float, default=1.0, help="emulation speed (0 = as fast as possible)")
    pl.add_argument("--record", metavar="OUT.mp4", help="render the match to MP4 afterwards")
    pl.add_argument("--speedup", type=float, default=1.0, help="playback speed of --record's video")
    pl.add_argument("--sound", action="store_true")
    pl.add_argument("--view", default="player", choices=["player", "full"],
                    help="what agents see: a player's-eye view (default) or all of RAM")
    pl.set_defaults(func=cmd_play)

    rp = sub.add_parser("replay", help="play a past match back from its input log")
    rp.add_argument("run", help="match directory (or its name under runs/)")
    rp.add_argument("--speed", type=float, default=1.0, help="window speed (0 = as fast as possible)")
    rp.add_argument("--headless", action="store_true", help="just check it replays identically")
    rp.add_argument("--sound", action="store_true")
    rp.set_defaults(func=cmd_replay)

    rn = sub.add_parser("render", help="render a past match to MP4")
    rn.add_argument("run", help="match directory (or its name under runs/)")
    rn.add_argument("-o", "--output", help="output path (default: inside the match directory)")
    rn.add_argument("--speedup", type=float, default=1.0, help="playback speed, e.g. 4 for 4x")
    rn.set_defaults(func=cmd_render)

    se = sub.add_parser("series", help="two agents over several seeds, each seed from both seats")
    se.add_argument("a")
    se.add_argument("b")
    se.add_argument("--seeds", type=int, default=5)
    se.add_argument("--first-seed", type=int, default=400)
    se.add_argument("--rounds", type=int, default=10)
    se.add_argument("--seconds", type=int, default=30)
    se.add_argument("--realtime", action="store_true", help="play at 1x in realtime (default: lockstep)")
    se.add_argument("--view", default="player", choices=["player", "full"], help="what agents see")
    se.add_argument("--parallel", type=int, default=1, metavar="N",
                    help="play up to N games at once (agents without memory between games only)")
    se.set_defaults(func=cmd_series)

    bo = sub.add_parser("bestof", help="a best-of-N series: islands alternate, first to a majority wins")
    bo.add_argument("a", help="takes the left island in game 1")
    bo.add_argument("b")
    bo.add_argument("--games", type=int, default=5)
    bo.add_argument("--rounds", type=int, default=30)
    bo.add_argument("--seconds", type=int, default=60)
    bo.add_argument("--first-seed", type=int, default=600)
    bo.add_argument("--view", default="player", choices=["player", "full"], help="what agents see")
    bo.add_argument("--parallel", action="store_true", help="play every game at once (one process each)")
    bo.add_argument("--realtime", action="store_true", help="1x realtime (with --parallel); default lockstep")
    bo.set_defaults(func=cmd_bestof)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
