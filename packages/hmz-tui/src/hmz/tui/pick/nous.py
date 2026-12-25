"""The nous page of `/settings`: what agents think with, and where a turn goes from each.

A nous, a graph of nodes and a node are each written on a form of their own, drawn from and
checked against every nous the daemon has, and the nous one names is picked from one list of the
virtual ones and the concrete ones (:class:`Places`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on, work
from textual.widgets import Input, Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui._internal.model.accounts import AUTO
from hmz.tui._internal.model.agents import parted
from hmz.tui._internal.model.nous import (
    DEFAULT,
    Graph,
    Node,
    Nous,
    graph_of,
    loops,
    names_of,
)
from hmz.tui._internal.model.nous import shown as graph_shown
from hmz.tui._internal.model.nous import spec as nous_spec
from hmz.tui._internal.words import t

from .agents import _EFFORT
from .calls import _UNREACHED, _rpc
from .form import _OPENS_ONTO, _STEPS, Form, Question
from .marks import _DOT, _TAKES_AWAY, _worded, bad, iffy
from .pages import _NOUS, Pages
from .sheet import _ACT_ADD, _ACT_REMOVE, Action, Key, Picks

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

__all__ = ["GraphForm", "NodeForm", "NousForm", "NousPage", "Places"]


#: What separates the two halves of a row's id where it is made of two names -- a CLI and
#: an account of it. A byte no name has in it, since either half may hold anything.
_HALVES = "\x1f"


#: How many times over a turn may be tried again, and how long the retrying may be given.
#: Values to pick from rather than a number to type: a list says what is sensible, and a text
#: box for an integer is a text box to validate.
_TRIES = (0, 1, 2, 3, 5, 8, 13, 21)
_FOR = (0.0, 30.0, 60.0, 300.0, 900.0, 3600.0)

#: The rows a step is tried again by, on the sheet a step is written on.
_HOW_MANY = "tries"
_POLICY = "policy"
_HOW_LONG = "for"


def _lasting(seconds: float) -> str:
    """How long something may go on for, as a row of a sheet says it."""
    if not seconds:
        return t("no limit")
    if seconds < 60:  # noqa: PLR2004 -- a minute, in the units the number is in
        return f"{seconds:.0f}s"
    return f"{seconds / 60:.0f}m"


#: What a row of the list of nous is put up under when the account it is of has not said
#: what it runs: this, then the CLI and the account either side of :data:`_HALVES`.
_UNASKED = "\x1d"


class Places(Picks):
    """Which nous: the virtual ones written, then every concrete one there is -- one list.

    One list rather than three questions in a row. A concrete nous is a CLI, an account and a
    model together, and somebody looking for one knows it by any of them -- `opus`, `work`,
    `codex` -- which a search of one list finds and a walk of three sheets makes them answer in
    order. An account that has not said what it runs is a row of its own, and choosing it
    asks.
    """

    def __init__(
        self,
        clis: Mapping[str, Any],
        asked: str,
        current: str = "",
        *,
        daemon: str,
        named: Sequence[str] = (),
    ) -> None:
        """Initializes the choosing.

        Args:
          clis: The CLIs installed on the daemon's machine, each account they run as and its
            models, as `flows.backends` answers them.
          asked: What the sheet asks.
          current: The nous in force now, which the tick goes against.
          daemon: The daemon whose CLIs these are, by name: the one an account is asked of.
          named: The virtual nous that may be chosen too, listed first.
        """
        super().__init__(current)
        self.asked = asked
        self.about = t(
            "A concrete nous is a CLI, an account and a model; "
            "a virtual nous is a name for a graph of others. "
            "Search by any of them."
        )
        self._clis = dict(clis)
        self._daemon = daemon
        self._named = tuple(named)
        self._asking = ""
        self._said = ""

    def rows(self) -> list[tuple[str, str, str]]:
        """The virtual nous, then every concrete one by CLI and account, and those not asked."""
        listed = [(one, one, t("Virtual nous")) for one in self._named]
        for cli in sorted(self._clis):
            for account in _accounts_of(self._clis, cli):
                name = str(account.get("name") or "")
                # What each account last said it runs, as the daemon keeps it: drawing the
                # list starts no CLI.
                models = account.get("models") or ()
                if not models:
                    whose = f"{cli}@{name}" if name else cli
                    listed.append(
                        (
                            f"{_UNASKED}{cli}{_HALVES}{name}",
                            f"{whose}/…",
                            t(
                                "its models are not listed yet; picking it asks "
                                "for them"
                            ),
                        )
                    )
                    continue
                for model in models:
                    spec = nous_spec(cli, str(model.get("name") or ""), name)
                    listed.append(
                        (spec, spec, ", ".join(map(str, model.get("efforts") or ())))
                    )
        return listed

    def nothing(self) -> str:
        """What came of asking, or that there is nothing to choose."""
        if self._asking:
            return t("Asking {name} for models…", name=escape(self._asking))
        if self._said:
            return self._said
        return "" if self._rows else t("no CLI installed here has a model to offer")

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Answers with the nous, or asks an account that has not said what it runs.

        Args:
          event: What was chosen.
        """
        # All of it answered here: the list's own would answer an account asked with its row.
        event.prevent_default()
        held = str(event.option.id).removeprefix("=")
        if held.startswith(_UNASKED):
            cli, _, account = held.removeprefix(_UNASKED).partition(_HALVES)
            self._asks(cli, account)
            return
        self.dismiss(held)

    @work
    async def _asks(self, cli: str, account: str) -> None:
        """Asks the daemon to ask one account what it runs, and puts up what it said.

        Args:
          cli: The backend.
          account: The account, or "" for the one the daemon's machine is signed into.
        """
        import asyncio

        from rich.text import Text

        if self._asking:
            return
        self._asking, self._said = f"{cli}@{account}" if account else cli, ""
        self._fill()
        why = ""
        try:
            await asyncio.to_thread(
                _rpc,
                self._daemon,
                "accounts.models",
                {"cli": cli, "name": account},
                writes=True,
            )
            said = await asyncio.to_thread(_rpc, self._daemon, "flows.backends")
        except _UNREACHED as failed:
            # As plain words: what a CLI says on its way out is often coloured for a
            # terminal, and escape codes read into markup are markup nobody wrote.
            why = Text.from_ansi(str(failed)).plain.strip() or type(failed).__name__
        else:
            self._clis = dict(said.get("clis") or {})
        runs = any(
            one.get("models")
            for one in _accounts_of(self._clis, cli)
            if one.get("name") == account
        )
        self._asking = ""
        self._said = bad(escape(why)) if why else "" if runs else t("No models listed")
        self._rows = None
        self._fill()


