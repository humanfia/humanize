"""`protocol/daemon/openrpc.json`, which every request is drawn from and every answer is held to."""

from __future__ import annotations

import functools
import json
import tomllib
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator
from sides import REPO

if TYPE_CHECKING:
    from pathlib import Path

DOCUMENT: dict[str, Any] = json.loads(
    (REPO / "protocol/daemon/openrpc.json").read_text()
)
METHODS = {one["name"]: one for one in DOCUMENT["methods"]}
_TOLD = {one["name"]: one for one in DOCUMENT["x-notifications"]}
_ERRORS = DOCUMENT["components"]["errors"]
_SCHEMAS = DOCUMENT["components"]["schemas"]

#: What any call may be refused with that its method does not list, by the parameter it takes: a key
#: that another write was given, and a workspace that is relative or not there.
_ANY = {"idem": (409,), "workspace": (400, 404)}
BAD_PARAMS, FAILED = -32602, -32603


def resolved(schema: dict[str, Any]) -> dict[str, Any]:
    """A schema, or the one it names."""
    named = schema.get("$ref")
    return _SCHEMAS[named.rpartition("/")[2]] if named else schema


def _validator(schema: dict[str, Any]) -> Draft202012Validator:
    whole = {"components": {"schemas": _SCHEMAS}, "allOf": [schema]}
    return Draft202012Validator(whole)


def _named(params: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {one["name"]: one["schema"] for one in params},
        "required": [one["name"] for one in params if one.get("required")],
    }


@functools.cache
def _asks(method: str) -> Draft202012Validator:
    return _validator(_named(METHODS[method]["params"]))


@functools.cache
def _answers(method: str) -> Draft202012Validator:
    return _validator(METHODS[method]["result"]["schema"])


@functools.cache
def _tells(name: str) -> Draft202012Validator:
    return _validator(_named(_TOLD[name]["params"]))


def _first(validator: Draft202012Validator, said: Any) -> str:
    for why in validator.iter_errors(said):
        # The deepest of what is wrong is the one that says something.
        while why.context:
            why = max(why.context, key=lambda one: len(one.absolute_path))  # noqa: PLW2901
        return f"{'/'.join(map(str, why.absolute_path))}: {why.message}"[:400]
    return ""


def out_of_schema(method: str, params: Any) -> tuple[str, bool]:
    """What of a call's parameters is not as the method states, empty for nothing.

    And whether it is one the call has too many or too few, or one of another type, which is bad
    params (REQ-DAEMON-002): anything else is refused as the method says.
    """
    validator, is_shape = _asks(method), False
    for why in validator.iter_errors(params):
        at = [*why.absolute_path]
        is_shape |= not at or (len(at) == 1 and why.validator == "type")
    return _first(validator, params), is_shape


#: What is refused as bad params though each parameter is as its schema has it, by the words that
#: say so: what a method takes together, and a text that is to hold something.
MEANT = (
    "runs.import takes handle or path, one of them.",
    "epic.attach needs workspace.",
    "data is not base64.",
)


def is_neared(method: str, params: Any) -> bool:
    """Whether all that is wrong of a call is what the nearest of has always been taken.

    In an environment a number out of its range is the first or the last in it, and an empty path
    the directory it works in. A title too long is cut.
    """
    if method in {"chat.rename", "aichan.rename"}:
        return all(
            why.validator == "maxLength" for why in _asks(method).iter_errors(params)
        )
    return method.startswith("env.") and all(
        why.validator in {"minimum", "maximum"}
        or (why.validator == "minLength" and [*why.absolute_path] == ["path"])
        for why in _asks(method).iter_errors(params)
    )


def is_miswritten(params: Any) -> bool:
    """Whether a number in it is an integer to JSON Schema alone, which may be refused as none.

    Either daemon takes none that is written with a fraction, as `1.0` is; and this one none past
    64 bits, where a reader of JSON is held to no more than 53.
    """
    if isinstance(params, dict):
        return any(map(is_miswritten, params.values()))
    if isinstance(params, list):
        return any(map(is_miswritten, params))
    if isinstance(params, float):
        return params.is_integer()
    return isinstance(params, int) and not -(2**63) <= params < 2**64


def _states(method: str) -> dict[int, dict[str, Any]]:
    stated = METHODS[method].get("errors", ())
    named = (
        _ERRORS[one["$ref"].rpartition("/")[2]] if "$ref" in one else one
        for one in stated
    )
    found: dict[int, dict[str, Any]] = {}
    for one in named:
        found[one["code"]] = {**found.get(one["code"], {}), **one}
    return found


def breaks(method: str, answer: dict[str, Any]) -> str:
    """How an answer is not what its method states; empty where it is."""
    if "result" in answer:
        why = _first(_answers(method), answer["result"])
        return f"its result is not as stated: {why}" if why else ""
    error = answer.get("error")
    if not isinstance(error, dict) or not isinstance(error.get("message"), str):
        return f"it is no answer: {answer}"
    if unknown := error.keys() - {"code", "message", "data"}:
        return f"its error has {sorted(unknown)}"
    states = _states(method)
    takes = {one["name"] for one in METHODS[method]["params"]}
    said = {code for name, codes in _ANY.items() if name in takes for code in codes}
    if error["code"] not in states and error["code"] not in said:
        return f"it states no error {error['code']}: {error['message']}"
    if "data" in error and "data" not in states.get(error["code"], {}):
        return _unsaid(method, error["code"], error["data"])
    return ""


#: What the document says in words that an error holds beside its message: whose, where it is not
#: any method's, its code, and what it is.
_HOLDS: tuple[tuple[tuple[str, ...], int, dict[str, Any]], ...] = (
    ((), 503, {"const": {"unreadable": True}}),
    ((), 409, {"const": {"lost": True}}),
    (("epic.start", "flows.check"), 409, {"const": {"unsaved": True}}),
    (("runs.import",), 409, _named([{"name": "name", "schema": {"type": "string"}}])),
    (("flows.check",), 400, {"type": "object", "required": ["holders"]}),
    (("session.hello",), 426, {"type": "object", "required": ["protocol"]}),
)


def _unsaid(method: str, code: int, data: Any) -> str:
    for whose, of, held in _HOLDS:
        if (
            (not whose or method in whose)
            and of == code
            and not _first(_validator(held), data)
        ):
            return ""
    return f"its error {code} is stated without data: {data}"


def miscalls(said: dict[str, Any]) -> str:
    """How a notification is not one the contract states; empty where it is."""
    name = said.get("method")
    if name not in _TOLD:
        return f"{name} is told by no contract"
    why = _first(_tells(name), said.get("params"))
    return f"{name} is told otherwise than stated: {why}" if why else ""


@functools.cache
def _settings() -> Draft202012Validator:
    said = REPO / "protocol/daemon/schemas/settings.schema.json"
    return Draft202012Validator(json.loads(said.read_text()))


def unkept(at: Path) -> str:
    """How the settings a daemon wrote are not as their schema states; empty where they are."""
    try:
        held = tomllib.loads(at.read_text())
    except (OSError, ValueError) as why:
        return f"it cannot be read: {why}"
    return _first(_settings(), held)
