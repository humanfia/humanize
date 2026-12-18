"""What makes a Codex turn accounted, where strict cost caps take what is accounted.

Codex's app server writes a record into a thread's rollout for every response its turns get
back with its usage, and announces each response as it completes to a client that opted into
raw events: :mod:`hmz.harnessdrivers.builtin.codex.ledger` settles every turn from both. That
is accounted spending (:class:`~hmz.model.budget.Counting`), never exact: what the records
cannot see is a residual the documentation states. Three things keep it sound, each here:

- The way the account was made (:func:`uncounted`, :func:`route`): a custom provider of
  Humanize's own, the `openai-gateway` and `azure` ways, whose transport retries the launch
  switches off, its figures a list-price estimate of billed spend; or a ChatGPT sign-in Codex
  manages -- the `login` and `device` ways, and the account this machine is signed into,
  which verification must find to be one (:attr:`Route.subscribed`) -- whose figures are
  API-equivalent where its plan includes its use, and a list-price estimate of what it bills
  where its plan bills its use as it goes (:func:`signed`), its own provider's silent retries
  a residual the documentation states. Every other way is billed as nothing the records
  settle.
- The configuration (:func:`uncounted`, :func:`controls`): whatever Codex would spend outside
  its records is switched off where the flow left it at its default, and refused where the
  flow turned it on.
- Live verification of each thread before its first turn (:func:`unverified`,
  :func:`unanswered`): the sign-in or the provider and the controls as the server merged them
  for the thread's own directory, the requirements it runs under, and its own answer to
  `thread/start`.

Read off codex-cli 0.177.4, which Humanize requires, and verified against its app server. A
sign-in is read off `getAuthStatus` and `account/read` both. Every Codex from 0.177.4 to
0.180.0-alpha.5 deprecates `getAuthStatus` in favour of `account/read`, but `account/read`
names a personal access token, an agent identity and ChatGPT tokens a host app supplies
`chatgpt` too, where `getAuthStatus` names a sign-in Codex manages apart from each: so whether
Codex manages the sign-in is asked of `getAuthStatus`, and the plan, which only `account/read`
names, of `account/read`. A Codex without either has its sign-ins refused, as one that cannot
say.
"""

# It reads what the package's settings name as their own, which is what the underscore keeps out
# of the package rather than out of it.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

from hmz.harnessdrivers.builtin.codex.settings import _ASIDE, _MEMORIES, _MULTI_AGENT
from hmz.harnessdrivers.builtin.codex.settled import (
    agents_left,
    answered,
    memory_left,
    pins,
)
from hmz.harnessdrivers.engine import prices

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = [
    "PROVIDER",
    "Route",
    "controls",
    "route",
    "signed",
    "unanswered",
    "uncounted",
    "unverified",
]

#: The provider Humanize's own ways name (`model_provider=humanize`, codex/profile.py).
PROVIDER = "humanize"

#: Codex's built-in provider, which a ChatGPT sign-in's turns run at.
_OPENAI = "openai"

#: The ways an account is made by whose turns can be accounted: a custom provider of Humanize's
#: own, an endpoint speaking OpenAI's API at list prices; and a ChatGPT sign-in Codex manages,
#: made in a browser or from a machine with none -- or the account this machine is signed into
#: (""), which verification must find to be one.
_CUSTOM = frozenset({"openai-gateway", "azure"})
_SIGNED_IN = frozenset({"login", "device", ""})

#: How `getAuthStatus` names a ChatGPT sign-in Codex manages, its tokens kept and refreshed by
#: Codex: never ChatGPT tokens a host app supplies (`chatgptAuthTokens`, as a workload identity
#: does), an access token or an agent identity, each named apart. And how `account/read` names
#: the kind of account it is.
_CHATGPT = "chatgpt"

#: The ChatGPT plans whose Codex use is included in what the plan charges, as Codex 0.179.0
#: names them in `account/read` (`protocol/src/account.rs::PlanType`): a subscription, whose use
#: past its allowance may be billed too, and whose figures are API-equivalent. Every other plan
#: is taken as billing its use as it goes, its figures a list-price estimate of what it bills:
#: those Codex itself says bill their threads in dollars (`ent26`, `hc_consumption`, `law`,
#: `finserv`), the usage-based and consumption ones, the workspaces whose billing nothing here
#: knows (`business`, `enterprise`, the education and science plans), and any it does not name.
_INCLUDED = frozenset({"free", "go", "plus", "pro", "prolite", "promax", "team"})

