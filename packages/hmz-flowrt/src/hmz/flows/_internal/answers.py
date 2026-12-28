"""What an agent or a person said, read as the model a flow asked for."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pydantic

from hmz.flows.errors import OutputSchemaError, OutworlderAway

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["answered", "away_answer", "read_answer", "schema_of"]

#: A line that opens a fenced block of Markdown: its fence, and what the block is said to be.
_FENCE = re.compile(r"[ \t>]*(?P<fence>`{3,}|~{3,})(?P<info>.*)$")


def schema_of(model: type[pydantic.BaseModel]) -> dict[str, object]:
    """The JSON Schema an answer is asked for in."""
    return model.model_json_schema()


def _fenced(text: str) -> Iterator[str]:
    """Each fenced block's content, in order; one left open runs to the end of the text."""
    fence: str | None = None
    held: list[str] = []
    for line in text.splitlines():
        found = _FENCE.match(line)
        if fence is None:
            if found and not (found["fence"][0] == "`" and "`" in found["info"]):
                fence, held = found["fence"], []
        elif found and found["fence"].startswith(fence) and not found["info"].strip():
            yield "\n".join(held)
            fence = None
        else:
            held.append(line)
    if fence is not None:
        yield "\n".join(held)


def read_answer[T: pydantic.BaseModel](said: str, model: type[T]) -> T:
    """Reads an agent's last message as the model it was asked for.

    Tried as the whole message, then as each fenced block in it, then as the span from its
    first brace to its last: a CLI held to a schema answers with the object alone, and one
    asked for it in the prompt may talk around it.

    Raises:
      OutputSchemaError: If no part of it is one.
    """
    held = said.strip()
    readings = [held, *(one.strip() for one in _fenced(held))]
    first, last = held.find("{"), held.rfind("}")
    if 0 <= first < last:
        readings.append(held[first : last + 1])
    refused: pydantic.ValidationError | None = None
    for reading in readings:
        try:
            return model.model_validate_json(reading)
        except pydantic.ValidationError as why:
            refused = refused or why
    raise OutputSchemaError(
        f"the answer is not a {model.__name__}: {json.dumps(held[:200])}"
    ) from refused


def answered(
    said: object, model: type[pydantic.BaseModel] | None, who: str
) -> str | pydantic.BaseModel:
    """What a person, or a hook standing in for one, answered with.

    Raises:
      OutputSchemaError: It is not what was asked for.
    """
    if model is None:
        if isinstance(said, str):
            return said
        raise OutputSchemaError(f"{who} answered {type(said).__name__}, not text")
    if isinstance(said, model):
        return said
    try:
        return model.model_validate(
            said.model_dump() if isinstance(said, pydantic.BaseModel) else said
        )
    except pydantic.ValidationError as error:
        raise OutputSchemaError(f"{who} did not answer a {model.__name__}") from error


def away_answer(
    model: type[pydantic.BaseModel] | None,
) -> str | pydantic.BaseModel:
    """What a question put to nobody is answered with.

    Raises:
      OutworlderAway: The model has a field without a default.
    """
    if model is None:
        return ""
    try:
        return model()
    except pydantic.ValidationError:
        raise OutworlderAway(
            f"nobody is there to answer a {model.__name__}, and it has no default"
        ) from None
