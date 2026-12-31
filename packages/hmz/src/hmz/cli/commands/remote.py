"""`hmz remote`: the daemons of other machines this machine keeps, which `--target` names.

What most of these list and write is the registry of remote daemons, kept on this machine by
whoever reaches other daemons from it -- this command line, the terminal interface, the SDK --
and not by any daemon: they ask none, and `--target` changes nothing for them. `show --connect`
and `ping` reach the daemon they name over its routes, as `--target` does, and `runners` asks the
daemon that `--target` names what it holds.

The secret a TCP or p2p route needs is never taken from the line, which a shell writes down:
`add` asks for it at a terminal, and reads one line of standard input otherwise. Nothing here
ever prints it.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from hmz.cli._internal.words import t
from hmz.cli.tree import Arg, Command, Example, Field, table

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.cli.tree import Call
    from hmz.sdk import Hmz

__all__ = ["COMMANDS"]

#: This machine's daemon, as the registry names it: always there, never written down.
_LOCAL: Mapping[str, Any] = {"name": "local", "routes": ["unix:"]}


def _hmz() -> Hmz:
    from hmz.sdk import Hmz

    return Hmz()


def _said(one: Mapping[str, Any]) -> dict[str, Any]:
    """A daemon as it is told: its name, its routes, and whether a secret is kept, never which."""
    return {
        "name": one["name"],
        "routes": list(one["routes"]),
        "secret": bool(one.get("secret")),
    }


def _row(one: Mapping[str, Any]) -> list[str]:
    return [
        str(one["name"]),
        "secret" if one["secret"] else "-",
        " ".join(one["routes"]),
    ]


def _kept(name: str) -> dict[str, Any]:
    """The daemon kept under a name.

    Raises:
      hmz.sdk.Refused: If none is.
    """
    from hmz.sdk import Refused

    found = _LOCAL if name == _LOCAL["name"] else _hmz().daemons.find(name)
    if found is None:
        raise Refused(t("There is no daemon {name}.", name=name), code=404)
    return _said(found)


def _free(name: str) -> None:
    """Refuses a name a daemon is kept under already, before its secret is asked for."""
    from hmz.sdk import Refused

    if name == _LOCAL["name"] or _hmz().daemons.find(name) is not None:
        raise Refused(t("There is already a daemon {name}.", name=name), code=409)


def _list(call: Call) -> None:
    daemons = [_said(_LOCAL), *(_said(one) for one in _hmz().daemons.all())]
    call.answers({"daemons": daemons}, table([_row(one) for one in daemons]))


def _secret(name: str, routes: list[str]) -> str:
    """The secret a daemon's routes need, as somebody gives it; "" where every one is trusted.

    Asked for without echo at a terminal, and read as the first line of standard input
    otherwise.

    Raises:
      hmz.sdk.Refused: If a route is not one, or an untrusted one is given no secret, or
        what is given is not one.
    """
    from hmz.sdk import Refused, Route

    try:
        untrusted = [one for one in routes if not Route.parse(one).trusted]
    except ValueError as why:
        raise Refused(str(why), code=400) from why
    if not untrusted:
        return ""
    if sys.stdin.isatty():
        import getpass

        said = getpass.getpass(t("Secret of {name}", name=name) + ": ")
    else:
        said = sys.stdin.readline()
    if not said.strip():
        raise Refused(
            t(
                "{route} needs the secret of the daemon it reaches.",
                route=untrusted[0],
            ),
            code=400,
        )
    from hmz.sdk.frontend import secret

    try:
        return secret(said.strip())
    except ValueError as why:
        raise Refused(t("That is not a secret."), code=400) from why


def _add(call: Call) -> None:
    from hmz.sdk import Refused

    if not call.route:
        raise Refused(t("A daemon needs at least one route."), code=400)
    if not call.replace:
        _free(call.name)
    routes = list(call.route)
    fields: dict[str, Any] = {"routes": routes}
    if secret := _secret(call.name, routes):
        fields["secret"] = secret
    try:
        written = _hmz().daemons.write(call.name, fields, replace=call.replace)
    except FileExistsError as why:
        # Refused where it is written, under the lock: two adding one name keep the first.
        raise Refused(
            t("There is already a daemon {name}.", name=call.name), code=409
        ) from why
    except ValueError as why:
        raise Refused(str(why), code=400) from why
    except OSError as why:
        raise Refused(str(why), code=500) from why
    call.answers(_said(written), [t("Saved") if call.replace else t("Added")])


def _remove(call: Call) -> None:
    from hmz.sdk import Refused

    _kept(call.name)
    try:
        _hmz().daemons.remove(call.name)
    except LookupError as why:
        raise Refused(
            t("There is no daemon {name}.", name=call.name), code=404
        ) from why
    except ValueError as why:
        raise Refused(str(why), code=400) from why
    except OSError as why:
        raise Refused(str(why), code=500) from why
    call.answers({"name": call.name}, [t("Removed")])


def _shown(value: str | bool | list[str]) -> str:  # noqa: FBT001 -- a member of any type
    """A member of a daemon as `show` prints it: its routes separated by spaces."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else " ".join(value)


