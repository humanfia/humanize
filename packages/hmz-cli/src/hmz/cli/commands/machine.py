"""`hmz machine`: saved execution machines listed, shown, written, checked and removed.

Generic over env drivers: which there are, and what a machine of each takes, is what the
daemon's `machines.drivers` says -- each driver's `Config` as a JSON Schema -- and a value
given on the line is read by the type that schema gives its field, then checked by the
driver's `Config` when the daemon writes it.
"""

from __future__ import annotations

import argparse
import json
from typing import TYPE_CHECKING, Any, cast

from hmz.cli._internal.words import t
from hmz.cli.tree import Arg, Command, Example, Exit, Field, table, whole

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.cli.tree import Call
    from hmz.sdk.families.machines import Driver, Listed, MachineRecord

__all__ = [
    "COMMANDS",
    "UNANSWERED",
    "run_add",
    "run_check",
    "run_discover",
    "run_drivers",
    "run_import",
    "run_list",
    "run_remove",
    "run_show",
]

#: The status `hmz machine check` ends with where the machine did not answer.
UNANSWERED = 1


def _pair(said: str) -> tuple[str, str]:
    """One `FIELD=VALUE`, as the field it names and the value it gives it."""
    name, equals, value = said.partition("=")
    if not name or not equals:
        raise argparse.ArgumentTypeError(t("{value} is not FIELD=VALUE.", value=said))
    if name == "auto" and value.lower() not in ("true", "false"):
        raise argparse.ArgumentTypeError(
            t("auto must be true or false, got {value}.", value=value)
        )
    return name, value


def _one(machine: MachineRecord) -> dict[str, Any]:
    return {
        "driver": machine.driver,
        "name": machine.name,
        "config": machine.config,
        "workdir": machine.workdir,
        "fallback": list(machine.fallback),
        "auto": bool(getattr(machine, "auto", False)),
    }


def _all(listed: Listed) -> dict[str, Any]:
    items = getattr(listed, "machines", getattr(listed, "runtimes", ()))
    return {"machines": [_one(one) for one in items]}


def _shown(value: object) -> str:
    """A field's value as a line says it: text as it is, anything else as JSON."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _family(call: Call) -> Any:
    return call.client.machines


def run_list(call: Call) -> None:
    """List saved machines and the local machine."""
    listed = _family(call).list()
    items = getattr(listed, "machines", getattr(listed, "runtimes", ()))
    call.answers(
        {"local": listed.local, **_all(listed)},
        table(
            [
                ["local", str(listed.local.get("host", "")), ""],
                *([one.driver, one.name, one.made] for one in items),
            ]
        ),
    )


def run_drivers(call: Call) -> None:
    """List available environment drivers for machines."""
    found = _family(call).drivers(whole("."))
    call.answers(
        {"env_drivers": [one.said for one in found]},
        table(
            [
                [
                    one.id,
                    one.source,
                    one.description or one.name,
                    t("discovers") if one.discovers else "",
                ]
                for one in found
            ]
        ),
    )


def _driver(call: Call, driver: str) -> Driver:
    from hmz.sdk import Refused

    found = {one.id: one for one in _family(call).drivers(whole("."))}
    if driver not in found:
        raise Refused(
            t(
                "{driver} is not a runtime driver; the drivers are {drivers}.",
                driver=driver,
                drivers=", ".join(found) or t("none"),
            ),
            code=400,
        )
    return found[driver]


def _fields(driver: Driver) -> dict[str, dict[str, Any]]:
    said = (driver.schema or {}).get("properties")
    fields = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    return {
        str(name): cast("dict[str, Any]", one)
        for name, one in fields.items()
        if isinstance(one, dict) and name != "name"
    }


def _found(listed: Listed, driver: str, name: str) -> MachineRecord | None:
    items = getattr(listed, "machines", getattr(listed, "runtimes", ()))
    return next(
        (one for one in items if (one.driver, one.name) == (driver, name)),
        None,
    )


def run_show(call: Call) -> None:
    """Show a saved machine or a driver's blank configuration."""
    from hmz.sdk import Refused

    described = _driver(call, call.driver)
    blank: dict[str, Any] = {
        name: one.get("default") for name, one in _fields(described).items()
    }
    blank |= {"workdir": "", "fallback": [], "auto": False}
    if not call.name:
        said: dict[str, Any] = {"driver": call.driver, "name": None, "fields": blank}
    else:
        found = _found(_family(call).list(), call.driver, call.name)
        if found is None:
            raise Refused(
                t(
                    "There is no {driver} machine called {name}.",
                    driver=call.driver,
                    name=call.name,
                ),
                code=404,
            )
        said = {
            "driver": call.driver,
            "name": call.name,
            "fields": blank
            | found.config
            | {
                "workdir": found.workdir,
                "fallback": list(found.fallback),
                "auto": bool(getattr(found, "auto", False)),
            },
        }
    call.answers(
        said, [f"{name}={_shown(value)}" for name, value in said["fields"].items()]
    )


