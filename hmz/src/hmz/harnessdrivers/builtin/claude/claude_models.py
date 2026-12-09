"""Which models Claude Code runs, asked of Claude Code itself: its driver's listing.

Moved whole out of :mod:`hmz.coganchor.models`, whose `_READING` held it for `claude` until
Claude Code became a harness driver of Humanize's own: :func:`read` is the
:attr:`hmz.harnessdrivers.Listing.read` of its driver.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.engine import rungs
from hmz.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["read"]

#: The id the one thing said to Claude Code is sent under, which it answers by.
_ASKS = "models"

#: How Claude Code describes a model named by `ANTHROPIC_CUSTOM_MODEL_OPTION`, which is the
#: one entry whose `value` is a name somebody chose rather than one Claude ships.
_CUSTOM = "Custom model"

#: What Claude Code writes on the end of a model to mean that model at its largest window. A
#: way of running the model rather than a model, so it comes off the id: the backend asked for
#: one under that spelling answers that there is no such model.
_WINDOW = re.compile(r"\[[^\]]*\]$")


def read(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Claude Code's catalogue, which is what its own `/model` list is drawn from.

    A session opened to say one thing to and never given a turn: the control request that asks
    what may be run is answered before any of it is a conversation, so finding out costs
    nothing but the start-up.

    Args:
      profile: Claude Code's own.
      run: What puts the question.

    Returns:
      One per model this account may name, in the order it offered them.

    Raises:
      ValueError: If it refused, or said nothing this can read.
    """
    said = run(
        [
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
        ],
        json.dumps(
            {
                "type": "control_request",
                "request_id": _ASKS,
                "request": {"subtype": "list_models"},
            }
        )
        + "\n",
    )
    return [
        Model(
            _claude_name(one),
            rungs(profile, one.get("supportedEffortLevels")),
            profile.swarms,
        )
        for one in _answered(said)
    ]


def _claude_name(model: dict[str, Any]) -> str:
    """The name a Claude model may be asked for, preserving an explicit custom alias.

    Claude normally gives a stable canonical id in ``resolvedModel`` and a short alias in
    ``value``. A model named by `ANTHROPIC_CUSTOM_MODEL_OPTION` is the exception: whoever set
    that variable chose the alias, and the alias is what they can pass to `--model`, so a
    catalogue that answered with the canonical id would be answering with a name they never
    asked for. Claude marks those entries, which is how one is told from the rest.
    """
    value = model.get("value")
    described = model.get("description")
    custom = isinstance(described, str) and described.startswith(_CUSTOM)
    chosen = (
        value
        if custom and isinstance(value, str) and value
        else model.get("resolvedModel") or value
    )
    return _WINDOW.sub("", str(chosen or ""))


def _answered(said: str) -> list[dict[str, Any]]:
    """The models out of a stream of control responses, which is what Claude Code answers in.

    Args:
      said: Everything it printed.

    Returns:
      One entry per model, as it gave them.

    Raises:
      ValueError: If it refused the question, or never answered it.
    """
    for line in said.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue  # a line of something else, which a stream of these may carry
        if not isinstance(message, dict):
            continue
        held = cast("dict[str, Any]", message)
        answer = cast("dict[str, Any]", held.get("response") or {})
        if held.get("type") != "control_response" or answer.get("request_id") != _ASKS:
            continue
        if answer.get("subtype") != "success":
            raise ValueError(
                str(answer.get("error") or "it would not say what it runs")
            )
        listed = cast("dict[str, Any]", answer.get("response") or {})
        return [
            cast("dict[str, Any]", one)
            for one in cast("list[Any]", listed.get("models") or [])
            if isinstance(one, dict)
        ]
    raise ValueError("it said nothing about what it runs")
