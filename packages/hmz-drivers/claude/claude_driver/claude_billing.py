"""How a Claude Code process is billed, read off Claude Code itself, and held for its life.

What serves a process is never read off the way its account was made. It is read off three
things, each the process's own:

- `claude auth status --json`, run through the same launch as the process -- its account's
  environment, its virtual home, its directory and its command-line settings -- before it
  starts: `authMethod`, `apiProvider` and `subscriptionType` (:func:`classify`'s `status`);
- the `system/init` the process says first, before any request: `served_by_anthropic` and
  `apiKeySource` (:func:`classify`'s `init`);
- its effective environment, each variable the classification reads as Claude Code resolves it
  from the settings layers over the environment the process starts with (:func:`environment`).

Only what positively says how a process is billed classifies it (:class:`Basis`); anything
else leaves it unresolved, and what it spends not known. A subscription that includes its use
is exact, its figures API-equivalent. Everything billed per token -- by Anthropic's rules, by a
gateway, by a cloud that prices itself -- is accounted, priced at the geography asked or at the
premium that can apply, over rather than under (:attr:`Billed.place`).

A running Claude Code applies a settings change live and keeps a variable a settings file set
after the file is gone (2.1.346, probed offline with fakes), so under a strict cost cap the
process is started with every classification input said on its own command line at its launch
value (:func:`pins`): that outranks the layers a session's own tools can write, and holds the
classification for the process's life. Read off Claude Code 2.1.346: its CLI reference and
type documentation for the values of `authMethod` and `apiKeySource`, and probes with fake
credentials and no network for what each answers for each way it is pointed at a backend.
"""

from __future__ import annotations

import enum
import hashlib
import json
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

from hmz.harnessdrivers.engine import Counting, prices

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.harnessdrivers.engine import Attempt

__all__ = [
    "CREDENTIALS",
    "EXTRA",
    "NAMES",
    "ROUTES",
    "UNREAD",
    "Basis",
    "Billed",
    "Environment",
    "Held",
    "classify",
    "environment",
    "invalidated",
    "pins",
    "stamp",
    "unheld",
    "unreadable",
    "unresolved",
]


class Basis(enum.Enum):
    """How a process is billed, as its classification found it.

    Attributes:
      SUBSCRIPTION: Under a claude.ai plan that includes its use, on Anthropic's own API:
        exact, API-equivalent.
      PER_TOKEN: Per token by Anthropic's rules -- an Enterprise plan, a setup token, a key,
        or a cloud Anthropic manages: accounted, priced at the geography asked.
      GATEWAY: By whatever serves it in Anthropic's place: accounted, list-price estimates.
      CLOUD: By a cloud that prices its regions itself (Bedrock, Mantle, Vertex, Foundry):
        accounted, at the highest regional or data-zone premium that can apply.
      UNRESOLVED: By nothing its evidence positively says: not known.
    """

    SUBSCRIPTION = enum.auto()
    PER_TOKEN = enum.auto()
    GATEWAY = enum.auto()
    CLOUD = enum.auto()
    UNRESOLVED = enum.auto()


#: The credentials that can outrank a stored sign-in, as Claude Code 2.1.346 reads them: each
#: rules a subscription out, and none is ever written on a command line. A header of any kind
#: is among them, since its value can carry one.
CREDENTIALS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_CUSTOM_HEADERS",
    "ANTHROPIC_FEDERATION_RULE_ID",
    "ANTHROPIC_IDENTITY_TOKEN",
    "ANTHROPIC_IDENTITY_TOKEN_FILE",
    "ANTHROPIC_PROFILE",
    "ANTHROPIC_CONFIG_DIR",
    "CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR",
    "CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR",
)

#: Where a process's requests go: Anthropic's own API or another, and the clouds' switches and
#: endpoints.
_BASE = "ANTHROPIC_BASE_URL"
_SETUP_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 -- a variable's name, not its value
_OVERRIDES = {
    "bedrock": "ANTHROPIC_BEDROCK_BASE_URL",
    "vertex": "ANTHROPIC_VERTEX_BASE_URL",
    "foundry": "ANTHROPIC_FOUNDRY_BASE_URL",
}
ROUTES = (
    _BASE,
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_CODE_USE_MANTLE",
    "CLAUDE_CODE_USE_ANTHROPIC_AWS",
    "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
    *_OVERRIDES.values(),
)

#: Where a process asks its requests be served: `inference_geo` in the extra body.
EXTRA = "CLAUDE_CODE_EXTRA_BODY"

