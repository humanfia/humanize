"""Flows set up, started and stopped, and runs gone back to.

The flow menu (`/flow`) and what it is saved with, a flow started on what was typed, stopping one,
`/epics` and carrying a run on, what this workspace has set up, and the flows with a newer version.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on, work

from hmz.sdk.frontend import Runs, effort_written
from hmz.sdk.frontend import runs_written as written
from hmz.tui.flows.menu import INSTALLED, Flows, Lists
from hmz.tui.flows.shelf import Shelf
from hmz.tui.pick.calls import (
    _UNREACHED,
    LOCAL_DAEMON,
    _rpc,
    agents_here,
    daemon_names,
    keeps_here,
    kept_here,
    sets_up_here,
)
from hmz.tui.pick.epics import Epics
from hmz.tui.pick.flowsetup import (
    Chosen,
    budget_from,
    declaration,
    declared_of,
    forget_declared,
    params_model,
    params_of,
)
from hmz.tui.pick.remote import FOLLOWS, RemoteEpics
from hmz.tui.pick.runs import RESUMES
from hmz.tui.words import t

from .chats import _Chats
from .state import _by_path, _Remembered, _remembered_of

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

    from hmz.sdk.frontend import Ran

__all__ = ["_Flows"]


#: How long this machine's daemon is given to fetch one flowverse as the interface opens: a
#: first clone or download, on a slow connection, is a while.
_FETCHING = 600.0


def _still_there(chosen: list[str]) -> None:
    """Drops from the backup targets chosen on `/flow` those taken away since, in place.

    On the thread that asks the runs, just before the start that names them: a target taken
    away on `/settings` since it was chosen is one an epic can no longer go to, rather than a
    reason to refuse starting one. Where this machine's daemon does not say which there are,
    every one chosen is kept, for the start to say what is wrong with it.

    Args:
      chosen: The targets the start names, by name.
    """
    from hmz.tui.stored import targets

    try:
        there = set(targets())
    except _UNREACHED:
        return
    chosen[:] = [one for one in chosen if one in there]


class _Flows(_Chats):
    """Flows set up, started and stopped, and runs gone back to."""

    def _interrupts(self) -> None:
        """The first two presses at a flow that is running: say so, then stop it."""
        if self._presses < 2:  # noqa: PLR2004 -- the second press is what stops it
            self.show(f"[dim]— {t('Press ctrl+c again to stop the flow')} —[/dim]")
            return
        self.action_stop_flow()
        # Counted from nothing again, so that the press after this one is the one that does
        # not wait for the flow to unwind rather than the one that leaves.
        self._presses = 0

    def _forces(self) -> None:
        """The press after the one that stopped a flow, which does not wait for it to go.

        Stopping a flow interrupts the turn it was in and lets it unwind, and a backend that
        took no notice of that is the reason there is a third press: every conversation still
        open is closed, which is the backend's process going. What the flow gets back is a
        turn that failed, the same thing it would have got had the agent fallen over by itself.

        The run is stopping until its host says it ended: the flow has a while to unwind, and
        whoever starts another meanwhile knows that this one goes on. No key is left to do
        anything about it, though, so the next press is the one that leaves.
        """
        if (run := self._stopping) is None:
            return
        self._forcing.add(run)
        self._presses = 0
        # One that was not forced after all can be yet.
        self._asks(
            "force",
            then=self._forced,
            refused=lambda: self._forcing.discard(run),
        )

    def _forced(self, answer: dict[str, Any]) -> None:
        """Says how many conversations forcing a run closed under their turns.

        Args:
          answer: What the host answered, which says how many as `closed`.
        """
        closed = answer.get("closed")
        if closed:
            self.show(f"[dim]— closed {closed} conversation(s) mid-turn —[/dim]")

    def leaves_afar(self) -> bool:
        """Comes back from an epic followed on another daemon, for esc: to its list of epics.

        The epic goes on there. Answers whether there was one to come back from.
        """
        if self._afar is None:
            return False
        self._moves("", None)
        self.action_epics()
        return True

    @work
    async def _freshens_flows(self) -> None:
        """Takes what each flowverse says now, quietly, and says what has a newer version.

        A flowverse is somebody else's repository or archive, and one only ever fetched again
        when somebody thinks to press a key is one that is months behind by the time anybody
        notices. Every start is the moment to do it, and often enough that the versions
        offered are the versions there are. Only the flowverses: what is installed out of them
        stays as it was installed, so a run is never somebody else's newer version by surprise
        -- and a fetch, touching nothing a flow runs from, is as safe under a running flow as
        beside one.

        In the background and one at a time, the way the backends are asked what they run: a
        fetch is a network round trip, and a prompt that waited on one would open late on a
        slow connection and not at all on a machine with no network. One that failed goes to
        the log, and what was fetched last time goes on being what is offered.

        Every one fetched from somewhere, whether or not it has ever been fetched: `official`
        on a machine Humanize was installed on this morning is a list of flows to install that
        nobody can see until this lands -- and one read where it stands on this machine too,
        whose refs' repositories may have been tagged since. Not one somebody has written
        into: a fetch resets the clone to what the repository says now, which is a fair thing
        to do on a key somebody pressed and not behind them.

        Once they are in, every installed flow whose flowverse lists a newer version is said,
        once, in the transcript -- which version, and where it is updated from.

        All of it of this machine's daemon, for the flowverses of the machine and the ones the
        refs to flowverses of the workspace it runs in name: `flowverses.list` for which there are,
        `flowverses.fetch` for each, and `flowverses.get` either side of a fetch for whether it
        brought anything down.
        """
        import asyncio

        here = {"workspace": str(Path.cwd())}

        def index(name: str) -> object:
            """What one flowverse lists, or None where it would not say."""
            try:
                return _rpc(LOCAL_DAEMON, "flowverses.get", {"name": name, **here})
            except _UNREACHED:
                return None

        try:
            verses = cast(
                "dict[str, Any]",
                await asyncio.to_thread(_rpc, LOCAL_DAEMON, "flowverses.list", here)
                or {},
            )
        except _UNREACHED as why:
            self.log(f"failed to read the flowverses: {why}")
            return
        for one in cast("list[dict[str, Any]]", verses.get("verses") or []):
            name = str(one.get("name") or "")
            if not one.get("url") or (one.get("fetched") and one.get("edited")):
                continue
            was = await asyncio.to_thread(index, name)
            try:
                await asyncio.to_thread(
                    _rpc,
                    LOCAL_DAEMON,
                    "flowverses.fetch",
                    {"name": name, **here},
                    writes=True,
                    seconds=_FETCHING,
                )
            except _UNREACHED as why:
                # Not raised at whoever opened the interface: nobody asked for this, and what
                # was fetched last time is still there to install from.
                self.log(f"failed to update flowverse {name}: {why}")
                continue
            if await asyncio.to_thread(index, name) != was:
                # Something came down, so the menus holding what the flowverse listed before
                # it are holding a list that is out of date.
                self._flows_changed()
        newer = await self._counts_updates()
        if newer:
            listed = ", ".join(
                f"{one.get('flow')} {one.get('from')} \N{UPWARDS ARROW} {one.get('to')}"
                for one in newer
            )
            said = t(
                "Flow updates available: {listed}; install them from `/flow`.",
                listed=escape(listed),
            )
            self.show(f"[dim]{said}[/dim]")

    async def _counts_updates(self) -> list[dict[str, Any]]:
        """Counts the installed flows with a newer version, for the status line, and answers.

        Each as `flowverses.list` of this machine's daemon answers it for the workspace the
        interface runs in: `flow`, `from`, `to`.
        """
        import asyncio

        try:
            listed = await asyncio.to_thread(
                _rpc,
                LOCAL_DAEMON,
                "flowverses.list",
                {"workspace": str(Path.cwd())},
            )
        except _UNREACHED as why:
            self.log(f"failed to read flowverses for updates: {why}")
            return []
        newer = cast(
            "list[dict[str, Any]]",
            cast("dict[str, Any]", listed or {}).get("updates") or [],
        )
        self._updates = len(newer)
        return newer

    @work(group="updates", exclusive=True)
    async def _recounts_updates(self) -> None:
        """Counts them again, once one may have been updated or uninstalled."""
        await self._counts_updates()

    def _flows_changed(self) -> None:
        """Tells whatever is drawn that the flows and flowverses are not the ones it read.

        A sheet that lists flows reads them once and holds the list. That is right while
        nothing underneath changes and wrong the moment a fetch or an install lands: a version
        that arrived is one the menu does not offer, and an update it does not mark.

        Every sheet on the stack rather than the one on top: a fetch lands where it lands, and
        the menu underneath is the one somebody comes back to.
        """
        for screen in self.screen_stack:
            if isinstance(screen, Lists):
                screen.reread()
        self._recounts_updates()
        # And whether the last run here is of a flow that can be picked up, which is a
        # question about a flow.
        self._looks_for_resume()

    def _mid_run(self) -> bool:
        """Whether a flow is still going, and says so where that is why nothing happened.

        Which is the answer for anything that would change what is running while it runs.
        A flow holds the agents it was handed and drives them by its own control flow: swapped
        underneath it, the run carries on against the ones it already has, and the interface
        starts saying it is running something it is not. Stop it, then choose.

        Still going means told to stop and not yet gone as well as running: those are two
        answers rather than one, since what to do about them differs.

        Returns:
          True if a flow is running or on its way out, having said which.
        """
        if why := self._mid_run_why():
            self.show(f"hmz: {why}", "red")
            return True
        return False

    def action_stop_flow(self) -> None:
        """Stops the whole flow, not just the turn -- which is the second ctrl+c or `/stop`.

        The turn running now is interrupted and every call of the flow unwinds from where it
        stands, closing what it opened -- for every frontend reading it, since there is one
        run however many are reading. It is let go of here rather than when the runs say so,
        so that the press after this one is the one that does not wait for it to unwind.

        Silent when nothing is running, every caller having its own answer for that: the key
        is mid-gesture and the press after it says what it does, a flow chosen while none runs
        has nothing to say about the one that was not there, and `/stop` looks before it calls
        this and says for itself that there was nothing to stop.
        """
        run = self._run
        if run is None:
            return
        self._run, self._stopping = None, run.number
        self._asks("stop")

    @work
    async def action_flow(
        self, named: str = "", page: str = INSTALLED, task: str = ""
    ) -> None:
        """Opens the flow menu: which flow runs, what its roles are, and where flows come from.

        One menu walked into rather than a sheet per question: what is installed, the roles of
        the one that is opened, and the flowverses more are installed from. Nothing held in it
        is applied until it is saved on the way out, so opening it to look at the flows and
        walking back out again leaves the interface exactly as ready to be typed at as it was.

        Not refused while a flow runs. Choosing one is not offered then -- a flow is chosen in
        order to be started, and there is one going -- so it opens inside the roles of the
        flow that is going, that being where somebody halfway through a run finds out that an
        agent is thinking too little or is allowed too much.

        With a flow and a task, it is a `$` line spelled as a command: the flow starts on the task
        at once where it is set up here, and the menu
        opens on it holding the task where it is not.

        Args:
          named: A flow of your own, as a path, to open the menu already holding.
          page: Which page to open on where no flow is named: what is installed, or the
            flowverses.
          task: What to start the flow named on, or "" to set it up and no more.
        """
        # A chat on the screen is no flow running: choosing one goes to the workspace's
        # host, and the chat goes on by itself.
        running = self._run is not None and not self.chatting()
        if named and running:
            self.show(
                f"hmz: {t('A flow cannot be chosen while one is running.')}", "red"
            )
            return
        if named and task:
            self._quick_flow(named, task)
            return
        chosen = await self._chooses(named, running=running, page=page)
        if chosen is None:
            return  # walked out without saving, which changes nothing at all
        self._took_flow(chosen, running=running)

    async def _chooses(
        self, named: str, *, running: bool, page: str = INSTALLED
    ) -> Chosen | None:
        """Puts the flow menu up and answers with whatever it was saved holding.

        Called from a worker, since it waits on a sheet: `/flow` opens it to be answered, and
        a `$` naming a flow this workspace has never set up opens it for the same reason --
        one menu either way, so that a flow is set up in one place however it was reached for.

        Args:
          named: A flow to open the menu already holding, or "" for the one running, or the
            one in force where none is.
          running: Whether a flow is running, which is what takes the flows away.
          page: Which page to open on where no flow is named.

        Returns:
          The flow, what its roles are given and how the flow itself is set up, or None for a
          menu walked out of -- which changes nothing at all.
        """
        # Opened whether or not there is a backend to run one on: which flow to run is worth
        # reading either way, and the sheet an agent is set up on says for itself that there
        # is nothing installed to set it up as.
        agents, unavailable = await asyncio.to_thread(agents_here)
        agents.update(unavailable)
        kept = await asyncio.to_thread(self._kept_here)
        set_up = await asyncio.to_thread(self._set_up_here, kept)
        # The backup targets there are, read once here: the menu draws them on every key.
        backups = kept.get("backup")
        # What is in hand is what is in hand for the flow the interface is set up on. A menu
        # opened straight into another flow is handed none, and reads what that one was last
        # set up with here -- which is what turning to it would have read.
        # And a menu opened under an epic is on the flow that epic runs, which another frontend may
        # have started and is then not the one in hand.
        going = self._run.flow if running and self._run is not None else ""
        flow = named or going or self._flow_named
        holding = flow == self._flow_named
        # What every flow declares is asked afresh for the menu, and the one it opens on
        # asked now, off the event loop, for the menu to find it answered.
        forget_declared()
        if flow:
            await asyncio.to_thread(declared_of, flow)
        chosen = await self.push_screen_wait(
            Flows(
                flow,
                self._models if holding else {},
                self._params if holding else None,
                agents,
                set_up,
                envs=self._envs if holding else None,
                budget=self._budget if holding else None,
                profile_flow=self._profile_flow if holding else False,
                profile_environment=self._profile_environment if holding else False,
                backup=self._backup if holding else None,
                backups=cast("dict[str, Any]", backups)
                if isinstance(backups, dict)
                else None,
                unavailable=frozenset(unavailable),
                running=running,
                # A flow that was named has been chosen, so what is left to answer is what
                # drives it -- and one named as a path is not in the list to choose from at
                # all, so a menu that opened on that list would be offering to undo it.
                inside=bool(named),
                page=page,
            )
        )
        # What was updated or uninstalled there is no longer one to count.
        self._recounts_updates()
        return chosen

    @on(Flows.Told)
    def _took_flows(self, event: Flows.Told) -> None:
        """Says what the flow menu did as it was asked for: installed, fetched, taken away.

        Args:
          event: What it did, line by line.
        """
        for one in event.lines:
            self.show(one)
        # Said by the Flows page too, as each thing lands: what it updated or uninstalled is
        # no longer one to count.
        self._recounts_updates()

    @work
    async def _quick_flow(self, named: str, task: str) -> None:
        """Starts one flow on what was typed after its name, setting it up first if it needs to.

        The whole of what `$ralph_loop fix the build` is: that flow, said that. A
        flow this workspace has already set up runs on the spot -- the menu would be answers
        already given -- and one it has not opens that menu inside it, holding the line that
        was typed until it is saved, since a flow nobody has answered for is a flow with no
        agents to run on.

        Args:
          named: The flow, by the name it is offered under.
          task: What to start it on, or "" for a `$` that named a flow and said nothing after
            it -- which is choosing that flow and no more, there being nothing to start on.

        Note:
          The line is already in the transcript: it went down as it was typed, before this.
        """
        if named == self._flow_named and self._set_up:
            # The flow set up here already, as it is held: what the menu would be saved with
            # is what is in hand, a flow named by its path included.
            if self._run is not None and not self.chatting():
                self.show(
                    f"hmz: {t('A flow cannot be chosen while one is running.')}", "red"
                )
            elif task:
                self._starts(task)
            else:
                self.show(self._task_wanted(named))
            return
        # A path is a flow of your own, which `/flow` takes as well as a name it offers.
        path = "/" in named and await asyncio.to_thread(
            lambda: os.path.exists(Path(named).expanduser())  # noqa: PTH110 -- `Path` raises on 3.13
        )
        # The flows on offer, as this machine's daemon lists them, off the screen's thread:
        # one not reached is said so, and nothing is chosen.
        shelf = Shelf(workspace=str(Path.cwd()))
        offered = () if path else await asyncio.to_thread(shelf.all)
        if shelf.failed:
            self.show(f"hmz: {escape(shelf.failed)}", "red")
            return
        if not path and named not in {one.name for one in offered}:
            # Said the way `/nosuchcommand` is: the sigil was meant, and the name after it is
            # the half to correct. A path is not one of the answers -- it would swallow the
            # prose after it -- so `/flow` is where a flow of your own by path is reached.
            from hmz.sdk.frontend import MINE, OFFICIAL
            from hmz.sdk.frontend import flow_renamed as renamed

            # And a name said the way it was before the `@` is told what it is now, as `-f`
            # tells it: of the three flowverses always there, or of one the daemon lists.
            there = [OFFICIAL, *MINE]
            if "/" in named:
                there += [one.name for one in await asyncio.to_thread(shelf.verses)]
            now, whose = renamed(named, there), named.partition("/")[0]
            said = (
                t(
                    "No such flow: {name}; a flow of {whose} is called {now} now.",
                    name=named,
                    whose=whose,
                    now=now,
                )
                if now != named
                else t("No such flow: {name}.", name=named)
            )
            self.show(f"hmz: {said}", "red")
            return
        if self._run is not None and not self.chatting():
            # The same answer `/flow <name>` gives while one runs, since it is the same thing
            # being asked for: two ways of choosing a flow that did opposite things would be
            # one of them ending a day's work on a line meant to queue the next one up.
            self.show(
                f"hmz: {t('A flow cannot be chosen while one is running.')}", "red"
            )
            return
        chosen = await asyncio.to_thread(
            lambda: self._remembered_for(named, self._remembered(named))
        )
        if chosen is None:
            chosen = await self._chooses(named, running=False)
            if chosen is None:
                # Walked out of the menu, so nothing was chosen and nothing runs. Said, or a
                # line that was typed to start something would have vanished without a word.
                self.show(
                    f"[dim]{t('The flow is not set up, and nothing started.')}[/dim]"
                )
                return
        self._took_flow(chosen, running=False, starting=task)

    def _set_up_here(self, kept: Mapping[str, Any]) -> dict[str, Any]:
        """What every flow this workspace has set up was last set up with, by flow.

        Asked of the daemon -- what each was set up with (`flows.get`) -- off the event loop,
        as the flow menu opens.

        Args:
          kept: What the daemon answered `settings.get` with just now, which names the flows.
        """
        names: object = kept.get("flows")
        if not isinstance(names, list):
            return {}
        return {
            str(name): dict(
                kept_here(str(Path.cwd()), str(name)).get("remembered") or {}
            )
            if _by_path(str(name))
            else _remembered_of(declaration(str(name)))
            for name in cast("list[object]", names)
        }

    def _remembered_for(self, flow: str, set_up: _Remembered) -> Chosen | None:
        """What one flow would run as here, or None for one this workspace must be asked about.

        Args:
          flow: The flow, by the name it is offered under.
          set_up: What this workspace last set it up with, as the daemon keeps it.

        Returns:
          The flow, what its roles are given and how it is set up -- exactly what the menu
          would have been saved holding -- or None for a flow to put that menu up about: one
          this workspace has never set up, one that has grown, lost or renamed a role since
          it last was, one whose kept params no longer read back through the model it
          declares now, and one given no budget that needs one. A settings file is a
          convenience, and one that no longer fits the flow is a question to ask again rather
          than a run to start on half an answer.
        """
        declared = declared_of(flow)
        agents, envs = set_up.agents, set_up.envs
        if declared is None:
            # A flow that will not load says nothing about what it declares, so nothing here
            # can tell whether it is set up. Running it is where that is said, exactly as it
            # is for the flow already in force.
            return Chosen(
                flow,
                agents,
                envs,
                budget=budget_from(set_up.budget),
                profile_flow=set_up.profile_flow,
                profile_environment=set_up.profile_environment,
                backup=set_up.backup,
            )
        if set(agents) != set(declared.roles):
            return None
        if any(role.required and role.name not in envs for role in declared.envs):
            return None
        written_ = set_up.params
        params = params_of(flow, written_)
        if written_ and params is None and params_model(flow) is not None:
            # Set up with params this flow no longer accepts, which is one that has dropped,
            # renamed or retyped a param since. Nothing here can guess what the answer that no
            # longer reads was meant to say, so it is asked where it is asked.
            return None
        budget = budget_from(set_up.budget)
        if budget is None:
            # Every flow is given one to be set up: the one that ran
            # without was the chat, which is no flow now.
            return None
        return Chosen(
            flow,
            agents,
            envs,
            params,
            budget,
            set_up.profile_flow,
            set_up.profile_environment,
            set_up.backup,
        )

    def _took_flow(self, chosen: Chosen, *, running: bool, starting: str = "") -> None:
        """Applies what the flow menu was saved with, and writes it down.

        Args:
          chosen: The flow, what its roles are given, and how the flow itself is set up.
          running: Whether a flow was running when the menu opened, which is what decides
            between starting fresh and changing the agents under a run.
          starting: What to start the flow on now that it is set up, for a `$` line that
            named the flow and said what to do in one go, or "" to leave it waiting to be
            told -- which is what every other way of choosing a flow leaves it doing.
        """
        import json

        same = (
            chosen.flow,
            chosen.agents,
            chosen.envs,
            chosen.params,
            chosen.budget,
            chosen.profile_flow,
            chosen.profile_environment,
            chosen.backup,
        ) == (
            self._flow_named,
            self._models,
            self._envs,
            self._params,
            self._budget,
            self._profile_flow,
            self._profile_environment,
            self._backup,
        )
        if chosen.flow != self._flow_named:
            self._harnessed = {}
        # Nothing running is stopped for it: a run another frontend started while the menu
        # was up is theirs as much as anybody's, and starting this one is refused while it
        # goes rather than ending it. Read again whether or not it is the same flow: a fetch
        # or an edit since may have given it roles the menu was just saved with.
        self._declared = declared_of(chosen.flow)
        self._flow_named = chosen.flow
        self._models, self._envs = dict(chosen.agents), dict(chosen.envs)
        self._params, self._budget = chosen.params, chosen.budget
        self._profile_flow = chosen.profile_flow
        self._profile_environment = chosen.profile_environment
        self._backup = chosen.backup
        if _by_path(chosen.flow):
            # No flow on offer for the daemon to set up: written via settings.set.
            self._remembers_path(
                chosen.flow,
                {
                    "agents": {
                        role: written(runs) for role, runs in self._models.items()
                    },
                    "envs": self._envs,
                    "params": json.loads(chosen.params.model_dump_json())
                    if chosen.params is not None
                    else {},
                    "budget": json.loads(
                        chosen.budget.model_dump_json(exclude_none=True)
                    )
                    if chosen.budget is not None
                    else {},
                    "profile_flow": chosen.profile_flow,
                    "profile_environment": chosen.profile_environment,
                    "backup": list(chosen.backup)
                    if chosen.backup is not None
                    else None,
                },
            )
        else:
            self._sets_up(
                chosen.flow,
                agents={role: written(runs) for role, runs in self._models.items()},
                envs=self._envs,
                # As JSON, which is what a settings file holds and reads back through the model.
                params=json.loads(chosen.params.model_dump_json())
                if chosen.params is not None
                else None,
                budget=json.loads(chosen.budget.model_dump_json())
                if chosen.budget is not None
                else None,
                profile_flow=chosen.profile_flow,
                profile_environment=chosen.profile_environment,
                # None is the defaults, left for whatever they are when an epic starts.
                backup=list(chosen.backup) if chosen.backup is not None else None,
            )
        if running:
            self._reconfigured()
        elif not same and not starting:
            self.show(self._task_wanted(chosen.flow))
        self._draw()
        if starting:
            # Said already, `$` and all, so it starts rather than being written down twice.
            self._starts(starting)

    @work(group="sets-up", exclusive=True)
    async def _remembers_path(self, flow: str, remembered: Mapping[str, Any]) -> None:
        """Writes down what this workspace runs a path-named flow with (`settings.set`)."""
        try:
            await asyncio.to_thread(
                keeps_here, str(Path.cwd()), flow=flow, remembered=dict(remembered)
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show("[dim]" + escape(t("Not saved: {why}", why=str(why))) + "[/dim]")

    @work(group="sets-up", exclusive=True)
    async def _sets_up(self, flow: str, **said: Any) -> None:
        """Writes down what this workspace runs a flow with, on the daemon (`flows.setup`).

        Off the event loop, and after it is in hand here: what is held is what runs next,
        whatever the daemon says. Where it was not written -- a daemon not reached, a set-up
        it refused -- that is said.

        Args:
          flow: The flow, by the name it is offered under.
          **said: What it is set up with, as `flows.setup` takes it.
        """
        try:
            await asyncio.to_thread(sets_up_here, str(Path.cwd()), flow, **said)
            # What the daemon said this workspace last set the flow up with is that no longer.
            forget_declared(flow)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show("[dim]" + escape(t("Not saved: {why}", why=str(why))) + "[/dim]")

    @staticmethod
    def _task_wanted(flow: str) -> str:
        """What is said of a flow set up and given nothing to do: how to give it a task.

        A line said is the chat's, so the task is given the flow by
        name, as a `$` line or `/flow` spells it.

        Args:
          flow: The flow, as it is named.

        Returns:
          The line, as markup.
        """
        return f"[dim]{t('Flow set up; `/flow {flow} <task>` starts it.', flow=escape(flow))}[/dim]"

    def _reconfigured(self) -> None:
        """Says what becomes of agents changed under a run that is going.

        A run is handed a driver per role as it starts -- the CLI, the account, the model and
        the effort -- and every session of that role is opened on it for as long as the run
        goes. Nothing under a running flow can be swapped for another without the flow
        noticing, so what was changed is written down and is what the next run starts on.
        """
        self.show(
            f"[dim]{t('The running epic keeps its roles; changes apply to the next epic.')}[/dim]"
        )

    @work
    async def action_epics(
        self, daemon: str = "", at: str = "", *, elsewhere: bool = False
    ) -> None:
        """Opens the runs of this directory or this machine, which is what `/epics` is for.

        Every run of a flow here, newest first: what it was and how it went, with enter
        going into one. Read while a flow runs -- what has already happened does not change
        under one -- but a run picked up is a flow started, so that half is refused while one
        is going, on the sheet where it was asked for. Whether one is going is asked there
        rather than handed over, since this list outlives the run it was opened during.

        Or of another daemon, reached by its routes: the one named `@<name>`, or the one last
        turned to, which the list is turned between from a button of its own.

        Args:
          daemon: The daemon, as `@<name>`, or "" for the one last listed.
          at: An epic of this machine to go straight into, by name, or "" for the list.
          elsewhere: Whether that epic ran in another directory.
        """
        if at:
            self._daemon = LOCAL_DAEMON
        if daemon:
            named = daemon.removeprefix("@")
            if not daemon.startswith("@") or named not in daemon_names():
                names = ", ".join(f"@{one}" for one in daemon_names())
                self.show(
                    "hmz: "
                    + t(
                        "`/epics` takes a daemon as `@<name>`; the daemons are {names}.",
                        names=names,
                    ),
                    "red",
                )
                return
            self._daemon = named
        elif self._daemon not in daemon_names():
            # Taken away since it was listed.
            self._daemon = LOCAL_DAEMON
        while True:
            said = await self.push_screen_wait(
                Epics(
                    running=lambda: (
                        self._run is not None and not self._slot and self._afar is None
                    ),
                    unseen=self._unseen,
                    at=at,
                    elsewhere=elsewhere,
                )
                if self._daemon == LOCAL_DAEMON
                else RemoteEpics(self._daemon)
            )
            at = ""
            if said is None or said.doing or not said.daemon:
                break
            for one in said.said:
                self.show(one)
            self._daemon = said.daemon
        # Whatever was done there -- a run taken away, a run exported -- the last run here
        # may be another one now.
        self._looks_for_resume()
        if said is None:
            return
        for one in said.said:
            self.show(one)
        if said.doing == FOLLOWS:
            # Shown as an epic of this machine is, over the session that daemon is reached by.
            self._moves(said.slot, (said.daemon, said.there), said.start)
            told = t(
                "Following {there} on {daemon}; esc comes back.",
                there=escape(said.there),
                daemon=escape(said.daemon),
            )
            self.show(f"[dim]{told}[/dim]")
            return
        if self._afar is not None and said.epic is not None:
            # An epic of this machine, picked up here rather than there.
            self._moves("", None)
        if said.doing == RESUMES and said.epic is not None:
            self._resumes_epic(said.epic)

    def opens_epic(
        self, epic: str, slot: str | None = None, *, here: bool = True
    ) -> None:
        """Opens one epic of this machine, from a list of them elsewhere in the interface.

        On the log, where a host of this directory goes with it; otherwise as `/epics` goes
        into one, which is where an epic that ended is read, carried on and exported.

        Args:
          epic: The epic, by name.
          slot: The host of this directory that goes with it, or None for none.
          here: Whether it ran in this directory.
        """
        if slot is None:
            self.action_epics(at=epic, elsewhere=not here)
            return
        self._unseen.discard(epic)
        if (slot, None) != (self._slot, self._afar):
            self._moves(slot, None)
        self._draw()

    @work(group="carry", exclusive=True)
    async def _resumes_last(self) -> None:
        """Finds the last run here that `/resume` would carry on, off the screen, and carries it on.

        Off the screen because the daemon is asked: which runs this workspace has, and what
        the flow of each says now. What it finds is what the list goes by, unless a look
        begun since has already said.
        """
        looking = self._resume_looks
        try:
            epic, ran, why = await asyncio.to_thread(self._last_run)
        except _UNREACHED as failed:
            self.show(f"hmz: {failed}", "red")
            return
        if looking == self._resume_looks:
            self._no_resume = why
        if epic is None or ran is None:
            self.show(f"hmz: {why}", "red")
            return
        self._carries_on(epic, ran)

    @work(group="carry", exclusive=True)
    async def _resumes_epic(self, epic: Path) -> None:
        """Carries on one run walked into on `/epics`, once the daemon has said it can be.

        Args:
          epic: The run, by the directory it is written in.
        """
        # Before anything is asked, as `_carries_on` refuses it.
        if self._mid_run():
            return
        ran, why = await asyncio.to_thread(self._unresumable, epic)
        if ran is None or why:
            self.show(f"hmz: {why}", "red")
            return
        self._carries_on(ran.at, ran)

    def _carries_on(self, epic: Path, ran: Ran) -> None:
        """Runs the flow of one run again, picking up what that run left behind.

        Which is a run of its own: a flow's epic is one run and is never reopened -- a chat
        is, which `_continues` carries on -- so this is the flow started again from the
        journal of the run being picked up, writing into an epic of its own that says which
        one it came from.

        The flow, what its roles were given, its params, its budget and what it was asked to
        do all come from the run rather than from what the interface happens to be set up
        on: picking up a run means running what ran, and an agent swapped under it would be
        a different run wearing its name -- and one the journal would not pick up from.

        What stands in the way of carrying one on is read by `_unresumable` and nowhere else,
        whether the run was named by `/resume` or walked into on `/epics`: two ways in that
        turned the same run down for different reasons would be two answers to one question.

        Args:
          epic: The run to pick up, by the directory it is written in.
          ran: What it was, where `_unresumable` has just said nothing stands in its way.
        """
        # Checked again, since it is the one refusal that is about now rather than about the
        # record: a run picked up is a flow started, and one may have started meanwhile.
        if self._mid_run():
            return
        self._set_up_as(ran)
        # Off a chat's own host, to the workspace's, where flows run: `_flow` moves there,
        # and what is said here is said there.
        self._flow_shown = True
        if self._slot:
            self._relinks("")
        told = t(
            "Resuming {name}, running {flow} from saved state.",
            name=escape(ran.name),
            flow=escape(ran.flow),
        )
        self.show(f"[dim]{told}[/dim]")
        self._flow(ran.task, resume=epic)

    def _set_up_as(self, ran: Ran) -> None:
        """Sets this interface up to run what one run ran: its flow, its agents, everything.

        Args:
          ran: The run, as it was written down.
        """
        from hmz.sdk.frontend import Budget

        self._flow_named = ran.flow
        self._declared = declared_of(ran.flow)
        self._models = {
            one.agent: Runs(
                f"{one.backend}/{one.model}:{effort_written(one.effort)}",
                one.provider,
            )
            for one in ran.agents
        }
        self._envs = {
            role: spec
            for role, _, spec in (one.partition("=") for one in ran.envs)
            if spec
        }
        self._params = params_of(ran.flow, ran.params)
        try:
            self._budget = Budget.model_validate(ran.budget) if ran.budget else None
        except ValueError:
            self._budget = None
        # Profiled as the run it goes on from was, so its trace is one trace of one kind.
        self._profile_flow = ran.profile_flow
        self._profile_environment = ran.profile_environment
        self._backup = _Remembered.of(
            dict(kept_here(str(Path.cwd()), ran.flow).get("remembered") or {})
        ).backup

    def _flow(self, task: str, resume: Path | None = None) -> None:
        """Asks the runs to start the flow that is set up, on what was said.

        Every frontend reading the runs reads the run it starts, as it happens: that is where
        what it says comes back from, this one included, so nothing about it is drawn here.

        Args:
          task: What it is to do.
          resume: The run to pick up, for a flow that says it can be picked up, or None for
            a run from the top.
        """
        if self._afar is not None:
            # What is set up here is this machine's: an epic there is set up as it ran there.
            daemon = escape(self._afar[0])
            self.show(
                "hmz: "
                + t(
                    "An epic is started on {daemon} with `n` on `/epics @{daemon}`, "
                    "and esc comes back here.",
                    daemon=daemon,
                ),
                "red",
            )
            return
        # On the workspace's own host, where its flows run one at a time: a chat on the
        # screen goes on on its own, and `/chat` comes back to it.
        self._flow_shown = True
        if self._slot:
            self._relinks("")
        if self._run is not None or self._starting:
            self.show(f"hmz: {t('A flow is already running.')}", "red")
            return
        import json

        self._starting = True
        backup = None if self._backup is None else list(self._backup)
        if backup:
            # Of the targets chosen on `/flow`, those taken away since are dropped from this
            # list on the thread that asks, just before the start below carries it: the daemon
            # says which there are, and is not waited on here.
            self._requests.put(lambda: _still_there(backup))
        self._asks(
            "start",
            refused=self._not_started,
            flow=self._flow_named,
            task=task,
            agents={
                role: written(runs)
                for role, runs in self._models.items()
                if role in self._flow_roles()
            },
            envs={
                role: spec
                for role, spec in self._envs.items()
                if self._declared is None
                or role in (*self._declared.places, *self._declared.own)
            },
            params=self._params.model_dump(mode="json")
            if self._params is not None
            else None,
            # As JSON, which is what a budget crosses a socket as and reads back from.
            budget=json.loads(self._budget.model_dump_json())
            if self._budget is not None
            else None,
            profile_flow=self._profile_flow,
            profile_environment=self._profile_environment,
            backup=backup,
            resume=str(resume) if resume is not None else False,
        )
        self._draw()

    def _starts(self, task: str) -> None:
        """Starts the flow that is chosen on what was said, which is what saying it does.

        Written down here rather than in :meth:`_said` because a `$` line reaches it the other
        way round -- the flow first and what to do with it after -- and two places starting a
        flow on different command lines is two things to drift apart.

        Args:
          task: What to start it on, which is already in the transcript.
        """
        if not self._set_up and not self._agents_known.is_set():
            self._starts_later(task)
            return
        if not self._set_up:
            self.show(f"hmz: {t('No coding agent is installed.')}", "red")
            return
        self._flow(task)

    @work(exclusive=True, group="starting")
    async def _starts_later(self, task: str) -> None:
        """Starts the flow that is chosen once it is known which agents there are.

        Args:
          task: What to start it on.
        """
        await self._agents_known.wait()
        self._starts(task)

    @property
    def _set_up(self) -> bool:
        """Whether there is an agent for each of the flow's agent roles.

        There is always a flow -- the interface opens on one -- so this is only ever short of
        an agent, which is a machine with no coding agent installed on it. A flow with no
        agent role is not short of anything: whoever is outside it is at this prompt.
        """
        return all(
            role in self._models and self._models[role].spec
            for role in self._flow_roles()
        )
