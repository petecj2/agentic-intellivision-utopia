"""Step 8a: an agent in another process (any language) as an ordinary Agent.

The host listens and the agent connects in, the same way round as the MAME bridge
(and agentic-pac-man's external agents), so "spawn this command" and "connect to
something already running" are one mechanism. The protocol is in ``wire.py``.

Everything that can go wrong with a remote peer becomes something the match
already handles:
  * a malformed reply or unknown command: logged as a violation; the seat waits
    DEFAULT_WAIT frames and is asked again
  * no answer within ``decide_timeout`` (lockstep only): logged; treated the same
  * the agent hanging up: logged; the seat does nothing for the rest of the game

In lockstep the host waits for each answer, so emulation is frozen while the agent
thinks. In realtime it doesn't wait: the question stays open, the game runs on, and
the seat simply does nothing until the answer arrives.
"""

from __future__ import annotations

import json
import os
import select
import shlex
import socket
import subprocess
import time
from pathlib import Path

from . import wire
from .base import Agent, Observation

_CHUNK = 65536


class ExternalAgentError(Exception):
    pass


class ExternalAgent(Agent):
    def __init__(self, conn: socket.socket, name: str, decide_timeout: float = 30.0) -> None:
        self.conn = conn
        self.name = name
        self.decide_timeout = decide_timeout
        self.blocking = True
        self.closed = False
        self._buf = bytearray()
        self._next_id = 1
        self._pending: int | None = None
        self._wait_until = -1
        #: Protocol problems, for the match record.
        self.violations: list[str] = []

    # -- match hooks ---------------------------------------------------------

    def set_mechanism(self, mechanism: str) -> None:
        self.blocking = mechanism != "realtime"

    def reset(self, side, rounds, seconds, seed=0):
        super().reset(side, rounds, seconds, seed)
        self._send({"type": "start", "side": side, "rounds": rounds, "seconds": seconds, "seed": seed})

    def act(self, obs: Observation):
        if self.closed or obs.frame < self._wait_until:
            return None
        if self._pending is None:
            self._pending = self._next_id
            self._next_id += 1
            self._send(wire.observation(obs, self._pending))
        reply = self._reply(self._pending, block=self.blocking)
        if reply is None:
            if self.blocking and not self.closed:  # timed out
                self._violation(f"no answer within {self.decide_timeout:g}s")
                self._pending, self._wait_until = None, obs.frame + wire.DEFAULT_WAIT
            return None
        self._pending = None
        try:
            cmd, wait = wire.command_from_wire(self.side, reply, obs.frame)
        except wire.WireError as exc:
            self._violation(str(exc))
            self._wait_until = obs.frame + wire.DEFAULT_WAIT
            return None
        if cmd is None:
            self._wait_until = obs.frame + wait
        return cmd

    def on_result(self, command) -> None:
        self._send({"type": "result", "what": command.describe(), "status": command.status,
                    "reason": command.reason, "detail": _jsonable(command.detail)})

    def finish(self, final: dict) -> None:
        self._send({"type": "bye", "final": final})
        try:
            self.conn.close()
        except OSError:
            pass
        self.closed = True

    # -- socket ----------------------------------------------------------------

    def _send(self, packet: dict) -> None:
        if self.closed:
            return
        try:
            self.conn.sendall((json.dumps(packet, separators=(",", ":")) + "\n").encode())
        except OSError as exc:
            self._lost(f"send failed: {exc}")

    def _reply(self, request_id: int, block: bool) -> dict | None:
        """The ``command`` answering ``request_id``, or None (not yet, or timed out)."""
        deadline = time.monotonic() + (self.decide_timeout if block else 0)
        while not self.closed:
            nl = self._buf.find(b"\n")
            while nl >= 0:
                line = self._buf[:nl]
                del self._buf[: nl + 1]
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    self._violation(f"not JSON: {bytes(line[:80])!r}")
                    msg = None
                if isinstance(msg, dict) and msg.get("type") == "command":
                    if msg.get("id") == request_id:
                        return msg
                    # an answer to a question we gave up on: ignore it
                elif msg is not None and isinstance(msg, dict) and msg.get("type") != "log":
                    self._violation(f"unexpected packet {msg.get('type')!r}")
                nl = self._buf.find(b"\n")
            left = deadline - time.monotonic()
            if left <= 0 and not block:
                left = 0
            elif left <= 0:
                return None
            ready, _, _ = select.select([self.conn], [], [], max(0.0, left))
            if not ready:
                if not block:
                    return None
                continue
            try:
                chunk = self.conn.recv(_CHUNK)
            except OSError as exc:
                self._lost(f"receive failed: {exc}")
                return None
            if not chunk:
                self._lost("the agent hung up")
                return None
            self._buf.extend(chunk)
        return None

    def _violation(self, what: str) -> None:
        self.violations.append(what)

    def _lost(self, what: str) -> None:
        self._violation(what)
        self.closed = True


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except TypeError:
        return str(value)