#: Where a sign-in's own provider sends what is not inference, which a layer may move: a host of
#: OpenAI's own, or somebody else's endpoint.
_CHATGPT_HOST = "chatgpt.com"

#: Why a turn of an account made each other way is not accounted, as the admission says it.
_UNACCOUNTED = {
    "env": "runs on variables of its own, which may point Codex at anything",
    "key": "runs Codex's built-in provider, which retries a request it was billed for "
    "without saying so",
    "token": "signs in with an access token, and how that is billed is not established",
    "workload": "signs in with a workload identity, and how that is billed is not "
    "established",
    "bedrock": "is billed by AWS, through Codex's built-in amazon-bedrock provider",
    "bedrock-key": "is billed by AWS, through Codex's built-in amazon-bedrock provider",
    "ollama": "runs a local model, which nobody prices",
    "lmstudio": "runs a local model, which nobody prices",
}

#: The features Codex spends through outside the response records, each on by default or able
#: to be, which an accounted launch turns off: the connection retry outside
#: `stream_max_retries` that never gives up (`core/src/responses_retry.rs`), an image
#: generated, and audio transcribed by a backend call that leaves no record.
_OFF = (
    "unbounded_connection_retries",
    "image_generation",
    "guardian_audio_transcription",
)

#: Goals: an ordinary turn's model can set one itself (`ext/goal/src/tool.rs`), and Codex then
#: takes turns by itself, which nothing settles (`continue_if_idle`). Off for an accounted agent
#: (`CodexAgent.goals_enabled`), whose command line says so as every agent's without goals
#: does, and verified off with :data:`_OFF`.
_GOALS = "goals"

#: The realtime features, off in 0.177.4, each a conversation outside the response records: one
#: turned on is refused.
_REALTIME = ("realtime_frames_local", "realtime_conversation")

#: Every feature an accounted turn cannot run with on: a flow turning one on is refused, and a
#: requirement pinning one on refuses the thread -- Codex's own web search among them, which
#: `web_search="disabled"` holds off only while no requirement pins its feature on.
_REFUSED = (
    *_OFF,
    _GOALS,
    *_REALTIME,
    _MULTI_AGENT,
    *_ASIDE,
    *_MEMORIES,
    "web_search_request",
)

#: The older names Codex still reads features by, in a flow's or a requirement's own table, as
#: 0.177.4 maps them (`features/src/legacy.rs`): read as the feature each names.
_ALIASES = {"imagegenext": "image_generation", "web_search": "web_search_request"}

#: The threshold past which Codex compacts a thread after a turn has completed, where a
#: compaction that fails is logged and the completed turn kept: one billed and cut off there
#: would leave the turn looking settled. Pinned at 0, its default, so that no layer moves it.
_POST_TURN = "model_post_turn_compact_threshold_percent"

#: What the custom provider's transport is told: no retried request and no retried stream (four
#: and five by default), and no WebSocket, whose fallback to HTTPS is itself a resend. Codex's
#: built-in provider takes none of them: a sign-in's retries are a stated residual.
_TRANSPORT = (
    ("request_max_retries", 0),
    ("stream_max_retries", 0),
    ("supports_websockets", False),
)

#: Who an accounted thread's approvals go to: this client, never a model of Codex's own.
_USER = "user"

#: What keeps Codex's own agents out of an accounted turn where the flow left them at their
#: default, as a refusal of a thread that runs them names it.
_KEEPER = "an accounted launch"


