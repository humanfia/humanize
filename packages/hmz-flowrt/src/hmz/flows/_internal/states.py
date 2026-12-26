"""What a resumable flow keeps, each write of it durable before the assignment returns."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

from hmz.flows.errors import StateNotSerializable

from . import link
from .sessions import SESSION

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from .sessions import Conversations

__all__ = ["FlowStateImpl"]


class FlowStateImpl:
    """What `ctx.state` is: the JSON text of each value, read anew each time it is asked for."""

    __slots__ = ("_call", "_conversations", "_held")

    def __init__(
        self, call: str, held: Mapping[str, str], conversations: Conversations
    ) -> None:
        """Holds a state as the daemon has it.

        Args:
          call: The call whose it is.
          held: The JSON text of each value.
          conversations: What the sessions in it are written down and read back by.
        """
        self._call = call
        self._held = dict(held)
        self._conversations = conversations

    def __getitem__(self, key: str) -> Any:
        said = self._held[key]
        value = json.loads(said)
        return self._carried(value) if "\\u0000session" in said else value

    def __setitem__(self, key: str, value: Any) -> None:
        if not isinstance(key, str):  # pyright: ignore[reportUnnecessaryIsInstance] -- a flow's value
            raise StateNotSerializable(f"a state key is a string, not {key!r}")
        try:
            key.encode()
            said = json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                default=self._conversations.kept,
            )
            # A lone surrogate has no UTF-8, and so no place in a line or a journal.
            said.encode()
        except StateNotSerializable:
            raise
        except (TypeError, ValueError, RecursionError) as error:
            raise StateNotSerializable(
                f"{type(value).__name__} cannot be kept in a flow's state: {error}"
            ) from error
        link.asks("state.set", {"call": self._call, "key": key, "value": said})
        self._held[key] = said

    def __delitem__(self, key: str) -> None:
        if key not in self._held:
            raise KeyError(key)
        link.asks("state.delete", {"call": self._call, "key": key})
        self._held.pop(key, None)

    def __contains__(self, key: object) -> bool:
        return key in self._held

    def __iter__(self) -> Iterator[str]:
        return iter(self._held)

    def __len__(self) -> int:
        return len(self._held)

    def get(self, key: str, default: Any = None) -> Any:
        """The value kept under `key`, or `default` where nothing is."""
        return self[key] if key in self._held else default

    def __repr__(self) -> str:
        held = {key: json.loads(said) for key, said in self._held.items()}
        return f"FlowState({held!r})"

    def _carried(self, value: Any) -> Any:
        """A value read back, every session written down in it a new one."""
        if isinstance(value, dict):
            said = cast("dict[str, Any]", value)
            if len(said) == 1 and SESSION in said:
                return self._conversations.carried(said[SESSION])
            return {key: self._carried(one) for key, one in said.items()}
        if isinstance(value, list):
            return [self._carried(one) for one in cast("list[Any]", value)]
        return value
