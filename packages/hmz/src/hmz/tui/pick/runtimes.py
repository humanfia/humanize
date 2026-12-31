"""The runtimes of the env drivers: as the rows of a form, as a daemon keeps them, and their sheets.

A driver's `Config` read off its JSON Schema as the rows of a form, a runtime as a daemon keeps and
checks it, and the sheets one is made, found, corrected and picked on. The page that lists them is
:mod:`hmz.tui.pick.machines`.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol, cast

from rich.markup import escape
from textual import work
from textual.widgets import Button, Label, OptionList

from hmz.tui.words import t

from .accounts import _CALLED, _CORRECTS
from .calls import _UNREACHED, LOCAL_DAEMON, _rpc
from .form import _STEPS, _WRITES, Form, Question, _listed
from .marks import _DOT, _NO, _TAKES_AWAY, _YES, bad, iffy
from .sheet import (
    _ACT_DETECT,
    _ACT_DONE,
    _ACT_REMOVE,
    _ACT_UNSAVED,
    Action,
    Picks,
    _act,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import ClassVar

    from textual import events
    from textual.app import App

    from hmz.sdk.frontend import MachineRecord

__all__ = [
    "_CHECKS",
    "_WORKDIR",
    "Discovering",
    "Found",
    "Hosts",
    "Machine",
    "Runtiming",
    "_among",
    "_answered",
    "_checked",
    "_drivers_of",
    "_machine_line",
    "_machines_of",
    "_naming",
    "_runtime_of",
    "_sets_runtime",
    "_where",
    "opened_in",
    "provided",
    "read_drivers",
    "read_machines",
]


#: How many of a cluster's nodes a check names before it only counts the rest: a cluster's
#: hundred names are no line anybody reads.
_NAMED_NODES = 8

#: What checking one runtime answers with, on its own menu.
_CHECKS = "checks"

#: What memory is written as on a form: a number and a unit, in docker's units of 1024.
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:([KMGTP])(?:I?B)?|B)", re.IGNORECASE)
_UNITS = "KMGTP"


#: Humanize's own rows of every runtime's form, beside its driver's fields: where an `-e`
#: naming it with no workdir works, and what it falls back to. Neither reaches a driver.
_WORKDIR, _FALLEN_TO = "workdir", "fallback"

#: The fields of a driver's `Config` no form asks: what Humanize says of a runtime itself.
_NOT_ASKED = frozenset({"name", "driver", _WORKDIR, _FALLEN_TO})

#: The row that unfolds the fields a driver marks `advanced`: no field of a `Config` is
#: called so, its names being Python's.
_ADVANCED = "\x1eadvanced"

#: The resources a check measures, by the field of a `Config` that limits each: what
#: detecting writes into a form whose driver has such a field.
_DETECTED = ("cpus", "memory", "gpus")


class _Had(Protocol):
    """What a runtime said it has when it was checked, as `machines.check` answers it."""

    @property
    def reached(self) -> bool: ...
    @property
    def said(self) -> str: ...
    @property
    def home(self) -> str: ...
    @property
    def cpus(self) -> float: ...
    @property
    def memory(self) -> int: ...
    @property
    def gpus(self) -> tuple[str, ...]: ...
    @property
    def usable(self) -> tuple[str, ...] | None: ...
    @property
    def gpu_memory(self) -> int: ...
    @property
    def runtimes(self) -> tuple[str, ...]: ...
    @property
    def version(self) -> str: ...
    @property
    def short(self) -> tuple[str, ...]: ...
    @property
    def nodes(self) -> tuple[str, ...]: ...


def _sized(amount: int, *, exact: bool = False) -> str:
    """Bytes as a row says them and a form takes them back: `64G`, `512M`.

    Whole: the largest unit of a megabyte or more that divides it, else what it comes to in
    whole G -- or M, under one -- rounded down. A daemon's memory is not a round number, and
    one written in rounded up would be more than it has.

    Args:
      amount: The bytes.
      exact: Whether it is to be read back as the very same amount -- a form correcting what
        was saved, which must not change what nobody touched -- in the largest unit that
        divides it, bytes and all.
    """
    for at in range(len(_UNITS), 0 if exact else 1, -1):
        if amount and not amount % 1024**at:
            return f"{amount // 1024**at}{_UNITS[at - 1]}"
    if exact:
        return f"{amount}B"
    for at in (3, 2, 1):
        if amount >= 1024**at:
            return f"{amount // 1024**at}{_UNITS[at - 1]}"
    return str(amount)


def _bytes(said: str) -> int:
    """An amount of memory as a form was given it, in bytes.

    Raises:
      ValueError: For one that is not a number and a unit: a bare number is bytes to docker
        and gigabytes to whoever typed it.
    """
    read = _SIZE.fullmatch(said.strip())
    if read is None:
        raise ValueError(
            t(
                "Memory {said} has to be a number and a unit, like 64G or 512M.",
                said=repr(said),
            )
        )
    unit = read[2] or ""
    return int(float(read[1]) * 1024 ** (_UNITS.index(unit.upper()) + 1 if unit else 0))


def _unique(base: str, taken: frozenset[str]) -> str:
    """A name nothing is called yet: the base, or the base with `-2`, `-3` after it."""
    count = 1
    while (named := base if count == 1 else f"{base}-{count}") in taken:
        count += 1
    return named


def _called_after(where: str, fallback: str) -> str:
    """What a runtime reached at a place is called until somebody says: its first label.

    The place as a driver's first field says it -- a host, `user@host:port`, an endpoint
    such as `ssh://me@box` or `context:lab`, a partition -- less the way it is reached; an
    address is called what it is, and anything a runtime's name cannot hold is a dash.
    """
    host = where.strip()
    way = re.match(r"([A-Za-z][A-Za-z0-9+.-]*):(//)?(.*)", host)
    if way and (
        way[2] or not way[3].isdigit()
    ):  # `ssh://box`, `context:lab`; not `box:22`
        host = way[3]
    host = host.rpartition("@")[2].partition(":")[0].strip().strip("/")
    if not re.fullmatch(r"[\d.]+", host):
        host = host.partition(".")[0]
    return re.sub(r"[^A-Za-z0-9._-]", "-", host).strip("._-") or fallback


# ---------------------------------------------------------------- a driver's Config, as rows

#: The kinds of field a driver's `Config` has, as its JSON Schema says each, and so how
#: each is written on a form: text, a whole number, a number, a switch, one of a few values,
#: a list of words, `KEY=VALUE` pairs, and anything else, which is written as JSON.
_AS_TEXT, _AS_WHOLE, _AS_NUMBER, _AS_SWITCH = "text", "integer", "number", "boolean"
_AS_ONE_OF, _AS_WORDS, _AS_PAIRS, _AS_JSON = "enum", "array", "object", "json"

#: Where one `KEY=VALUE` pair ends and the next begins: a comma before a key and its `=`, and
#: not every comma -- a value may be a list of its own, as `Ciphers=aes128-ctr,aes256-ctr` is.
_PAIR = re.compile(r",\s*(?=[^,=\s]+\s*=)")

#: A role of Sphinx's in a docstring, `:data:` of :data:`X`, which a row says without.
_ROLE = re.compile(r":[a-z]+:`([^`]*)`")


class _Field(NamedTuple):
    """One field of an env driver's `Config`, as the form a runtime of it is made on asks it.

    Read off the JSON Schema `machines.drivers` answers -- its type, its default, whether it
    is required -- and the hints the driver drew it with (`label`, `order`, `secret`, `file`,
    `textarea`), so that a driver nobody here has heard of gets a form for nothing.

    Attributes:
      key: The field, which is also its row's id.
      label: What its row is called: its hint's label, else its title, else its name.
      about: What it is, said quietly beside it: its description, or what the `Config`'s
        docstring says of it under `Attributes:`.
      kind: How it is written: :data:`_AS_TEXT` and the rest.
      default: What it is where nothing is written, or None for a field that has none --
        which is a field the driver requires.
      choices: The values a field of one of a few takes, in its order.
      secret: Whether what is typed is drawn as bullets and never shown back.
      file: Whether it is a path on this machine, finished as it is typed.
      textarea: Whether it is text of many lines.
      required: Whether the driver refuses a runtime without it.
      advanced: Whether it is for rare needs, which a form folds away under `Advanced`.
    """

    key: str
    label: str
    about: str
    kind: str
    default: object = None
    choices: tuple[object, ...] = ()
    secret: bool = False
    file: bool = False
    textarea: bool = False
    required: bool = False
    advanced: bool = False

    @property
    def sized(self) -> bool:
        """Whether it is an amount of memory, which is written as a number and a unit.

        A whole number called `memory`, or `<something>_memory`: bytes, as every driver's
        resources are, which nobody types as bytes.
        """
        return self.kind == _AS_WHOLE and (
            self.key == "memory" or self.key.endswith("_memory")
        )


def _attributes(doc: str) -> dict[str, str]:
    """What a docstring says of each attribute under its `Attributes:`, by the attribute.

    Google's layout, which every `Config` of Humanize's own and its builder's guide use: one
    attribute a line, indented, what is said of it running on over lines indented further.
    """
    said: dict[str, list[str]] = {}
    inside, indent, key = False, -1, ""
    for line in doc.splitlines():
        if line.strip() == "Attributes:":
            inside = True
            continue
        if not inside:
            continue
        if not line.strip():
            continue
        depth = len(line) - len(line.lstrip())
        if depth == 0:
            break
        named = re.match(r"\s*([A-Za-z_]\w*):\s*(.*)", line)
        if named and (indent < 0 or depth == indent):
            indent, key = depth, named[1]
            said[key] = [named[2]]
        elif key and depth > indent:
            said[key].append(line.strip())
    return {key: " ".join(lines) for key, lines in said.items()}


def _sentence(said: str) -> str:
    """The first sentence of what a schema says of a field, as a row says it beside it."""
    said = _ROLE.sub(r"\1", said).replace("`", "")
    # A full stop that ends a sentence, and not the one of `e.g.` or `i.e.`.
    said = re.split(
        r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s", " ".join(said.split()), maxsplit=1
    )[0]
    said = said.rstrip(".")
    return said[:1].lower() + said[1:] if said[1:2].islower() else said


def _resolved(schema: Mapping[str, Any], root: Mapping[str, Any]) -> dict[str, Any]:
    """A field's schema, its `$ref` followed and an optional one taken for what it holds."""
    held: dict[str, Any] = dict(schema)
    for _ in range(8):  # a reference to a reference, as far as anybody nests one
        ref = held.get("$ref")
        if not isinstance(ref, str):
            break
        found = cast(
            "Mapping[str, Any]", root.get("$defs") or root.get("definitions") or {}
        ).get(ref.rpartition("/")[2])
        held.pop("$ref")
        if not isinstance(found, Mapping):
            break
        held = {**cast("Mapping[str, Any]", found), **held}
    for either in ("anyOf", "oneOf"):
        branches: list[Mapping[str, Any]] = [
            cast("Mapping[str, Any]", one)
            for one in cast("Sequence[object]", held.get(either) or ())
            if isinstance(one, Mapping)
        ]
        held_up = [one for one in branches if one.get("type") != "null"]
        if len(held_up) == 1:
            held.pop(either)
            held = {**_resolved(held_up[0], root), **held}
    return held