def _show(call: Call) -> None:
    said: dict[str, Any] = _kept(call.name) | {"state": None, "version": None}
    if call.connect:
        # Reached as `-t`/`--target` reaches it: a target that cannot be is this command's failure.
        with call.reaches(call.name) as client:
            said["state"], said["version"] = "up", client.version
    call.answers(
        said,
        table(
            [[name, _shown(value)] for name, value in said.items() if value is not None]
        ),
    )


def _ping(call: Call) -> None:
    import time

    _kept(call.name)
    started = time.monotonic()
    with call.reaches(call.name) as client:
        ver = client.version
    latency_ms = round((time.monotonic() - started) * 1000, 1)
    call.answers(
        {"name": call.name, "ok": True, "version": ver, "latency_ms": latency_ms},
        [f"{call.name}: up ({ver}, {latency_ms}ms)"],
    )


def _runners(call: Call) -> None:
    hosts = call.client.hosts
    going = {(one.workspace, one.slot): one for one in hosts.running()}
    held: list[dict[str, Any]] = [
        {
            "workspace": one.workspace,
            "slot": one.slot,
            "pid": one.pid,
            "started": one.started,
            "state": doing.state if doing else "idle",
            "kind": doing.kind if doing else "",
            "flow": doing.flow if doing else "",
            "run": doing.epic if doing else "",
            "chat": doing.chat if doing else "",
            "task": doing.task if doing else "",
            "asking": list(doing.asking) if doing else [],
        }
        for one in hosts.list()
        for doing in [going.get((one.workspace, one.slot))]
        if doing or not call.running
    ]
    shown = ("workspace", "slot", "state", "flow", "task")
    call.answers(
        {"runners": held}, table([[str(one[key]) for key in shown] for one in held])
    )


_NAME = Arg(
    ("name",),
    "the name the daemon is kept under: letters, digits, ., _"
    " and -; it is what `--target` takes",
)

#: The fields of one daemon as it is kept.
_DAEMON = (
    Field("name", "string", "the name the daemon is kept under"),
    Field("routes", "list", "its routes, in the order they are tried"),
    Field("secret", "boolean", "whether a secret is kept for it"),
)

