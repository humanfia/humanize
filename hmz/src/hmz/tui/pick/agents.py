"""What each agent role of a flow runs, and the sheets it is chosen on.

The line an agent is said in, above the prompt and under the monitor; the one agent a role opens on
where nothing was remembered for it; and its sheet (:class:`Agent`), whose rows open the lists its
CLI, its account and its model are picked from.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, NamedTuple, cast

from rich.markup import escape
from textual import on, work
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.model.accounts import SWARM
from hmz.model.accounts import written as effort_written
from hmz.model.agents import Runs, parted
from hmz.tui.dropdown import Value
from hmz.words import t

from .accounts import (
    _CLI,
    _LOCAL,
    _accounting,
    _asked_models,
    _drives,
    _sets,
    asks,
    catalogued,
    kept,
    made,
)
from .calls import _INSTALLS, _READY, _UNINSTALLED, _UNREACHED, LOCAL_DAEMON
from .form import Drafts
from .marks import _DOT, _DROPS, _NO, _OPENS, _YES, Drop, _chip, bad, switched
from .sheet import Key, Picks

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from textual.app import App

    from hmz.model.accounts import Model
    from hmz.model.flows import AgentRole

    from .accounts import Kept
    from .sheet import Action

__all__ = [
    "_EFFORT",
    "Accounts",
    "Agent",
    "Catalogue",
    "Clis",
    "Held",
    "adding",
    "called",
    "complete",
    "opens_on",
    "reads",
    "serves",
    "settled",
]


def called(roles: Sequence[str], at: int) -> str:
    """What to call the agent being configured, which every step of configuring it says.

    In one place because it is said in three, and an agent that read as two different things
    between one step and the next would be two.

    Args:
      roles: The agent roles the flow declares, in the order it declares them.
      at: Which of them is being asked about, counting from zero.

    Returns:
      The role, which is what the flow calls it.
    """
    return (
        roles[at]
        if at < len(roles)
        else t("agent {at} of {total}", at=at + 1, total=len(roles))
    )


class Held(NamedTuple):
    """What one agent of a running flow is holding, and whether it is the one being read.

    Attributes:
      many: How many conversations it has open, which is none for an agent that has opened
        none and for every agent of a flow that is not running.
      reading: Whether this agent's transcript is the one on the screen. All of its
        conversations are that one transcript, so this is a yes or a no rather than which of
        them: an agent is what is stepped onto, and a loop that opens one conversation a
        turn runs them all down the same screen.
      unread: Whether it has said something since it was last looked at.
      working: Whether any of its conversations has a turn open. Which is the first thing
        somebody looks for with several agents going at once -- who is thinking and who has
        stopped -- and the only one of these that changes by itself.
    """

    many: int = 0
    reading: bool = False
    unread: bool = False
    working: bool = False


#: What says an agent is working and what says it is not. A filled circle and a hollow one:
#: the same two marks the sheets use for what is in force and what is not, and the one thing
#: on this line that moves on its own.
_WORKING, _IDLE = "●", "○"


def _holds(held: Held) -> str:
    """What one agent's conversations say about themselves beside what it runs.

    Args:
      held: What it is holding.

    Returns:
      Whether it is working, how many conversations it has, `reading` for the one whose
      transcript is on the screen and `unread` for one that has said something since it was
      last looked at. Nothing at all for an agent holding none, which is every agent of a
      flow that is not running.
    """
    if not held.many:
        return ""
    said = f"{_WORKING if held.working else _IDLE} {held.many}"
    if held.reading:
        return f"{said}{_DOT}{t('reading')}"
    return f"{said}{_DOT}{t('unread')}" if held.unread else said


def reads(
    named: tuple[str, ...], runs: Sequence[Runs], holding: Sequence[Held] = ()
) -> list[str]:
    """One line per agent role a flow declares: what it runs, and what it is holding.

    In one place because it is read in two -- above the prompt while a flow runs, and under
    the monitor before any agent has worked -- and an agent that read as two
    different things in them would be two. What it is holding is only asked for above the
    prompt, that being where a conversation is read and said to; the sheet asks for the same
    line without it, and it says nothing there.

    Args:
      named: What each of them is called: its agent's name and the role it fills once a
        run has said it, and the role alone before.
      runs: What each of them runs.
      holding: The conversations each of them has open, in the same order, or nothing at all
        for a flow that is not running -- which holds none.

    Returns:
      One line apiece, in the order the flow takes them.
    """
    return [
        _DOT.join(
            escape(part)
            for part in (
                named[at] if at < len(named) else "",
                one.spec,
                # The account it runs as, where it is not the one this machine is already
                # signed in as -- which is the line saying nothing new.
                one.provider,
                _holds(holding[at]) if at < len(holding) else "",
            )
            if part
        )
        for at, one in enumerate(runs)
    ]


def serves(backend: str, role: AgentRole | None) -> bool:
    """Whether one CLI could fill an agent role, as a run of the flow would ask it.

    As the daemon said: it names, for each role, the CLIs installed there that could. One not
    installed yet is held only to the harness the role names, which is all that can be said
    of a CLI that is not there to ask.

    Args:
      backend: The CLI.
      role: What the flow declared of the role, or None for an agent that is no flow's --
        either end of a fallback step, which a flow says nothing about.

    Returns:
      False for a CLI that is not the harness the role names, or that cannot do what the
      role declares it must; True otherwise.
    """
    if role is None or backend in role.clis:
        return True
    return backend in _UNINSTALLED and role.harness in ("", backend)


def adding(backend: str) -> str:
    """The line that installs a CLI whose extra is missing, as the daemon last said it.

    Args:
      backend: The CLI.

    Returns:
      What is missing and the command that adds it, or "" for a CLI it said nothing of.
    """
    return _INSTALLS.get(backend, "")


def opens_on(
    agents: Mapping[str, tuple[Model, ...]], role: AgentRole | None = None
) -> list[Runs]:
    """The one agent to fall back on where nothing has been remembered for a role.

    The first backend installed here that has said what it runs, can be opened without
    further setup and could fill the role, at the first model it named -- which is that CLI's
    own idea of what it runs by default, and the only idea of it worth having. Nothing is
    written down here: a model named in this file would be a model this file was right about
    on the day it was written.

    Args:
      agents: The backends there are, and what each of them says it runs, as
        :func:`hmz.tui.pick.calls.agents_here` answered them -- which is also what says
        which of them may be opened without further setup.
      role: What the flow declared of the role, or None for any.

    Returns:
      The one agent, or nothing at all where no backend here has both said what it runs and
      can be opened without further setup.
    """
    for backend, found in agents.items():
        if found and serves(backend, role) and _READY.get(backend, False):
            # Not the hardest effort, which is where the cursor starts: that is the one to
            # reach for, and this is the one to spend before anybody has asked for anything.
            # `high` where the model takes it, which is nearly always -- and the least it
            # does take otherwise, since a model that is offered at three efforts and run at
            # a fourth is a turn its backend refuses before it starts.
            one = found[0]
            # And no effort at all for a model that takes none, which is what a backend
            # whose models carry their own effort in their names says of the rest of them.
            effort = "high" if "high" in one.efforts else ""
            if not effort and one.efforts:
                effort = one.efforts[-1]
            return [Runs(f"{backend}/{one.name}:{effort_written(effort)}")]
    return []


def settled(
    runs: Mapping[str, Runs],
    roles: Sequence[AgentRole],
    agents: Mapping[str, tuple[Model, ...]] | None = None,
) -> dict[str, Runs]:
    """One agent per role a flow declares, out of whatever was remembered for it.

    A flow that has grown a role since it was last run here is a flow with a role nothing was
    remembered for, and one that has lost one is a flow with an agent nobody will drive.
    Neither is a reason to start over: what is there is kept, and what is missing falls back
    on the agent the interface opens talking to, where one here could fill that role.

    Args:
      runs: What was remembered, by role.
      roles: What the flow declares now.
      agents: The backends there are, for a role nothing was remembered for, or None where
        there is nothing to fall back on -- which leaves such a role unanswered.

    Returns:
      One agent per role that has one, by role, in the order the flow declares them.
    """
    held: dict[str, Runs] = {}
    for role in roles:
        one = runs.get(role.name)
        if one is None and agents is not None:
            spare = opens_on(agents, role)
            one = spare[0] if spare else None
        if one is not None:
            held[role.name] = one
    return held


def complete(runs: Runs) -> bool:
    """Whether one agent has been answered at all, which is a CLI and a model of that CLI.

    Args:
      runs: The agent.

    Returns:
      True if there is something to run it on.
    """
    return bool(_cli(runs) and _model(runs))


def _cli(runs: Runs) -> str:
    """Which backend one agent of the menu is driven by, out of what it was set up as.

    Args:
      runs: The agent.

    Returns:
      The CLI, or "" for an agent nobody has answered yet.
    """
    return runs.spec.partition("/")[0]


def _model(runs: Runs) -> str:
    """What one agent of the menu runs, out of the `cli/model:effort` it was set up as.

    Read from both ends, as :func:`hmz.model.agents.read_back` reads the same word: a model
    may hold slashes and colons of its own, while a CLI and an effort never do.

    Args:
      runs: The agent.

    Returns:
      The model, or "" for an agent nobody has answered yet.
    """
    return parted(runs.spec.partition("/")[2])[0]


#: The rows the sheet is made of, by the id each is put up under. In the order they are asked,
#: which is the order of what depends on what: the CLI settles which accounts and which models
#: there are, and the account settles which models that CLI will name.
_ACCOUNT = "provider"
_MODEL = "model"
_EFFORT = "effort"
_SWARM = "swarm"

#: Which of them have their values dropped under them rather than being opened. One is a
#: switch -- whether the turn runs as a fleet -- and it is a thing about the model rather than
#: about what the agent is allowed.
_DROPPED = (_EFFORT, _SWARM)


class Agent(Drafts[Runs]):
    """Everything one agent is, on one sheet, each row opened or picked from under it.

    An agent is a CLI, an account, and a model at an effort -- the word `-a` takes after the
    role -- and nothing else. What it may do, what it is capable of and the skills it carries
    are the flow's, declared where the flow declares the role this agent fills; where its work
    lands is the environment the flow opens its session in. A row offering to set any of
    those would be a second answer to a question already settled.

    The order the rows go in is still the order of what depends on what: the CLI settles which
    accounts there are to choose from and which models that CLI will name, and the account
    settles which of them it may name. Changing the CLI therefore lets go of the model, which
    belonged to the CLI before it.
    """

    def __init__(
        self,
        named: str,
        runs: Runs,
        agents: dict[str, tuple[Model, ...]],
        *,
        role: AgentRole | None = None,
        unavailable: frozenset[str] = frozenset(),
    ) -> None:
        """Initializes the sheet on what the agent is now.

        Args:
          named: The role being set up, which the question at the top says.
          runs: What it is now, which every row reads back.
          agents: The backends offered here, and what each of them says it runs.
          role: What the flow declared of the role, which is what rules a CLI out, or None
            for an agent that is no flow's.
          unavailable: The optional backends that still need installing.
        """
        super().__init__()
        self._named = named
        self._agents = dict(agents)
        self._unavailable = unavailable
        self._role = role
        cli, _, rest = runs.spec.partition("/")
        model, effort = parted(rest)
        # Said outright, all of them: each is read where it is set -- what a CLI runs is
        # looked up as the CLI that is chosen now -- so what they are has to be settled
        # without reading what reads them.
        self._cli: str = cli
        self._model: str = model
        # `swarm` in front of the effort is how a fleet is written down, so it comes off again
        # before the effort is looked for among the ones the model takes.
        self._swarm: bool = effort.startswith(SWARM)
        self._effort: str = effort.removeprefix(SWARM)
        self._provider: str = runs.provider
        #: What the chosen CLI says it runs as the chosen account, read once per pair: this
        #: is redrawn each time the cursor moves, and reading it is reading a file.
        self._catalogue: tuple[Model, ...] | None = None
        self._read_for: tuple[str, str] = ("", "")
        #: What this machine's daemon says each account of each CLI runs, and when it was
        #: asked: read once the sheet is up, and again whenever an account is asked.
        self._offers: dict[tuple[str, str], tuple[tuple[Model, ...], str]] = {}
        #: What became of asking a CLI what it runs, said under the rows rather than raised
        #: at whoever opened the sheet.
        self._said = ""

    def on_mount(self) -> None:
        """Asks, and then what each account runs, which the model row reads."""
        super().on_mount()
        self._reads_offers()

    @work
    async def _reads_offers(self) -> None:
        """Reads what each account of each CLI runs, off the event loop, and draws it."""
        import asyncio

        self._offers = await asyncio.to_thread(catalogued)
        self._catalogue, self._read_for = None, ("", "")
        self._fill()

    def _ask(self) -> None:
        """Says whose agent this is, and what setting it up settles."""
        self.query_one("#asked", Label).update(
            t("Set up {name}", name=escape(self._named))
        )
        self.query_one("#about", Label).update(
            t("Set up this agent: its CLI, account, model and reasoning effort.")
        )
        self._fill()

    def _rows(self) -> list[tuple[str, str, str]]:
        """Every row this agent is made of: its id, what it is now, and what it means.

        Returns:
          One `(id, what it is set to, the line about it)` apiece, in the order they are
          asked. The fleet row only for a model that runs a turn as one.
        """
        rows: list[tuple[str, str, str]] = [
            (_CLI, self._cli or "—", t("the CLI the agent runs")),
            (_ACCOUNT, self._provider or t(_LOCAL), t("the account the agent runs as")),
            (_MODEL, self._model or "—", t("the model the agent runs")),
            (_EFFORT, self._effort or "—", t("how hard the model is asked to think")),
        ]
        if self._swarms():
            rows.append(
                (
                    _SWARM,
                    _YES if self._swarm else _NO,
                    t("on: a turn is run as a swarm"),
                )
            )
        return rows

    def crumb(self) -> str:
        """The role, which is what a menu opened from this one was opened for."""
        return escape(self._named)

    def actions(self) -> list[Action]:
        """Saving the agent, once there is anything to save."""
        return [self._saves_all()]

    def enters(self, row: str) -> bool:
        """Whether a row opens a sheet of its own: the CLI, the account and the model do.

        Args:
          row: The row, by id.

        Returns:
          True for those three.
        """
        return row in (_CLI, _ACCOUNT, _MODEL)

    def _fill(self) -> None:
        """Puts the rows up, a rule between two, and what became of asking a CLI under them."""
        listing = self.query_one("#choices", OptionList)
        rows = self._rows()
        at = min(listing.highlighted or 0, len(rows) - 1)
        options: list[Option | None] = []
        for seen, (held, value, about) in enumerate(rows):
            if options:
                options.append(None)
            options.append(
                Option(self._line(held, value, about, here=seen == at), id=f"={held}")
            )
        listing.set_options(options)
        listing.highlighted = at
        self._drawn = at
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{self._said}[/]" if self._said else ""
        )
        self._footed(Key("enter", t("Open")), Key("esc", t("Close")))

    def _line(self, held: str, value: str, about: str, *, here: bool) -> str:
        """One row: what is being said, what it is set to at the far end, and what it means.

        Args:
          held: What the row is called.
          value: What it is set to.
          about: The line about it, said quietly.
          here: Whether the cursor is on it.

        Returns:
          The row, as markup.
        """
        # Which of the two kinds of row this is, said on the row: one opens a sheet of its
        # own and one drops its values under it, and a reader who has to press a key to find
        # out which is a reader the row did not tell.
        moves = _DROPS if self.drops(held) else "" if held in _DROPPED else _OPENS
        # Called what the rest of Humanize calls it -- an account -- whatever it is kept
        # under.
        said = {
            _CLI: t("CLI"),
            _ACCOUNT: t("Account"),
            _MODEL: t("Model"),
            _EFFORT: t("Effort"),
            _SWARM: t("Swarm"),
        }.get(held, held)
        chip = _chip(value, moves, here=here, toggles=held == _SWARM)
        return self._setting(said, chip, about, here=here)

    def _models(self) -> tuple[Model, ...]:
        """What the chosen CLI says it runs as the chosen account, read once per pair."""
        if self._catalogue is None or self._read_for != (self._cli, self._provider):
            self._read_for = (self._cli, self._provider)
            self._catalogue = (
                self._offers.get((self._cli, self._provider), ((), ""))[0]
                if self._provider
                else self._agents.get(self._cli, ())
            )
        return self._catalogue

    def _under_model(self) -> Model | None:
        """The model this agent runs, as the CLI described it, or None where it named none."""
        return next(
            (one for one in self._models() if one.name == self._model),
            None,
        )

    def _efforts(self) -> tuple[str, ...]:
        """What the chosen model takes, hardest first.

        Returns:
          The efforts, or the one this agent is already at for a model the CLI has not
          described -- an agent read back off a file names a model whose catalogue may not
          have been fetched yet, and its effort is still the effort it runs at. A model whose
          own name carries its effort -- Antigravity lists `gemini-3.7-flash-low` -- says so
          by offering that one and no other.
        """
        model = self._under_model()
        if model is not None and model.efforts:
            return model.efforts
        return (self._effort,) if self._effort else ()

    def _swarms(self) -> bool:
        """Whether the chosen model runs a turn as a fleet as well as as an agent."""
        model = self._under_model()
        return model is not None and model.swarms

    def _made(self) -> Runs:
        """This agent as it now stands, which is what the sheet answers with."""
        # `swarm` in front of the effort is how a fleet is asked for: one turn at one effort,
        # run wide. A model that does not take it is asked for at the effort alone.
        wide = SWARM if self._swarm and self._swarms() else ""
        return Runs(
            f"{self._cli}/{self._model}:{wide}{effort_written(self._effort)}",
            self._provider,
        )

    def applied(self) -> None:
        """Answers with the agent as it now stands."""
        self.dismiss(self._made())

    def drops(self, row: str) -> bool:
        """Whether a row's values are dropped under it rather than opened.

        Args:
          row: The row, by id.

        Returns:
          True for how hard it thinks, once there is a model to say what it takes, and for
          whether a turn is run as a fleet.
        """
        return row == _SWARM or (row == _EFFORT and bool(self._efforts()))

    def dropping(self, row: str) -> Drop:
        """The efforts the model takes, hardest first, or the two sides of the switch.

        Args:
          row: The row, by id.

        Returns:
          The list.
        """
        if row == _SWARM:
            return switched(
                t("Swarm"),
                _YES if self._swarm else _NO,
                (
                    t("on: a turn is run as a swarm"),
                    t("off: a turn is run as one agent"),
                ),
            )
        return Drop(
            t("Effort"), [Value(one, one) for one in self._efforts()], self._effort
        )

    def dropped(self, row: str, picked: str) -> None:
        """Holds the effort or the switch picked.

        Args:
          row: The row, by id.
          picked: The value.
        """
        if row == _EFFORT:
            self._effort = picked
        else:
            self._swarm = picked == _YES
        self._said = ""

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Opens the row under the cursor.

        Args:
          event: What was chosen.
        """
        held = str(event.option.id or "").removeprefix("=")
        if held in (_CLI, _ACCOUNT, _MODEL):
            self._opens(held)
        elif held == _EFFORT:
            # Not dropped, so there is no model yet to say which efforts it takes.
            self._said = t("pick a model first: the efforts are the model's")
            self._fill()

    @work
    async def _opens(self, held: str) -> None:
        """Asks whatever that row is a way of asking, and holds the answer.

        Args:
          held: The row, by id.
        """
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        if held == _CLI:
            await self._chose_cli(showing)
        elif held == _ACCOUNT:
            await self._chose_account(showing)
        elif held == _MODEL:
            await self._chose_model(showing)
        self._fill()

    async def _chose_cli(self, showing: App[None]) -> None:
        """Asks which coding agent takes this one's turns, and lets go of what was its."""
        chosen = await showing.push_screen_wait(
            Clis(
                self._agents,
                self._cli,
                role=self._role,
                unavailable=self._unavailable,
            )
        )
        if chosen is None or chosen == self._cli:
            return
        # An account belongs to a backend and a model belongs to the CLI that runs it, so
        # neither of them survives the CLI changing under it.
        self._cli, self._provider, self._model, self._effort = chosen, "", "", ""
        self._swarm = False
        self._said = ""
        self.changed()

    async def _chose_account(self, showing: App[None]) -> None:
        """Asks which account its turns run as, out of that CLI's own."""
        import asyncio

        if not self._cli:
            self._said = t("pick a CLI first: the accounts are the CLI's")
            return
        try:
            held = await asyncio.to_thread(kept, LOCAL_DAEMON)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            return
        chosen = await showing.push_screen_wait(
            Accounts(self._cli, self._provider, held)
        )
        if chosen is None or chosen == self._provider:
            return
        # What one account may name is not what another may: the models are the account's.
        self._provider, self._said = chosen, ""
        self.changed()
        # Read again: the account may have been made a moment ago, on the sheet it was
        # chosen on.
        self._offers = await asyncio.to_thread(catalogued)
        self._catalogue, self._read_for = None, ("", "")
        if chosen and not self._offers.get((self._cli, chosen), ((), ""))[1]:
            # One never asked -- one just made, most often -- is asked now, without holding
            # the sheet up: the model row is what it is asked for.
            self._asks_models()

    @work
    async def _asks_models(self) -> None:
        """Asks this agent's CLI what it runs as its account, saying so while it does."""
        cli, provider = self._cli, self._provider
        self._said = t(
            "Asking {name} for models…",
            name=escape(f"{cli}@{provider}" if provider else cli),
        )
        self._fill()
        import asyncio

        runs, why = await asks(cli, provider)
        offers = await asyncio.to_thread(catalogued)
        if (self._cli, self._provider) != (cli, provider):
            return  # chosen away from while it was asked, which is somebody else's answer
        self._offers = offers
        self._catalogue, self._read_for = None, ("", "")
        self._said = (
            ""
            if runs
            else bad(
                t(
                    "{harness} would not answer: {why}",
                    harness=escape(f"{cli}@{provider}" if provider else cli),
                    why=escape(why),
                )
                if why
                else t("No models listed")
            )
        )
        self._fill()

    async def _chose_model(self, showing: App[None]) -> None:
        """Asks which of that CLI's models it runs, and starts it at the hardest effort."""
        if not self._cli:
            self._said = t("pick a CLI first: the models are the CLI's")
            return
        catalogue = Catalogue(self._cli, self._provider, self._models(), self._model)
        chosen = await showing.push_screen_wait(catalogue)
        if chosen is None:
            return
        self._model, self._said = chosen, ""
        # Checked again in there, perhaps: what the CLI runs is what it said last, not what
        # it had said when this sheet was opened.
        if self._provider:
            asked = self._offers.get((self._cli, self._provider), ((), ""))[1]
            self._offers[self._cli, self._provider] = (catalogue.models, asked)
        else:
            self._agents[self._cli] = catalogue.models
        self._catalogue, self._read_for = None, ("", "")
        efforts = self._efforts()
        if self._effort not in efforts:
            # The hardest the model takes, which is where the cursor of the sheet that used
            # to ask this started: what is reached for rather than what is spent by default.
            self._effort = efforts[0] if efforts else ""
        self.changed()