def _accounts_of(clis: Mapping[str, Any], cli: str) -> list[Mapping[str, Any]]:
    """Every account one CLI runs as, as `flows.backends` answers them: its machine's own first.

    Args:
      clis: The CLIs, as `flows.backends` answers them.
      cli: The CLI.
    """
    held: object = clis.get(cli)
    found: object = (
        cast("Mapping[str, Any]", held).get("accounts")
        if isinstance(held, Mapping)
        else None
    )
    rows = cast("list[object]", found) if isinstance(found, list) else []
    return [cast("Mapping[str, Any]", one) for one in rows if isinstance(one, Mapping)]


def _tried(tries: int) -> str:
    """How many times over a failed turn is tried again, as its row says it."""
    return str(tries) if tries else "none"


#: The rows of the nous form, the graph form and the node form, by the id each is put up
#: under. A node of the graph form is its id after :data:`_NODE`, and an edge of the node form
#: its fault class after :data:`_ON`.
_NAME, _CHOOSE, _OF_GRAPH, _THEN = "name", "choose", "graph", "then"
_START, _NODE, _ADD_NODE = "start", "node:", "add"
_ID, _KIND, _USE, _BALANCE, _AMONG, _SPREAD, _ON = (
    "id",
    "kind",
    "use",
    "balance",
    "among",
    "spread",
    "on:",
)

#: The edge a failure with any fault no other edge names follows.
_ANY = "*"

#: An edge to no node, which is the graph failing with that fault: no word, so no node's id.
_NO_EDGE = "—"

#: A balance node that tries every nous it picks among before it fails.
_EVERY = "all"


def _ordered(graph: Graph) -> list[Node]:
    """A graph's nodes in order from its start, each before the nodes its edges go on to."""
    seen: dict[str, Node] = {}

    def visit(at: str) -> None:
        node = graph.node(at)
        if node is None or node.id in seen:
            return
        seen[node.id] = node
        for _, to in node.on:
            visit(to)

    visit(graph.start)
    return [*seen.values(), *(one for one in graph.nodes if one.id not in seen)]


def _node_said(node: Node) -> str:
    """One node as a row says it: its nous, or its strategy and its nous with their weights."""
    if node.use:
        return node.use
    among = ", ".join(f"{name}×{weight}" for name, weight in node.among)
    if node.spread:
        return t(
            "{balance}: {among}, {spread} at most",
            balance=node.balance,
            among=among,
            spread=node.spread,
        )
    return f"{node.balance}: {among}"


def _graph_said(graph: Graph | None) -> str:
    """A graph as a row says it: its nodes in order from the start, or `none`."""
    if graph is None:
        return t("none")
    return " → ".join(_node_said(one) for one in _ordered(graph))


def _nous_said(one: Nous) -> str:
    """One nous as its row says it: which kind, how it is tried again, its graph, its then."""
    tries = (
        t("once")
        if not one.tries
        else t("{n} more goes, {policy}", n=one.tries, policy=one.policy)
    )
    graph = (
        (t("graph {graph}", graph=_graph_said(one.graph)),)
        if one.graph is not None
        else ()
    )
    return _DOT.join(
        (
            t("Virtual") if one.virtual else t("Concrete"),
            tries,
            t("at most {time}", time=_lasting(one.timeout))
            if one.timeout
            else t("no limit"),
            *graph,
            t("then {graph}", graph=_graph_said(one.then)),
        )
    )


def _nous_of(said: Mapping[str, Any]) -> Nous:
    """One nous as `nous.list` answers it.

    Args:
      said: The nous, as the daemon answered it; what this does not know is left alone.

    Raises:
      TypeError: For a graph of a shape this interface cannot read.
    """
    return Nous(
        str(said.get("name") or ""),
        tries=int(said.get("tries") or 0),
        policy=str(said.get("policy") or DEFAULT),
        timeout=float(said.get("timeout") or 0),
        graph=graph_of(said.get("graph")),
        then=graph_of(said.get("then")),
    )


def _renamed(one: Nous, was: str, name: str) -> Nous:
    """One nous with a virtual nous it is or names called by another name."""

    def moved(graph: Graph | None) -> Graph | None:
        if graph is None:
            return None
        return replace(
            graph,
            nodes=tuple(
                replace(
                    node,
                    use=name if node.use == was else node.use,
                    among=tuple(
                        (name if member == was else member, weight)
                        for member, weight in node.among
                    ),
                )
                for node in graph.nodes
            ),
        )

    return replace(
        one,
        name=name if one.name == was else one.name,
        graph=moved(one.graph),
        then=moved(one.then),
    )


#: What a graph is checked as the graph of where the nous it is of has no name a nous could
#: have yet: a word, so a name a virtual nous could have, and said in what is wrong with it.
_UNNAMED = "nous"

#: A name a virtual nous could have, as far as it can be told without the harnesses.
_WORDED = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")

#: How the refusals of nous naming one another end: what the nous written down say of one
#: another, which the nous the page holds unsaved may say otherwise
#: (:func:`hmz.model.nous.loops`).
_AMONG_THEM = (" comes round", ", which is no nous written down")


