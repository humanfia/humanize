"""What Claude Code writes down and reports of a conversation, read as Humanize counts it.

The spellings of the kinds of token in the totals Claude states and in the messages it says as
it goes; the conversations it writes down and the totals a resumed process restores from them
(:func:`restored`); how a message says its request was served (:func:`serving`); and the
spellings Claude gives one model (:func:`alike`). Read off Claude Code 2.1.345.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.engine import Usage

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator, Mapping
    from pathlib import Path

__all__ = [
    "AS_IT_GOES",
    "HOUR",
    "KINDS",
    "SEARCHED",
    "STANDARD",
    "SYNTHETIC",
    "alike",
    "answered",
    "bare",
    "candidates",
    "lines",
    "model_said",
    "restored",
    "serving",
    "tier_of",
    "totals",
    "undated",
    "usage",
]

#: What each kind of token is called on the total Claude states at the end of a turn, and what
#: it is called on the message each request answered with. The same kinds either way, under
#: the two spellings Claude uses for them.
KINDS = {
    "input": "inputTokens",
    "output": "outputTokens",
    "cache_read": "cacheReadInputTokens",
    "cache_write": "cacheCreationInputTokens",
}
AS_IT_GOES = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_read": "cache_read_input_tokens",
    "cache_write": "cache_creation_input_tokens",
}
#: Where the part of the cache writes Claude says went to a cache kept for an hour is kept
#: among what a message or a model is counted at here: beside the kinds, and never one of
#: them, since it is part of `cache_write` and differs from the rest only in its price.
HOUR = "1h"

#: Where the web searches a model's total says it made are kept among what it is counted at:
#: beside the kinds, and never one of them -- a search is bought by the request, not the
#: token, and no price list here prices it. Counted the way a kind is, so that totals said
#: again, or restored as a conversation is resumed, count each search once.
SEARCHED = "web_search"

#: What Claude calls the service tier a request was served at where it is the standard one,
#: in both of the fields a message's usage says it in: `speed`, `fast` beside it for fast
#: mode, and `service_tier`, `priority` or `batch` beside it.
STANDARD = "standard"

#: The model Claude names on a message it wrote itself rather than the model: the one it
#: puts in the conversation for a request that failed, among others.
SYNTHETIC = "<synthetic>"


def model_said(said: dict[str, Any]) -> bool:
    """Whether an `assistant` message Claude wrote down is the model's own.

    A request that failed -- refused, dropped, overloaded -- is written into the
    conversation as a message all the same, under :data:`SYNTHETIC` and with the error
    beside it (2.1.345): the model said nothing there.

    Args:
      said: The `assistant` line, as written down.

    Returns:
      Whether the model wrote it.
    """
    message = cast("dict[str, Any]", said.get("message") or {})
    return not said.get("error") and message.get("model") != SYNTHETIC


def lines(written: Path) -> Iterator[dict[str, Any]]:
    """Each line of a conversation Claude wrote down, as read.

    Raises:
      OSError: Where it cannot be read, at its start or part of the way through.
    """
    with written.open(encoding="utf-8", errors="replace") as held:
        for line in held:
            try:
                one: object = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(one, dict):
                yield cast("dict[str, Any]", one)


def answered(written: Path, besides: frozenset[str] = frozenset()) -> bool:
    """Whether a conversation Claude wrote down holds an answer of the model's.

    Claude writes a conversation down a moment after it happens, so a process ended in
    that moment can leave a file holding none of it, which `--resume` cannot go on in.

    Args:
      written: The conversation's file.
      besides: The lines not to count, by uuid: a fork's file starts with a copy of its
        parent's, under the same uuids, whose answers are the parent's.

    Returns:
      Whether a message of the model's is in it; False for one that cannot be read.
    """
    try:
        return any(
            one.get("type") == "assistant"
            and model_said(one)
            and one.get("uuid") not in besides
            for one in lines(written)
        )
    except OSError:
        return False


def totals(used: Mapping[str, Any]) -> dict[str, Counter[str]]:
    """What each model has cost a conversation, by kind, as Claude states its totals.

    Each model's under one spelling, without the long-context mark: a total spelled with it
    one turn and without it the next is the one total it is. Its one-hour writes and its web
    searches beside the kinds -- every search of the model's, made by a request the stream
    shows or by one it does not, as Claude's own search tool makes them.
    """
    totals: dict[str, Counter[str]] = {}
    for model, usage in used.items():
        counted = Counter(
            {
                kind: int(usage.get(named) or 0)
                for kind, named in KINDS.items()
                if usage.get(named)
            }
        )
        if hour := int(usage.get("cacheCreationEphemeral1hInputTokens") or 0):
            counted[HOUR] = hour
        if searched := int(usage.get("webSearchRequests") or 0):
            counted[SEARCHED] = searched
        totals.setdefault(bare(model), Counter()).update(counted)
    return totals


def restored(written: Path) -> dict[str, Counter[str]] | None:
    """The totals Claude 2.1.345 restores as it resumes a conversation it wrote down.

    Its last `cost-state`, which Claude writes as a process ends cleanly and not when it is
    killed: a conversation holding none is resumed at nothing.

    Args:
      written: The conversation's file.

    Returns:
      What each model had cost it, by kind; None where the file cannot be read, which is
      not knowing where Claude goes on from, rather than nothing.
    """
    last: dict[str, Any] = {}
    try:
        for one in lines(written):
            if one.get("type") == "cost-state":
                last = cast("dict[str, Any]", one.get("modelUsage") or {})
    except OSError:
        return None
    return totals(last)


def serving(usage: Mapping[str, Any]) -> tuple[str, str]:
    """How one report of a message says its request was served, as Claude says it.

    Args:
      usage: What the report says the message cost.

    Returns:
      Its `speed` -- `fast` or `standard` -- and its `service_tier` -- `standard`,
      `priority` or `batch` -- each "" where the report does not say, as the `message_delta`
      closing a message need not, and a gateway in front of Claude may never. The two are
      apart: a request is served fast or not on any tier that allows it.
    """
    return str(usage.get("speed") or ""), str(usage.get("service_tier") or "")


def tier_of(served: tuple[str, str]) -> str:
    """The service tier a request served so is priced at (:func:`serving`), "" for the standard.

    Its speed where that is not the standard one, else its service tier where that is not.
    """
    return next((said for said in served if said and said != STANDARD), "")


def usage(counts: Mapping[str, float]) -> Usage:
    """What has been counted here, as the kinds with the one-hour cache writes beside them.

    And with the tokens of requests past a long-context line, or served at a dearer service
    tier, beside them too, which are counted here under the names
    `hmz.harnessdrivers.engine.prices.Listing.tiered` gives them.
    """
    return Usage(
        {
            kind: tokens
            for kind, tokens in counts.items()
            if kind != HOUR and ">" not in kind
        },
        hour=counts.get(HOUR, 0.0),
        tiered={kind: tokens for kind, tokens in counts.items() if ">" in kind},
    )


def bare(model: str) -> str:
    """The model a spelling of Claude's names, without the `[1m]` of a long context.

    The mark says how much context Claude asked for, which is no other model: what a request
    past a long-context line costs is its tier of that model
    (`hmz.harnessdrivers.engine.prices.Listing.tiered`).
    """
    return model.removesuffix("[1m]")


def undated(model: str) -> str:
    """A model's id with no release date: what the spellings Claude gives one model share.

    Claude names a model by its id in one place and dated in another -- `claude-haiku-4-5`
    and `claude-haiku-4-5-20251001`.
    """
    return re.sub(r"-\d{8}$", "", model)


def candidates(name: str, risen: Collection[str]) -> list[str]:
    """The models whose totals rose that a request named so could have been spent on.

    Its own, or another spelling of it (:func:`alike`): an undated name may be any dated
    release, and a dated one its undated name. One naming no model could be any of them.
    """
    if not name:
        return sorted(risen)
    return sorted(model for model in risen if model == name or alike(model, name))


def alike(one: str, other: str) -> bool:
    """Whether two spellings are one model's: one dated, the other not, and otherwise one.

    Two releases dated apart are two models, whatever else they share.
    """
    return (
        one != other and undated(one) == undated(other) and undated(one) in (one, other)
    )