COMMANDS = (
    Command(
        "remote",
        "list, add and remove the daemons of other machines",
        says="The daemons of other machines this machine can reach, "
        "each kept under a name with its routes. A command that takes "
        "`--target` asks the daemon it names.",
        local=False,
        commands=(
            Command(
                "list",
                "list this machine's daemon and the daemons of other machines",
                examples=(
                    Example("hmz remote list", "list the daemons"),
                    Example(
                        "hmz remote list --json | jq -r '.daemons[].name'",
                        "print the names `--target` takes",
                    ),
                ),
                prints="One line per daemon: its name, `secret` where a secret is "
                "kept for it and `-` where none is, and its routes.",
                output=(
                    Field(
                        "daemons",
                        "list",
                        "this machine's daemon as `local` first, then every "
                        "daemon kept, in order",
                    ),
                    Field(
                        "daemons[].name", "string", "the name the daemon is kept under"
                    ),
                    Field(
                        "daemons[].routes",
                        "list",
                        "its routes, in the order they are tried",
                    ),
                    Field(
                        "daemons[].secret",
                        "boolean",
                        "whether a secret is kept for it",
                    ),
                ),
                see=("remote add", "remote show"),
                local=False,
                run=_list,
            ),
            Command(
                "add",
                "add a daemon by its routes",
                says="Keeps a daemon under a name with its routes. A TCP or p2p "
                "route needs its secret, asked for at a terminal or read from "
                "standard input.",
                args=(
                    _NAME,
                    Arg(
                        ("route",),
                        "a route, tried in the order given: "
                        "`ssh://[user@]host[:port]`, `wsl[:distro]`, "
                        "`tcp://host:port`, `p2p` or `unix:[path]`",
                        many=True,
                    ),
                    Arg(
                        ("--replace",),
                        "write over the daemon already kept under this name",
                    ),
                ),
                examples=(
                    Example(
                        "hmz remote add gpu ssh://gpu-box",
                        "add the host `gpu-box` of your SSH config as the daemon `gpu`",
                    ),
                    Example(
                        "hmz remote add gpu ssh://me@10.0.0.7:2222 "
                        "tcp://10.0.0.7:41817",
                        "add a daemon reached over ssh first, then over a TCP port, "
                        "typing its secret at the prompt",
                    ),
                    Example(
                        "ssh gpu-box hmz secret create laptop | hmz remote add far p2p",
                        "add a daemon reached peer to peer, its secret made on its "
                        "machine over ssh",
                    ),
                    Example(
                        "hmz remote add wsl wsl",
                        "add the default WSL distribution as the daemon `wsl`",
                    ),
                ),
                prints="The one word `Added`, or `Saved` with `--replace`.",
                output=_DAEMON,
                see=("remote show",),
                local=False,
                run=_add,
            ),
            Command(
                "rm",
                "forget how to reach one daemon",
                args=(_NAME,),
                examples=(
                    Example(
                        "hmz remote rm gpu",
                        "remove the daemon `gpu` from the list; nothing on its "
                        "machine changes",
                    ),
                ),
                prints="The one word `Removed`.",
                output=(
                    Field("name", "string", "the name of the daemon that was removed"),
                ),
                see=("remote list",),
                local=False,
                run=_remove,
            ),
            Command(
                "show",
                "print one daemon's routes, and with `--connect` reach it",
                args=(
                    _NAME,
                    Arg(
                        ("--connect",),
                        "reach the daemon over its routes and print its state and"
                        " hmz version; exits with status 3 where it cannot be "
                        "reached",
                    ),
                ),
                examples=(
                    Example(
                        "hmz remote show gpu",
                        "print the routes kept for the daemon `gpu`",
                    ),
                    Example(
                        "hmz remote show gpu --connect",
                        "check that the daemon `gpu` can be reached, and print "
                        "its version",
                    ),
                ),
                prints="One line per field: the field's name, then its value.",
                output=(
                    *_DAEMON,
                    Field(
                        "state",
                        "string|null",
                        "`up` once reached with `--connect`; null where it was "
                        "not asked",
                    ),
                    Field(
                        "version",
                        "string|null",
                        "the hmz version the daemon runs, where it was reached "
                        "with `--connect`; null otherwise",
                    ),
                ),
                see=("remote list",),
                local=False,
                run=_show,
            ),
            Command(
                "ping",
                "check reachability and latency of a remote controller target",
                args=(_NAME,),
                examples=(
                    Example(
                        "hmz remote ping gpu",
                        "connect to target `gpu` and print its version and latency",
                    ),
                ),
                prints="One line with target name, version, and round-trip latency.",
                output=(
                    Field("name", "string", "target name"),
                    Field("ok", "boolean", "whether the target responded"),
                    Field("version", "string", "hmz version of the target controller"),
                    Field("latency_ms", "number", "round-trip connect latency in ms"),
                ),
                see=("remote list", "remote show"),
                local=False,
                run=_ping,
            ),
            Command(
                "runners",
                "list the runners of a daemon, which hold its epics and chats",
                args=(
                    Arg(
                        ("--running",),
                        "list only the runners with an epic, a chat or a command going on",
                    ),
                ),
                examples=(
                    Example(
                        "hmz remote runners",
                        "list the runners of this machine's daemon",
                    ),
                    Example(
                        "hmz remote runners -t gpu --running",
                        "list what is going on at the daemon `gpu`",
                    ),
                ),
                prints="One line per runner: its workspace, slot, state, flow and task.",
                output=(
                    Field("runners", "list", "each runner of the daemon"),
                    Field(
                        "runners[].workspace",
                        "string",
                        "the workspace the runner serves, a directory of the daemon's "
                        "machine",
                    ),
                    Field(
                        "runners[].slot",
                        "string",
                        "which runner of the workspace it is; empty for the "
                        "workspace's own",
                    ),
                    Field("runners[].pid", "integer", "its process ID"),
                    Field("runners[].started", "string", "when it started"),
                    Field(
                        "runners[].state",
                        "string",
                        "what it is doing, or `idle` where nothing is going on",
                    ),
                    Field(
                        "runners[].kind",
                        "string",
                        "the kind of what is going on; empty where nothing is",
                    ),
                    Field(
                        "runners[].flow",
                        "string",
                        "the flow of the epic going on; empty where there is none",
                    ),
                    Field(
                        "runners[].run",
                        "string",
                        "the epic going on; empty where there is none",
                    ),
                    Field(
                        "runners[].chat",
                        "string",
                        "the chat going on; empty where there is none",
                    ),
                    Field("runners[].task", "string", "what it was asked to do"),
                    Field(
                        "runners[].asking",
                        "list",
                        "the questions that wait for an answer",
                    ),
                ),
                see=("remote list", "run status"),
                local=False,
                methods=("hosts.list", "hosts.running"),
                run=_runners,
            ),
        ),
    ),
)