class _Book:
    """The nous of one daemon as the nous forms are drawn from and checked against.

    One `nous.list` and one `flows.backends`, read off the event loop once as the page opens
    and handed down from form to form: the ways of waiting and picking, the fault classes, the
    CLIs a concrete nous is chosen out of. What a form holds is checked by `nous.check`, as the
    daemon would write it, so that what is refused here is refused there in its words -- but
    for a virtual nous only the page holds yet, which the daemon cannot know of until /settings
    is saved: a nous naming one is kept as written, and the save says what the daemon says.
    """

    def __init__(
        self,
        daemon: str,
        listed: Mapping[str, Any],
        clis: Mapping[str, Any],
        held: Sequence[Nous] = (),
    ) -> None:
        """Holds what was read.

        Args:
          daemon: The daemon, by name.
          listed: What its `nous.list` answered.
          clis: What its `flows.backends` answered as `clis`.
          held: Every nous the page holds, saved or not.
        """
        self.daemon = daemon
        self.clis: Mapping[str, Any] = clis
        self._listed = listed
        self._held = list(held)
        try:
            saved = [_nous_of(one) for one in listed.get("nous") or ()]
        except TypeError:
            saved = []
        #: Whether the page holds the nous otherwise than the daemon has them written.
        self._differs = saved != self._held

    @property
    def default(self) -> str:
        """How a failed turn waits where nobody said."""
        return str(self._listed.get("default") or DEFAULT)

    def policies(self) -> list[tuple[str, str]]:
        """Every way of waiting, by name, with what it is."""
        return _named_abouts(self._listed.get("policies"))

    def strategies(self) -> list[tuple[str, str]]:
        """Every way a balance node picks, by name, with what it picks."""
        return _named_abouts(self._listed.get("strategies"))

    def faults(self) -> list[str]:
        """What a node's edges may be named after: every fault class, and `*` for any."""
        return [str(one) for one in self._listed.get("faults") or ()]

    def check(
        self, one: Nous, others: Sequence[Nous] | None = None
    ) -> tuple[Nous | None, str]:
        """One nous as the daemon would write it, or why it would refuse it.

        Asks the daemon (`nous.check`): called off the event loop. Where the daemon refuses
        it only for what the nous written down say of one another, and the page holds them
        otherwise, it is the nous the page holds that it is checked beside instead.

        Args:
          one: The nous.
          others: Every other nous the page holds, renames made, or None for those it held
            as the book was made.

        Returns:
          The nous, its name and the nous its graphs name spelled as they are written, and ""
          -- or None and why not. One checked beside the nous the page holds comes back as
          it was typed.
        """
        try:
            said = _rpc(
                self.daemon,
                "nous.check",
                {
                    "name": one.name,
                    "tries": one.tries,
                    "policy": one.policy,
                    "timeout": one.timeout,
                    "graph": graph_shown(one.graph),
                    "then": graph_shown(one.then),
                },
            )
        except _UNREACHED as why:
            if not (self._differs and str(why).endswith(_AMONG_THEM)):
                return None, str(why)
            return self._among(one, others)
        listed: list[Mapping[str, Any]] = [
            cast("Mapping[str, Any]", row)
            for row in cast("list[object]", said.get("nous") or [])
            if isinstance(row, Mapping)
        ]
        found = next((row for row in listed if row.get("name") == one.name), None)
        if found is None and listed and one.says():
            # Spelled otherwise than it was typed: the one a write would put last.
            found = listed[-1]
        try:
            return (_nous_of(found) if found is not None else one), ""
        except TypeError as why:
            return None, str(why)

    def _among(
        self, one: Nous, others: Sequence[Nous] | None
    ) -> tuple[Nous | None, str]:
        """One nous checked beside the nous the page holds rather than those written down.

        Args:
          one: The nous.
          others: Every other nous the page holds, or None for those it held.
        """
        held = {
            other.name: other
            for other in (self._held if others is None else others)
            if other.name != one.name
        }
        if one.says():
            held[one.name] = one
        try:
            loops(held)
        except ValueError as why:
            return None, str(why)
        return one, ""

    def graph(
        self, owner: str, graph: Graph, *, then: bool
    ) -> tuple[Graph | None, str]:
        """One graph as the daemon would write it for its nous, or why it would refuse it.

        Called off the event loop.

        Args:
          owner: The nous it is of, which what is wrong with it names, or "" for one not
            named yet.
          graph: The graph.
          then: Whether it is that nous's then rather than its graph.

        Returns:
          The graph, its nous spelled as they are written, and "" -- or None and why not.
        """
        concrete = "/" in owner
        name = owner if concrete or _WORDED.fullmatch(owner) else _UNNAMED
        made, why = self.check(
            Nous(
                name,
                graph=None if concrete else graph,
                then=graph if then or concrete else None,
            )
        )
        if made is None:
            return None, why
        return (made.then if then or concrete else made.graph) or graph, ""


def _named_abouts(said: object) -> list[tuple[str, str]]:
    """Each `{name, about}` of a list the daemon answered, as a pair."""
    rows = cast("list[object]", said) if isinstance(said, list) else []
    return [
        (
            str(cast("dict[str, Any]", one).get("name") or ""),
            str(cast("dict[str, Any]", one).get("about") or ""),
        )
        for one in rows
        if isinstance(one, dict)
    ]