@dataclass(frozen=True, slots=True)
class Route:
    """Where an accounted server's turns go, as the way its account was made set it.

    Attributes:
      provider: The provider its threads run at: :data:`PROVIDER`, a custom provider of
        Humanize's own, or `openai`, Codex's built-in one, for a ChatGPT sign-in.
      name: What the custom provider is called, which Codex chooses how to speak to it by -- a
        name of Amazon Bedrock's or Google Cloud's makes it theirs, whatever its id; "" for a
        sign-in.
      base_url: Where the custom provider's requests go; "" for a sign-in.
      env_key: The variable the custom provider's key is in; "" for a sign-in.
    """

    provider: str
    name: str = ""
    base_url: str = ""
    env_key: str = ""

    @property
    def subscribed(self) -> bool:
        """Whether its turns run under a ChatGPT sign-in, whose figures are API-equivalent."""
        return self.provider == _OPENAI

    @property
    def place(self) -> str:
        """Where its requests are served from, as the price list charges a place more for.

        Nowhere dearer for a sign-in, priced at the API-equivalent convention whatever
        residency its requirements enforce.
        """
        return "" if self.subscribed else prices.placed(self.base_url)


def route(way: str, args: Sequence[str]) -> Route:
    """Where the turns of an account whose turns can be accounted go (:func:`uncounted`).

    Args:
      way: The way it was made, "" for the account this machine is signed into.
      args: Its own arguments (`Provider.args`), as filled in: each `-c` followed by a
        `key=value`, which a custom provider is set by.

    Returns:
      Codex's own provider for a way of :data:`_SIGNED_IN`; otherwise the custom provider
      they set, with "" for whatever they do not.
    """
    if way in _SIGNED_IN:
        return Route(_OPENAI)
    said: dict[str, str] = {}
    for flag, setting in itertools.pairwise(args):
        if flag == "-c":
            key, _, value = setting.partition("=")
            said[key] = value
    return Route(
        PROVIDER,
        said.get(f"model_providers.{PROVIDER}.name", ""),
        said.get(f"model_providers.{PROVIDER}.base_url", ""),
        said.get(f"model_providers.{PROVIDER}.env_key", ""),
    )


def uncounted(
    way: str,
    *,
    own_agents: bool | None,
    memory: bool,
    features: Mapping[str, bool],
) -> str:
    """Why the turns of an agent configured so cannot be accounted, in the admission's words.

    Only what the flow set refuses: a setting left at its default is turned off at launch
    instead (:func:`controls`). Codex's own web search is not here: a session's follows its
    network permission, which an accounted launch keeps while turning the search off.

    Args:
      way: The way its account was made (:class:`hmz.model.accounts.Way`), "" for the account
        this machine is signed into.
      own_agents: `CodexAgentConfig.own_agents`.
      memory: `AgentConfig.memory`.
      features: The features the flow named, on or off.

    Returns:
      The reason, naming the way or the setting, or "" for turns that can be -- for an account
      this machine is signed into, once verification finds it a ChatGPT sign-in.
    """
    if way not in _CUSTOM | _SIGNED_IN:
        return _UNACCOUNTED.get(way, f"was made the {way} way, which nothing settles")
    if own_agents is True:
        return "turns Codex's own agents on (own_agents=True)"
    if memory:
        return "keeps Codex's memory on (memory=True)"
    for name, on in features.items():
        if on is True and _ALIASES.get(name, name) in _REFUSED:
            return f"turns [features] {name} on"
    return ""


def controls(route: Route) -> list[str]:
    """What an accounted launch adds to the app server's command line.

    Beside its own agents and its web search turned off, which the agent's command line says
    for itself: the features :data:`_OFF`, the post-turn compaction threshold at 0, and a
    custom provider's transport (:data:`_TRANSPORT`), each a flag or a `-c`, which no layer
    below the command line can move, and which :func:`unverified` reads back as merged.

    Args:
      route: Where its turns go.
    """
    argv: list[str] = []
    for name in _OFF:
        argv += ["--disable", name]
    argv += ["-c", f"{_POST_TURN}=0"]
    if not route.subscribed:
        for key, value in _TRANSPORT:
            said = str(value).lower() if isinstance(value, bool) else str(value)
            argv += ["-c", f"model_providers.{PROVIDER}.{key}={said}"]
    return argv


def _under(said: object, dotted: str) -> object:
    held = said
    for key in dotted.split("."):
        held = cast("dict[str, Any]", held).get(key) if isinstance(held, dict) else None
    return held


def _feature(config: object, name: str) -> object:
    value = _under(config, f"features.{name}")
    return (
        cast("dict[str, Any]", value).get("enabled")
        if isinstance(value, dict)
        else value
    )


