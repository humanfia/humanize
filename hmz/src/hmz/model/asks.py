"""What an outworlder driver is asked, and what one is: what the runtime and the SDK share.

An outworlder role is answered by whoever the flow's caller says -- an SDK driver, a person at a
frontend -- and each is handed the same question, :class:`Ask`, as an
:class:`OutworlderDriver`. Written here, at the bottom, so that an SDK answering one names both
without the runtime that asks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping

    import pydantic

__all__ = ["Ask", "OutworlderDriver"]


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


class OutworlderDriver(Protocol):
    """Whoever is outside the run, taking turns as an agent of it.

    Asked as one of a run's `Outworlder` roles: the role the run filled, which a flow handing
    it on to a flow it calls does not change, so that a person answering several of them can
    be away from one and here for another.

    Two members are optional, and the engine reaches for them only where a driver has them:
    `show(context, session, role)`, which pushes context nobody answers and must not block,
    and `mount(face)`, which is handed a face -- an object with `html`, `title` and `hash` --
    before any ask names it by its hash. A driver with neither ignores both, as one with no
    person behind it should.
    """

    def away_for(self, role: str) -> bool:
        """Whether nobody is there to answer as one role. It may change at any time."""
        ...

    async def run(
        self, ask: Ask, role: str
    ) -> str | pydantic.BaseModel | Mapping[str, Any]:
        """Asks, and waits for the answer.

        The engine answers for an away outworlder itself and does not call this while it is
        away.

        Args:
          ask: What is asked.
          role: The `Outworlder` role asking.

        Returns:
          The answer: text for a text ask, and for a schema an instance of `ask.model` or a
          mapping the engine validates against it.

        Raises:
          OutworlderAway: If it went away while this was waiting. The engine answers as an
            away outworlder would.
        """
        ...
