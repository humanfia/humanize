"""What each backend runs, asked of the backend itself and kept until it is asked again.

A model id is not a fact anybody can write down. It is whatever that CLI shipped this week,
and which of them a turn may name depends on the account it runs as: a subscription, a key and
somebody's gateway are three catalogues under one command. So there is no list here. Each
backend is asked, in whatever way that backend offers being asked -- a control request, a debug
command, a provider dump, a table -- and what it says is kept per account.

Except that a CLI pointed at somebody's endpoint answers with the models *it* ships. It has no
way not to: nothing it enumerates ever went and looked at the other end of the base URL it was
handed. That answer is wrong the moment it is given, however recently it was taken, and the
account it is wrong for is exactly the one whose models nobody could have written down. So
where an account names an endpoint, the endpoint is what is asked -- `GET {base}/v1/models`,
under that account's own credentials -- and the CLI is asked only where there is no endpoint,
where it will not answer, or where what came back is not a list of models.

Asking means starting a coding agent, or reaching somebody's endpoint, and both cost seconds a
prompt has not got. So nothing is asked at a prompt: an account is asked the moment it is made,
`ask` is what asks again -- the `check again` button on the sheet that lists what a backend
runs, where somebody chose something and is waiting on the answer -- and everything else
reads what was kept. A catalogue that has never been asked for is empty rather than guessed
at: a model nobody can run is worse than a list somebody has to fill.

What is kept is a cache, and a cache is this machine's: it lives in Humanize's directory for
this machine, one file per backend and account, and is never kept in Humanize's home. Taking an
account away takes its catalogue with it, being the same fact. The account nobody chose -- the CLI
as whoever is at this machine already runs it -- keeps its own beside them under a name no account
can be made under.
"""

from __future__ import annotations

import datetime
import http.client
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from hmz import machine
from hmz.coganchor import launch, providers
from hmz.coganchor.backends import elsewhere, named, speaking
from hmz.model.accounts import Model, Provider

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path
    from typing import IO

    from hmz.coganchor.backends import Profile

__all__ = ["STALE", "ask", "asked", "offered", "overdue", "stale", "where"]

#: How long a backend is given to say what it runs. Generous, because this is a coding agent
#: starting up and some of them take the better part of a minute over it. Nothing waits on
#: this at a prompt, so the cost of waiting too long is a spinner rather than a lost answer.
WAITING = 180.0

#: How long what a backend said it runs is taken as what it runs. Vendors move their lists
#: under a kept one -- `grok-4.5` was offered, and a fortnight later was an `unknown model id`
#: -- and every id in a list nobody asked again is offered as if it were not.
STALE = datetime.timedelta(days=7)

#: Where every catalogue is kept, under Humanize's directory for this machine: one directory
#: per backend, and one file in it per account.
_UNDER = "models"

#: What the catalogue of the account nobody chose is called. An account's name starts with a
#: letter or a digit, so one starting with anything else is never somebody's account.
_LOCAL = "_local"

#: The id the one thing said to Claude Code is sent under, which it answers by.
_ASKS = "models"

#: How Claude Code describes a model named by `ANTHROPIC_CUSTOM_MODEL_OPTION`, which is the
#: one entry whose `value` is a name somebody chose rather than one Claude ships.
_CUSTOM = "Custom model"

#: What Claude Code writes on the end of a model to mean that model at its largest window. A
#: way of running the model rather than a model, so it comes off the id: the backend asked for
#: one under that spelling answers that there is no such model.
_WINDOW = re.compile(r"\[[^\]]*\]$")

#: What codex marks the models it offers with. It has others it does not offer, and a list of
#: what can be chosen is the ones it lists.
_LISTED = "list"

#: What opencode and mimocode write after a model to say how much it holds.
_ABOUT = " — "

#: The advisory catalogue shipped by the official DeepSeek adapter. Its preview SDK has no
#: model-list request, so where the account names no endpoint this is both what asking it
#: answers and what a first prompt offers before there is a cache to read.
_DSH_MODELS = ("deepseek-v4-flash", "deepseek-v4-pro")

#: The same for Qwen Code, which has no command that lists what it runs: it is a client of an
#: OpenAI-compatible endpoint, so the catalogue belongs to the account rather than to the CLI.
#: These are what it ships pointed at, for an account that names no endpoint of its own; one
#: that does is answered by that endpoint, which is where its catalogue was all along.
_QWEN_MODELS = ("qwen3-coder-plus", "qwen3-coder-flash")

#: The backends whose catalogue is written down here rather than asked for, which is what a
#: prompt offers before either has been asked.
_ADVISORY = {"dsh": _DSH_MODELS, "qwen": _QWEN_MODELS}

#: MiniMax's own models as MiniMax Code 0.5.9's table has them, each with the rungs it takes.
#: `mcode provider list` lists what has been added to it and nothing of its own -- the two
#: MiniMax sources it lists always come back with no models -- so these are written down here,
#: as its `--model` takes them. Only one of them takes a rung at all; the others are refused a
#: turn given one, and are offered at none.
_MCODE_MODELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("minimax/MiniMax-M3", ()),
    ("minimax/MiniMax-M3.1-Flash-Preview", ("max", "xhigh", "high", "medium", "low")),
    ("minimax/MiniMax-M2.7", ()),
    ("minimax/MiniMax-M2.7-highspeed", ()),
)

