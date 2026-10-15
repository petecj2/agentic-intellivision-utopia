"""Resolved paths and run configuration. Stdlib only, like agentic-pac-man."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROM_DIR = PROJECT_ROOT / "roms"
BRIDGE_LUA = PROJECT_ROOT / "mame" / "bridge.lua"
RUNS_DIR = PROJECT_ROOT / "runs"

#: The cartridge and the BIOS set, as verified in step 0 (PLAN.md section 7.1).
CART_NAME = "Utopia_1981_Mattel.bin"
BIOS_NAME = "intv.zip"
CART_CRC32 = 0xF9E0789E

MAME_CANDIDATES = ("/opt/homebrew/bin/mame", "/usr/local/bin/mame", "/opt/local/bin/mame")

#: Ways bridge.lua can wait for a decision; see agentic-pac-man's BridgeConfig.
#: "realtime" is the default because head to head is a real-time contest (PLAN
#: section 5): a slow agent must pay for being slow.
MECHANISMS = ("block", "pause", "realtime")


#: Secrets (API keys) live in a local .env, gitignored. Loaded once at import; an
#: existing environment variable always wins, and values are never logged.
_ENV_FILE = PROJECT_ROOT / ".env"


def load_env_file(path: Path = _ENV_FILE) -> list[str]:
    """Load KEY=VALUE lines from ``.env``. Returns the names set, never the values."""
    if not path.is_file():
        return []
    loaded = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


load_env_file()


def find_mame() -> Path | None:
    override = os.environ.get("MAME_BIN")
    if override:
        candidate = Path(override).expanduser()
        return candidate if candidate.is_file() else None
    on_path = shutil.which("mame")
    if on_path:
        return Path(on_path)
    for candidate in MAME_CANDIDATES:
        if Path(candidate).is_file():
            return Path(candidate)
    return None


@dataclass(slots=True)
class BridgeConfig:
    """Everything the MAME subprocess and the socket server need to agree on."""

    host: str = "127.0.0.1"
    #: 8901, not Pac-Man's 8900, so the two projects can run side by side.
    port: int = 8901
    frame_skip: int = 1
    mechanism: str = "realtime"
    #: Frames bridge.lua holds a pulsed key. Must span one 20 Hz game tick.
    press_frames: int = 6

    connect_timeout: float = 30.0
    step_timeout: float = 30.0

    mame_bin: Path | None = None
    rom_dir: Path = ROM_DIR
    #: True opens a MAME window (watch live); False runs with -video none.
    window: bool = True
    sound: bool = False
    #: Multiple of real time; 0 or less is unthrottled. Keep 1.0 with "realtime".
    speed: float = 1.0
    #: Replay this inputs.jsonl instead of taking inputs from Python (step 7).
    replay: Path | None = None
    #: Write MAME's uncompressed video here (-aviwrite; relative to the snap directory).
    avi: str | None = None
    #: Record video in segments of this many frames (bridge.lua; 0 = off).
    segment_frames: int = 0

    def __post_init__(self) -> None:
        if self.mame_bin is None:
            self.mame_bin = find_mame()
        if self.mechanism not in MECHANISMS:
            raise ValueError(f"mechanism must be one of {', '.join(MECHANISMS)}, got {self.mechanism!r}")
        if self.frame_skip < 1:
            raise ValueError(f"frame_skip must be >= 1, got {self.frame_skip}")

    @property
    def cart_path(self) -> Path:
        return self.rom_dir / CART_NAME

    @property
    def bios_path(self) -> Path:
        return self.rom_dir / BIOS_NAME
