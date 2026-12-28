"""`hmz runtime`: the machines environments are made on, listed, written, asked and removed.

Generic over env drivers: which there are, and what a runtime of each takes, is what the
daemon's `runtimes.drivers` says -- each driver's `Config` as a JSON Schema -- and a value
given on the line is read by the type that schema gives its field, then checked by the
driver's `Config` when the daemon writes it.
"""

from __future__ import annotations

import argparse
import json
from typing import TYPE_CHECKING, Any, cast

from hmz.cli.tree import Arg, Command, Example, Exit, Field, table, whole
from hmz.words import t

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.cli.tree import Call
    from hmz.sdk.families.runtimes import Driver, Listed, Runtime

__all__ = ["COMMANDS"]

#: The status `hmz runtime check` ends with where the runtime did not answer.
UNANSWERED = 1

#: What a runtime is written with beside its config: Humanize's own, never its driver's.
_BESIDE = ("workdir", "fallback")


def _pair(said: str) -> tuple[str, str]:
    """One `FIELD=VALUE`, as the field it names and the value it gives it."""
    name, equals, value = said.partition("=")
    if not name or not equals:
        raise argparse.ArgumentTypeError(t("{value} is not FIELD=VALUE.", value=said))
    return name, value


def _one(runtime: Runtime) -> dict[str, Any]:
    return {
        "driver": runtime.driver,
        "name": runtime.name,
        "config": runtime.config,
        "workdir": runtime.workdir,
        "fallback": list(runtime.fallback),
    }


def _all(listed: Listed) -> dict[str, Any]:
    return {"runtimes": [_one(one) for one in listed.runtimes]}


def _shown(value: object) -> str:
    """A field's value as a line says it: text as it is, anything else as JSON."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _list(call: Call) -> None:
    listed = call.client.runtimes.list()
    call.answers(
        {"local": listed.local, **_all(listed)},
        table(
            [
                ["local", str(listed.local.get("host", "")), ""],
                *([one.driver, one.name, one.made] for one in listed.runtimes),
            ]
        ),
    )


def _drivers(call: Call) -> None:
    found = call.client.runtimes.drivers(whole("."))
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
    """The driver a line names, as the daemon describes it.

    Raises:
      Refused: 400 for one a runtime may not be written down for, naming those it may.
    """
    from hmz.sdk import Refused

    found = {one.id: one for one in call.client.runtimes.drivers(whole("."))}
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
    """Each field of a driver's `Config` a runtime may set, by name, as its schema says it."""
    said = (driver.schema or {}).get("properties")
    fields = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    return {
        str(name): cast("dict[str, Any]", one)
        for name, one in fields.items()
        if isinstance(one, dict) and name != "name"
    }


def _found(listed: Listed, driver: str, name: str) -> Runtime | None:
    return next(
        (one for one in listed.runtimes if (one.driver, one.name) == (driver, name)),
        None,
    )


