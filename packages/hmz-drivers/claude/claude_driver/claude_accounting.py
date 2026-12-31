"""What each try of a Claude Code session spends, and how the process spending it is billed.

The layer of a Claude Code session (:class:`~.claude_agent.ClaudeCodeSession`) above its launch
(:mod:`.claude_launch`): how each process is classified, held and read again around each try
(:mod:`.claude_billing`), and the books its stream is counted into, live and settled.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers._shared.placed import is_here, starts_in, work_of
from hmz.harnessdrivers.engine import (
    AgentBase,
    Counting,
    Unrecoverable,
    Usage,
    prices,
    run,
)

from . import claude_billing
from . import claude_records as records
from .claude_launch import Launching, anthropic
from .claude_settings import (
    PROJECT,
    Unreadable,
    layered,
    parsed,
    project_layers,
    ranked_managed,
)

if TYPE_CHECKING:
    import os
    from collections.abc import Mapping

    from .background import Background


class Refused(Unrecoverable):
    """A try refused before anything of it was sent: its process is billed as no cap holds."""


class Accounting(Launching):
    """How each process of a session is billed, and what each try of it spends."""

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has spent nothing yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: What each model has cost so far, by kind, as Claude counts it: a running total for
        #: the conversation, so what a turn cost is the rise across it. A process that resumes
        #: the conversation goes on from the total it was left at (:meth:`_restarted`).
        self._counted: dict[str, Counter[str]] = {}
        #: What each request has been counted at live since the last totals, by the request
        #: -- Claude's id for its message -- and the model each report of it named ("" for
        #: none) (:meth:`_tells_totals`); and what each of those messages last said it had
        #: cost.
        self._reported: dict[tuple[str, str], Counter[str]] = {}
        self._seen: dict[str, Counter[str]] = {}
        #: The messages whose start the stream showed, those it then showed closing -- their
        #: usage final -- and those already settled by a total, since the last turn ended.
        self._opened: set[str] = set()
        self._closed: set[str] = set()
        self._done: set[str] = set()
        #: The latest messages of subagents still running that the last totals could not be
        #: told to hold or not, kept in those books for the next totals and charged at nothing
        #: meanwhile (:meth:`_tells_totals`).
        self._pending: set[str] = set()
        #: The model each of those messages is counted at, the first a report of it named: one
        #: message is one model's for the whole of it, however its later reports spell it
        #: (:meth:`_identified`).
        self._served_by: dict[str, str] = {}
        #: How each of those messages was served, its speed and its service tier, each the
        #: first a report of it said and "" until one does (:func:`serving`): one request is
        #: served one way, and the reports of it that say nothing have not moved it back.
        self._served_at: dict[str, tuple[str, str]] = {}
        #: The message each agent on the stream is writing now, and the model writing it, by
        #: the call it was started under ("" for this one's own), since what closes one names
        #: neither.
        self._messages: dict[str, tuple[str, str]] = {}
        #: The other choices of model the process up was told to make (:meth:`_aliased`),
        #: what the last command line built tells the next one, and the models of
        #: Anthropic's this session has been told answered in the agent's place.
        self._aliasing: dict[str, str] | None = None
        self._aliases_told: dict[str, str] = {}
        self._asked_of: frozenset[str] = frozenset()
        self._strayed: set[str] = set()
        #: Whether the command line just built asks for fast mode, and whether the process now
        #: up was asked for it: a request of that process no report of which said how fast it
        #: was is not known to have been served at the standard tier (:meth:`_tells_totals`).
        self._hurrying = False
        self._hurried = False
        self._background: Background | None = None
        #: How the process now up is billed, and what that was read from as it launched
        #: (:class:`~.claude_billing.Held`); and the effective environment of the process
        #: being started, which its command line holds under a strict cost cap.
        self._held: claude_billing.Held | None = None
        self._surrounding = claude_billing.UNREAD
        #: What the managed sources of the process up said as it ended, read from its own
        #: copy of the server's managed settings in its virtual home before that home went.
        self._last_seen: str | None = None
        #: Whether the process about to start was classified for itself (:meth:`_classifies`)
        #: rather than started again behind a command built for the one before it.
        self._fresh = False

    def _spent(self, said: dict[str, Any]) -> dict[str, Counter[str]]:
        """What the turn just ending cost, model by model and kind by kind.

        Claude reports each model's usage as a running total for the session, so what this
        turn cost is the rise since the last one. Every kind of token counts: what a rate is
        measuring is the traffic, and a cache read crosses the wire like anything else. Each
        model under the name the totals give it: they are what the turn is charged at, and a
        name its messages were counted at that no total gives -- a guess, another spelling --
        is netted against them (:class:`~hmz.harnessdrivers.engine.Attempt`). A result
        saying it spent something and stating no model's totals is settled at nothing, and not
        exactly (:meth:`~hmz.harnessdrivers.engine.Attempt.inexact`).

        Args:
          said: The `result` event, as read.

        Returns:
          What each model spent since the previous turn, its one-hour cache writes beside the
          kinds, models that did not move omitted.
        """
        used = cast("dict[str, Any]", said.get("modelUsage") or {})
        stated = cast("dict[str, Any]", said.get("usage") or {})
        if not used and any(
            int(stated.get(kind) or 0) for kind in records.AS_IT_GOES.values()
        ):
            self._attempting().inexact()
        return self._rises(records.totals(used))

    def _rises(
        self, totals: Mapping[str, Counter[str]], *, stale: bool = False
    ) -> dict[str, Counter[str]]:
        """What each model's total rose by since what was settled, which then stands settled.

        One baseline per model and kind, across every result, held or not, and every
        conversation written down: totals said again add nothing, and the baseline is never
        set back -- totals written down a while ago (`stale`) are no lower count. A result's
        totals below it are a counter that went back, from where nothing knows
        (:meth:`~hmz.harnessdrivers.engine.Attempt.inexact`). A gateway's name for the
        turn's own model is that model (:meth:`_canonical`).

        Args:
          totals: What each model has cost the conversation, by kind, as Claude states it.
          stale: Whether they were written down, and so may be older than what was settled.

        Returns:
          What each model rose by, models that did not rise omitted.
        """
        merged: dict[str, Counter[str]] = {}
        for model, total in totals.items():
            merged.setdefault(self._canonical(model), Counter()).update(total)
        risen: dict[str, Counter[str]] = {}
        for model, total in merged.items():
            before = self._counted.get(model) or Counter()
            if not stale and any(total[kind] < n for kind, n in before.items()):
                self._attempting().inexact()
            if rose := total - before:
                risen[model] = rose
            self._counted[model] = before | total
        return risen

    def _live(self, said: dict[str, Any]) -> None:
        """Takes what one request to the model came to, as its answer arrives.

        Claude says what each of them cost on the message it produced, which is where a rate
        read while the turn is still running comes from -- the `result` at the end of the turn
        is minutes away, and a rate that only moved there would stand still for all of them.
        What the result then states is the whole of the turn, so only the shortfall is added.

        Args:
          said: The `assistant` event, as read.
        """
        message: dict[str, Any] = said.get("message") or {}
        named = str(message.get("id") or "")
        under = str(said.get("parent_tool_use_id") or "")
        started, model = self._messages.get(under, ("", ""))
        self._rose(
            named,
            message.get("usage") or {},
            str(message.get("model") or "") or (model if started == named else ""),
            under=under,
        )

    def _rose(
        self, named: str, usage: dict[str, Any], model: str, *, under: str = ""
    ) -> None:
        """Counts what one message now says it has cost, beyond what it said before.

        Claude says the same message several times -- once for the thinking in it, once for
        the words, once for each call -- and states the whole of what that request cost each
        time, so what one of these adds is the rise on the message it names, not the figure
        on it. Its output only as it stood when the message began, which is a handful of
        tokens: what it came to is on the `message_delta` that closes it, read here too.

        A message is one request, so it is also where a prompt past the model's long-context
        line is seen: its tokens are counted again beside the kinds, under the tier's names,
        and rise the way the kinds do. A request that goes on past a further line leaves the
        nearer line's surcharge charged beside the further one's, and one charged naming no
        model is charged at the attempt's own: neither is then exact
        (:meth:`~hmz.harnessdrivers.engine.Attempt.inexact`).

        Args:
          named: Claude's id for the message.
          usage: What it says the message has cost, as Anthropic spells each kind.
          model: The model that wrote it, or "" for one this message has not named, which is
            counted naming none until a report of it names one (:meth:`_identified`).
          under: The call an agent it started is running under, "" for the agent itself.
        """
        model = self._identified(
            named, self._asked(self._canonical(records.bare(model)))
        )
        counted: Counter[str] = Counter(
            {
                kind: int(usage.get(spelled) or 0)
                for kind, spelled in records.AS_IT_GOES.items()
                if usage.get(spelled)
            }
        )
        # The one-hour part of the writes, which the `message_delta` closing a message leaves
        # out while repeating their total: the most any copy of the message said is kept, so
        # one that is silent about it has not moved those writes back to five minutes.
        written: object = usage.get("cache_creation")
        if isinstance(written, dict) and (
            hour := int(
                cast("dict[str, Any]", written).get("ephemeral_1h_input_tokens") or 0
            )
        ):
            counted[records.HOUR] = hour
        before = self._seen.get(named) or Counter()
        whole = before | counted  # the request, as the most any copy of it has said
        said = records.serving(usage)
        was = self._served_at.get(named, ("", ""))
        if any(old and new and old != new for old, new in zip(was, said, strict=True)):
            self._attempting().inexact()  # two reports of it disagree about how it was served
        served = (was[0] or said[0], was[1] or said[1])
        self._served_at[named] = served
        counted.update(
            self._tiered(
                {kind: whole[kind] for kind in records.AS_IT_GOES},
                model,
                hour=whole[records.HOUR],
                tier=records.tier_of(served),
            )
        )
        rises = {
            kind: tokens
            for kind in set(counted) | set(before)
            if (tokens := counted[kind] - before[kind]) > 0
        }
        if any(counted[kind] < n for kind, n in before.items() if ">" in kind):
            # Past a further line than it was charged at, or past one at a tier a later report
            # of it was the first to say.
            self._attempting().inexact()
        risen = records.usage(rises)
        # A request the first time its message is told of, and the same request after: what
        # the rest add is what it came to, not another turn of the model in the average.
        asked = named not in self._seen
        # The most each kind has been said to be, since a `message_delta` names some kinds and
        # not others: one it left out has not gone back to nothing.
        self._seen[named] = before | counted
        work = self._background
        if under and work is not None:
            work.latest[under] = (named, model)
        # Whatever rose, the one-hour part of the writes alone included, which a later copy
        # of the message may be the first to say.
        if rises:
            if not model:
                self._attempting().inexact()  # charged at a model nobody named
            self._reported.setdefault((named, model), Counter()).update(rises)
            self._spends(risen, turn=asked, model=model)

    def _tiered(
        self,
        request: Mapping[str, float],
        model: str,
        *,
        hour: float = 0.0,
        tier: str = "",
    ) -> dict[str, float]:
        """Which of one request's tokens are past a long-context line or at a dearer tier.

        Off the list the agent's run prices by, whose lines are the ones it counts
        (`hmz.harnessdrivers.engine.prices.Listing.tiered`) -- or, for an agent no run drives,
        the list as it is kept. `tier` is the service tier the request was served at, "" for the
        standard.
        """
        listing = self._agent.prices
        return (prices.tiered if listing is None else listing.tiered)(
            request, model, hour=hour, tier=tier, place=self._placed
        )

    @property
    def _placed(self) -> str:
        """Where the process up is priced as served from (:attr:`~.claude_billing.Billed.place`).

        A subscription's included use, at 1x, only once an init confirmed it: until then what
        it spends is priced at the geography its environment asks, as a process not known is.
        """
        held = self._held
        if held is None:
            return ""
        if (
            held.billed.basis is claude_billing.Basis.SUBSCRIPTION
            and not held.billed.confirmed
        ):
            return claude_billing.unresolved("", held.env).place
        return held.billed.place

    def _classifies(self, told: str) -> None:
        """Reads how the process about to start is billed, and tells the try under way.

        What `claude auth status` says through the launch the process will have, its command
        line's settings among it, with its effective environment (:func:`~.claude_billing.
        classify`); kept, with what its managed sources say of it, to compare every later read
        with (:meth:`_drifts`). Managed sources that moved while this was read leave the
        process unresolved: what was read of them is not what it starts under.

        Args:
          told: The settings its command line says.

        Raises:
          Unrecoverable: For a try a strict cost cap holds that the run's strictness cannot
            hold the process's spending to, before anything of it is sent (:meth:`_bills`).
        """
        status = self._authed(told)
        around = self._surrounding
        billed = claude_billing.classify(status, around, pinned=self.strictly_capped)
        invalid = ""
        if around.read and self._launched_under() != around.stamp:
            invalid = "its managed settings changed while how it is billed was read"
            billed = claude_billing.invalidated(billed, invalid, around)
        self._bills(billed)
        self._held = claude_billing.Held(
            around, told, status, around.stamp, billed, self.strictly_capped, invalid
        )
        self._fresh = True

    def _bills(self, billed: claude_billing.Billed) -> None:
        """Tells the try under way how its process is billed, refusing it where a cap cannot hold.

        Refused before the try is told anything: a try told it is accounted or not known would
        answer for what it spent with a cost not known, when it spent nothing at all.

        Raises:
          Unrecoverable: Where a strict cost cap holds the try and the run's strictness cannot
            take what the process spends, before anything of the try is sent.
        """
        counting = billed.counting
        if self.strictly_capped and not self._agent.strictness.holds(counting):
            held = (
                '; it is accounted, which strict_cost_caps = "accounted" admits'
                if counting is Counting.ACCOUNTED
                else ""
            )
            said = f"claude: what this turn spends cannot be counted exactly: {billed.why}{held}"
            raise Refused(1, ["claude"], "", said)
        # Told for good only once an init confirmed it: until a process says its init, what
        # an init says can still resolve how it is billed (a gateway, whatever signs it in),
        # and a try is told at that init (:meth:`_confirms`).
        if billed.confirmed:
            billed.charges(self._attempting())

    def _confirms(self, init: Mapping[str, Any]) -> None:
        """Reads how the process is billed again with what its `system/init` says.

        Said before the process's first request, so the try under way is told before it
        spends: a gateway only the init reveals is accounted from there, which a strict cap
        that takes only what is exact stops (:class:`~hmz.runtime.flowing.viewing.Uncounted`).
        """
        if self._held is not None:
            self._held = self._held.confirmed(init)
            self._held.billed.charges(self._attempting())

    def _spends(self, usage: Usage, **said: Any) -> None:
        """Charges a request as every session does, but not known where no init came first.

        A process says its `system/init` before its first request: a request reported by one
        that has not said it is spending under a classification nothing confirmed.
        """
        if self._held is not None and not self._held.billed.confirmed:
            (said.get("to") or self._attempting()).inexact()
        super()._spends(usage, **said)

    def _settles(self) -> None:
        """Reads the process's sign-in and managed settings again as a try of it ends.

        Each try launched here, however it ends. A difference from what the process launched
        under leaves the try not known where the process had begun to speak, and ends the
        process, so that the next try starts one classified afresh. A launch classified for a
        process that never started ran nothing and has nothing to read again: its
        classification goes, and the next try classifies its own.
        """
        if self._fresh:
            self._held, self._fresh = None, False
            return
        held = self._held
        if held is None or not self._drifts(held):
            return
        if held.billed.confirmed:
            self._attempting().inexact()
        self._shut()
        self._held = None

    def _drifts(self, held: claude_billing.Held) -> bool:
        """Whether what the command line cannot hold moved since the process launched.

        Its managed sources, which outrank the command line, and the credentials Claude
        stores itself: what `claude auth status` says through the same launch and settings.
        """
        return held.drifted(self._authed(held.told), self._stamped())

    def _stamped(self) -> str:
        """What the managed sources of the process up say of its classification, now.

        Read where the process reads them: its own copy of the server's settings, in its
        virtual home, once it has one. Nothing for a process whose layers nothing here reads.
        """
        if not self._surrounding.read:
            return ""
        if self._lodging is None and self._last_seen is not None:
            return self._last_seen
        at = None if self._lodging is None else self._lodging.at
        cache = None if at is None else Path(at) / "remote-settings.json"
        try:
            return claude_billing.stamp(ranked_managed(self._home(), cache))
        except Unreadable as failed:
            return f"unreadable: {failed}"  # never what a launch read

    def _launched_under(self) -> str:
        """What the account's managed sources say of the classification now, read afresh.

        The ones a process about to start reads: the account's own copy of the server's
        settings, which its virtual home is about to be given.
        """
        try:
            return claude_billing.stamp(ranked_managed(self._home()))
        except Unreadable as failed:
            return f"unreadable: {failed}"  # never what a launch read

    def _shut(self) -> None:
        """Ends the process up as every session does, what its managed sources said kept.

        Read before its virtual home goes with it, so that a try reading them again as it ends
        (:meth:`_settles`) reads what the process ran under, not a home no longer there.
        """
        if self._lodging is not None and self._held is not None:
            self._last_seen = self._stamped()
        super()._shut()

    def _authed(self, told: str) -> dict[str, Any]:
        """What `claude auth status --json` says, run as this session's process is run.

        Through the same launch: its account's environment, its virtual home, the machine and
        the directory it runs in, and the settings its command line says. Nothing for an
        answer that is not one, which classifies nothing.

        Args:
          told: The settings the process's command line says.
        """
        argv = ["claude", "--settings", told, "auth", "status", "--json"]
        try:
            launch, environ, home = self._spawning(argv)
            try:
                done = run(
                    launch,
                    env=environ,
                    cwd=starts_in(self),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                    stdin=subprocess.DEVNULL,
                )
            finally:
                if home is not None:
                    home.drop()
            said: object = json.loads(done.stdout) if done.returncode == 0 else None
        except Exception:  # noqa: BLE001 -- a probe failing any way is the one fact
            # Building its launch (its home, its callbacks), running it, or reading what it
            # said: however the probe fails, it said nothing a classification can rest on.
            return {}
        if not isinstance(said, dict):
            return {}
        answer = cast("dict[str, Any]", said)
        # Signed out, by its own account: whatever else it says is not how it is billed.
        return {} if answer.get("loggedIn") is False else answer

    def _around(self) -> claude_billing.Environment:
        """The effective environment of a process about to start, as Claude Code resolves it.

        Nothing read for a `claude` started on another machine, whose layers nothing here
        reads.
        """
        if not is_here(self._agent):
            return claude_billing.UNREAD
        try:
            managed_layers, ranked = layered(
                self._home(), self._project(), {"env": self._aliased()}
            )
        except Unreadable as failed:
            return claude_billing.unreadable(str(failed))
        return claude_billing.environment(managed_layers, ranked, self._environ())

    def _project(self) -> list[Mapping[str, Any]]:
        """The project's settings layers, as the Claude about to start reads them.

        Off the machine of the work, as its owner reads it: for a Claude that runs here on
        work of another machine, what this machine's mirror of it shows the CLI, rather than
        whatever the mirror holds before it fetches. One that the permission keeps from the
        session, by its name or by where a link of it leads, is no layer of its Claude's, which
        cannot read it either. What is refused to a session held to nothing is not known: the
        owner keeps Humanize's own directories, and nothing keeps that Claude from them.

        Raises:
          Unreadable: For a file that is there and cannot be read, or a machine that cannot be
            reached.
        """
        agent = self._agent
        if agent.runs is None and not agent.works_afar:
            return project_layers(Path(self._workspace()))
        layers: list[Mapping[str, Any]] = []
        for name in PROJECT:
            within = f".claude/{name}"
            if agent.permit is not None and not agent.permit.reads(within):
                continue
            there = f"{self._workspace()}/{within}"
            try:
                held = work_of(self, within)
            except OSError as failed:
                is_held = agent.permit is not None and agent.permit.fenced
                if is_held and getattr(failed, "kind", "") == "HarnessSandboxed":
                    continue
                raise Unreadable(there) from failed
            layers.append({} if held is None else parsed(held, there))
        return layers

    def _asked(self, model: str) -> str:
        """The model a request was asked of, where a report of its message names `model`.

        Behind an endpoint serving another vendor's model, where the process's choices of
        model were pointed at the agent's (:meth:`_aliased`), what a message says wrote it is
        whatever the endpoint calls the model that answered, which is no evidence of which
        was asked (:meth:`_strays`): where every choice points at one model, the request was
        asked of that one, as Claude's totals name it -- counted there as it comes; where
        they point at several, of none a message can tell, until the totals say. Anywhere
        else the message's name is the model's.

        Args:
          model: The model the report names, without the long-context mark, or "".

        Returns:
          The model to count it at, or "" for none.
        """
        if model and self._asked_of:
            return next(iter(self._asked_of)) if len(self._asked_of) == 1 else ""
        return model

    def _identified(self, named: str, model: str) -> str:
        """The model one message is counted at: the first its reports name, once and for all.

        One no report of which has named a model yet is counted naming none -- no model's
        long-context line read for it either -- until one does: what Claude's totals say of
        the answer is what says whose it was (:meth:`_settle`).

        Args:
          named: Claude's id for the message.
          model: The model this report names, without the long-context mark, or "".

        Returns:
          The model to count it at, or "" for none yet.
        """
        if known := self._served_by.get(named):
            return known
        if model:
            self._served_by[named] = model
        return model

    def _settle(
        self,
        risen: dict[str, Counter[str]],
        *,
        writing: dict[str, str] | None = None,
    ) -> tuple[dict[str, int], Usage, dict[str, Counter[str]]]:
        """Charges what the turn's totals say each model spent (:meth:`_tells_totals`).

        Args:
          risen: What the turn cost, model by model, as the `result` states it (:meth:`_spent`).
          writing: The latest message of each subagent still running, and the model each was
            counted at, for a result that leaves them running -- held open, or failing while
            they write; None for one that leaves nothing running.

        Returns:
          What each model spent in tokens, models that spent none omitted; what all of them
          were charged by kind, the one-hour writes and the long-context surcharges beside it;
          and what each model was charged so, as the attempt was told it.
        """
        models = self._tells_totals(risen, writing=writing or {})
        if writing is None:
            self._seen, self._served_by, self._served_at = {}, {}, {}
            self._opened, self._closed, self._done = set(), set(), set()
            self._pending = set()
        tokens = {
            model: total
            for model, said in risen.items()
            if (total := sum(said[kind] for kind in records.KINDS)) > 0
        }
        return tokens, records.usage(sum(models.values(), Counter[str]())), models

    def _tells_totals(
        self,
        risen: dict[str, Counter[str]],
        *,
        writing: Mapping[str, str] | None = None,
        stale: bool = False,
    ) -> dict[str, Counter[str]]:
        """Tells the attempt what Claude's totals say was spent, and whether that is exact.

        Each model is charged what its total rose by (:meth:`_rises`), with the one-hour part of
        its writes and the long-context and service-tier surcharges of the requests settled at
        it beside: the totals count every request that finished, and so they supersede what was
        counted of those requests live (`whole`). What a subagent still running is still
        writing -- a message the stream showed starting and not closing -- no total has yet:
        held back, and counted on as it was reported. A model whose total says it searched the
        web spent what no token counts and no price list here prices: not exact.

        Exact only where the requests the stream showed are the whole of what the totals hold:
        each request settled has an id, final usage a `message_delta` said, and one model whose
        total rose that its name can be (:func:`~.claude_records.candidates`); and at each
        model, the requests settled there add up, kind by kind, to exactly what its total rose
        by, and to the
        one-hour writes it states. Each request's surcharge and one-hour writes are then its
        own, and the charge is what was spent. Nothing is apportioned: anything else is not
        exact (:meth:`~hmz.harnessdrivers.engine.Attempt.inexact`), and neither is a
        request held back at a name the totals have not given that more than one model could
        have (:func:`~.claude_records.alike`); a latest message of a subagent still running
        that the stream neither showed closing nor still being written, charged at nothing;
        nor, against totals written down when a process ended (`stale`), a request it was
        still writing, charged at
        nothing beyond them, or one they do not hold, kept as it was reported, since they may
        be older than it.

        Args:
          risen: What each model spent since the last totals, models that spent none omitted.
          writing: The latest message of each subagent still running, and the model each was
            counted at, for totals that leave them running; empty for none.
          stale: Whether the totals were written down by a process that ended.

        Returns:
          What each model was charged by kind, with its one-hour writes and surcharges.
        """
        requests: dict[str, Counter[str]] = {}
        named: dict[str, str] = {}
        for (request, model), counted in self._reported.items():
            requests.setdefault(request, Counter()).update(counted)
            if model or request not in named:
                named[request] = model
        # Totals of a process that never said its `system/init`: spent under a classification
        # nothing confirmed, whatever they come to -- nothing among it.
        exact = stale or self._held is None or self._held.billed.confirmed
        going: set[str] = set()
        # Latest messages of subagents still running that the stream neither showed closing
        # nor showed being written: charged at nothing here, which is all that is known of
        # them, and counted on at the next totals, which say whether they hold them.
        pending: set[str] = set()
        for request in writing or {}:
            if request not in requests or request in self._closed:
                continue
            if request in self._opened:
                going.add(request)  # started and not closed: still being written
            else:
                pending.add(request)
                exact = False
        if stale:
            # What a process that ended was still writing: whether the totals it wrote down
            # hold it is not known, so it is charged at nothing beyond them.
            unclosed = {
                one
                for one in requests
                if one in self._opened and one not in self._closed
            }
            exact = exact and not unclosed
            pending |= unclosed
        mine: dict[str, list[str]] = {}
        for request in requests:
            if request in going or request in pending:
                continue
            if request in self._done:
                exact = False  # spans a settlement already made
                continue
            if not request or request not in self._closed:
                exact = False  # no id tells it apart, or what it came to was never said
            candidates = records.candidates(named[request], risen)
            if len(candidates) == 1:
                mine.setdefault(candidates[0], []).append(request)
                continue
            exact = False
            if stale and not candidates:
                going.add(request)  # perhaps spent after the totals were written down
        said: dict[str, Counter[str]] = {}
        for model, rise in risen.items():
            heard: Counter[str] = Counter()
            tiers: Counter[str] = Counter()
            for request in mine.get(model, []):
                whole = Counter(
                    {
                        kind: n
                        for kind, n in (self._seen.get(request) or Counter()).items()
                        if ">" not in kind
                    }
                )
                heard.update(whole)
                tiers.update(
                    self._tiered(
                        {kind: whole[kind] for kind in records.AS_IT_GOES},
                        model,
                        hour=whole[records.HOUR],
                        tier=records.tier_of(self._served_at.get(request, ("", ""))),
                    )
                )
                if self._hurried and not self._served_at.get(request, ("", ""))[0]:
                    exact = False  # asked to be fast, and nothing said how fast it was
            if any(heard[kind] != rise[kind] for kind in records.AS_IT_GOES) or (
                rise[records.HOUR] and heard[records.HOUR] != rise[records.HOUR]
            ):
                exact = False  # the requests settled here are not all its total holds
            if rise[records.SEARCHED]:
                exact = False  # it searched the web, which no price here prices
            # The one-hour writes, as the totals say them or else as the requests did, and never
            # more than the writes the totals settle.
            hour = min(rise[records.HOUR] or heard[records.HOUR], rise["cache_write"])
            # No surcharge on more of a kind than the totals settle: where they hold less than
            # its requests said, the charge is not exact above, and a surcharge on what they
            # dropped would charge for what was never spent.
            said[model] = Counter(
                {kind: rise[kind] for kind in records.AS_IT_GOES}
            ) + Counter(
                {
                    mark: min(n, rise[kind] if kind in records.AS_IT_GOES else hour)
                    for mark, n in tiers.items()
                    for kind in (mark.partition(">")[0],)
                }
            )
            if hour:
                said[model][records.HOUR] = hour
            # Served from where its process is priced: every kind of what the totals settle,
            # whether or not the stream showed a request of it, as :meth:`_tiered` marks one
            # -- which multiplies all the model comes to, its one-hour writes among it.
            if place := self._placed:
                for kind in records.AS_IT_GOES:
                    if said[model][kind] > 0:
                        said[model][f"{kind}>@{place}"] = said[model][kind]
        kept: dict[str, Counter[str]] = {}
        for (request, model), counted in self._reported.items():
            if request in going:
                kept.setdefault(model, Counter()).update(counted)
                if model not in self._counted and model == records.undated(model):
                    exact = False  # held back at a name more than one model could have
        attempt = self._attempting()
        if not exact:
            attempt.inexact()
        attempt.states(
            {model: records.usage(spent) for model, spent in said.items()},
            Usage(),
            {model: records.usage(counted) for model, counted in kept.items()},
            whole=True,
        )
        # What crossed the wire beyond what was counted live of the requests these totals
        # settle: what is pending is netted once the totals that settle it are read.
        whole = sum(risen.values(), Counter[str]())
        settled = sum(
            (
                counted
                for part, counted in self._reported.items()
                if part[0] not in going and part[0] not in pending
            ),
            Counter[str](),
        )
        owed = {
            kind: tokens
            for kind in set(whole) - {records.SEARCHED}
            if ">" not in kind and (tokens := whole[kind] - settled[kind]) > 0
        }
        self._done |= {
            one for one in requests if one not in going and one not in pending
        }
        self._pending = pending
        self._reported = {
            part: Counter(counted)
            for part, counted in self._reported.items()
            if part[0] in going or part[0] in pending
        }
        if owed:
            # Not a turn of the model: the requests it is settling up for have each been
            # counted already, and counting this as one more would put a turn in the average
            # that never happened.
            self._metered(records.usage(owed), turn=False)
        return said

    def _charge(
        self, said: dict[str, Any], *, holding: bool = False
    ) -> tuple[dict[str, int], Usage, dict[str, Usage]]:
        """Meter each reply now. Report the sum once on the turn's last answer.

        Returns:
          What the answer cost in tokens by model, by kind, and by model and kind -- a result
          held open adding to the answer it is held for.
        """
        work = self._background
        risen = self._spent(said)
        writing = (
            dict(work.latest.values())
            if work is not None and work.outstanding
            else None
        )
        tokens, cost, models = self._settle(risen, writing=writing)
        if work is not None:
            work.tokens.update(tokens)
            work.usage = work.usage + cost
            for model, spent in models.items():
                work.models.setdefault(model, Counter()).update(spent)
            if not holding:
                tokens, work.tokens = work.tokens, Counter()
                cost, work.usage = work.usage, Usage()
                models, work.models = work.models, {}
        return (
            tokens,
            cost,
            {model: records.usage(spent) for model, spent in models.items()},
        )

    def _strays(self, spent: dict[str, int]) -> list[str]:
        """What to say where a model of Anthropic's spent part of a turn pointed away from them.

        What :meth:`_aliased` is there to prevent, said where it happens anyway -- a choice of
        model this Claude Code makes that nothing here knew to point. Read off what the turn
        spent by model, which is what Claude asked for and from whom: what a message says
        wrote it is whatever the endpoint calls the model, and Claude Code says nothing on
        its stream of a subagent that answers without reaching for a tool.

        Args:
          spent: Tokens spent this turn, per model, as :meth:`_spent` counts them.

        Returns:
          A warning for each such model, once a session.
        """
        if not self._aliasing:
            return []
        said: list[str] = []
        # A model a choice was pointed at is no stray: the account's own, for its subagents.
        chosen = set(self._aliasing.values())
        for model in spent:
            if (
                model in self._strayed
                or model in chosen
                or not anthropic(model)
                or not model
            ):
                continue
            self._strayed.add(model)
            said.append(
                f"{model} answered part of this turn, which runs on "
                f"{self._runs_on(self._surroundings())}"
            )
        return said

    def _held_around(self, *, after: bool = False) -> bool:
        """Reads how the process up is billed around a control request, telling the try.

        Read again (:meth:`_drifts`): before the ask, a classification an init confirmed is
        told to the try, and one no init confirmed leaves it not known; either read finding
        the billing moved leaves it not known (:meth:`_control`, which ends the process).

        Args:
          after: Whether this is the read as the ask ends.

        Returns:
          Whether its billing moved.
        """
        held = self._held
        if held is None:
            return False
        if (self.strictly_capped and not held.pinned) or self._drifts(held):
            # Unpinned under a cap that came on since it launched, or its billing moved: what it
            # drains from here is not the classification's, priced as a process not known is.
            why = "its billing moved since it launched"
            self._held = replace(
                held,
                billed=replace(
                    claude_billing.invalidated(held.billed, why, held.env),
                    confirmed=held.billed.confirmed,
                ),
                invalid=why,
            )
            self._attempting().inexact()
            return True
        if not after:
            if held.billed.confirmed:
                held.billed.charges(self._attempting())
            else:
                self._attempting().inexact()
        return False