#: The settings that name a program Claude Code takes a key, or its managed settings, from.
_HELPER = "apiKeyHelper"
_POLICY_HELPER = "policyHelper"

#: How `claude auth status` names each sign-in, and its provider.
_PLAN = "claude.ai"
_TOKEN = "oauth_token"  # noqa: S105 -- how auth status names a sign-in, not a token
_KEYED = frozenset({"api_key", "api_key_helper"})
_CLOUDED = "third_party"
_FIRST = "firstParty"

#: The plans whose use of Claude Code they include, as `subscriptionType` names them; and the
#: one that bills every token at API rates.
_INCLUDED = frozenset({"pro", "max", "team", "ultra"})
_ENTERPRISE = "enterprise"

#: What a `system/init` says a key came from under a key's sign-in, and under any other.
_KEY_SOURCES = frozenset({"ANTHROPIC_API_KEY", "apiKeyHelper", "/login managed key"})
_NO_KEY = "none"

#: The host of Anthropic's own API, which a base URL may name without being a gateway.
_ANTHROPIC = "api.anthropic.com"

#: The clouds that price their regions themselves, as `apiProvider` names them, each with what
#: it is called and where its premium is priced (:mod:`~hmz.harnessdrivers.engine.prices`).
_CLOUDS = {
    "bedrock": ("Amazon Bedrock", prices.CLOUD_REGIONAL),
    "mantle": ("Amazon Bedrock Mantle", prices.CLOUD_REGIONAL),
    "vertex": ("Google Vertex AI", prices.CLOUD_REGIONAL),
    "foundry": ("Microsoft Foundry", prices.FOUNDRY_ZONE),
}

#: The clouds Anthropic manages, billed per token by Anthropic's rules.
_MANAGED_CLOUDS = {
    "anthropicAws": "Claude Platform on AWS",
    "anthropicGoogleCloud": "Claude Models on Google Cloud",
}


@dataclass(frozen=True, slots=True)
class Environment:
    """What a process's settings layers and environment say, as Claude Code resolves them.

    Attributes:
      values: Each classification variable that resolves to something, with its value.
      unreadable: Those whose value cannot be told, a layer setting it to no string: a
        credential among them reads as set, a route or the extra body as unknown.
      helper: Whether a key helper is set; None where that cannot be told.
      policed: Whether a managed source names a `policyHelper`, whose output replaces managed
        settings nothing here reads.
      read: False for a process whose layers nothing here reads: one whose Claude runs on
        another machine, or in a target's own environment, or one a layer of which could not
        be read.
      stamp: What its managed sources say of the classification, as a digest
        (:func:`stamp`); "" where they were not read.
      reason: Why its layers were not read, for one whose are not.
    """

    values: Mapping[str, str]
    unreadable: frozenset[str] = frozenset()
    helper: bool | None = False
    policed: bool = False
    read: bool = True
    stamp: str = ""
    reason: str = ""

    def set(self, name: str) -> bool:
        """Whether a variable is set to something, or might be."""
        return name in self.unreadable or bool(self.values.get(name))


#: Every variable the classification reads.
NAMES = (*CREDENTIALS, *ROUTES, EXTRA)

#: A process whose layers nothing here reads: every input unknown, so no credential is known
#: to be absent and no geography known to be asked.
UNREAD = Environment(
    {},
    frozenset(NAMES),
    helper=None,
    read=False,
    reason="its Claude runs where nothing here reads its settings",
)


def unreadable(where: str) -> Environment:
    """A process one of whose settings files is there and cannot be read: read as :data:`UNREAD`."""
    return replace(UNREAD, reason=f"its settings file {where} cannot be read")


_UNSAID = object()


def _resolved(name: str, layers: Sequence[Mapping[str, Any]]) -> object:
    """What the layers, highest first, set `name` to; :data:`_UNSAID` where none sets it."""
    for one in layers:
        if name in one:
            return one[name]
    return _UNSAID


def stamp(managed: Sequence[Mapping[str, Any]]) -> str:
    """What managed sources, highest first, say of a process's classification, as a digest.

    Each source's `env` for the variables the classification reads, its key helper and its
    policy helper: two reads compare equal where nothing that decides how the process is
    billed moved, however else the files were rewritten.

    Args:
      managed: The managed sources' settings, highest first.

    Returns:
      A digest of what they say of it, never what they say: a credential is never kept.
    """
    said = [
        {
            "env": {name: one_env[name] for name in NAMES if name in one_env},
            **{key: one[key] for key in (_HELPER, _POLICY_HELPER) if key in one},
        }
        for one in managed
        for one_env in (_env(one),)
    ]
    return hashlib.sha256(
        json.dumps(said, sort_keys=True, default=repr).encode()
    ).hexdigest()