def _kinds(schema: Mapping[str, Any]) -> set[str]:
    kind: object = schema.get("type")
    kinds: set[str] = set()
    if isinstance(kind, str):
        kinds.add(kind)
    elif isinstance(kind, list):
        kinds.update(str(one) for one in cast("list[Any]", kind))
    for key in ("anyOf", "oneOf"):
        for one in cast("list[Any]", schema.get(key) or []):
            if isinstance(one, dict):
                kinds |= _kinds(cast("dict[Any, Any]", one))
    return kinds


def _given(
    schema: Mapping[str, Any], fields: dict[str, Any], name: str, value: str
) -> None:
    kinds = _kinds(schema)
    if kinds & {"array", "object"}:
        whole_val: object = None
        if value[:1] in ("{", "["):
            try:
                whole_val = json.loads(value)
            except ValueError:
                whole_val = None
        if "object" in kinds:
            if not value or isinstance(whole_val, dict):
                fields[name] = whole_val or {}
            else:
                key, _, held = value.partition("=")
                fields[name] = {**_started(fields, name, {}), key: held}
        elif not value or isinstance(whole_val, list):
            fields[name] = whole_val or []
        else:
            fields[name] = [*_started(fields, name, []), value]
        return
    if "boolean" in kinds and value.lower() in ("true", "false"):
        fields[name] = value.lower() == "true"
        return
    if kinds & {"integer", "number"}:
        for number in (int, float):
            try:
                fields[name] = number(value)
            except ValueError:
                continue
            return
    fields[name] = value


def _started(fields: Mapping[str, Any], name: str, empty: Any) -> Any:
    held: object = fields.get(name)
    return held if isinstance(held, type(empty)) else empty


def run_add(call: Call) -> None:
    """Create or update a saved machine."""
    machines = _family(call)
    described = _driver(call, call.driver)
    schemas = _fields(described) | {
        "workdir": {"type": "string"},
        "fallback": {"type": "array"},
        "auto": {"type": "boolean"},
    }
    fields: dict[str, Any] = {}
    kept = _found(machines.list(), call.driver, call.name) if call.replace else None
    if kept is not None:
        fields.update(kept.config)
        fields.update(
            workdir=kept.workdir,
            fallback=list(kept.fallback),
            auto=bool(getattr(kept, "auto", False)),
        )
    said: Sequence[tuple[str, str]] = call.field or ()
    for name in {name for name, _ in said}:
        fields.pop(name, None)
    for name, value in said:
        _given(schemas.get(name, {}), fields, name, value)
    workdir = fields.pop("workdir", "")
    fallback = fields.pop("fallback", [])
    auto_val = fields.pop("auto", None)
    set_kwargs: dict[str, Any] = {
        "workdir": workdir if isinstance(workdir, str) else str(workdir),
        "fallback": [str(one) for one in cast("list[Any]", fallback)]
        if isinstance(fallback, list)
        else [str(fallback)],
        "replace": call.replace,
        "workspace": whole("."),
    }
    if auto_val is not None:
        set_kwargs["auto"] = bool(auto_val)
    after = machines.set(call.driver, call.name, fields, **set_kwargs)
    call.answers(_all(after), [t("Saved")])


def run_remove(call: Call) -> None:
    """Remove a saved machine."""
    after = _family(call).remove(call.driver, call.name)
    call.answers(_all(after), [t("Removed")])


def run_check(call: Call) -> int:
    """Check reachability of a saved machine."""
    checked = _family(call).check(call.driver, call.name, workspace=whole("."))
    call.answers(
        checked.said,
        table([[name, _shown(value)] for name, value in checked.said.items()]),
    )
    return 0 if checked.reached else UNANSWERED


def _source(call: Call) -> str | None:
    said: str | None = call.source
    return said or None


def run_discover(call: Call) -> None:
    """Discover machines offered by an environment driver."""
    found = _family(call).discover(call.driver, _source(call), whole("."))
    call.answers(
        {
            "found": [
                {"name": one.name, "config": one.config, "saved": one.saved}
                for one in found
            ]
        },
        table(
            [
                [
                    one.name,
                    " ".join(
                        f"{key}={_shown(value)}"
                        for key, value in one.config.items()
                        if value not in ("", [], {}, 0, None) and key != "made"
                    ),
                    t("Saved") if one.saved else "",
                ]
                for one in found
            ]
        ),
    )