def _kind_of(field: Mapping[str, Any]) -> str:
    """How a field is written, by what its schema says it holds."""
    if isinstance(field.get("enum"), list):
        return _AS_ONE_OF
    typed = field.get("type")
    if isinstance(typed, list):
        typed = next(
            (one for one in cast("list[object]", typed) if one != "null"), None
        )
    scalar = {_AS_TEXT, "string", _AS_WHOLE, _AS_NUMBER, None}
    if typed == "array":
        items = field.get("items")
        held = (
            cast("Mapping[str, Any]", items).get("type")
            if isinstance(items, Mapping)
            else None
        )
        return _AS_WORDS if held in scalar else _AS_JSON
    if typed == "object":
        more = field.get("additionalProperties", True)
        held = (
            cast("Mapping[str, Any]", more).get("type")
            if isinstance(more, Mapping)
            else None
        )
        return _AS_PAIRS if not field.get("properties") and held in scalar else _AS_JSON
    return {
        "string": _AS_TEXT,
        "integer": _AS_WHOLE,
        "number": _AS_NUMBER,
        "boolean": _AS_SWITCH,
    }.get(str(typed), _AS_JSON)


def _fields(schema: Mapping[str, Any] | None) -> list[_Field]:
    """Every field of a driver's `Config` a form asks, in the order its hints put them.

    Those with an `order` first, by it, then the rest as the `Config` declares them; never
    what is read only -- how it was made -- nor what Humanize says of a runtime itself.

    Args:
      schema: The JSON Schema of the `Config`, as `machines.drivers` answers it, or None for
        a driver whose host could not say.
    """
    if not schema:
        return []
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        return []
    required = set(cast("Sequence[str]", schema.get("required") or ()))
    told = _attributes(str(schema.get("description") or ""))
    ordered: list[tuple[tuple[int, int, int], _Field]] = []
    for at, (key, given) in enumerate(cast("Mapping[str, Any]", properties).items()):
        if key in _NOT_ASKED or not isinstance(given, Mapping):
            continue
        field = _resolved(cast("Mapping[str, Any]", given), schema)
        if field.get("readOnly") or "const" in field:
            continue
        kind = _kind_of(field)
        order = field.get("order")
        # A list or a mapping nobody has to give is an empty one, which pydantic does not
        # write down as a default of a field that has a factory for it.
        optional = key not in required
        empty: object = (
            []
            if kind == _AS_WORDS and optional
            else {}
            if kind == _AS_PAIRS and optional
            else None
        )
        default = field.get("default", empty)
        ordered.append(
            (
                (0, order, at) if isinstance(order, int) else (1, 0, at),
                _Field(
                    key,
                    str(field.get("label") or field.get("title") or key),
                    _sentence(str(field.get("description") or told.get(key, ""))),
                    kind,
                    default,
                    tuple(cast("list[object]", field.get("enum") or ())),
                    secret=field.get("secret") is True,
                    file=field.get("file") is True,
                    textarea=field.get("textarea") is True,
                    advanced=field.get("advanced") is True,
                    required=key in required,
                ),
            )
        )
    return [one for _, one in sorted(ordered, key=lambda each: each[0])]


def _blanks(schema: Mapping[str, Any] | None) -> dict[str, Any]:
    """What a runtime of a driver holds where nothing is written: every default its `Config` has.

    Read only ones among them -- how it was made -- as well: what the forms wrote before they
    were drawn from the schemas, every field of a runtime and not only the ones typed.
    """
    if not schema or not isinstance(schema.get("properties"), Mapping):
        return {}
    blank: dict[str, Any] = {}
    for key, given in cast("Mapping[str, Any]", schema["properties"]).items():
        if key in _NOT_ASKED or not isinstance(given, Mapping):
            continue
        field = _resolved(cast("Mapping[str, Any]", given), schema)
        if "default" in field:
            blank[key] = field["default"]
        elif "const" in field:
            blank[key] = field["const"]
        elif key not in set(cast("Sequence[str]", schema.get("required") or ())):
            kind = _kind_of(field)
            if kind in (_AS_WORDS, _AS_PAIRS):
                blank[key] = [] if kind == _AS_WORDS else {}
    return blank