def _env(settings: Mapping[str, Any]) -> Mapping[str, Any]:
    """What one layer's `env` sets, or nothing for one that says none or no mapping."""
    held = settings.get("env")
    return cast("dict[str, Any]", held) if isinstance(held, dict) else {}


def environment(
    managed: Sequence[Mapping[str, Any]],
    ranked: Sequence[Mapping[str, Any]],
    environ: Mapping[str, str],
) -> Environment:
    """Each classification input of a process, as Claude Code resolves it.

    Every layer's `env` outranks the environment the process starts with, the first layer
    setting a variable winning, the managed sources first in their own rank
    (:func:`~.claude_settings.layered`).

    Args:
      managed: The managed sources' settings, highest first.
      ranked: The other layers' settings, highest first.
      environ: The environment the process starts with.

    Returns:
      What they resolve to, with the managed sources' :func:`stamp`.
    """
    layers = [*managed, *ranked]
    envs = [_env(one) for one in layers]
    values: dict[str, str] = {}
    unreadable: set[str] = set()
    for name in NAMES:
        said = _resolved(name, envs)
        if said is _UNSAID:
            if (inherited := environ.get(name)) is not None:
                values[name] = inherited
            continue
        if not isinstance(said, str):
            unreadable.add(
                name
            )  # null among them: what Claude Code makes of it is not known
            continue
        values[name] = said
    helper = _resolved(_HELPER, layers)
    return Environment(
        values,
        frozenset(unreadable),
        False
        if helper in (_UNSAID, "")
        else (True if isinstance(helper, str) else None),
        any(one.get(_POLICY_HELPER) for one in managed),
        stamp=stamp(managed),
    )


#: The routes that are endpoints, which can carry credentials of their own.
_ENDPOINTS = frozenset({_BASE, *_OVERRIDES.values()})


def _holdable(name: str, value: str) -> bool:
    """Whether a route's value can be written on a command line to hold it.

    Anything but an endpoint; an endpoint only where it parses, names a scheme and a host,
    and carries nothing that can be a credential: no user part, query or fragment.
    """
    if not value or name not in _ENDPOINTS:
        return True
    try:
        parts = urlsplit(value)
        _ = parts.port  # a port that is no number is no endpoint
    except ValueError:
        return False
    return bool(parts.scheme and parts.hostname) and not (
        parts.username or parts.password or parts.query or parts.fragment
    )


def unheld(env: Environment) -> str:
    """The first route a command line cannot hold at its launch value, or "" for none.

    One whose value cannot be told, or an endpoint that cannot be written there
    (:func:`_holdable`).
    """
    return next(
        (
            name
            for name in ROUTES
            if name in env.unreadable or not _holdable(name, env.values.get(name, ""))
        ),
        "",
    )


def pins(env: Environment) -> dict[str, Any]:
    """What a process's command line says to hold its classification inputs for its life.

    Every credential, route and the extra body at what it resolved to at launch -- empty where
    it is unset, the extra body an empty object -- and the key helper empty where none is set:
    the command line's settings outrank the local, shared-project and user layers, the ones a
    session's own tools can write, and a probe found these change nothing at launch and hold
    against those layers changing. A credential that is set is never written, and so is not
    held, nor is a route that cannot be written there or whose value cannot be told
    (:func:`unheld`, which leaves the process unresolved, :func:`classify`), nor an extra
    body whose value cannot be told, priced at the US-only rate either way.

    Args:
      env: The process's effective environment, as it launches.

    Returns:
      The settings to say with the process's others: an `env`, and an `apiKeyHelper`.
    """
    said: dict[str, str] = {
        name: ""
        for name in CREDENTIALS
        if name not in env.unreadable and not env.values.get(name)
    }
    for name in ROUTES:
        value = env.values.get(name, "")
        if name not in env.unreadable and _holdable(name, value):
            said[name] = value
    if EXTRA not in env.unreadable:
        said[EXTRA] = env.values.get(EXTRA) or "{}"
    held: dict[str, Any] = {"env": said}
    if env.helper is False:
        held[_HELPER] = ""
    return held


