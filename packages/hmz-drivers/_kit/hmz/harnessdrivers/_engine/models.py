"""What each backend runs, asked of the backend itself.

A model id is not a fact anybody can write down. It is whatever that CLI shipped this week,
and which of them a turn may name depends on the account it runs as: a subscription, a key and
somebody's gateway are three catalogues under one command. So there is no list here. Each
backend is asked, in whatever way that backend offers being asked -- a control request, a debug
command, a provider dump, a table -- and what it says is the owner's to keep, per account.

Except that a CLI pointed at somebody's endpoint answers with the models *it* ships. It has no
way not to: nothing it enumerates ever went and looked at the other end of the base URL it was
handed. That answer is wrong the moment it is given, however recently it was taken, and the
account it is wrong for is exactly the one whose models nobody could have written down. So
where an account names an endpoint, the endpoint is what is asked -- `GET {base}/v1/models`,
under that account's own credentials -- and the CLI is asked only where there is no endpoint,
where it will not answer, or where what came back is not a list of models.

Asking means starting a coding agent, or reaching somebody's endpoint, and both cost seconds a
turn has not got: a turn goes by what the owner last said an account runs (:func:`offered`).
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from hmz.drivers._internal.model.accounts import Model
from hmz.harnessdrivers._engine import launch, providers
from hmz.harnessdrivers._engine.backends import named

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable, Mapping
    from typing import IO

    from hmz.harnessdrivers._engine.backends import Profile

__all__ = ["listed", "offered", "on_this_machine"]

#: How long a backend is given to say what it runs. Generous, because this is a coding agent
#: starting up and some of them take the better part of a minute over it. Nothing waits on
#: this at a prompt, so the cost of waiting too long is a spinner rather than a lost answer.
WAITING = 180.0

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


def offered(cli: str, provider: str = "") -> tuple[Model, ...]:
    """What this backend last said it runs for one account, as the owner said it.

    Args:
      cli: The backend, by any name it answers to.
      provider: The account, or "" for the CLI as it already runs.

    Returns:
      The models, in the order the backend gave them, and nothing where the owner knows of none.
    """
    profile = named(cli)
    return providers.catalogue(profile.name if profile is not None else cli, provider)


def listed(
    profile: Profile,
    provider: str = "",
    *,
    kept: bool = False,
    seconds: float = WAITING,
    runs: Callable[..., subprocess.CompletedProcess[Any]] | None = None,
) -> list[Model] | None:
    """Asks what an account runs, whatever is known of it already.

    Args:
      profile: The backend.
      provider: The account, or "" for the CLI as whoever is at this machine already runs it.
      kept: Whether there is an answer of this account's already.
      seconds: How long the backend is given to answer, for the times it is the one asked.
      runs: What runs the backend's own command in place of :func:`.launch.run`.

    Returns:
      What was said, in its own order and with each model named once; None where `kept` and
      the account names an endpoint that would not answer.

    Raises:
      ValueError: If the backend has no way of being asked, is not that account's, or said
        something this cannot read.
      OSError: If it is not installed here.
      subprocess.TimeoutExpired: If it did not answer in time.
    """
    reading = _asked_how(profile.name).read
    if reading is None:
        raise ValueError(f"{profile.name} has no way of being asked what it runs")
    environ, run = _asking(profile, provider, seconds, runs)
    served = _served(profile, environ)
    if served is None and kept and _pointed(profile, environ):
        # The endpoint this account names would not answer, and what the CLI would say
        # instead is not this account's catalogue at all: it is the ids that CLI shipped
        # with, which on somebody's gateway are three names the gateway has never heard of.
        # Wrong in kind rather than out of date -- so it stands in for an account that has
        # nothing yet, and it does not go over what an endpoint has already answered. A
        # gateway that is briefly down would otherwise turn a catalogue of 244 real ids into
        # three that 403, and nothing asks again on its own.
        return None
    found: list[Model] = []
    seen: set[str] = set()
    for model in served if served is not None else reading(profile, run):
        # A backend may name one model twice -- Claude Code offers the default under its own
        # name as well as under `default` -- and a list with a model in it twice is a list
        # somebody reads as two models.
        if model.name and model.name not in seen:
            seen.add(model.name)
            found.append(model)
    return found


def _asking(
    profile: Profile,
    provider: str,
    seconds: float,
    runs: Callable[..., subprocess.CompletedProcess[Any]] | None = None,
) -> tuple[dict[str, str], Callable[..., str]]:
    """How to put a question to one backend as one account.

    Args:
      profile: The backend.
      provider: The account, or "" for the CLI as it already runs.
      seconds: How long it is given to answer.
      runs: What runs its command, :func:`hmz.harnessdrivers._engine.launch.run` where None,
        as `subprocess.run` takes it.

    Returns:
      The environment a turn of that account runs under, and what runs the backend's own
      command and answers with what it printed -- taking the arguments after the command's
      own name and what to say to it on the way in. The environment comes back beside it so
      that whatever asks the endpoint instead reads the same resolution rather than a second
      one of its own: an account is where its variables say it is, once.

    Raises:
      ValueError: If that backend has no account of that name.
    """
    from hmz.harnessdrivers._engine.owned import unsessioned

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
        # By name, for whoever starts it here to find, under the account it is told of: that
        # account's credential paths are the whole of what makes the answer that account's
        # rather than this machine's. In an empty directory of its own, so that no project's
        # settings are read into the answer, and none is left behind.
        with tempfile.TemporaryDirectory(
            prefix="~hmz.", ignore_cleanup_errors=True
        ) as empty:
            done = (runs or launch.run)(
                launch.Launch([profile.name, *args], owned=unsessioned(held)),
                input=said,
                capture_output=True,
                text=True,
                timeout=seconds,
                check=False,
                env=environ,
                cwd=empty,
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


def on_this_machine(host: str) -> bool:
    """Whether a URL that names this host leads to this machine itself.

    Such a one is called past any proxy the environment names: one elsewhere could not reach
    it, and none is to be handed its credential or what is said to it. The name is not looked
    up, so one that only resolves to this machine is not known.

    Args:
      host: The host as the URL names it, an IPv6 address without its brackets.

    Returns:
      True for `localhost` and the names under it, which are nobody else's, and for an address
      of loopback or the one of no host, which leads here too, in any spelling of it.
    """
    name = host.lower().removesuffix(".")
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        at = ipaddress.ip_address(host)
    except ValueError:
        try:
            # As the system reads what is no dotted quad: `127.1`, `2130706433`.
            at = ipaddress.ip_address(socket.inet_aton(host))
        except (OSError, UnicodeError):  # a name
            return False
    if isinstance(at, ipaddress.IPv6Address) and at.ipv4_mapped is not None:
        at = at.ipv4_mapped
    return at.is_loopback or at.is_unspecified


def _asks(host: str) -> urllib.request.OpenerDirector:
    """What asks an endpoint, with :class:`_Nearby` in place of urllib's own.

    Which follows anywhere and takes the headers with it. An endpoint on this machine is asked
    past any proxy the environment names, as :func:`on_this_machine` says.

    Args:
      host: Where the endpoint is, as its URL names it.

    Returns:
      The opener, which holds nothing between requests.
    """
    if on_this_machine(host):
        return urllib.request.build_opener(_Nearby, urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(_Nearby)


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
    opening = _asks(urllib.parse.urlsplit(at).hostname or "")
    with opening.open(asked, timeout=_REACHING) as answer:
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


class _Asking(NamedTuple):
    """How one backend is asked what it runs, as its harness driver's `Listing` says."""

    read: Callable[[Profile, Callable[..., str]], list[Model]] | None
    advisory: tuple[str, ...]


def _asked_how(cli: str) -> _Asking:
    """How a backend is asked what it runs: its harness driver's :class:`~harnessed.Listing`.

    A backend whose driver cannot list its models -- or that no driver answers, as a CLI
    added by hand -- is asked no way, offers nothing before it is and takes an effort ladder.
    """
    from hmz.harnessdrivers._engine import harnessed

    packaged = harnessed.capable(cli, harnessed.CanListModels)
    if packaged is not None:
        said = packaged.listing()
        return _Asking(said.read, said.advisory)
    return _Asking(None, ())
