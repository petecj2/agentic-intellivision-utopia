"""Step 7: turn any recorded match into an MP4, optionally sped up.

The match is replayed from its input log in lockstep (frame-exact even for realtime
matches, PLAN.md section 7.8) while bridge.lua records the video in segments. Each
finished segment is converted to H.264 in the background and deleted, so MAME's
uncompressed video (~575 MB a game-minute) never piles up: a 32-minute game used to
need ~18 GB of scratch disk. If conversion falls behind, the replay simply waits
(it is lockstep, so that costs nothing but time). The chunks are then joined without
re-encoding, with a subtitle track of what each agent was doing.

A pipe can't be used instead: MAME's AVI writer patches the header at the end, and
ffmpeg can't read the placeholder header from a stream (tested).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .config import BridgeConfig
from .game.memory_map import watch_addresses
from .game.state import RAM_RANGES
from .mame.session import mame_session
from .replay import ReplayResult, run_replay

#: The Intellivision's frame rate (step 0: ffprobe reported 59.92).
FPS = 59.92
#: Output size: 4:3, an integer-ish upscale of the playfield.
SIZE = (960, 720)
#: How long each subtitle line stays up, in seconds of game time.
CAPTION_SECONDS = 2.5
#: Frames per recorded segment (~250 MB of AVI each).
SEGMENT_FRAMES = 1800
#: Parallel ffmpeg conversions, and how many unconverted segments may wait before
#: the replay is held.
WORKERS = 3
MAX_PENDING = 4


class RenderError(Exception):
    pass


@dataclass
class RenderResult:
    path: Path
    replay: ReplayResult
    seconds: float      # length of the video
    segments: int
    peak_pending: int   # most unconverted segments on disk at once


def _timestamp(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def captions(result: dict, speedup: float) -> str:
    """SRT text: each finished command, at game time / speedup."""
    items = []
    for c in result.get("command_log", []):
        if c.get("frame") is None:
            continue
        mark = "" if c["status"] == "succeeded" else f"  ✗ {c['reason']}"
        items.append((c["frame"], f"{c['side']} ({result['agents'][c['side']]}): {c['what']}{mark}"))
    items.sort()
    lines, n = [], 0
    for frame, text in items:
        start = frame / FPS / speedup
        n += 1
        lines += [str(n), f"{_timestamp(start)} --> {_timestamp(start + CAPTION_SECONDS / speedup)}", text, ""]
    return "\n".join(lines)


def _convert(segment: Path, chunk: Path, index: int, speedup: float) -> Path:
    # Segment n > 0 opens with a repeat of segment n-1's last frame (measured), so drop it.
    trim = "trim=start_frame=1," if index > 0 else ""
    vf = f"{trim}setpts=(PTS-STARTPTS)/{speedup:g},scale={SIZE[0]}:{SIZE[1]}:flags=neighbor"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(segment), "-vf", vf, "-r", "60", "-an",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(chunk)],
                   check=True)
    segment.unlink()
    return chunk


def render(run_dir: Path, out: Path, *, speedup: float = 1.0, subtitles: bool = True) -> RenderResult:
    if shutil.which("ffmpeg") is None:
        raise RenderError("ffmpeg not found; `brew install ffmpeg`")
    if speedup <= 0:
        raise RenderError("speedup must be positive")
    run_dir = Path(run_dir).resolve()
    work = run_dir / "render"
    if work.exists():
        shutil.rmtree(work)
    snap = work / "snap"
    chunks_dir = work / "chunks"
    chunks_dir.mkdir(parents=True)

    pool = ThreadPoolExecutor(max_workers=WORKERS)
    futures: dict[int, Future] = {}
    lock = threading.Lock()
    peak = 0

    def submit_finished(final: bool) -> None:
        """Queue every segment MAME has closed: all but the newest, or all at the end."""
        nonlocal peak
        segs = sorted(snap.rglob("segment*.avi"))
        done = segs if final else segs[:-1]
        with lock:
            for seg in done:
                i = int(seg.stem.removeprefix("segment"))
                if i not in futures:
                    futures[i] = pool.submit(_convert, seg, chunks_dir / f"chunk{i:04d}.mp4", i, speedup)
            pending = sum(1 for f in futures.values() if not f.done()) + (0 if final else 1)
            peak = max(peak, pending)

    def backpressure(frame: int) -> None:
        if frame % 60:
            return
        submit_finished(final=False)
        while sum(1 for f in futures.values() if not f.done()) >= MAX_PENDING:
            time.sleep(0.2)

    cfg = BridgeConfig(port=0, mechanism="block", speed=0, window=False,
                       replay=run_dir / "inputs.jsonl", segment_frames=SEGMENT_FRAMES)
    try:
        with mame_session(cfg, work, watch_addresses(), RAM_RANGES) as server:
            rep = run_replay(server, run_dir, before_step=backpressure)
        submit_finished(final=True)  # MAME has exited: the last segment is closed
        chunks = [futures[i].result() for i in sorted(futures)]
    finally:
        pool.shutdown(wait=True)
    if not chunks:
        raise RenderError(f"MAME wrote no video under {snap}")

    listing = chunks_dir / "chunks.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in chunks))
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing)]
    if subtitles:
        srt = work / "captions.srt"
        srt.write_text(captions(json.loads((run_dir / "result.json").read_text()), speedup), encoding="utf-8")
        cmd += ["-i", str(srt), "-map", "0:v", "-map", "1:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    cmd += ["-c:v", "copy"]
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(cmd + [str(out)], check=True)
    shutil.rmtree(chunks_dir)

    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True)
    return RenderResult(out, rep, float(probe.stdout.strip() or 0), len(chunks), peak)