@dataclass(frozen=True, slots=True)
class Billed:
    """How one process is billed, and why it is no better known, as its classification found.

    Attributes:
      basis: How it is billed.
      place: Where its requests are priced as served from
        (:mod:`~hmz.harnessdrivers.engine.prices`): the US-only rate where it asks for it or its
        geography cannot be read, a cloud's premium, or "" for the standard rate.
      why: What keeps it from exact, or why it is unresolved, as a turn refused for it says.
      confirmed: Whether its `system/init` was read into it: only then is a subscription's
        spending API-equivalent.
    """

    basis: Basis
    place: str = ""
    why: str = ""
    confirmed: bool = False

    @property
    def counting(self) -> Counting:
        """Exact for a subscription, not known for an unresolved process, accounted otherwise."""
        if self.basis is Basis.SUBSCRIPTION:
            return Counting.EXACT
        if self.basis is Basis.UNRESOLVED:
            return Counting.UNKNOWN
        return Counting.ACCOUNTED

    def charges(self, attempt: Attempt) -> Counting:
        """Says to an attempt of the process how well it is known, and how it is paid for.

        Args:
          attempt: The attempt.

        Returns:
          How well it is known (:attr:`counting`).
        """
        if self.basis is Basis.SUBSCRIPTION and self.confirmed:
            attempt.subscribed()
        counting = self.counting
        if counting is Counting.ACCOUNTED:
            attempt.accounted()
        elif counting is Counting.UNKNOWN:
            attempt.inexact()
        return counting


@dataclass(frozen=True, slots=True)
class Held:
    """What one process was classified from as it launched, kept for its life.

    Attributes:
      env: Its effective environment.
      told: The settings its command line says, its pins among them under a strict cost cap.
      status: What `claude auth status --json` said through its launch.
      stamp: What its managed sources said of its classification then (:func:`stamp`).
      billed: How it is billed, as last read.
      pinned: Whether it runs under a strict cost cap, its classification inputs held.
      invalid: Why nothing can resolve it any more, where that is so: what it was read from
        moved as it was read, or an init contradicted an earlier one.
    """

    env: Environment
    told: str
    status: Mapping[str, Any]
    stamp: str
    billed: Billed
    pinned: bool
    invalid: str = ""

    def confirmed(self, init: Mapping[str, Any]) -> Held:
        """The same process, read again with what a `system/init` of it says.

        An init can resolve what its launch left open -- one saying something other than
        Anthropic serves it makes it a gateway, whatever signs it in -- but not what made the
        launch invalid (:attr:`invalid`). And one an earlier init confirmed that a later one
        classifies otherwise is not known from then on: the two cannot both be how it is billed.
        """
        if self.invalid:
            return replace(self, billed=replace(self.billed, confirmed=True))
        billed = classify(self.status, self.env, init, pinned=self.pinned)
        if self.billed.confirmed and (billed.basis, billed.place) != (
            self.billed.basis,
            self.billed.place,
        ):
            why = "a system/init of it contradicts the one before it"
            return replace(
                self,
                billed=replace(unresolved(why, self.env), confirmed=True),
                invalid=why,
            )
        return replace(self, billed=billed)

    def anew(self) -> Held:
        """The same classification, for another process its launch read was not taken for.

        Unconfirmed: what that process spends before its own `system/init` is not known.
        """
        return replace(self, billed=replace(self.billed, confirmed=False))

    def drifted(self, status: Mapping[str, Any], stamp: str) -> bool:
        """Whether a later read differs from the launch's: the sign-in, or a managed source.

        Compared by what `claude auth status` names -- the way it signs in, its provider and
        plan, never a token, which Claude Code rewrites as it refreshes it -- and by what the
        managed sources say of the classification (:func:`stamp`).
        """
        return _named(status) != _named(self.status) or stamp != self.stamp


def _named(status: Mapping[str, Any]) -> tuple[object, ...]:
    """What `claude auth status` names of a sign-in: how, through what, on which plan."""
    return tuple(
        status.get(key) for key in ("authMethod", "apiProvider", "subscriptionType")
    )


def unresolved(why: str, env: Environment | None = None) -> Billed:
    """A process whose evidence says nothing positive of how it is billed, and why.

    Priced at the geography its environment asks, where that is given: the US-only rate where
    what it asks cannot be read, over rather than under.
    """
    return Billed(Basis.UNRESOLVED, "" if env is None else _geography(env)[0], why)