class NousForm(Form["Nous | str"]):
    """Everything about one nous, on one form: its name, how it is tried again, its graphs.

    The name is typed, or chosen from every concrete nous the accounts and installed harnesses
    run, with an effort picked beside it; a name with no `/` is a virtual nous, which has a
    graph. Its tries, wait policy and limit are stepped where they stand, and its graph and its
    then each open the graph form.

    Held until `/settings` is saved, as the rest of the page is. On a virtual nous already
    written the name renames it; taking a nous away is a button beside the one that keeps it.
    """

    def __init__(
        self,
        book: _Book,
        one: Nous | None = None,
        *,
        held: Sequence[Nous] = (),
    ) -> None:
        """Initializes the form on a nous, or on nothing for one being added.

        Args:
          book: The daemon's nous, which a concrete nous is chosen out of and this one is
            checked against.
          one: The nous as the page holds it now, or None to add one.
          held: Every nous the page holds, which this one is checked beside.
        """
        super().__init__()
        self._book = book
        self._unwritten = one is None
        start = one or Nous("", policy=book.default)
        self._from = start.name
        self._renames = start.virtual
        self._others = [other for other in held if other.name != start.name]
        self._graph: Graph | None = start.graph
        self._then: Graph | None = start.then
        self._timeout = start.timeout
        self._typed_in = {
            _NAME: start.name,
            _HOW_MANY: _tried(start.tries),
            _POLICY: start.policy,
            _HOW_LONG: _lasting(start.timeout),
        }

    def _said_name(self) -> str:
        return self._typed_in[_NAME].strip()

    def _concrete(self) -> bool:
        return "/" in self._said_name()

    def _parts(self) -> tuple[str, str, str, str] | None:
        """The concrete nous named: its CLI, model, account and effort, or None for none."""
        if not self._concrete():
            return None
        whose, _, rest = self._said_name().partition("/")
        cli, _, provider = whose.partition("@")
        model, effort = parted(rest)
        if not (cli.strip() and model.strip()):
            return None
        return cli.strip(), model.strip(), provider.strip(), effort.strip()

    def _efforts(self) -> list[str]:
        """The efforts the concrete nous named runs at, `auto` first."""
        parts = self._parts()
        if parts is None:
            return []
        cli, model, provider, effort = parts
        found = next(
            (
                one.get("efforts") or ()
                for account in _accounts_of(self._book.clis, cli)
                if account.get("name") == provider
                for one in account.get("models") or ()
                if one.get("name") == model
            ),
            (),
        )
        return list(
            dict.fromkeys((AUTO, *map(str, found), *((effort,) if effort else ())))
        )

    def asked(self) -> list[Question]:
        """The name, how it is tried again, and its graphs."""
        said = dict(self._book.policies()).get(self._typed_in[_POLICY])
        naming = self._unwritten or self._renames
        return [
            *(
                (
                    Question(
                        _NAME,
                        t("Name"),
                        t(
                            "a concrete nous as "
                            "HARNESS[@ACCOUNT]/MODEL[:EFFORT], or a name for a "
                            "virtual nous"
                        )
                        if self._unwritten
                        else t("renames this virtual nous"),
                        needed=not self._said_name(),
                    ),
                )
                if naming
                else ()
            ),
            *(
                (
                    Question(
                        _CHOOSE,
                        t("Choose"),
                        t(
                            "opens the list of concrete nous the accounts and "
                            "installed CLIs run"
                        ),
                        _OPENS_ONTO,
                    ),
                )
                if self._unwritten
                else ()
            ),
            *(
                (
                    Question(
                        _EFFORT,
                        t("Effort"),
                        t("how hard the model is asked to think"),
                        _STEPS,
                    ),
                )
                if self._unwritten and self._concrete()
                else ()
            ),
            Question(
                _HOW_MANY,
                t("Tries"),
                t("how many more times a turn that fails is tried"),
                _STEPS,
            ),
            Question(
                _POLICY,
                t("Wait"),
                _worded(said)
                if said
                else t("how long is waited between one try and the next"),
                _STEPS,
            ),
            Question(
                _HOW_LONG,
                t("Limit"),
                t("the longest a turn is tried again for"),
                _STEPS,
            ),
            *(
                ()
                if self._concrete()
                else (
                    Question(
                        _OF_GRAPH,
                        t("Graph"),
                        t("what this virtual nous is: nodes tried along their edges"),
                        _OPENS_ONTO,
                        needed=self._graph is None,
                    ),
                )
            ),
            Question(
                _THEN,
                t("Then"),
                t("where a turn goes once its tries are spent, in a new conversation"),
                _OPENS_ONTO,
            ),
        ]

    def shown(self, one: Question) -> str:
        """What a row holds: the effort of the name, a graph in order from its start."""
        if one.held == _CHOOSE:
            return ""
        if one.held == _EFFORT:
            parts = self._parts()
            return (parts[3] if parts else "") or AUTO
        if one.held == _OF_GRAPH:
            return _graph_said(self._graph)
        if one.held == _THEN:
            return _graph_said(self._then)
        return super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The efforts, and the rungs of trying again."""
        if held == _EFFORT:
            return self._efforts()
        if held == _HOW_MANY:
            return [_tried(one) for one in sorted({*_TRIES, self._tries()})]
        if held == _POLICY:
            return [name for name, _ in self._book.policies()]
        if held == _HOW_LONG:
            return [_lasting(one) for one in sorted({*_FOR, self._timeout})]
        return ()

    def _tries(self) -> int:
        said = self._typed_in[_HOW_MANY]
        return int(said) if said.isdigit() else 0

    def stepped(self, held: str) -> None:
        """Writes an effort picked into the name, which is where an effort is kept."""
        if held != _EFFORT:
            return
        picked = self._typed_in.pop(_EFFORT)
        parts = self._parts()
        if parts is not None:
            cli, model, provider, _ = parts
            self._typed_in[_NAME] = nous_spec(cli, model, provider, picked)

    def beside(self) -> list[Action]:
        """Taking it away, for a nous already written."""
        if self._unwritten:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this nous once the settings are saved"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def done_about(self) -> str:
        """What answering it does, which is hold it."""
        return t("keeps this nous, written once /settings is saved")

    def opens(self, held: str) -> None:
        """Opens the list of concrete nous, or the graph form on its graph or its then."""
        self._chooses(held)

    @work
    async def _chooses(self, held: str) -> None:
        """Asks which nous, or what graph, and holds the answer.

        Args:
          held: The row opened.
        """
        if self.opening():
            return
        showing = self._interface()
        try:
            if held == _CHOOSE:
                chosen: object = await showing.push_screen_wait(
                    Places(
                        self._book.clis,
                        t("Pick a concrete nous"),
                        self._said_name(),
                        daemon=self._book.daemon,
                    )
                )
            else:
                chosen = await showing.push_screen_wait(
                    GraphForm(
                        self._book,
                        self._graph if held == _OF_GRAPH else self._then,
                        owner=self._said_name(),
                        named=[
                            one.name
                            for one in self._others
                            if one.virtual and one.name != self._said_name()
                        ],
                        then=held == _THEN,
                    )
                )
        finally:
            self.opened()
        if chosen is None:
            return
        if held == _CHOOSE:
            self._typed_in[_NAME] = str(chosen)
        else:
            graph = None if isinstance(chosen, str) else chosen
            if held == _OF_GRAPH:
                self._graph = graph
            else:
                self._then = graph
        self._wrong = ""
        self.changed()
        self.kept(held)
        self._fill()

    def _ask(self) -> None:
        """Says which nous this is, and what a nous is."""
        self.query_one("#asked", Label).update(
            t("New nous") if self._unwritten else escape(self._from)
        )
        self.query_one("#about", Label).update(
            t(
                "What an agent thinks with: a concrete nous, or a "
                "virtual one that stands for a graph. A turn that "
                "fails is tried again as it says, then goes to its "
                "then."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the nous, once it is one the daemon would take."""
        name = self._said_name()
        made = Nous(
            name,
            self._tries(),
            self._typed_in[_POLICY],
            next(
                (one for one in _FOR if _lasting(one) == self._typed_in[_HOW_LONG]),
                self._timeout,
            ),
            None if self._concrete() else self._graph,
            self._then,
        )
        self._wrong = ""
        if not name:
            self._wrong = t("A name is needed.")
        elif self._renames and self._concrete():
            self._wrong = t(
                "{name} is written as a concrete nous, so it "
                "cannot name a virtual one.",
                name=repr(name),
            )
        if self._wrong:
            self._fill()
            return
        self._checks(made)

    @work(exclusive=True)
    async def _checks(self, made: Nous) -> None:
        """Asks the daemon whether it would take the nous, and answers with it if it would.

        Args:
          made: The nous as the form holds it.
        """
        import asyncio

        others = self._others
        if self._renames and made.name != self._from:
            others = [_renamed(one, self._from, made.name) for one in others]
        checked, self._wrong = await asyncio.to_thread(self._book.check, made, others)
        if checked is None:
            pass
        elif checked.name in {one.name for one in others}:
            self._wrong = t("{name} is there already.", name=checked.name)
        elif not checked.says():
            self._wrong = t(
                "{name} says nothing; give it more tries or a then.", name=checked.name
            )
        if self._wrong or checked is None:
            self._fill()
            return
        self.dismiss(checked)


