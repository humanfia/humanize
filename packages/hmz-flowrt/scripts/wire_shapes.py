"""Writes what stands where in the messages of a contract, for the Python that speaks it.

A value too large for its line is replaced by a blob's name, and what the blob holds -- the text of
a string, the bytes of base64, the JSON of anything else -- is told by the schema of the place it
stands in. The contracts are in `protocol/`, which no package ships, so what of them decides that
is written into the packages that need it:

    # Write every copy from its contract.
    uv run python packages/hmz-flowrt/scripts/wire_shapes.py
    # Exit 1 where a copy is stale.
    uv run python packages/hmz-flowrt/scripts/wire_shapes.py --check

A place is `"text"`, `"bytes"`, or an object of its `members`, the `rest` of them and its `item`s,
with `holds` where it may be a string as well; `as` names one of `shapes`, which a contract states
within itself. A place that is left out is JSON of no stated shape,
or a value never worth moving. `packages/hmz-flowrt/src/hmz/flows/wire.py` reads this, and
`tests/integration/test_core_wire_shapes.py` holds the copies to what this writes.

The process of a driver speaks the same lines on a Python that may have no `hmz-flowrt`, so
`hmz-drivers` ships a copy of that module, which this writes from it as well.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[3]

#: Each contract, and the copy written from it.
COPIES = {
    "protocol/flow/openrpc.json": "packages/hmz-flowrt/src/hmz/flows/shapes.json",
    "protocol/harnessdriver/openrpc.json": (
        "packages/hmz-drivers/_kit/hmz/drivers/_internal/shapes.json"
    ),
}

#: The module that reads them, the copy of it, and what the copy says of itself where the other
#: says how it stands to a flow.
CODEC = (
    "packages/hmz-flowrt/src/hmz/flows/wire.py",
    "packages/hmz-drivers/_kit/hmz/drivers/_internal/wire.py",
    "Not part of what a flow imports: `hmz.flows` does not re-export these.\n",
    "Written by `packages/hmz-flowrt/scripts/wire_shapes.py` from the copy `hmz-flowrt` ships.\n",
)

_GROUPS = ("methods", "x-notifications", "x-calls", "x-call-notifications")


class _Contract:
    def __init__(self, said: dict[str, Any]) -> None:
        self._schemas: dict[str, Any] = said["components"]["schemas"]
        self._said = said
        self._looped = {name for name in self._schemas if name in self._reached(name)}

    def _reached(self, name: str) -> set[str]:
        """The schemas one refers to, at any depth."""
        found: set[str] = set()
        left: list[Any] = [self._schemas[name]]
        while left:
            one = left.pop()
            if isinstance(one, list):
                left += one
            elif isinstance(one, dict):
                held = cast("dict[str, Any]", one)
                left += held.values()
                to = str(held.get("$ref", "")).rsplit("/", 1)[-1]
                if to and to not in found:
                    found.add(to)
                    left.append(self._schemas[to])
        return found

    def _named(self, schemas: list[Any]) -> str:
        """The schema stated within itself that these are, or are null instead of."""
        found: list[str] = []
        for one in schemas:
            split = one.get("oneOf", []) + one.get("anyOf", [])
            found += [
                str(branch.get("$ref", "")).rsplit("/", 1)[-1]
                for branch in split or [one]
                if branch.get("type") != "null"
            ]
        return found[0] if len(found) == 1 and found[0] in self._looped else ""

    def _branches(self, said: Any) -> list[dict[str, Any]]:
        """The schemas one is any of, its references followed, in the order they are written."""
        if not isinstance(said, dict):
            return []
        schema = cast("dict[str, Any]", said)
        if "$ref" in schema:
            return self._branches(self._schemas[schema["$ref"].rsplit("/", 1)[-1]])
        split = [
            one for key in ("oneOf", "anyOf", "allOf") for one in schema.get(key, [])
        ]
        found = [held for one in split for held in self._branches(one)]
        # One that only names which of its members go together is itself what it is.
        return [schema, *found] if not split or "properties" in schema else found

    def node(self, schemas: list[Any]) -> Any:
        """What stands in a place of any of these schemas, or None for nothing worth saying."""
        if name := self._named(schemas):
            return {"as": name}
        branches = [held for one in schemas for held in self._branches(one)]
        said: dict[str, Any] = {}
        texts = [held for held in branches if _is_text(held)]
        if texts:
            encoded = any(held.get("contentEncoding") == "base64" for held in texts)
            said["holds"] = "bytes" if encoded else "text"
        members: dict[str, list[Any]] = {}
        for held in branches:
            for name, one in held.get("properties", {}).items():
                members.setdefault(name, []).append(one)
        for key, of in (("rest", "additionalProperties"), ("item", "items")):
            held = [one[of] for one in branches if isinstance(one.get(of), dict)]
            if (node := self.node(held) if held else None) is not None:
                said[key] = node
        nodes = {name: self.node(one) for name, one in members.items()}
        kept = {name: node for name, node in nodes.items() if node is not None}
        if kept:
            said["members"] = kept
        if not said and members:
            # Its members are known, though none is worth moving on its own.
            said["members"] = {}
        return said["holds"] if list(said) == ["holds"] else said or None

    def shapes(self) -> dict[str, Any]:
        methods: dict[str, Any] = {}
        for group in _GROUPS:
            for method in self._said.get(group, []):
                params = {one["name"]: one["schema"] for one in method["params"]}
                said = {"params": self.node([{"properties": params}])}
                if "result" in method:
                    said["result"] = self.node([method["result"]["schema"]])
                methods[method["name"]] = {
                    key: node for key, node in said.items() if node is not None
                }
        error = self.node([self._schemas["ErrorData"]])
        looped = {name: self.node([self._schemas[name]]) for name in self._looped}
        return {"error": error, "methods": methods, "shapes": looped}


def _is_text(schema: dict[str, Any]) -> bool:
    kind = schema.get("type")
    if kind is None:
        said = [schema.get("const"), *schema.get("enum", [])]
        return any(isinstance(one, str) for one in said)
    return "string" in (kind if isinstance(kind, list) else [kind])


def written(contract: str) -> str:
    """What the copy of a contract is to say."""
    said = json.loads((ROOT / contract).read_text(encoding="utf-8"))
    return json.dumps(_Contract(said).shapes(), indent=1, sort_keys=True) + "\n"


def codec() -> str:
    """What the copy of the module that reads the shapes is to say."""
    of, _, said, instead = CODEC
    source = (ROOT / of).read_text(encoding="utf-8")
    if source.count(said) != 1:
        raise ValueError(f"{of} no longer says once: {said!r}")
    return source.replace(said, instead)


def copies() -> dict[str, str]:
    """What each copy is to say, by where it is."""
    shapes = {copy: written(contract) for contract, copy in COPIES.items()}
    return shapes | {CODEC[1]: codec()}


def stale() -> list[str]:
    """The copies that do not say what they are written from does."""

    def read(at: Path) -> str:
        return at.read_text(encoding="utf-8") if at.exists() else ""

    return [copy for copy, said in copies().items() if read(ROOT / copy) != said]


def main(argv: list[str]) -> int:
    """Writes every copy that is stale or, with `--check`, only says which are."""
    behind = stale()
    if "--check" in argv[1:]:
        for copy in behind:
            print(f"stale: {copy}")
        return 1 if behind else 0
    said = copies()
    for copy in behind:
        (ROOT / copy).write_text(said[copy], encoding="utf-8")
        print(f"wrote {copy}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