def invalidated(billed: Billed, why: str, env: Environment) -> Billed:
    """A classification made invalid, priced at what it would still spend at.

    A cloud's premium and a geography's rate stay; a subscription's included use gives way to
    the geography its environment asks, as a process not known is priced (:func:`unresolved`).
    """
    unknown = unresolved(why, env)
    if billed.basis is Basis.SUBSCRIPTION:
        return unknown
    return replace(unknown, place=billed.place or unknown.place)


def _geography(env: Environment) -> tuple[str, str]:
    """Where an extra body asks requests be served, as the place they are priced at and why.

    Returns:
      The US-only rate where it asks for it, or where what it asks cannot be read; the
      standard rate where it asks for anywhere or asks nothing, with the residual that leaves.
    """
    unread = (
        prices.ANTHROPIC_US,
        "its CLAUDE_CODE_EXTRA_BODY cannot be read, so it is counted at the US-only rate",
    )
    if EXTRA in env.unreadable:
        return unread
    extra = env.values.get(EXTRA)
    if not extra:
        asked: object = None
    else:
        try:
            body: object = json.loads(extra)
        except ValueError:
            return unread
        if not isinstance(body, dict):
            return unread
        asked = cast("dict[str, Any]", body).get("inference_geo")
    if asked is None:
        return "", (
            "it asks no inference_geo, so its workspace's default decides, 10% more than "
            "counted where that is US-only"
        )
    if asked == "global":
        return "", (
            "an organization policy can drop the inference_geo it asks for, and a US-only "
            "default then bills 10% more than counted"
        )
    if asked == "us":
        return prices.ANTHROPIC_US, ""
    return unread


def _per_token(why: str, env: Environment) -> Billed:
    """A process billed per token by Anthropic's rules, priced at the geography it asks."""
    place, residual = _geography(env)
    return Billed(Basis.PER_TOKEN, place, f"{why}; {residual}" if residual else why)


def _outranking(env: Environment, *, besides: str = "") -> str:
    """The credentials set that can outrank a stored sign-in, named; "" for none."""
    named = [name for name in CREDENTIALS if name != besides and env.set(name)]
    if env.helper is not False:
        named.append(_HELPER)
    return ", ".join(named)


def classify(
    status: Mapping[str, Any],
    env: Environment,
    init: Mapping[str, Any] | None = None,
    *,
    pinned: bool,
) -> Billed:
    """How a process is billed, by the evidence so far.

    Before its `system/init`, a process on Anthropic's own API is taken at what its sign-in and
    environment say -- a base URL of somebody else's a gateway already -- and its spending is
    API-equivalent only once the init says Anthropic serves it (:attr:`Billed.confirmed`).

    Args:
      status: What `claude auth status --json` said, or nothing where it said nothing readable.
      env: Its effective environment, as it launched.
      init: Its `system/init`, or None before it is said.
      pinned: Whether it runs under a strict cost cap, so that its classification inputs are
        to be held on its command line (:func:`pins`): one that cannot be held is unresolved.

    Returns:
      The classification.
    """
    billed = _classified(status, env, init, pinned)
    if billed.basis is Basis.UNRESOLVED and not billed.place:
        billed = replace(billed, place=unresolved(billed.why, env).place)
    return replace(billed, confirmed=init is not None)


