"""`hmz daemon secrets`: the named secrets this daemon lets clients in by.

A client reaching a daemon over an untrusted route, TCP or p2p, is let in by a secret the
daemon made under a name and somebody typed into the client. These commands list, make,
replace and remove them, and are refused by a daemon asked over anything but a trusted route.
They are not a command of their own at the top of the line but of `hmz daemon`, which reads
its own line and hands `secrets` to :func:`secrets`.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from hmz.cli import tree
from hmz.cli.tree import Arg, Command, Example, Field, table
from hmz.words import t

if TYPE_CHECKING:
    from hmz.cli.tree import Call

__all__ = ["COMMANDS", "DAEMON", "SECRETS", "secrets"]


def _shown(call: Call, name: str, secret: str) -> None:
    """Says a secret, alone on standard output, the one time it is said."""
    call.answers({"name": name, "secret": secret}, [secret])
    if not call.json:
        print(
            t("Type this secret into the client now; it is not shown again."),
            file=sys.stderr,
        )


def _list(call: Call) -> None:
    held = call.client.secrets.list()
    call.answers(
        {
            "secrets": [
                {"name": one.name, "created": one.created, "used": one.used}
                for one in held
            ]
        },
        table([[one.name, one.created, one.used or "-"] for one in held]),
    )


def _generate(call: Call) -> None:
    _shown(call, call.name, call.client.secrets.generate(call.name))


def _rotate(call: Call) -> None:
    _shown(call, call.name, call.client.secrets.rotate(call.name))


def _revoke(call: Call) -> None:
    call.client.secrets.revoke(call.name)
    call.answers({"name": call.name}, [t("Revoked.")])


_NAME = Arg(
    ("name",),
    "the secret's name: a lower-case letter or digit, then up to 31 lower-case "
    "letters, digits and -",
)

#: What a command that makes a secret answers.
_MADE = (
    Field("name", "string", "the name of the secret"),
    Field("secret", "string", "the secret, shown this once"),
)

#: What a command that makes a secret prints.
_PRINTS_MADE = (
    "The secret alone on standard output, and on standard error that it is not "
    "shown again."
)

SECRETS = Command(
    "secrets",
    "list, generate, rotate and revoke the secrets that admit clients",
    says="A client reaching this daemon over TCP or p2p is let in by a named secret "
    "made here and typed into the client. Managed over a trusted route only.",
    commands=(
        Command(
            "list",
            "list the secrets, without their values",
            examples=(
                Example("hmz daemon secrets list", "list the secrets"),
                Example(
                    "hmz daemon secrets list --json | jq -r '.secrets[].name'",
                    "print the secrets' names",
                ),
            ),
            prints="One line per secret: its name, when it was made, and when it "
            "last admitted a session, `-` for never.",
            output=(
                Field("secrets", "list", "the secrets of the daemon"),
                Field("secrets[].name", "string", "the name of the secret"),
                Field(
                    "secrets[].created",
                    "string",
                    "when it was made or last rotated, ISO 8601",
                ),
                Field(
                    "secrets[].used",
                    "string|null",
                    "when it last admitted a session, ISO 8601, or `null` for a "
                    "secret never used",
                ),
            ),
            methods=("secrets.list",),
            see=("daemon secrets generate",),
            run=_list,
        ),
        Command(
            "generate",
            "make a new secret under a name",
            args=(_NAME,),
            examples=(
                Example(
                    "hmz daemon secrets generate laptop",
                    "make the secret `laptop` and print it once",
                ),
                Example(
                    "ssh gpu-box hmz daemon secrets generate laptop | "
                    "hmz daemons add gpu p2p",
                    "make a secret on `gpu-box` and keep its daemon as `gpu` here",
                ),
            ),
            prints=_PRINTS_MADE,
            output=_MADE,
            methods=("secrets.generate",),
            see=("daemon secrets list", "daemons add"),
            run=_generate,
        ),
        Command(
            "rotate",
            "replace a secret with a new one and close its sessions",
            args=(_NAME,),
            examples=(
                Example(
                    "hmz daemon secrets rotate laptop",
                    "replace the secret `laptop` and print the new one once",
                ),
            ),
            prints=_PRINTS_MADE,
            output=_MADE,
            methods=("secrets.rotate",),
            see=("daemon secrets list",),
            run=_rotate,
        ),
        Command(
            "revoke",
            "remove a secret and close its sessions",
            args=(_NAME,),
            examples=(
                Example(
                    "hmz daemon secrets revoke laptop",
                    "stop letting in clients that use the secret `laptop`",
                ),
            ),
            prints="The line `Revoked.`.",
            output=(Field("name", "string", "the name of the secret revoked"),),
            methods=("secrets.revoke",),
            see=("daemon secrets list",),
            run=_revoke,
        ),
    ),
)

#: None at the top of the line: `secrets` is a command of `hmz daemon`.
COMMANDS: tuple[Command, ...] = ()

#: `hmz daemon` as the tree knows it: the declared commands under the line it reads itself.
DAEMON = Command(
    "daemon",
    "run, reach and install this machine's daemon, and keep its secrets",
    commands=(SECRETS,),
)


def secrets(argv: list[str]) -> int:
    """Runs one `hmz daemon secrets` command.

    Args:
      argv: What followed `secrets`.

    Returns:
      Its exit status.
    """
    return tree.runs(["daemon", "secrets", *argv], top={"daemon": DAEMON})