def run_import(call: Call) -> None:
    """Import discovered machines into settings."""
    from hmz.sdk import Refused

    machines = _family(call)
    found = machines.discover(call.driver, _source(call), whole("."))
    offered: dict[str, Any] = {}
    for one in found:
        for key in (str(one.config.get("alias") or ""), one.name):
            if key:
                offered.setdefault(key, one)
    wanted: list[str] = list(call.names or ()) or [
        key
        for key in dict.fromkeys(
            str(one.config.get("alias") or "") or one.name for one in found
        )
        if key
    ]
    if missing := [one for one in wanted if one not in offered]:
        raise Refused(
            t(
                "The {driver} driver found no {names}.",
                driver=call.driver,
                names=", ".join(missing),
            ),
            code=400,
        )
    listed = machines.list()
    items = getattr(listed, "machines", getattr(listed, "runtimes", ()))
    saved = {one.name: one for one in items if one.driver == call.driver}
    writing: list[tuple[Any, MachineRecord | None]] = []
    for key in dict.fromkeys(wanted):
        one = offered[key]
        there = saved.get(one.name)
        if not one.name or (there is not None and not call.update):
            continue
        if there is not None and there.made != "imported":
            if call.names:
                raise Refused(
                    t(
                        "{name} was typed in, and an import does not write over it.",
                        name=one.name,
                    ),
                    code=400,
                )
            continue
        writing.append((one, there))
    after: Listed | None = None
    for one, there in writing:
        set_kwargs: dict[str, Any] = {
            "workdir": there.workdir if there is not None else "",
            "fallback": there.fallback if there is not None else (),
            "replace": there is not None,
            "workspace": whole("."),
        }
        if there is not None and getattr(there, "auto", False):
            set_kwargs["auto"] = True
        after = machines.set(call.driver, one.name, one.config, **set_kwargs)
    call.answers(_all(after or machines.list()), [t("Imported")])


_DRIVER = Arg(
    ("driver",),
    "env driver id, as `hmz machine drivers` lists them",
)
_NAME = Arg(
    ("name",),
    "saved machine name, as `hmz machine list` prints it",
)
_SOURCE = Arg(
    ("--source",),
    "path on the daemon machine (for ssh, an alternate SSH config)",
    metavar="PATH",
)

_MACHINES = (
    Field("machines", "list", "every saved machine after this command"),
    Field("machines[].driver", "string", "env driver id"),
    Field("machines[].name", "string", "saved machine name"),
    Field("machines[].config", "object", "driver config fields"),
    Field("machines[].workdir", "string", "default working directory, or empty"),
    Field("machines[].fallback", "list", "fallback machines as `<driver>:<name>`"),
    Field("machines[].auto", "boolean", "whether auto-selection may pick this machine"),
)