def _show(call: Call) -> None:
    from hmz.sdk import Refused

    described = _driver(call, call.driver)
    blank: dict[str, Any] = {
        name: one.get("default") for name, one in _fields(described).items()
    }
    blank |= {"workdir": "", "fallback": []}
    if not call.name:
        said: dict[str, Any] = {"driver": call.driver, "name": None, "fields": blank}
    else:
        found = _found(call.client.runtimes.list(), call.driver, call.name)
        if found is None:
            raise Refused(
                t(
                    "There is no {driver} runtime called {name}.",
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
            | {"workdir": found.workdir, "fallback": list(found.fallback)},
        }
    call.answers(
        said, [f"{name}={_shown(value)}" for name, value in said["fields"].items()]
    )


def _kinds(schema: Mapping[str, Any]) -> set[str]:
    """The JSON types a field's schema takes, through `anyOf` and `oneOf`."""
    kind: object = schema.get("type")
    kinds: set[str] = set()
    if isinstance(kind, str):
        kinds.add(kind)
    elif isinstance(kind, list):
        kinds.update(str(one) for one in cast("list[Any]", kind))
    for key in ("anyOf", "oneOf"):
        for one in cast("list[Any]", schema.get(key) or []):
            if isinstance(one, dict):
                kinds |= _kinds(cast("dict[str, Any]", one))
    return kinds


def _given(
    schema: Mapping[str, Any], fields: dict[str, Any], name: str, value: str
) -> None:
    """Puts one `FIELD=VALUE` among a runtime's fields, read by the type its schema gives it.

    A number as an integer or a decimal; a boolean as `true` or `false`; a list item, or a
    whole JSON array; an object member `KEY=MEMBER`, or a whole JSON object; an empty list or
    object value as none; anything else as text -- which the driver's `Config` is left to
    refuse in its own words where it is not what the field takes.
    """
    kinds = _kinds(schema)
    if kinds & {"array", "object"}:
        whole: object = None
        if value[:1] in ("{", "["):
            try:
                whole = json.loads(value)
            except ValueError:
                whole = None
        if "object" in kinds:
            if not value or isinstance(whole, dict):
                fields[name] = whole or {}
            else:
                key, _, held = value.partition("=")
                fields[name] = {**_started(fields, name, {}), key: held}
        elif not value or isinstance(whole, list):
            fields[name] = whole or []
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
    """What a field of many values holds so far on this line, which the next is added to."""
    held: object = fields.get(name)
    return held if isinstance(held, type(empty)) else empty


def _add(call: Call) -> None:
    runtimes = call.client.runtimes
    described = _driver(call, call.driver)
    schemas = _fields(described) | {
        "workdir": {"type": "string"},
        "fallback": {"type": "array"},
    }
    fields: dict[str, Any] = {}
    kept = _found(runtimes.list(), call.driver, call.name) if call.replace else None
    if kept is not None:
        fields.update(kept.config)
        fields.update(workdir=kept.workdir, fallback=list(kept.fallback))
    said: Sequence[tuple[str, str]] = call.field or ()
    # What this line says of a field of many values takes the place of what was written.
    for name in {name for name, _ in said}:
        fields.pop(name, None)
    for name, value in said:
        _given(schemas.get(name, {}), fields, name, value)
    workdir = fields.pop("workdir", "")
    fallback = fields.pop("fallback", [])
    after = runtimes.set(
        call.driver,
        call.name,
        fields,
        workdir=workdir if isinstance(workdir, str) else str(workdir),
        fallback=[str(one) for one in cast("list[Any]", fallback)]
        if isinstance(fallback, list)
        else [str(fallback)],
        replace=call.replace,
        workspace=whole("."),
    )
    call.answers(_all(after), [t("Saved")])


def _remove(call: Call) -> None:
    after = call.client.runtimes.remove(call.driver, call.name)
    call.answers(_all(after), [t("Removed")])


def _check(call: Call) -> int:
    checked = call.client.runtimes.check(call.driver, call.name, workspace=whole("."))
    call.answers(
        checked.said,
        table([[name, _shown(value)] for name, value in checked.said.items()]),
    )
    return 0 if checked.reached else UNANSWERED


def _source(call: Call) -> str | None:
    """Where a line says a driver is to look, as typed, or None for its default.

    A path on the daemon's machine, which may be another one: read there, never here.
    """
    said: str | None = call.source
    return said or None


def _discover(call: Call) -> None:
    found = call.client.runtimes.discover(call.driver, _source(call), whole("."))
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


def _import(call: Call) -> None:
    from hmz.sdk import Refused

    runtimes = call.client.runtimes
    found = runtimes.discover(call.driver, _source(call), whole("."))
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
    saved = {
        one.name: one for one in runtimes.list().runtimes if one.driver == call.driver
    }
    # Every one to be written found first, so that one refused writes none of them.
    writing: list[tuple[Any, Runtime | None]] = []
    for key in dict.fromkeys(wanted):
        one = offered[key]
        there = saved.get(one.name)
        if not one.name or (there is not None and not call.update):
            continue
        # One no import made is one somebody typed in, which an import never writes over.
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
        after = runtimes.set(
            call.driver,
            one.name,
            one.config,
            workdir=there.workdir if there is not None else "",
            fallback=there.fallback if there is not None else (),
            replace=there is not None,
            workspace=whole("."),
        )
    call.answers(_all(after or runtimes.list()), [t("Imported")])


_DRIVER = Arg(
    ("driver",),
    "the env driver the runtime is of, by id, as `hmz runtime drivers` lists them",
)
_NAME = Arg(
    ("name",),
    "the name the runtime is written down under, as `hmz runtime list` prints it",
)
_SOURCE = Arg(
    ("--source",),
    "where the driver looks, on the daemon's machine: for ssh, an ssh config file "
    "in place of ~/.ssh/config",
    metavar="PATH",
)

#: The fields of the document every command that writes a runtime answers.
_RUNTIMES = (
    Field(
        "runtimes",
        "list",
        "every runtime written down after this command, in the daemon's order",
    ),
    Field("runtimes[].driver", "string", "the env driver the runtime is of, by id"),
    Field("runtimes[].name", "string", "the name the runtime is written down under"),
    Field(
        "runtimes[].config",
        "object",
        "its settings as its driver's Config reads them; `made` among them for a "
        "driver that keeps how it was made",
    ),
    Field(
        "runtimes[].workdir",
        "string",
        "where an environment naming it with no directory works, or empty",
    ),
    Field(
        "runtimes[].fallback",
        "list",
        "the runtimes it falls back to, in order, each `<driver>:<name>`",
    ),
)

COMMANDS = (
    Command(
        "runtime",
        "list, write, check and remove the runtimes environments are put on",
        says="A runtime is a machine an environment runs on, other "
        "than the daemon's own, of any env driver. `-e` of `hmz run` and "
        "`hmz chat` names it as `<driver>@<name>`.",
        commands=(
            Command(
                "list",
                "list the runtimes, and this machine",
                examples=(
                    Example("hmz runtime list", "list the runtimes"),
                    Example(
                        "hmz runtime list --json | jq '.runtimes[].config'",
                        "print the config of every runtime",
                    ),
                ),
                prints="A first line for the daemon's own machine (`local` and "
                "its host name), then one line per runtime: driver, "
                "name, and how it was made.",
                output=(
                    Field(
                        "local",
                        "object",
                        "the daemon's own machine, where work runs that names no "
                        "runtime: host, system, machine, cpus, and memory in "
                        "bytes",
                    ),
                    *_RUNTIMES,
                ),
                methods=("runtimes.list",),
                see=("runtime drivers", "runtime show", "runtime add"),
                run=_list,
            ),
            Command(
                "drivers",
                "list the env drivers a runtime may be written down for",
                says="Every env driver the daemon finds but `local`, built in or "
                "installed, with the JSON Schema of the config a runtime of it takes.",
                examples=(
                    Example("hmz runtime drivers", "list the drivers"),
                    Example(
                        "hmz runtime drivers --json | "
                        "jq '.env_drivers[] | select(.id == \"docker\") | .schema'",
                        "print the schema of a docker runtime's config",
                    ),
                ),
                prints="One line per driver: its id, where it was found, what it "
                "is, and `discovers` where it finds runtimes set up already.",
                output=(
                    Field("env_drivers", "list", "every driver, by id"),
                    Field("env_drivers[].id", "string", "what `-e` names it by"),
                    Field(
                        "env_drivers[].source",
                        "string",
                        "where it was found: builtin, user or flowverse",
                    ),
                    Field(
                        "env_drivers[].schema",
                        "object|null",
                        "the JSON Schema of its Config, with form hints; null where "
                        "its host could not say, as `error` says",
                    ),
                    Field(
                        "env_drivers[].discovers",
                        "boolean",
                        "whether `hmz runtime discover` finds runtimes of it",
                    ),
                ),
                methods=("runtimes.drivers",),
                see=("runtime show", "runtime add", "runtime discover"),
                run=_drivers,
            ),
            Command(
                "show",
                "print one runtime's fields, or the fields a driver takes",
                says="Prints one runtime's fields as lines `field=value`, the "
                "form `add` takes. Without NAME, prints the fields a "
                "runtime of the driver takes, with their defaults.",
                args=(
                    _DRIVER,
                    Arg(
                        ("name",),
                        "the runtime to print; left out, the fields a new runtime"
                        " of the driver takes",
                        default="",
                    ),
                ),
                examples=(
                    Example(
                        "hmz runtime show ssh gpu-box",
                        "print the fields of the ssh runtime `gpu-box`",
                    ),
                    Example(
                        "hmz runtime show docker",
                        "print every field a docker runtime takes, with its default",
                    ),
                ),
                prints="One line per field, `field=value`; a list or a mapping "
                "is written as JSON.",
                output=(
                    Field("driver", "string", "the env driver, by id"),
                    Field(
                        "name",
                        "string|null",
                        "the runtime's name, or null where only a driver was named",
                    ),
                    Field(
                        "fields",
                        "object",
                        "every field of the runtime by name -- its config's, then "
                        "workdir and fallback -- those it does not set at their "
                        "defaults",
                    ),
                ),
                methods=("runtimes.drivers", "runtimes.list"),
                see=("runtime add", "runtime drivers"),
                run=_show,
            ),
            Command(
                "add",
                "add a runtime, or with `--replace` change one",
                says="Writes a runtime down, its fields checked by its driver's "
                "config. A name already written is refused unless `--replace` is "
                "given, which keeps the fields this line does not set.",
                args=(
                    _DRIVER,
                    _NAME,
                    Arg(
                        ("field",),
                        "one field of the runtime, as `hmz runtime show DRIVER`"
                        " lists them; repeat for each list item, and write "
                        "`FIELD=KEY=VALUE` for each pair of a mapping",
                        metavar="FIELD=VALUE",
                        many=True,
                        kind=_pair,
                    ),
                    Arg(
                        ("--replace",),
                        "change the runtime already written under this driver "
                        "and name, keeping the fields this line does not set",
                    ),
                ),
                examples=(
                    Example(
                        "hmz runtime add ssh gpu-box host=10.0.0.7 user=me port=2222",
                        "add the ssh host 10.0.0.7 as the runtime `gpu-box`, "
                        "logging in as `me` on port 2222",
                    ),
                    Example(
                        "hmz runtime add docker lab endpoint=ssh:gpu-box "
                        "image=ubuntu:24.04 gpus=0 gpus=1",
                        "add a docker runtime `lab` on the daemon reached through"
                        " the ssh runtime `gpu-box`, with a default image and "
                        "GPUs 0 and 1",
                    ),
                    Example(
                        "hmz runtime add ssh gpu-box --replace "
                        "options=Compression=yes workdir=/srv/repo",
                        "change `gpu-box` to pass ssh `Compression=yes` and work in "
                        "/srv/repo, keeping its other fields",
                    ),
                    Example(
                        "hmz runtime add slurm cluster partition=gpu "
                        "account=lab time=04:00:00 fallback=docker:lab",
                        "add a Slurm runtime `cluster` on partition `gpu` that "
                        "falls back to the docker runtime `lab`",
                    ),
                ),
                prints="The one word `Saved`.",
                output=_RUNTIMES,
                methods=("runtimes.drivers", "runtimes.list", "runtimes.set"),
                see=("runtime show", "runtime check", "runtime rm"),
                run=_add,
                several=True,
            ),
            Command(
                "rm",
                "remove one runtime",
                args=(_DRIVER, _NAME),
                examples=(
                    Example(
                        "hmz runtime rm ssh gpu-box",
                        "remove the ssh runtime `gpu-box`",
                    ),
                ),
                prints="The one word `Removed`.",
                output=_RUNTIMES,
                methods=("runtimes.remove",),
                see=("runtime list",),
                run=_remove,
            ),
            Command(
                "check",
                "reach one runtime and print what it has",
                says="Has the runtime's driver check it, as an environment put on "
                "it would be reached, and prints what it has: CPUs, memory, GPUs, "
                "version, and what it is short of.",
                args=(_DRIVER, _NAME),
                examples=(
                    Example(
                        "hmz runtime check ssh gpu-box",
                        "check that the ssh runtime `gpu-box` answers, and print "
                        "what it has",
                    ),
                    Example(
                        "hmz runtime check docker lab --json | jq .gpus",
                        "print the GPUs the docker runtime `lab` reports",
                    ),
                ),
                prints="One line per field of the answer: the field's name, then"
                " its value.",
                output=(
                    Field(
                        "reached",
                        "boolean",
                        "whether the runtime answered: usable, or able to say what it "
                        "has",
                    ),
                    Field(
                        "said",
                        "string",
                        "the line its driver's check said: why it is not usable, "
                        "or what it found",
                    ),
                    Field(
                        "home",
                        "string",
                        "the home directory of the login, where the driver says",
                    ),
                    Field("cpus", "number", "how many CPUs it has"),
                    Field("memory", "integer", "its memory in bytes"),
                    Field("gpus", "list", "its GPUs, by device id"),
                    Field(
                        "usable",
                        "list|null",
                        "the GPUs that answer, where the driver could ask; null "
                        "where it could not",
                    ),
                    Field(
                        "gpu_memory",
                        "integer",
                        "the memory of its smallest GPU in bytes, or 0 where unknown",
                    ),
                    Field(
                        "runtimes",
                        "list",
                        "what a machine may run under, as a docker daemon's OCI "
                        "runtimes, the default first",
                    ),
                    Field(
                        "version",
                        "string",
                        "the version of what answered, as its driver says it",
                    ),
                    Field(
                        "short",
                        "list",
                        "what the runtime was written down as handing out that it"
                        " has not got",
                    ),
                    Field(
                        "nodes",
                        "list",
                        "the host names of a swarm's or a Slurm partition's nodes"
                        " that can be given work",
                    ),
                ),
                exits=(
                    Exit(
                        UNANSWERED,
                        "the controller refused the request, or the runtime did not "
                        "answer and its reason is in `said`",
                    ),
                ),
                methods=("runtimes.check",),
                see=("runtime list", "runtime add"),
                run=_check,
            ),
            Command(
                "discover",
                "list the runtimes a driver finds set up already",
                says="Asks the driver for the runtimes it finds on the daemon's "
                "machine -- for ssh, the hosts of the SSH config -- each as it "
                "would be saved.",
                args=(_DRIVER, _SOURCE),
                examples=(
                    Example(
                        "hmz runtime discover ssh", "list the hosts of the SSH config"
                    ),
                    Example(
                        "hmz runtime discover ssh --source ~/lab/ssh_config --json"
                        " | jq -r '.found[] | select(.saved | not) | .name'",
                        "print the hosts of another SSH config not yet saved",
                    ),
                ),
                prints="One line per runtime found: its name, what it was found "
                "with, and `Saved` where a runtime of its name is written down.",
                output=(
                    Field("found", "list", "every runtime found, in its order"),
                    Field("found[].name", "string", "what it would be saved as"),
                    Field(
                        "found[].config",
                        "object",
                        "its config, as `add` would write it",
                    ),
                    Field(
                        "found[].saved",
                        "boolean",
                        "whether a runtime of that name is already written down",
                    ),
                ),
                methods=("runtimes.discover",),
                see=("runtime import", "runtime drivers"),
                run=_discover,
            ),
            Command(
                "import",
                "save the runtimes a driver finds as runtimes",
                args=(
                    _DRIVER,
                    Arg(
                        ("names",),
                        "the runtimes to import, each by its name or, for ssh, its "
                        "Host, as `hmz runtime discover` prints them; none for all",
                        metavar="NAME",
                        many=True,
                    ),
                    _SOURCE,
                    Arg(
                        ("--update",),
                        "write a runtime imported before again, as the driver finds"
                        " it now; one typed in is left alone",
                    ),
                ),
                examples=(
                    Example(
                        "hmz runtime import ssh gpu-box build-box",
                        "import the hosts `gpu-box` and `build-box` of the SSH "
                        "config as ssh runtimes",
                    ),
                    Example(
                        "hmz runtime import ssh gpu-box --update",
                        "bring the runtime imported from `gpu-box` up to date "
                        "with the SSH config",
                    ),
                ),
                prints="The one word `Imported`.",
                output=_RUNTIMES,
                methods=("runtimes.discover", "runtimes.list", "runtimes.set"),
                see=("runtime discover", "runtime list"),
                run=_import,
                several=True,
            ),
        ),
    ),
)