class ExternalAgentHost:
    """Listens for one external agent, optionally spawns it, and does the handshake."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0, decide_timeout: float = 30.0) -> None:
        self.host, self.port, self.decide_timeout = host, port, decide_timeout
        self._listener: socket.socket | None = None
        self._proc: subprocess.Popen | None = None
        self._log = None

    def listen(self) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.host, self.port))
        s.listen(1)
        self._listener = s
        self.port = s.getsockname()[1]
        return self.port

    def spawn(self, command: str, side: str, log_path: Path) -> None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = log_path.open("wb")
        env = os.environ | {"UTOPIA_AGENT_HOST": self.host, "UTOPIA_AGENT_PORT": str(self.port),
                            "UTOPIA_AGENT_SIDE": side}
        self._proc = subprocess.Popen(shlex.split(command), stdout=self._log, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, env=env)

    def accept(self, timeout: float = 30.0) -> ExternalAgent:
        assert self._listener is not None, "listen() first"
        self._listener.settimeout(timeout)
        try:
            conn, _ = self._listener.accept()
        except socket.timeout as exc:
            raise ExternalAgentError(f"no agent connected within {timeout:g}s"
                                     + (f" (process exited {self._proc.poll()})" if self._proc and self._proc.poll() is not None else "")) from exc
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        conn.settimeout(timeout)
        buf = b""
        while b"\n" not in buf:
            chunk = conn.recv(_CHUNK)
            if not chunk:
                raise ExternalAgentError("the agent hung up before saying hello")
            buf += chunk
        line, rest = buf.split(b"\n", 1)
        hello = json.loads(line)
        if hello.get("type") != "hello" or hello.get("protocol") != wire.PROTOCOL:
            raise ExternalAgentError(f"expected hello for protocol {wire.PROTOCOL}, got {hello!r}")
        conn.settimeout(None)
        agent = ExternalAgent(conn, f"cmd:{hello.get('name', 'external')}", self.decide_timeout)
        agent._buf.extend(rest)
        return agent

    def close(self) -> None:
        if self._listener is not None:
            self._listener.close()
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.wait(5)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
        if self._log is not None:
            self._log.close()


def make_agent(spec: str, side: str, run_dir: Path):
    """An agent from a spec: a built-in name, or ``cmd:<command line>`` for an external
    agent the host spawns. Returns (agent, close)."""
    from .baselines import REGISTRY

    if spec.startswith("cmd:"):
        host = ExternalAgentHost()
        host.listen()
        host.spawn(spec[4:], side, run_dir / f"agent-{side}.log")
        return host.accept(), host.close
    from .ollama import make_local, parse_spec

    local = parse_spec(spec)
    if local and local[0] in REGISTRY:
        return make_local(spec), (lambda: None)
    if spec not in REGISTRY:
        raise ExternalAgentError(f"unknown agent {spec!r}; see `utopia-agent agents`, or use cmd:<command>")
    return REGISTRY[spec](), (lambda: None)
