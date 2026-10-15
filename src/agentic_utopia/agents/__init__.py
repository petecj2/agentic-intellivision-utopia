"""Agents: policies that decide what each side does, on top of the motor layer."""

# The registry first: it imports the agents in other modules, which import it back,
# so importing one of those directly would otherwise find it half-built.
from . import baselines  # noqa: F401