def _plain(value: object) -> bool:
    """Whether a value is one a row leaves blank: nothing, none, zero, empty."""
    return value is None or (
        value in ("", 0, 0.0, [], {}) and not isinstance(value, bool)
    )


def _typed_as(field: _Field, value: object) -> str:
    """A field's value as its row holds it, to be typed over: what reading it back takes.

    Blank where it is what the field is where nothing is written and that is nothing -- a
    limit of 0, no image -- as each row says `blank for …`: a value somebody set is shown.
    """
    if field.kind == _AS_SWITCH:
        return _YES if value is True else _NO
    if field.kind == _AS_ONE_OF:
        return "" if value is None else str(value)
    if _plain(value) and (field.default is None or _plain(field.default)):
        return ""
    if field.sized and isinstance(value, int):
        return _sized(value, exact=True)
    if field.kind == _AS_NUMBER and isinstance(value, (int, float)):
        return f"{value:g}"
    if field.kind == _AS_WORDS and isinstance(value, list):
        return shlex.join(str(one) for one in cast("list[object]", value))
    if field.kind == _AS_PAIRS and isinstance(value, Mapping):
        return ", ".join(
            f"{key}={one}" for key, one in cast("Mapping[str, object]", value).items()
        )
    if field.kind in (_AS_TEXT, _AS_WHOLE) and isinstance(value, (str, int)):
        return str(value)
    return json.dumps(value)


#: What reading a row back answers for a row nothing is written in whose field has no
#: default: the field left out, for the driver to say it wants it.
_LEFT_OUT = object()


def _wrong_in(field: _Field, why: object) -> ValueError:
    """A row that does not read, said by what it is called."""
    return ValueError(t("{what}: {value}", what=field.label, value=why))


def _pairs_read(field: _Field, said: str) -> dict[str, str]:
    """`KEY=VALUE` pairs as a row has them written, a comma apart.

    Raises:
      ValueError: For one that says no value.
    """
    held: dict[str, str] = {}
    for one in (part.strip() for part in _PAIR.split(said)):
        if not one:
            continue
        key, _, value = one.partition("=") if "=" in one else one.partition(" ")
        if not key.strip() or not value.strip():
            raise _wrong_in(field, t("{said} is not KEY=VALUE.", said=repr(one)))
        held[key.strip()] = value.strip()
    return held


def _read(field: _Field, said: str) -> object:
    """What a row holds, as its field holds it: the value `machines.set` is given.

    Args:
      field: The field.
      said: What the row holds.

    Returns:
      The value; the field's default for a row left blank; or :data:`_LEFT_OUT` for one left
      blank that has none, which the driver then says it wants.

    Raises:
      ValueError: For a row that does not read as its field: a number that is not one.
    """
    if field.kind == _AS_SWITCH:
        return said == _YES
    said = said if field.textarea else said.strip()
    if not said:
        return _LEFT_OUT if field.default is None else field.default
    if field.kind == _AS_ONE_OF:
        return next((one for one in field.choices if str(one) == said), said)
    if field.sized:
        return _bytes(said)
    if field.kind == _AS_WHOLE:
        if not re.fullmatch(r"[+-]?\d+", said):
            raise _wrong_in(field, t("This needs a whole number."))
        return int(said)
    if field.kind == _AS_NUMBER:
        import math

        try:
            value = float(said)
        except ValueError:
            value = math.nan
        if not math.isfinite(value):
            raise _wrong_in(field, t("This needs a number."))
        return value
    if field.kind == _AS_WORDS:
        try:
            words = shlex.split(said)
        except ValueError as why:
            raise _wrong_in(field, why) from None
        # Apart by spaces, as a shell takes words, or by commas, as a list is written.
        return [kept for one in words for kept in one.split(",") if kept]
    if field.kind == _AS_PAIRS:
        return _pairs_read(field, said)
    if field.kind == _AS_JSON:
        try:
            return json.loads(said)
        except ValueError as why:
            raise _wrong_in(field, why) from None
    return said


def _value_said(field: _Field, value: object) -> str:
    """A field's value as a line about its runtime says it: amounts in units, lists by commas."""
    if field.secret:
        return "•" * 8
    if field.kind == _AS_SWITCH:
        return t("Yes") if value is True else t("No")
    if field.sized and isinstance(value, int):
        return _sized(value)
    if field.kind == _AS_NUMBER and isinstance(value, (int, float)):
        return f"{value:g}"
    if isinstance(value, list):
        return ", ".join(str(one) for one in cast("list[object]", value))
    if isinstance(value, Mapping):
        return ", ".join(
            f"{key}={one}" for key, one in cast("Mapping[str, object]", value).items()
        )
    return str(value)


def _machine_line(one: MachineRecord, schema: Mapping[str, Any] | None = None) -> str:
    """What a row says about one runtime: every field of it set to something, by its label.

    In the order its driver's form asks them, each where it says something its driver
    would not have said on its own -- a limit set, an image named -- a secret by bullets and
    never by what it is; then where it works and what it falls back to. A key is named by its
    path and never by what is in it, as everywhere here.

    Args:
      one: The runtime.
      schema: The JSON Schema of its driver's `Config`, or None where it is not known --
        which says each field by its name.
    """
    # Without its driver's schema nothing says which field is a secret: each is said by
    # its name alone, and never by what it holds.
    fields = _fields(schema)
    if not fields:
        return _DOT.join(
            [
                *(key for key in one.config if key not in _NOT_ASKED),
                *(
                    (t("{what}: {value}", what=t("Workdir"), value=one.workdir),)
                    if one.workdir
                    else ()
                ),
            ]
        ) or t("as its driver sets one up where nothing is said")
    said = [
        t("{what}: {value}", what=field.label, value=_value_said(field, value))
        for field in fields
        if field.key in one.config
        and (value := one.config[field.key]) != field.default
        and not _plain(value)
    ]
    if one.workdir:
        said.append(t("{what}: {value}", what=t("Workdir"), value=one.workdir))
    if one.fallback:
        said.append(
            t("{what}: {value}", what=t("Falls back to"), value=", ".join(one.fallback))
        )
    return _DOT.join(said) or t("as its driver sets one up where nothing is said")


def _answered(one: MachineRecord, said: _Had) -> str:
    """What to say once a runtime has been asked what it has, as markup.

    What it has -- its version or its home first, where its driver says either -- and in
    yellow what it was saved as handing out and has not got: a resource it does not have is a
    run refused later, so it is said now. One that places each environment on a node of its
    own -- a swarm, a Slurm partition -- says which of its nodes may take one, what it has
    being all told.
    """
    named = f"{one.driver}/{one.name}"
    if not said.reached:
        return bad(
            escape(t("{name} could not be reached: {why}", name=named, why=said.said))
        )
    lead = (
        f": {one.driver} {said.version}"
        if said.version
        else ": " + t("{what}: {value}", what=t("Home"), value=said.home)
        if said.home
        else ""
    )
    has = (
        f"{_nodes(said.nodes)}; " + t("{has} all told", has=_has(said))
        if said.nodes
        else _has(said)
    )
    line = escape(t("{name} answers", name=named) + f"{lead}; {has}")
    if failed := _failed(said):
        line += "\n" + iffy(escape(failed))
    if said.short:
        line += "\n" + iffy(escape(t("short of: {what}", what="; ".join(said.short))))
    return line