def unverified(
    configured: object, answer: object, auth: object, *, model: str, route: Route
) -> str:
    """What a thread's merged configuration says that an accounted turn cannot run under, or "".

    Read off `config/read` for the thread's own directory, which merges the layers over the
    command line it was started with -- a managed layer can outrank it -- and off
    `configRequirements/read`, which `config/read` leaves out.

    Args:
      configured: What `config/read` answered.
      answer: What `configRequirements/read` answered.
      auth: What `getAuthStatus` answered.
      model: The model the thread runs.
      route: Where the account's turns go, as its way set it.

    Returns:
      What is wrong, naming the setting: for a sign-in, one Codex does not manage as a ChatGPT
      sign-in, or a provider other than its own; for a custom provider, one not Humanize's own,
      not named, addressed or keyed as its way set it, or signing in to OpenAI, or Codex saying
      it needs an OpenAI sign-in, a transport retry or a WebSocket, or a requirement pinning
      the providers; and for either, Codex's own agents, a model aside or its memory left on
      (:func:`~hmz.harnessdrivers.builtin.codex.settled.agents_left`,
      :func:`~hmz.harnessdrivers.builtin.codex.settled.memory_left`), a feature of
      :data:`_OFF` or a realtime feature on, the post-turn threshold above 0 or unsaid, the
      web search on, a reviewer other than this client, or a requirement pinning any of that
      or automatic review on the model.
    """
    pinned = pins(answer)
    if pinned is None:
        return "its app server answered configRequirements/read with no requirements"
    if said := _signed(answered(auth), route):
        return said
    read = answered(configured)
    on = frozenset(_ALIASES.get(name, name) for name, value in pinned.items() if value)
    if said := agents_left(read, pinned, _KEEPER) or memory_left(read, on):
        return said.removeprefix("codex: ")
    config = _under(read, "config")
    if said := _provided(config, route):
        return said
    for name in (*_OFF, _GOALS):
        if _feature(config, name) is not False:
            return f"[features] {name} is {_feature(config, name)!r}"
    for name in _REALTIME:
        if _feature(config, name) is True:
            return f"[features] {name} is on"
    if _under(config, _POST_TURN) != 0:
        return f"{_POST_TURN} is {_under(config, _POST_TURN)!r}"
    if _under(config, "web_search") != "disabled":
        return f"web_search is {_under(config, 'web_search')!r}"
    if said := _reviewed(_under(config, "apps")):
        return said
    for name in sorted(on.intersection(_REFUSED)):
        return f"its requirements pin [features] {name} on"
    requirements = cast("dict[str, Any]", answered(answer).get("requirements") or {})
    chat = requirements.get("chatgptBaseUrl")
    if route.subscribed and chat and not _openai(chat):
        return f"its requirements pin chatgpt_base_url to {chat!r}"
    if not route.subscribed and requirements.get("modelProviders"):
        # Which may define Humanize's own over the one its way set; Codex's own is not theirs
        # to redefine.
        return "its requirements pin model_providers"
    auto = _under(requirements, "autoReview.requiredOnModels")
    if isinstance(auto, list) and model in cast("list[Any]", auto):
        return f"its requirements have {model} reviewed automatically"
    return ""


def _signed(auth: Mapping[str, Any], route: Route) -> str:
    """What `getAuthStatus` says that keeps the route's turns from being accounted, or "".

    A sign-in's are accounted only where Codex manages it as a ChatGPT sign-in; a custom
    provider's only where Codex asks for no OpenAI sign-in at all.
    """
    method = auth.get("authMethod")
    if route.subscribed and method != _CHATGPT:
        if method is None:
            return "it is signed into nothing Codex names (getAuthStatus)"
        return f"it signs in as {method!r}, not to ChatGPT as Codex manages it (getAuthStatus)"
    if not route.subscribed and auth.get("requiresOpenaiAuth") is not False:
        return "its app server says it needs an OpenAI sign-in (getAuthStatus)"
    return ""


