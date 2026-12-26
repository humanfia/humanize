"""What a token costs in money, from a list somebody else keeps up to date.

A token count says how much work was done and nothing about what it came to. The unit prices
are somebody else's to keep -- they change on the vendors' own schedule, and a list written
down in here would be wrong the week after it was written -- so they are fetched from
OpenLLMPrices, which is one JSON file of them, and kept in Humanize's directory for this
machine.

Save two things that list does not say. What a request costs at a service tier dearer than the
standard one -- Claude's fast mode, and OpenAI's, twice every standard rate on the models they
are sold for. OpenLLMPrices prices every model at its standard tier alone, and a token served
faster is priced as itself or not at all, never at the standard rate and called the whole of
it. So what the providers publish of their tiers is written down here (:data:`_SERVED`), with
where it was read and when; a tier or a model it does not name leaves a request served there
counted at no money, and not known. And what a request costs where it was served from a place
its provider charges more for -- OpenAI's data-residency hosts, Anthropic's US-only inference,
and the clouds' regional and data-zone endpoints (:data:`_PLACED`): a multiple of everything
the request comes to.

Two rules hold this whole module up. **Nothing here may cost a prompt its responsiveness**:
`price` and `cost` read what was already kept and never reach for the network, and fetching
is asked for by whoever has time for it: on a thread of its own, or -- by a run that a cost
cap is to hold, before its first turn -- held to the fetch's own timeout. And **a model
nobody lists reads as tokens alone**: the list covers a few dozen models and Humanize drives
whatever CLI you have, so answering nothing is the ordinary case rather than the broken one.
A `$0.00` against a model nobody priced would be a lie about a bill -- and so would a total
that left out what it could not price without saying so: a :class:`Quote` says whether every
token it counts was priced as itself, and what was not.

A run reads the list once, as it starts (:func:`read`), and prices everything of its own off
that one reading for its whole life: a refresh landing while it goes changes nothing in it.

And one rule turns the other way: **a price that is not a number stops everything**. A list
with a `NaN` or an infinity in it -- a malformed snapshot, a file the setting `prices`
names -- is not a list to price some models from and shrug at the rest: one such figure added
to a run's spend makes it a spend no cost cap can hold, and the turns after it would run on
the person's money with nothing counting. So `price` and `cost` raise :class:`PriceError`
for as long as the list is like that, and a run is refused before its first turn rather than
started on a bill nobody can read.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import math
import os
import pathlib
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

from hmz.coganchor._internal import atomic
from hmz.coganchor._internal.places import machine

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "ANTHROPIC_US",
    "CLOUD_REGIONAL",
    "FOUNDRY_ZONE",
    "OPENAI_RESIDENCY",
    "SOURCE",
    "Listing",
    "Placed",
    "Price",
    "PriceError",
    "Quote",
    "Served",
    "cost",
    "due",
    "placed",
    "price",
    "published",
    "read",
    "ready",
    "refresh",
    "tiered",
    "where",
]

#: The one JSON file OpenLLMPrices is over. There is no API beside it: the site itself reads
#: this and nothing else, so this is the whole of the source rather than a scrape of a page.
SOURCE = "https://openllmprices.com/data/prices.json"

#: What names another file or another URL to read instead, and what turns the fetching off
#: altogether -- which is what an air-gapped install wants, and what this suite is run under
#: so that no test ever reaches the network.
WHENCE = "prices"

#: How old what is kept may get before a refresh is worth making. A vendor's price moves a
#: few times a year, so a day is far oftener than it needs to be and cheap besides: the fetch
#: is conditional, and an unchanged file comes back as three hundred and four bytes of nothing.
STALE = 24 * 60 * 60.0

#: How long the fetch is given before it is left for another day -- and how long a run held
#: to a cost waits for it before its first turn, which is the only time anybody waits on it.
_WAITING = 20.0

#: How often a run waiting on the fetch looks up to see whether it has been stopped.
_GLANCE = 0.1

#: How old a half-written copy beside the list must be before it is taken for one a process
#: died writing rather than one being written now. Writing one takes milliseconds.
_ABANDONED = 10 * 60.0

#: The most that will be read from the source. It is two and a half megabytes today; this is
#: the cap that says a redirect onto something else is not a file to parse.
_MOST = 64 * 1024 * 1024

#: A price is per this many tokens, which is what the file's own `unit` says.
_MILLION = 1_000_000

#: What each priced category is called here. The file's vocabulary is not Humanize's, and a
#: kind is named the same thing wherever it is counted. `cache_storage` is deliberately
#: absent: it is charged by the hour rather than by the token, and there is no token count
#: here to multiply it by.
_CATEGORIES = {
    "input_tokens": "input",
    "output_tokens": "output",
    "cache_read_tokens": "cache_read",
    "cache_write_tokens": "cache_write",
}

#: What a kind is billed as where it is not billed as itself. A backend that counts its
#: reasoning beside the output rather than inside it is still buying output tokens.
_BILLED = {"reasoning": "output"}

#: And what to fall back on for a kind the list does not price separately. Only where the
#: fallback cannot overstate: a cache write is an input token and a surcharge on it, so the
#: input price is a floor on it. A cache *read* is the other way about -- a tenth of the input
#: price is usual -- and an agent's turns are mostly cached reads, so pricing one as an input
#: token would put the bill several times over the truth. It is left out instead, and the
#: figure is a floor.
_INSTEAD = {"cache_write": "input"}

#: What the price of a write to a cache kept for an hour is kept under, beside `cache_write`,
#: which is a write to one kept for five minutes. Not a kind: a one-hour write is counted as a
#: `cache_write` like any other, and this is only what the part of those said to have gone to
#: the one-hour cache is priced at.
_HOUR = "cache_write_1h"

#: Every kind a price is put against: the ones the list prices, and the ones billed as them.
_PRICED = frozenset({*_CATEGORIES.values(), *_BILLED})


@dataclass(frozen=True, slots=True)
class Served:
    """What one model costs at one service tier, as its provider publishes it.

    Attributes:
      multiple: Of each rate the list gives it at the standard tier.
      of_line: Whether, past a long-context line, it is that multiple of the line's rate --
        OpenAI's rule, "for the same context length" -- rather than of the standard rate
        across the whole window, which is Anthropic's.
    """

    multiple: float
    of_line: bool


#: Each provider's fast tier, as :data:`_SERVED` gives it to the models whose pages say so:
#: twice each standard rate, and past a long-context line by that provider's rule.
_ANTHROPIC_FAST = Served(2.0, of_line=False)
_OPENAI_FAST = Served(2.0, of_line=True)

#: The OpenAI models whose own page says what Fast costs (:data:`_SERVED`), each in one of three
#: wordings of one rule, read 2026-12-17: "Fast mode costs twice the Standard rate for the same
#: context length" (GPT-6.3 Astra, GPT-6.2 Sol, GPT-6.2 Astra), "Fast mode is priced at 2x the
#: applicable rates" (GPT-6 Astra, GPT-6 Sol, GPT-6 Luna) and "Fast mode prices are 2x
#: Standard" (GPT-6.1 Sol, GPT-6.1 Terra), each page pricing a prompt past 272K input tokens
#: at its own long-context rates "for the full request". The GPT-5.6 models and GPT-5.5 say
#: nothing of Fast, so a fast request of theirs is not known.
_OPENAI_FAST_MODELS = (
    "gpt-6.3-astra",
    "gpt-6.2-sol",
    "gpt-6.2-astra",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "gpt-6-astra",
    "gpt-6-sol",
    "gpt-6-luna",
)

#: What a request served at a service tier dearer than the standard one costs, as a multiple of
#: each rate the list gives it at the standard tier -- by the tier, as the provider names what
#: it served, and by the model, as the list names it -- and past a long-context line by its
#: provider's rule (:class:`Served`). Each figure is the provider's own, as published where and
#: when its comment says. A tier or a model not here has no price at all: a request served
#: there counts for no money -- its standard price is no floor under what it cost, a Batch
#: request costing half -- and is not known.
_SERVED: Mapping[str, Mapping[str, Served]] = MappingProxyType(
    {
        "fast": MappingProxyType(
            {
                # Anthropic, "Fast mode", platform.claude.com/docs/en/build-with-claude/
                # fast-mode, read 2026-12-17: "priced at a multiplier on standard rates across
                # the full context window", prompt caching's own multipliers applying on top
                # of it -- $8 and $40 a million input and output tokens on Claude Opus 5.5,
                # $16 and $80 on Claude Fable 5.2 and Claude Mythos 5.2, $10 and $50 on Claude
                # Opus 5: each twice that model's standard price.
                "claude-opus-5-5": _ANTHROPIC_FAST,
                "claude-fable-5-2": _ANTHROPIC_FAST,
                "claude-mythos-5-2": _ANTHROPIC_FAST,
                "claude-opus-5": _ANTHROPIC_FAST,
                # OpenAI, each model's own page under developers.openai.com/api/docs/models/
                # (:data:`_OPENAI_FAST_MODELS`). Fast is what OpenAI renamed priority processing
                # on July 30, 2026, and what Codex asks as `priority`.
                **dict.fromkeys(_OPENAI_FAST_MODELS, _OPENAI_FAST),
            }
        ),
    }
)


@dataclass(frozen=True, slots=True)
class Placed:
    """What a request served from one place costs, as its provider publishes it.

    Attributes:
      multiple: Of everything the request comes to: every kind, every tier and every line of
        it, its one-hour writes included.
      before: The models it does not hold for, as the list names them: those its provider
        released before the date its rule starts at, as far as anything here knows. Every
        other model takes it, one whose release Humanize does not know among them -- which may
        count more than such a request cost, and never less.
    """

    multiple: float
    before: frozenset[str]


#: Where a request is served from that its provider charges more for, by what Humanize calls
#: the place (:func:`tiered`, `place`), as each provider publishes it where and when its
#: comment says.
OPENAI_RESIDENCY = "openai-residency"
ANTHROPIC_US = "anthropic-us"
CLOUD_REGIONAL = "cloud-regional"
FOUNDRY_ZONE = "foundry-us-zone"
#: The Claude models released before 4.5, and before 4.6: those the clouds' regional premium,
#: and US-only inference and Foundry's US Data Zone, do not hold for.
_BEFORE_45 = frozenset(
    {
        "claude-opus-4-1",
        "claude-opus-4",
        "claude-sonnet-4",
        "claude-3-7-sonnet",
        "claude-3-5-sonnet",
        "claude-3-5-haiku",
        "claude-3-opus",
        "claude-3-haiku",
    }
)
_BEFORE_46 = _BEFORE_45 | {"claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5"}
_PLACED: Mapping[str, Placed] = MappingProxyType(
    {
        # OpenAI, "Data residency", developers.openai.com/api/docs/guides/data-residency, read
        # 2026-12-17: "Data residency endpoints are charged a 10% uplift for models released on
        # or after March 5, 2026", a request reaching one by its host -- a regional prefix
        # before api.openai.com (:func:`placed`). No model is known here to be older.
        OPENAI_RESIDENCY: Placed(1.1, frozenset()),
        # Anthropic, "Data residency", platform.claude.com/docs/en/build-with-claude/
        # data-residency, and "Pricing", read 2026-12-17: a request that asks `inference_geo:
        # "us"` costs 1.1x "across all token pricing categories (input tokens, output tokens,
        # cache writes, and cache reads)", on top of fast mode, on Claude 4.6 and later models;
        # an earlier model refuses the parameter, so is never served so. A web search is no
        # token category, and is not marked (:func:`tiered` marks the kinds alone). Taken too
        # where what a session asks cannot be read: over rather than under.
        ANTHROPIC_US: Placed(1.1, _BEFORE_46),
        # Anthropic, "Pricing", platform.claude.com/docs/en/about-claude/pricing, read
        # 2026-12-17: on Amazon Bedrock and Google Vertex AI "regional and multi-region
        # endpoints include a 10 percent premium over global endpoints", starting with the 4.5
        # families. What a session's cloud is served from is not read here, so a cloud that
        # prices itself is taken at that premium whichever endpoint served it: over rather
        # than under, the cloud's own price list its residual.
        CLOUD_REGIONAL: Placed(1.1, _BEFORE_45),
        # The same page and "Data residency": Microsoft Foundry's US Data Zone deployments
        # cost 1.1x, as US-only inference does, on Claude 4.6 and later models.
        FOUNDRY_ZONE: Placed(1.1, _BEFORE_46),
    }
)

#: The hosts taken for OpenAI's data-residency endpoints: a regional prefix before
#: api.openai.com, as the same guide lists them (us, eu, au, in, jp, ca, sg, kr, gb, ae) -- and
#: any other prefix there, so that a region added later is priced over rather than under.
_RESIDENT = re.compile(r"[a-z0-9-]+\.api\.openai\.com")

#: What a service tier is marked as whose name could be read as something else -- a number, as a
#: long-context line is, or one with a mark's own `>` in it: a tier nothing here prices.
_OTHER = "other"

#: Where a `contextRange` sets a floor under the prompt, which makes its item a dearer tier
#: rather than the standard one: `input > 272k tokens`, `input >= 32k tokens`, `32k < input
#: <= 128k tokens`, `256k < prompt <= 1M tokens`. A range with only a ceiling, `all`, or one
#: this does not read is the standard price.
_FLOOR = re.compile(
    r"([\d.]+)\s*([km]?)\s*<\s*(?:input|prompt)"
    r"|(?:input|prompt)\s*(>=?)\s*([\d.]+)\s*([km]?)",
    re.IGNORECASE,
)
_SCALE = {"": 1, "k": 1_000, "m": 1_000_000}

#: A trailing scrap that names a release rather than a model. Tried one at a time and then
#: together, so that a model listed with its date intact still matches itself first.
_DATED = re.compile(r"[-@_](?:19|20)\d{2}-?\d{2}-?\d{2}$")
_VERSIONED = re.compile(r"[-@]v\d+$")
_LATEST = re.compile(r"[-@](?:latest|stable)$")

#: What a CLI writes behind a model it runs in a window of a million tokens, which is the
#: same model at the same price, its tiers saying what a long prompt costs.
_WINDOW = re.compile(r"\[1m\]$")

#: Where a hosted deployment name ends and the model begins: `us.anthropic.claude-sonnet-5`
#: is Bedrock's spelling of a model this file lists as `claude-sonnet-5`.
_QUALIFIED = re.compile(r"^[a-z]+\.")

#: And where the route a gateway offers a model by ends. A gateway in front of several clouds
#: writes which cloud into the id -- `aws/anthropic/bedrock-claude-opus-5` is one machine's
#: way of saying `claude-opus-5` -- and where it goes is neither the model nor its price.
#: Tried only after the id as written, so a model listed under one of these words still wins.
_ROUTED = re.compile(r"^(?:bedrock|vertex|azure|aws|gcp)-")

#: A list with nothing on it, which is what nothing kept reads as.
_NOTHING: Mapping[str, Price] = MappingProxyType({})

_lock = threading.Lock()
#: What was last read off the disk, and the modification time it was read at -- so that a
#: refresh landing is picked up without the file being parsed again on every draw. Never
#: changed once read: a refresh puts another in its place, and a reading taken before it
#: (:class:`Listing`) goes on holding this one.
_listing: Mapping[str, Price] | PriceError | None = None
_read_from: tuple[str, float] | None = None
#: Why the list last fetched was refused, by where it would have been kept and where it was
#: fetched from: a list that is not kept is still one that was wrong, and serving what was
#: kept before it as though nothing had happened would hide that. Another home, or another
#: source -- `prices = false` among them -- is another list, which this says nothing of.
_refused: dict[tuple[str, str], str] = {}
#: Whether a fetch is already running, and when one was last attempted, by where it would be
#: kept and where it is fetched from: a source that is down must not be asked again on every
#: redraw of a screen, and another source -- one the setting was changed to -- is another
#: list, asked the next time anybody asks.
_fetching = False
_tried: dict[tuple[str, str], float] = {}
#: Set whenever no fetch is running, so that a caller who needs what one brings can wait on
#: one somebody else already started rather than starting a second.
_idle = threading.Event()
_idle.set()


class PriceError(ValueError):
    """The price list gives some model a price that is not a finite number of dollars.

    Raised by :func:`price` and :func:`cost` for as long as it does, whichever model is asked
    about: what the list is wrong about is not known to stop at the one model it was caught
    on. The message says which list, which model, and what to do about it.
    """


@dataclass(frozen=True, slots=True)
class Price:
    """What one model costs, per million tokens, as the list spells it.

    Read off the list as one that cannot be changed: what a run read when it started is
    what it prices by until it ends.

    Attributes:
      model: The id the list gives it, which is not necessarily the id the backend runs it
        under -- see :func:`price` for what the matching does and does not promise.
      provider: Who sells it.
      per_million: US dollars per million tokens, by the kind of token. A kind that is not
        here is one this model is not priced for, which is not the same as a free one -- a
        rate of nought is a free one. A `cache_write_1h` beside them is what a write to a
        one-hour cache costs, where the list sells one, `cache_write` being then a write to
        a five-minute one.
      tiers: What a request whose prompt is longer than a line costs instead, by the line in
        tokens, each priced the way `per_million` is. A kind a tier does not price costs there
        what it costs at the line below it, which is the standard price under the lowest.
    """

    model: str
    provider: str
    per_million: Mapping[str, float]
    tiers: Mapping[int, Mapping[str, float]] = field(
        default_factory=dict[int, "Mapping[str, float]"]
    )


def where() -> pathlib.Path:
    """Where what was fetched is kept.

    Returns:
      The file, under Humanize's directory for this machine: it is a copy of what anybody can
      fetch again, not anything of yours for machines sharing a home to share. It holds the
      newest version of the list and nothing else: the source carries three years of dated
      snapshots, and what a run costs is what it costs today.
    """
    return machine() / "prices.json"


@dataclass(frozen=True, slots=True)
class Quote:
    """What some tokens came to, and whether that is all they came to.

    Attributes:
      dollars: What the tokens the list prices came to, in US dollars: all they came to
        where `complete`, and otherwise a floor under it, never more than the truth.
      complete: Whether every token was priced as itself, at the model's own rate for its
        kind -- a rate of nought among them. A token billed as another kind by rule is
        priced as itself: reasoning is output, wherever a backend counts it. One the list
        gives no rate of its own is not, even where a floor was put under it: a cache write
        the list prices only as input is at least an input token, and how much more is not
        known.
      missing: What was not priced as itself, by the name it was counted under: a kind of
        token, `cache_write_1h` for the one-hour part of the cache writes, a kind past a
        long-context line the list has no tier at (`input>200000`), or a kind served at a
        service tier nothing here prices that model at (`output>fast`, `output>fast>200000`
        past a line). Every kind that spent anything, for a model nobody lists.
    """

    dollars: float
    complete: bool
    missing: tuple[str, ...] = ()


class Listing:
    """The price list, as it was kept when it was read: one reading of it, never read again.

    What a run prices everything of its own by for its whole life -- what its turns are
    counted to have cost, the dearness a balance of models picks the cheapest by, the
    long-context lines its drivers mark requests past, and the money its frontends say -- so
    that a refresh landing while it goes changes nothing in it. Nothing in it can be changed.
    """

    __slots__ = ("_index",)

    def __init__(self, index: Mapping[str, Price]) -> None:
        """Holds one reading: every listed model under every spelling of it (:func:`read`)."""
        self._index = index

    def price(self, model: str) -> Price | None:
        """What one model costs, if the list lists it.

        The match is exact once both names are stripped to what they have in common: the
        account or provider a backend writes in front of a model, the release date or the
        long window (`[1m]`) it writes behind one, and the punctuation two spellings of one
        model disagree about. `anthropic/claude-sonnet-5`, `claude-sonnet-5[1m]` and
        `us.anthropic.claude-sonnet-5-v1:0` are all `claude-sonnet-5`, and
        `claude-haiku-4-5-20251001` is `claude-haiku-4.5` -- unless the list gives the
        spelling itself, which then wins.

        Nothing here guesses. A near miss is a miss: `gpt-5` is not `gpt-5.6-sol`, and a model
        the list has never heard of answers nothing rather than the price of its neighbour.
        Nor does it pick a tier: what a request past a model's long-context line, or served at
        a dearer service tier, costs is worked out by :meth:`tiered` and :meth:`quote`.

        Args:
          model: The model as whatever counted the tokens spelled it.

        Returns:
          Its price, or None where the list does not have it -- which is the ordinary answer,
          the list being a few dozen models and Humanize driving whatever CLI you have.
        """
        for key in _keys(model):
            found = self._index.get(key)
            if found is not None:
                return found
        return None

    def tiered(
        self,
        request: Mapping[str, float],
        model: str,
        *,
        hour: float = 0.0,
        tier: str = "",
        place: str = "",
    ) -> dict[str, float]:
        """Which of one request's tokens the list prices at a tier other than the standard one.

        A long-context tier is a price for the whole of a request whose prompt -- its input,
        cached or not -- is longer than the tier's line, and a service tier one for the whole
        of a request served at it, so each is only ever read off one request at a time: a
        turn's tokens added up say nothing of how long any one prompt was, or how fast any one
        answer came.

        Args:
          request: One request's tokens, by kind.
          model: What it was spent on.
          hour: How many of its cache writes went to a one-hour cache, which a tier prices
            too.
          tier: The service tier it was served at, as its provider names it -- `fast` -- or ""
            for the standard one.
          place: Where it was served from, as :data:`_PLACED` names a place its provider
            charges more for -- :data:`OPENAI_RESIDENCY`, :data:`ANTHROPIC_US`,
            :data:`CLOUD_REGIONAL`, :data:`FOUNDRY_ZONE` -- or "" for anywhere else.

        Returns:
          Its tokens by kind, each under `<kind>><line>` for every line its prompt is past,
          to be handed to :meth:`quote` beside the kinds they are counted in: what is past
          one line and not the next is priced at that line, so a request told of again, past
          a higher line than before, is told by what each of its marks rises by. A request
          served at a service tier has them under `<kind>><tier>` instead, priced at that
          tier's multiple of the standard rates -- and, past a line, under
          `<kind>><tier>><line>` for every line it is past, priced by its provider's rule for
          a tier past a line (:class:`Served`). A request served from a place has every kind
          of it under `<kind>>@<place>` too, which multiplies all it comes to. Empty for a
          request at the standard tier under every line and from no such place, and for a
          model nobody lists -- which :meth:`quote` is the one to say.
        """
        listed = self.price(model)
        if listed is None:
            return {}
        prompt = sum(
            request.get(kind, 0.0) for kind in ("input", "cache_read", "cache_write")
        )
        lines = [str(line) for line in sorted(listed.tiers) if prompt > line]
        if tier and (not _serving(tier) or ">" in tier):
            tier = _OTHER  # never to be read as a line, or as a tier past one
        # Served at a dearer tier, a request is marked at the tier, and past a line at the tier
        # and that line, and never at a line alone: the providers price a tier past a line
        # two ways -- Anthropic at its multiple of the standard rate across the whole window,
        # OpenAI at its multiple of the line's -- and a surcharge read off the line alone
        # could say more than the request cost.
        marks = ([f"{tier}>{line}" for line in lines] or [tier]) if tier else lines
        marked: dict[str, float] = {}
        for mark in marks:
            marked |= {
                f"{kind}>{mark}": tokens
                for kind, tokens in request.items()
                if kind in _PRICED and tokens > 0
            }
            if hour > 0:
                marked[f"{_HOUR}>{mark}"] = hour
        if place:
            marked |= {
                f"{kind}>@{place}": tokens
                for kind, tokens in request.items()
                if kind in _PRICED and tokens > 0
            }
            if hour > 0:
                marked[f"{_HOUR}>@{place}"] = hour
        return marked

    def quote(
        self,
        usage: Mapping[str, float],
        model: str,
        *,
        hour: float = 0.0,
        tiered: Mapping[str, float] | None = None,
    ) -> Quote:
        """What some tokens came to, in US dollars, and whether that is all of it.

        Args:
          usage: Tokens by kind, as `hmz.coganchor.agents.Usage` counts them.
          model: What they were spent on.
          hour: How many cache writes went to a cache kept for an hour, which the list prices
            above a write to one kept for five minutes. What they cost beyond a five-minute
            write is added where the list gives a one-hour price, and is missing where it
            does not. Those writes themselves are counted in `cache_write`, of this reckoning
            or of an earlier one: a turn may say which cache its writes went to only after
            they were counted.
          tiered: Which of those tokens were spent by requests past a long-context line, or
            served at a dearer service tier, as :meth:`tiered` names them, under every line
            each was past. They are counted in `usage` too; what is past a line and not the
            next is priced at that line, and what its rates charge beyond the standard ones is
            added -- nothing for a kind no tier up to it prices, which costs there what it
            costs below. What was served at a service tier this model has a price at is
            priced at it, its multiple of the rate each kind was counted at -- past a line, of
            the line's rate or of the standard one, by its provider's rule (:class:`Served`);
            at any other tier it counts for no money and is not known. One-hour writes past a
            line or at a tier are counted in `hour` too, and what the line or the tier charges
            for them beyond the standard one-hour surcharge is added the same way. What was
            served from a place its provider charges more for (`<kind>>@<place>`) multiplies
            all of it (:class:`Placed`), and a place nothing here knows is not known.

        Returns:
          The quote: complete, at nought dollars, for no tokens at all.
        """
        return _reckoned(self.price(model), usage, hour, tiered)[0]


def _reckoned(
    listed: Price | None,
    usage: Mapping[str, float],
    hour: float,
    tiered: Mapping[str, float] | None,
) -> tuple[Quote, bool]:
    """What some tokens came to at one model's price, and whether anything in it was priced.

    See :meth:`Listing.quote`, of which this is the reckoning; `listed` is None for a model
    nobody lists.
    """
    spent = [kind for kind, tokens in usage.items() if tokens > 0]
    if hour > 0:
        spent.append(_HOUR)
    spent += [kind for kind, tokens in (tiered or {}).items() if tokens > 0]
    if listed is None:
        return Quote(0.0, not spent, tuple(spent)), False
    per = listed.per_million
    total = 0.0
    priced = False
    missing: list[str] = []
    # What was served at a service tier nothing here prices this model at, or at one past a
    # long-context line its provider has no rule here for, by kind: priced at nothing, since
    # its standard price is no floor under it -- a Batch request costs half.
    unserved: dict[str, float] = {}
    # What was served at a tier past a line, by kind and tier, and by line: a request is marked
    # at every line it is past, so the most marked at any of them is all of those requests.
    lined: dict[tuple[str, str], dict[str, float]] = {}
    # Where requests were served from, by place: every kind of such a request is marked there.
    places: dict[str, list[str]] = {}
    for marked, tokens in (tiered or {}).items():
        kind, _, mark = marked.partition(">")
        if mark.startswith("@"):
            places.setdefault(mark[1:], []).append(marked)
            continue
        if tokens <= 0 or not _serving(mark):
            continue
        tier, _, line = mark.partition(">")
        if line:
            lined.setdefault((kind, tier), {})[line] = tokens
        elif _served(listed, tier) is None:
            unserved[kind] = unserved.get(kind, 0.0) + tokens
    for (kind, tier), at_lines in lined.items():
        if _served(listed, tier) is None:
            unserved[kind] = unserved.get(kind, 0.0) + max(at_lines.values())
    for kind, tokens in usage.items():
        if tokens <= 0:
            continue
        billed = _BILLED.get(kind, kind)
        if billed not in per:
            # Not priced as itself: under a floor where one cannot overstate it, else not
            # at all.
            missing.append(kind)
        rate = per.get(_named(per, kind))
        counted = tokens - unserved.get(kind, 0.0)
        if rate is not None and counted > 0:
            # Priced only where something was actually priced. A reckoning whose priced
            # kinds are all empty has nothing to say about a bill, and `$0.00` of it would
            # say the run was free.
            priced = True
            total += _dollars(counted, rate)
    # What each kind costs at each line: what it costs below it, where the tier there does not
    # price it.
    lines = sorted(listed.tiers)
    at: dict[int, Mapping[str, float]] = {}
    held: Mapping[str, float] = per
    for line in lines:
        held = at[line] = {**held, **listed.tiers[line]}
    if hour > 0:
        if (surcharge := _surcharge(per)) is not None:
            # What a one-hour write costs beyond the five-minute price it was counted at: none
            # of the writes served at a tier nothing prices, which may be one-hour writes
            # whether or not anything marked them so, so as many as those could hold are not
            # priced.
            unpriced = max(unserved.get("cache_write", 0.0), unserved.get(_HOUR, 0.0))
            if (counted := hour - unpriced) > 0:
                priced = True
                total += _dollars(counted, surcharge)
        elif hour > max(
            (
                tokens
                for marked, tokens in (tiered or {}).items()
                if marked.partition(">")[0] == _HOUR
                and marked.partition(">")[2].isdigit()
            ),
            default=0.0,
        ):
            # Some of them under every line, where the list sells no one-hour write: past
            # one, the tier's own price is what they cost (below). Every write past a line is
            # marked past the lowest, so the most marked past any line is all of them.
            missing.append(_HOUR)
    past: dict[str, dict[int, float]] = {}
    for marked, tokens in (tiered or {}).items():
        kind, _, mark = marked.partition(">")
        if mark.startswith("@") or ">" in mark:
            continue  # a place, or a tier past a line: reckoned below
        if mark.isdigit() and int(mark) in at:
            past.setdefault(kind, {})[int(mark)] = tokens
            continue
        served = _served(listed, mark)
        if served is None:
            if tokens > 0:
                # A line this list has no tier at, or a service tier nothing here prices
                # this model at there: nothing here can price either, and what was served at
                # such a tier is priced at nothing above.
                missing.append(marked)
            continue
        # Served at a dearer tier: its multiple of the rate each kind was counted at, beyond
        # that rate -- and of the standard one-hour surcharge, for the one-hour writes. A kind
        # with no rate of its own is named above, and nothing is added for it here.
        rate = _surcharge(per) if kind == _HOUR else per.get(_named(per, kind))
        if rate is not None and tokens > 0:
            priced = True
            total += _dollars(tokens, (served.multiple - 1.0) * rate)
    for (kind, tier), at_lines in lined.items():
        served = _served(listed, tier)
        if served is None:
            # Priced at nothing above, and named.
            missing.extend(f"{kind}>{tier}>{line}" for line in at_lines)
            continue
        cheaper = _surcharge(per) if kind == _HOUR else per.get(_named(per, kind))
        if not served.of_line:
            # Anthropic's rule: the tier's multiple of the standard rate across the whole
            # window, whatever line the prompt is past.
            if cheaper is not None:
                priced = True
                total += _dollars(
                    max(at_lines.values()), (served.multiple - 1.0) * cheaper
                )
            continue
        # OpenAI's rule: the tier's multiple of the rate for the same context length, each band
        # -- what ended past this line and short of the next -- at its own line's rate.
        known = sorted(
            int(line) for line in at_lines if line.isdigit() and int(line) in at
        )
        if len(known) != len(at_lines):
            missing.extend(
                f"{kind}>{tier}>{line}"
                for line in at_lines
                if not (line.isdigit() and int(line) in at)
            )
        for nth, line in enumerate(known):
            above = at_lines[str(known[nth + 1])] if nth + 1 < len(known) else 0.0
            band = at_lines[str(line)] - above
            if not band:
                continue
            line_rate = (
                _surcharge(at[line])
                if kind == _HOUR
                else at[line].get(_named(per, kind))
            )
            if line_rate is None or cheaper is None:
                missing.append(f"{kind}>{tier}>{line}")
                continue
            priced = True
            total += _dollars(band, served.multiple * line_rate - cheaper)
    for kind, marked in past.items():
        named = _named(per, kind)
        for nth, line in enumerate(lines):
            # What ended past this line and short of the next: a request is marked past
            # every line its prompt is past, so this is what was past the one and not the
            # other. Each band is priced at its own line over the standard price, as a
            # request past that line alone would be.
            above = marked.get(lines[nth + 1], 0.0) if nth + 1 < len(lines) else 0.0
            band = marked.get(line, 0.0) - above
            if not band:
                continue
            if kind == _HOUR:
                # The one-hour surcharge, counted above at the standard price's.
                dearer, cheaper = _surcharge(at[line]), _surcharge(per) or 0.0
                if dearer is None:
                    # Sold for an hour neither past the line nor under it.
                    missing.append(f"{kind}>{line}")
                    continue
            else:
                # At the line's price for what the standard price was read off: nothing
                # where neither prices it.
                dearer, cheaper = at[line].get(named), per.get(named)
            if dearer is not None and cheaper is not None:
                # What the line charges for these beyond the standard price they were
                # counted at.
                priced = True
                total += _dollars(band, dearer - cheaper)
    # Served from a place its provider charges more for: that multiple of all of it, every
    # kind, tier and line -- one place apiece, which two at once would not be.
    if len(places) > 1:
        missing.extend(mark for marks in places.values() for mark in marks)
    elif places:
        ((place, marks),) = places.items()
        multiple = _place_multiple(listed, place)
        if multiple is None:
            missing.extend(marks)
        else:
            total *= multiple
    # A sum past what a float holds is no sum of dollars, however each part of it was priced.
    return Quote(total, not missing and math.isfinite(total), tuple(missing)), priced


def _dollars(tokens: float, rate: float) -> float:
    """What some tokens come to at a rate per million.

    Rounded as it always was, so that a budget spent to the cent is spent; the rate scaled
    first only where the product itself is past what a float holds, which the dollars it
    comes to need not be.
    """
    product = tokens * rate
    if math.isfinite(product):
        return product / _MILLION
    return tokens * (rate / _MILLION)


def published(document: Mapping[str, Any]) -> Listing:
    """The prices of a list in the form its source publishes it, read from no file.

    Args:
      document: The whole document. One that is no price list, an empty one among them,
        prices nothing.

    Raises:
      PriceError: If it prices a model at something not a finite number.
    """
    return Listing(_index_of(_trim(dict(document), "", "") or {}))


def read() -> Listing:
    """The price list as it is kept now, read once: what a run prices by for its whole life.

    Reads what was already kept and never reaches for the network: a run that a cost cap is
    to hold asks for a stale or missing list first (:func:`ready`).

    Returns:
      The reading, which a refresh landing later changes nothing in. Empty where nothing is
      kept, or nothing of this user's alone can be.

    Raises:
      PriceError: If the list gives any model a price that is not a finite number.
    """
    return Listing(_index())


def price(model: str) -> Price | None:
    """What one model costs, if anybody lists it, as the list is kept now (:meth:`Listing.price`).

    Raises:
      PriceError: If the list gives any model a price that is not a finite number.
    """
    return read().price(model)


def tiered(
    request: Mapping[str, float],
    model: str,
    *,
    hour: float = 0.0,
    tier: str = "",
    place: str = "",
) -> dict[str, float]:
    """Which of one request's tokens the list kept now prices at a tier not the standard one.

    As :meth:`Listing.tiered` says, and empty for a list that cannot be read -- which
    :func:`cost` is the one to say.
    """
    try:
        listing = read()
    except PriceError:
        return {}
    return listing.tiered(request, model, hour=hour, tier=tier, place=place)


def placed(base_url: str) -> str:
    """The place a request sent to an endpoint is served from, as :data:`_PLACED` names one.

    Args:
      base_url: Where the requests go, as a provider's settings name it.

    Returns:
      :data:`OPENAI_RESIDENCY` for one of OpenAI's data-residency hosts, and "" for any
      other, which this module charges nothing more for.
    """
    from urllib.parse import urlsplit

    host = (urlsplit(base_url).hostname or "").lower()
    return OPENAI_RESIDENCY if _RESIDENT.fullmatch(host) else ""


def cost(
    usage: Mapping[str, float],
    model: str,
    *,
    hour: float = 0.0,
    tiered: Mapping[str, float] | None = None,
) -> float | None:
    """What some tokens came to, in US dollars, as the list is kept now: a floor.

    As :meth:`Listing.quote` reckons it, for a figure that is only ever shown as one -- what
    a run is held to is quoted whole, its completeness with it.

    Returns:
      The money, or None both for a model nobody lists and for a reckoning none of whose
      kinds this model is priced for -- a caller MUST show either as tokens alone rather than
      as nothing spent. A kind that is not priced adds nothing, so what comes back is what the
      priced kinds came to: a floor, and never more than the truth.

    Raises:
      PriceError: If the list gives any model a price that is not a finite number.
    """
    quote, priced = _reckoned(read().price(model), usage, hour, tiered)
    return quote.dollars if priced else None


def _surcharge(per: Mapping[str, float]) -> float | None:
    """What a one-hour cache write costs per million beyond a five-minute one, if priced."""
    dearer, cheaper = per.get(_HOUR), per.get("cache_write")
    return None if dearer is None or cheaper is None else dearer - cheaper


def _serving(mark: str) -> bool:
    """Whether what a mark is past is a service tier, which a word names, and not a line.

    `fast` and `fast>200000` are; `200000` is a long-context line, and `?` one nobody knows.
    """
    return mark[:1].isalpha()


def _served(listed: Price, tier: str) -> Served | None:
    """What a request of one model served at one service tier costs, by its standard rates.

    What :data:`_SERVED` gives that model at that tier, the model matched as the list names
    it, its punctuation aside; None for a tier or a model it does not give.
    """
    served = _SERVED.get(tier, {})
    return next(
        (
            said
            for model, said in served.items()
            if _squash(model) == _squash(listed.model)
        ),
        None,
    )


def _place_multiple(listed: Price, place: str) -> float | None:
    """What all of a request of one model served from one place costs, as a multiple.

    :data:`_PLACED`'s multiple, or 1 for a model it names as released before its rule; None
    for a place nothing here knows.
    """
    said = _PLACED.get(place)
    if said is None:
        return None
    # Against every spelling the list's own name for it comes in -- a dated one among them, as
    # a list may give a model -- so that a release before the rule is one however listed.
    spellings = set(_keys(listed.model))
    if any(_squash(model) in spellings for model in said.before):
        return 1.0
    return said.multiple


def _named(per: Mapping[str, float], kind: str) -> str:
    """What one kind is priced as, as billed and where not priced as itself."""
    named = _BILLED.get(kind, kind)
    return named if named in per else _INSTEAD.get(named, "")


def refresh(*, wait: bool = False) -> bool:
    """Fetches the list again, if what is kept has got old.

    Asked for by whoever has the time for it -- the interface as it opens, a run as it
    starts -- and never by the drawing of a figure. It runs on a thread of its own, it is
    conditional on the etag of what is already here, and every way it can go wrong ends with
    what was kept still being served: a price list that could stop a run would be worth less
    than no price list. Save one: a list that gives a price that is not a finite number is
    not kept, and :func:`price` and :func:`cost` raise :class:`PriceError` until a fetch
    brings one that does not.

    Args:
      wait: Whether to fetch on this thread instead of on one of its own. For a caller that
        has somewhere to report the answer, and for a test.

    Returns:
      Whether the list was fetched and kept, which is only ever answered for a caller that
      waited: one left running answers False because it has not happened yet.
    """
    global _fetching  # noqa: PLW0603 -- one list per process, held beside it
    whence = _whence()
    if not whence:
        return False  # somebody has said not to reach for it at all
    now = time.monotonic()
    asked = _asked(whence)
    with _lock:
        if _fetching or _waiting(asked, now):
            return False
        if not wait and _fresh():
            return False  # what is kept is new enough to go on serving
        _fetching = True
        _tried[asked] = now
        _idle.clear()
    if wait:
        try:
            return _fetch(whence)
        finally:
            _release()
    threading.Thread(target=_fetching_now, args=(whence,), daemon=True).start()
    return False


def _fetching_now(whence: str) -> None:
    """Fetches on the thread this was started on, and lets go however it goes."""
    try:
        _fetch(whence)
    finally:
        _release()


def _release() -> None:
    """Marks the fetch as over, so that the next stale read may make another."""
    global _fetching  # noqa: PLW0603 -- one list per process, held beside it
    with _lock:
        _fetching = False
        _idle.set()


def ready(*, stopped: Callable[[], bool] | None = None) -> bool:
    """Brings what is kept up to date before a run that a cost cap is to hold.

    A cap in dollars can only stop what can be priced, and a machine that has only ever run
    `hmz run` has never opened the interface that fetches the list in the background -- so a
    run that is about to be held to one asks for it here, before its first turn. Only where
    what is kept is stale or missing, and on the rules :func:`refresh` keeps: refusable, and
    tried at most once an hour in a process. The fetch is on a thread of its own, a fetch
    already in the air is waited on rather than doubled, and the wait is held to the fetch's
    own timeout by the clock -- one that outlasts it lands for the turns after the first.
    Every way it goes wrong leaves what was kept serving, and none of them stops the run but
    the one :class:`PriceError` is for.

    Args:
      stopped: Asked as it waits, so that a run stopped in the meantime is not held up.

    Returns:
      Whether there is a list kept to price with now, however old.

    Raises:
      PriceError: If the list fetched, or the one kept, gives a price that is not a finite
        number.
    """
    if due():
        refresh()
        until = time.monotonic() + _WAITING
        while not _idle.wait(_GLANCE):
            if time.monotonic() >= until or (stopped is not None and stopped()):
                break
    return bool(_index())


def due() -> bool:
    """Whether a run held to a cost cap asks for the list before its first turn (:func:`ready`).

    It does where what is kept is stale or missing and fetching is not turned off: what a
    check that fetches nothing can answer of the kept list is then not what the run is
    priced by. Whether the fetch is made is :func:`refresh`'s to say, a source asked at most
    once an hour in a process -- the run's own, which may not be the one asking this.
    """
    return not _fresh() and bool(_whence())


def _asked(whence: str) -> tuple[str, str]:
    """What a fetch is held to the hour by: where it would be kept, and where it is from."""
    try:
        return (str(where()), whence)
    except OSError:
        return ("", whence)


def _waiting(asked: tuple[str, str], now: float) -> bool:
    """Whether a fetch of what `asked` names was tried within the hour, and must wait.

    Not while the source is refused: what is to be done about that is to fix it, and a source
    fixed is to be read the next time anybody asks. Under the lock.
    """
    tried = _tried.get(asked)
    return tried is not None and now - tried < STALE / 24 and asked not in _refused


def _whence() -> str:
    """The source, which the setting `prices` may point elsewhere or turn off entirely."""
    from hmz.coganchor._internal import settings

    return settings.source(WHENCE, otherwise=SOURCE)


def _fresh() -> bool:
    """Whether what is kept is new enough that fetching it again would buy nothing."""
    try:
        return time.time() - where().stat().st_mtime < STALE
    except OSError:
        return False


def _fetch(whence: str) -> bool:
    """Reads the source and keeps what it says, or leaves what is kept exactly as it was.

    Args:
      whence: The URL, or a path for a caller pointing this at a file.

    Returns:
      Whether what is kept is now the source's.
    """
    try:
        kept = where()
    except OSError:
        # Nowhere of this user's alone to keep it on this machine: nothing kept, nothing failed.
        return False
    _sweeps(kept)
    asked = (str(kept), whence)
    held = _held(kept)
    # The etag only where it belongs to the source being asked. Replayed at another, a 304
    # would date the first source's prices forward and go on serving them as this one's.
    was = str(held.get("etag") or "") if held.get("source") == whence else ""
    try:
        if "://" not in whence:
            body, etag = _from_file(whence)
        else:
            body, etag = _over_http(whence, was)
    except _Unchanged:
        # The etag matched, so what is here is the source's: dated forward rather than
        # written again, which is what stops the next read fetching it all over.
        with contextlib.suppress(OSError):
            os.utime(kept)
        _refused.pop(asked, None)
        return True
    except (OSError, http.client.HTTPException, urllib.error.URLError, ValueError):
        # The network is gone, the file is, or the answer stopped half way through. Every
        # one of them leaves what was kept still serving: nothing here may fail a run.
        return False
    try:
        loaded: object = json.loads(body)
    except ValueError:
        return False
    try:
        trimmed = _trim(loaded, whence, etag)
    except PriceError as why:
        # Not kept, so that the list kept before it goes on being a list of numbers -- and
        # not dropped either: it is what the source says now, and every price is refused
        # until it says something else.
        _refused[asked] = f"the price list at {whence} {why}"
        return False
    if trimmed is None:
        return False  # not the shape this reads, or not priced in dollars a token
    _refused.pop(asked, None)
    return _keep(kept, trimmed)


class _Unchanged(Exception):  # noqa: N818 -- an answer rather than a failure
    """The source says what is already kept here is what it has."""


def _over_http(whence: str, etag: str) -> tuple[bytes, str]:
    """Fetches the list, asking for it only if it has changed.

    Args:
      whence: The URL.
      etag: What the copy already here came back with, or nothing.

    Returns:
      The body and the etag to keep beside it.

    Raises:
      _Unchanged: If the source says what is kept is current.
    """
    asked = urllib.request.Request(  # noqa: S310 -- the scheme is checked below
        whence, headers={"Accept": "application/json", "User-Agent": "humanize"}
    )
    if asked.type not in {"http", "https"}:
        msg = f"prices come over http, not {asked.type}"
        raise ValueError(msg)
    if etag:
        asked.add_header("If-None-Match", etag)
    try:
        with urllib.request.urlopen(asked, timeout=_WAITING) as answer:  # noqa: S310
            return answer.read(_MOST), str(answer.headers.get("ETag") or "")
    except urllib.error.HTTPError as why:
        if why.code == 304:  # noqa: PLR2004 -- not modified, which is the good answer
            raise _Unchanged from why
        raise


def _from_file(whence: str) -> tuple[bytes, str]:
    """Reads the list off the disk, for whoever pointed this at a copy of it."""
    return pathlib.Path(whence).read_bytes(), ""


def _trim(loaded: object, whence: str, etag: str) -> dict[str, Any] | None:
    """Cuts the source down to the prices, and refuses anything it cannot read as money.

    The file is three years of dated snapshots and every modality each model takes, of which
    what is wanted is the newest version's per-token prices. Keeping the rest would be two
    and a half megabytes parsed at every start for nothing.

    Args:
      loaded: The whole document.
      whence: Where it came from, kept so that a cache filled from a copy says so.
      etag: What to send back next time.

    Returns:
      What to keep, or None for a document this cannot read -- which includes one priced in
      another currency or by another unit. Showing the wrong money is worse than none. A
      single price given in yuan is turned into dollars at the list's own `exchangeRate`, or
      left out where the list gives no usable rate.

    Raises:
      PriceError: If the newest version prices a model at something not a finite number.
    """
    if not isinstance(loaded, dict):
        return None
    said = cast("dict[str, Any]", loaded)
    if str(said.get("currency") or "") != "USD":
        return None
    if "1M" not in str(said.get("unit") or ""):
        return None
    versions: object = said.get("versions")
    if not isinstance(versions, list) or not versions:
        return None
    # By its date rather than by its place in the list. The source writes them newest first
    # today; a source that one day appended instead would otherwise have Humanize quietly
    # serving three-year-old prices, with nothing anywhere to notice it by.
    listed: dict[str, Any] | None = None
    latest = ""
    for one in cast("list[Any]", versions):
        if not isinstance(one, dict):
            continue
        version = cast("dict[str, Any]", one)
        when = str(version.get("date") or "")
        if listed is None or when > latest:
            listed, latest = version, when
    if listed is None:
        return None
    rates = _rates(said.get("exchangeRate"))
    every: object = listed.get("models")
    models: dict[str, Any] = {}
    for one in cast("list[Any]", every) if isinstance(every, list) else []:
        if not isinstance(one, dict):
            continue
        model = cast("dict[str, Any]", one)
        named = str(model.get("id") or "")
        tiers = _per_million(model.get("pricingItems") or [], named, rates)
        if named and (per := tiers.pop(0, None)):
            models[named] = {
                "provider": str(model.get("provider") or ""),
                "name": str(model.get("name") or ""),
                "per_million": per,
                **(
                    {"tiers": {str(line): one for line, one in sorted(tiers.items())}}
                    if tiers
                    else {}
                ),
            }
    if not models:
        return None
    return {
        "source": whence,
        "etag": etag,
        "fetched": time.time(),
        "date": str(listed.get("date") or ""),
        "models": models,
    }


def _rates(said: object) -> dict[str, float]:
    """How many of each currency the list says a dollar buys, dollars included.

    The list is in dollars but prices some models in yuan, each such item marked with its
    `currency`, and gives the one rate between the two as `{"pair": "USD/CNY", "usdCny": …}`.

    Args:
      said: The list's `exchangeRate`.

    Returns:
      Units of each currency per dollar: always dollars, and yuan where the rate is a finite
      number above nought.
    """
    rates = {"USD": 1.0}
    if not isinstance(said, dict):
        return rates
    given = cast("dict[str, Any]", said)
    rate: object = given.get("usdCny")
    if (
        given.get("pair") == "USD/CNY"
        and isinstance(rate, (int, float))
        and not isinstance(rate, bool)
        and math.isfinite(rate)
        and rate > 0
    ):
        rates["CNY"] = float(rate)
    return rates


def _per_million(
    items: object, named: str, rates: dict[str, float]
) -> dict[int, dict[str, float]]:
    """What one model costs per million tokens, by context tier and kind.

    Each item goes to the tier its `contextRange` puts a floor under -- the line a prompt
    must be longer than, `0` for the standard price -- and within a tier the first entry for
    a kind wins. One model carries several per tier, one per cache duration: a cache write
    the list says is to a cache kept for an hour is kept beside `cache_write` as
    `cache_write_1h`, which is the five-minute price whichever order the two are written in,
    since the backends that sell both say which was bought.

    An item in another currency is turned into dollars at its rate, and one in a currency
    with no rate is skipped as though it were not there: a figure in yuan read as dollars is
    several times the price.

    Args:
      items: The model's `pricingItems`.
      named: The model, for the error.
      rates: Units of each currency per dollar, as `_rates` gives them.

    Returns:
      Dollars per million tokens, by the line each tier is above and the kind Humanize
      counts them under; a tier nothing was priced at is not there.

    Raises:
      PriceError: If a kind Humanize counts is priced at something not a finite number.
    """
    tiers: dict[int, dict[str, float]] = {}
    if not isinstance(items, list):
        return tiers
    for one in cast("list[Any]", items):
        if not isinstance(one, dict):
            continue
        item = cast("dict[str, Any]", one)
        kind = _CATEGORIES.get(str(item.get("category") or ""))
        conditions: object = item.get("conditions")
        if (
            kind == "cache_write"
            and isinstance(conditions, dict)
            and cast("dict[str, Any]", conditions).get("cacheDuration") == "1h"
        ):
            kind = _HOUR
        asked: object = item.get("price")
        if kind is None or not isinstance(asked, (int, float)):
            continue
        if isinstance(asked, bool):
            continue
        rate = _finite(named, kind, asked)
        exchange = rates.get(str(item.get("currency") or "USD"))
        per = tiers.setdefault(_line(item.get("conditions")), {})
        if rate < 0 or exchange is None or kind in per:
            continue
        per[kind] = rate / exchange
    return {line: per for line, per in tiers.items() if per}


def _line(conditions: object) -> int:
    """The line in tokens an item's `contextRange` says a prompt is longer than, or `0`.

    `>= 32k` is past 31,999, which is the same prompts as `32k <=`.
    """
    if not isinstance(conditions, dict):
        return 0
    said = str(cast("dict[str, Any]", conditions).get("contextRange") or "")
    floor = _FLOOR.search(said)
    if floor is None:
        return 0
    try:
        if floor[1]:
            return int(float(floor[1]) * _SCALE[floor[2].lower()])
        line = int(float(floor[4]) * _SCALE[floor[5].lower()])
    except ValueError:
        return 0  # `1.2.3k`, which says no line at all
    return line - 1 if floor[3] == ">=" else line


def _finite(named: str, kind: str, rate: float) -> float:
    """A rate as a float, refused where it is not a finite number.

    Args:
      named: The model, for the error.
      kind: The kind of token, likewise.
      rate: As JSON read it: `NaN`, an infinity, or an integer too big for a float among
        what it may be.

    Returns:
      The rate.

    Raises:
      PriceError: If it is not a finite number, naming the model and what to do about it.
    """
    try:
        dollars = float(rate)
    except OverflowError:
        dollars = math.inf
    if not math.isfinite(dollars):
        msg = (
            f"prices {named}'s {kind} tokens at {dollars!r} dollars, which is not a "
            f"number; point the setting {WHENCE} at a list that prices it, or set it to false"
        )
        raise PriceError(msg)
    return dollars


def _keep(kept: pathlib.Path, trimmed: dict[str, Any]) -> bool:
    """Writes what was fetched, whole or not at all.

    Through :func:`hmz.atomic.writes`: two Humanize processes refresh this on their
    own clocks, and a reader must never see half a file -- nor a writer find its copy beside
    it already moved away by the other's.

    Args:
      kept: Where it goes.
      trimmed: What to write.

    Returns:
      Whether it landed.
    """
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        atomic.writes(kept, json.dumps(trimmed))
    except OSError:
        return False
    with _lock:
        global _read_from  # noqa: PLW0603 -- one list per process, held beside it
        _read_from = None  # so the next read picks this up rather than what it holds
    return True


def _sweeps(kept: pathlib.Path) -> None:
    """Takes away the copies a process died half way through writing beside the list.

    A fetch runs on a thread nothing waits for, so a process that exits mid-write leaves its
    copy behind: `.prices.json.<random>.new` as written now, and `prices.json.<pid>` as it
    was written before. Only ones left long enough that nobody can still be writing them, and
    only here, on the fetch's own thread -- reading a price stays one file read.
    """
    now = time.time()
    for left in (
        *kept.parent.glob(f".{kept.name}.*.new"),
        *kept.parent.glob(f"{kept.name}.*"),
    ):
        with contextlib.suppress(OSError):
            if now - left.stat().st_mtime > _ABANDONED:
                left.unlink()


def _held(kept: pathlib.Path) -> dict[str, Any]:
    """What is on the disk now, as it was written -- or nothing, for every way that fails."""
    try:
        loaded: object = json.loads(kept.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast("dict[str, Any]", loaded) if isinstance(loaded, dict) else {}


def _index() -> Mapping[str, Price]:
    """The prices as they were last kept, read once and then held.

    Re-read when the file under it has moved, which is how a refresh landing on a thread of
    its own reaches a screen that is already drawing figures.

    Returns:
      One entry per way of spelling a model that is listed, which is what `price` looks in:
      never changed once read, so that a reading of it is one for good.

    Raises:
      PriceError: If the list last fetched, or the one kept, gives a price that is not a
        finite number.
    """
    global _listing, _read_from  # noqa: PLW0603 -- one list per process, held beside it
    try:
        kept = where()
    except OSError:
        # The machine's directory is not this user's alone, so nothing in it is read as theirs.
        return _NOTHING
    try:
        stamp = kept.stat().st_mtime
    except OSError:
        stamp = 0.0
    # The path as well as the time it was written: a home moved out from under this -- which
    # is what a suite does to every test -- is another list, however old either of them is.
    at = (str(kept), stamp)
    with _lock:
        if refused := _refused.get((str(kept), _whence())):
            raise PriceError(refused)
        if _listing is None or at != _read_from:
            _read_from = at
            try:
                _listing = _read(kept)
            except PriceError as why:
                _listing = why
        if isinstance(_listing, PriceError):
            raise PriceError(*_listing.args)
        return _listing


def _read(kept: pathlib.Path) -> Mapping[str, Price]:
    """Builds the lookup out of what was kept, as nothing can change it.

    Args:
      kept: The file.

    Returns:
      Every listed model under every spelling of it this can recognise. An id wins over a
      name, two models never being one because their display names squash the same.

    Raises:
      PriceError: If it prices a model at something not a finite number, which a list kept
        before such a list was refused may.
    """
    try:
        return _index_of(_held(kept))
    except PriceError as why:
        msg = f"the price list kept at {kept} {why}, or delete it"
        raise PriceError(msg) from None


def _index_of(held: Mapping[str, Any]) -> Mapping[str, Price]:
    """The lookup of a price list as it is kept, every model under every spelling of it."""
    models: object = held.get("models")
    if not isinstance(models, dict):
        return _NOTHING
    found: dict[str, Price] = {}
    for named, one in cast("dict[str, Any]", models).items():
        if not isinstance(one, dict):
            continue
        model = cast("dict[str, Any]", one)
        said: object = model.get("tiers")
        lines = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
        rates = _rates_of(named, model.get("per_million"))
        tiers = {
            int(line): tier
            for line, one in lines.items()
            if line.isdigit() and int(line) > 0 and (tier := _rates_of(named, one))
        }
        if not rates:
            continue
        priced = Price(
            model=str(named),
            provider=str(model.get("provider") or ""),
            per_million=MappingProxyType(rates),
            tiers=MappingProxyType(
                {line: MappingProxyType(tier) for line, tier in tiers.items()}
            ),
        )
        found[_squash(named)] = priced
        found.setdefault(_squash(str(model.get("name") or "")), priced)
    found.pop("", None)
    return MappingProxyType(found)


def _rates_of(named: str, per: object) -> dict[str, float]:
    """One `per_million` as kept, its numbers by kind, refused where one is not finite."""
    if not isinstance(per, dict):
        return {}
    return {
        str(kind): _finite(named, str(kind), rate)
        for kind, rate in cast("dict[str, Any]", per).items()
        if isinstance(rate, (int, float)) and not isinstance(rate, bool)
    }


def _keys(model: str) -> list[str]:
    """Every way this model might be written in the list, likeliest first.

    Args:
      model: The model as whatever counted the tokens spelled it.

    Returns:
      Squashed keys to look up, in the order to try them: the whole of it before the part
      after the provider, and each of those before the same with a release date or a version
      cut off it. Order matters, so that a model the list gives with its date intact -- and
      there are such -- matches itself rather than a shorter neighbour.
    """
    said = re.sub(r":\d+$", "", model.strip().lower())
    tries: list[str] = []
    # As written first, so that a model the list gives in its long window is that one, and
    # then as the model itself.
    for whole in dict.fromkeys(
        (
            said,
            said.rpartition("/")[2],
            _WINDOW.sub("", said),
            _WINDOW.sub("", said).rpartition("/")[2],
        )
    ):
        bare = _QUALIFIED.sub("", _QUALIFIED.sub("", whole))
        for one in (whole, bare, _ROUTED.sub("", bare)):
            for cut in (
                one,
                _LATEST.sub("", one),
                _VERSIONED.sub("", one),
                _DATED.sub("", one),
                _DATED.sub("", _VERSIONED.sub("", _LATEST.sub("", one))),
            ):
                key = _squash(cut)
                if key and key not in tries:
                    tries.append(key)
    return tries


def _squash(named: str) -> str:
    """One spelling of a model, cut to the letters and digits two spellings would share.

    `claude-haiku-4-5` and `Claude Haiku 4.5` are one model written by two people who
    disagreed about punctuation, and nothing but punctuation.
    """
    return re.sub(r"[^a-z0-9]", "", named.lower())