COMMANDS = (
    Command(
        "machine",
        "list, write, check and remove saved execution machines",
        says="Manage saved execution machines across env drivers. "
        "`-e` names them as `<driver>@<name>`.",
        commands=(
            Command(
                "list",
                "list saved machines and this machine",
                examples=(
                    Example("hmz machine list", "list saved machines"),
                    Example(
                        "hmz machine list --json",
                        "print local machine and saved machines as JSON",
                    ),
                ),
                prints="Local machine first, then one line per saved machine.",
                output=(
                    Field("local", "object", "daemon machine host, cpus, and memory"),
                    *_MACHINES,
                ),
                methods=("machines.list",),
                see=("machine drivers", "machine show", "machine add"),
                run=run_list,
            ),
            Command(
                "drivers",
                "list env drivers a machine may be saved for",
                says="Every env driver except `local`, with its config JSON Schema.",
                examples=(
                    Example("hmz machine drivers", "list available env drivers"),
                    Example(
                        "hmz machine drivers --json",
                        "print driver schemas as JSON",
                    ),
                ),
                prints="One line per driver: id, source, description, and discovers.",
                output=(
                    Field("env_drivers", "list", "available env drivers"),
                    Field("env_drivers[].id", "string", "driver id"),
                    Field(
                        "env_drivers[].source", "string", "builtin, user, or flowverse"
                    ),
                    Field(
                        "env_drivers[].schema",
                        "object|null",
                        "driver config JSON Schema",
                    ),
                    Field(
                        "env_drivers[].discovers",
                        "boolean",
                        "whether discover is supported",
                    ),
                ),
                methods=("machines.drivers",),
                see=("machine show", "machine add", "machine discover"),
                run=run_drivers,
            ),
            Command(
                "show",
                "print a machine's fields or driver defaults",
                says="Prints fields as `field=value` lines. Omit NAME for driver defaults.",
                args=(
                    _DRIVER,
                    Arg(
                        ("name",),
                        "machine to show; omit for driver defaults",
                        default="",
                    ),
                ),
                examples=(
                    Example(
                        "hmz machine show ssh gpu-box", "show ssh machine `gpu-box`"
                    ),
                    Example(
                        "hmz machine show docker", "show default fields for docker"
                    ),
                ),
                prints="One `field=value` line per field.",
                output=(
                    Field("driver", "string", "env driver id"),
                    Field("name", "string|null", "machine name or null"),
                    Field("fields", "object", "machine fields with defaults"),
                ),
                methods=("machines.drivers", "machines.list"),
                see=("machine add", "machine drivers"),
                run=run_show,
            ),
            Command(
                "add",
                "add a machine, or update one with `--replace`",
                says="Save a machine with typed fields, `workdir=...`, `fallback=...`, "
                "and `auto=true|false`.",
                args=(
                    _DRIVER,
                    _NAME,
                    Arg(
                        ("field",),
                        "typed config field, `workdir=...`, `fallback=...`, or `auto=true|false`",
                        metavar="FIELD=VALUE",
                        many=True,
                        kind=_pair,
                    ),
                    Arg(
                        ("--replace",),
                        "update an existing machine, keeping unspecified fields",
                    ),
                ),
                examples=(
                    Example(
                        "hmz machine add ssh gpu-box host=gpu-box auto=true",
                        "add ssh machine `gpu-box` with auto-selection enabled",
                    ),
                    Example(
                        "hmz machine add ssh gpu-box --replace workdir=/srv/repo",
                        "update `gpu-box` workdir while keeping other fields",
                    ),
                ),
                prints="The word `Saved`.",
                output=_MACHINES,
                methods=("machines.drivers", "machines.list", "machines.set"),
                see=("machine show", "machine check", "machine rm"),
                run=run_add,
                several=True,
            ),
            Command(
                "rm",
                "remove a saved machine",
                args=(_DRIVER, _NAME),
                examples=(
                    Example(
                        "hmz machine rm ssh gpu-box", "remove ssh machine `gpu-box`"
                    ),
                ),
                prints="The word `Removed`.",
                output=_MACHINES,
                methods=("machines.remove",),
                see=("machine list",),
                run=run_remove,
            ),
            Command(
                "check",
                "check reachability and capacity of a machine",
                says="Verify reachability and readiness through the machine's driver.",
                args=(_DRIVER, _NAME),
                examples=(
                    Example(
                        "hmz machine check ssh gpu-box", "check ssh machine `gpu-box`"
                    ),
                    Example(
                        "hmz machine check docker lab --json",
                        "check docker machine as JSON",
                    ),
                ),
                prints="One line per field of the check result.",
                output=(
                    Field("reached", "boolean", "whether the machine answered"),
                    Field("said", "string", "driver check message"),
                    Field("home", "string", "remote login home directory"),
                    Field("cpus", "number", "CPU count"),
                    Field("memory", "integer", "memory in bytes"),
                    Field("gpus", "list", "GPU device ids"),
                    Field("usable", "list|null", "usable GPUs or null"),
                    Field("gpu_memory", "integer", "smallest GPU memory in bytes"),
                    Field("runtimes", "list", "available OCI runtimes"),
                    Field("version", "string", "driver-reported version"),
                    Field("short", "list", "missing declared capabilities"),
                    Field("nodes", "list", "cluster node hostnames"),
                ),
                exits=(Exit(UNANSWERED, "machine check failed or unreachable"),),
                methods=("machines.check",),
                see=("machine list", "machine add"),
                run=run_check,
            ),
            Command(
                "discover",
                "discover machines configured on the daemon host",
                says="Ask the driver for machines already configured on the daemon host.",
                args=(_DRIVER, _SOURCE),
                examples=(
                    Example("hmz machine discover ssh", "discover SSH config hosts"),
                    Example(
                        "hmz machine discover ssh --source ~/lab/ssh_config",
                        "discover hosts from an alternate SSH config",
                    ),
                ),
                prints="One line per discovered machine.",
                output=(
                    Field("found", "list", "discovered machines"),
                    Field("found[].name", "string", "machine name"),
                    Field("found[].config", "object", "discovered config"),
                    Field("found[].saved", "boolean", "whether already saved"),
                ),
                methods=("machines.discover",),
                see=("machine import", "machine drivers"),
                run=run_discover,
            ),
            Command(
                "import",
                "import discovered machines",
                args=(
                    _DRIVER,
                    Arg(
                        ("names",),
                        "machines to import by name or alias; omit for all",
                        metavar="NAME",
                        many=True,
                    ),
                    _SOURCE,
                    Arg(
                        ("--update",),
                        "refresh previously imported machines, keeping workdir, fallback, and auto",
                    ),
                ),
                examples=(
                    Example(
                        "hmz machine import ssh gpu-box",
                        "import `gpu-box` from SSH config",
                    ),
                    Example(
                        "hmz machine import ssh --update",
                        "refresh imported SSH machines",
                    ),
                ),
                prints="The word `Imported`.",
                output=_MACHINES,
                methods=("machines.discover", "machines.list", "machines.set"),
                see=("machine discover", "machine list"),
                run=run_import,
                several=True,
            ),
        ),
    ),
)
