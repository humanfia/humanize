"""The common configuration, capabilities and lifecycle of a coding agent."""

# The agent and its sessions share state within this package.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
import errno
import functools
import os
import sys
import threading
import weakref
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from typing import (
    IO,
    TYPE_CHECKING,
    Any,
    ClassVar,
    Final,
    Protocol,
    Self,
    overload,
)

from hmz.coganchor._internal.model.accounts import AUTO, Provider
from hmz.coganchor._internal.model.budget import Counting, Strictness

from . import stderr
from .callbacks import Callbacks
from .clis import Shelf
from .codenames import codename
from .config import Unfenced, Unserved, checked_effort
from .event import Event, Question, Stopped, Usage
from .hooks import EVERYWHERE, Hooks, Moment, Occasion
from .session import (
    KEPT,
    WINDOW,
    Meter,
    SessionBase,
    _naming,
    fenced_blocks,
)
from .session_process import DRAIN_SECONDS, CommandSessionBase, StreamSessionBase
from .tools import Toolbox
from .watchdog import held

if TYPE_CHECKING:
    from collections.abc import (
        Callable,
        Iterable,
        Iterator,
        Mapping,
        Sequence,
    )
    from pathlib import Path

    from pydantic import BaseModel

    from hmz.coganchor import AnchorConfig
    from hmz.coganchor._internal.model.nous import Nous
    from hmz.coganchor.fence import Fence, Holder
    from hmz.coganchor.homes import Home, Virtual
    from hmz.coganchor.launch import Launch
    from hmz.coganchor.machines import MachineConfig
    from hmz.coganchor.owned import Edits, Housed, Owned, Permit, Runs
    from hmz.coganchor.prices import Listing
    from hmz.coganchor.tailing import Tail

    from .allowance import Ledger
    from .config import AgentConfig
    from .skills import Loaded


__all__ = [
    "DRAIN_SECONDS",
    "KEEPING",
    "KEPT",
    "WINDOW",
    "AgentBase",
    "CommandSessionBase",
    "Journal",
    "Meter",
    "SessionBase",
    "StreamSessionBase",
    "fenced_blocks",
    "identifying",
]


class Journal(Protocol):
    """Where an agent writes down a session it opened, which is the run it is part of.

    Named rather than imported: a run is written out of the agents it drove, so naming the
    run from here would be a circle. This is the whole of what an agent asks of one.
    """

    @property
    def keeps(self) -> Path:
        """Where the run keeps the sessions its agents open, a directory per backend inside."""
        ...

    def opened(
        self,
        agent: AgentBase,
        session: str,
        parent: str = "",
        *,
        holder: Mapping[str, Any] | None = None,
    ) -> None:
        """Writes down a session one of the agents has just opened, and what it came from.

        With what held it as it was opened, as the session's record says it, where that is
        known.
        """
        ...

    def held(self, agent: AgentBase, session: str, holder: Mapping[str, Any]) -> None:
        """Writes down that what holds a session it opened is now `holder`."""
        ...


#: The setting that says Humanize keeps no session of its own: `false`, and every CLI keeps its
#: sessions where it always has, with nothing supervised on their account. For a machine that
#: will not hand a tracee over, and for a suite of stand-ins that must not need one.
KEEPING = "sessions_in_epic"


def _unkept() -> bool:
    """Whether Humanize was told to keep no session of its own (:data:`KEEPING`)."""
    from hmz.coganchor._internal import settings

    return not settings.switch(KEEPING, otherwise=True)


#: What the ways through the local LiteLLM gateway Humanize once started were called, in front
#: of the litellm way each went through: an account made by one is refused (`_unrouted`).
_ROUTED = "litellm-"

#: Where in the machine directory each agent keeps the directory its native turns say where
#: they projected the CLI's home to (`AgentBase._telling`).
_TOLD = "told"


def _unheard(agent: AgentBase, session: SessionBase | None, event: Event) -> None:
    """Hears a stand-in's words for the agent whose turn they come back through, and drops them.

    Args:
      agent: The stand-in.
      session: Its conversation.
      event: What it said, which the agent it stands in for is already telling its own
        watchers.
    """
    del agent, session, event


def _built(
    place: str,
    like: AgentBase,
    cached: AgentBase | None = None,
    *,
    prepare: bool = True,
    name: str | None = None,
) -> AgentBase | None:
    """One agent to stand in at a place, configured as the agent that could not run was.

    A step is written between two places rather than between two agents: what failed is the
    CLI, the account and the model, and everything else about the agent -- how hard it thinks,
    what it may reach for, whether it may search the web, where its turns land -- is what that
    agent *is*, settled where it was made. So it comes across the step rather than being
    written down again beside it.

    What "everything else" comes to is read against the CLI taking over, since that is what
    makes any of it mean anything. A step onto the same CLI -- another model of it, another
    account of it, which is the ordinary step -- brings the whole of what that backend was
    configured with, its own vocabulary included. A step onto another CLI brings the settings
    every backend shares and leaves that vocabulary where it was, none of it being a word the
    one arriving knows.

    Made here rather than by whatever wrote the step down, because it is made at the moment a
    turn has nowhere left to go: a chain of four places that were all started when the run was
    would be three CLIs held open for a failure that never came. Only a route pin belongs
    in the configuration. Each step resolves the turn's effort separately.

    Args:
      place: Where the turn goes, the concrete nous `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`.
      like: The agent that could not run, which is what the one taking over is configured as.
      cached: An existing stand-in for `place` to reconfigure in place, or None to build one.
      prepare: Whether what the harness driver taking over depends on is installed where it
        is not yet (:func:`hmz.coganchor.agents.driver`): False for an agent only asked about.
      name: What it is called, or None for a codename of its own: an agent only asked about
        draws none of the codenames a process gives out once each.

    Returns:
      The agent, or None for a place that no longer names one -- a CLI nobody has installed
      here, a step written down against a backend that has gone, one that cannot be told
      something this agent was told. A turn then fails the way it failed before anybody wrote
      a step down, which is the answer that says what went wrong rather than the one about
      the step.
    """
    from dataclasses import fields, replace

    from hmz.coganchor import backends, nous
    from hmz.coganchor._internal.model.agents import parted

    from . import driver
    from .config import AgentConfig as Common

    said = nous.reads(place)
    backend, _, rest = said.partition("/")
    model, effort = parted(rest)
    backend, _, provider = backend.partition("@")
    profile = backends.named(backend)
    if "/" not in said or profile is None:
        return None
    try:
        kind, config = driver(profile.name, prepare=prepare)
    except KeyError:
        return None
    # Only a node pin belongs to the stand-in. The owner's default may be
    # overridden by a session, and may not even be offered by this model.
    moved: dict[str, Any] = {
        "model": model,
        "effort": effort,
        "provider": provider,
        "nous": "",
    }
    try:
        if profile.name == like.backend and isinstance(like.config, config):
            # The same CLI at another model or another account of it, which is the ordinary
            # step. What that backend was told, it was told in a vocabulary it still speaks:
            # dropping a rule Claude reads as an allowed tool on the way from one Claude to
            # the next would un-configure the agent halfway through a run, silently and in
            # the one direction nobody is watching -- and where such a setting carries a
            # protocol literal, the word an installed ACP peer answers to, it is worse than
            # less configured: every turn after the step is refused at the handshake.
            #
            # So the whole config comes across, off the class it was declared on rather than
            # off a list kept here. A backend that gains a setting tomorrow carries it across
            # its own steps without anybody remembering to come back and say so, which is the
            # only version of this that stays true. Which CLI it is comes across with it --
            # it is the same one, by the name this branch was entered for.
            #
            # Less the settings that were true of the model rather than of the CLI, where the
            # step is one that changes the model. Codex's `model_context_window` is the plain
            # case: it is a measurement of the model that has just failed, and handing it to
            # the next one describes something the new model does not have. Nothing refuses
            # it and no line of any log says it is wrong -- the turns just overrun a window
            # that was somebody else's. So they go back to what the CLI works out for itself,
            # which is what the agent would have been given had this model been asked for
            # first. A step that keeps the model keeps them: they are still true.
            if model != like.config.model:
                moved |= _unscoped(config)
            wanted = replace(like.config, **moved)
        else:
            # Another CLI, and now the reverse holds: an agent is what it was made as, but what
            # one backend was told in its own vocabulary -- a codex override, a rule Claude reads
            # as an allowed tool -- says nothing to the CLI taking the turn over. Only the common
            # settings cross, and what the backend arriving makes of the rest is its own default,
            # which is what it would have been given had it been asked for first.
            #
            # All of which is about how an agent is set up; what it *is* is not narrowed away
            # with the rest. See :func:`identifying`: the name of the CLI being driven is part of
            # which agent this is, and it is read off the place the step names rather than off
            # the agent leaving -- a step between two CLIs somebody added by hand comes through
            # here, and would otherwise hand the arriving one the departing one's name.
            common = {
                one.name: getattr(like.config, one.name) for one in fields(Common)
            }
            wanted = config(**(common | moved), **identifying(config, profile.name))
        if cached is None:
            cached = kind(wanted, name=name)
        elif cached.config != wanted:
            cached.reconfigure(wanted)
    except (ValueError, TypeError):
        return None
    cached.strictness = like.strictness
    cached.nous_rules = like.nous_rules
    return cached


def afar(machine: MachineConfig | None) -> bool:
    """Whether a CLI whose turns land on `machine` runs there, rather than here.

    There: the machine's own CLI, driven natively, and one under a harness put on another
    machine, each keeping its conversations in its home on that machine. Here: every other,
    one whose work is on another machine included -- run here in its mirror of that work,
    keeping its conversations where a CLI working here does.

    Args:
      machine: Where the turns land, or None for this machine.
    """
    from hmz.coganchor.anchor import elsewhere
    from hmz.coganchor.machines import AnchoredConfig

    return isinstance(machine, AnchoredConfig) and (
        machine.anchor.native or elsewhere(machine.anchor)
    )


def _unscoped(config: type[AgentConfig]) -> dict[str, Any]:
    """A config class's model-scoped settings, each back at the value that says nothing.

    Which settings those are is the class's own to say, as
    :attr:`hmz.coganchor.agents.config.AgentConfig.of_model`: a driver that adds a number
    measured off one model declares it beside the field, rather than leaving whoever takes a
    step to keep a list of other people's fields in step with them.

    Back at the default rather than dropped, because a config is a frozen value with no
    absent state: every one of these is a setting whose default is the backend working the
    answer out for itself, which is exactly what the model arriving needs it to do.

    Every field named here has one. A setting that is a measurement of the model is a setting
    the CLI can arrive at by itself, which is what its default already is; a class that named
    a field with no default would be saying that a number belonging to one model has to be
    said about every model, which is a class to correct rather than a case to handle.

    Args:
      config: The class the agent arriving is built from.

    Returns:
      What to set, by field name, which is nothing at all for the classes that declare none.
    """
    from dataclasses import MISSING, fields

    held: dict[str, Any] = {}
    for one in fields(config):
        if one.name in config.of_model:
            make = one.default_factory
            held[one.name] = one.default if make is MISSING else make()
    return held


def identifying(config: type[AgentConfig], backend: str) -> dict[str, Any]:
    """What a config class has to be told before the agent built from it knows what it is.

    Almost none has to be told anything. A backend Humanize drives is one class apiece, so
    the class is the answer: a `ClaudeCodeAgentConfig` could not be a config for anything but
    `claude`, and nothing beside it has to say so. One class is not one backend -- the one
    that drives every CLI somebody adds by hand, the Agent Client Protocol being the whole of
    what is known about such a CLI -- and it carries the name instead.

    Which is why that name survives a narrowing that drops everything else, and the
    distinction is worth writing down rather than re-arguing. A stand-in is configured as the
    agent that could not run was, less what that backend was told in its own vocabulary: an
    override one CLI reads says nothing to another, so it goes. `cli` is not in any CLI's
    vocabulary. Nothing is ever said to a CLI about it; no byte of it goes over the protocol.
    It is the name of the CLI being driven -- which agent this is, not how it is set up --
    and dropping it does not build a differently-configured agent, it builds one that does
    not know what it is. That agent answers `acp` when asked its backend, runs at a place
    called `acp/MODEL` that nobody wrote a step about, and ends its first turn on `no command
    to start it with`.

    Read off the place the agent is arriving at rather than off the one it is leaving. A step
    between two added CLIs would otherwise hand the arriving one the departing one's name,
    which is the same bug with a longer fuse.

    The class is asked outright rather than searched for a field called `cli`. A field name is
    a cheap thing to collide with: a driver that one day has a `cli` of its own meaning
    something else -- a path on this machine, a subcommand -- would have a backend's name
    written over it here and start the wrong thing, saying nothing about it. Asked outright, a
    class that comes to need the same and is not named here fails the way this one already
    failed -- loudly, at the first turn -- which is the better of the two failures to have.

    Not the command, though it is written down beside the name where a CLI is added. There is
    nothing to gain: a command is looked up from the name whenever one is needed, and the
    name is here. There is something to lose twice over -- the command the agent that could
    not run was started by is the failed CLI's own, so a stand-in built with it would start
    the very process the step exists to get away from, and a command frozen here would go on
    being the one that was written down on the day the step was taken.

    Args:
      config: The class the agent arriving is built from.
      backend: The backend it is arriving at, by its own name rather than a spelling of it.

    Returns:
      What to tell that class about which backend it is, which is nothing at all for a class
      that is the answer by itself.
    """
    from .acp import AcpAgentConfig

    return {"cli": backend} if issubclass(config, AcpAgentConfig) else {}


#: The targets that have said they can fence the commands run on them, each with whether it
#: was asked about the network too: see :meth:`AgentBase._reached`.
_FENCING: set[tuple[str, bool]] = set()


def _protected(
    fence: Fence, *, supervised: bool = False, sandbox: str = ""
) -> tuple[Fence, dict[str, str], bool, dict[str, str]]:
    """Refuse a turn whose fence cannot be put up here as drawn.

    Its private stores not located, or what it keeps to reading -- a store, the CLI's own
    program -- held by no backend this machine has.
    """
    from hmz.coganchor.fence import forecast

    try:
        return forecast(fence, supervised=supervised, sandbox=sandbox)
    except OSError as why:
        raise Unfenced(f"cannot put the fence up here: {why}") from why


def open_everywhere(fence: Fence) -> bool:
    """Whether `fence` holds nothing on any machine it is held on, rather than on this one alone.

    A fence drawn from rules is drawn again on the target, as the target's user and around its
    home and directories. A rule that writes the home writes there whatever that user may change,
    which is `/` for a user other than root but only root's own few directories for root
    (:meth:`~hmz.coganchor.fence.Fence.of`). So a fence open here may hold something there, and
    only one the rules that stand leave open wherever they are drawn
    (:func:`~hmz.coganchor.fence.unconfined`) is open on every machine. One drawn path by path is
    held as it is.

    Args:
      fence: The fence an anchored agent is held to.

    Returns:
      True where it is open, and would be open drawn on any machine.
    """
    from hmz.coganchor.fence import unconfined

    # No home: a rule of the home grants something else on every machine, and so never counts.
    return fence.open and (
        not fence.drawn or unconfined(fence.standing, online=fence.online, home="")
    )


def _ready(fence: Fence, paths: Iterable[str] | None = None) -> None:
    """Makes the directories a fence lets be written, where they are not there yet.

    A grant of a path that is not there yet is no grant at all -- Landlock can hold only what
    exists -- so the directories a CLI keeps its state in, and the one its sessions are kept
    in, are made before it is spawned into a fence that would stop it making them itself on
    its first run. Made as the fence reaches them where it is put up, through no link a fenced
    program could have made; one that leads through such a link is left for the fence to
    refuse.

    Args:
      fence: The fence.
      paths: What to make instead of what it writes: the stores of the CLI's program it keeps
        to reading (:func:`hmz.coganchor.statepaths.held`), which bubblewrap holds only once
        they are there.
    """
    for path in fence.write if paths is None else paths:
        if not os.path.lexists(path) and _directory(path):
            with contextlib.suppress(OSError, ValueError):
                held, _ = fence.reach(path, make=True)
                if held is not None:
                    os.close(held)


def _directory(path: str) -> bool:
    """Whether a state path that is not there yet is a directory rather than a file.

    Read off its name, which is all there is to read: `~/.claude`, `~/.local/share/claude` and
    a versioned `~/.cache/tool-1.2` are directories, `~/.claude.json` is a file. A dot alone
    does not make a file -- directories are named with versions and dotted vendors too -- so
    what does is an extension that state files are written with.
    """
    from pathlib import Path

    return Path(Path(path).name.lstrip(".")).suffix.lower() not in _FILE_SUFFIXES


#: The extensions a CLI's state *files* are written with, which is how :func:`_directory` tells
#: a file that is not there yet from a directory that is not there yet.
_FILE_SUFFIXES: Final = frozenset(
    {
        ".json",
        ".jsonc",
        ".json5",
        ".jsonl",
        ".toml",
        ".yaml",
        ".yml",
        ".ini",
        ".cfg",
        ".conf",
        ".env",
        ".lock",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".log",
        ".txt",
        ".md",
        ".key",
        ".pem",
    }
)