def _nodes(names: Sequence[str]) -> str:
    """The nodes of a cluster that may take an environment, as a line says them: counted."""
    count = t("{n} nodes", n=len(names))
    shown = ", ".join(names[:_NAMED_NODES])
    more = len(names) - _NAMED_NODES
    return f"{count}: {shown}" + (", " + t("{n} more", n=more) if more > 0 else "")


def _naming(one: MachineRecord, gone: MachineRecord, *, reached: bool = False) -> bool:
    """Whether a runtime names another in its config: reached through it, so stranded by it.

    As a docker daemon's endpoint names the ssh host it is on, `ssh:<host>`, or a swarm's
    nodes the saved hosts each is reached through.

    Args:
      one: The runtime.
      gone: The other.
      reached: Whether the other is of a driver that reaches a machine, by whose bare name
        a mapping of one -- a swarm's nodes -- may name it too.
    """
    spelled = f"{gone.driver}:{gone.name}"

    def names(value: object, *, paired: bool = False) -> bool:
        if isinstance(value, str):
            return value == spelled or (paired and reached and value == gone.name)
        if isinstance(value, list):
            return any(names(each) for each in cast("list[object]", value))
        if isinstance(value, Mapping):
            return any(
                names(each, paired=True)
                for each in cast("Mapping[str, object]", value).values()
            )
        return False

    return one != gone and any(names(value) for value in one.config.values())


#: Remember the workspace for local calls. Reaching a socket with a long path
#: can temporarily change the process's working directory.
_OPENED_IN: list[str] = []


def opened_in(workspace: str) -> None:
    """Says which directory this interface was opened in, which its calls name as theirs.

    Args:
      workspace: The directory, as a whole path.
    """
    _OPENED_IN[:] = [workspace]


def _where(daemon: str) -> dict[str, str]:
    """The workspace for local calls, including project driver diagnostics.

    The directory this interface was opened in, where the daemon is this machine's: another
    machine's daemon has no such directory.
    """
    if daemon != LOCAL_DAEMON:
        return {}
    return {"workspace": _OPENED_IN[0] if _OPENED_IN else str(Path.cwd())}


async def _checked(
    daemon: str, one: MachineRecord, *, saved: bool = False
) -> _Had | str:
    """Asks a daemon to reach a runtime, off the loop: what it has, or why asking went wrong.

    Args:
      daemon: The daemon whose machine reaches it, by name.
      one: The runtime.
      saved: Whether it is the one saved under its name, asked for by that name; otherwise
        it is reached as it is described here, and saved nowhere.

    Returns:
      What it has, or -- where asking raised rather than answering, as a daemon not reached
      or a TLS directory under a `~somebody` nobody is does -- why, in words.
    """
    import asyncio

    params: dict[str, Any] = {"driver": one.driver, "name": one.name}
    if not saved:
        params |= _fields_of(one)
    try:
        said = await asyncio.to_thread(
            _rpc, daemon, "machines.check", params | _where(daemon)
        )
    except _UNREACHED as why:
        return t(
            "{name} could not be checked: {why}",
            name=f"{one.driver}/{one.name}",
            why=why,
        )
    return _had_of(said)


def _fields_of(one: MachineRecord) -> dict[str, Any]:
    """What a runtime says besides its driver and its name, as `machines.set` takes it."""
    fields: dict[str, Any] = {
        "config": dict(one.config),
        "workdir": one.workdir,
        "fallback": list(one.fallback),
    }
    if getattr(one, "auto", False):
        fields["auto"] = True
    return fields


def _sets_runtime(daemon: str, one: MachineRecord, *, replace: bool) -> None:
    """Writes one runtime down on a daemon, in place of its own where it replaces it.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was refused, saying why -- its
        driver's `Config` refusing it in its own words among them.
    """
    _rpc(
        daemon,
        "machines.set",
        {
            "driver": one.driver,
            "name": one.name,
            **_fields_of(one),
            "replace": replace,
            **_where(daemon),
        },
        writes=True,
    )


def _runtime_of(said: Mapping[str, Any]) -> MachineRecord | None:
    """One runtime as `machines.list` answers it, or None for one this cannot make out."""
    from hmz.sdk.frontend import MachineRecord

    given = said.get("config")
    try:
        return MachineRecord(
            driver=str(said.get("driver") or ""),
            name=str(said.get("name") or ""),
            config=dict(cast("Mapping[str, Any]", given))
            if isinstance(given, Mapping)
            else {},
            workdir=str(said.get("workdir") or ""),
            fallback=tuple(
                str(one) for one in cast("Sequence[object]", said.get("fallback") or ())
            ),
            auto=said.get("auto") is True,
        )
    except ValueError:
        return None


def _machines_of(daemon: str) -> list[MachineRecord]:
    """Every machine a daemon has, as `machines.list` answers them.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached, saying why.
    """
    listed = _rpc(daemon, "machines.list")
    return [
        one for each in listed["machines"] if (one := _runtime_of(each)) is not None
    ]


def _drivers_of(daemon: str) -> dict[str, dict[str, Any]]:
    """Every env driver a machine may be written for on a daemon, by its id.

    As `machines.drivers` describes each: its name and what it is, where it was found, the
    JSON Schema of its `Config`, whether it discovers machines or reaches one nobody saved,
    and why its host could not be asked where it could not.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached, saying why.
    """
    listed = _rpc(daemon, "machines.drivers", _where(daemon))
    found: dict[str, dict[str, Any]] = {}
    for one in listed.get("env_drivers") or ():
        if isinstance(one, Mapping):
            held = dict(cast("Mapping[str, Any]", one))
            if held.get("id"):
                found[str(held["id"])] = held
    return found


async def read_machines(daemon: str) -> list[MachineRecord] | None:
    """Every runtime a daemon has, read off the loop, or None where it was not reached.

    What a role's machine is chosen out of, which is read once as its sheet opens: a daemon
    that does not answer has nothing to choose from, and says why when it is asked to save.

    Args:
      daemon: The daemon, by name.
    """
    import asyncio

    try:
        return await asyncio.to_thread(_machines_of, daemon)
    except _UNREACHED:
        return None


async def read_drivers(daemon: str) -> dict[str, dict[str, Any]]:
    """Every env driver a runtime may be written for on a daemon, read off the loop.

    Nothing where the daemon was not reached: a role is then placed on what `-e` is written
    as, which that daemon reads as a start is checked.

    Args:
      daemon: The daemon, by name.
    """
    import asyncio

    try:
        return await asyncio.to_thread(_drivers_of, daemon)
    except _UNREACHED:
        return {}


def _among(
    saved: Sequence[MachineRecord], driver: str, name: str
) -> MachineRecord | None:
    """The runtime of a driver saved under a name, of those a daemon has, or None."""
    return next(
        (one for one in saved if one.driver == driver and one.name == name), None
    )


def _failed(said: _Had) -> str:
    """How many of the GPUs a runtime lists answer, where one does not, or "".

    A GPU the driver is bound to but that has failed since the daemon's CDI specs were written
    is listed still, and no container is handed it: said beside what it lists, so that what
    it lists is not taken for what a run may have.
    """
    if said.usable is None or len(said.usable) >= len(said.gpus):
        return ""
    gone = [one for one in said.gpus if one not in said.usable]
    return t(
        "{usable} of {total} GPUs answer; {gone} does not.",
        usable=len(said.usable),
        total=len(said.gpus),
        gone=", ".join(gone),
    )