class Clis(Picks):
    """Which coding agent takes one agent's turns, out of the ones that could.

    Not always all of them: a role typed as one harness -- `ClaudeCodeAgent` -- is that
    harness and no other, and one declared with a capability -- `/goal`, steering, a hook
    only some harnesses fire -- is one only the harnesses that have it can fill. A CLI that
    cannot is one choosing would make the run refuse to start, so it is not offered.
    """

    asked = t("Pick a CLI")
    about = t(
        "The CLI this agent runs. Accounts and models are "
        "a CLI's own, so picking another resets them."
    )

    def __init__(
        self,
        agents: dict[str, tuple[Model, ...]],
        current: str = "",
        *,
        role: AgentRole | None = None,
        unavailable: frozenset[str] = frozenset(),
    ) -> None:
        """Initializes the choosing.

        Args:
          agents: The backends offered here, and what each of them says it runs.
          current: The one it is now.
          role: What the flow declared of the role this agent fills, which is what rules a
            CLI out, or None where a CLI is being chosen for something that is not a flow's
            agent -- the two ends of a fallback step, which a flow says nothing about.
          unavailable: The optional backends that still need installing.
        """
        super().__init__(current)
        self._agents = dict(agents)
        self._role = role
        self._unavailable = unavailable

    def rows(self) -> list[tuple[str, str, str]]:
        """Every CLI that could take this one's turns, and what each of them runs."""
        listed: list[tuple[str, str, str]] = []
        for backend in sorted(self._agents):
            if _drives(backend) is None or not serves(backend, self._role):
                continue
            listed.append(
                (
                    backend,
                    backend,
                    adding(backend)
                    if backend in self._unavailable
                    else t("{n} models", n=len(self._agents[backend]))
                    if self._agents[backend]
                    else t("No models listed"),
                )
            )
        return listed

    def nothing(self) -> str:
        """Says so where the flow has ruled every backend here out, which is worth knowing."""
        if self._rows:
            return ""
        role = self._role
        if role is not None and role.harness:
            return t(
                "the role {role} needs {needs}, and no CLI installed here has that",
                role=escape(role.name),
                needs=escape(role.harness),
            )
        return t("No harness installed here can fill it.")


