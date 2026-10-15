#!/usr/bin/env python3
"""Run any built-in agent out of process, over the wire protocol.

    uv run utopia-agent play --left "cmd:uv run python examples/builtin_agent.py code-planner" --right greedy

It rebuilds each Observation from the host's ``observe`` packet and asks the built-in
agent, exactly as the host would in process. That makes it the protocol's check: in
lockstep, a built-in agent run this way must play exactly the same game as in
process. (The fisher can't run this way: its ChaseFish stop condition is Python code;
an external fisher would send ``chase_fish`` with ``until_gold`` instead.)
"""

import json
import os
import socket
import sys

from agentic_utopia.agents.baselines import REGISTRY
from agentic_utopia.agents.wire import PROTOCOL, command_to_wire, to_observation

name = sys.argv[1] if len(sys.argv) > 1 else "greedy"
agent = REGISTRY[name]()

sock = socket.create_connection((os.environ.get("UTOPIA_AGENT_HOST", "127.0.0.1"),
                                 int(os.environ["UTOPIA_AGENT_PORT"])))
stream = sock.makefile("rw", encoding="utf-8")


def send(packet):
    stream.write(json.dumps(packet) + "\n")
    stream.flush()


send({"type": "hello", "protocol": PROTOCOL, "name": f"builtin-{name}"})
for line in stream:
    msg = json.loads(line)
    if msg["type"] == "start":
        agent.reset(msg["side"], msg["rounds"], msg["seconds"], msg["seed"])
    elif msg["type"] == "observe":
        cmd = agent.act(to_observation(msg))
        # None: the host would ask again next frame in process, so wait just one frame.
        send({"type": "command", "id": msg["id"], **command_to_wire(cmd, wait_frames=1)})
    elif msg["type"] == "bye":
        break