def _within(fence: Fence | None, *, write: bool) -> Callable[[str], bool]:
    """Whether a path, every link in it followed, is inside what a fence grants.

    What Humanize asks before it reads or writes for an agent outside its fence -- copying
    into its virtual home, writing that home back -- so that a link the agent put where it
    may write leads Humanize nowhere the agent could not go itself.

    Args:
      fence: The agent's whole fence (:meth:`AgentBase.fenced`), or None for none.
      write: Whether the path is to be written, rather than read.

    Returns:
      The test: true for every path where there is no fence.
    """
    if fence is None:
        return lambda _path: True
    from dataclasses import replace

    def reached(roots: tuple[str, ...]) -> list[str]:
        held = list(roots)
        for root in roots:
            # And as the fence reaches it: a root kept elsewhere through a link holds where
            # it leads, unless that is a link the agent could have made, which leads nowhere.
            with contextlib.suppress(ValueError, OSError):
                fd, at = fence.reach(root)
                if fd is not None:
                    os.close(fd)
                held.append(at)
        return held

    # With its scratch, which the wall lets be written beside the paths it names; and what it
    # carves out, as given and as it resolves, which can only keep out more.
    writes = (*fence.write, fence.tmp) if fence.tmp else fence.write
    seen = replace(
        fence,
        read=tuple(reached(fence.read)),
        write=tuple(reached(writes)),
        keep=(*fence.keep, *(os.path.realpath(one) for one in fence.keep)),
        deny=(*fence.deny, *(os.path.realpath(one) for one in fence.deny)),
    )
    return lambda path: seen.allows(os.path.realpath(path), write=write)


def _swept(scratch: str) -> None:
    """Takes away a fenced agent's scratch directory, and everything its turns left there."""
    import shutil

    shutil.rmtree(scratch, ignore_errors=True)


def _at_once(asked: int, of: int) -> int:
    """How many of a batch run at once: what it asked for, or all of them where it said none.

    Args:
      asked: What the caller said, or 0 for as many as there are -- a flow that asks for a
        thousand answers has asked for a thousand turns, and pacing them behind a number
        nobody chose would be this library deciding how wide a fan-out may be.
      of: How many there are.

    Returns:
      A count of at least one, since a pool of no threads runs nothing.
    """
    return max(min(asked, of) if asked > 0 else of, 1)