class Accounts(Picks):
    """Which account one agent's turns run as, out of one CLI's own.

    The machine's own is always the first of them: an agent nobody has been asked about runs
    as whoever signed the CLI in, and that is a row rather than a blank. Making one is a row
    here, this being the moment somebody finds out they have none for this CLI.
    """

    asked = t("Pick an account")
    about = t(
        "An account is one CLI's: each CLI has its own "
        "sign-ins. Sessions, settings and skills are the "
        "CLI's whichever account it runs as."
    )
    adds = t("Add account")

    def __init__(self, backend: str, current: str, held: Kept) -> None:
        """Initializes the choosing.

        Args:
          backend: The CLI whose accounts these are.
          current: The account it runs as now, or "" for the machine's own.
          held: What this machine's daemon keeps, read before the sheet was put up.
        """
        super().__init__(current)
        self._backend = backend
        self._held = held
        self._said = ""

    def crumb(self) -> str:
        """What the sheet an account is made on was opened from."""
        return t("Account")

    def rows(self) -> list[tuple[str, str, str]]:
        """The machine's own first, and then every account that CLI has here."""
        found = [one for one in self._held.accounts(self._backend) if one.name]
        said = _accounting(self._backend)
        if said.usable is not None:
            # Only the accounts a turn of it would actually run under: a row offered here
            # that every turn refuses is a row whose only effect is the failure it leads to.
            found = [one for one in found if said.usable(one)]
        return [
            (
                "",
                t(_LOCAL),
                t(said.local) if said.local else t("signed in outside Humanize"),
            ),
            *((one.name, one.name, _sets(one)) for one in found),
        ]

    def nothing(self) -> str:
        """Says what came of making one, or where they come from for a CLI that has none."""
        if self._said:
            return self._said
        unaccounted = _accounting(self._backend).unaccounted
        if unaccounted and len(self._rows or []) < 2:  # noqa: PLR2004
            return t(unaccounted)
        if len(self._rows or []) > 1:
            return ""
        return t("No account yet.")

    def added(self) -> None:
        """Makes one, which is what the button under the choices is for."""
        self._new()

    @work
    async def _new(self) -> None:
        """Makes an account for this CLI without leaving the question it is chosen in.

        The same form the accounts page opens, less the question it has already answered:
        which backend. What comes of it is what this list is now showing, so a new account is
        chosen straight away -- making one here is choosing it -- and the agent's sheet asks
        its CLI what it runs. Unless its own way in failed, which is said under the list and
        left for whoever is looking to decide about.
        """
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            outcome = await made(showing, self._backend)
        finally:
            self.opened()
        if outcome.why:
            self._said = bad(escape(outcome.why))
        if outcome.provider is None or outcome.status:
            # It may have been made and then failed: look again.
            with contextlib.suppress(*_UNREACHED):
                self._held = await asyncio.to_thread(kept, LOCAL_DAEMON)
        if outcome.provider is None:
            self._rows = None
            self._fill()
            return
        if outcome.status:
            self._said = t(
                "the account {name} was saved, but its sign-in "
                "exited with status {status}",
                name=escape(outcome.provider.name),
                status=outcome.status,
            )
            self._rows = None
            self._fill()
            return
        self.dismiss(outcome.provider.name)