class GraphForm(Form["Graph | str"]):
    """One graph, on one form: its start node, a row per node, and a row to add one.

    A node opens the node form, which changes it or takes it away; taking one away takes the
    edges to it with it. A graph with no nodes is no graph -- a then that goes nowhere.
    """

    def __init__(
        self,
        book: _Book,
        graph: Graph | None,
        *,
        owner: str,
        named: Sequence[str] = (),
        then: bool = False,
    ) -> None:
        """Initializes the form on a graph, or on none.

        Args:
          book: The daemon's nous, which a node's nous is chosen out of and the graph is
            checked against.
          graph: The graph, or None for none yet.
          owner: The nous it is of, which what is wrong with it names, or "" for one not
            named yet.
          named: The virtual nous a node may use.
          then: Whether it is a then, which may be taken away.
        """
        super().__init__()
        self._book = book
        self._owner = owner
        self._named = tuple(named)
        self._is_then = then
        self._graph_nodes: list[Node] = list(graph.nodes) if graph is not None else []
        self._typed_in = {_START: graph.start if graph is not None else ""}

    def _ids(self) -> list[str]:
        return [one.id for one in self._graph_nodes]

    def asked(self) -> list[Question]:
        """The start, a row per node, and one to add another."""
        return [
            *(
                (
                    Question(
                        _START,
                        t("Start"),
                        t("the node a turn is taken at first"),
                        _STEPS,
                    ),
                )
                if self._graph_nodes
                else ()
            ),
            *(
                Question(f"{_NODE}{one.id}", one.id, _edges_said(one), _OPENS_ONTO)
                for one in self._graph_nodes
            ),
            Question(
                _ADD_NODE,
                t("Add node"),
                t(
                    "a use node naming one nous, or a balance node "
                    "picking among several"
                ),
                _OPENS_ONTO,
                needed=not self._graph_nodes,
            ),
        ]

    def shown(self, one: Question) -> str:
        """What a node is, as the page says it."""
        if one.held.startswith(_NODE):
            node = next(
                (n for n in self._graph_nodes if n.id == one.held.removeprefix(_NODE)),
                None,
            )
            return _node_said(node) if node is not None else ""
        if one.held == _ADD_NODE:
            return ""
        return super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The nodes, for the start."""
        return self._ids() if held == _START else ()

    def beside(self) -> list[Action]:
        """Taking a then away, where there is one."""
        if not (self._is_then and self._graph_nodes):
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes the then: a turn goes nowhere once its tries are spent"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("keeps this graph on the nous form")

    def opens(self, held: str) -> None:
        """Opens the node form on a node, or on a node to add."""
        self._edits(held)

    @work
    async def _edits(self, held: str) -> None:
        """Asks what one node is, and holds it, its edges following a new id.

        Args:
          held: The row opened.
        """
        if self.opening():
            return
        was = next(
            (one for one in self._graph_nodes if f"{_NODE}{one.id}" == held), None
        )
        try:
            chosen = await self._interface().push_screen_wait(
                NodeForm(
                    self._book,
                    was,
                    taken=[one for one in self._ids() if was is None or one != was.id],
                    named=self._named,
                    owner=self._owner,
                    then=self._is_then,
                )
            )
        finally:
            self.opened()
        if chosen is None or chosen == was:
            return
        start = self._typed_in[_START]
        if isinstance(chosen, str):
            if was is None:
                return
            gone = was.id
            self._graph_nodes = [
                replace(one, on=tuple((f, to) for f, to in one.on if to != gone))
                for one in self._graph_nodes
                if one.id != gone
            ]
            if start == gone:
                start = self._graph_nodes[0].id if self._graph_nodes else ""
            held = _ADD_NODE
        elif was is None:
            self._graph_nodes.append(chosen)
            start = start or chosen.id
            held = f"{_NODE}{chosen.id}"
        else:
            self._graph_nodes = [
                chosen
                if one.id == was.id
                else replace(
                    one,
                    on=tuple(
                        (f, chosen.id if to == was.id else to) for f, to in one.on
                    ),
                )
                for one in self._graph_nodes
            ]
            start = chosen.id if start == was.id else start
            held = f"{_NODE}{chosen.id}"
        self._typed_in[_START], self._wrong = start, ""
        self.changed()
        self.kept(held)
        self._fill()

    def _ask(self) -> None:
        """Says whose graph this is, and what one is."""
        self.query_one("#asked", Label).update(
            f"{escape(self._owner or t('this nous'))}: "
            f"{t('Then') if self._is_then else t('Graph')}"
        )
        self.query_one("#about", Label).update(
            t(
                "A turn starts at the start node. A node that "
                "fails follows the edge named after its fault, or "
                "else its * edge; with neither, the graph fails."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the graph, once the daemon would take it; with none for no nodes."""
        if not self._graph_nodes:
            self.dismiss(_TAKES_AWAY)
            return
        self._checks(Graph(self._typed_in[_START], tuple(self._graph_nodes)))

    @work(exclusive=True)
    async def _checks(self, graph: Graph) -> None:
        """Asks the daemon whether it would take the graph, and answers with it if it would.

        Args:
          graph: The graph as the form holds it.
        """
        import asyncio

        made, self._wrong = await asyncio.to_thread(
            partial(self._book.graph, self._owner, graph, then=self._is_then)
        )
        if made is None:
            self._fill()
            return
        self.dismiss(made)