def _classified(
    status: Mapping[str, Any],
    env: Environment,
    init: Mapping[str, Any] | None,
    pinned: bool,  # noqa: FBT001 -- :func:`classify`'s own, passed on
) -> Billed:
    """:func:`classify`, but for whether the init was read into it."""
    if pinned and not env.read:
        return unresolved(
            f"{env.reason}, so what it starts with cannot be held for the run"
        )
    if pinned and (route := unheld(env)):
        return unresolved(
            f"{route} cannot be held for the run: its value cannot be read, or it is an "
            "endpoint that could carry a credential, which is never written on a command line"
        )
    method, provider = status.get("authMethod"), status.get("apiProvider")
    if not isinstance(method, str) or not isinstance(provider, str):
        return unresolved(
            f"claude auth status names no sign-in it knows ({method!r} on {provider!r})"
        )
    if method == _CLOUDED:
        return _clouded(provider, env)
    if provider != _FIRST:
        return unresolved(
            f"claude auth status names no provider it knows ({provider!r})"
        )
    served = None if init is None else init.get("served_by_anthropic")
    # Either says so, and it is a gateway: an init saying Anthropic serves it does not make an
    # endpoint of somebody else's Anthropic's.
    if served is False or _elsewhere(env) is True:
        place, _ = _geography(env)
        return Billed(
            Basis.GATEWAY,
            place,
            "something other than Anthropic serves it, so its figures are list-price "
            "estimates and the gateway's own prices are its own",
        )
    if init is not None and served is not True:
        return unresolved("its system/init does not say whether Anthropic serves it")
    # Where its key came from, as its init says it: None before the init, which confirms
    # nothing yet; after it, only "none" says no key stands in for a sign-in.
    source: object = None if init is None else init.get("apiKeySource")
    if init is not None and not isinstance(source, str):
        return unresolved("its system/init does not say where its key comes from")
    if method == _PLAN:
        return _signed_in(status.get("subscriptionType"), env, source)
    if method == _TOKEN:
        if (
            env.values.get(_SETUP_TOKEN)
            and _SETUP_TOKEN not in env.unreadable
            and not _outranking(env, besides=_SETUP_TOKEN)
            and source in (None, _NO_KEY)
        ):
            return _per_token(
                "it signs in with a setup token, counted as billed per token: over, where "
                "its plan includes the use",
                env,
            )
        return unresolved(
            "it signs in with a token that can be any bearer credential or a federation"
        )
    if method in _KEYED:
        if init is not None and source not in _KEY_SOURCES:
            return unresolved(
                f"it signs in with a key, but its system/init names none ({source!r})"
            )
        return _per_token("it uses an API key, billed per token", env)
    return unresolved(
        f"it signs in as {method!r}, which says nothing of how it is billed"
    )


def _clouded(provider: object, env: Environment) -> Billed:
    """A process on a cloud, as `claude auth status` names it."""
    if isinstance(provider, str) and provider in _CLOUDS:
        name, place = _CLOUDS[provider]
        override = _OVERRIDES.get(provider, "")
        why = (
            f"it runs on {name}, which prices its regions itself, counted at the highest "
            "premium that can apply, 10%; the cloud's own prices may differ"
        )
        if override and env.set(override):
            why += f", and {override} sends it through an endpoint whose prices are its own"
        return Billed(Basis.CLOUD, place, why)
    if isinstance(provider, str) and provider in _MANAGED_CLOUDS:
        return _per_token(
            f"it runs on {_MANAGED_CLOUDS[provider]}, billed per token by Anthropic",
            env,
        )
    return unresolved(f"it runs on a cloud Humanize does not know ({provider!r})")


def _signed_in(plan: object, env: Environment, source: object) -> Billed:
    """A process signed in to claude.ai on a plan, served by Anthropic.

    `source` is where its init says its key comes from: None before the init, which confirms
    nothing yet, and only `none` confirms that no key stands in for the sign-in.
    """
    keyed = source not in (None, _NO_KEY)
    if not isinstance(plan, str) and plan is not None:
        return unresolved(f"claude auth status names a plan that is no name ({plan!r})")
    if plan in _INCLUDED:
        if outranking := _outranking(env):
            return unresolved(
                f"it signs in to a claude.ai {plan} plan, but {outranking} can outrank "
                "that sign-in"
            )
        if env.policed:
            return unresolved(
                "a managed policyHelper replaces managed settings nothing here reads"
            )
        if keyed:
            return unresolved(
                f"it signs in to a claude.ai plan, but its system/init names a key ({source!r})"
            )
        return Billed(Basis.SUBSCRIPTION)
    if plan == _ENTERPRISE:
        if keyed:
            return unresolved(
                f"it signs in to claude.ai, but its system/init names a key ({source!r})"
            )
        return _per_token(
            "it signs in to a claude.ai Enterprise plan, which bills every token at API rates",
            env,
        )
    if not plan:
        return unresolved("it signs in to claude.ai, but no plan is named")
    return unresolved(
        f"it signs in to claude.ai on a plan Humanize does not know ({plan!r})"
    )


def _elsewhere(env: Environment) -> bool | None:
    """Whether its base URL sends requests anywhere but Anthropic's own API.

    None where that cannot be told: a value that is no string or no endpoint, which the init
    decides, and which no strict cap holds (:func:`unheld`).
    """
    if _BASE in env.unreadable:
        return None
    base = env.values.get(_BASE, "")
    if not base:
        return False
    try:
        host = urlsplit(base).hostname
    except ValueError:
        return None
    if not host:
        return None
    return host.lower() != _ANTHROPIC