class Catalogue(Picks):
    """Which model one agent runs, out of what its CLI last said it runs as its account.

    The rows are what that CLI said rather than a list written down anywhere: a CLI ships a
    model without asking anybody, and which of them a turn may name is the account's. The row
    below them asks it again, which is what somebody who came here for a model that is not
    in the list wants -- and is the whole reason the row is on this sheet rather than
    somewhere else.
    """

    again = t("Refresh models")

    def __init__(
        self,
        backend: str,
        provider: str,
        models: tuple[Model, ...],
        current: str = "",
    ) -> None:
        """Initializes the choosing.

        Args:
          backend: The CLI whose models these are.
          provider: The account it was asked as, or "" for the machine's own.
          models: What it last said it runs as that account, which is nothing at all for one
            that has never been asked -- and is what asking again here fills.
          current: The model it runs now.
        """
        super().__init__(current)
        self.asked = t("Pick a model of {cli}", cli=backend)
        self.about = t(
            "The model {cli} runs this agent's turns on, and "
            "its reasoning effort. These are the models it "
            "last listed for this account.",
            cli=backend,
        )
        self._backend = backend
        self._provider = provider
        self._models = models
        self._asking = False
        self._said = ""

    @property
    def models(self) -> tuple[Model, ...]:
        """What the CLI last said it runs: what it was opened on, or what checking again found."""
        return self._models

    def rows(self) -> list[tuple[str, str, str]]:
        """Every model that CLI named, and what efforts each of them takes."""
        return [
            (
                one.name,
                one.name,
                ", ".join(one.efforts) + (_DOT + t("swarms") if one.swarms else ""),
            )
            for one in self._models
        ]

    def nothing(self) -> str:
        """What to say where there is no model to say anything else about."""
        if self._asking:
            return t("Asking {harness} for models…", harness=escape(self._backend))
        if self._said:
            return self._said
        if self._models:
            return ""  # narrowed away by what was typed, which the search itself says
        whose = f"{self._backend}@{self._provider}" if self._provider else self._backend
        return t(
            "{name} has listed no models yet; {button} asks it for them",
            name=escape(whose),
            button=t("Refresh models"),
        )

    def asked_again(self) -> None:
        """Asks this CLI what it runs, from the button under the models."""
        self._refresh()

    @work
    async def _refresh(self) -> None:
        """Asks this CLI what it runs as this account, and puts up what it answers.

        Off the event loop, because asking means starting a coding agent -- some of them take
        the better part of a minute over it -- or reaching an endpoint that may not answer at
        all: an interface that stopped redrawing while either ran would be one that looked as
        though it had gone away.
        """
        if not self._backend or self._asking:
            return
        self._asking, self._said = True, ""
        self._fill()
        try:
            found = await _asked_models(self._backend, self._provider)
        except Exception as why:  # noqa: BLE001 -- a CLI that would not answer, however
            # Said under the list rather than raised at whoever opened the sheet: a CLI that
            # is not signed in cannot say what it runs, and the question here still stands.
            self._said = bad(escape(str(why) or type(why).__name__))
            self._asking = False
            self._fill()
            return
        self._asking, self._models = False, found
        self._said = "" if found else t("No models listed")
        self._rows = None
        self.query_one("#choices", OptionList).highlighted = 0
        self._drawn = 0
        self._fill()