def _edges_said(node: Node) -> str:
    """Where a node's failures go, as its row on the graph form says it."""
    if not node.on:
        return t("a node with no edges: a failure here fails the graph")
    return ", ".join(f"{fault} → {to}" for fault, to in node.on)


class NodeForm(Form["Node | str"]):
    """One node of a graph: its id, its kind and what it takes the turn at, and its edges.

    A use node names one nous, typed or chosen; a balance node a strategy, the nous it picks
    among each with a weight, written `NOUS WEIGHT` apart by commas, and its spread. An edge
    apiece for each fault class and for `*`, each to another node or to none.
    """

    def __init__(
        self,
        book: _Book,
        node: Node | None,
        *,
        taken: Sequence[str],
        named: Sequence[str] = (),
        owner: str = "",
        then: bool = False,
    ) -> None:
        """Initializes the form on a node, or on a new one.

        Args:
          book: The daemon's nous, which its nous is chosen out of and it is checked against.
          node: The node, or None for one being added.
          taken: The ids of the graph's other nodes, which its edges may go to.
          named: The virtual nous it may use.
          owner: The nous whose graph it is a node of, or "" for one not named yet.
          then: Whether that graph is the nous's then.
        """
        super().__init__()
        self._book = book
        self._owner = owner
        self._is_then = then
        self._unwritten = node is None
        self._taken = list(taken)
        self._named = tuple(named)
        free = next(
            f"n{at}" for at in range(1, len(taken) + 2) if f"n{at}" not in taken
        )
        start = node or Node(free)
        edges = dict(start.on)
        self._faults = book.faults()
        strategies = [name for name, _ in book.strategies()]
        self._typed_in = {
            _ID: start.id,
            _KIND: _BALANCE if start.balance else _USE,
            _USE: start.use,
            _BALANCE: start.balance or next(iter(strategies), ""),
            _AMONG: ", ".join(f"{name} {weight}" for name, weight in start.among),
            _SPREAD: str(start.spread) if start.spread else _EVERY,
            **{f"{_ON}{fault}": edges.get(fault, _NO_EDGE) for fault in self._faults},
        }

    def _balances(self) -> bool:
        return self._typed_in[_KIND] == _BALANCE

    def asked(self) -> list[Question]:
        """Its id and kind, what it takes the turn at, and an edge per fault class."""
        balances = self._balances()
        strategy = next(
            (
                _worded(about)
                for name, about in self._book.strategies()
                if name == self._typed_in[_BALANCE]
            ),
            t("how a balance node picks among its nous"),
        )
        what = (
            [
                Question(_BALANCE, t("Strategy"), strategy, _STEPS),
                Question(
                    _AMONG,
                    t("Among"),
                    t("nous with their weights, as claude/opus 2, codex/gpt-5 1"),
                    needed=not self._typed_in[_AMONG].strip(),
                ),
                Question(
                    _CHOOSE,
                    t("Choose"),
                    t("adds a nous to pick among, at weight 1"),
                    _OPENS_ONTO,
                ),
                Question(
                    _SPREAD,
                    t("Spread"),
                    t("how many of them are tried before the node fails"),
                    _STEPS,
                ),
            ]
            if balances
            else [
                Question(
                    _USE,
                    t("Nous"),
                    t("the nous the node takes the turn at, concrete or virtual"),
                    needed=not self._typed_in[_USE].strip(),
                ),
                Question(
                    _CHOOSE,
                    t("Choose"),
                    t("opens the list the nous it uses is picked from"),
                    _OPENS_ONTO,
                ),
            ]
        )
        edges = (
            [
                Question(
                    f"{_ON}{fault}",
                    t("On {fault}", fault=fault),
                    t("where a failure no other edge names goes")
                    if fault == _ANY
                    else t("where a failure of the fault {fault} goes", fault=fault),
                    _STEPS,
                )
                for fault in self._faults
            ]
            if self._taken
            else []
        )
        return [
            Question(
                _ID,
                t("Node id"),
                t("what the edges call the node"),
                needed=not self._typed_in[_ID],
            ),
            Question(
                _KIND,
                t("Kind"),
                t("use: one nous; balance: one of several, picked by a strategy"),
                _STEPS,
            ),
            *what,
            *edges,
        ]

    def shown(self, one: Question) -> str:
        """What a row holds; choosing holds nothing."""
        return "" if one.held == _CHOOSE else super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The kinds, the strategies, the spreads, and the nodes an edge may go to."""
        if held == _KIND:
            return (_USE, _BALANCE)
        if held == _BALANCE:
            return [name for name, _ in self._book.strategies()]
        if held == _SPREAD:
            most = max(len(self._among()), 1)
            return [_EVERY, *(str(at) for at in range(1, most + 1))]
        if held.startswith(_ON):
            return [_NO_EDGE, *self._taken]
        return ()

    def means(self, held: str, value: str) -> str:
        """What a strategy does, said beside it."""
        if held == _BALANCE:
            return next(
                (
                    _worded(about)
                    for name, about in self._book.strategies()
                    if name == value
                ),
                "",
            )
        if held.startswith(_ON) and value == _NO_EDGE:
            return t("with no edge for a fault, the graph fails")
        return ""

    def note(self) -> str:
        """That edges need another node to go to."""
        return "" if self._taken else t("add another node to give this one edges")

    def _among(self) -> list[tuple[str, int]]:
        """The nous it picks among, each with its weight, as written."""
        found: list[tuple[str, int]] = []
        for piece in self._typed_in[_AMONG].split(","):
            said = piece.strip()
            if not said:
                continue
            name, _, weight = said.rpartition(" ")
            if name.strip() and weight.isdigit():
                found.append((name.strip(), int(weight)))
            else:
                found.append((said, 1))
        return found

    def opens(self, held: str) -> None:
        """Opens the list of nous to choose one from."""
        self._chooses(held)

    @work
    async def _chooses(self, held: str) -> None:
        """Asks which nous, and uses it, or adds it to those picked among.

        Args:
          held: The row opened.
        """
        if self.opening():
            return
        try:
            chosen = await self._interface().push_screen_wait(
                Places(
                    self._book.clis,
                    t("Pick a nous"),
                    "" if self._balances() else self._typed_in[_USE],
                    daemon=self._book.daemon,
                    named=self._named,
                )
            )
        finally:
            self.opened()
        if chosen is None:
            return
        if self._balances():
            among = self._typed_in[_AMONG].strip()
            self._typed_in[_AMONG] = f"{among}, {chosen} 1" if among else f"{chosen} 1"
        else:
            self._typed_in[_USE] = chosen
        self._wrong = ""
        self.changed()
        self.kept(held)
        self._fill()

    def done_about(self) -> str:
        """What answering it does."""
        return t("keeps this node on the graph form")

    def beside(self) -> list[Action]:
        """Taking it away, for a node already on the graph."""
        if self._unwritten:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this node and the edges to it"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def _ask(self) -> None:
        """Says which node this is."""
        self.query_one("#asked", Label).update(
            t("Add node") if self._unwritten else escape(self._typed_in[_ID])
        )
        self.query_one("#about", Label).update(
            t(
                "A use node takes the turn at one nous; a balance "
                "node picks one of several and moves to another "
                "when it fails, until as many as its spread have "
                "failed."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the node, once it holds together."""
        id_ = self._typed_in[_ID].strip()
        on = tuple(
            (fault, to)
            for fault in self._faults
            if (to := self._typed_in[f"{_ON}{fault}"]) != _NO_EDGE
        )
        spread = self._typed_in[_SPREAD]
        node = (
            Node(
                id_,
                balance=self._typed_in[_BALANCE],
                among=tuple(self._among()),
                spread=int(spread) if spread.isdigit() else 0,
                on=on,
            )
            if self._balances()
            else Node(id_, use=self._typed_in[_USE].strip(), on=on)
        )
        if id_ in self._taken:
            self._wrong = t("{name} is there already.", name=id_)
            self._fill()
            return
        self._wrong = ""
        self._checks(node)

    @work(exclusive=True)
    async def _checks(self, node: Node) -> None:
        """Asks the daemon whether it would take the node, and answers with it if it would.

        Checked alone, its edges left off: they go to nodes only the graph has.

        Args:
          node: The node as the form holds it.
        """
        import asyncio

        made, self._wrong = await asyncio.to_thread(
            partial(
                self._book.graph,
                self._owner,
                Graph(node.id, (replace(node, on=()),)),
                then=self._is_then,
            )
        )
        if made is None:
            self._fill()
            return
        self.dismiss(replace(made.nodes[0], on=node.on))


