"""What an outworlder driver is asked: :class:`Ask`, the question the runtime and the SDK share.

An outworlder role is answered by whoever the flow's caller says -- an SDK driver, a person at a
frontend -- and each is handed the same question. Written here, at the bottom, so that an SDK
answering one names it without the runtime that asks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pydantic

__all__ = ["Ask"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Ask:
    """One turn an outworlder is asked to take: the whole of what it is asked, at once.

    The same for whoever answers -- a calling flow's hook, an SDK driver, a person at a
    frontend -- so a caller sees exactly what a person would. A schema is asked whole, never
    a field at a time, and the answer is a value of it.

    Attributes:
      prompt: What is asked.
      schema: The JSON Schema of the answer, which is `output_schema.model_json_schema()`, or
        None for text.
      model: The model the schema is of, where the asker holds it: None on the SDK side,
        which has only the schema.
      context: What the person reads before answering, each block in its JSON form.
      face: The hash of the face the session was opened with, or "" for none.
      session: The outworlder session asking, as `<role>/<n>`: stable across that session's
        asks, so a frontend keeps one face mounted for all of them.
      errors: Why the last try was refused, as `{"path": [...], "message": ...}`, or nothing
        on a first try.
    """

    prompt: str
    schema: dict[str, Any] | None
    model: type[pydantic.BaseModel] | None = None
    context: tuple[dict[str, Any], ...] = ()
    face: str = ""
    session: str = ""
    errors: tuple[dict[str, Any], ...] = ()
