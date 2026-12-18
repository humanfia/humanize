"""`hmz driver`: the env drivers and harness drivers there are, and installing and removing them.

Each kind is a group of its own under it, declared beside what it says of its drivers:
`hmz.cli.commands.driver_env` and `hmz.cli.commands.driver_harness`.
"""

from __future__ import annotations

from hmz.cli.tree import Command

from .driver_env import ENV
from .driver_harness import HARNESS

__all__ = ["COMMANDS"]

COMMANDS = (
    Command(
        "driver",
        "list, install and remove env drivers and harness drivers",
        says="An env driver opens the environments of one kind, the `docker` of "
        "`-e ROLE=docker@NAME/PATH`; a harness driver drives one coding agent CLI, the "
        "`claude` of `-a ROLE=claude/MODEL`. `env` and `harness` list, show, install "
        "and remove each kind.",
        commands=(ENV, HARNESS),
    ),
)
