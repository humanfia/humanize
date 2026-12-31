"""`hmz runtime`: deprecated compatibility alias forwarding to `hmz machine`."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from hmz.cli.commands import machine as _machine
from hmz.cli.tree import Command, Example

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.cli.tree import Call

__all__ = ["COMMANDS", "UNANSWERED"]

UNANSWERED = _machine.UNANSWERED

_DEPRECATION = "hmz runtime is deprecated; use `hmz machine` instead.\n"


def _deprecated(fn: Callable[[Call], Any]) -> Callable[[Call], Any]:
    def _wrapped(call: Call) -> Any:
        sys.stderr.write(_DEPRECATION)
        return fn(call)

    return _wrapped


def _alias(sub: Command) -> Command:
    return Command(
        sub.name,
        sub.summary,
        says=sub.says,
        args=sub.args,
        examples=tuple(
            Example(
                ex.line.replace("hmz machine ", "hmz runtime ", 1),
                ex.says,
            )
            for ex in sub.examples
        ),
        prints=sub.prints,
        output=sub.output,
        exits=sub.exits,
        methods=sub.methods,
        see=tuple(s.replace("machine ", "runtime ", 1) for s in sub.see),
        run=_deprecated(sub.run) if sub.run is not None else None,
        passes=sub.passes,
        commands=tuple(_alias(child) for child in sub.commands),
        local=sub.local,
        several=sub.several,
    )


_MACHINE_ROOT = _machine.COMMANDS[0]

COMMANDS = (
    Command(
        "runtime",
        "deprecated compatibility alias for `hmz machine`",
        says="Deprecated compatibility alias for `hmz machine`. "
        "Forwards every subcommand to `hmz machine` with a stderr warning.",
        commands=tuple(_alias(sub) for sub in _MACHINE_ROOT.commands),
    ),
)