def _has(said: _Had) -> str:
    """What a runtime said it has, as one line: its CPUs, memory, GPUs and OCI runtimes."""
    has = [t("{n} CPUs", n=f"{said.cpus:g}"), _sized(said.memory)]
    if said.gpus:
        gpus = t("{what}: {value}", what=t("GPUs"), value=", ".join(said.gpus))
        has.append(
            t("{gpus}, {size} each", gpus=gpus, size=_sized(said.gpu_memory))
            if said.gpu_memory
            else gpus
        )
    runs = (
        "; "
        + t("{what}: {value}", what=t("OCI runtimes"), value=", ".join(said.runtimes))
        if said.runtimes
        else ""
    )
    return f"{', '.join(has)}{runs}"


def _had_of(said: Mapping[str, Any]) -> _Had:
    """What `machines.check` answered, as a check made here answers it."""
    from types import SimpleNamespace

    def listed(key: str) -> tuple[str, ...]:
        return tuple(str(one) for one in said.get(key) or ())

    usable = said.get("usable")
    return cast(
        "_Had",
        SimpleNamespace(
            reached=bool(said.get("reached")),
            said=str(said.get("said") or ""),
            home=str(said.get("home") or ""),
            cpus=float(said.get("cpus") or 0),
            memory=int(said.get("memory") or 0),
            gpus=listed("gpus"),
            usable=None if usable is None else listed("usable"),
            gpu_memory=int(said.get("gpu_memory") or 0),
            runtimes=listed("runtimes"),
            version=str(said.get("version") or ""),
            short=listed("short"),
            nodes=listed("nodes"),
        ),
    )


def _fallback_row() -> Question:
    """The row a runtime's fallback list is written on, which every form asks last."""
    return Question(
        _FALLEN_TO,
        t("Falls back to"),
        t(
            "the runtimes tried in order where this one cannot "
            "be used, as docker:box, ssh:gpu2"
        ),
    )


async def provided(
    host: App[None],
    daemon: str,
    described: Mapping[str, Any],
    saved: Sequence[MachineRecord],
) -> MachineRecord | None:
    """Asks for a runtime on the form its driver's schema draws, which saves it on a daemon.

    Here rather than beside either place that asks: the runtimes page of `/settings`,
    and the list a role's machine is chosen from on `/flow` -- which is where somebody finds
    out the one they want is not saved yet.

    Args:
      host: The interface, which the form is pushed onto.
      daemon: The daemon it is saved on, by name.
      described: Its driver, as `machines.drivers` describes it.
      saved: Every runtime the daemon has.

    Returns:
      The runtime, saved -- or None for a form walked out of.
    """
    return await host.push_screen_wait(Runtiming(described, daemon=daemon, saved=saved))