class NousPage(Pages):
    """The nous page of `/settings`: what agents think with, and where a turn goes from each.

    A row per nous written down, concrete or virtual, saying how a failed turn is tried again
    there and the graphs it goes along. Held until the menu is saved, renames and removals
    included, and written as the settings write a nous: one at a time, each checked.
    """

    #: What the page says it is.
    NOUS_ABOUT = t(
        "What agents think with. A concrete nous is "
        "HARNESS[@ACCOUNT]/MODEL[:EFFORT]; a virtual nous "
        "is a name for a graph of others. A turn that "
        "fails is tried again as the nous says, then goes "
        "to its then."
    )

    #: The daemon whose nous these are, by name: what every one is read from and written
    #: to, which the menu aims.
    _target: str

    def __init__(self) -> None:
        """Holds no nous until the menu reads them."""
        super().__init__()
        #: The nous, held until the menu is saved, and as they were read.
        self._nous: list[Nous] = []
        self._nous_was: list[Nous] = []
        #: The virtual nous renamed, in order, from and to.
        self._moves: list[tuple[str, str]] = []
        #: What the daemon's `nous.list` answered, and its `flows.backends` as `clis`: what
        #: the forms are drawn from, read with the nous.
        self._nous_listed: dict[str, Any] = {}
        self._nous_clis: dict[str, Any] = {}
        #: Whether the nous have been read, before which none is opened.
        self._nous_read = False

    def _read_nous(self) -> None:
        """Asks the daemon for every nous written down, and the CLIs its machine runs.

        Off the event loop: it is two calls of a daemon, perhaps another machine's.
        """
        target = self._target
        listed: dict[str, Any]
        held: list[Nous]
        try:
            listed = _rpc(target, "nous.list")
            # A graph of a shape this interface cannot read is said, as a daemon not reached.
            held = [_nous_of(one) for one in listed.get("nous") or ()]
        except (*_UNREACHED, TypeError) as why:
            listed, held = {}, []
            self._tell(_NOUS, bad(escape(str(why))))
        try:
            clis = dict(_rpc(target, "flows.backends").get("clis") or {})
        except _UNREACHED:
            # Nothing to choose a concrete nous out of: one is still typed.
            clis = {}
        if target != self._target:
            return  # aimed elsewhere meanwhile, which is read in its turn
        # All at once, as it was read: a page drawn meanwhile draws the nous read before.
        self._nous, self._nous_was, self._moves = held, list(held), []
        self._nous_listed, self._nous_clis = dict(listed), clis
        self._nous_read = bool(listed)

    @work(group="nous")
    async def _reads_nous(self) -> None:
        """Reads the nous off the event loop, and puts the page up again once they are."""
        import asyncio

        await asyncio.to_thread(self._read_nous)
        self._fill()
        # Onto the list once it is read, from the buttons an empty one had the focus on.
        if not isinstance(self.focused, (OptionList, Input)):
            self._settles_focus()

    def _written(self) -> list[str]:
        """The nous the daemon has written down now, by name."""
        listed = _rpc(self._target, "nous.list")
        return [str(one.get("name") or "") for one in listed.get("nous") or ()]

    def _nous_actions(self) -> list[Action]:
        """What is done about the nous: adding one, searching them, and saving."""
        return [
            Action(
                _ACT_ADD,
                t("Add nous"),
                t("adds a concrete nous, or a virtual one"),
                lambda: self._writes_nous(None),
            ),
            self._searches(),
            self._saves_all(),
        ]

    def _fill_nous(self) -> None:
        """Puts every nous up, each saying what it is and where its turns go."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        rows = [(one.name, _nous_said(one)) for one in self._nous]
        rows = [row for row in rows if self.fits(*row)]
        landing = self._lands([name for name, _ in rows])
        self._put(
            listing,
            [
                Option(
                    self._row(seen, name, said, here=name == landing, inforce=False),
                    id=f"={name}",
                )
                for seen, (name, said) in enumerate(rows)
            ],
            landing,
        )
        self._drawn = listing.highlighted
        said = self._said or ("" if rows else t("No nous yet."))
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Edit")), Key("esc", t("Close")))

    def _took_nous(self, named: str) -> None:
        """Opens the form of the nous chosen.

        Args:
          named: The row chosen, by its id.
        """
        one = next((one for one in self._nous if one.name == named), None)
        if one is not None:
            self._writes_nous(one)

    @work
    async def _writes_nous(self, one: Nous | None) -> None:
        """Asks what one nous is, on one form, and holds what it says.

        Args:
          one: The nous as it is held now, or None for one being added.
        """
        if not self._nous_read or self.opening():
            return
        book = _Book(self._target, self._nous_listed, self._nous_clis, self._nous)
        try:
            chosen = await self._interface().push_screen_wait(
                NousForm(book, one, held=self._nous)
            )
        finally:
            self.opened()
        if chosen is None or chosen == one:
            return
        if isinstance(chosen, str):
            if chosen == _TAKES_AWAY and one is not None:
                self._drops_nous(one.name)
            return
        names = [held.name for held in self._nous]
        at = names.index(one.name) if one is not None else len(names)
        if one is not None and chosen.name != one.name:
            self._moves.append((one.name, chosen.name))
            self._nous = [_renamed(held, one.name, chosen.name) for held in self._nous]
        self._nous[at : at + 1] = [chosen]
        self._aim, self._said = chosen.name, ""
        self.changed()
        self._fill()

    def _drops_nous(self, name: str) -> None:
        """Holds one nous taken away, unless it is a virtual one another names.

        Args:
          name: The nous.
        """
        naming = next(
            (
                one.name
                for one in self._nous
                if "/" not in name and one.name != name and name in names_of(one)
            ),
            None,
        )
        if naming is not None:
            self._said = bad(
                escape(
                    t("The nous {naming} still names {name}.", naming=naming, name=name)
                )
            )
        else:
            self._nous = [one for one in self._nous if one.name != name]
            self._said = iffy(t("{name} is removed when saved", name=escape(name)))
            self.changed()
        self._fill()

    def _applies_nous(self, told: list[str]) -> None:
        """Writes down every nous that was changed, renamed or taken away, and says so.

        One at a time, as the settings take them, and each checked as it is written: a nous
        naming a virtual one not written yet is written once that one is.

        Args:
          told: What the transcript is to say, which this adds to.
        """
        if self._nous == self._nous_was:
            return
        try:
            written = self._written()
        except _UNREACHED as why:
            told.append(f"hmz: {escape(str(why))}")
            return
        for was, name in self._moves:
            if was not in written:
                continue  # never written, so written below under its new name
            try:
                written = self._nous_call("nous.rename", {"name": was, "to": name})
            except _UNREACHED as why:
                told.append(f"hmz: {escape(str(why))}")
            else:
                told.append(
                    "[dim]"
                    + t("{was} is now {name}", was=escape(was), name=escape(name))
                    + "[/dim]"
                )
        before = {one.name: one for one in self._nous_was}
        held = {one.name: one for one in self._nous}
        left: list[tuple[str, Nous | None]] = [
            (name, one) for name, one in held.items() if before.get(name) != one
        ]
        left += [(name, None) for name in written if name not in held]
        while left:
            failed: list[tuple[str, Nous | None, Exception]] = []
            for name, one in left:
                try:
                    if one is None:
                        self._nous_call("nous.clear", {"name": name})
                    else:
                        self._nous_call(
                            "nous.set",
                            {
                                "name": one.name,
                                "tries": one.tries,
                                "policy": one.policy,
                                "timeout": one.timeout,
                                "graph": graph_shown(one.graph),
                                "then": graph_shown(one.then),
                            },
                        )
                except _UNREACHED as why:
                    failed.append((name, one, why))
                else:
                    told.append(
                        "[dim]" + t("{name} removed", name=escape(name)) + "[/dim]"
                        if one is None
                        else f"[dim]{escape(name)}: {escape(_nous_said(one))}[/dim]"
                    )
            if len(failed) == len(left):
                told.extend(f"hmz: {escape(str(why))}" for _, _, why in failed)
                break
            left = [(name, one) for name, one, _ in failed]

    def _nous_call(self, method: str, params: Mapping[str, Any]) -> list[str]:
        """Writes to the daemon's nous, answering the ones written down afterwards, by name.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was refused, saying why.
        """
        listed = _rpc(self._target, method, params, writes=True)
        return [str(one.get("name") or "") for one in listed.get("nous") or ()]
