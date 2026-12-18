"""What a Codex agent is configured with, and what such a configuration may not say.

:class:`CodexAgentConfig`: the common model and effort, and its app server's own -- the
overrides, the features, its own agents, the approval policy, what runs outside its sandbox --
each checked as it is made (:func:`_overrides`, :func:`_features`). Read by
:mod:`hmz.harnessdrivers.builtin.codex.agent`, which starts what it says.
"""

# It reads what the package's settings name as their own, which is what the underscore keeps out
# of the package rather than out of it.
# pyright: reportPrivateUsage=false

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from hmz.harnessdrivers.builtin.codex.settings import _MEMORIES, _MULTI_AGENT
from hmz.harnessdrivers.engine import AgentConfig

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["CodexAgentConfig"]

#: `-c` keys this driver may take. They are process configuration of the app server, and
#: none of them is already a field of AgentConfig -- model, effort and the fence are asked
#: elsewhere, and a second place for them would be two answers.
#:
#: Both are still keys codex-cli 0.153.4 knows: `codex app-server --strict-config -c KEY=...`
#: answers `unknown configuration field` for one it does not, and answers nothing for these.
#: They stay the whole of the list because they are the whole of what `-c` is the right shape
#: for here -- a number a flow picks, with no name to check it against. Everything else 0.153.4
#: lets an app server be started with is a named thing rather than a free key, and a named
#: thing is a field of :class:`CodexAgentConfig`: a feature is `features`, and refusing a
#: setting this Codex has never heard of is `strict_config`. `-c features.<name>=` would reach
#: the first of those as a raw key, which is the same switch written where nothing can check
#: the name, so it is not admitted here.
_OVERRIDE_KEYS = frozenset({"model_context_window", "model_auto_compact_token_limit"})

#: How long a feature's name may be and what may be in it. Not a list of the features there
#: are: `codex features list` says a hundred and forty of them on 0.153.4 and says a different
#: hundred and forty on the next release -- one written down here would be a list that goes
#: stale into a flow refusing a switch the CLI in front of it has. So what is checked is that
#: the name is a name, and Codex is left to say whether it is one of its own.
_FEATURE_MAX_CHARS = 64

#: What a feature may not be about, each of them a question the flow has already been asked
#: somewhere else. Whether the agent may reach out of the machine is `web_search` and what it
#: may do at all is `fence`, both said where the flow declares the place an agent fills
#: -- and both of them tightened onto an agent handed down to a subflow, which a setting that
#: travelled beside them untouched would tighten around. A flow that declared no web and was
#: given an agent with a browser switched on is a setting that lies, which is the failure
#: declaring these beforehand exists to prevent.
#:
#: Matched as the start of a name rather than as a name, because Codex renames these between
#: releases: `web_search_cached` and `web_search_request` are deprecated on 0.153.4,
#: `standalone_web_search` is the one under development, and `search_tool` and `tool_search`
#: are already removed. A list of exact names would be one that lets the next spelling of the
#: same thing straight through.
_ANSWERED = ("browser_use", "computer_use", "standalone_web_search", "web_search")

#: The approval policies a config may put in place of the one its grant is told with, "" being
#: that one (:func:`sandboxing`).
_APPROVAL_POLICIES = ("", "untrusted", "on-failure", "on-request", "never")