class AgentBase(ABC):
    """A coding agent behind a uniform interface: structure only, and no history.

    An agent says which model to run at which effort, and is one agent apart from that: a flow
    that reviews its own work runs two of them at one configuration, and they are not the same
    agent. The conversation lives in the :class:`SessionBase` it opens, so a flow decides for
    itself whether turns share context -- a fresh session per turn is a Ralph loop, one session
    across turns is a stateful one.
    """

    #: The moments of a turn a hook may be hung on here. Every backend reaches the ones that
    #: are read off the turn itself; one that also lets a turn be answered mid-flight names
    #: more, and a flow that needs one of those says so where it declares the agents it drives.
    moments: ClassVar[frozenset[Moment]] = EVERYWHERE

    #: Whether this backend has a goal feature of its own -- one where the agent decides for
    #: itself that an objective has been met, and a turn that would have ended starts another
    #: instead, which is what `pursue` reaches for. Four of them have; a flow that runs its
    #: agent under a goal says so where it declares them, and is then refused an agent that
    #: has not rather than raising on the first turn.
    pursues: ClassVar[bool] = False

    #: Provider service tiers this backend can express exactly. A backend opts into ``fast``
    #: only when it has a native request setting for it, so unsupported requests fail before
    #: the first provider turn.
    service_tiers: ClassVar[tuple[str, ...]] = ("default",)

    #: Which kinds of token this backend reports, out of :data:`hmz.coganchor.agents.KINDS`.
    #: Declared here rather than worked out from what a turn happened to say: a kind nothing
    #: was spent on this turn is missing from that turn's `Usage` exactly as a kind the CLI
    #: never counts is, and a reader cannot tell the two apart afterwards. What a driver reads
    #: out of its backend's own counters is what it says here, which is why each of them says
    #: it off the same table it parses with.
    #:
    #: Empty for a CLI that reports nothing at all -- an ACP peer says whatever its own
    #: protocol says, which is nothing agreed. A run that mixes one of those with a CLI that
    #: counts everything MUST say that the figures it draws are a floor rather than pass them
    #: off for the whole of what was spent: a column quietly short of one agent's tokens is
    #: worse than a column marked as short of them.
    counts: ClassVar[frozenset[str]] = frozenset()

    #: Whether this agent spends anything a run's allowance is reckoned in. False for the
    #: person at the prompt, who runs no model: they cost no tokens, no money and no clock of
    #: anybody's, so an allowance neither counts them nor stops them.
    #:
    #: Which is not a nicety. A run that stopped its person would be a run with nobody left to
    #: tell that it had stopped -- a flow that is a conversation would raise on the line where
    #: it tried to say so, and one that asks a question before giving up would never ask it.
    #: The one agent that cannot be the reason the money ran out is the one agent worth keeping.
    spends: ClassVar[bool] = True

    #: Whether the flow's callbacks reach this backend's CLI over the pipe it is driven
    #: through rather than over the bridge (:meth:`Toolbox.command`). One that does is asked
    #: for each call where it is already talking to this process, wherever it runs, so
    #: nothing is started or carried for them, here or on the machine the CLI runs on.
    pipes_tools: ClassVar[bool] = False

    #: Whether this backend keeps its CLI's own memory out of a turn
    #: (:attr:`~hmz.coganchor.agents.config.AgentConfig.memory`) wherever that CLI runs, or
    #: only where this machine starts it. True for one told in a flag or a variable, which go
    #: with the command wherever it is started; False for one told in a file -- a copy in the
    #: virtual home this machine builds, an overlay shipped with its driver -- which a CLI
    #: started on another machine never reads, for one whose store this machine's supervisor
    #: keeps out of reach, and for one whose overriding settings are read off this machine's
    #: files. A flow's session that keeps memory out has the CLI of such a backend here, and
    #: is refused it anywhere else.
    forgets_afar: ClassVar[bool] = True

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent that has opened nothing yet.

        Args:
          config: The model and effort every session of this agent runs at.
          name: What to call this agent, defaulting to one nothing else answers to -- a
            designation out of Amphoreus, from :mod:`hmz.coganchor.agents.codenames`, which may be
            a Chrysos Heir's or may be `Golem99`. Two agents sharing a name are one agent to a
            trace, which is how the roles of a flow survive being restarted; two
            left unnamed are two, which is how one configuration driven twice -- an actor and the
            reviewer reading its work -- stays two.
        """
        # Written before it is checked, and not because the order is convenient: what a CLI
        # can be told is read off which CLI it is, and for the one driver that is more than
        # one backend -- an added CLI, named by a setting rather than by its class -- which
        # CLI it is *is* this config. Checked first, the agent would be asked what it can be
        # told before it knew what it was. An agent whose config is refused here is one
        # nothing ever gets a reference to, so a half-built one is no state anybody can reach.
        self._config = config
        self._by_owner: Owned | None = None
        self._serves(config)
        #: What this agent's turns are to think at, where a flow has said something other
        #: than what it was configured with, and None where it has not.
        self._effort: str | None = None
        #: What every session of this agent has cost and how fast, kept here as well as on
        #: each of them: a Ralph loop drops a session a turn, and what the agent has spent
        #: must outlive the conversations it spent it in.
        self._meter = Meter()
        self._id = name or codename()
        #: What this agent has opened, is watched by, and still holds. Every one of them is
        #: written from whichever thread a turn is running on and read from whichever thread
        #: is asking, and a flow may have ten thousand of both, so each is touched under this
        #: one lock. Re-entrant because dropping the last reference to a session runs the
        #: bookkeeping that forgets it, and that can happen under any line that lets go of one
        #: -- including a line already holding this.
        self._holding = threading.RLock()
        #: Every session this agent has opened and somebody still holds, oldest first, each
        #: under a number of its own. A mapping rather than a list: an agent that has opened
        #: ten thousand drops them one at a time and in no particular order, and a list would
        #: search itself for each of them.
        self._sessions: dict[int, weakref.ref[SessionBase]] = {}
        self._holds = 0  # what the next session is filed under
        self._opened: list[str] = []
        self._watchers: list[
            Callable[[AgentBase, SessionBase | None, Event], None]
        ] = []
        #: What is hung on this agent's moments, which a flow adds to and takes from while
        #: the agent is running: the hooks are the flow's own callables rather than a table
        #: the backend read out of a settings file before anything started.
        self._hooks = Hooks(type(self).moments, self._id)
        self._stopped = False
        #: Asked as each turn starts for anything said to this agent while no turn was open,
        #: which goes into that turn. Left unset by a flow driven from the command line,
        #: where there is nobody to say anything mid-run.
        self.waiting: Callable[[], list[str]] | None = None
        #: Asked when a turn of this agent stops to ask its user something, and answers with
        #: what was said or None when nobody is there to say it. Left unset by a flow driven
        #: from the command line, where there is nobody at all.
        self.ask: Callable[[Question], str | None] | None = None
        #: Told what each process of a conversation writes to its stderr, by a driver whose
        #: owner is to hear of it. Read by whatever starts one, as it does.
        self.errors_to: stderr.Listener | None = None
        #: Asked by a flow between turns for the next thing to say to this agent, and answers
        #: with it or None once there will be nothing more. Left unset by a flow driven from
        #: the command line, where nobody is at a prompt. It MUST answer within a while of the
        #: agent being stopped: nothing releases a flow waiting inside it but itself.
        self.prompting: Callable[[], str | None] | None = None
        #: The run this agent is part of, set by whatever is driving the flow and told of
        #: every session this agent opens. Left unset by an agent driven by hand, which is
        #: not a run of anything.
        self.epic: Journal | None = None
        #: What its turns are run with on top of its account, None for a variable they are run
        #: without. Read as each of its processes starts.
        self.env_vars: Mapping[str, str | None] = {}
        #: Where this agent keeps its sessions where somebody has said, which is where the
        #: conversation it was forked into life from is kept -- None for where its CLI keeps
        #: them -- and whether anybody has: nobody having said is wherever its run keeps them.
        self._keeps: Path | None = None
        self._said = False
        #: Whether a process has kept one of its sessions there, which settles it.
        self._settled = False
        #: What the whole run this agent is part of may spend, and what it has spent so far,
        #: set by whatever is driving the flow. Every agent of one run holds the same ledger:
        #: an allowance is the run's money and not any one agent's, so two agents under one
        #: allowance spend one allowance. Left unset by an agent driven by hand, which is not
        #: a run of anything and so is nobody's budget.
        self.allowance: Ledger | None = None
        #: The nous book this agent's turns are walked through, as the run it is part of read
        #: it once as it began (`hmz.coganchor.nous.book`): a nous written while the run goes
        #: is the next run's. Set by whatever is driving the flow; left unset by an agent
        #: driven by hand, and by a chat's, each of whose turns reads the book as it then is.
        self.nous_rules: Mapping[str, Nous] | None = None
        #: The price list this agent's turns are priced by -- the cheapest member of a
        #: balance, the long-context lines its requests are marked past, what they came to --
        #: as the run it is part of read it when it started, set by whatever drives the flow,
        #: so that a refresh landing while the run goes changes nothing in it. Left unset by
        #: an agent driven by hand, which reads the list as it is kept each time.
        self.prices: Listing | None = None
        #: How strictly the run it is part of holds its finite cost limits, as it read it as
        #: it began, set by whatever drives the flow: what a driver whose turns can be
        #: accounted configures them for (:attr:`counting`). Off for an agent driven by hand.
        self.strictness = Strictness.OFF
        #: The skills the flow driving this agent brings, lodged where every session it
        #: opens reads them. Set by whatever started the flow, since a skill is the flow's
        #: rather than the agent's: the same agent under another flow carries that flow's
        #: instead.
        self._loads: tuple[Loaded, ...] = ()
        # The machine this agent's turns land on, once the first of them has brought it up.
        self._anchor: AnchorConfig | None = None
        # What copies its sessions here from that machine, for a CLI that keeps them there,
        # and whether that has been settled.
        self._tail: Tail | None = None
        self._tailed = False
        # Where its native turns say they moved the CLI's home to, once one is to.
        self._told: Path | None = None
        # Where the virtual homes its processes are started in are built, once one is.
        self._homes: Path | None = None
        #: Which account its turns run as: the one it was configured with, or the one this
        #: machine is signed into. Looked up once, when the first turn needs it, and held
        #: from then on -- an account taken away while a flow is running is not a reason for
        #: the next turn of that flow to sign in as somebody else. None until it is asked for.
        self._at: Provider | None = None
        self._starting = threading.Lock()
        #: One agent per concrete route, independent of the effort carried to it.
        self._stand_ins: dict[str, AgentBase] = {}
        #: The agent this one takes turns for, for a stand-in, or None for one a flow made.
        #: Weakly, as it is that agent that holds this one.
        self._stands_for: weakref.ref[AgentBase] | None = None
        #: The flow's own callbacks this agent's conversations are offering. The agent's
        #: rather than a session's because a CLI is told about its tools where it is started,
        #: and some of these are started once per agent.
        self._toolbox = Toolbox()
        #: The flow's own command lines this agent's conversations are shelving, which the
        #: cog of a turn puts on its PATH.
        self._shelf = Shelf()
        #: What answers the callbacks of this agent's turns -- its tools, command lines, hook
        #: table and preload -- through a callbacks handle of the controller's, opened the
        #: first time a turn needs one and closed with the agent.
        self._callbacks = Callbacks(self)
        weakref.finalize(self, self._callbacks.close)
        #: The scratch directory a fenced agent's processes are given as their `TMPDIR`, made
        #: the first time a fenced turn is spawned and taken away with the agent. One per
        #: agent rather than per process, so that what a turn leaves there -- a build's
        #: cache, a file it means to read back -- is there for the next turn of the session.
        self._scratch: str | None = None
        #: What takes that directory and the one its virtual homes are built in away: called
        #: as the agent is stopped, and by the collector for one merely let go of.
        self._sweeping: list[weakref.finalize[..., Any]] = []

    @property
    def owned(self) -> Owned | None:
        """The session of the owner's that this agent drives, or None where it starts its CLI.

        Set by whatever drives the flow before the agent opens anything, of a driver whose class
        says `starts = "owner"`. The owner then knows where the CLI runs and what holds it: the
        agent has no fence, machine or holder of its own, and asks :attr:`runs` and :attr:`permit`.
        """
        return self._by_owner

    @owned.setter
    def owned(self, owned: Owned | None) -> None:
        self._by_owner = owned
        if owned is not None:
            self._toolbox.relay = owned.runs.tools
            self._hooks.relay = owned.runs.hook

    @property
    def runs(self) -> Runs | None:
        """Where and how the owner runs this agent's CLI, or None where the agent does."""
        return None if self._by_owner is None else self._by_owner.runs

    @property
    def permit(self) -> Permit | None:
        """What this agent's session is held to, or None where the agent holds itself to a fence."""
        return None if self._by_owner is None else self._by_owner.permit

    @property
    def works_afar(self) -> bool:
        """Whether its work is on another machine than this, wherever its CLI runs."""
        return (
            self.anchor is not None if self._by_owner is None else self._by_owner.afar
        )

    @property
    def id(self) -> str:
        """What this agent is called, and what a trace groups its sessions under."""
        return self._id

    @property
    def toolbox(self) -> Toolbox:
        """The flow's own callbacks this agent's conversations are offering, as one list.

        Nothing is started until one of them offers something: an agent whose flow hands it
        no callbacks has no socket, no thread and no bridge, and its turns are the turns they
        always were.
        """
        return self._toolbox

    @property
    def shelf(self) -> Shelf:
        """The flow's own command lines this agent's conversations are shelving, as one list.

        Nothing is made until one of them shelves something: an agent whose flow hands it no
        command lines has no directory, no socket and nothing added to its PATH.
        """
        return self._shelf

    def runs_on(self, machine: MachineConfig | None) -> None:
        """Puts this agent's turns on the machine the flow said they land on.

        For a place a flow declared as one of its own to isolate: the flow says the image and
        nobody is asked, so the machine is settled here rather than chosen anywhere. Said
        before the agent has opened anything, because a session resumes under the settings it
        opened with -- which is the reason the config is frozen in the first place.

        Args:
          machine: Where its turns are to land, or None to leave them here.

        Raises:
          RuntimeError: If this agent has already opened a session, which is a conversation
            that would resume somewhere other than it started.
          Unserved: If its memory cannot be kept out there (:meth:`_placed`).
        """
        from dataclasses import replace

        if self._opened:
            raise RuntimeError(f"{self._id} has already opened a session")
        was, self._config = self._config, replace(self._config, machine=machine)
        # Put back on anything, not only a refusal: a check that failed some other way has
        # accepted nothing either, and the config is still the one it was.
        try:
            self._placed(self._config)
            self._unrouted(self._config)
            self._fences(self._config)
        except BaseException:
            self._config = was
            raise

    def reconfigure(self, config: AgentConfig) -> None:
        """Sets this agent up as something else, from its next turn on.

        The config is frozen because a session resumes under the settings it opened with, and
        an agent that quietly changed model halfway through a conversation would be one
        conversation split across two. This is the one thing that is not that: it is asked for
        by hand, by whoever is watching the run, about an agent that is thinking too little or
        is allowed too much -- and what it says is that everything from here on is to be the
        other thing. The turn under way keeps what it started with, a model not thinking
        harder halfway through an answer.

        What an agent is cannot be changed this way: a backend is the class this is, and one
        of those becoming another is another object, which is a thing only building the flow
        again does.

        Args:
          config: What every turn of it is to run at from now on.

        Raises:
          Unserved: If the backend cannot express the service tier asked for. The same
            refusal as at construction, and for the same reason: a tier that cannot be sent
            must be said no to rather than silently served at another one. And for a change of
            :attr:`~hmz.coganchor.agents.config.AgentConfig.memory`, which is the agent's.
        """
        if (
            config.memory != self._config.memory
            or config.memory_dir != self._config.memory_dir
        ):
            # Read once, as a process of the CLI starts, and a process may be held open
            # across turns: what it was started with would go on holding.
            raise Unserved(
                f"{type(self).__name__}: whether its CLI's own memory is kept out is fixed "
                "for the agent, and is not changed between turns; make another agent for it"
            )
        # Put in place before it is checked, and put back where it is refused: what a CLI
        # enforces natively is read off the config the driver would build its command from,
        # which is this one and not the one it is replacing.
        was, self._config = self._config, config
        try:
            self._serves(config)
        except BaseException:
            self._config = was
            raise

    def _serves(self, config: AgentConfig) -> None:
        """Refuses a config this backend has no way of expressing.

        Three of them: an effort its ladder has no rung for, a service tier it cannot send,
        and web search it cannot switch off. Each is refused wherever the config arrives --
        where the agent is made, and where one already running is set up as something else --
        since a setting a backend quietly ignored would be a setting that lies about what the
        agent is doing.

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: If the effort is not a rung this backend's ladder has, if the tier is not
            one of :attr:`service_tiers`, if its memory is to be kept out where only this
            machine could keep it out (:attr:`forgets_afar`) and its turns land elsewhere,
            or if web search was switched off for a backend with
            no way of being told. Switched off rather than left unsaid: an agent nobody was
            asked about goes on reaching the web exactly as its CLI lets it, which is the thing
            this refusal exists to be honest about rather than the thing it forbids. Reading
            the silence as a no would refuse every backend that cannot be told the moment a
            config stopped answering for one.
        """
        self._thinks(config.effort)
        if config.service_tier not in self.service_tiers:
            raise Unserved(
                f"{type(self).__name__} does not support service tier "
                f"{config.service_tier!r}; expected {', '.join(self.service_tiers)}"
            )
        if config.web_search is False and not self._tellable():
            raise Unserved(
                f"{type(self).__name__} has no way of being told not to search the web; "
                "web_search must be on for it"
            )
        self._placed(config)
        self._unrouted(config)
        self._fences(config)

    def _placed(self, config: AgentConfig) -> None:
        """Refuses a machine where this backend cannot keep its CLI's memory out of a turn.

        Asked wherever the machine is said: as the agent is made, and as it is put on one
        (:meth:`runs_on`).

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: If its memory is to be kept out where only this machine could keep it
            out (:attr:`forgets_afar`), and its turns land elsewhere.
        """
        if not config.memory and not self.forgets_afar and afar(config.machine):
            raise Unserved(
                f"{type(self).__name__} keeps its CLI's own memory out of a turn only where "
                "this machine starts that CLI, and this agent's turns land on another "
                "machine's; give it no machine, or one whose harness runs here"
            )
        if config.memory and config.memory_dir is not None and afar(config.machine):
            raise Unserved(
                f"{type(self).__name__} scopes its CLI's own memory to this machine's run "
                "directory only where this machine starts that CLI, and this agent's turns "
                "land on another machine's; give it no machine, or one whose harness runs here"
            )

    def _unrouted(self, config: AgentConfig) -> None:
        """Refuses an account made by a way through the local LiteLLM gateway Humanize had.

        Such a way, named `litellm-` and then the litellm way it went through, put a gateway
        between the CLI and the account, and there is none any more: the account is litellm's
        credentials, which this CLI has no way of reading. Refused rather than handed to the
        CLI, which would run on whatever else it found and say nothing of why.

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: If the account was made by such a way.
        """
        if not config.provider:
            return
        from hmz.coganchor import providers

        held = providers.find(self.backend, config.provider)
        if held is not None and held.way.startswith(_ROUTED):
            raise Unserved(
                f"{type(self).__name__}: the {config.provider} account was made by "
                f"{held.way}, through a local LiteLLM gateway Humanize no longer starts; "
                "make it again by one of this CLI's own ways, such as a gateway to an "
                "endpoint that speaks its API"
            )

    def _fences(self, config: AgentConfig) -> None:
        """Refuses a fence that neither the CLI nor this machine can hold the agent to.

        Asked where the config arrives rather than where a turn is spawned, so that a flow is
        refused when it opens the session and not an hour into it. What is asked is first
        whether the CLI takes the grant anywhere (:meth:`refuses`), then whether what is left
        once the CLI has enforced its own part (:meth:`natively`) can be put around it from
        outside here (:meth:`unenforceable`): on Linux by Landlock, at an ABI that can cut the
        network where the network is to be cut, beside a seccomp filter for every protocol
        Landlock cannot, or by bubblewrap, as `sandbox.backend` chooses; on a Mac by Seatbelt --
        and last whether what the fence carves out of its grants, and Humanize's own stores, can
        be held around the paths it was drawn at.

        An agent whose turns land on another machine is fenced by its anchor, on both
        machines and whatever its CLI enforces natively (:meth:`_abroad`), and is refused here
        what that cannot hold.

        Args:
          config: What the agent is to run at.

        Raises:
          Unfenced: If the CLI refuses the grant, the fence is not held natively in full and
            this machine has neither Landlock nor Seatbelt to hold the rest with, or Landlock
            cannot hold what it carves out of a grant, or the agent's work lands on another
            machine and the fence cannot be held there.
        """
        if config.fence is None:
            return
        if why := self.refuses(config.fence):
            raise Unfenced(why)
        if config.machine is not None:
            self._abroad(config)
            return
        if why := self.unenforceable(config.fence):
            raise Unfenced(why)
        rest = self.natively(config.fence)
        if rest.open:
            return
        if not (rest.keep or rest.deny) or sys.platform == "darwin":
            _protected(rest, sandbox=config.fence_backend)
        else:
            # Landlock holds a carve-out only by granting what is around it, which needs
            # every directory above it listed; bubblewrap only by mounting over it, which
            # needs it there. Asked now rather than where a turn is spawned.
            from hmz.coganchor.fence import unheld

            if (why := unheld(rest)) is not None:
                raise Unfenced(
                    f"{type(self).__name__} cannot be held to its permission on this "
                    f"machine: what it carves out cannot be held ({why})"
                )

    def refuses(self, fence: Fence) -> str:
        """Why this CLI refuses to be held to a fence wherever it runs, if it refuses.

        The hook a driver overrides where its CLI has no way of keeping to some grant at all
        -- one whose web tools run on its vendor's servers, through the very hosts its model is
        at, cannot be kept off the web by a fence that cuts the network -- whatever machine it
        would run on and whatever paths the fence was drawn around. Asked of the fence as the
        rules drew it, before anything a machine says. The default refuses nothing.

        Args:
          fence: The fence this agent would be held to.

        Returns:
          The refusal, in words; "" where it takes the grant.
        """
        del fence
        return ""

    def unenforceable(self, fence: Fence) -> str:
        """Why nothing on this machine could hold this agent to a fence, if nothing could.

        What :meth:`natively` leaves of the fence is held from outside, which needs a backend
        that starts here: Landlock, at an ABI that cuts the network where it is to be cut, or
        bubblewrap, as `sandbox.backend` chooses; Seatbelt on a Mac. Only whether one starts
        here is asked, never a path: whether it can hold what the fence carves out, and
        Humanize's own stores, is asked as the session opens (:meth:`_fences`). The fence is
        drawn around one workdir, and one drawn around another may be held otherwise -- open
        there, or carving out what a CLI cannot hold itself.

        Args:
          fence: The fence this agent would be held to.

        Returns:
          The refusal, in words, ending with what that backend lacks here; "" where the CLI
          holds all of it, or a backend here holds the rest.
        """
        from hmz.coganchor.fence import enforceable, needs

        rest = self.natively(fence)
        net = not rest.online
        if rest.open or enforceable(net=net):
            return ""
        return (
            f"{type(self).__name__} cannot be held to its permission on this machine: "
            "it does not enforce it natively, and fencing it from outside needs "
            f"{needs(net=net)}"
        )

    def _abroad(self, config: AgentConfig) -> None:
        """Refuses a fence an anchored agent cannot be held to, as its config arrives.

        An anchored turn is two halves on two machines and the fence is held on both, by the
        anchor rather than around it (:attr:`~hmz.coganchor.anchor.AnchorConfig.fence`).
        Supervised, the agent process here is walled in by this machine's Landlock and the
        commands it has run on the target by the target's; driven natively, the CLI is walled
        in on the target alone. Whether the target can is asked of the target, as the first
        turn reaches it (:meth:`_reached`); what can be answered before a machine is up is
        answered here.

        The whole fence, rather than what :meth:`natively` leaves of it: what a CLI enforces
        natively it enforces around the commands it starts on this machine, and a supervised
        CLI's commands are started on another one. Nor is it judged open here: one open here
        may hold something on the target, which draws it again as its own user
        (:func:`open_everywhere`).

        Args:
          config: What the agent is to run at, whose `machine` is set.

        Raises:
          Unfenced: If the fence was drawn path by path and so cannot be drawn again on the
            target, the harness runs on another machine, the agent's own connections are
            sent to the target past a cut network, or this machine cannot wall in an agent
            supervised here.
        """
        from hmz.coganchor.anchor import elsewhere

        fence = config.fence
        if fence is None or open_everywhere(fence):
            return
        name = type(self).__name__
        anchor: AnchorConfig | None = getattr(config.machine, "anchor", None)
        if not fence.drawn:
            raise Unfenced(
                f"{name}: a fence drawn path by path cannot be held on another machine"
            )
        if anchor is not None and elsewhere(anchor):
            raise Unfenced(
                f"{name}: a fence cannot hold a harness that runs on another machine"
            )
        if anchor is not None and anchor.native:
            return
        if anchor is not None and anchor.net == "remote" and not fence.online:
            raise Unfenced(
                f"{name}: an agent whose own connections are sent to the target cannot "
                "have its network cut here"
            )
        if why := self.unsupervised(fence):
            raise Unfenced(why)

    def unsupervised(self, fence: Fence) -> str:
        """Why this machine could not supervise this agent for work on another machine, if not.

        A turn whose work lands elsewhere with its harness here is supervised here, the agent
        walled in by Landlock -- and not whatever fences a turn here: a supervised agent is
        traced on Linux alone, and walled in by the supervisor that traces it -- and its
        commands by the other machine's fence (:meth:`_abroad`). What is asked is only the
        part of that this machine answers, which reads no path.

        Args:
          fence: The fence this agent would be held to.

        Returns:
          The refusal, in words: on Linux, ending with what Landlock lacks here, whatever
          backend fences a turn here; elsewhere, that this machine has no Landlock. "" where
          this machine can wall it in, or the fence is open.
        """
        from hmz.coganchor.fence import LANDLOCK, landlocked, needs

        net = not fence.online
        if fence.open or landlocked(net=net):
            return ""
        refused = (
            f"{type(self).__name__} cannot be held to its permission: it is supervised on "
            "this machine"
        )
        if not sys.platform.startswith("linux"):
            return f"{refused}, which has no Landlock" + (
                " ABI 4 and seccomp to cut the network" if net else " ABI 3 and seccomp"
            )
        return (
            f"{refused}, where Landlock alone walls it in, and that needs "
            f"{needs(net=net, sandbox=LANDLOCK)}"
        )

    def _reached(
        self, anchor: AnchorConfig, fence: Fence, *, writes: bool = False
    ) -> tuple[dict[str, str], bool]:
        """Check the target can fence commands and optionally ask what it withholds.

        The target reports its own capabilities at the handshake. It needs Landlock or
        bubblewrap on Linux, or Seatbelt on a Mac. A target running a version from
        before fences reports no capability and is refused. Remember a positive answer
        for the life of this process and ask again after a refusal in case the machine changed.

        Args:
          anchor: What reaches it.
          fence: What the agent is held to.
          writes: Also ask which writes the target would withdraw, whether the
            commands it fences could open no pseudo-terminal there, and whether it
            can put the fence up at all.

        Returns:
          Those writes, with the store behind each, and that answer: nothing where `writes`
          is not asked.

        Raises:
          Unfenced: If it cannot.
          OSError: If it cannot be reached at all, or answers the check with a failure.
        """
        from hmz.coganchor import check
        from hmz.coganchor.fence import bubblewrap_needs
        from hmz.coganchor.paths import hello_fences

        net = not fence.online
        key = (anchor.target, net)
        if writes:
            # The capability is per machine. Only the target knows where
            # this session's real workdir lies relative to its own stores.
            from hmz.coganchor.opened import checked

            answer = checked(anchor, {"rules": fence.drawn, "online": fence.online})
        elif key in _FENCING:
            return {}, False
        else:
            answer = check(anchor)
        if not hello_fences(answer, net=net):
            raise Unfenced(
                f"{self._id}: {anchor.target} cannot fence the commands the agent runs "
                "there: it needs Seatbelt on a Mac, or Landlock with seccomp (Linux 6.2 or "
                "later, neither refused by a container's seccomp profile)"
                + (
                    ", at ABI 4 (Linux 6.7) with seccomp, to cut the network"
                    if net
                    else ""
                )
                + f", or {bubblewrap_needs(net=net)}. "
                + (
                    "This permission writes your home, which here is everything your user may "
                    "change; that machine draws it as its own user, for whom it may grant less. "
                    if fence.open
                    else ""
                )
                + "You can grant the agent everything with Full access and the network, or "
                "run it where it can be fenced"
            )
        if writes and (why := answer.get("unheld")):
            raise Unfenced(f"{self._id}: {anchor.target} cannot fence the agent: {why}")
        _FENCING.add(key)
        return answer.get("readonly", {}), answer.get("terminals") is False

    def natively(self, fence: Fence) -> Fence:
        """What is left of a fence once this agent's CLI has enforced its own part of it.

        The hook a driver overrides where its CLI has a sandbox of its own that can hold part
        of :attr:`AgentConfig.fence <hmz.coganchor.agents.config.AgentConfig.fence>`. The
        driver enforces that part where it builds its command line and settings -- reading
        :meth:`fenced`, which is the fence with everything the agent itself needs added, or
        ``self.config.fence`` where those additions do not matter to it -- and returns here
        what it did not enforce. :meth:`spawned` has the plain cog it runs the CLI under
        hold that rest, and nothing at all where the rest is
        :attr:`~hmz.coganchor.fence.Fence.open`. The default enforces nothing and returns
        `fence` as given, so every CLI is fenced from outside until its driver says otherwise.

        A driver claims a part only where every one of these holds, and returns `fence`
        unchanged where any does not:

        - *Everything the CLI runs is held, not only the CLI.* A sandbox that confines the
          CLI's own file tools but not the shell commands its agent runs -- or its commands
          but not its own process, or not the subagents and MCP servers it starts -- enforces
          nothing, since what is left out reaches what the rest was kept from. The CLI's
          process and every process it starts must be inside it.
        - *It is at least as narrow as the fence, for the part claimed.* A sandbox that lets
          the agent write its home when the fence says read, read what the fence does not
          grant, or reach a host that `hosts` does not name, has not enforced this fence; it
          has enforced another. What the fence lets be written -- the CLI's own state, the
          scratch in `tmp`, the devices -- is what may be written, and all that may. What it
          carves out of its grants (`keep`, `deny`) is part of its paths: a sandbox that
          cannot keep a path inside a grant read-only, or out of reach, holds no part of them.
        - *It starts here, and this was checked.* A sandbox is a claim about this machine as
          much as about the CLI: one built on bubblewrap cannot start in a container that
          gives it no user namespace, and Seatbelt exists only on a Mac. Probe the host --
          cheaply, once, cached -- and claim nothing where the probe fails: a CLI whose every
          command is refused by a sandbox that could not start is not a fenced CLI but a
          broken one, and the fence from outside is still there to do the job.
        - *Its answer does not depend on grants being added.* It is asked of the bare fence
          where the agent is built, to decide whether it can be served here at all, and of the
          widened one from :meth:`fenced` where a turn is spawned; the two must agree about
          what the CLI enforces.

        The first two are waived for a CLI the person at this machine named in
        `sandbox.native` (:func:`~hmz.coganchor.fence.natives`), whose own sandbox holds the
        commands the CLI runs and no more: that is a trade they asked for, and the driver
        says so once for the agent. The last two never are.

        What is returned must be `fence` or wider, never narrower, and is best said with
        :meth:`Fence.without <hmz.coganchor.fence.Fence.without>`:
        ``fence.without(network=True)`` for a CLI that cuts its own network to exactly the
        hosts named, ``fence.without(filesystem=True)`` for one that holds its paths, and both
        for one that holds everything. It may also be widened with
        :meth:`Fence.granting <hmz.coganchor.fence.Fence.granting>` for what only the driver
        knows the CLI needs from outside -- a settings file it wrote to the system's temporary
        directory, which the fence would otherwise not let the CLI read.

        Called while the agent is being built and wherever its config changes, with the new
        config already in place as :attr:`config`: it may read that and the class, and
        nothing else :meth:`__init__` has not set up by then.

        Args:
          fence: The fence this agent is held to.

        Returns:
          What is left to hold from outside: `fence` itself where the CLI enforces none of it.
        """
        return fence

    def _unclaimed(self) -> tuple[str, tuple[str, ...]] | None:
        """A CLI no harness driver claims: its command, and its state (:meth:`_drawn`).

        Nothing else knows either of a CLI no harness driver drives.

        Returns:
          The program its command runs and the state it was declared to keep, or None, as
          here, for a CLI a harness driver drives.
        """
        return None

    def _withheld(self) -> tuple[dict[str, str], bool, dict[str, str]]:
        """What Landlock withholds of this agent's fence where it is put up.

        Asked once, of the whole fence the agent is held to here, its CLI's own state and
        program among it, as drawn before Humanize's stores are carved out of it
        (:meth:`_drawn`).

        Returns:
          The writes lost to it, asked for or not, with the store behind each; whether it
          withholds the pseudo-terminals of the agent's commands there, never said of a fence
          that an enclosing Landlock fence leaves without them; and the CLI's own writes it
          takes apart to keep its program to reading, with the first path kept beneath each,
          which then take no new entries.

        Raises:
          Unfenced: Where the machine the work is on says it cannot put the fence up.
        """
        fence = self._config.fence
        if fence is None or fence.open:
            return {}, False, {}
        anchor = self.anchor
        if anchor is None:
            # Only Landlock withholds pseudo-terminals, and only Linux has it: elsewhere, a
            # fence that requests no writes has nothing withheld to ask about.
            if not (fence.requested or sys.platform.startswith("linux")):
                return {}, False, {}
            whole, _ = self._drawn() or (fence, False)
            _, withdrawn, unseated, apart = _protected(
                self.natively(whole), sandbox=self._config.fence_backend
            )
            return withdrawn, unseated, apart
        # Asked of the target whatever this machine is: a Linux one's Landlock may withhold
        # pseudo-terminals there. An agent supervised here is supervised on Linux alone.
        withdrawn, unseated = self._reached(anchor, fence, writes=True)
        apart: dict[str, str] = {}
        if not anchor.native:
            whole, _ = self._drawn() or (fence, False)
            _, here, unseated_here, apart = _protected(whole, supervised=True)
            # A path withdrawn on both machines, for each one's store: both said.
            for root, store in here.items():
                there = withdrawn.get(root)
                withdrawn[root] = (
                    store if there in (None, store) else f"{there}, {store}"
                )
            unseated = unseated or unseated_here
        return withdrawn, unseated, apart

    def fenced(self) -> Fence | None:
        """The whole of what this agent's processes may reach, or None for no fence at all.

        :attr:`AgentConfig.fence <hmz.coganchor.agents.config.AgentConfig.fence>`, widened by
        what the agent itself needs whatever the rules are: the CLI's own state and home to
        write, the directory its sessions are kept in, the account's credential files and the hosts
        its model and sign-in are at -- read off the account it is on now, which a step down
        its chain changes -- and the skills it is given, to read. On a Mac, the login keychain
        to write besides, which is where a CLI there keeps its sign-in. With the scratch directory
        its processes are given as their temporary directory. Not Humanize's own home nor its
        cache: its settings, every account's credentials and its record of mirrors are no
        agent's to write. Nor the virtual homes its processes are started in: each process is
        let into its own alone, where :meth:`spawned` starts it. Nor the CLI's own program:
        what of its install, and of the runtime its driver names, those grants would let be
        written is held to reading (:func:`hmz.coganchor.statepaths.held`).

        This is what a driver that enforces a fence natively builds its sandbox from, and what
        is left of it once :meth:`natively` has taken its part is what :meth:`spawned` puts
        around the CLI.

        Returns:
          The fence, or None for an agent nobody said one for.
        """
        drawn = self._drawn()
        if drawn is None:
            return None
        fence, protecting = drawn
        if protecting:
            fence, *_ = _protected(
                fence,
                supervised=self._config.machine is not None,
                sandbox=self._config.fence_backend,
            )
        return fence

    def lets(self, *, write: bool) -> Callable[[str], bool]:
        """What of this machine is read, or written, for this agent outside what holds it.

        As its fence does (:func:`_within`); or, for a CLI the owner starts, where the owner keeps
        the session's files, however a link there leads, and for one it starts here also what its
        permission allows, as a link in its own home may lead anywhere.
        """
        if self.runs is None:
            return _within(self.fenced(), write=write)
        kept = self.kept()
        if kept is None:
            return lambda _path: False
        root = os.path.realpath(kept)
        here = self.permit is not None and self.runs.where == "here"
        allowed = self.permits(write=write)
        return lambda path: (
            (at := os.path.realpath(path)) == root
            or at.startswith(f"{root}{os.sep}")
            or (here and allowed(path))
        )

    def permitted(self) -> Fence | None:
        """What a CLI the owner starts touches of this machine, or None where nothing holds it.

        Its :attr:`permit` with the directories the owner has for it and those of the skills it was
        opened with, and nothing else of Humanize's stores. A CLI of another machine, whose paths
        its permit has, touches here only what the owner copies from there.
        """
        from dataclasses import replace

        from hmz.coganchor.fence import Fence, stores

        permit, runs = self.permit, self.runs
        if permit is None or runs is None or not permit.fenced:
            return None
        here = runs.where == "here"
        skills = [str(one.at) for one in self._loads]
        reads = (runs.given, runs.skills, *skills) if here else ()
        writes = (runs.kept, *((runs.home, runs.unpacked) if here else ()))
        fence = Fence.of(
            rules=permit.rules if here else (),
            online=permit.online,
            workdir=runs.cwd,
            home="",
            read=[one for one in reads if one],
            write=[one for one in writes if one],
        )
        if fence.open:
            return None
        return replace(fence, deny=(*fence.deny, *stores()))

    def permits(self, *, write: bool) -> Callable[[str], bool]:
        """What of the machine its CLI runs on its :attr:`permit` lets it read, or write.

        For what this process does or answers in the place of a CLI the owner starts, outside
        what holds that: judged as :func:`_within` judges a fence, links followed; or, on another
        machine, whose links are not seen from here, by name alone.
        """
        permit, runs = self.permit, self.runs
        if permit is not None and runs is not None and runs.where != "here":
            return permit.writes if write else permit.reads
        return _within(self.permitted(), write=write)

    def _drawn(self) -> tuple[Fence, bool] | None:
        """:meth:`fenced`, before Humanize's stores are carved out of it.

        Returns:
          The fence, the stores of the CLI's program it keeps made where they are not there
          yet; and whether it is put up from outside the CLI on this machine, which is where
          those stores are carved out of it. None for an agent nobody said a fence for.
        """
        fence = self._config.fence
        if fence is None:
            return None
        import tempfile
        from dataclasses import replace
        from pathlib import Path

        from hmz.coganchor import backends, homes, providers, statepaths

        # A native sandbox explicitly chosen in place of our fence stays native.
        outside = not self.natively(fence).open
        environ = self._environ()
        profile = backends.named(self.backend)
        added = self._unclaimed()
        writes: list[str | os.PathLike[str]] = [
            os.path.expanduser(one)  # noqa: PTH111 -- a string, as a fence holds it
            for one in (
                *statepaths.profile_for(self.backend).state_paths,
                *(added[1] if added is not None else ()),
            )
        ]
        hosts: tuple[str, ...] = ()
        if profile is not None:
            # Only for a backend that has a home: one whose home is not known -- a CLI somebody
            # added -- would otherwise be read as the whole of the user's own.
            if profile.home_dir or profile.home_var:
                writes.append(profile.directory(environ))
            # Wherever else it keeps its sign-in, which a token refreshed mid-turn is written
            # back to: Claude's `~/.config/anthropic` beside its home, among them. Not one
            # under a root already written: a path named outright is one the fence will not
            # let be unlinked as a directory, and `pi`'s `auth.json.lock` is one it removes.
            roots = [Path(one) for one in writes]
            writes.extend(
                path
                for path, _ in profile.credentials()
                if not any(Path(path).is_relative_to(root) for root in roots)
            )
            # Read where the flow's harness reads them (`providers.composed`), so both halves of
            # the fence let through the same hosts: out of the environment the turn runs
            # under, less what its provider hushes.
            hosts = backends.reachable(
                profile, providers.composed(self.provider, profile)
            )
        reads = [one.at for one in self._loads]
        stage = ""
        # A native turn has its own sessions and projected credentials on the
        # target. Never rebase a local store grant under that machine's home.
        anchor = self._anchor or getattr(self._config.machine, "anchor", None)
        if anchor is None or not anchor.native:
            # What is written for its CLI to load, to read, and what a runtime of it unpacks to
            # load, to write: in its own directory, which no other agent's fence reaches.
            reads.append(self.given())
            writes.append(self.unpacked())
            # And the copies of its credentials a supervisor answers its CLI's reads with: one
            # it may write, as its scratch is, since the supervisor makes a copy only where the
            # agent may, and holds the directory open from before the agent starts.
            staged = self._homing() / homes.STAGED
            writes.append(staged)
            stage = str(staged)
            if (keeps := self.keeps) is not None:
                writes.append(keeps / (profile.name if profile else self.backend))
            if (
                self._config.memory
                and (memory_dir := self._config.memory_dir) is not None
            ):
                memory_dir.mkdir(parents=True, exist_ok=True)
                writes.append(memory_dir)
            if (provider := self.provider) is not None:
                try:
                    reading, writing = providers.grants(provider)
                except OSError as why:
                    raise Unfenced(f"cannot fence the selected sign-in: {why}") from why
                reads.extend(reading)
                writes.extend(writing)
        if sys.platform == "darwin":
            # Where a CLI on a Mac keeps its sign-in rather than in a file of its own: Claude
            # Code's is an item of the login keychain, and a token refreshed there is written
            # through the keychain's own files, by the CLI's process. A home that may only be
            # read would have it sign in once and lose every token it refreshed.
            writes.append(os.path.expanduser("~/Library/Keychains"))  # noqa: PTH111
        tmp = fence.tmp
        if not tmp:
            with self._starting:
                if self._scratch is None:
                    self._scratch = tempfile.mkdtemp(prefix="hmz.")
                    self._sweeping.append(weakref.finalize(self, _swept, self._scratch))
                tmp = self._scratch
        # Its own state, and never its own program: what of the CLI's install those grants
        # would let be written is held to reading. Not where the CLI's own sandbox holds the
        # fence instead, as the person at this machine chose: it has no word for it. For a CLI
        # another machine runs, every store its driver names, whether or not this machine has it.
        here = anchor is None or not anchor.native
        named = profile.name if profile is not None else self.backend
        cli = added[0] if added is not None else named
        kept = (
            statepaths.held(
                [
                    *statepaths.made(cli),
                    *([] if here else statepaths.runtime(cli)),
                ],
                writes,
                fence,
                here=here,
            )
            if outside
            else []
        )
        granted = fence.granting(read=reads, write=writes, hosts=hosts)
        fence = replace(granted, keep=(*granted.keep, *kept), tmp=tmp, stage=stage)
        if outside and here:
            _ready(fence, kept)
        return fence, outside and here

    def _thinks(self, effort: str | None) -> str | None:
        """Validate a persistent setting or turn request against the harness ladder."""
        return checked_effort(self.backend, effort)

    def _turn_effort(self, effort: str | None) -> str | None:
        """Check a per-turn effort request against this backend's capabilities."""
        return self._thinks(effort)

    def _fixed_effort(self) -> str:
        """The rung the model ID itself requires, if any."""
        return ""

    def _check_model(self, model: str, effort: str) -> None:
        """Check a turn against the account's current catalogue, where known."""
        from hmz.coganchor import backends, models
        from hmz.coganchor._internal.model.accounts import SWARM
        from hmz.coganchor.profile import UNSAID

        profile = backends.named(self.backend)
        if profile is not None and profile.efforts == (UNSAID,):
            raise Unserved(f"{self.backend} cannot pass a named effort")
        for item in models.offered(self.backend, self.config.provider):
            if item.name != model or item.efforts == (UNSAID,):
                continue
            rung = effort.removeprefix(SWARM)
            if (rung != effort and not item.swarms) or (
                rung
                and rung != AUTO
                and not self._takes_rung(model, rung, item.efforts)
            ):
                raise Unserved(f"{self.backend} does not run {model} at {effort!r}")
            return

    def _takes_rung(self, model: str, rung: str, offered: tuple[str, ...]) -> bool:
        """Whether a listed model can take a turn asking for this rung."""
        del model
        return rung in offered

    def _tellable(self) -> bool:
        """Whether this backend can be told whether its agents may search the web.

        Read off the backend rather than written down on the class, so that the one place
        that says what a CLI is is the one place this is said too.

        Returns:
          True where it can be told, and False for a backend nothing here knows -- a
          stand-in written for a test, a CLI somebody added by hand -- which is the answer
          that refuses rather than the one that pretends.
        """
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        return profile is not None and profile.searches

    def clone(
        self,
        *,
        config: AgentConfig | None = None,
        name: str | None = None,
        skills: Iterable[Loaded] | None = None,
    ) -> Self:
        """Another agent of this one's backend, differing in what this call names and nothing.

        Which is what an agent set up differently is: not this agent changed, but a second one
        beside it. An agent is what it was made as -- a flow is handed one and drives it, and
        a flow that could set it up as something else would be a flow rewriting what the
        person who started the run chose -- so the way to have one that is not quite this one
        is to make one, and this is that written down::

            careful = agent.clone(config=replace(agent.config, effort="max"))

        Everything that is not named is this agent's. Everything that a run puts on an agent
        rather than sets it up with is not: the clone has opened no conversation, has spent
        nothing, is watched by nobody, has no hook hung on it, and is being written down
        nowhere. Two agents, which is what they are.

        With one exception, and it is the run's allowance. Tracing is about identity, so two
        agents are two lines and a clone is written down as itself; an allowance is about the
        run's money, and a clone spends the run's. A flow that does all of its work through
        clones -- which is how a flow that recurses is written -- would otherwise read as
        having spent nothing at all, and run under an allowance that could never bite.

        And nothing about it can be said afterwards. That is the whole of the point: what an
        agent is, is settled where it is made, and this is where a second one is made.

        Not :meth:`SessionBase.fork`, which is the opposite half of it and is deliberately
        not called this. An agent is structure, so cloning one copies the structure and none
        of the history: the clone has held no conversation. A session is history, so forking
        one copies the history and none of the structure: the child is another conversation
        of this same agent, which knows everything the first one knows.

        Args:
          config: What every session of it runs at, or None for this agent's own.
          name: What to call it, or None for one nothing else answers to -- since two agents
            are two agents, and a trace that read them as one would read a comparison of two
            efforts as one agent that changed its mind. Given a name, it is that agent.
          skills: The flow's skills it carries, or None for the ones this agent carries.

        Returns:
          The new agent.
        """
        made = self._remade(self._config if config is None else config, name)
        made.loads(self._loads if skills is None else skills)
        self._also_allowed(made)
        return made

    def _remade(self, config: AgentConfig, name: str | None) -> Self:
        """Builds one of this class, for a backend whose making is the ordinary one.

        Overridden by an agent that is not made from a config -- the person at the prompt is
        made from nothing at all -- so that :meth:`clone` is one thing wherever it is called.

        Args:
          config: What it runs at.
          name: What to call it, or None for one nothing else answers to.

        Returns:
          The new agent.
        """
        return type(self)(config, name=name)

    def _also_allowed(self, made: AgentBase) -> None:
        """Has another agent of this run spend out of this run's allowance.

        The one place a second agent joins the reckoning, so that a clone and a stand-in are
        counted the same way: a turn that moved is still this run's turn, and money spent
        under a name the run chose for itself is still money the run spent.

        Args:
          made: The agent that is to spend out of it.
        """
        if (held := self.allowance) is not None:
            made.allowance = held
            held.enrol(made)

    def loads(self, skills: Iterable[Loaded]) -> None:
        """Says which skills every session this agent opens is to be given.

        Told to the agent rather than configured on it, because they are the flow's: the
        agent is what the flow was handed, and the same agent under another flow carries what
        that flow works by instead.

        Args:
          skills: The skills, already fetched to somewhere they can be copied from.
        """
        self._loads = tuple(skills)

    @property
    def loaded(self) -> tuple[Loaded, ...]:
        """The skills lodged for every session this agent opens, which are the flow's."""
        return self._loads

    @property
    def hooks(self) -> Hooks:
        """What is hung on this agent's moments, to be hung on and taken from as it runs.

        On the agent rather than on a session, so that a hook covers every conversation the
        agent holds -- and so that a flow which has already started can hang one, which is
        the whole reason these are callables rather than a table in a settings file::

            with agents.builder.hooks.on(Moment.STOP, keep_going):
                agents.builder(task)
        """
        return self._hooks

    @property
    def stopped(self) -> bool:
        """Whether this agent has been told to take no further turn.

        Which is not the same as the turn it was taking having failed, though that is how it
        looks from inside one: a process killed under a turn is a turn that could not finish.
        """
        return self._stopped

    @property
    def goals_enabled(self) -> bool:
        """Whether this agent may be run under a backend goal.

        This is a per-agent runtime policy, distinct from :attr:`pursues`, which says whether
        the backend has a goal feature at all.
        """
        return self._config.goals

    def disable_goals(self) -> None:
        """Prevents this agent and its sessions from starting backend goals.

        Ordinary turns are unaffected. Backends that expose goals outside ``pursue`` may
        override this to disable the corresponding runtime feature as well.
        """
        from dataclasses import replace

        self._config = replace(self._config, goals=False)

    @property
    def backend(self) -> str:
        """The coding agent this drives, named as a command line names it.

        Asked of the harness drivers, which say which class drives which backend, so that
        the answer is a name the rest of Humanize can look up -- it is what this agent's
        accounts, its skills and its cost are all kept under: the id of the driver whose
        agent this is. A class is never spelled like the command it drives by luck:
        `CursorAgent` drives `cursor-agent`, and the class keeps the product's own name while
        the backend is called what it is installed as.

        Falling back on the class's own name for an agent no driver names -- one somebody is
        writing, a stand-in a test drives -- since that is the only thing there is to go on
        and a made-up name would be worse than a guessable one.
        """
        from hmz.coganchor import harnessed
        from hmz.coganchor.backends import named

        for id_ in harnessed.described():
            packaged = harnessed.capable(id_, harnessed.HarnessDriver)
            if packaged is not None and packaged.agent is type(self):
                return id_
        said = (
            type(self)
            .__name__.removesuffix("Agent")
            .removesuffix("CLI")
            .removesuffix("Code")
            .lower()
        )
        profile = named(said)
        return profile.name if profile is not None else said

    @property
    def opened(self) -> list[str]:
        """The backend's id for every session this agent has opened, oldest first.

        What :attr:`sessions` cannot say: a flow that drops a session per turn keeps none of
        them, but the backend logged them all, and a trace of the run has to know whose they
        were. Ids rather than sessions, so remembering a day of turns costs a list of strings.
        """
        with self._holding:
            return list(self._opened)

    @property
    def config(self) -> AgentConfig:
        """The model and effort every session of this agent was configured with.

        What it was configured with rather than what it is running at: the config is frozen,
        because a session resumes under the settings it opened with, and :attr:`effort` is
        the one of them a flow may move while the agent runs.
        """
        return self._config

    def spent(self) -> Usage:
        """What this agent has cost so far, by the kind of token it went on.

        Every session it has opened, the ones nobody holds any more included: a flow that
        drops a session a turn has still spent what those turns spent.

        Returns:
          Every kind its backend counts, `input` and `output` among them.
        """
        return self._meter.spent()

    def rate(self, over: float = WINDOW) -> Usage:
        """How fast this agent is spending, by kind, over the last stretch of it.

        Args:
          over: How far back to measure, in seconds.

        Returns:
          Tokens a second, by kind.
        """
        return self._meter.rate(over)

    def juice(self, over: float = WINDOW) -> float:
        """What an average turn of this agent's model came out with, over the last stretch.

        Every session it has opened, the ones nobody holds any more included, as for
        :meth:`spent`.

        Args:
          over: How far back to measure, in seconds.

        Returns:
          Output tokens per turn, and 0.0 where no turn has landed in the window.
        """
        return self._meter.juice(over)

    @property
    def attributes(self) -> bool:
        """Whether every token this agent's turns spend is reported at the model that served it.

        What a cap in dollars is worth rests on it: a token reported against another model is
        priced at that model's rates, and one reported nowhere is not priced at all. False here,
        the engine's own answer, for an agent whose CLI can spend on models of its own choosing
        -- its own subagents, a model it hands requests to -- without reporting what each of them
        spent, and for one nobody has checked. True only where its driver reports every request
        at the model that served it (:meth:`SessionBase._spends`), as it lands or in what the
        attempt ends on. Asked of the agent rather than its class, so that a driver whose CLI
        delegates only when configured to can answer for the configuration.
        """
        return False

    @property
    def counting(self) -> Counting:
        """How well what this agent's turns spend can be known, before any turn is taken.

        :attr:`~hmz.model.budget.Counting.EXACT` where the agent :attr:`attributes` every
        token, and :attr:`~hmz.model.budget.Counting.UNKNOWN` otherwise -- the engine's own
        answer. A driver that counts its turns from its backend's own per-response records,
        under controls it verifies as each session opens, answers
        :attr:`~hmz.model.budget.Counting.ACCOUNTED` for a configuration that can be: the
        session then says each attempt is (:meth:`Attempt.accounted`), or refuses where the
        verification fails. Asked of the agent, as :attr:`attributes` is.
        """
        return Counting.EXACT if self.attributes else Counting.UNKNOWN

    @property
    def uncounted(self) -> str:
        """Why the run's strictness cannot take what this agent's turns spend, or "".

        In the words a run's admission says it in, after the route: a driver whose turns can
        be accounted (:attr:`counting`) says here what keeps this agent's from being -- the
        way its account was made, a setting of its own -- where the run takes what is
        accounted (:attr:`strictness`). "" where it has nothing to add, the engine's own
        answer: the admission then says only that the route cannot say what each model it
        runs spends.
        """
        return ""

    @property
    def effort(self) -> str:
        """How hard this agent's turns are to think, from the next one on.

        What it was configured with until a flow says otherwise. Setting it moves every
        session of this agent that has not been told something of its own -- a flow watching
        what a loop is costing turns the whole agent down, and one nursing a single
        conversation through a hard patch turns that session up.
        """
        rung = self._effort or self._config.effort
        # As on a session: the word becomes the absence it names, here rather than in the
        # setter, where "" is already spoken for by going back to the configured rung.
        return "" if rung == AUTO else rung

    @effort.setter
    def effort(self, effort: str) -> None:
        """Has this agent's turns think at something other than what it was configured with.

        Args:
          effort: The backend's own word for it, or "" to go back to the configured one.

        Raises:
          ValueError: If the backend has no word for that rung. Refused here as surely as at
            construction, because this is the setting a flow moves while the run is going: a
            loop that turned its agent down to a word the CLI has never heard of would go on
            taking turns until one of them needed the command line.
        """
        self._effort = self._thinks(effort)

    @property
    def anchor(self) -> AnchorConfig | None:
        """Where this agent's turns land, or None while they land here.

        An agent given a machine brings it up the first time this is asked for, which is the
        first turn it is given: constructing an agent pulls no image and starts no container,
        and a flow that configures more agents than it drives pays for the ones it drives. The
        machine then stands for as long as the agent does -- its sessions are turns of one
        conversation each, and they must find the workspace as the last turn left it -- and is
        taken down when the agent is collected, or at exit for one held to the end. One that
        was already running is only reached, and is left running.
        """
        if self._config.machine is None:
            return None
        # Two sessions of one agent share the machine rather than bringing up one each.
        with self._starting:
            if self._anchor is None:
                machine = self._config.machine.create()
                self._anchor = machine.start()
                # Held by the finalizer alone, which is what takes the machine down: when the
                # agent is collected, and at exit for one held to the end.
                weakref.finalize(self, machine.stop)
            return self._anchor

    @property
    def provider(self) -> Provider | None:
        """Which account this agent's turns run as, or None while they run as the CLI does.

        None is the account this machine is already signed into: an agent nobody gave one
        runs the CLI exactly as whoever is at this machine runs it, with nothing added to its
        environment, nothing taken out of it and no path answered by another. Which is why
        this answers None for that rather than the account :meth:`node` holds -- everything
        that asks whether a turn is run under an account is asking whether any of that is to
        happen, and for the machine's own the answer is no.

        Raises:
          ValueError: If this agent was configured with a provider there is no such thing as.
            Said the first time a turn needs one rather than swallowed: an agent that cannot
            find the account it was told to run as must not quietly run as the one whoever
            started it happens to be signed in as.
        """
        held = self.node()
        return held if held.name else None

    def node(self) -> Provider:
        """The account this agent is on now, whether or not it is one anybody made.

        The one it was configured with, or the one this machine is signed into for an agent
        given none. Read once and kept, for the reason :attr:`provider` is.

        Returns:
          The account. Never None: an agent that was given none is on the account this
          machine is already signed into, which is an account of every backend there is.

        Raises:
          ValueError: If this agent was configured with a provider there is no such thing as.
        """
        from hmz.coganchor import providers

        with self._starting:
            if self._at is None:
                found = providers.find(self.backend, self._config.provider)
                if found is None and not self._config.provider:
                    # A backend `hmz.coganchor.backends` has never heard of -- a CLI somebody is
                    # writing, a stand-in a test drives -- still takes its turns as whoever
                    # is at this machine. That is an account with nothing written down about
                    # it, since there is nowhere to write it, rather than no account at all.
                    found = Provider(self.backend, providers.LOCAL, way="")
                if found is None:
                    raise ValueError(
                        f"{self._id}: no {self.backend} provider called "
                        f"{self._config.provider!r}"
                    )
                self._at = found
            return self._at

    @property
    def spec(self) -> str:
        """The concrete nous this agent runs at: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`.

        The account it was configured with, as it was configured -- an agent given none is at
        the nous with no account in it -- and the effort only where it says one.
        """
        from hmz.coganchor._internal.model.nous import spec

        return spec(
            self.backend, self._config.model, self._config.provider, self._config.effort
        )

    @property
    def nous(self) -> str:
        """The nous this agent's turns are walked through (`hmz.coganchor.nous`).

        A virtual one it was configured at, or else its own concrete nous.
        """
        return self._config.nous or self.spec

    def stand_in(self, nous: str) -> AgentBase | None:
        """The agent that takes this one's turns at another concrete nous.

        This agent itself at its own nous, and at one that is its own without an effort.
        Elsewhere an agent configured as this one -- effort, grant, skills, reflective tools --
        at that nous's harness, account and model, and at its effort where it names one.
        Made at most once and kept, since a stand-in made afresh every turn would be a new
        conversation and a new set of skills lodged every turn; held only for as long as this
        agent is.

        Args:
          nous: The concrete nous.

        Returns:
          The agent, or None for a nous that names none that could take a turn of this one's
          -- a harness nobody installed here, a setting it cannot be told.
        """
        from hmz.coganchor import nous as nous_

        said = nous_.reads(nous) or nous
        if self._owns(said):
            return self
        with self._starting:
            cached = self._stand_ins.get(said)
            made = _built(said, self, cached)
            if made is None:
                return None
            if not made.config.effort:
                made._effort = self._level(said) or None
            if cached is None:
                self._stand_ins[said] = made
                made.loads(self._loads)
                made.epic = self.epic
                # Priced, and held, as this agent is: a turn taken by a stand-in is this run's
                # turn.
                made.prices = self.prices
                made._keeps, made._said = self._keeps, self._said
                # And what the flow hangs on this agent, whenever it hangs it: a turn taken
                # by a stand-in is this agent's turn, and a hook that fired only where the
                # turn was not moved would be a gate a failed account walks round. What a
                # turn there stops to ask is put to whoever answers for this agent.
                made._hooks = self._hooks.carried(type(made).moments)
                made.owned = self._by_owner
                made._stands_for = weakref.ref(self)
                # Watched where this agent is, by nothing of its own: what it says comes back
                # through this agent's turn and is shown as this agent's. A stand-in that
                # believed nobody was watching would put its words and its answer on the
                # terminal itself as well, and the run would say everything twice.
                if self.watched:
                    made.watch(_unheard)
                # And this run's allowance, because a turn taken by a stand-in is this run's
                # turn: an account that went down is not a reason for the money to stop being
                # counted.
                self._also_allowed(made)
            return made

    def _owns(self, at: str) -> bool:
        """Whether this step runs in the entry conversation."""
        from hmz.coganchor._internal.model.nous import spec

        own = spec(self.backend, self.config.model, self.config.provider)
        if self._config.nous:
            from hmz.coganchor import nous
            from hmz.coganchor._internal.model.nous import bare

            return (bare(at) or at) == own and at == nous.entry(
                self.nous, self.nous_rules
            )
        return at in (self.spec, own)

    def _level(
        self, at: str, session: str | None = None, requested: str | None = None
    ) -> str:
        """Resolve the rung before constructing an agent for this step."""
        from hmz.coganchor import backends, nous
        from hmz.coganchor._internal.model.agents import parted

        backend, _, rest = at.partition("/")
        pin = parted(rest)[1]
        role = "" if self._config.nous else self.effort
        # A concrete root spells its own default in its route. Every virtual
        # node, including the entry, names a pin in the destination ladder.
        if not self._config.nous and at == self.spec:
            pin = ""
        return nous.routed(
            backends.named(self.backend),
            backends.named(backend.partition("@")[0]),
            pin,
            role,
            session=session,
            requested=requested,
        )

    def _for_step(
        self,
        at: str,
        requested: str | None,
        *,
        session: SessionBase | None = None,
        goal: bool = False,
        probe: bool = False,
    ) -> tuple[AgentBase, str] | None:
        """Choose a route by identity. Only a named turn consults the model list."""
        setting = session._effort if session else None
        if not requested and session is not None:
            setting = setting or session._native_effort
        level = self._level(at, setting, requested)
        try:
            agent = self.at(at) if probe else self.stand_in(at)
        except ValueError:
            return None  # The harness driver could not load.
        if agent is None:
            return None
        if goal and agent is not self and not (agent.pursues and agent.goals_enabled):
            return None
        level = agent._fixed_effort() or level
        if requested and requested != AUTO:
            try:
                agent._turn_effort(level)
                model = getattr(session, "model", None) if agent is self else None
                agent._check_model(model or agent.config.model, level)
            except Unserved:
                return None
        return agent, level

    def check_effort(
        self,
        effort: str,
        *,
        session: SessionBase | None,
        goal: bool,
        allow: Callable[[AgentBase], bool],
        forking: bool,
    ) -> None:
        """Check a named turn against the owner's grant and the conversation it continues."""
        from hmz.coganchor import nous

        start = session._route_start(forking=forking) if session else self.nous
        for at in nous.candidates(start, self.nous_rules):
            selected = self._for_step(
                at, effort, session=session, goal=goal, probe=True
            )
            if selected and allow(selected[0]):
                return
        raise Unserved(
            f'{start} has no model for effort {effort!r}. Use "Refresh models" under '
            "the account's models to refresh its catalogue."
        )

    def at(self, nous: str) -> AgentBase | None:
        """The agent that takes this one's turns at a concrete nous, to be asked about them.

        This agent at its own nous, and at that nous without its effort; elsewhere the agent
        :meth:`stand_in` would make there, made as it would be, held as strictly as this one,
        but kept nowhere and with nothing installed for its harness: what a check that starts
        nothing asks how well a turn there can be counted (:attr:`counting`,
        :attr:`uncounted`).

        Args:
          nous: The concrete nous.

        Returns:
          That agent, or None for a nous that names no agent that could take a turn of this
          one's, where no turn is taken.

        Raises:
          ValueError: For a harness driver there that will not load, or whose dependencies
            are not installed, which asking does not install.
        """
        from hmz.coganchor import nous as nous_

        said = nous_.reads(nous) or nous
        if self._owns(said):
            return self
        return _built(said, self, prepare=False, name=self._id)

    @property
    def keeps(self) -> Path | None:
        """Where this agent's sessions are kept, a directory per backend inside it.

        The run's own for an agent a run is driving, which is what makes an epic the one place
        a run's sessions are; None for one no run drives, which is nobody's run and whose
        sessions stay where its CLI keeps them. Settled by the first process that keeps one
        there and held from then on: a conversation is carried on from where it was kept, and
        a server holding every conversation of an agent holds that place for as long as it is
        up -- so an agent handed to another run afterwards goes on keeping what it opens where
        it started, and the run says where that is.
        """
        if self._said:
            return self._keeps
        return None if self.epic is None else self.epic.keeps

    @keeps.setter
    def keeps(self, at: Path | None) -> None:
        """Keeps this agent's sessions somewhere else, for one that has kept none yet.

        Args:
          at: The directory, a directory per backend inside it, or None for where its CLI
            keeps them.

        Raises:
          ValueError: If it has kept a session somewhere else already, which could not be
            carried on from here.
        """
        if self._settled and at != self.keeps:
            raise ValueError(
                f"{self._id}: its sessions are kept in {self.keeps}, and a conversation "
                f"kept there cannot be carried on from {at}"
            )
        self._keeps, self._said = at, True

    def kept(self) -> Path | None:
        """The directory this agent's sessions are under, laid out as its CLI lays out its home.

        What reads a session back asks this rather than the CLI's home, since that is where
        the one thing and the other are no longer the same place.

        Returns:
          This backend's directory in :attr:`keeps` where its turns keep their sessions there,
          or where what they log on another machine is copied to -- the target's own CLI, and
          one under a harness on a machine of its own -- and the CLI's own home where neither
          is so: an agent no run drives, a machine set to `sessions_in_epic = false`, and a machine
          that cannot supervise a turn. For a backend nothing is written down about, its
          directory in :attr:`keeps`, or None where there is none and nothing says where its
          CLI keeps them. For a CLI the owner starts, where the owner says they are.
        """
        from pathlib import Path

        from hmz.coganchor.backends import named

        if (runs := self.runs) is not None:
            return None if runs.kept is None else Path(runs.kept)
        profile = named(self.backend)
        if profile is None:
            return None if self.keeps is None else self.keeps / self.backend
        if (keeps := self.keeps) is not None and (self._keeping() or self._tailing()):
            return keeps / profile.name
        try:
            environment = self._environ()
        except ValueError:
            # An account that is not there, which the next turn says; the home is the CLI's
            # own wherever it is asked from, and nothing was run as that account to move it.
            environment = None
        return profile.directory(environment)

    def _keeping(self) -> bool:
        """Whether this agent's turns keep their sessions in :attr:`keeps` rather than at home.

        Returns:
          True for a backend whose sessions are written down, which its driver tells where
          they go or a supervisor answers -- the anchor's, or one of this machine's own where
          this machine can run one -- or which its virtual home links there where this machine
          cannot (:meth:`_linking`), unless this agent has no :attr:`keeps`, which is one no
          run drives, or this process was told to keep none.
        """
        from hmz.coganchor import homes
        from hmz.coganchor.backends import named
        from hmz.coganchor.providers.redirect import supervises

        profile = named(self.backend)
        if profile is None or not profile.sessions or self.keeps is None:
            return False
        if _unkept():
            return False
        if profile.told:
            return True
        if self._config.machine is None:
            # Or linked from the virtual home every process of it is started in, for a CLI
            # whose sessions are each a name directly in its home: what a link can stand for.
            return supervises() or (
                homes.virtual(profile) is not None
                and not any("/" in one for one in profile.sessions)
            )
        # One whose machine is not up yet has taken no turn: whatever it is about to be, it
        # has nothing kept anywhere to be read back.
        if self._anchor is None:
            return True
        from hmz.coganchor.anchor import elsewhere

        # A CLI that runs on the target, or under a harness on another machine, keeps its
        # sessions on that machine: nothing of this one's is there to keep them in.
        return not self._anchor.native and not elsewhere(self._anchor)

    def _linking(self) -> bool:
        """Whether this agent's turns keep their sessions in :attr:`keeps` through links.

        Returns:
          True where they are kept there (:meth:`_keeping`) by a CLI on this machine that this
          machine cannot supervise: its virtual home links each of its session paths to the
          kept one, rather than a supervisor answering them from there.
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.providers.redirect import supervises

        profile = named(self.backend)
        return (
            profile is not None
            and not profile.told
            and self._config.machine is None
            and self._keeping()
            and not supervises()
        )

    def _tailing(self) -> bool:
        """Whether this agent's sessions are logged on another machine and copied here.

        Returns:
          True for a backend that logs its sessions, on an agent a run drives, whose CLI is
          the target's own or runs under a harness on another machine, that machine being one
          a command can be started on -- unless this process was told to keep none.
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.tailing import road

        profile = named(self.backend)
        if self._by_owner is not None or profile is None or not profile.logs:
            return False  # The owner copies what its CLI logs elsewhere.
        if self.keeps is None:
            return False
        if _unkept():
            return False
        return self._anchor is not None and road(self._anchor) is not None

    def _tails(self) -> Tail | None:
        """What copies this agent's sessions here, made the first time one is opened.

        Returns:
          It, or None for an agent whose sessions are not copied (:meth:`_tailing`). A native
          one whose account projects the CLI's home follows each turn's private directory on
          the target, as the turn tells it (:meth:`_telling`), and what is left there is
          brought back as the turn ends (:meth:`_bringing`).
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.tailing import (
            HOST_SPECIFIC_ENV,
            HOST_SPECIFIC_PREFIXES,
            Tail,
            road,
        )

        with self._holding:
            if self._tailed or not self._tailing():
                return self._tail
            anchor, profile, keeps = self._anchor, named(self.backend), self.keeps
            way = None if anchor is None else road(anchor)
            if anchor is None or profile is None or keeps is None or way is None:
                return None  # what `_tailing` has just said is not so
            home, told = "", None
            variable = profile.home_var
            if anchor.native and not (
                variable in HOST_SPECIFIC_ENV
                or variable.startswith(HOST_SPECIFIC_PREFIXES)
            ):
                # What this machine's environment says crosses to the target's own CLI, and
                # is where it keeps its home there; a harness elsewhere is given none of it.
                # An account that is not there is the next turn's to say.
                with contextlib.suppress(ValueError):
                    if variable in dict(self._projecting(self.provider)):
                        told = self._telling()
                    home = (self._environ() or os.environ).get(variable, "")
            # Settled, as a turn keeping them there settles it: copies go on landing here.
            self._keeps, self._said, self._settled = keeps, True, True
            self._tail = Tail(way, profile, keeps / profile.name, home, told)
            self._tailed = True
            return self._tail

    def _telling(self) -> Path:
        """Where each native turn says where it projected the CLI's home to, for as long as it runs.

        Returns:
          A directory of this agent's own in `told/` of the machine directory, that only this
          user may enter, taken away with the agent.
        """
        import shutil

        from hmz.coganchor._internal.places import machine, scratch

        with self._holding:
            if self._told is None:
                made = scratch(machine() / _TOLD)
                weakref.finalize(self, shutil.rmtree, made, ignore_errors=True)
                self._told = made
            return self._told

    def virtual(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Virtual | None:
        """What a virtual home for one process of this agent's CLI is made of, or None for none.

        For a CLI that rewrites its own configuration as it runs, or takes the flow's skills
        at its user level (:attr:`~hmz.coganchor.backends.Profile.rewrites`,
        :attr:`~hmz.coganchor.backends.Profile.lodges`): a directory of copies of what it
        rewrites and links to the rest of the user's home, with the flow's skills beside the
        user's own and what its driver manages merged into the copies
        (:mod:`hmz.coganchor.homes`). Built wherever the CLI runs: here (:meth:`homed`), or on
        a harness's own machine by the anchor supervising it there (:meth:`spawned`).

        Args:
          skills: The flow's skills the process is to carry, or None for every one this agent
            was given.
          merges: What its session merges into it (:meth:`SessionBase._merges`).

        Returns:
          It, or None for a CLI started in the user's own home.
        """
        from dataclasses import replace

        from hmz.coganchor import homes
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        if profile is None:
            return None
        carrying = self._loads if skills is None else skills
        spec = homes.virtual(
            profile, ((one.name, str(one.at)) for one in carrying if one.name)
        )
        return None if spec is None else replace(spec, merges=tuple(merges))

    def housed(self, edits: Edits | None = None) -> Housed | None:
        """A home for one process of this agent's CLI, built by the owner, or None for none.

        Args:
          edits: What is asked of it, or None for nothing beyond what the CLI's profile says --
            and no home, for a CLI that :meth:`virtual` has none for.

        Raises:
          NotImplementedError: If this agent starts its CLI itself, which :meth:`homed` is for.
          Refused: If it could not be built, or the CLI has no home that could be asked `edits` of.
        """
        from hmz.coganchor.owned import Edits, Refused

        if self._by_owner is None:
            raise NotImplementedError(f"{self._id}: no owner builds its CLI a home")
        if edits is None and self.virtual() is None:
            return None
        try:
            return self._by_owner.houses(edits or Edits())
        except Refused as why:
            if edits is None and why.kind == "UnsupportedOperation":
                return None
            raise

    def homed(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
        edits: Edits | None = None,
    ) -> Home | None:
        """A virtual home for one process of this agent's CLI, built now, or None for none.

        What :meth:`virtual` says, built on this machine, which is where such a process runs
        -- unless the CLI is the target's own, whose virtual home the anchor builds there
        (:meth:`_reaching`), or runs under a harness on another machine, whose anchor builds
        it there. Whoever starts the process starts it with
        :meth:`~hmz.coganchor.homes.Home.environ` and hands the home to :meth:`spawned`, and
        drops it once the process is over: what the CLI wrote of its configuration goes with
        it, and the user's own is never written.

        Args:
          skills: The flow's skills the process is to carry, or None for every one this agent
            was given.
          merges: What its session merges into it (:meth:`SessionBase._merges`).
          edits: What its session's driver asks of it (:meth:`SessionBase._edits`).

        Returns:
          The home, or None for a CLI started in the user's own, or in one built elsewhere.

        Raises:
          OSError: If it could not be built.
        """
        from hmz.coganchor import homes, providers
        from hmz.coganchor.anchor import elsewhere
        from hmz.coganchor.providers.redirect import Swaps

        # Brought up if it is not yet, as the process this is for is about to bring it up.
        anchor = self.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            return None
        spec = homes.asked(self.virtual(skills, merges), edits)
        if spec is None:
            return None
        if (at := self.keeps) is not None and self._linking():
            from dataclasses import replace

            from hmz.coganchor.backends import named

            profile = named(self.backend)
            assert profile is not None  # noqa: S101 -- `_linking` has checked
            # Settled from here on, as a supervised turn settles it: see `_keeping_swaps`.
            self._keeps, self._said, self._settled = at, True, True
            spec = replace(spec, keeps=os.path.abspath(at / profile.name))  # noqa: PTH100
        provider = self.provider
        swaps = Swaps.of(providers.swaps(provider) if provider is not None else ())
        # Built and written back outside the fence: through nothing the agent could not reach.
        fence = self.fenced()
        return homes.build(
            spec,
            self._environ(),
            under=self._homing(),
            answered=swaps.swap,
            readable=_within(fence, write=False),
            writable=_within(fence, write=True),
            edits=edits,
        )

    def given(self) -> Path:
        """A directory of this agent's own for what is written for its CLI to load.

        An extension, a configuration: what a driver writes for a process of the CLI to read
        and no program of the agent's to change. Beside this agent's virtual homes, where no
        fence reaches: its own lets it be read (:meth:`fenced`), and no other agent's reaches
        it at all. Read, and never written: a driver writes in it again while the agent runs
        -- an extension as each process starts, skills as each turn does -- which a link put
        there by a program of the agent's would lead wherever it pointed.

        Returns:
          It, made with this agent's directory of homes and taken away with it; or the one the
          owner has for it, taken away with the session.

        Raises:
          NotImplementedError: If the owner runs its CLI on another machine, which reads none here.
        """
        from pathlib import Path

        from hmz.coganchor import homes

        if self._by_owner is not None:
            if self._by_owner.runs.given is None:
                raise NotImplementedError(
                    f"{self.backend} is given files only where it runs on this machine"
                )
            return Path(self._by_owner.runs.given)
        return self._homing() / homes.GIVEN

    def give(self, source: str | os.PathLike[str], into: Path) -> None:
        """Copies the directory `source` to `into`, for this agent's CLI to load (:meth:`given`).

        As the agent's fence (:meth:`fenced`) reads it: only a directory it reads as named, and
        from where it was found to lead, or one it writes. One that leads through a link a
        fenced program could have made is not among what it reads. Reached and copied through
        no link, a file only where the fence lets the agent read it
        (:func:`~hmz.coganchor.beneath.copied`): for a CLI Humanize fences, whose fence is
        protected, none of Humanize's stores. So the copy holds nothing the agent could not
        read itself, however the paths in it change while it is copied. For an agent held to
        no fence, all of it.

        Args:
          source: The directory, a relative one taken from this process's directory.
          into: Where the copy goes, which is not there yet, among what is given the CLI.

        Raises:
          PermissionError: Where the agent's fence does not read `source`, or no longer where
            it was found to lead.
          OSError: Where it could not be copied.
        """
        from hmz.coganchor import beneath

        if self.permit is not None:
            reads = self.permits(write=False)
            real = os.path.realpath(source)
            if not reads(real):
                raise PermissionError(errno.EACCES, "it may not be read", str(source))
            beneath.copied(real, into, reads)
            return
        fence = self.fenced()
        if fence is not None and fence.open:
            fence = None
        # As named, as a fence holds it: not resolved, which would follow links; and where it
        # leads now, which a read the fence grants is granted at as well.
        named = os.path.normpath(os.path.abspath(source))  # noqa: PTH100
        real = os.path.realpath(named)
        if fence is not None and not (
            (named in fence.read and real in fence.read) or named in fence.write
        ):
            raise PermissionError(errno.EACCES, "its fence does not read it", named)
        beneath.copied(real, into, _within(fence, write=False))

    def unpacked(self) -> Path:
        """A directory of this agent's own for what a runtime of its CLI unpacks to load.

        Beside :meth:`given`, and let be written by every process of this agent's alone: a
        runtime that copies a native module out of itself before loading it loads only a
        copy this agent made.

        Returns:
          It, made with this agent's directory of homes and taken away with it; or the one the
          owner has for it, as the CLI's machine names it.

        Raises:
          NotImplementedError: If the owner has none for it.
        """
        from pathlib import Path

        from hmz.coganchor import homes

        if self._by_owner is not None:
            if self._by_owner.runs.unpacked is None:
                raise NotImplementedError(f"{self.backend} has nowhere to unpack into")
            return Path(self._by_owner.runs.unpacked)
        return self._homing() / homes.UNPACKED

    def _homing(self) -> Path:
        """Where this agent's virtual homes are built: a directory of its own, in no fence.

        In the machine directory, which no fence reaches but for what it grants there
        (:func:`hmz.coganchor.homes.homing`): a process of this agent is let into the one home
        in it that it is started in (:meth:`spawned`), and into nothing else of it.

        Returns:
          It, made the first time it is asked for and taken away with the agent -- every home
          still in it with it, for a process nobody was left to drop the home of.
        """
        from hmz.coganchor import homes

        with self._holding:
            if self._homes is None:
                made, unmade = homes.homing()
                self._sweeping.append(weakref.finalize(self, unmade))
                self._homes = made
            return self._homes

    def _keeping_swaps(self) -> tuple[tuple[str, str], ...]:
        """The paths this agent's sessions are kept at, and where its turn keeps them instead.

        Returns:
          One pair per path, or nothing for an agent whose sessions stay where its CLI keeps
          them, and nothing for one whose driver tells the CLI outright.
        """
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        at = self.keeps
        if at is None:
            # Settled there too: what this process opens where its CLI keeps it is carried on
            # from there, whatever run the agent is handed to afterwards.
            self._said = self._settled = True
            return ()
        if profile is None or not self._keeping():
            return ()
        # Settled from here on: this process keeps them there, and so does the conversation.
        self._keeps, self._said, self._settled = at, True, True
        if self._linking():
            return ()  # its virtual home links them there (:meth:`homed`)
        return profile.kept(at, self._environ())

    def environment(self) -> Mapping[str, str]:
        """What this agent's turns are run with, on top of the environment they inherit.

        Which is what a provider that is a key, an endpoint or an account on somebody's cloud
        comes to: every one of these CLIs reads such a thing out of a variable of its own.

        Returns:
          The variables to add, which is nothing at all for an agent running as its CLI does.
        """
        from hmz.coganchor import providers

        said = {**providers.environ(self.provider), **self.env_vars}
        return {name: value for name, value in said.items() if value is not None}

    def hushed(self) -> frozenset[str]:
        """The variables a turn of this agent is run without, whoever left them lying about.

        A provider is which account the agent is, and these CLIs will take an account from an
        environment variable in preference to the credentials they were signed in with: an
        `ANTHROPIC_API_KEY` exported in somebody's shell profile outranks the file a provider
        holds, and the turn would run -- and bill -- as that key with nothing about it looking
        wrong. So a turn under a provider is run without every variable its backend would read
        an account from, except the ones that provider set itself.

        Returns:
          The variables to take away, which is nothing at all for an agent running as its CLI
          already runs: an agent with no provider is left exactly as it was found.
        """
        from hmz.coganchor import providers
        from hmz.coganchor.backends import named

        unset = {name for name, value in self.env_vars.items() if value is None}
        hushed = providers.hushed(self.provider, named(self.backend))
        return (hushed - self.env_vars.keys()) | unset

    def _environ(self) -> dict[str, str] | None:
        """The whole environment one of this agent's processes is started with.

        Args:
          None.

        Returns:
          This process's own, less what a provider hushes and plus what it sets, or None
          where there is nothing to change -- which is inheritance, as it always was.
        """
        added, hushed = self.environment(), self.hushed()
        if not added and not hushed:
            return None
        return {
            name: value for name, value in os.environ.items() if name not in hushed
        } | dict(added)

    def spawned(
        self,
        argv: list[str],
        cwd: str = "",
        home: Home | Housed | None = None,
        virtual: Virtual | None = None,
        **over: Any,
    ) -> Launch:
        """One turn of this agent, as what to actually start (:mod:`hmz.coganchor.launch`).

        Every backend renders its own call and then comes here, so that what a turn is wrapped
        in is decided once: the provider's own arguments are added to the CLI's command line,
        and the whole of it is put under whatever has to supervise it -- which, on a machine
        that can supervise one, is every turn whose sessions Humanize keeps: the CLI's own
        session paths are answered from :attr:`keeps`, and nothing else of its home is.

        A turn that is both anchored and run under a provider is supervised once, not twice: a
        process has one tracer, so the anchor is told which paths to answer rather than being
        wrapped in something that would answer them for it.

        An anchor that drives the CLI already on the target is the other arrangement, and
        almost everything above is turned around by it. The CLI is the target's rather than
        this machine's, so it is not looked for here. The account is the turn's business
        wherever the turn runs, so what a provider sets crosses instead of being kept back,
        and what it hushes is taken off *there* -- where the environment is composed -- rather
        than merely left out of what is sent. And its credential files, which a supervisor
        would answer a path with, are put on the target instead, there being no tracer there
        to answer anything.

        Outermost of all is the fence, for an agent held to one its CLI does not enforce in
        full by itself: the controller's fence around everything else, so that the supervisor
        answering a provider's paths is inside the wall with the CLI it supervises, and the
        wall is put up before anything of the turn has run. What it is told is
        :meth:`natively`'s rest of :meth:`fenced`, with the programs the CLI is made of
        added to read -- the CLI itself, its interpreter, and the install trees of both --
        and that supervisor, where there is one.

        Args:
          argv: The backend's own command for this turn.
          cwd: Where the session it is a turn of works, as the machine it lands on names it,
            or "" for the workspace itself. An anchored turn is told there rather than put
            there: the agent is started in this machine's mirror of that directory, which is
            the anchor's to work out.
          home: The virtual home the process is started in (:meth:`homed`), which its fence
            lets it write, and whose paths a supervisor answers as it answers the real home's;
            None for the user's own.
          virtual: What the virtual home is made of, for a CLI under a harness on another
            machine, whose anchor builds it there around the CLI (:meth:`virtual`); None for
            every skill this agent was given and nothing merged.
          **over: What else it is started with (:meth:`SessionBase._starts`): for a CLI the
            owner starts, what a :class:`~hmz.coganchor.owned.Start` says, the rest being the
            owner's to add; for one started here, `needs` alone.

        Returns:
          The launch: `argv` under what the controller holds it under -- the anchor's cog,
          the provider's paths, the fence -- and under nothing for an agent that is neither
          anchored, fenced, nor run under a provider, and whose sessions stay where its CLI
          keeps them.

        Raises:
          Unfenced: If the agent is fenced, its turns land on another machine, and that
            machine cannot fence the commands run on it.
        """
        from hmz.coganchor import owned
        from hmz.coganchor.fence import WRITE, Holder
        from hmz.coganchor.launch import Launch

        if self._by_owner is not None:
            if isinstance(home, owned.Housed):
                over["home"] = home.id
            settled = dict(self.provider.env) if self.provider is not None else {}
            over.setdefault("placed", self.env_vars)
            return Launch(argv, owned=self._by_owner.start(settled, **over))
        if owned.bound() is not None:
            raise RuntimeError(f"{self._id}: its owner opened no session for it")
        assert not isinstance(home, owned.Housed)  # noqa: S101 -- the owner built none
        needs = owned.Needs.of(over.pop("needs", {}))
        if over:
            raise NotImplementedError(
                f"{self._id}: only an owner starts its CLI with {', '.join(over)}"
            )
        fence = self.fenced()
        if fence is not None and home is not None:
            # Its own virtual home, and none of the agent's others: not one another of its
            # processes runs in, nor one being built for the next.
            fence = fence.granting(write=[home.at])
        if fence is not None:
            # One that lets everything be written has them already, but in what is carved out.
            every = os.sep in fence.write
            fence = fence.granting(
                read=[one for one in needs.read if one not in fence.read],
                write=[
                    one
                    for one in needs.write
                    if one not in fence.write
                    and not (every and fence.level(one) == WRITE)
                ],
                hosts=[one for one in needs.hosts if one not in fence.hosts],
                listen=[one for one in needs.listen if one not in fence.listen],
            )
        if fence is not None and self._config.machine is not None:
            # Held by the anchor rather than around it, on both machines: see `_abroad`.
            launch = Launch.of(
                self._calling(self._wrapped(argv, cwd, fence, home, virtual))
            )
            if fence.open:
                return self._holds_launch(launch, Holder.NONE, fence)
            # As the anchor it was built for drives it: the target's own CLI is fenced there;
            # one run here is walled in here, supervised, and what it runs there fenced there.
            native = launch.cog is not None and launch.cog.get("native") is True
            kind = Holder.FENCE if native else Holder.SUPERVISED
            return self._holds_launch(launch, kind, fence, away=native)
        wrapped = self._wrapped(argv, cwd, home=home, virtual=virtual)
        if fence is None:
            return self._holds_launch(self._calling(wrapped), Holder.NONE, fence)
        rest = self.natively(fence)
        if rest.open:
            kind = Holder.NONE if fence.open else Holder.NATIVE
            return self._holds_launch(self._calling(wrapped), kind, fence)
        from hmz.coganchor import binary, statepaths
        from hmz.coganchor.fence import inside

        _ready(rest)
        read = statepaths.programs(argv[0], rest)
        supervisor = binary.found()
        if (wrapped.cred is not None or wrapped.cog is not None) and supervisor:
            # The supervisor, which is `coganchor` again and is started inside the wall: a
            # fence that reads less than `/` has to let it be read as the CLI's programs are.
            read.append(str(supervisor))
        launch = self._calling(
            inside(
                wrapped, rest.granting(read=read), sandbox=self._config.fence_backend
            )
        )
        return self._holds_launch(launch, Holder.FENCE, fence)

    def _holds_launch(
        self, launch: Launch, kind: Holder, fence: Fence | None, *, away: bool = False
    ) -> Launch:
        """A launch :meth:`spawned` built, carrying what holds its process to the fence.

        The holding (:class:`~hmz.coganchor.holding.Holding`) its turn tells what went up,
        which is what a session's record says holds it wherever a session's turns run in
        that process (:meth:`SessionBase._runs_in`), and nowhere else: a command run once to
        its end beside a session's turns holds no session.

        Args:
          launch: The launch.
          kind: The holder decided on.
          fence: The fence, or None for none.
          away: Whether a fence holding it is put up on the machine its CLI runs on there.

        Returns:
          The launch.
        """
        from hmz.coganchor.holding import Holding
        from hmz.coganchor.launch import Launch

        # A plain command too, which coganchor holds under nothing: still a launch of this
        # agent's, whose holding says that nothing holds it.
        launch = Launch.of(launch)
        launch.holding = Holding(kind, online=fence is None or fence.online, away=away)
        return launch

    def holder(self) -> dict[str, Any] | None:
        """What holds a session of this agent whose turns run in no process, as its record says.

        Of an agent whose driver says its turns work in no environment (`environment = false`
        in its `hmz.toml`: a model called from this process), and so start no process for a
        fence to be put up around (:meth:`SessionBase._runs_in`): nothing for a fence that
        holds nothing, else the agent itself where what it does holds all of it. Of any other
        agent, a session no process of which was said to it is held by what is not known.

        Returns:
          `{kind, limitations}`, or None where that is not known.
        """
        from hmz.coganchor import harnessed
        from hmz.coganchor.fence import Holder

        if self._by_owner is not None:
            return None  # Which its owner knows, and says itself.
        try:
            said = harnessed.find(self.backend)
        except Exception:  # noqa: BLE001 -- no registry: no harness is known to start nothing
            said = None
        if said is None or said.environment:
            return None
        fence = self._config.fence
        if fence is None or fence.open:
            return {"kind": str(Holder.NONE), "limitations": []}
        if self.natively(fence).open:
            return {"kind": str(Holder.NATIVE), "limitations": []}
        return None

    def _calling(self, launch: Launch) -> Launch:
        """A launch, its callbacks answered here where its turn makes any.

        A turn makes them where the flow offers this agent tools it reaches over a bridge,
        has shelved command lines, or has something hung on `PreToolUse` -- which the CLI's own
        hook table, and a Node CLI's preload, are what serve. Such a turn is one of a cog's
        wherever it runs, started with this agent's callbacks handle (:class:`Callbacks`): the
        cog puts `coganchor`, and a program for each command line shelved, first on its PATH,
        and the preload in the variable the backend takes it through -- on the target, for a
        turn of the target's own CLI, through a relay the cog runs there.

        Args:
          launch: The turn, as :meth:`spawned` built it.

        Returns:
          It, with its callbacks where it makes any.
        """
        from hmz.coganchor.agents.hooks import Moment
        from hmz.coganchor.backends import named

        hooked = self._hooks.hooked(Moment.PRE_TOOL_USE)
        bridged = not (self._toolbox.empty() or self.pipes_tools)
        if not (bridged or hooked or not self._shelf.empty()):
            return launch
        profile = named(self.backend)
        preload = profile.preloads if profile is not None and hooked else ""
        return launch.calling(
            self._callbacks.given(clis=self._shelf.names(), preload=preload)
        )

    def _wrapped(
        self,
        argv: list[str],
        cwd: str = "",
        fence: Fence | None = None,
        home: Home | None = None,
        virtual: Virtual | None = None,
    ) -> Launch:
        """:meth:`spawned`, short of the fence: the CLI under its account and its anchor.

        Args:
          argv: The backend's own command for this turn.
          cwd: Where the session works, as :meth:`spawned` takes it.
          fence: What an anchored agent is held to, which its anchor is told to hold it to;
            None for an agent that is not anchored, or not fenced.
          home: The virtual home it is started in, as :meth:`spawned` takes it.
          virtual: What one built by its anchor is made of, as :meth:`spawned` takes it.

        Returns:
          The launch, before a fence is put around it.

        Raises:
          Unfenced: If the anchor cannot hold `fence`.
        """
        from hmz.coganchor import providers
        from hmz.coganchor.backends import elsewhere

        provider = self.provider
        anchor = self.anchor
        # Open here is not open there: the target draws the rules again as its own user, who may
        # be root, and holds what that drawing holds.
        if anchor is not None and fence is not None and not open_everywhere(fence):
            anchor = self._walled(anchor, fence, argv[0])
        native = anchor is not None and anchor.native
        # A command this machine's PATH does not name is run by the path it is installed at
        # instead: a flow started by something with a PATH of its own -- a notebook kernel, a
        # service, the launcher of a runtime platform -- would otherwise fail to start an
        # agent that is installed here. Everything else is spawned exactly as it was written,
        # so a name PATH answers to is still the name that runs, and one nothing answers to
        # still fails saying what could not be found.
        # Not for a turn taken by the target's own CLI: where that is installed is a fact
        # about that machine, and this machine's answer would be a path it has never had.
        if not native and (found := elsewhere(argv[0])) is not None:
            argv = [found, *argv[1:]]
        if provider is not None and provider.args:
            argv = [*argv, *provider.args]
        if anchor is not None and native:
            # The target's own CLI keeps its sessions on the target, where nothing of this
            # machine's reaches: they stay where it keeps them, and the run says so.
            return self._reaching(anchor, provider).command(argv, chdir=cwd)
        swaps = providers.swaps(provider) if provider is not None else ()
        # And the sessions, which a turn keeps in the run's own directory rather than in the
        # CLI's home: answered by the same supervisor, never with a copy.
        kept = self._keeping_swaps()
        if home is not None:
            # A CLI in a virtual home names both through it, past a link the supervisor
            # never sees followed: said again under that home, and answered the same.
            swaps, kept = home.spelled(swaps), home.spelled(kept)
        if anchor is None:
            from hmz.coganchor.providers.redirect import command

            return command(swaps, argv, kept)
        # What the provider hands the agent as variables is the agent's own, and the target
        # is not to be given it: everything the agent exports is inherited by every command
        # it runs there, and a key crossing to another machine is a key on that machine.
        private = tuple(provider.env) if provider is not None else ()
        return self._reaching(anchor, provider, virtual).command(
            argv, swaps=(*swaps, *kept), private=private, chdir=cwd
        )

    def _walled(self, anchor: AnchorConfig, fence: Fence, cli: str) -> AnchorConfig:
        """The anchor, told to hold this agent to its fence -- having asked the target it can.

        Args:
          anchor: What reaches the target.
          fence: What the agent is held to, as :meth:`fenced` widened it.
          cli: The CLI's command, whose programs a CLI supervised here has to be let read.

        Returns:
          The anchor, with its `fence`.

        Raises:
          Unfenced: If the target cannot fence, or the anchor cannot hold this fence.
        """
        from dataclasses import replace

        from hmz.coganchor import statepaths

        self._reached(anchor, fence)
        # What the driver lets the CLI past a wall that it knows the CLI needs -- a port it
        # serves itself on (Kimi's), a sign-in kept outside its home (Cursor's), settings it
        # was written into the system's temporary directory (Qwen's) -- which a wall on
        # either machine needs as the wall here does. Not what the CLI would hold natively:
        # it holds nothing of the commands it runs on another machine (`_abroad`).
        granted = self.natively(fence)
        fence = fence.granting(
            read=() if os.sep in granted.write else granted.read,
            write=() if os.sep in granted.write else granted.write,
            listen=granted.listen,
        )
        if anchor.native:
            # Its rules, its hosts, and the state it keeps: what `fenced` added, which the
            # target keeps under its own home. The roots of this machine's are not the
            # target's, which draws its own again from the rules.
            raw = self._config.fence
            added = [one for one in fence.write if raw is None or one not in raw.write]
            held = replace(fence, read=(), write=tuple(added))
        else:
            _ready(fence)
            held = fence.granting(read=statepaths.programs(cli, fence))
        try:
            return replace(anchor, fence=held)
        except ValueError as refused:
            raise Unfenced(f"{self._id}: {refused}") from refused

    def _reaching(
        self,
        anchor: AnchorConfig,
        provider: Provider | None = None,
        virtual: Virtual | None = None,
    ) -> AnchorConfig:
        """The anchor, plus whatever a turn under it has to be able to reach where it runs.

        Under an anchor driving the target's own CLI it is four things, each of which a mirror
        and a tracer would otherwise have done: the variables a provider's account must not be
        run beside, the credential files that account keeps, and the virtual home a CLI is
        started in (:meth:`homed`) with the flow's skills lodged in it, which the anchor builds
        there.

        Under a harness on another machine it is the CLI's virtual home, which the anchor
        supervising the CLI there builds around it, with links to the flow's skills at the paths
        this machine has them (which must be readable there), and what the driver manages merged
        into it.

        The flow's own callbacks are none of these: the cog of a turn that takes them puts what
        reaches them first on the turn's PATH, wherever it runs it (:meth:`spawned`).

        Args:
          anchor: Where this agent's turns land.
          provider: Which account they run as, or None for the one this machine is signed in
            with -- whose credentials are the CLI's own and are wherever the CLI runs already.
          virtual: What that virtual home is made of, as :meth:`spawned` takes it.

        Returns:
          It, or a copy saying what this turn has to be given.
        """
        from dataclasses import replace

        if anchor.native:
            from hmz.coganchor import homes
            from hmz.coganchor.backends import installing, named

            projects = self._projecting(provider)
            brings = self._bringing(projects)
            profile = named(self.backend)
            # The CLI's virtual home, built on the target as this machine builds one for a
            # CLI it starts (:meth:`homed`). Its conversations stay in it where the account
            # was projected there, which is where they are brought back from.
            home = (
                None
                if profile is None
                else homes.virtual(
                    profile,
                    ((one.name, str(one.at)) for one in self._loads if one.name),
                    private=profile.home_var in dict(projects),
                )
            )
            if home is not None and home.flag:
                # Not for a CLI only a flag moves, whose command line is the target's to write:
                # it runs in its own home there, and without the flow's skills.
                home = None
            return replace(
                anchor,
                hushes=tuple(sorted(self.hushed())),
                projects=projects,
                home=home,
                installs=installing(self.backend),
                brings=brings,
                tells=str(self._telling()) if brings else "",
            )
        from hmz.coganchor.anchor import elsewhere

        if not elsewhere(anchor):
            return anchor
        home = virtual if virtual is not None else self.virtual()
        return anchor if home == anchor.home else replace(anchor, home=home)

    def _bringing(
        self, projects: Sequence[tuple[str, str]]
    ) -> tuple[tuple[str, str], ...]:
        """What a native turn brings back of a home its account moved, before it goes.

        A provider whose credentials are under the backend's own home projects that home into
        the turn's private directory on the target, so the CLI keeps its sessions there too --
        and that directory is taken away as the turn ends, before anything copying from the
        target's own home could find them.

        Args:
          projects: What the turn projects, as :meth:`_projecting` said.

        Returns:
          One `(VARIABLE/PATH, the CLI's directory in kept)` per directory the backend logs a
          session under -- never a file every session shares, which the turn's own home holds
          only this turn's part of -- for a turn projecting its home whose sessions are copied
          here; nothing otherwise.
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.tailing import roots

        profile = named(self.backend)
        if profile is None or profile.home_var not in dict(projects):
            return ()
        tail = self._tails()
        kept = self.kept()
        if tail is None or kept is None:
            return ()
        return tuple((f"{profile.home_var}/{one}", str(kept)) for one in roots(profile))

    def _projecting(self, provider: Provider | None) -> tuple[tuple[str, str], ...]:
        """The credential files this turn's account keeps, and what to call each on the target.

        A turn under a provider reads its account out of that provider's own copies of the
        CLI's credential files. Under a supervisor the paths are answered one syscall at a
        time and nothing moves; there is no tracer on the target, so the only way a CLI there
        reads them is to be pointed at them by a variable -- and the only variables that will
        do are the ones that move *the backend's own* directories, which is what
        :meth:`hmz.coganchor.backends.Profile.credentials` already writes each root down under.

        Which is why the third root does not cross. A credential the CLI reads at `~/...` can
        only be pointed at by replacing `HOME`, and a replaced home is not a projected account:
        it is a different machine. The target's git identity, its ssh keys, its caches and the
        CLI's own sessions all live under that name, and a turn given a near-empty directory
        instead is a turn whose commands behave nothing like the target's -- and whose next
        turn cannot resume the conversation this one opened, the transcript having gone with
        the directory. So those are left where they are.

        An account that sets no variables is refused in two cases: it keeps a credential under
        a root that is not projected (the third, or a home no variable names outright), even
        where its other roots are; or it keeps files, and none of them is under a projected
        root. A credential is what :meth:`~hmz.coganchor.backends.Profile.credentials` names --
        a file at one of those paths, or one inside a directory one of them names -- and a lock
        or any other file beside them is not one. A file that
        :attr:`~hmz.coganchor.backends.Profile.outside` places under `~` only while the home is
        not moved, such as Claude Code's `~/.claude.json`, does not count when the turn
        projects that home, inside which the profile places it instead.

        Args:
          provider: Which account the turn runs as, or None for the one this machine is signed
            in with -- whose credentials are the CLI's own, wherever that CLI runs.

        Returns:
          One `(variable, the directory on this machine)` pair per root that has anything in it
          and a variable that moves it. Nothing at all for an account that is only variables --
          which is every key and every gateway, and which is why most turns project nothing.

        Raises:
          ValueError: In either of the two cases above. Raised as the turn's command is built,
            so the CLI never starts on the target under such an account; placing the turn may
            already have asked the target things, such as whether the CLI is installed there.
        """
        from hmz.coganchor import providers
        from hmz.coganchor.backends import named

        if provider is None or not provider.name:
            return ()
        profile = named(self.backend)
        if profile is None:
            return ()
        root = providers.at(provider)
        moves = {
            # Where the backend keeps its own state, which its own variable moves -- but only
            # where that variable names the directory outright: one that names a parent with
            # the backend's directory inside it would land these a level out of place.
            "home": "" if profile.home_in else profile.home_var,
            # Where every program that follows it keeps its configuration, which is a
            # directory of the backend's inside a directory one variable moves.
            "config": "XDG_CONFIG_HOME",
            # And the user's own home, which nothing but `HOME` moves -- see above.
            "user": "",
        }
        filled = [
            under
            for under in moves
            if any(path.is_file() for path in (root / under).rglob("*"))
        ]
        held = tuple((moves[one], str(root / one)) for one in filled if moves[one])
        left = [str(root / one) for one in filled if not moves[one]]
        # Placed inside the home projected above, as the profile says: see above.
        inside = (
            {f"user/{beside}" for _, beside in profile.outside}
            if profile.home_var in dict(held)
            else set[str]()
        )
        stranded = [
            str(root / name)
            for _, name in profile.credentials()
            if not moves[name.partition("/")[0]]
            and name not in inside
            and (
                (root / name).is_file()
                or any(path.is_file() for path in (root / name).rglob("*"))
            )
        ]
        if not provider.env and (stranded or (left and not held)):
            raise ValueError(
                f"{self.backend}: not started on another machine under the {provider.name} "
                f"account: Humanize does not carry {', '.join(stranded or left)} to that "
                "machine; the runtimes guide says when an account made with the `key` sign-in "
                "method can be used instead"
            )
        return held

    @property
    def sessions(self) -> list[SessionBase]:
        """The sessions opened on this agent and still held by someone, oldest first.

        Held weakly, so a flow that opens a session per turn -- a Ralph loop runs for days --
        does not grow an agent by one session a turn for as long as it runs.
        """
        with self._holding:
            held = list(self._sessions.values())
        return [session for ref in held if (session := ref()) is not None]

    def stop(self) -> None:
        """Has this agent take no further turn, and ends the one it is taking.

        A turn is where a flow spends its time -- a model can think for minutes -- so a stop
        that waited for one would not read as a stop. What the turn was doing is left where
        it got to; what ends is the agent's part in it.

        And whatever is standing in for it, since a turn of this agent's may be being taken
        there: an agent stopped whose stand-in went on thinking would be a run ended by hand
        that did not end.
        """
        self._stopped = True
        for session in self.sessions:
            session._waking.set()
            session.close()
        with self._starting:
            stood_in = list(self._stand_ins.values())
        for one in stood_in:
            one.stop()
        # And the directories made for its processes, which have none left to serve: an agent
        # stopped is an agent ended, and one held to the end of a process that leaves without
        # unwinding is one no collector ever gets to.
        for sweep in list(self._sweeping):
            sweep()
        self._toolbox.close()
        self._shelf.close()
        self._callbacks.close()

    def watch(
        self, listener: Callable[[AgentBase, SessionBase | None, Event], None]
    ) -> None:
        """Has everything this agent's turns say reach `listener` as they say it.

        Args:
          listener: What to tell, as this agent, the conversation that said it, and the thing
            said. The conversation is None for something the agent said rather than one of
            them -- a question put by a server that serves every session of it at once.
        """
        with self._holding:
            self._watchers.append(listener)

    def _errors(self) -> Callable[[IO[str]], Iterator[str]]:
        """How the stderr of a process it starts now is read, by one that holds it.

        Bound to nothing of the agent's but who is told: what reads it lasts as long as the
        process, which is no reason for the agent to.
        """
        return functools.partial(stderr.read, told=self.errors_to)

    @property
    def watched(self) -> bool:
        """Whether anything is being told what this agent's turns say.

        Whatever is watching owns the screen -- it is already drawing this agent's own lines
        onto it -- so a line of Humanize's own goes on the terminal only where nothing is.
        The drivers ask this of themselves when they step a rung down mid-turn; asked here
        as well so that whoever settled a flow onto this agent can ask it without reaching
        through the class to the list.

        Returns:
          Whether anybody is listening.
        """
        with self._holding:
            return bool(self._watchers)

    def _hold(self, session: SessionBase) -> None:
        """Files a session as this agent's, weakly, as the session opens.

        Weakly, so that a flow which drops a session per turn does not grow the agent by one
        a turn; filed under a number of its own, so that dropping one of ten thousand costs
        the same as dropping one of two.

        Args:
          session: The session, which has just been made for this agent.
        """
        with self._holding:
            self._holds += 1
            at = self._holds
            self._sessions[at] = weakref.ref(session, lambda _gone: self._forget(at))

    def _forget(self, at: int) -> None:
        """Drops a session that has been collected, whoever else has dropped it already.

        Called from wherever the collector happens to be -- a turn's own thread as a flow
        lets a session go, or the interpreter on its way out, or a line of this class that
        was itself holding the lock, which is why the lock is re-entrant. A place that no
        longer holds it is a place with nothing to do here, and raising out of a finalizer
        only puts an `Exception ignored in:` on the terminal a flow is being watched from.

        Args:
          at: What the session was filed under.
        """
        with self._holding:
            self._sessions.pop(at, None)

    def _opens(self, session: str) -> None:
        """Writes down a session this agent has just opened, from the turn that opened it.

        Args:
          session: The backend's id for it.
        """
        with self._holding:
            self._opened.append(session)
        if (tail := self._tails()) is not None:
            tail.follow(session)

    def _closes(self, session: str, *, wait: bool = True) -> None:
        """Copies the whole of a session it logged on another machine here, as it closes.

        Args:
          session: The backend's id for it.
          wait: Whether to wait for the copy, which a session closed under a turn still
            running, or let go of without closing, leaves to a thread instead.
        """
        if self._tail is not None:
            self._tail.forget(session, wait=wait)

    def _heard(self, event: Event, session: SessionBase | None = None) -> None:
        """Tells everyone watching what a turn of this agent just said.

        A watcher that raises is a watcher's own problem: a flow must not fail because
        something looking at it did. Told from a copy of the list rather than from the list,
        since a turn saying something is a turn on some other thread than the one hanging a
        watcher on the agent.

        Swallowed and reported, not swallowed alone. One draw that raised is one thing the
        agent said that nobody will ever see, and an interface whose tool rows all went that
        way reads as a turn sitting there doing nothing -- which is a hang to whoever is
        watching it and leaves no trace at all to whoever is asked about it afterwards. Once
        per kind per agent, since a watcher that fails on one event fails on every one of
        them and a report per event would be the same fault a thousand times. What is said is
        which kind was lost and what failed, never what was said: the failure is ours to hear
        about and the turn's words are not.

        Args:
          event: What was said.
          session: Which conversation said it, or None for something the agent said rather
            than one of them.
        """
        if not self._watchers:
            return
        with self._holding:
            watching = tuple(self._watchers)
        for listener in watching:
            try:
                listener(self, session, event)
            except Exception:  # noqa: BLE001, S112 -- a watcher fails on its own account
                continue

    def _answering(self) -> AgentBase:
        """The agent whose `ask` answers what a turn of this one stops to ask.

        Returns:
          The agent this one takes turns for, for a stand-in whose agent is still held, and
          otherwise this one. Asked each time rather than kept, since `ask` is set on that
          agent whenever its flow sets it, which may be after a stand-in was made.
        """
        return (self._stands_for() if self._stands_for is not None else None) or self

    def asked(self, question: Question) -> str | None:
        """Puts something a turn stopped to ask to whoever is driving this agent.

        Called from the turn's own thread, which waits here: an agent that has asked has
        stopped working until it is answered.

        Args:
          question: What the agent wants to know.

        Returns:
          The answer, or None when there is nobody to ask -- a flow run from the command
          line, or an interface told its user is away. The backend is then told that nobody
          answered rather than left waiting, since a turn waiting on an answer that is not
          coming is a flow that has stopped.
        """
        stood_for = self._answering()
        if stood_for is not self:
            # A stand-in's turn is that agent's turn, so the question is that agent's: heard
            # as its own, told to its hooks and put to whoever answers for it now. The clocks
            # stopped here are this agent's, since it is this one's CLI that is kept waiting.
            with held(self):
                return stood_for.asked(question)
        self._heard(Event(kind="asks", text=question.text))
        # An agent that has stopped to ask is an agent that wants a person, which is the one
        # thing a flow running unattended has to be able to hear about.
        self._hooks.fire(
            Occasion(moment=Moment.NOTIFICATION, agent=self._id, said=question.text)
        )
        if self.ask is None:
            return None
        # And every clock of this agent stops while the person thinks. A turn that has asked
        # is a turn its backend owes nothing: the CLI is sitting there with nothing being
        # asked of it, and counting that as silence would have a watchdog kill a healthy
        # agent for the time somebody took over a permission prompt.
        try:
            with held(self):
                return self.ask(question)
        except Exception:  # noqa: BLE001 -- whatever was asked failed, and the turn goes on
            return None

    def prompted(self) -> str | None:
        """Waits for the next thing to say to this agent, for a flow that is a conversation.

        Called between turns, from the thread the flow runs on -- which waits here, there
        being nothing for a flow to do until it has been told something.

        Returns:
          What was said, or None once there will be nothing more: a flow driven from the
          command line, where nobody is at a prompt, or an interface that has gone. A flow
          that is a conversation then has had its conversation, and returns.

        Raises:
          Stopped: If the agent was told to take no further turn while this was waiting. A
            run ended by hand is written down as ended by hand, and answering with None here
            would write it down as one that finished.
        """
        said = None
        if self.prompting is not None:
            try:
                said = self.prompting()
            except Exception:  # noqa: BLE001 -- whoever was asked failed, and the flow ends
                said = None
        if self._stopped:
            raise Stopped(f"{self._id} was stopped")
        return said

    @overload
    def __call__(
        self,
        prompt: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str: ...

    @overload
    def __call__[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T],
        cwd: str | os.PathLike[str] | None = None,
    ) -> T | None: ...

    def __call__[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str | T | None:
        """Runs one turn in a session of its own, and keeps nothing.

        Which is the shape a Ralph loop is made of: the agent starts from the task and the
        repository, every turn, with none of the last one in context. A flow whose turns are
        to remember each other holds the session :meth:`new` gives it instead.

        Args:
          prompt: The input prompt for the turn.
          suppress: Whether a turn that fails answers with nothing, as for
            :meth:`SessionBase.__call__`.
          schema: The shape to answer in, as for :meth:`SessionBase.__call__` -- which is
            what a flow asking one agent a question rather than setting it to work wants:
            `agents.reviewer(asked, schema=Review).done` is the review read as a decision.
          cwd: Where the turn works, or None for wherever the flow is. One agent given a
            directory apiece is one agent working in several places at once, which is what a
            flow with a worktree per task is doing.

        Returns:
          What the agent answered, stripped, or the model it was asked for.
        """
        opened = self.new(cwd)
        if schema is None:
            return opened(prompt, suppress=suppress)
        return opened(prompt, suppress=suppress, schema=schema)

    def pursue(
        self,
        objective: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str:
        """Runs a goal in a session of its own, and keeps nothing.

        Args:
          objective: What the agent is to have achieved before it stops.
          suppress: Whether a goal that fails answers with nothing, as for
            :meth:`SessionBase.pursue`.
          cwd: Where it works, as for :meth:`__call__`.

        Returns:
          What the agent answered once it stopped, stripped.
        """
        return self.new(cwd).pursue(objective, suppress=suppress)

    @overload
    async def aturn(
        self,
        prompt: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str: ...

    @overload
    async def aturn[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T],
        cwd: str | os.PathLike[str] | None = None,
    ) -> T | None: ...

    async def aturn[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str | T | None:
        """The same turn as :meth:`__call__`, awaited: `await agent.aturn(prompt)`.

        A session of its own and nothing kept, as calling the agent is -- run on a thread of
        its own, so that a flow written as `async def run` can have as many of these going as
        it likes without any one of them holding up the rest.

        Args:
          prompt: The input prompt for the turn.
          suppress: Whether a turn that fails answers with nothing, as for :meth:`__call__`.
          schema: The shape to answer in, as for :meth:`__call__`.
          cwd: Where the turn works, as for :meth:`__call__` -- which is what makes many at
            once many places at once.

        Returns:
          What :meth:`__call__` would have answered with.
        """
        opened = self.new(cwd)
        if schema is None:
            return await opened.aturn(prompt, suppress=suppress)
        return await opened.aturn(prompt, suppress=suppress, schema=schema)

    async def apursue(
        self,
        objective: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str:
        """The same goal as :meth:`pursue`, awaited: `await agent.apursue(objective)`.

        Args:
          objective: What the agent is to have achieved before it stops.
          suppress: Whether a goal that fails answers with nothing, as for :meth:`pursue`.
          cwd: Where it works, as for :meth:`__call__`.

        Returns:
          What :meth:`pursue` would have answered with.
        """
        return await self.new(cwd).apursue(objective, suppress=suppress)

    def batch_new(
        self, count: int, cwd: str | os.PathLike[str] | None = None
    ) -> list[SessionBase]:
        """Opens as many sessions as it is asked for, at once.

        Sessions cost nothing until a turn lands in one -- a session is a conversation that
        has not started, and the backend has not been told it exists -- so this is a list to
        hand to whatever runs the turns, however long a list it is. Which is the shape a
        fan-out has: ten thousand conversations, each of which will remember its own.

        Args:
          count: How many to open. None at all for a count of nothing or less.
          cwd: The directory they all work in, or None for the one the flow is running in. A
            session per directory is `[agent.new(one) for one in directories]` instead.

        Returns:
          The sessions, in the order they were opened, which is the order the agent has them.
        """
        return [self.new(cwd) for _ in range(max(count, 0))]

    @overload
    def batch(
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[str]: ...

    @overload
    def batch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T],
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[T | None]: ...

    def batch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[Any]:
        """Runs many turns at once, each in a session of its own, and keeps none of them.

        :meth:`__call__` as many times over as there are prompts, all of them going at the
        same time: a fan-out where each turn starts from the task and the repository with none
        of the others in context. What comes back is in the order it was asked for, whichever
        turn landed first.

        A turn is a coding agent and everything it starts, so how many to have going at once
        is a question about the machine rather than about this library: `at_once` is where a
        flow says, and a flow that says nothing gets the fan-out it asked for.

        Args:
          prompts: What to ask, one turn apiece.
          suppress: Whether a turn that fails answers with nothing, as for :meth:`__call__`.
            A batch that does not suppress raises the first failure once every turn of it has
            landed: a turn already running cannot be taken back.
          schema: The shape to answer in, as for :meth:`__call__`.
          at_once: How many turns to have running at a time, or 0 for all of them.
          cwd: Where every turn of it works, or None for wherever the flow is. A batch across
            directories is a session apiece -- `agent.new(one)` -- gathered.

        Returns:
          One answer per prompt, in the order the prompts were given.

        Raises:
          subprocess.CalledProcessError: If a turn failed and `suppress` is not set.
          Stopped: If the agent has been told to take no further turn.
        """
        asked = list(prompts)
        if not asked:
            return []

        def one(prompt: str) -> Any:
            if schema is None:
                return self(prompt, suppress=suppress, cwd=cwd)
            return self(prompt, suppress=suppress, schema=schema, cwd=cwd)

        # Sized to the batch rather than kept between them: a fan-out is over when its
        # answers are in, and the threads it took go with it. Submitted and waited on whole
        # rather than mapped: a map that meets a failure cancels every turn no thread has
        # picked up yet, which on a loaded machine is a turn of the batch that never ran.
        with ThreadPoolExecutor(
            max_workers=_at_once(at_once, len(asked)),
            thread_name_prefix=f"{self.id}-at",
        ) as crowd:
            landing = [crowd.submit(one, prompt) for prompt in asked]
        return [turn.result() for turn in landing]

    @overload
    async def abatch(
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[str]: ...

    @overload
    async def abatch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T],
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[T | None]: ...

    async def abatch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[Any]:
        """The same batch as :meth:`batch`, awaited: `await agent.abatch(prompts)`.

        Args:
          prompts: What to ask, one turn apiece.
          suppress: Whether a turn that fails answers with nothing, as for :meth:`batch`.
          schema: The shape to answer in, as for :meth:`__call__`.
          at_once: How many turns to have running at a time, or 0 for all of them.
          cwd: Where every turn of it works, as for :meth:`batch`.

        Returns:
          One answer per prompt, in the order the prompts were given.

        Raises:
          subprocess.CalledProcessError: If a turn failed and `suppress` is not set, once
            every turn of the batch has landed, as for :meth:`batch`.
        """
        import asyncio

        asked = list(prompts)
        if not asked:
            return []
        gate = asyncio.Semaphore(_at_once(at_once, len(asked)))

        async def one(prompt: str) -> Any:
            async with gate:
                if schema is None:
                    return await self.aturn(prompt, suppress=suppress, cwd=cwd)
                return await self.aturn(
                    prompt, suppress=suppress, schema=schema, cwd=cwd
                )

        # Gathered whatever any of them did, and only then raised: a batch that let the first
        # failure out from under the others would leave those others running with nobody
        # waiting for them, which is a turn nothing will ever read and a thread nothing joins.
        answered = await asyncio.gather(
            *(one(prompt) for prompt in asked), return_exceptions=True
        )
        for said in answered:
            if isinstance(said, BaseException):
                raise said
        return list(answered)

    def recall(
        self,
        session_id: str,
        kept: str | os.PathLike[str],
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        """A conversation kept somewhere else, as a session of this agent to be forked.

        Somewhere else being an earlier run's `sessions/<cli>/`, or a copy of one: a
        conversation outlives the run that held it, and :meth:`SessionBase.fork` of what this
        answers carries it on here. Its files are copied into :meth:`kept`, where they sit
        in `kept`, as that fork takes its first turn -- once the run driving this agent has
        settled where that is -- and the ones they were copied from are left as they were.
        That turn refuses it, with RuntimeError and before anything is copied, where another
        copy of one of them is kept there already: nothing kept there is ever replaced.

        Args:
          session_id: What the CLI calls the conversation.
          kept: Where it is kept, laid out as the CLI lays out its home.
          cwd: The directory a fork of it is to work in, or None for the one the flow is
            running in.

        Returns:
          A session holding the conversation, which takes no turn of its own.

        Raises:
          NotImplementedError: If this backend has no fork to carry a conversation on with.
          RuntimeError: If nothing under `kept` is the conversation, or `kept` is a link.
        """
        from pathlib import Path

        held = self.new(cwd)
        if not held.forks:
            held.close()
            raise NotImplementedError(
                f"{self.backend} has no way of carrying a conversation into a second one"
            )
        source = Path(kept)
        if source.is_symlink():
            # Never followed: what it leads to is walked for the conversation's files, and a
            # link an agent of an earlier run left there is no different from one the user made.
            held.close()
            raise RuntimeError(
                f"{self.backend}: conversation {session_id} is kept at {source}, "
                "which is a link"
            )
        if not _naming(source, session_id):
            held.close()
            raise RuntimeError(
                f"{self.backend}: no conversation {session_id} under {source}"
            )
        held._id = session_id
        held._recalled_from = source
        return held

    def resume(
        self,
        session_id: str,
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        """A conversation this agent's run had in a process that is gone, taken up in place.

        Kept where this agent keeps its own, on whichever machine that is, and driven by
        nothing else any more: its next turn resumes it by its id, as every turn after the
        first does. What another run kept is :meth:`recall`'s.

        Args:
          session_id: What the CLI calls the conversation, which the run has written down.
          cwd: The directory it works in, or None for the one the flow is running in.

        Returns:
          A session of the conversation.

        Raises:
          RuntimeError: If this agent's CLI is known to keep its sessions on this machine and
            it is not among them. Of any other only the CLI can say.
        """
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        there = afar(self._config.machine) or (
            self.runs is not None and self.runs.where != "here"
        )
        if profile is not None and profile.sessions and not there:
            at = self.kept()
            if at is not None and not self.has(at, session_id):
                raise RuntimeError(
                    f"{self.backend}: no conversation {session_id} under {at}"
                )
        held = self.new(cwd)
        held._id = session_id
        held._taken_up = True
        return held

    @classmethod
    def has(cls, at: Path, session_id: str) -> bool:
        """Whether a CLI's kept sessions hold a conversation, which most name a file for.

        Args:
          at: Where they are, laid out as the CLI lays out its home.
          session_id: What the CLI calls the conversation.
        """
        return bool(_naming(at, session_id))

    @abstractmethod
    def new(self, cwd: str | os.PathLike[str] | None = None) -> SessionBase:
        """Opens a new session, which stays unopened with the backend until its first turn.

        Args:
          cwd: The directory the conversation works in, or None for the one the flow is
            running in. It is a session's setting rather than a turn's because that is what
            it is to these backends: a conversation is rooted at a directory. Which is what
            makes a session per directory the way to work in several at once::

                held = [agent.new(worktree) for worktree in worktrees]
                await asyncio.gather(*(one.aturn(task) for one in held))

        Returns:
          A session with no history yet.
        """