#: How long an endpoint is given to say what it serves. Short beside `WAITING`, which is a
#: coding agent starting up: this is one request, and one that does not answer promptly is
#: one to fall back from rather than one to wait out.
_REACHING = 20.0

#: The most that will be read from it. A catalogue is kilobytes; this is the cap that says a
#: redirect onto something else is not a list to parse.
_MOST = 8 * 1024 * 1024

#: Where a model list is served under a base URL that already names its version -- an account
#: is written down either way, `https://host` and `https://host/v1` both being how a person
#: was told to spell the same gateway, and `/v1/v1/models` is nowhere.
_VERSIONED = re.compile(r"/v\d+[a-z0-9]*$")

#: What a key is sent as. Both, because a gateway fronting several vendors is asked what it
#: serves without knowing which protocol it prefers to be asked in: `Authorization` is what an
#: OpenAI-shaped catalogue reads and `x-api-key` is what an Anthropic-shaped one does, and
#: each ignores the other. The value never leaves this request -- not to the file, not to a
#: log, and not into the message raised when the endpoint refuses.
_BEARER = "Authorization"
_KEYED = "x-api-key"

#: The version an Anthropic-shaped endpoint refuses to answer without.
_DATED = "2023-06-01"


def where(cli: str, provider: str = "") -> Path:
    """Where what this backend said it runs is kept, for one account.

    Args:
      cli: The backend, by any name it answers to.
      provider: The account, by the name the provider was made under, or "" for the CLI as
        whoever is at this machine already runs it.

    Returns:
      The path, whether or not anything has been asked yet.

    Raises:
      ValueError: If the backend is not one there is, or the name is not one a provider could
        have been made under.
      PermissionError: If Humanize's directory for this machine is not this user's alone.
    """
    profile = named(cli)
    if profile is None:
        raise ValueError(f"{cli}: no such coding agent")
    if provider:
        # Asked for its refusal alone: a name no provider could be made under is not a file.
        providers.where(profile.name, provider)
    return machine() / _UNDER / profile.name / f"{provider or _LOCAL}.json"


def offered(cli: str, provider: str = "") -> tuple[Model, ...]:
    """What this backend last said it runs for one account, which is what a prompt reads.

    One file read, so it can be asked for between keystrokes.

    Args:
      cli: The backend, by any name it answers to.
      provider: The account, or "" for the CLI as it already runs.

    Returns:
      The models, in the order the backend gave them. Nothing at all where it has never been
      asked, where what was written cannot be read back, or where the name is not one of a
      backend there is -- each of which is a catalogue to fill rather than a reason to raise
      at whoever only wanted to see a list.
    """
    found = _written(cli, provider)
    profile = named(cli)
    if not found and profile is not None and profile.name in speaking():
        # The protocol says nothing about which models an agent runs: that is the agent's own
        # to know, and it runs as whoever installed it configured it. One row so that an
        # agent can be configured at all.
        return (Model(profile.efforts[0], profile.efforts, profile.swarms),)
    advisory = _asked_how(profile.name).advisory if profile is not None else ()
    if not found and profile is not None and advisory:
        return tuple(Model(name, profile.efforts, profile.swarms) for name in advisory)
    return found


def asked(cli: str, provider: str = "") -> str:
    """When this backend was last asked what it runs, for one account.

    Args:
      cli: The backend, by any name it answers to.
      provider: The account, or "" for the CLI as it already runs.

    Returns:
      The moment, as it was written down, and "" for an account that has never been asked.
    """
    held = _kept(cli, provider)
    said = held.get("asked")
    return said if isinstance(said, str) else ""


def stale(cli: str, provider: str = "") -> bool:
    """Whether what this account last said it runs is too old to go on offering unasked.

    Args:
      cli: The backend, by any name it answers to.
      provider: The account, or "" for the CLI as it already runs.

    Returns:
      True for one never asked, or asked longer than :data:`STALE` ago.
    """
    return overdue(asked(cli, provider))


def overdue(when: str) -> bool:
    """Whether an account last asked then is too old to go on offering unasked.

    Args:
      when: The moment it was last asked, as :func:`asked` answers it, "" for never.

    Returns:
      True for one never asked, or asked longer than :data:`STALE` ago.
    """
    try:
        at = datetime.datetime.strptime(when, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.UTC
        )
    except ValueError:
        return True
    return datetime.datetime.now(datetime.UTC) - at > STALE


