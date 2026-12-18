"""What makes a Codex turn accounted, where strict cost caps take what is accounted.

Codex's app server writes a record into a thread's rollout for every response its turns get
back with its usage, and announces each response as it completes to a client that opted into
raw events: :mod:`hmz.harnessdrivers.builtin.codex.ledger` settles every turn from both. That
is accounted spending (:class:`~hmz.model.budget.Counting`), never exact: what the records
cannot see is a residual the documentation states. Three things keep it sound, each here:

- The way the account was made (:func:`uncounted`): a custom provider of Humanize's own, the
  `openai-gateway` and `azure` ways, whose transport retries the launch switches off. A
  ChatGPT sign-in is not accounted yet: its figures are API-equivalent rather than billed
  spend, which Humanize does not tell apart yet; every other way is billed as nothing the
  records settle.
- The configuration (:func:`uncounted`, :func:`controls`): whatever Codex would spend outside
  its records is switched off where the flow left it at its default, and refused where the
  flow turned it on.
- Live verification of each thread before its first turn (:func:`unverified`,
  :func:`unanswered`): the provider and the controls as the server merged them for the
  thread's own directory, the requirements it runs under, and its own answer to
  `thread/start`.

Read off codex-cli 0.177.4, which Humanize requires, and verified against its app server.
"""

# It reads what the package's settings name as their own, which is what the underscore keeps out
# of the package rather than out of it.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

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
    "launched",
    "route",
    "unanswered",
    "uncounted",
    "unverified",
]

#: The provider Humanize's own ways name (`model_provider=humanize`, codex/profile.py).
PROVIDER = "humanize"

#: The ways an account is made by whose turns can be accounted: a custom provider of Humanize's
#: own, an endpoint speaking OpenAI's API at list prices.
_CUSTOM = frozenset({"openai-gateway", "azure"})

