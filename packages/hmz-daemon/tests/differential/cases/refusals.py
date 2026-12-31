"""What every method of `openrpc.json` refuses: calls made out of its schema, each wrong in one way.

Nothing asked here can be carried out by an account, a coding agent or another machine: every
name is one that nothing has, and none of what they would need is on PATH.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sides import REPO

from . import case
from .broken import Held, settles

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sides import Side

    from . import Meant

#: What each case asks, by how a method's name begins: the last asks whatever no other does. What a
#: session is refused before it calls anything is held by the cases of `session`.
FAMILIES = {
    "talk": ("epic.", "chat.", "aichan.", "btw."),
    "places": ("env.", "hosts.", "machines.", "runtimes.", "envdrivers.", "harnessdrivers."),
}  # fmt: skip
HELD = ("session.",)

#: What is meant to differ in what each case asks, and what the Rust daemon says there.
_SINCE = {
    r"/calls/\d+/found/epic\.attach/since: (empty|of others)": (
        "REQ-DAEMON-002: a `since` without its epoch and seq is bad params",
        r"-32602 epic\.attach takes since as \{epoch, seq\}\.",
    ),
}
_UNSAID = {
    r"/calls/\d+/found/epic\.unsay/id: empty": (
        "openrpc.json: epic.unsay states no 400",
        r"409 a line id is required",
    ),
}
_READ = {
    r"/calls/\d+/found/files\.write/data: odd": (
        "REQ-DAEMON-002: bytes that are no base64 are bad params",
        r"-32602 data is not base64\.",
    ),
    r"/calls/\d+/found/files\.write/offset: past its minimum": (
        "REQ-DAEMON-002: an offset below 0 is bad params",
        r"-32602 files\.write takes offset as integer from 0\.",
    ),
    r"/calls/\d+/found/flows\.check/flow_env: odd": (
        "openrpc.json: a check refuses with what a start does, which reads flow_env first",
        (
            r"400 -e 'flow_env=no such/': 'no such' is not a driver; "
            "one of apple-container, docker, local, slurm, ssh, swarm"
        ),
    ),
    r"/calls/\d+/found/paths\.list/env: odd": (
        "openrpc.json: `paths.list` refuses with `NotFound` alone",
        (
            r"404 -e 'workspace=no such/\\n/~': expected "
            r"<role>=<driver>\[@<provider>\]\[/<workdir>\]"
        ),
    ),
}

#: A value of each JSON type, given where a parameter is of another.
VALUES: dict[str, object] = {
    "string": "text", "integer": 1, "boolean": True, "object": {"a": 1}, "array": [1],
}  # fmt: skip

#: What a parameter is given where only another is wrong: names that nothing has.
NOBODY: dict[str, object] = {
    "agent": "nobody/none",
    "argv": ["true"],
    "attempt": "attempt-1",
    "bytes": 1,
    "cli": "nobody",
    "cols": 80,
    "digest": "0" * 64,
    "driver": "nobody",
    "env": "nowhere",
    "flow": "nope",
    "hash": "0" * 64,
    "length": 1,
    "offset": 0,
    "path": "gone.txt",
    "paths": ["gone.txt"],
    "pid": 1,
    "rows": 24,
    "size": 1,
    "slot": "",
    "source": "./nope",
    "typed": "./no",
    "url": "./nope",
    "way": "key",
}

#: The same, by method, where that would be carried out: said in every call of it.
OWN: dict[str, dict[str, object]] = {
    "chat.start": {"agent": "nobody/none"},
    "files.create": {"size": 2**31 + 1},
    "files.write": {"data": ""},
    "nous.set": {"name": "no body"},
    "secrets.generate": {"name": "No Body"},
}

#: Parameters said in every call of a method that needs them, though its schema does not say so.
NEEDED = {"epic.attach": ("workspace",)}

#: Calls that end a subscription, or what it is of.
ENDS = ("epic.detach", "epic.quit", "hosts.stop", "hosts.detach")

SCHEMA = json.loads((REPO / "protocol/daemon/openrpc.json").read_text())


def methods(asked: str) -> Iterator[dict[str, Any]]:
    """The methods a case asks."""
    others = tuple(
        one for name, begun in FAMILIES.items() if name != asked for one in begun
    )
    for method in SCHEMA["methods"]:
        name = method["name"]
        if name.startswith((*HELD, *others)):
            continue
        if asked not in FAMILIES or name.startswith(FAMILIES[asked]):
            yield method


def idem(asked: str) -> dict[str, Meant]:
    """What a key too short or too long is refused with, by each method of a case with one."""
    names = [
        re.escape(method["name"])
        for method in methods(asked)
        if any(one["name"] == "idem" for one in method["params"])
    ]
    return {
        rf"/calls/\d+/found/{name}/idem: {how}": (
            "REQ-DAEMON-003: an idem key is of 1 to 64 characters",
            rf"-32602 {name} takes idem as 1 to 64 characters\.",
        )
        for name in names
        for how in ("empty", "long")
    }


def types(schema: dict[str, Any]) -> list[str]:
    """The JSON types a schema allows; none where it says none."""
    said = schema.get("type", [])
    return [said] if isinstance(said, str) else list(said)


def resolved(schema: dict[str, Any]) -> dict[str, Any]:
    named = schema.get("$ref")
    if named is None:
        return schema
    return SCHEMA["components"]["schemas"][named.rsplit("/", 1)[1]]


def stated(schema: dict[str, Any]) -> object:
    """A value of a parameter that says nothing of what it is for."""
    allowed = types(schema)
    return "nobody" if "string" in allowed or not allowed else VALUES[allowed[0]]


def odd(name: str, schema: dict[str, Any]) -> Iterator[tuple[str, object]]:
    """Values of a parameter that are of its type and still wrong, each by what it is."""
    for kind in types(schema):
        match kind:
            case "string":
                yield "empty", ""
                yield "odd", "no such/\n"
                if "maxLength" in schema:
                    yield "long", "x" * (schema["maxLength"] + 1)
                if name in ("workspace", "here", "at", "path", "cwd"):
                    yield "relative", "some/where"
                    yield "gone", "/nowhere/at/all"
            case "integer" | "number":
                for way, bound in (("minimum", -1), ("maximum", 1)):
                    if way in schema:
                        yield f"past its {way}", schema[way] + bound
                yield "vast", 2**63 - 1
                if kind == "integer":
                    yield "a fraction", 1.5
            case "array":
                yield "empty", []
                yield "of others", [1, None]
            case "object":
                yield "empty", {}
                yield "of others", {"unexpected": 1}
    if "type" not in schema:
        yield "text", "none"
        yield "an object", {"unexpected": 1}


def calls(
    method: dict[str, Any], given: dict[str, object]
) -> Iterator[tuple[str, dict[str, object]]]:
    """Every call of a method that is wrong in one way, and how."""
    params = {one["name"]: one for one in method["params"]}
    said = (*OWN.get(method["name"], ()), *NEEDED.get(method["name"], ()))
    base = {
        name: given[name] if name in given else stated(resolved(one["schema"]))
        for name, one in params.items()
        if one.get("required") or name in said
    }
    yield "nobody", base
    yield "unexpected", {**base, "unexpected": 1}
    if base:
        yield "nothing", {}
    for name, one in params.items():
        schema = resolved(one["schema"])
        if len(base) > 1 and name in base:
            yield f"no {name}", {key: base[key] for key in base if key != name}
        allowed = types(schema)
        if allowed:
            wrong = next(
                value
                for kind, value in VALUES.items()
                if kind not in allowed
                and not (kind == "integer" and "number" in allowed)
            )
            yield f"{name}: another type", {**base, name: wrong}
            if "null" not in allowed:
                yield f"{name}: null", {**base, name: None}
        for how, value in odd(name, schema):
            # One is good for a single method.
            only = method["name"] if (name, how) == ("idem", "odd") else ""
            yield f"{name}: {how}", {**base, name: f"{value}{only}" if only else value}


def kept(on: Side) -> dict[str, tuple[int, int]]:
    """Every file and directory of a home but what a daemon runs by, with its size and time."""
    found = {}
    left = [on.config, on.data, on.home, on.project, on.root / "cache"]
    while left:
        with os.scandir(left.pop()) as listed:
            for one in listed:
                if Path(one.path) == on.hosted:
                    continue
                folder = one.is_dir(follow_symlinks=False)
                said = one.stat(follow_symlinks=False)
                found[one.path] = (0, 0) if folder else (said.st_size, said.st_mtime_ns)
                if folder:
                    left.append(Path(one.path))
    return found


def answered(said: dict[str, Any]) -> object:
    """An answer, in as few words as say all of a refusal, and what one that is none is like."""
    if "error" in said:
        error = said["error"]
        text = f"{error['code']} {error['message']}"
        return {"refused": text, "data": error["data"]} if "data" in error else text
    result = said["result"]
    match result:
        case dict():
            return {"answered": sorted(result)}
        case list():
            return {"answered": f"{len(result)} of a list"}
    return {"answered": result}


def asks(on: Side, asked: str) -> None:
    """Makes every call there is of the methods of a case."""
    # What a call changed is told by what is in the home before and after it: the clone of
    # Humanize's own flowverse, which no call asks for, is over by then.
    Held(on, ("git",))
    client = on.start()
    settles(on)
    sub = client.call("epic.attach", workspace=str(on.project), slot="")["sub"]
    everything: dict[str, dict[str, object]] = {}
    for method in methods(asked):
        name = method["name"]
        given = {
            **NOBODY, "workspace": str(on.project), "sub": sub, **OWN.get(name, {}),
        }  # fmt: skip
        if name in ENDS:
            given |= {"sub": "none", "workspace": str(on.root / "gone")}
        before, told = kept(on), {}
        for how, params in calls(method, given):
            result = client.call(name, **params)
            told[how] = answered(on.kept.pop())
            if name == "epic.attach" and "sub" in result:
                client.call("epic.detach", sub=result["sub"])
                on.kept.pop()
            after = kept(on)
            if after != before:
                changed = {at for at, _ in before.items() ^ after.items()}
                told[f"{how}, and changed"] = sorted(changed)
            before = after
        if "sub" in given and any(one["name"] == "sub" for one in method["params"]):
            base = next(calls(method, {**given, "sub": "none"}))[1]
            client.call(name, **base)
            told["no such sub"] = answered(on.kept.pop())
        everything[name] = told
    on.says("refused", everything)


@case(drives=True, differs=idem("talk") | _SINCE | _UNSAID)
def of_talk(on: Side) -> None:
    asks(on, "talk")


@case(drives=True, differs=idem("places"))
def of_places(on: Side) -> None:
    asks(on, "places")


@case(drives=True, differs=idem("rest") | _READ)
def of_the_rest(on: Side) -> None:
    asks(on, "rest")