def ask(cli: str, provider: str = "", seconds: float = WAITING) -> tuple[Model, ...]:
    """Asks what this account runs, writes it down, and answers.

    Asked of the endpoint the account points its backend at, where it names one, and of the
    backend itself where it does not. Either way as a turn of that account is taken: under the
    provider's own paths, with the variables that account sets and without the ones its
    backend would take another account from. What comes back is what a turn could actually
    name -- which is why the endpoint goes first where there is one, a CLI having no way of
    answering with anything but the models it shipped with, and why what a CLI said about an
    account that names an endpoint is never written over what that endpoint once served.

    Args:
      cli: The backend, by any name it answers to.
      provider: The account, or "" for the CLI as whoever is at this machine already runs it.
      seconds: How long the backend is given to answer, for the times it is the one asked.

    Returns:
      What was said, in its own order and with each model named once. What was already kept,
      untouched, where the account names an endpoint that would not answer this time: the
      CLI's own list stands in for an account that has no catalogue yet and never goes over
      one the endpoint itself answered, being a catalogue from somewhere else rather than an
      older version of this one.

    Raises:
      ValueError: If the backend is not one there is, has no way of being asked, is not that
        account's, or said something this cannot read.
      OSError: If it is not installed here.
      subprocess.TimeoutExpired: If it did not answer in time.
    """
    profile = named(cli)
    if profile is None:
        raise ValueError(f"{cli}: no such coding agent")
    reading = _asked_how(profile.name).read
    if reading is None:
        raise ValueError(f"{profile.name} has no way of being asked what it runs")
    held = providers.find(profile.name, provider) if provider else None
    # Where it is written, settled before anybody is asked: an answer that takes its time
    # is kept where it was asked for, wherever this machine's directory is by then.
    at = where(profile.name, provider)
    if held is not None and providers.routed(held):
        found = _routed(profile, held)
        _write(at, found)
        return tuple(found)
    environ, run = _asking(profile, provider, seconds)
    served = _served(profile, environ)
    if (
        served is None
        and _pointed(profile, environ)
        and (kept := _written(profile.name, provider))
    ):
        # The endpoint this account names would not answer, and what the CLI would say
        # instead is not this account's catalogue at all: it is the ids that CLI shipped
        # with, which on somebody's gateway are three names the gateway has never heard of.
        # Wrong in kind rather than out of date -- so it stands in for an account that has
        # nothing yet, and it does not go over what an endpoint has already answered. A
        # gateway that is briefly down would otherwise turn a catalogue of 244 real ids into
        # three that 403, and nothing asks again on its own.
        return kept
    found: list[Model] = []
    seen: set[str] = set()
    for model in served if served is not None else reading(profile, run):
        # A backend may name one model twice -- Claude Code offers the default under its own
        # name as well as under `default` -- and a list with a model in it twice is a list
        # somebody reads as two models.
        if model.name and model.name not in seen:
            seen.add(model.name)
            found.append(model)
    _write(at, found)
    return tuple(found)


#: The backends whose way of being pointed at a gateway takes no effort for any model: agy
#: refuses `--effort` for every model of `AGY_LLM_GATEWAY_MODELS`, which is the whole of what
#: it may name there (1.3.3) -- so a model offered at a rung would be every turn refused.
_UNLADDERED = frozenset({"agy"})


def _routed(profile: Profile, held: Provider) -> list[Model]:
    """What an account a local LiteLLM gateway holds runs, which is litellm's to say.

    Not the CLI's: pointed at the gateway, it would answer with the models it ships. And not
    the gateway's either, which would answer with the one wildcard it was told: what a turn
    may name is what is behind it -- the endpoint a gateway account names, asked as litellm's
    own gateway accounts are, or litellm's catalogue of the provider a key or a cloud is for.

    Args:
      profile: The backend the account is for, whose ladder a model that reasons takes.
      held: The account.

    Returns:
      The models, each at that backend's whole ladder where it reasons and at none where it
      does not -- and at none at all for a backend of :data:`_UNLADDERED`.

    Raises:
      ValueError: If the endpoint the account names would not say, or litellm is not
        installed here.
    """
    from hmz.coganchor.gateway import prefix

    ladder = () if _asked_how(profile.name).unladdered else profile.efforts
    litellm = named("litellm")
    assert litellm is not None  # noqa: S101 -- one of Humanize's own
    environ = dict(held.env)
    if _pointed(litellm, environ):
        served = _served(litellm, environ)
        if served is None:
            raise ValueError(
                f"{_pointed(litellm, environ)} would not say what it serves"
            )
        return [Model(one.name, ladder, profile.swarms) for one in served]
    said = f"{prefix(held)}/"
    return [
        Model(one.name, ladder if one.efforts else (), profile.swarms)
        for one in _litellm(litellm, _unasked)
        if one.name.startswith(said)
    ]


def _unasked(*_said: object) -> str:
    """What litellm's catalogue is read with, which runs nothing."""
    return ""


def _asking(
    profile: Profile, provider: str, seconds: float
) -> tuple[dict[str, str], Callable[..., str]]:
    """How to put a question to one backend as one account.

    Args:
      profile: The backend.
      provider: The account, or "" for the CLI as it already runs.
      seconds: How long it is given to answer.

    Returns:
      The environment a turn of that account runs under, and what runs the backend's own
      command and answers with what it printed -- taking the arguments after the command's
      own name and what to say to it on the way in. The environment comes back beside it so
      that whatever asks the endpoint instead reads the same resolution rather than a second
      one of its own: an account is where its variables say it is, once.

    Raises:
      ValueError: If that backend has no account of that name.
    """
    held = providers.find(profile.name, provider) if provider else None
    if provider and held is None:
        raise ValueError(f"{profile.name} has no account called {provider}")
    # As a turn of that account is run: what the provider sets, and none of what its backend
    # would take another account from -- a key in somebody's shell profile outranks the
    # credentials a provider was signed in with, and the answer would be the wrong account's.
    hushed = profile.hushes() - set(held.env) if held is not None else frozenset[str]()
    environ = {name: value for name, value in os.environ.items() if name not in hushed}
    environ |= dict(held.env) if held is not None else {}

    def run(args: list[str], said: str = "") -> str:
        # Started as a turn of it is started, which is by name where PATH names one and by
        # the path it is installed at where it does not: a backend found somewhere this
        # machine's PATH does not name is still a backend to ask.
        command = profile.name
        argv = [elsewhere(command) or command, *args]
        # Under the provider's own credential paths, which is the whole of what makes the
        # answer that account's rather than this machine's.
        done = launch.run(
            providers.command(held, argv) if held is not None else argv,
            input=said,
            capture_output=True,
            text=True,
            timeout=seconds,
            check=False,
            env=environ,
        )
        if done.returncode != 0:
            # The last line it said, which is where these put the reason: a CLI that is not
            # signed in says so, and that is the whole of what somebody needs to read.
            why = done.stderr.strip().splitlines()
            raise ValueError(
                f"{profile.name} exited {done.returncode}"
                + (f": {why[-1].strip()}" if why else "")
            )
        return done.stdout

    return environ, run