def _overrides(given: Sequence[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    """The app-server `-c` pairs, or a reason they cannot be taken.

    Args:
      given: What was asked for, as ``(key, value)`` in the order it was written.

    Returns:
      The same pairs, stripped, in that order.

    Raises:
      ValueError: If a key is not one of :data:`_OVERRIDE_KEYS`, is repeated, is not a
        positive integer, or the compact limit is not below the context window.
    """
    held: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key, value in given:
        name, said = key.strip(), value.strip()
        if name not in _OVERRIDE_KEYS:
            raise ValueError(
                f"{name} is not a Codex override; expected "
                f"{', '.join(sorted(_OVERRIDE_KEYS))}"
            )
        if name in seen:
            raise ValueError(f"{name} was given twice")
        if not said.isdigit() or int(said) < 1:
            raise ValueError(f"{name} must be a positive integer, not {value!r}")
        seen.add(name)
        held.append((name, said))
    window = next(
        (int(said) for name, said in held if name == "model_context_window"), None
    )
    compact = next(
        (int(said) for name, said in held if name == "model_auto_compact_token_limit"),
        None,
    )
    if window is not None and compact is not None and compact >= window:
        raise ValueError(
            "model_auto_compact_token_limit must be below model_context_window"
        )
    return tuple(held)


def _features(given: Sequence[tuple[str, bool]]) -> tuple[tuple[str, bool], ...]:
    """The app-server `--enable` and `--disable` names, or a reason they cannot be taken.

    Args:
      given: What was asked for, as ``(name, on)`` in the order it was written.

    Returns:
      The same pairs, stripped, in that order.

    Raises:
      ValueError: If a name is empty, too long, not a bare lower-case identifier, repeated,
        or one the flow has already been asked -- `goals`, which is
        :attr:`hmz.coganchor.agents.config.AgentConfig.goals`, or anything beginning with one
        of :data:`_ANSWERED`, which is what `web_search` and `fence` say.
    """
    held: list[tuple[str, bool]] = []
    seen: set[str] = set()
    for key, on in given:
        name = key.strip()
        if (
            not name
            or len(name) > _FEATURE_MAX_CHARS
            or not name.replace("_", "").isalnum()
            or name != name.lower()
        ):
            raise ValueError(
                f"{key!r} is not a Codex feature name; expected one of the names "
                "`codex features list` says, as lower-case words joined by underscores"
            )
        if name == "goals":
            raise ValueError(
                "goals is the flow's to say, as AgentConfig(goals=...) -- a second place "
                "for it would be two answers"
            )
        if name.startswith(_ANSWERED):
            raise ValueError(
                f"{name} is what the agent may reach for, which the flow says as "
                "AgentConfig(web_search=...) and AgentConfig(fence=...) where it "
                "declares the place -- a feature is not a second place for it"
            )
        if name in seen:
            raise ValueError(f"{name} was given twice")
        seen.add(name)
        held.append((name, on))
    return tuple(held)


@dataclass(frozen=True, kw_only=True)
class CodexAgentConfig(AgentConfig):
    """What Codex is configured with: the common model and effort, and its app server's own.

    Every field here defaults to whatever a bare `codex app-server` does, so an agent nobody
    configured runs the command line Codex would have run for itself. Each is this agent's
    rather than this machine's: two Codex agents of one flow may take different windows and
    different features, and neither writes the user's `config.toml`.

    Attributes:
      overrides: The `-c` keys Codex treats as process configuration and that
        :class:`AgentConfig` does not already name, as `(key, value)` -- which is
        :data:`_OVERRIDE_KEYS` and no more. Empty for the window and compaction limit Codex
        works out for the model itself.
      features: Codex's own feature flags, on or off by name, as `(name, on)`. These are
        `--enable` and `--disable`, which is what `codex features list` reports and what the
        CLI itself says `-c features.<name>=` means. Empty for the defaults that command
        prints, which is what a bare app server runs at. What is not sayable here is whatever
        the flow has already been asked: `goals` is
        :attr:`~hmz.coganchor.agents.config.AgentConfig.goals`, and the browser, the computer
        and the web families are
        :attr:`~hmz.coganchor.agents.config.AgentConfig.web_search` and
        :attr:`~hmz.coganchor.agents.config.AgentConfig.fence` -- see :data:`_ANSWERED`.
      approvals: Codex's own approval policy, in place of the `never` the fence is told with
        (:func:`sandboxing`), or "" for that. Asked for by a caller that wants every command
        put to it first while the sandbox stays where the fence puts it -- `untrusted` under a fence
        that writes somewhere is full access with nothing but a known-safe read run unasked,
        and every request answered by this client, which grants it unless a hook hung on
        `PERMISSION_REQUEST` refuses. A policy said here is kept on an installation that
        refuses `danger-full-access`, in the sandbox it is stepped down to -- but for `never`,
        which is read as "" there and everywhere; an agent with no fence is told nothing,
        this included.
      unsandboxed: The `cli`-mode tools (:meth:`~hmz.coganchor.agents.SessionBase.shelves`)
        Codex runs outside its own sandbox, each by an execpolicy rule in the virtual home
        (:func:`_ruled`). Codex's `read-only` sandbox refuses the socket a `cli`-mode tool
        reaches this process on, so one that must run there is named here; every other
        command stays in the sandbox, network and all. A name is ruled only while the agent
        shelves a command line of that name, so it never lets out a program of the machine's.
      own_agents: Whether Codex may run agents of its own, on threads of its own and at
        models of its own choosing, which nothing the app server reports says the spending of
        by model. None for Codex's own default: on, as a bare app server runs, but off where
        the run holds its cost limits to accounted spending (`strict_cost_caps =
        "accounted"`), whose turns Codex's own agents would spend outside. False starts the
        server with both of what lets it (:data:`_AGENTS`, :data:`_MULTI_AGENT`) off, and
        what runs a model of its own aside (:data:`_ASIDE`), and refuses each thread whose
        Codex will not say they are off. True asks for them, which such a run refuses.
      strict_config: Whether the app server refuses a setting it does not recognise rather
        than passing over it -- `--strict-config`. False, as Codex's own default is. A flow
        that turns it on finds out at the first turn that a key it names has been renamed by
        a newer Codex, rather than finding out from an agent quietly not doing the thing; the
        cost is that it also refuses the person at this machine's `config.toml` over a key
        *they* have left behind, which is why it is theirs to ask for rather than ours to
        assume.

    Two things a reader will look for and not find, because codex-cli 0.153.4 does not put
    them on this subcommand at all: `-p/--profile`, which layers `$CODEX_HOME/<name>.config.toml`,
    and `--add-dir`, which widens the workspace. Both are on `codex` and on `codex exec`, and
    `codex app-server` answers `error: unexpected argument` to either. A profile has no
    equivalent here -- `-c profile=` is the older table in `config.toml` rather than the file
    `-p` layers -- and the extra writable directory Codex does have on the app server is a
    field of a turn's `sandboxPolicy` rather than of a server, which is a larger thing than a
    flag and not one anything here has asked for yet.
    """

    #: `overrides` and nothing else. Both keys :data:`_OVERRIDE_KEYS` admits are measurements
    #: of one model -- how much context it holds, and where compaction has to start to stay
    #: inside that -- so a step onto another model of this same CLI is the one moment they
    #: stop being true. A window that was right for `gpt-5.6-sol` handed to a smaller model
    #: is not a setting a reader would ever see go wrong: the turns simply overrun what the
    #: new model actually has. `features`, `own_agents` and `strict_config` are the app
    #: server's own and stay, being true of the CLI whichever model it is pointed at.
    of_model: ClassVar[tuple[str, ...]] = ("overrides",)

    overrides: tuple[tuple[str, str], ...] = ()
    features: tuple[tuple[str, bool], ...] = ()
    own_agents: bool | None = None
    strict_config: bool = False
    approvals: str = ""
    unsandboxed: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.approvals not in _APPROVAL_POLICIES:
            raise ValueError(
                "approvals must be one of "
                f"{', '.join(repr(one) for one in _APPROVAL_POLICIES)}, "
                f"not {self.approvals!r}"
            )
        object.__setattr__(self, "overrides", _overrides(self.overrides))
        object.__setattr__(self, "features", _features(self.features))
        if not self.memory and any(name in _MEMORIES for name, _ in self.features):
            msg = "features names Codex's memory, which memory=False keeps out; drop it"
            raise ValueError(msg)
        if self.own_agents is False and _MULTI_AGENT in dict(self.features):
            msg = f"features names {_MULTI_AGENT}, which own_agents=False keeps off; drop it"
            raise ValueError(msg)