class Runtiming(Form["MachineRecord"]):
    """A runtime of any env driver, on the form its `Config`'s JSON Schema draws.

    A row per field the driver asks, in the order its hints put them -- written, picked
    from on and off or from a field's few values, a path finished as it is typed, a secret
    drawn as bullets -- each called and said as the driver draws it; the name a runtime is
    saved under after the first of them, which it follows until somebody types over it; and
    Humanize's own last, where it works and what it falls back to. What the rows come to is
    checked by the driver's own `Config` as it is saved, and what that refuses is said here,
    in its words, with the form still up to correct it. A driver whose runtimes have CPUs,
    memory or GPUs to limit has `detect`, which asks the runtime as it is written so far and
    writes what it has in, for somebody to type less over.

    Correcting one asks the same less the name it is saved under; what no row asks of it --
    how it was made, a field this form leaves alone -- is kept as it was.
    """

    def __init__(
        self,
        described: Mapping[str, Any],
        one: MachineRecord | None = None,
        *,
        daemon: str,
        saved: Sequence[MachineRecord] = (),
    ) -> None:
        """Initializes the form on a runtime, or on nothing for one being added.

        Args:
          described: Its driver, as `machines.drivers` describes it.
          one: The runtime being corrected, or None to add one.
          daemon: The daemon it is saved on, by name, which checks what it is given.
          saved: Every runtime that daemon has.
        """
        super().__init__()
        self._driver = str(described.get("id") or "")
        self._named = str(described.get("name") or self._driver)
        self._about = str(described.get("description") or "")
        schema = cast("Mapping[str, Any] | None", described.get("schema"))
        self._asks = _fields(schema)
        self._of = {field.key: field for field in self._asks}
        self._one = one
        self._daemon = daemon
        self._saved = tuple(saved)
        self._taken = frozenset(
            each.name for each in saved if each.driver == self._driver
        )
        #: What a runtime of it holds before anything is typed, and what one corrected holds
        #: that no row asks: what is saved besides the rows.
        self._base = dict(one.config) if one is not None else _blanks(schema)
        #: What each row of one corrected held as the form opened, by the row: one that still
        #: does was touched by nobody. Empty for one being added.
        self._as_saved: dict[str, str] = {}
        #: What to say under the form, as markup: what detecting found, or that it is asking.
        self._noted = ""
        self._busy = False
        #: Why its host could not say what one is made of, which is said instead of a form.
        self._error = str(described.get("error") or "")
        self._typed_in = {
            field.key: _typed_as(field, self._base.get(field.key, field.default))
            for field in self._asks
        }
        # Folded away unless one of them already says something its driver would not.
        if any(field.advanced for field in self._asks):
            self._typed_in[_ADVANCED] = (
                _YES
                if any(
                    field.advanced
                    and field.key in self._base
                    and self._base[field.key] != field.default
                    and not _plain(self._base[field.key])
                    for field in self._asks
                )
                else _NO
            )
        if one is None:
            # What a field holds where nothing is written, written in as the form's guess:
            # the first letter typed into one replaces it rather than lands after it.
            self._fresh |= {
                field.key
                for field in self._asks
                if self._typed_in.get(field.key)
                and field.kind not in (_AS_SWITCH, _AS_ONE_OF)
            }
            self._names()
            return
        self._typed_in |= {
            _WORKDIR: one.workdir,
            _FALLEN_TO: ", ".join(one.fallback),
        }
        self._as_saved = dict(self._typed_in)

    @property
    def _first(self) -> _Field | None:
        """The field the name follows: the first the form asks, where it is text said openly."""
        first = self._asks[0] if self._asks else None
        if first is None or first.kind != _AS_TEXT or first.secret:
            return None
        return first

    def _names(self) -> None:
        """Calls it after its first field, until somebody has typed a name of their own."""
        if self._one is not None:
            return
        if self._typed_in.get(_CALLED) and _CALLED not in self._fresh:
            return
        first = self._first
        self._typed_in[_CALLED] = _unique(
            _called_after(
                self._typed_in.get(first.key, "") if first else "", self._driver
            ),
            self._taken,
        )
        self._fresh.add(_CALLED)

    def _question(self, field: _Field) -> Question:
        """The row a field is asked on."""
        return Question(
            field.key,
            field.label,
            field.about,
            _STEPS if field.kind in (_AS_SWITCH, _AS_ONE_OF) else _WRITES,
            secret=field.secret,
            needed=field.required
            and field.default is None
            and not self._typed_in.get(field.key, "").strip(),
            path=field.file,
        )

    def asked(self) -> list[Question]:
        """The first field, the name, the rest, `Advanced` and its, and Humanize's own last."""
        rows = [self._question(field) for field in self._asks if not field.advanced]
        folded = [field for field in self._asks if field.advanced]
        if folded:
            rows.append(
                Question(
                    _ADVANCED,
                    t("Advanced"),
                    t(
                        "the fields a driver keeps for rare needs; shown once any is set"
                    ),
                    _STEPS,
                )
            )
            if self._typed_in.get(_ADVANCED) == _YES:
                rows.extend(self._question(field) for field in folded)
        if self._one is None:
            rows.insert(
                1 if self._first is not None else 0,
                Question(
                    _CALLED,
                    t("Name"),
                    t("the name a runtime is given, which -e and /flow name it by"),
                    needed=not self._typed_in.get(_CALLED, "").strip(),
                ),
            )
        return [
            *rows,
            Question(
                _WORKDIR,
                t("Workdir"),
                t("the working directory where -e names none"),
            ),
            _fallback_row(),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off for a switch, and a field's few values for one of them."""
        if held == _ADVANCED:
            return (_YES, _NO)
        field = self._of.get(held)
        if field is None:
            return ()
        if field.kind == _AS_SWITCH:
            return (_YES, _NO)
        return [str(one) for one in field.choices] if field.kind == _AS_ONE_OF else ()

    def lines(self, held: str) -> bool:
        """Whether a row takes text of many lines: a field the driver draws as a box of them.

        Args:
          held: The row.
        """
        field = self._of.get(held)
        return field is not None and field.textarea

    def dropped(self, row: str, picked: str) -> None:
        """Holds the value picked, which is what somebody said though the row says no other.

        A switch nobody set is drawn as off: off picked on it is off, and not left unset.

        Args:
          row: The row, by id.
          picked: The value.
        """
        self._as_saved.pop(row, None)
        super().dropped(row, picked)

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter, and calls it after its first field as that is typed.

        Args:
          row: The question, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        taken = super().writes(row, event)
        first = self._first
        if taken and first is not None and row == first.key:
            self._names()
        return taken

    def edited(self) -> None:
        """Takes a row kept, pasted into or walked off, which the name may follow."""
        super().edited()
        self._names()

    def _detects(self) -> bool:
        """Whether its driver's runtimes have something detecting writes in: CPUs and so on."""
        return any(key in self._of for key in _DETECTED)

    def beside(self) -> list[Action]:
        """Asking the runtime what it has, where there is a field that limits it."""
        if not self._detects():
            return []
        return [
            Action(
                _ACT_DETECT,
                t("Detect"),
                t("asks the host what resources it has, and fills them in"),
                self._detecting,
            )
        ]

    def _made(self, *, probe: bool = False) -> MachineRecord:
        """The runtime the rows come to, checked as far as this side can and saved nowhere.

        Args:
          probe: Whether it is only to be asked what it has: under its driver's name where
            it has none yet, and with nothing set of what detecting writes in, which is what
            it is asked for.

        Raises:
          ValueError: For a row that does not read, or a name, workdir or fallback list no
            runtime can have.
        """
        from hmz.sdk.frontend import MachineRecord

        typed = self._typed_in
        config = dict(self._base)
        for field in self._asks:
            if probe and field.key in _DETECTED:
                config.pop(field.key, None)
                continue
            said = typed.get(field.key, "")
            if said == self._as_saved.get(field.key):
                continue  # as it was saved, which not every row can be read back as
            value = _read(field, said)
            if field.key not in config and value == field.default:
                continue  # left as it was saved: without it, as its driver's default
            if value is _LEFT_OUT:
                config.pop(field.key, None)
            else:
                config[field.key] = value
        name = (
            self._one.name
            if self._one is not None
            else typed.get(_CALLED, "").strip() or (self._driver if probe else "")
        )
        if not name:
            raise ValueError(t("{what} still has to be filled in.", what=t("Name")))
        return MachineRecord(
            driver=self._driver,
            name=name,
            config=config,
            workdir="" if probe else typed.get(_WORKDIR, "").strip(),
            fallback=() if probe else tuple(_listed(typed.get(_FALLEN_TO, ""))),
            # No row asks it, so it is kept as it was.
            auto=self._one is not None and self._one.auto,
        )

    @work(exclusive=True)
    async def _detecting(self) -> None:
        """Asks the runtime what it has, off the loop, and writes it in to be typed over.

        Written in as what the form guessed, so the first letter typed into one replaces it:
        what somebody wants is usually less than all of it, and now they can see how much all
        of it is.
        """
        if self._busy:
            return
        try:
            probe = self._made(probe=True)
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        self._busy, self._wrong = True, ""
        self._noted = t("detecting resources on {name}…", name=escape(probe.name))
        self._fill()
        said = await _checked(self._daemon, probe)
        self._busy, self._noted = False, ""
        if isinstance(said, str) or not said.reached:
            self._wrong = (
                said
                if isinstance(said, str)
                else t(
                    "{name} could not be reached: {why}",
                    name=f"{probe.driver}/{probe.name}",
                    why=said.said,
                )
            )
            self._fill()
            return
        # The GPUs that answer, where it could say: a GPU listed but failed is one no
        # container is handed, and one saved to be handed out is one a check says lacks.
        found = {
            "cpus": f"{said.cpus:g}" if said.cpus else "",
            "memory": _sized(said.memory) if said.memory else "",
            "gpus": shlex.join(said.gpus if said.usable is None else said.usable),
        }
        for key, value in found.items():
            if key in self._of and value:
                self._typed_in[key] = value
                self._fresh.add(key)
        failed = _failed(said)
        self._noted = escape(t("detected {has}; filled in", has=_has(said))) + (
            f"\n{iffy(escape(failed))}" if failed else ""
        )
        self.changed()
        self._fill()
        # On the first of them, for the typing over, from the button that asked. Moved now
        # rather than by `focus`, which leaves it to a message after this: what detecting
        # wrote in and where the focus is are one change, never seen one without the other.
        rows = [one.held for one in self._now or []]
        first = next((key for key in rows if key in found and key in self._fresh), None)
        if first is not None:
            listing = self.query_one("#choices", OptionList)
            listing.highlighted = rows.index(first)
            self.set_focus(listing)
            self._fill()

    def kept(self, row: str) -> None:
        """Moves on to the next of what detecting wrote in, while there is one to type over.

        Args:
          row: The row, by id.
        """
        rows = [one.held for one in self.asked()]
        if row in _DETECTED and row in rows:
            onward = [
                at
                for at, held in enumerate(rows)
                if at > rows.index(row) and held in _DETECTED and held in self._fresh
            ]
            if onward:
                self.query_one("#choices", OptionList).highlighted = onward[0]
                return
        super().kept(row)

    def note(self) -> str:
        """What detecting found, that it is asking, or that it is being saved."""
        return self._noted

    def done_about(self) -> str:
        """What answering it does: saves it, and asks it what it has."""
        name = self._one.name if self._one else self._typed_in.get(_CALLED, "").strip()
        named = f"{self._driver}/{name}"
        does = (
            t("updates the runtime {name}", name=named)
            if self._one
            else t("adds the runtime {name}", name=named)
        )
        return does + _DOT + t("checks its resources")

    def _ask(self) -> None:
        """Says what is being added or corrected, and puts the questions up."""
        self.query_one("#asked", Label).update(
            t("Edit {name}", name=escape(f"{self._driver}/{self._one.name}"))
            if self._one
            else f"{t('New runtime')}{_DOT}{escape(self._named)}"
        )
        self.query_one("#about", Label).update(escape(self._about))
        if self._error:
            self._wrong = self._error
        self._fill()

    def action_done(self) -> None:
        """Saves it on the daemon, once everything said of it reads and its driver takes it."""
        if self._busy:
            return
        name = (
            self._one.name
            if self._one is not None
            else self._typed_in.get(_CALLED, "").strip()
        )
        if self._one is None and _among(self._saved, self._driver, name) is not None:
            self._wrong = t(
                "A runtime {name} is there already; edit it from "
                "its row, or pick another name.",
                name=f"{self._driver}/{name}",
            )
            self._fill()
            return
        try:
            made = self._made()
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        if made == self._one:
            self.dismiss(None)  # nothing changed, so nothing to save or to ask again
            return
        self._saves(made)

    @work(exclusive=True)
    async def _saves(self, made: MachineRecord) -> None:
        """Writes it down on the daemon, off the loop, and answers with it once it is.

        What its driver's `Config` refuses is said on the form, which stays up to be
        corrected: the driver's words are the only ones that know what it wants.

        Args:
          made: The runtime.
        """
        import asyncio

        self._busy, self._wrong, self._noted = True, "", t("Saving…")
        self._fill()
        try:
            await asyncio.to_thread(
                _sets_runtime, self._daemon, made, replace=self._one is not None
            )
        except _UNREACHED as why:
            self._wrong = str(why)
            return
        finally:
            self._busy, self._noted = False, ""
            if self._wrong:
                self._fill()
        self.dismiss(made)


class Found(NamedTuple):
    """The runtimes a driver found to save, as the form they are switched on in answers.

    Attributes:
      driver: The driver.
      source: Where it looked, as it was told, or "" for where it looks by default.
      chosen: Each one switched on, as `machines.discover` found it -- its `name` and its
        `config` -- with whether it is saved over one of its name already.
      left: The names of the ones switched off.
    """

    driver: str
    source: str
    chosen: tuple[tuple[Mapping[str, Any], bool], ...] = ()
    left: tuple[str, ...] = ()


#: The row a discovery is told where to look on, and what each runtime's switch is put up
#: under, in front of its name.
_SOURCE = "source"
_FOUND = "found:"


class Discovering(Form[Found]):
    """What an env driver finds set up on the daemon's machine, each switched on or off.

    Any driver that discovers, as `machines.discover` asks it: ssh the hosts of an ssh
    config, read as `ssh` reads them. Each is switched on unless a runtime of its name is
    saved already, so bringing in what is new is the one row; one an earlier import saved is
    saved again where it is switched on, and one somebody added by hand is never written
    over. The first row is where the driver looks -- an ssh config of that machine's -- blank
    for where it looks by default; nothing here writes there.
    """

    def __init__(
        self, daemon: str, described: Mapping[str, Any], saved: Sequence[MachineRecord]
    ) -> None:
        """Initializes the form on where the driver looks by default, read once it is up.

        Args:
          daemon: The daemon they are saved on, by name, whose machine the driver looks on.
          described: The driver, as `machines.drivers` describes it.
          saved: The runtimes saved on it already.
        """
        super().__init__()
        self._daemon = daemon
        self._driver = str(described.get("id") or "")
        self._named = str(described.get("name") or self._driver)
        self._schema = cast("Mapping[str, Any] | None", described.get("schema"))
        self._typed_in = {_SOURCE: ""}
        self._found: list[Mapping[str, Any]] = []
        #: Where it last looked, as the row said it, or None before it did.
        self._read: str | None = None
        self._reading = False
        #: The runtimes of the driver saved already, by name: what an import writes over.
        self._saved = {one.name: one for one in saved if one.driver == self._driver}
        #: Why one starts switched off, by its name, for the ones that do.
        self._off: dict[str, str] = {}

    def _source(self) -> str:
        """Where to look, as the driver is told it: a path here made whole for this daemon."""
        said = self._typed_in.get(_SOURCE, "").strip()
        if (
            said
            and self._daemon == LOCAL_DAEMON
            and not said.startswith("~")
            and os.path.exists(said)  # noqa: PTH110 -- `Path` raises on 3.13
        ):
            # Typed in this terminal, where a relative path is under its directory: the
            # daemon reading it was started somewhere else.
            return str(Path(said).absolute())
        return said

    def _standing(self, found: Sequence[Mapping[str, Any]]) -> dict[str, str]:
        """Why each one that starts switched off does, by its name.

        One saved under its name already, by an import or by hand.
        """
        from hmz.sdk.frontend import IMPORTED

        off: dict[str, str] = {}
        for one in found:
            name = str(one.get("name") or "")
            saved = self._saved.get(name)
            if not name:
                off[name] = t("That name is not allowed.")
            elif saved is not None and saved.made != IMPORTED:
                off[name] = t(
                    "a runtime added by hand is saved as {name} already", name=name
                )
            elif saved is not None:
                off[name] = t("Imported")
        return off

    def _discovered(self) -> list[Mapping[str, Any]]:
        """What the driver finds where the first row says, as the daemon's machine has it.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not look, saying why.
        """
        source = self._source()
        listed = _rpc(
            self._daemon,
            "machines.discover",
            {
                "driver": self._driver,
                **({"source": source} if source else {}),
                **_where(self._daemon),
            },
        )
        return [
            cast("Mapping[str, Any]", one)
            for one in listed.get("found") or ()
            if isinstance(one, Mapping)
        ]

    def _on(self, name: str) -> bool:
        """Whether one is switched on to be imported."""
        return self._typed_in.get(f"{_FOUND}{name}") == _YES

    def _about(self, one: Mapping[str, Any]) -> str:
        """What one's row says: what it would be saved as, and why it is off where it is."""
        name = str(one.get("name") or "")
        made = _runtime_of({"driver": self._driver, "name": name, **one})
        said = [
            *((_machine_line(made, self._schema),) if made is not None else ()),
            *((self._off[name],) if name in self._off else ()),
        ]
        return _DOT.join(said)

    def asked(self) -> list[Question]:
        """Where to look, and a switch per runtime found there."""
        return [
            Question(
                _SOURCE,
                t("Source"),
                t("where the driver looks; blank for where it looks by default"),
                path=True,
            ),
            *(
                Question(
                    f"{_FOUND}{one.get('name') or ''}",
                    str(one.get("name") or ""),
                    self._about(one),
                    _STEPS,
                )
                for one in self._found
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off, for one found."""
        return (_YES, _NO) if held.startswith(_FOUND) else ()

    def note(self) -> str:
        """That it is looking, or that it found nothing."""
        if self._reading:
            return t(
                "Reading {name}…",
                name=escape(self._typed_in.get(_SOURCE, "") or self._named),
            )
        if self._read is not None and not self._found and not self._wrong:
            return t("Nothing found.")
        return ""

    def done_about(self) -> str:
        """What answering it does: which runtimes it saves."""
        on = [
            str(one.get("name"))
            for one in self._found
            if self._on(str(one.get("name")))
        ]
        if not on:
            return t("imports nothing until one is ticked")
        # Three by name, which a row has room for, and a count past that.
        return (
            t("imports {names}", names=", ".join(on))
            if len(on) <= 3  # noqa: PLR2004
            else t("imports {n} runtimes", n=len(on))
        )

    def edited(self) -> None:
        """Looks again once where the first row says to look has changed."""
        super().edited()
        if self._typed_in.get(_SOURCE, "").strip() != self._read:
            self._reads()

    def _ask(self) -> None:
        """Says what an import is, puts the form up, and looks."""
        self.query_one("#asked", Label).update(
            f"{t('Import')}{_DOT}{escape(self._named)}"
        )
        self.query_one("#about", Label).update(
            t(
                "Runtimes the driver finds set up on the daemon's machine. "
                "Each is saved under its name; where it was found is never written."
            )
        )
        self._fill()
        self._reads()

    @work(exclusive=True)
    async def _reads(self) -> None:
        """Asks the driver what it finds, off the loop, and lands on the row that imports.

        Exclusive, so that a source typed while another is being read is the one read.
        """
        import asyncio

        said = self._typed_in.get(_SOURCE, "").strip()
        self._reading, self._wrong = True, ""
        self._fill()
        try:
            found = await asyncio.to_thread(self._discovered)
        except _UNREACHED as why:  # no such file, or a driver that failed looking
            found, self._wrong = [], f"{said or self._named}: {why}"
        # One a name apiece, the first found under it: two would be saved over each other.
        named: dict[str, Mapping[str, Any]] = {}
        for one in found:
            named.setdefault(str(one.get("name") or ""), one)
        found = list(named.values())
        self._reading, self._read, self._found = False, said, found
        self._off = self._standing(found)
        for one in found:
            name = str(one.get("name") or "")
            self._typed_in.setdefault(
                f"{_FOUND}{name}", _NO if name in self._off else _YES
            )
        self._fill()
        if any(self._on(str(one.get("name"))) for one in found):
            # On the button that imports them, now that there is something to import.
            self.set_focus(self.query_one(f"#{_act(_ACT_DONE)}", Button))

    def action_done(self) -> None:
        """Answers with the ones switched on, once there are any and none is by hand."""
        from hmz.sdk.frontend import IMPORTED

        on = [one for one in self._found if self._on(str(one.get("name")))]
        if self._reading:
            self._wrong = t("Reading {name}…", name=self._named)
        elif not on:
            self._wrong = t("Tick one to import.")
        else:
            mine = next(
                (
                    name
                    for one in on
                    if (saved := self._saved.get(name := str(one.get("name"))))
                    is not None
                    and saved.made != IMPORTED
                ),
                None,
            )
            if mine is not None:
                self._wrong = t(
                    "a runtime added by hand is saved as {name} already", name=mine
                )
        if self._wrong:
            self._fill()
            return
        self.dismiss(
            Found(
                self._driver,
                self._source(),
                tuple((one, str(one.get("name")) in self._saved) for one in on),
                tuple(
                    str(one.get("name"))
                    for one in self._found
                    if not self._on(str(one.get("name")))
                ),
            )
        )


class Machine(Picks):
    """What to do with one runtime: correct it, check it, or take it away.

    Its own menu, as an account's is: questions about the one under the cursor, and taking it
    away the button under them. Each happens at once -- checking one asks its driver to
    reach it, one corrected is checked as it lands, and one taken away is gone; a run already
    on it keeps what it read as it started.
    """

    SEARCHES: ClassVar = False

    def __init__(
        self, one: MachineRecord, schema: Mapping[str, Any] | None = None
    ) -> None:
        """Asks about one runtime.

        Args:
          one: The runtime.
          schema: The JSON Schema of its driver's `Config`, which its line is said by.
        """
        super().__init__()
        self._one = one
        self.asked = escape(f"{one.driver}/{one.name}")
        self.about = escape(_machine_line(one, schema))

    def rows(self) -> list[tuple[str, str, str]]:
        """Correcting it, and checking it."""
        return [
            (_CORRECTS, t("Edit"), t("changes what is saved of the runtime")),
            (
                _CHECKS,
                t("Check"),
                t("asks the runtime what it has, against what it may hand out"),
            ),
        ]

    def actions(self) -> list[Action]:
        """Taking it away, which happens at once."""
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this runtime at once"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]


class Hosts(Picks):
    """Which saved runtime of one driver a role's machine is -- or one more, added here.

    The runtimes saved on the runtimes page of `/settings`, each with what reaches it.
    Adding one is the button under them, on the form that page opens, and it comes back
    chosen. For a role on a driver that reaches a machine nobody saved -- ssh -- such a one
    is a button as well: `-e` takes it in brackets, and saving one under a name is a
    convenience rather than a condition. It comes back in its brackets, which is how `-e`
    tells it from a name saved.
    """

    def __init__(
        self,
        driver: str,
        current: str = "",
        *,
        daemon: str,
        saved: Sequence[MachineRecord],
        described: Mapping[str, Mapping[str, Any]],
    ) -> None:
        """Initializes the choosing.

        Args:
          driver: The driver whose runtimes these are.
          current: The one chosen now, which the tick goes against.
          daemon: The daemon they are saved on, by name, where one added is saved.
          saved: Every runtime that daemon has.
          described: Every driver a runtime may be written for there, by its id.
        """
        super().__init__(current)
        self._driver = driver
        self._described = described.get(driver) or {}
        self._unsaved = self._described.get("addresses") is True
        self._daemon = daemon
        self._saved = tuple(saved)
        self._said = ""
        self.adds = t("Add runtime") if self._described else ""
        self.asked = t("Choose {what}", what=str(self._described.get("name") or driver))
        self.about = t(
            "Saved on the Runtimes page of /settings; a "
            "runtime added here is saved there."
        )

    def crumb(self) -> str:
        """What the form one is added on was opened from."""
        return t("Runtime")

    def rows(self) -> list[tuple[str, str, str]]:
        """Every runtime of the driver saved here, each with what reaches it."""
        schema = cast("Mapping[str, Any] | None", self._described.get("schema"))
        return [
            (one.name, one.name, _machine_line(one, schema))
            for one in self._saved
            if one.driver == self._driver
        ]

    def actions(self) -> list[Action]:
        """Adding one, naming one nobody saved, and searching."""
        made = super().actions()
        if self._unsaved:
            made.insert(
                1 if self.adds else 0,
                Action(
                    _ACT_UNSAVED,
                    t("Other host…"),
                    t("names a machine nobody saved, as the driver reaches one"),
                    self._types,
                ),
            )
        return made

    def nothing(self) -> str:
        """What came of adding one, or that there is none saved yet."""
        if self._said:
            return self._said
        return "" if self._rows else t("No other runtime yet.")

    def added(self) -> None:
        """Adds one, which is then the one chosen."""
        self._new()

    @work
    async def _new(self) -> None:
        """Adds a runtime of this driver without leaving the question, and chooses it."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            one = await provided(showing, self._daemon, self._described, self._saved)
        finally:
            self.opened()
        if one is not None:
            self.dismiss(one.name)

    @work
    async def _types(self) -> None:
        """Asks which machine, and answers with it as it was typed, in brackets."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        saved = any(one[0] == self._current for one in self._rows or [])
        host = self._current.removeprefix("[").removesuffix("]")
        try:
            said = await showing.push_screen_wait(Unsaved("" if saved else host))
        finally:
            self.opened()
        if said:
            self.dismiss(f"[{said}]")


#: The row the address of a machine nobody saved is written on.
_ADDRESS = "address"


class Unsaved(Form[str]):
    """A machine nobody saved, named as its driver reaches one: for one role, and nowhere else."""

    def __init__(self, host: str = "") -> None:
        """Initializes the form on a machine already named, or on none.

        Args:
          host: The one named now, or "".
        """
        super().__init__()
        self._typed_in = {_ADDRESS: host}

    def asked(self) -> list[Question]:
        """The machine."""
        return [
            Question(
                _ADDRESS,
                t("Host"),
                t("the host, as [user@]host[:port], or an alias of your ssh config"),
                needed=not self._typed_in.get(_ADDRESS, "").strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("puts the role on this host without saving it")

    def _ask(self) -> None:
        """Says what a machine not saved is."""
        self.query_one("#asked", Label).update(t("Other host"))
        self.query_one("#about", Label).update(
            t(
                "It is reached with your ssh config and nothing "
                "more. To save a host under a name, go to the "
                "Runtimes page of /settings."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the machine, once it is one."""
        said = self._typed_in.get(_ADDRESS, "").strip()
        if not said:
            self._wrong = t("Say the host.")
        elif re.search(r"[\s/\[\]]", said):
            self._wrong = t(
                "{said} is not a host; one has no spaces, slashes or brackets.",
                said=repr(said),
            )
        if self._wrong:
            self._fill()
            return
        self.dismiss(said)