def _served(profile: Profile, environ: Mapping[str, str]) -> list[Model] | None:
    """What the endpoint this account points its backend at says it serves.

    The whole of the fix for a catalogue that is fresh and wrong: a CLI handed a base URL
    answers with the models it ships, having nothing that goes and looks, so an account on
    somebody's gateway is offered three names the gateway will refuse and a refresh changes
    nothing. What that account may name is what is at the other end of its own base URL.

    Args:
      profile: The backend, which says which variable carries that URL.
      environ: The environment a turn of this account runs under, as `_asking` resolved it.

    Returns:
      One per id it serves, each at the backend's whole ladder -- a catalogue says nothing
      about how hard a model may be asked to think, and a model nothing narrows is one its
      backend will take any rung for. None where there is no endpoint to ask, where it would
      not answer, and where what it answered is not a list of models: an endpoint that will
      not say is a reason to ask the CLI, never a reason to have no catalogue at all.
    """
    base = _pointed(profile, environ)
    if not base:
        return None
    try:
        ids = _listing(base, _secret(profile, environ))
    except (OSError, http.client.HTTPException, urllib.error.URLError, ValueError):
        # It is down, it refused, it is not HTTP, it answered something else, or the answer
        # stopped half way through. Every one of them is the CLI's turn to be asked.
        return None
    if not ids:
        return None
    return [Model(one, profile.efforts, profile.swarms) for one in ids]


def _pointed(profile: Profile, environ: Mapping[str, str]) -> str:
    """Where this account points its backend, out of the environment a turn of it runs with.

    Args:
      profile: The backend, which says which of its variables routes a request.
      environ: The environment a turn of this account runs under.

    Returns:
      The base URL, as the account spells it, and "" for an account that names nowhere -- a
      subscription, a vendor's own key, or a backend whose endpoint serves ids a turn of it
      could not name anyway.
    """
    return environ.get(profile.endpoint, "").strip() if profile.endpoint else ""


class _Nearby(urllib.request.HTTPRedirectHandler):
    """A redirect that would carry the account's credential anywhere new, refused.

    urllib sends the headers it was given again wherever it is sent, and these carry the key
    the account was made with: an endpoint answering `302 https://somewhere-else` would be
    handed it, by a machine that was only asking what models there are. The same host is the
    whole of what is followed -- a path corrected, or `http` upgraded to `https` -- and going
    anywhere else, or back down to plain HTTP with the key still on the request, stops here.
    Which reads to the caller as an endpoint that would not say, and asks the CLI instead.
    """

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        moved = urllib.parse.urlsplit(newurl)
        plainer = req.type == "https" and moved.scheme != "https"
        if moved.netloc != req.host or plainer:
            return None  # not a place this account's credential may go
        return super().redirect_request(req, fp, code, msg, headers, newurl)


#: What asks, with that in place of urllib's own -- which follows anywhere and takes the
#: headers with it. Built once: it holds nothing between requests.
_OPENING = urllib.request.build_opener(_Nearby)


def _listing(base: str, secret: str) -> list[str]:
    """The ids one endpoint serves.

    Args:
      base: Where it is, as the account spells it -- with or without the version on the end.
      secret: The account's own credential, which is sent and nowhere else put.

    Returns:
      The ids, in the endpoint's own order and none of them empty. Nothing at all for a body
      this cannot read as a catalogue, which is how an endpoint that answers something other
      than a list of models ends up being fallen back from.

    Raises:
      ValueError: If the account points at something that is not HTTP.
      OSError: If it cannot be reached, or refused.
    """
    said = base.rstrip("/")
    at = f"{said}/models" if _VERSIONED.search(said) else f"{said}/v1/models"
    headers = {"Accept": "application/json", "User-Agent": "humanize"}
    if secret:
        headers |= {
            _BEARER: f"Bearer {secret}",
            _KEYED: secret,
            "anthropic-version": _DATED,
        }
    asked = urllib.request.Request(at, headers=headers)  # noqa: S310 -- checked below
    if asked.type not in {"http", "https"}:
        msg = f"a catalogue comes over http, not {asked.type}"
        raise ValueError(msg)
    with _OPENING.open(asked, timeout=_REACHING) as answer:
        body: object = json.loads(answer.read(_MOST))
    if not isinstance(body, dict):
        return []
    listed: object = cast("dict[str, Any]", body).get("data")
    if not isinstance(listed, list):
        return []
    return [
        str(cast("dict[str, Any]", one).get("id") or "")
        for one in cast("list[Any]", listed)
        if isinstance(one, dict) and cast("dict[str, Any]", one).get("id")
    ]