def signed(auth: object, account: object) -> tuple[str, bool]:
    """Whether a sign-in's turns can be accounted now, and whether what they spend is included.

    Asked before each turn of a sign-in's thread, not only as it opens: what Codex reads its
    account by can change under a running server, a sign-in made elsewhere into the same home.

    Args:
      auth: What `getAuthStatus` answered.
      account: What `account/read` answered.

    Returns:
      What keeps its turns from being accounted, or ""; and whether its plan includes its use
      (:data:`_INCLUDED`), which makes what it spends API-equivalent.
    """
    if said := _signed(answered(auth), Route(_OPENAI)):
        return said, False
    held = _under(account, "account")
    if _under(held, "type") != _CHATGPT:
        return (
            f"it is signed into a {_under(held, 'type')!r} account (account/read)",
            False,
        )
    return "", _under(held, "planType") in _INCLUDED


def _provided(config: object, route: Route) -> str:
    """What the merged configuration says of the thread's provider that the route is not, or "".

    A sign-in's is Codex's own, named or left unsaid; a custom provider's is Humanize's own,
    named, addressed and keyed as its way set it, with no retry, no WebSocket and no OpenAI
    sign-in.
    """
    provider = _under(config, "model_provider")
    if route.subscribed:
        if provider not in (None, _OPENAI):
            return f"its provider is {provider!r}, not {_OPENAI}"
        # Each sends a sign-in's requests wherever it names: somebody else's endpoint is no
        # sign-in billed as OpenAI bills it.
        if (base := _under(config, "openai_base_url")) is not None:
            return f"openai_base_url is {base!r}"
        chat = _under(config, "chatgpt_base_url")
        if chat is not None and not _openai(chat):
            return f"chatgpt_base_url is {chat!r}"
        return ""
    if provider != PROVIDER:
        return f"its provider is {provider!r}, not {PROVIDER}"
    held = _under(config, f"model_providers.{PROVIDER}")
    wanted = (
        *_TRANSPORT,
        ("name", route.name),
        ("base_url", route.base_url),
        ("env_key", route.env_key),
    )
    for key, want in wanted:
        if _under(held, key) != want:
            return f"model_providers.{PROVIDER}.{key} is {_under(held, key)!r}"
    for key in ("requires_openai_auth", "auth"):
        if _under(held, key) not in (None, False):
            return f"model_providers.{PROVIDER}.{key} is {_under(held, key)!r}"
    return ""


def _openai(url: object) -> bool:
    """Whether a `chatgpt_base_url` is OpenAI's own: on chatgpt.com, or a subdomain of it."""
    host = (urlsplit(str(url)).hostname or "").lower()
    return host == _CHATGPT_HOST or host.endswith(f".{_CHATGPT_HOST}")


def _reviewed(apps: object) -> str:
    """Which app, tool or link of `config.apps` puts approvals to a model, or "".

    Codex asks a tool's, then a link's, then an app's, then `_default`'s reviewer
    (`core/src/connectors.rs::mcp_approvals_reviewer_from_layers`), each able to override the
    thread's own.
    """
    if not isinstance(apps, dict):
        return ""
    for name, app in cast("dict[str, Any]", apps).items():
        if not isinstance(app, dict):
            continue
        held = cast("dict[str, Any]", app)
        if held.get("approvals_reviewer") not in (None, _USER):
            return (
                f"apps.{name}.approvals_reviewer is {held.get('approvals_reviewer')!r}"
            )
        for group in ("tools", "links"):
            parts = held.get(group)
            for sub, one in (
                cast("dict[str, Any]", parts).items() if isinstance(parts, dict) else ()
            ):
                said = _under(one, "approvals_reviewer")
                if said not in (None, _USER):
                    return f"apps.{name}.{group}.{sub}.approvals_reviewer is {said!r}"
    return ""


def unanswered(started: Mapping[str, Any], route: Route) -> str:
    """What a `thread/start` or `thread/resume` answer says an accounted thread cannot run as.

    A thread already loaded may be picked up under the settings it was loaded with, whatever
    the pick-up asked for, so its answer is read as a start's is.

    Args:
      started: The answer.
      route: Where the account's turns go, as its way set it.

    Returns:
      What is wrong: the thread's provider not the route's -- Humanize's own, or Codex's own
      for a sign-in --, or its approvals put to anyone but this client -- a field every answer
      carries.
    """
    if started.get("modelProvider") != route.provider:
        return f"its thread runs at provider {started.get('modelProvider')!r}"
    if started.get("approvalsReviewer") != _USER:
        return f"its thread puts approvals to {started.get('approvalsReviewer')!r}"
    return ""
