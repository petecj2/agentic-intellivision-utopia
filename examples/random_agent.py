#!/usr/bin/env python3
"""A reference out-of-process agent: the wire protocol and nothing else.

Standard library only, and no imports from this project, to show the protocol
stands on its own (src/agentic_utopia/agents/wire.py documents it). Now and then it
builds something affordable on a random free square of its own island.

    uv run utopia-agent play --left "cmd:python3 examples/random_agent.py" --right greedy

The host starts it with UTOPIA_AGENT_HOST / UTOPIA_AGENT_PORT in the environment.
"""

import json
import os
import random
import socket

COSTS = {"fort": 50, "factory": 40, "crops": 3, "school": 35, "hospital": 75, "housing": 60}

sock = socket.create_connection((os.environ.get("UTOPIA_AGENT_HOST", "127.0.0.1"),
                                 int(os.environ["UTOPIA_AGENT_PORT"])))
stream = sock.makefile("rw", encoding="utf-8")


def send(packet):
    stream.write(json.dumps(packet) + "\n")
    stream.flush()


send({"type": "hello", "protocol": 1, "name": "random-example"})
rng = random.Random()
for line in stream:
    msg = json.loads(line)
    if msg["type"] == "start":
        rng.seed(msg["seed"] * 2 + (msg["side"] == "R"))
    elif msg["type"] == "observe":
        me = msg["me"]
        gold = msg["players"][me]["gold"]
        free = [[r, c] for r, c, contents in msg["islands"][me] if contents == "empty"]
        affordable = [item for item, cost in COSTS.items() if cost <= gold]
        if msg["timer"] > 3 and free and affordable and rng.random() < 0.5:
            send({"type": "command", "id": msg["id"], "cmd": "build",
                  "item": rng.choice(affordable), "square": rng.choice(free)})
        else:
            send({"type": "command", "id": msg["id"], "cmd": "wait", "frames": 60})
    elif msg["type"] == "bye":
        break