def _secret(profile: Profile, environ: Mapping[str, str]) -> str:
    """The credential this account would send, out of its own resolved environment.

    Read rather than written down: every way in already says which of the things it asks for
    is a secret, and a turn under a provider runs with that provider's own and without any
    other account's -- so the first of them that is set is this account's and no one else's.

    Args:
      profile: The backend, whose ways say which variables carry a secret.
      environ: The environment a turn of this account runs under.

    Returns:
      The credential, or "" for an account that keeps it somewhere an environment cannot
      reach -- a login's own store, a key a CLI read off stdin. Never printed, never written
      down, and never put in a message: it lives as long as one request.
    """
    # The way that names the endpoint first, since a way asking for both asks for a pair: the
    # key that goes with a gateway is the one that way named, and not a subscription's token
    # somebody also has exported. Stable, so the rest keep the order they are declared in.
    for way in sorted(
        profile.ways,
        key=lambda way: profile.endpoint not in {one.env for one in way.asks},
    ):
        for one in way.asks:
            said = environ.get(one.env, "").strip()
            if one.secret and said:
                return said
    return ""


def _rungs(profile: Profile, said: object) -> tuple[str, ...]:
    """The efforts one model takes, out of what its backend said of that model.

    The backend's own ladder narrowed rather than replaced: the order is how hard each is,
    which is the backend's to say and not something a list of names carries, and a rung it
    takes without documenting is one no such list will ever name.

    Args:
      profile: The backend.
      said: What it said this model takes, however it said it, or nothing where it said
        nothing about this one.

    Returns:
      The efforts, hardest first. The whole ladder where the backend said nothing of this
      model -- a model it says nothing about is one it will take any of these for, and a
      turn has to be asked for at one of them -- and where it named none this backend has a
      word for. The undocumented rungs are added to a ladder that was narrowed, never to one
      that was never spoken about: they are a way of running a model rather than the only way.
    """
    if not isinstance(said, list) or not said:
        return profile.efforts
    spoken = {str(one) for one in cast("list[Any]", said)}
    kept = tuple(
        rung for rung in profile.efforts if rung in spoken or rung in profile.beyond
    )
    return kept or profile.efforts


def _claude(profile: Profile, run: Callable[..., str]) -> list[Model]:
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
            _rungs(profile, one.get("supportedEffortLevels")),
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