#: Why a turn of an account made each other way is not accounted, as the admission says it.
_SUBSCRIBED = (
    "signs in to ChatGPT, whose figures are API-equivalent rather than billed spend, which "
    "accounted strict cost caps do not take yet"
)
_UNACCOUNTED = {
    "": "runs as whatever Codex is signed into here, which accounted strict cost caps do "
    "not take yet",
    "env": "runs on variables of its own, which may point Codex at anything",
    "login": _SUBSCRIBED,
    "device": _SUBSCRIBED,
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
#: and five by default), and no WebSocket, whose fallback to HTTPS is itself a resend. The
#: first is also what says a server was launched accounted (:func:`launched`).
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
    """Where an account's custom provider sends its turns, as its way set it.

    Attributes:
      name: What it is called, which Codex chooses how to speak to it by -- a name of Amazon
        Bedrock's or Google Cloud's makes it theirs, whatever its id.
      base_url: Where its requests go.
      env_key: The variable its key is in.
    """

    name: str
    base_url: str
    env_key: str

    @property
    def place(self) -> str:
        """Where its requests are served from, as the price list charges a place more for."""
        return prices.placed(self.base_url)


def route(args: Sequence[str]) -> Route:
    """The custom provider an account's own arguments set (`Provider.args`), as filled in.

    Args:
      args: The arguments, each `-c` followed by a `key=value`.

    Returns:
      The provider, with "" for whatever they do not set.
    """
    said: dict[str, str] = {}
    for flag, setting in itertools.pairwise(args):
        if flag == "-c":
            key, _, value = setting.partition("=")
            said[key] = value
    return Route(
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
      The reason, naming the way or the setting, or "" for turns that can be.
    """
    if way not in _CUSTOM:
        return _UNACCOUNTED.get(way, f"was made the {way} way, which nothing settles")
    if own_agents is True:
        return "turns Codex's own agents on (own_agents=True)"
    if memory:
        return "keeps Codex's memory on (memory=True)"
    for name, on in features.items():
        if on is True and _ALIASES.get(name, name) in _REFUSED:
            return f"turns [features] {name} on"
    return ""


def controls() -> list[str]:
    """What an accounted launch adds to the app server's command line.

    Beside its own agents and its web search turned off, which the agent's command line says
    for itself: the features :data:`_OFF`, the post-turn compaction threshold at 0, and the
    custom provider's transport (:data:`_TRANSPORT`), each a flag or a `-c`, which no layer
    below the command line can move, and which :func:`unverified` reads back as merged.
    """
    argv: list[str] = []
    for name in _OFF:
        argv += ["--disable", name]
    argv += ["-c", f"{_POST_TURN}=0"]
    for key, value in _TRANSPORT:
        said = str(value).lower() if isinstance(value, bool) else str(value)
        argv += ["-c", f"model_providers.{PROVIDER}.{key}={said}"]
    return argv


def launched(argv: Sequence[str]) -> bool:
    """Whether an app server was started with what :func:`controls` adds."""
    key, value = _TRANSPORT[0]
    return f"model_providers.{PROVIDER}.{key}={value}" in argv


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
      route: Where the account's provider sends its turns, as its way set it.

    Returns:
      What is wrong, naming the setting: Codex's own agents, a model aside or its memory left
      on (:func:`~hmz.harnessdrivers.builtin.codex.settled.agents_left`,
      :func:`~hmz.harnessdrivers.builtin.codex.settled.memory_left`); the provider not
      Humanize's own, not named, addressed or keyed as its way set it, or signing in to OpenAI,
      or Codex saying it needs an OpenAI sign-in; a transport retry, a WebSocket, a feature of
      :data:`_OFF` or a realtime feature on; the post-turn threshold above 0 or unsaid; the web
      search on; a reviewer other than this client; a requirement pinning any of that, the
      providers, or automatic review on the model.
    """
    pinned = pins(answer)
    if pinned is None:
        return "its app server answered configRequirements/read with no requirements"
    if answered(auth).get("requiresOpenaiAuth") is not False:
        return "its app server says it needs an OpenAI sign-in (getAuthStatus)"
    read = answered(configured)
    on = frozenset(_ALIASES.get(name, name) for name, value in pinned.items() if value)
    if said := agents_left(read, pinned, _KEEPER) or memory_left(read, on):
        return said.removeprefix("codex: ")
    config = _under(read, "config")
    if _under(config, "model_provider") != PROVIDER:
        return f"its provider is {_under(config, 'model_provider')!r}, not {PROVIDER}"
    provider = _under(config, f"model_providers.{PROVIDER}")
    wanted = (
        *_TRANSPORT,
        ("name", route.name),
        ("base_url", route.base_url),
        ("env_key", route.env_key),
    )
    for key, want in wanted:
        if _under(provider, key) != want:
            return f"model_providers.{PROVIDER}.{key} is {_under(provider, key)!r}"
    for key in ("requires_openai_auth", "auth"):
        if _under(provider, key) not in (None, False):
            return f"model_providers.{PROVIDER}.{key} is {_under(provider, key)!r}"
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
    if requirements.get("modelProviders"):
        return "its requirements pin model_providers"
    auto = _under(requirements, "autoReview.requiredOnModels")
    if isinstance(auto, list) and model in cast("list[Any]", auto):
        return f"its requirements have {model} reviewed automatically"
    return ""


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


def unanswered(started: Mapping[str, Any]) -> str:
    """What a `thread/start` or `thread/resume` answer says an accounted thread cannot run as.

    A thread already loaded may be picked up under the settings it was loaded with, whatever
    the pick-up asked for, so its answer is read as a start's is.

    Args:
      started: The answer.

    Returns:
      What is wrong: the thread's provider not Humanize's own, or its approvals put to anyone
      but this client -- a field every answer carries.
    """
    if started.get("modelProvider") != PROVIDER:
        return f"its thread runs at provider {started.get('modelProvider')!r}"
    if started.get("approvalsReviewer") != _USER:
        return f"its thread puts approvals to {started.get('approvalsReviewer')!r}"
    return ""
