"""What every test of the command line starts from: nothing said about colour.

Help is drawn bold where `FORCE_COLOR` says so, and a workflow sets it for every step; a test
that reads help reads it plain unless it says otherwise itself.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture(autouse=True)
def colourless(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("FORCE_COLOR", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def conforms() -> Callable[[Any, str], None]:
    """Holds a document to a schema of `protocol/cli/schemas`, named as its file is."""
    schemas = Path(__file__).resolve().parents[4] / "protocol" / "cli" / "schemas"
    none: Registry[Any] = Registry()
    registry = none.with_resources(
        (schema["$id"], Resource.from_contents(schema))
        for schema in (json.loads(one.read_text()) for one in schemas.glob("*.json"))
        if "$id" in schema
    )

    def holds(document: Any, name: str) -> None:
        schema = json.loads((schemas / f"{name}.schema.json").read_text())
        held: Any = Draft202012Validator(schema, registry=registry)
        held.validate(document)

    return holds