def _codex(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Codex's own catalogue, which it renders as JSON and says the efforts in.

    Args:
      profile: Codex's own.
      run: What puts the question.

    Returns:
      One per model it offers, at the reasoning levels it said that model takes.

    Raises:
      ValueError: If what it rendered cannot be read.
    """
    said = _loaded(run(["debug", "models"]))
    found: list[Model] = []
    for one in cast("list[Any]", said.get("models") or []):
        model = cast("dict[str, Any]", one)
        # It has models it does not offer -- a review model of its own, the open ones -- and
        # a list of what can be chosen is the ones it says can be.
        if model.get("visibility") != _LISTED:
            continue
        levels = [
            cast("dict[str, Any]", rung).get("effort")
            for rung in cast("list[Any]", model.get("supported_reasoning_levels") or [])
        ]
        found.append(
            Model(str(model.get("slug") or ""), _rungs(profile, levels), profile.swarms)
        )
    return found


def _kimi(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Kimi Code's models, which are the ones its providers between them front.

    Args:
      profile: Kimi Code's own.
      run: What puts the question.

    Returns:
      One per model it is configured for, at the efforts it said each takes.

    Raises:
      ValueError: If what it dumped cannot be read.
    """
    said = _loaded(run(["provider", "list", "--json"]))
    return [
        Model(
            str(name),
            _rungs(profile, cast("dict[str, Any]", one).get("supportEfforts")),
            profile.swarms,
        )
        for name, one in cast("dict[str, Any]", said.get("models") or {}).items()
    ]


def _dsh(profile: Profile, _run: Callable[..., str]) -> list[Model]:
    """The advisory catalogue shipped by the official DeepSeek Harness adapter.

    The rc6 Python SDK has no model-list request. These are the two defaults its bundled
    `@deepseek-ai/dsh-llm-deepseek` composition publishes; that adapter also accepts an
    uncatalogued DeepSeek model id when one is named explicitly. An account that sets
    `DEEPSEEK_BASE_URL` is answered by that endpoint instead and never reaches this.

    Args:
      profile: DeepSeek Harness's own.
      _run: Unused because its SDK protocol exposes no catalogue method.

    Returns:
      The official adapter's advisory models, in its own order.
    """
    return [Model(name, profile.efforts, profile.swarms) for name in _ADVISORY["dsh"]]


#: The providers litellm's own catalogue is read for: the ones its ways in give an account of.
_LITELLM_PROVIDERS = frozenset(
    {
        "openai",
        "anthropic",
        "gemini",
        "xai",
        "openrouter",
        "deepseek",
        "groq",
        "mistral",
        "bedrock",
        "vertex_ai",
        "azure",
    }
)


#: The catalogue of models and prices litellm ships, beside its own package.
_LITELLM_CATALOGUE = "model_prices_and_context_window_backup.json"


def _litellm(profile: Profile, _run: Callable[..., str]) -> list[Model]:
    """The chat models litellm knows how to call, as a turn names them: `provider/id`.

    Read off the catalogue litellm itself ships rather than asked of anybody: it is a library,
    not a CLI, and what it can call is what it knows the price and the shape of. Read as the
    file it ships, without importing litellm, which is seconds of an interface opening spent
    loading a library nothing is about to call. A gateway account is answered by its endpoint
    instead and never reaches this.

    Args:
      profile: litellm's own.
      _run: Unused, there being no command to run.

    Returns:
      Every chat model of a provider litellm has a way in for, at the whole ladder where
      litellm says the model reasons and at none where it says it does not.

    Raises:
      ValueError: If litellm is not installed here.
    """
    import importlib.util
    from pathlib import Path

    found_at = importlib.util.find_spec("litellm")
    if found_at is None or found_at.origin is None:
        raise ValueError(f"litellm is not installed here: {profile.installs}")
    shipped = Path(found_at.origin).parent / _LITELLM_CATALOGUE
    try:
        read: object = json.loads(shipped.read_text(encoding="utf-8"))
    except (OSError, ValueError) as why:
        raise ValueError(f"litellm's own catalogue could not be read: {why}") from why
    listed = cast("dict[str, Any]", read) if isinstance(read, dict) else {}
    found: list[Model] = []
    for name, raw in listed.items():
        if not isinstance(raw, dict):
            continue
        said = cast("dict[str, Any]", raw)
        listed_as = str(said.get("litellm_provider") or "")
        # By family rather than exactly: litellm files Vertex's models under
        # `vertex_ai-language-models` and the like, and Bedrock's newer ones under
        # `bedrock_converse`, and a turn names every one of them by the family.
        provider = next(
            (
                one
                for one in _LITELLM_PROVIDERS
                if listed_as == one or listed_as.startswith((f"{one}-", f"{one}_"))
            ),
            None,
        )
        if said.get("mode") != "chat" or provider is None:
            continue
        spelled = name if name.startswith(f"{provider}/") else f"{provider}/{name}"
        efforts = profile.efforts if said.get("supports_reasoning") else ()
        found.append(Model(spelled, efforts, profile.swarms))
    return found


def _pi(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Pi's models, which it prints as a table of the providers it has credentials for.

    pi is a client of whichever providers you have signed in to rather than a backend with
    models of its own, so what it lists is what this install can actually reach.

    Args:
      profile: pi's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, at pi's own thinking levels -- which it says of itself
      rather than of each model.
    """
    found: list[Model] = []
    for line in run(["--list-models"]).splitlines():
        columns = line.split()
        # The line that names the columns is not a model, and neither is a line with no room
        # for a provider and an id in it.
        if len(columns) < 2 or columns[:2] == ["provider", "model"]:  # noqa: PLR2004
            continue
        found.append(
            Model(f"{columns[0]}/{columns[1]}", profile.efforts, profile.swarms)
        )
    return found


def _omp(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What omp runs, which it lists as JSON with the efforts each model takes.

    A client of whichever providers it is signed in to or holds a key of, as pi is, so what it
    lists is what this install can reach -- its `models.yml` providers among them.

    Args:
      profile: omp's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, at the efforts omp says it takes and `off` beside them,
      which every model that thinks takes and none lists. A model that does not think is
      offered at no rung.

    Raises:
      ValueError: If what it printed cannot be read.
    """
    found: list[Model] = []
    for one in cast(
        "list[Any]", _loaded(run(["models", "--json"])).get("models") or []
    ):
        model = cast("dict[str, Any]", one)
        if not model.get("selector"):
            continue
        efforts = (
            _rungs(profile, model.get("thinking")) if model.get("reasoning") else ()
        )
        found.append(Model(str(model["selector"]), efforts, profile.swarms))
    return found


def _agy(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What Antigravity CLI runs, which it lists as a slug and the name a person reads.

    Two columns a line, so the slug is the first word: the rest is what its own picker shows.
    It has to be signed in to answer -- the catalogue is the account's -- and says so where the
    list would be.

    Args:
      profile: Antigravity CLI's own.
      run: What puts the question.

    Returns:
      One per model it offers, each at the one effort its own name carries -- it lists
      `gemini-3.7-flash-high`, `-medium` and `-low` as three models rather than as one model
      at three efforts. A model whose name carries none is offered at the whole ladder, that
      being the name the CLI takes `--effort` beside: its driver sends the flag exactly where
      the name has not already answered, and the CLI refuses it by name for a model that
      turns out to take none. Except a model an enterprise gateway was told it serves, which
      takes no effort at all and is offered at none.
    """
    found: list[Model] = []
    for line in run(["models"]).splitlines():
        columns = line.split()
        # A line with nothing on it, and the line that says to sign in, are not models.
        if not columns or len(columns) < 2:  # noqa: PLR2004
            continue
        name = columns[0]
        # A model of `AGY_LLM_GATEWAY_MODELS` -- which, set, is the whole of what agy lists --
        # has no name for a person to read but its id, so it is listed as that id twice. agy
        # refuses `--effort` for every one of them (1.2.16), and a model offered at a rung is
        # one a picker gives the hardest of: every turn of the account would be refused.
        if " ".join(columns[1:]) == name:
            found.append(Model(name, (), profile.swarms))
            continue
        # The end of the name rather than a word of it, unlike Cursor's: these ids are the
        # model and then the rung, `gemini-3.7-flash-high`, with nothing written after it.
        carried = next(
            (rung for rung in profile.efforts if name.endswith(f"-{rung}")), ""
        )
        found.append(
            Model(name, (carried,) if carried else profile.efforts, profile.swarms)
        )
    return found


def _grok(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Grok Build's catalogue, which it prints as a list with the default marked.

    A banner about how it is signed in, then the default, then one model a line behind a
    marker: a star for the one it would use and a dash for the rest. It fetches the live
    catalogue to answer, so what comes back is what this account may actually name.

    Args:
      profile: Grok Build's own.
      run: What puts the question.

    Returns:
      One per model it offers, at its own reasoning levels -- which it says of itself rather
      than of each model, so a level a model does not advertise is refused when it is asked
      for rather than left out here.
    """
    found: list[Model] = []
    for line in run(["models"]).splitlines():
        said = line.strip()
        # The lines about a model are the only marked ones; the banner and the default are
        # sentences, and a sentence is not a model.
        if not said.startswith(("* ", "- ")):
            continue
        name = said[2:].removesuffix(" (default)").strip()
        if name:
            found.append(Model(name, profile.efforts, profile.swarms))
    return found


def _cursor(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What Cursor Agent runs, which it prints under a heading with a tip under it.

    One model a line -- the id, then the name a person reads behind a dash, and `(current)` or
    `(default)` against the ones it is at now. The catalogue is the account's, so a run that is
    not signed in says so where the list would be.

    Args:
      profile: Cursor Agent's own.
      run: What puts the question.

    Returns:
      One per model it offers, at the rungs this account's own list spells for it rather than
      at the ladder the backend has. A model whose own name carries a rung is offered at that
      one alone, its name being what it runs at -- `gpt-5-high` is not a model to ask for
      `low`, and neither is `gpt-5-low-fast`, which says the same thing with the service it
      runs on behind it. One whose name carries none is offered at the rungs its own variants
      are listed under, `gpt-5.2` at the three `gpt-5.2-low`, `gpt-5.2-high` and
      `gpt-5.2-xhigh` are listed for -- and at none at all where the list has no variant of
      it, which is `composer-2.5` and `auto` and every id belonging to an endpoint of
      somebody else's. Offering more than that is what put `gpt-5.2-medium` on a command
      line: a rung Cursor refuses the whole turn for, named by a picker that had read the
      list it was not in.
    """
    listed: list[str] = []
    for line in run(["--list-models"]).splitlines():
        said = _plain(line).strip()
        # A model line is the id, and then either nothing, the name a person reads behind a
        # dash, or the brackets that mark the one it is at. The heading above the list and
        # the tip below it are sentences, and a sentence is not a model.
        name, _, rest = said.partition(" ")
        if not name or (rest and not rest.startswith(("- ", "("))):
            continue
        listed.append(name)
    return [Model(name, _variants(profile, name, set(listed))) for name in listed]


def _variants(profile: Profile, model: str, listed: set[str]) -> tuple[str, ...]:
    """Which of Cursor's rungs one listed id runs at, hardest first.

    Args:
      profile: Cursor Agent's own, which is where the ladder is written down.
      model: The id, as the account listed it.
      listed: Every id the account listed, which is what says whether a variant exists.

    Returns:
      The one its own name carries, where it carries one, and otherwise the ones its variants
      are listed under -- nothing at all for an id with neither, which is a model that runs at
      whatever Cursor gives it.
    """
    # A rung is a stretch of the name rather than the end of it: `gpt-5-low-fast` is the `low`
    # model asked for over the faster service, and `-fast` is not a rung. Written as the
    # hyphens either side of it so that `extra-high` is read as the rung it is rather than as
    # the `high` inside it, and read hardest first so that it is reached before that `high`.
    carried = next(
        (rung for rung in profile.efforts if f"-{rung}-" in f"-{model}-"), ""
    )
    if carried:
        return (carried,)
    return tuple(rung for rung in profile.efforts if f"{model}-{rung}" in listed)


#: What a CLI wraps a word in to colour it, which is not part of what the word says.
_COLOURED = re.compile(r"\x1b\[[0-9;]*m")


def _plain(said: str) -> str:
    """One line with whatever colour a CLI put round it taken off.

    Args:
      said: The line, as it was printed.

    Returns:
      The words alone.
    """
    return _COLOURED.sub("", said)


def _qwen(profile: Profile, _run: Callable[..., str]) -> list[Model]:
    """What Qwen Code runs where its account names no endpoint to ask instead.

    It has no command that lists them: it is an OpenAI-compatible client, so its catalogue is
    the account's rather than the CLI's, and there is nothing here to ask. An account that
    sets `OPENAI_BASE_URL` never reaches this -- the endpoint is asked and answers -- so these
    are the ids Qwen Code ships pointed at, for the account that named nowhere else.

    Args:
      profile: Qwen Code's own.
      _run: Unused, there being no question to put.

    Returns:
      The advisory models, in the order Qwen Code offers them.
    """
    return [Model(name, profile.efforts, profile.swarms) for name in _ADVISORY["qwen"]]


def _mcode(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What MiniMax Code runs: every model added to it, and then MiniMax's own.

    What has been added comes from `mcode provider list --json`, each model under the provider
    it was added to, and the one it will run by default first. None of those takes a rung --
    what a provider added by hand can be asked for is nothing MiniMax Code knows, and it
    refuses `--effort` for a model that has not said -- so each is offered at none.

    Args:
      profile: MiniMax Code's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, which is how its `--model` takes one.

    Raises:
      ValueError: If what it printed cannot be read.
    """
    said = _loaded(run(["provider", "list", "--json"]))
    added: list[tuple[bool, str]] = []
    for one in cast("list[Any]", said.get("providers") or []):
        provider = cast("dict[str, Any]", one)
        if provider.get("enabled") is False:
            continue
        for held in cast("list[Any]", provider.get("models") or []):
            model = cast("dict[str, Any]", held)
            if model.get("modelId"):
                added.append(
                    (
                        not model.get("selected"),
                        f"{provider.get('providerId', '')}/{model['modelId']}",
                    )
                )
    found = [
        Model(name, (), profile.swarms)
        for _, name in sorted(added, key=lambda one: one[0])
    ]
    return found + [
        Model(name, _rungs(profile, list(rungs)) if rungs else (), profile.swarms)
        for name, rungs in _MCODE_MODELS
    ]


def _listed(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What opencode and mimocode list, which is a model a line and its size after it.

    Args:
      profile: The backend's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, at the variants that backend takes -- which are the
      provider's rather than the model's, so it says them of itself.
    """
    found: list[Model] = []
    for line in run(["models"]).splitlines():
        name = line.split(_ABOUT)[0].strip()
        # Every model of these is a provider's, so a line with no provider in it is a line
        # about something else -- a banner, a warning, a blank.
        if "/" in name:
            found.append(Model(name, profile.efforts, profile.swarms))
    return found


def _loaded(said: str) -> dict[str, Any]:
    """One JSON object out of what a backend printed.

    Args:
      said: What it printed.

    Returns:
      The object.

    Raises:
      TypeError: If it printed something that is not an object.
      ValueError: If it printed something that is not JSON at all.
    """
    held = json.loads(said)
    if not isinstance(held, dict):
        raise TypeError("expected an object saying what it runs")
    return cast("dict[str, Any]", held)


def _kept(cli: str, provider: str) -> dict[str, Any]:
    """What was written down for one account, or nothing where nothing readable was."""
    try:
        held = json.loads(where(cli, provider).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast("dict[str, Any]", held) if isinstance(held, dict) else {}


def _read(held: dict[str, Any]) -> list[tuple[str, list[str], bool]]:
    """The models out of what was written down, less anything that is not one."""
    found: list[tuple[str, list[str], bool]] = []
    for one in cast("list[Any]", held.get("models") or []):
        if not isinstance(one, dict):
            continue
        model = cast("dict[str, Any]", one)
        name, efforts = model.get("name"), model.get("efforts")
        if isinstance(name, str) and name and isinstance(efforts, list):
            found.append(
                (
                    name,
                    [str(rung) for rung in cast("list[Any]", efforts)],
                    bool(model.get("swarms")),
                )
            )
    return found


def _written(cli: str, provider: str) -> tuple[Model, ...]:
    """What is actually written down for one account, with nothing stood in for it.

    Args:
      cli: The backend, by any name it answers to.
      provider: The account, or "" for the CLI as it already runs.

    Returns:
      The models kept for it, in the order they were kept, and nothing at all where nothing
      readable has been kept -- which is a different answer from :func:`offered`, whose job is
      to have something to show and which stands a written-down list in for a backend that
      cannot be asked. Told apart because what may be overwritten is what was kept: a list
      this package holds an opinion about is not an answer anything asked for.
    """
    return tuple(
        Model(name, tuple(efforts), swarms)
        for name, efforts, swarms in _read(_kept(cli, provider))
    )


def _write(at: Path, models: list[Model]) -> None:
    """Writes a catalogue down, whole, beside the moment it was asked for.

    Whole and then moved into place, so that a catalogue read while it is being written is
    either the old one or the new one and never half of each.

    Args:
      at: Where it goes.
      models: What the backend said it runs.
    """
    from hmz import atomic

    at.parent.mkdir(parents=True, exist_ok=True)
    atomic.writes(
        at,
        json.dumps(
            {
                "asked": datetime.datetime.now(datetime.UTC).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "models": [
                    {
                        "name": model.name,
                        "efforts": list(model.efforts),
                        "swarms": model.swarms,
                    }
                    for model in models
                ],
            },
            indent=2,
        )
        + "\n",
    )


#: How each backend is asked what it runs. One entry per backend that has a way of being
#: asked, which is every one of them: a backend nobody can ask is a backend nobody can choose
#: a model of, and there would be nothing to offer at the prompt.
_READING: dict[str, Callable[[Profile, Callable[..., str]], list[Model]]] = {
    "agy": _agy,
    "claude": _claude,
    "codex": _codex,
    "cursor-agent": _cursor,
    "dsh": _dsh,
    "grok": _grok,
    "kimi": _kimi,
    "litellm": _litellm,
    "mcode": _mcode,
    "pi": _pi,
    "omp": _omp,
    "qwen": _qwen,
    "opencode": _listed,
    "mimo": _listed,
}


class _Asking(NamedTuple):
    """How one backend is asked what it runs, from its package or from the tables above."""

    read: Callable[[Profile, Callable[..., str]], list[Model]] | None
    advisory: tuple[str, ...]
    unladdered: bool


def _asked_how(cli: str) -> _Asking:
    """How a backend is asked what it runs: its package's :class:`~harnessed.Listing` first.

    A harness driver that can list its models answers for itself; any other backend is
    answered by :data:`_READING`, :data:`_ADVISORY` and :data:`_UNLADDERED`.
    """
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(cli, harnessed.CanListModels)
    if packaged is not None:
        said = packaged.listing()
        return _Asking(said.read, said.advisory, said.unladdered)
    return _Asking(_READING.get(cli), tuple(_ADVISORY.get(cli, ())), cli in _UNLADDERED)
