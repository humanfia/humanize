"""The run as the monitor draws it: its nodes, its environments and its board, in boxes or in rows.

What is drawn of each agent, session and environment, the board a flow and a person share, the
graph -- a box per agent and the arrows between them, and the handovers it has no arrow for -- the
list, each row in its columns, and what an epic may spend against what it has spent.
"""

# The monitor draws with the marks the sheets draw with and opens their entry sheet, so it reads
# what they keep to themselves.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import itertools
import math
import time
from typing import TYPE_CHECKING, NamedTuple

from rich.markup import escape

from hmz.tui import humanfia
from hmz.tui._internal.model.board import ANYONE
from hmz.tui._internal.model.figures import lasting, money, short, thousands
from hmz.tui._internal.words import t
from hmz.tui.pick.agents import _IDLE, _WORKING
from hmz.tui.pick.flowsetup import named_as
from hmz.tui.pick.marks import _DOT, _HERE, _INDENT

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence
    from typing import Any

    from hmz.tui._internal.model.budget import Usage
    from hmz.tui._internal.model.flows import EnvRole
    from hmz.tui._internal.model.watching import Counted, Shape, Under

__all__ = [
    "OUTWORLDER",
    "_ENV",
    "_FIELD",
    "_LAST_UNDER",
    "_LIMITS",
    "_LIVE",
    "_NARROWEST",
    "_OPEN",
    "_SHUT",
    "_WIDEST",
    "BoardSeen",
    "Drawn",
    "Line",
    "Placed",
    "_clock",
    "_fits",
    "_flagged",
    "_flowing",
    "_kinds",
    "_marked",
    "_meters",
    "_where",
    "columns",
    "declared_places",
    "diagram",
    "elsewhere",
    "floated",
    "harnessed",
    "listed_row",
    "needs",
    "place_key",
    "place_row",
    "session_row",
]


#: What the node of an outworlder is read under, ahead of its role: the log a person reads
#: what the flow says to them in, and answers it from.
OUTWORLDER = "outworlder:"

#: What the diagram draws one agent's block with, and what it joins two of them by: heavy
#: rules and square corners, as everything the interface draws of its own is.
_BOX = ("┏", "┓", "┗", "┛", humanfia.RULE, humanfia.BAR)

#: What says a handover went down the diagram and what says it came back up it, and what
#: stands between two agents the flow never handed between directly.
_DOWN, _UP, _NEITHER = "↓", "↑", "┇"

#: How many lanes there are: the colours agents are told apart by, given out in the order
#: the flow takes them, as the web page gives them out.
_LANES = 6

#: How wide one agent's box is drawn, at most, and how narrow it is allowed to get. Wide
#: enough for what an agent runs beside how long it has been running it, and narrow enough
#: that the diagram still reads in a terminal somebody has left half the width of.
_WIDEST = 72
_NARROWEST = 24

#: How wide the column of field names under the diagram is, so the values line up beside
#: them.
_FIELD = 18

#: How often the monitor is redrawn, in seconds. It is read while a flow is running, which is
#: the whole point of it: a sheet that froze what it said the moment it opened would be a
#: snapshot of a run, and the run is what is being watched. Twice a second because the clocks
#: on it count in seconds, and a second hand that stutters reads as a run that has stalled.
_LIVE = 0.5

#: What stands in front of the clock on an agent that is not working, so that the two halves
#: of a box are never read as the same kind of thing: one says how long a turn has been going
#: and the other how long ago the last one stopped.
_IDLED = "idle"

#: What an agent one of them started of its own is drawn with: no box of its own, a corner
#: hanging off the one above it, and a mark that is not the one a flow's agents wear. It is
#: not an agent of the flow -- nobody chose what it runs, nothing can be said to it, and it
#: has no transcript to read -- so it is drawn as a thing the agent above it is doing, and a
#: box would say it was another agent to attach to.
_UNDER, _LAST_UNDER = "┣╸", "┗╸"
_FLEET_WORKING, _FLEET_DONE = "◆", "◇"

#: How many of a fleet are drawn under one agent before the rest are counted rather than
#: listed. A turn that started forty is a turn nobody wants forty rows about.
_FLEET_SHOWN = 4


#: What an agent wears in front of its name: shut, with its sessions folded into its box, and
#: open, with them hanging under it.
_SHUT, _OPEN = "▸", "▾"

#: What an environment is drawn with: a place rather than somebody, so not a dot.
_ENV = "▤"


#: What the meter of each limit of a budget is called.
_LIMITS = {"cost": "cost", "output": "output tokens", "time": "time"}


def _figure(value: object) -> str:
    """One number a call reports of its progress, as its row shows it.

    A float as its shortest text, without the point of a whole one (`7`, not `7.0`); anything
    else as its text, which is how one that is not finite arrives (`Infinity`, as the line
    encoder writes it) and may hold the brackets of markup.
    """
    if isinstance(value, float):
        return repr(value).removesuffix(".0")
    return escape(str(value))


def _progress(one: Mapping[str, Any]) -> str:
    """How far along a call says it is, as its row appends it to its name.

    `done` of `total` where it gave a total, `done` alone where it gave none, and nothing where
    it has reported nothing -- or comes from a host of a protocol before 4.14, which sends no
    such fields to read.
    """
    done, total = one.get("done"), one.get("total")
    if done is None:
        return ""
    if total is None:
        return f" {_figure(done)}"
    return f" {_figure(done)}/{_figure(total)}"


def _flowing(started: str, calls: Sequence[Mapping[str, Any]]) -> list[str]:
    """Which flow is running, and inside which, for the row that names one.

    A flow may reach for another by name and run it, so the flow a run is in is not always
    the flow that was started -- and a sheet that named only the one somebody chose would be
    a sheet that stopped being true the moment a flow called another.

    Args:
      started: The flow that was chosen, which is what this says with nothing running.
      calls: The flow calls going, oldest first, as the run says them.

    Returns:
      One line apiece, the one that was started first and whatever it called under it, each
      with how far along it says it is and how long it has been going; and just the one that
      is set up to run where nothing is running.
    """
    if not calls:
        return [escape(started)]
    return [
        f"{'  ' * (one['depth'] - 1)}{'▸ ' if one['depth'] > 1 else ''}"
        f"{escape(named_as(one['ref']))}{_progress(one)}"
        f"   [$text-muted]{time.monotonic() - one['since']:.0f}s[/]"
        for one in calls
    ]


class Line(NamedTuple):
    """One line of the board a flow and a person share, as the runs say it.

    Attributes:
      key: What it is called.
      value: What it says, or "" for one that says only what it is about.
      about: What it is for, as whoever put it up said.
      whose: Who may change it: the flow's, the person's, or anybody's.
      by: Who put it up last.
      at: When, as the clock of the machine the runs are on reads.
    """

    key: str
    value: str = ""
    about: str = ""
    whose: str = ANYONE
    by: str = ""
    at: float = 0.0


class BoardSeen:
    """The board a flow and a person share, as the runs last said it.

    What is on it is read off what the runs say, since the board itself is theirs; what the
    person writes on it is asked of them, and comes back as the board they say next. A line
    the flow owns is refused here before it is asked, as it would be there.
    """

    def __init__(
        self,
        items: Sequence[Mapping[str, Any]],
        asks: Callable[[str, str], None],
    ) -> None:
        """Holds what is on the board, and how to ask for it to change.

        Args:
          items: Its lines, as the runs said them.
          asks: What asks the runs to put a line up -- or take it off, said as nothing.
        """
        self._lines = [
            Line(**{key: one[key] for key in Line._fields if key in one})
            for one in items
        ]
        self._asks = asks

    def items(self) -> list[Line]:
        """Every line on it, in the order the runs said them."""
        return list(self._lines)

    def held(self, key: str) -> Line | None:
        """The line of that name, or None where there is none."""
        return next((one for one in self._lines if one.key == key), None)

    def put(self, key: str, value: str) -> None:
        """Asks for a line to say something, putting it up where it is not there yet."""
        self._asks(key, value)

    def drop(self, key: str) -> None:
        """Asks for a line to come off."""
        self._asks(key, "")


class Drawn(NamedTuple):
    """One node of a run -- an agent, or one session of one -- as the monitor draws it.

    Attributes:
      who: The key the node is read under: the agent's name for an agent, `<agent>/<n>` for
        the n-th session of that agent. What reading it names, and what the graph counts it
        under.
      named: What to call it on its box, or "" to call it by its id cut down.
      runs: What it runs, as the line that says what each agent is says it.
      working: Whether it has a turn open right now.
      reading: Whether its transcript is the one on the screen behind this sheet.
      unread: Whether it has said something since it was last looked at, which is the one
        thing on a box that says pressing enter on it is worth doing now.
      of: For a session, the agent it is one of, which is what it hangs under; "" for an
        agent.
      env: For a session, the key of the environment it works in, or "" where nothing said.
    """

    who: str
    named: str = ""
    runs: str = ""
    working: bool = False
    reading: bool = False
    unread: bool = False
    of: str = ""
    env: str = ""


def _lane(at: int) -> str:
    """The colour the agent at one place in the flow's order is told apart by."""
    return f"$hmz-lane-{at % _LANES + 1}"


def _inked(one: Drawn) -> str:
    """What a node's name is drawn in: cyan while it works, and the text's own otherwise."""
    return "$primary" if one.working else "$foreground"


class Placed(NamedTuple):
    """One environment of a run -- a workdir on a machine -- as the monitor draws it.

    Not somebody: nothing is said to one and it keeps no transcript. It hangs under the
    sessions that work in it, and is opened for what it is rather than read.

    Attributes:
      key: What it is known by: its role, and where it is.
      role: The environment role of the flow it fills, or "" where nothing said.
      kind: Which kind of machine: `local`, `ssh`, `docker`, `swarm`, `apple-container` or
        `slurm`.
      target: Which one of that kind -- the ssh host, the docker runtime -- or "" for this
        machine.
      workdir: Where on it the sessions work.
      given: What it was set up as, as `-e` spells it, or "" for one nobody set up here.
      anchored: Whether the agents working in it run on this machine with what they run
        landing on that one -- which is how every agent reaches a machine that is not this.
      grants: The capabilities the flow declared for the role, by name.
      needs: What the flow asks of the machine, in words: CPUs, memory, GPUs.
      image: What a container for it is started from, or "" for the provider's own.
      sessions: The sessions working in it, by key, in the order they opened.
      harnesses: Where each of those sessions' harness went, in the same order, as the run
        said it as the session opened: `local` for this machine, `env` for the one installed
        on the environment's machine, the `<driver>[@<provider>]` of another environment's
        machine hmz carried it to, or "" for one working here with nothing between.
    """

    key: str
    role: str
    kind: str
    target: str = ""
    workdir: str = ""
    given: str = ""
    anchored: bool = False
    grants: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    image: str = ""
    sessions: tuple[str, ...] = ()
    harnesses: tuple[str, ...] = ()


def _where(place: Placed) -> str:
    """Where an environment is, on one line: what kind of machine, which one, where on it."""
    return _DOT.join(part for part in (place.kind, place.target, place.workdir) if part)


#: A harness on this machine, which is where a session working here has one; and the harness
#: installed on the environment's own machine.
_LOCAL = "local"
_NATIVE = "env"

#: What a run written before a flow chose where a harness runs called one native on the
#: environment's machine.
_WAS_NATIVE = "self"


def harnessed(place: Placed) -> str:
    """Where the harnesses of an environment's sessions went, said as its page says it.

    As the run found it rather than as the environment's kind suggests: the flow puts a
    harness here, on the environment's machine or on another environment's machine, and two
    roles' harnesses may go to two places. Said once where every session went the same way,
    and session by session where not. What a run of before said of a runtime it named,
    `ssh:box`, is said as it was written and nothing more.

    Args:
      place: The environment.

    Returns:
      The row, as `env: on the environment's machine`.
    """
    # By what each went as, a session working here being one whose harness is here too.
    went: dict[str, list[str]] = {}
    for key, where in itertools.zip_longest(
        place.sessions, place.harnesses, fillvalue=""
    ):
        if key:
            went.setdefault(
                _NATIVE if where == _WAS_NATIVE else where or _LOCAL, []
            ).append(key)
    if len(went) > 1:
        return _DOT.join(
            t("{where} for {sessions}", where=where, sessions=", ".join(keys))
            for where, keys in went.items()
        )
    where = next(iter(went), _LOCAL)
    if where == _LOCAL:
        said = (
            t("on this machine, running in this environment")
            if place.anchored
            else t("on this machine, in this folder")
        )
    elif where == _NATIVE:
        said = t("on the environment's machine")
    elif ":" in where.partition("@")[0]:
        # A runtime a run of before named, `<driver>:<name>`, which is no machine this can
        # say more of; a driver is never spelled with a colon, though a provider may be.
        return where
    else:
        said = t("on another environment's machine, through the anchor")
    return f"{where}: {said}"


def place_key(placed: Mapping[str, Any]) -> str:
    """What one environment is known by, from what the run said of a session opened in it.

    Its role and where it is, rather than its role alone: a worktree derived from an
    environment fills the same role somewhere else, and it is somewhere else.

    Args:
      placed: What the run said: `role`, `kind`, `target` and `workdir`.

    Returns:
      The key, the same for every session working in the same place.
    """
    return "\x1f".join(
        str(placed.get(part) or "") for part in ("role", "kind", "target", "workdir")
    )


def declared_places(flow: str) -> tuple[EnvRole, ...]:
    """Every environment role a flow declares, the workspace it runs in among them.

    As this machine's daemon has said, and asked of it off the event loop where it has not
    yet: this is asked each time the graph is drawn, and the flow of a run was set up before
    it started, which asked already.

    Args:
      flow: The flow, as it was named.

    Returns:
      The roles, and none for a flow the daemon says nothing of, or has not said yet -- whose
      environments are drawn for where they are, with nothing said of what the flow declared
      of them.
    """
    from hmz.tui.pick.flowsetup import declared_soon

    said = declared_soon(flow)
    return () if said is None or isinstance(said, str) else said.envs


#: Bytes in the unit memory is said in.
_GIB = 1 << 30


def needs(role: EnvRole) -> tuple[str, ...]:
    """What an environment role asks of its machine, in words, for the page it opens to.

    Args:
      role: The role, as the flow declares it.

    Returns:
      One phrase per thing it asks for, and nothing for a role that asks nothing beyond a CPU.
    """
    return tuple(
        said
        for said in (
            t("{n} CPUs", n=role.cpu) if role.cpu > 1 else "",
            t("{size} memory", size=f"{role.memory / _GIB:g} GiB")
            if role.memory
            else "",
            t("{n} GPUs", n=role.gpu) if role.gpu else "",
            t("{size} per GPU", size=f"{role.gpu_memory / _GIB:g} GiB")
            if role.gpu_memory
            else "",
        )
        if said
    )


class _Said(NamedTuple):
    """One line inside a box: what it says on the left, and what it says on the right.

    Two halves rather than one line, because they are two kinds of fact read at two speeds:
    what an agent *is* stands still on the left, and what it is *doing now* moves on the
    right -- so the right is what a reader watching a run keeps coming back to, and it is
    kept in one column down the page for them to come back to.

    Attributes:
      colour: What to draw the left half in.
      said: The left half, in plain words.
      tail: The right half, in plain words, or "" for a line that has no right half.
      tailing: What to draw the right half in.
    """

    colour: str
    said: str
    tail: str = ""
    tailing: str = "$text-muted"


def _marked(*, here: bool) -> str:
    """The three columns in front of a row, holding the marker where the cursor is.

    Three, which is what every sheet indents by: the marker sits in the indent rather than
    pushing the row along, so the diagram does not shuffle sideways as the cursor walks it.

    Args:
      here: Whether the cursor is on this row.

    Returns:
      The gutter, as markup.
    """
    return f" [$primary]{_HERE}[/] " if here else _INDENT


def _boxed(
    said: Sequence[_Said], width: int, *, here: bool = False, lane: int = 0
) -> list[str]:
    """One agent, drawn as a flat block the width of the diagram, ruled heavily.

    Args:
      said: The lines to put in it, each as the colour to draw it in and the plain words to
        draw. Plain, so that what will not fit can be cut before any markup is put round it:
        a bracket an agent's name happens to hold is a bracket, and an escape of one is
        characters that are not columns.
      width: How wide to draw it, borders included.
      here: Whether the cursor is on this box, which is said in the colour of its sides. The
        rows of this list are pictures rather than lines of text, and a highlight that
        recoloured the row would be one the markup inside the picture painted straight over.
      lane: Where the agent is in the flow's order, which is the colour of the plane down
        its left side.

    Returns:
      The box, a line at a time, each exactly as wide as the last.
    """
    left, right, under_left, under_right, across, side = _BOX
    edge = "$block-cursor-background" if here else "$hmz-line-strong"
    stripe = f"[{_lane(lane)}]{humanfia.BLOCK}[/]"
    room = width - 5
    lines = [f"[{edge}]{left}{across * (width - 2)}{right}[/]"]
    for one in said:
        # The right half first and whole: it is the shorter of the two and the one that
        # moves, so the left is what gives where there is not room for both.
        tail = _fits(one.tail, room)
        head = _fits(one.said, room - len(tail) - (1 if tail else 0))
        pad = " " * max(0, room - len(head) - len(tail))
        lines.append(
            f"[{edge}]{side}[/]{stripe} [{one.colour}]{escape(head)}[/]{pad}"
            + (f"[{one.tailing}]{escape(tail)}[/]" if tail else "")
            + f" [{edge}]{side}[/]"
        )
    lines.append(f"[{edge}]{under_left}{across * (width - 2)}{under_right}[/]")
    return lines


def _fits(said: str, room: int) -> str:
    """One line of a box, cut to the room there is for it rather than running past its side.

    Args:
      said: The words, as they are.
      room: How many columns there are between the two sides of the box.

    Returns:
      Them, or as much of them as fits with an ellipsis where the rest was, and nothing at
      all where there is no room for anything -- a box drawn in a terminal nobody could read
      it in still has two sides that line up.
    """
    if room <= 0:
        return ""
    return said if len(said) <= room else said[: room - 1] + "…"


def _joins(down: int, up: int, *, live: bool = False) -> list[str]:
    """The arrows between two boxes, saying which way the flow went, how often, and last.

    Args:
      down: How many times the agent above handed to the one below.
      up: How many times it came back the other way.
      live: Whether the handover the flow took most recently went along this arrow, which is
        drawn lit. With six boxes on the page, where the run just went is the first thing a
        reader looks for, and a picture that is not moving says it nowhere else.

    Returns:
      The one line between the two boxes.
    """
    ways = "".join(
        f" {humanfia.CUT} {said}"
        for said, often in ((f"{_DOWN} {down}", down), (f"{_UP} {up}", up))
        if often
    )
    # A spine down the left, so the boxes read as one run rather than as a stack of cards:
    # solid where the flow has gone between these two, dotted where it never has. Each way
    # the work went is cut off it by the one diagonal.
    spine = _BOX[5] if ways else _NEITHER
    return [f"[{'$primary' if live else '$text-muted'}]{spine}{ways}[/]"]


def _across(width: int) -> int:
    """How wide a box is drawn in a graph this wide, which is how wide the rows under it are."""
    return max(_NARROWEST, min(_WIDEST, width - len(_INDENT) - 5))


def _clock(shape: Shape, who: str, *, working: bool) -> str:
    """How long a node has been at what it is doing, as the right of its row says it."""
    clock = lasting(shape.since.get(who, 0.0))
    return clock if working else f"{_IDLED} {clock}"


def _flagged(one: Drawn) -> tuple[str, str]:
    """What a node says about being read -- `reading`, `unread` or nothing -- and its colour."""
    if one.reading:
        return "reading", "$primary"
    if one.unread:
        return "unread", "$accent"
    return "", "$text-muted"


def _spent(shape: Shape, who: str) -> str:
    """How many tokens a node has spent, in words, or "" for none reported yet."""
    used = shape.used.get(who, 0)
    return f"{thousands(used)} tokens" if used else ""


def diagram(
    drawn: Sequence[Drawn],
    shape: Shape,
    width: int,
    here: str = "",
    *,
    opened: Collection[str] = (),
    sessions: Mapping[str, int] | None = None,
    places: Mapping[str, Sequence[Placed]] | None = None,
) -> list[list[str]]:
    """The agents of a run and the handovers between them, as one box apiece.

    The shape of a flow is not written anywhere: a flow is a Python file that may branch any
    way it likes, so what it did is read off the turns going past. Drawn down the page in the
    order the flow takes its agents, with the handovers between neighbours as the arrows that
    join them -- which is the shape of nearly every flow there is, since a flow is written as
    one agent after another. The rest are said under it rather than drawn as lines crossing
    the page, there being no way to draw those in a terminal that reads as anything.

    Each box says what its agent is on the left and what it is doing on the right: how long
    the turn it has open has been open, or how long it has been since it last worked. That is
    the half a reader comes back to, and the half nothing else on the screen carries -- the
    lines above the prompt say what an agent is, and the status line says only whose turn it
    is now.

    Args:
      drawn: The agents, in the order the flow takes them.
      shape: The run as a graph, which says who is working, who handed to whom, and how long
        each of them has been at it.
      width: How much room there is across.
      here: The agent whose box the cursor is on, or "" for a cursor that is somewhere else.
      opened: The agents opened out to their sessions, whose `▸` is turned down and whose
        subagents hang under their sessions rather than under the box.
      sessions: How many sessions each agent has worked in, said on its box where it is more
        than one -- which is what opening it out would show.
      places: The environments each agent's sessions work in, said on a line of the box.

    Returns:
      One block of lines per agent, in the same order: the arrows above it and then its box,
      so that a list of blocks is the diagram from top to bottom.
    """
    across = _across(width)
    sessions = sessions or {}
    places = places or {}
    blocks: list[list[str]] = []
    for at, one in enumerate(drawn):
        before = drawn[at - 1].who if at else ""
        arrows = (
            []
            if at == 0
            else _joins(
                shape.handovers.get((before, one.who), 0),
                shape.handovers.get((one.who, before), 0),
                live=shape.latest in {(before, one.who), (one.who, before)},
            )
        )
        taken = shape.turns.get(one.who, 0)
        held = sessions.get(one.who, 0)
        tail, tailing = _flagged(one)
        said = [
            _Said(
                _inked(one),
                f"{_OPEN if one.who in opened else _SHUT} "
                f"{_WORKING if one.working else _IDLE} "
                # What the flow calls it, or the id cut down where it calls it nothing: one
                # name, since two for the same thing is one said twice.
                + (one.named or short(one.who)),
                _clock(shape, one.who, working=one.working),
                "$primary" if one.working else "$text-muted",
            ),
            _Said(
                "$text-muted",
                _DOT.join(
                    part
                    for part in (
                        one.runs,
                        t("{n} turns", n=taken) if taken else "",
                        t("{n} sessions", n=held) if held > 1 else "",
                        _spent(shape, one.who),
                    )
                    if part
                ),
                tail,
                tailing,
            ),
        ]
        if placed := places.get(one.who):
            # Where its sessions work, named rather than spelled out: the whole of where one
            # is -- the machine, the directory -- is on its own row, opened out.
            said.append(
                _Said(
                    "$text-muted",
                    _DOT.join(
                        f"{_ENV} {at.role} {at.kind}"
                        if at.role
                        else f"{_ENV} {at.kind}"
                        for at in placed
                    ),
                )
            )
        block = (
            arrows
            + _boxed(said, across, here=one.who == here, lane=at)
            # Under the box, where its sessions do not hang under it: opened out, each
            # subagent is under the session that started it.
            + ([] if one.who in opened else fleet(shape.under.get(one.who, ()), across))
        )
        # The marker goes beside the agent's name rather than against the top of its box: the
        # name is the line being read, and a marker on a border reads as part of the border.
        named = len(arrows) + 1
        blocks.append(
            [
                _marked(here=one.who == here and line == named) + said
                for line, said in enumerate(block)
            ]
        )
    return blocks


def fleet(under: Sequence[Under], width: int) -> list[str]:
    """The agents one agent started of its own, hanging off the bottom of its box.

    Drawn rather than listed elsewhere because that is where they are: a subagent is a thing
    the agent above it is doing, so it belongs under that agent and nowhere else. And drawn
    without a box of its own, for the reason it has no transcript: a box is what a flow's own
    agents wear, and one round a subagent would say it was another agent to attach to.

    Args:
      under: The fleet, oldest first.
      width: How wide the boxes are, so these sit under them rather than beside them.

    Returns:
      One line per subagent, and nothing at all for an agent that has started none. A fleet
      too long to draw is cut, with a line saying how many were left off: a turn that started
      forty is a turn nobody wants forty rows about.
    """
    if not under:
        return []
    shown = list(under[:_FLEET_SHOWN])
    rest = len(under) - len(shown)
    room = max(width - 6, 12)
    lines: list[str] = []
    for at, one in enumerate(shown):
        last = at == len(shown) - 1 and not rest
        mark = _FLEET_WORKING if one.working else _FLEET_DONE
        colour = "$primary" if one.working else "$text-muted"
        lines.append(
            f"[$text-muted]{'  ' + (_LAST_UNDER if last else _UNDER)}[/]"
            f"[{colour}]{mark}[/] [$text-muted]{escape(_fits(one.about, room))}[/]"
        )
    if rest:
        lines.append(
            f"[$text-muted]  {_LAST_UNDER}{_FLEET_DONE} {t('{n} more', n=rest)}[/]"
        )
    return lines


def session_row(
    one: Drawn, shape: Shape, width: int, *, here: bool = False, last: bool = False
) -> str:
    """One session of an agent opened out, hanging under its box, with its subagents under it.

    A row rather than a box: a session is one of the things its agent is doing, so it is drawn
    as a branch of that agent -- and it is still somebody, with a transcript to read and a
    turn that may be open, so it says so the way a box does, its clock down the same column.

    Args:
      one: The session.
      shape: The run a session at a time.
      width: How much room there is across.
      here: Whether the cursor is on it.
      last: Whether it is the last of its agent's, which ends the branch it hangs on.

    Returns:
      The row, as markup, with a line under it for each agent it started of its own.
    """
    across = _across(width)
    taken = shape.turns.get(one.who, 0)
    flag, flagging = _flagged(one)
    colour = _inked(one)
    clock = _clock(shape, one.who, working=one.working)
    # The branch and the mark are six columns ahead of the words, and the clock ends where
    # the clock of the box above it does, a side and a space short of the box's width, so
    # the two read down one column.
    room = across - 8
    tail = _fits(clock, room)
    flagged = _fits(flag, room - len(tail) - 3) if flag else ""
    ahead = len(tail) + (len(flagged) + len(_DOT) if flagged else 0)
    head = _fits(
        _DOT.join(
            part
            for part in (
                one.named.rpartition(_DOT)[2] or short(one.who),
                t("{n} turns", n=taken) if taken else "",
                _spent(shape, one.who),
            )
            if part
        ),
        room - ahead - 1,
    )
    pad = " " * max(1, room - len(head) - ahead)
    lines = [
        f"{_marked(here=here)}[$text-muted]  {_LAST_UNDER if last else _UNDER}[/]"
        f"[{colour}]{_WORKING if one.working else _IDLE}[/] [{colour}]{escape(head)}[/]"
        f"{pad}"
        + (f"[{flagging}]{escape(flagged)}[/][$text-muted]{_DOT}[/]" if flagged else "")
        + f"[{'$primary' if one.working else '$text-muted'}]{escape(tail)}[/]"
    ]
    stem = f"{_INDENT}[$text-muted]  {' ' if last else _BOX[5]} [/]"
    lines += [stem + line for line in fleet(shape.under.get(one.who, ()), across - 4)]
    return "\n".join(lines)


def place_row(
    place: Placed, width: int, *, here: bool = False, last: bool = False
) -> str:
    """The environment a session works in, on the row under that session.

    Args:
      place: The environment.
      width: How much room there is across.
      here: Whether the cursor is on it.
      last: Whether the session above is the last of its agent's, so that the branch the
        sessions hang on stops rather than running on past it.

    Returns:
      The row, as markup: which role of the flow it fills, and where it is.
    """
    room = _across(width) - 6
    said = _fits(_DOT.join(part for part in (place.role, _where(place)) if part), room)
    return (
        f"{_marked(here=here)}[$text-muted]  {' ' if last else _BOX[5]}   {_ENV}[/] "
        f"[$text-muted]{escape(said)}[/]"
    )


#: How wide the columns of the list are: the name, the turns, the clock and the tokens. What
#: a node runs, or where an environment is, has whatever is left, since it is the one of
#: them that is only read when it is looked for.
_NAMED, _TURNS, _CLOCK, _TOKENS = 24, 11, 12, 10


def _what_room(width: int) -> int:
    """How wide the list's column of what a node runs is, which is what gives in a narrow one."""
    rest = len(_INDENT) + 4 + _NAMED + _TURNS + _CLOCK + _TOKENS + 4
    return max(0, min(30, width - rest))


def columns(width: int) -> str:
    """The row naming the columns of the list, which nothing lands on."""
    what = _what_room(width)
    return (
        f"{_INDENT}    [$text-muted]{t('node'):<{_NAMED}}"
        f"{t('model · runtime'):<{what}}{t('turns'):>{_TURNS}}"
        f"{t('time'):>{_CLOCK}}{t('tokens'):>{_TOKENS}}[/]"
    )


def listed_row(
    width: int,
    *,
    mark: str,
    named: str,
    what: str,
    turns: str,
    clock: str,
    tokens: str,
    working: bool,
    here: bool = False,
    fold: str = "",
    flag: tuple[str, str] = ("", "$text-muted"),
) -> str:
    """One node of the list, in its columns.

    Args:
      width: How much room there is across.
      mark: What it wears: `●` or `○` for somebody, `▤` for an environment.
      named: What it is called.
      what: What it runs, or where it is.
      turns: How many turns it has taken, or how many sessions work in it.
      clock: How long it has been at what it is doing.
      tokens: What it has spent.
      working: Whether it is working, which is what colours it.
      here: Whether the cursor is on it.
      fold: `▸` or `▾` for an agent that opens out, and "" for anything else.
      flag: `reading` or `unread`, and the colour to say it in, after the name.

    Returns:
      The row, as markup, its columns padded before anything is put round them.
    """
    room = _what_room(width)
    said, flagging = flag
    name = _fits(named, _NAMED - 1 - (len(said) + 1 if said else 0))
    colour = "$primary" if working else "$foreground"
    lead = (
        f"[{colour}]{escape(name)}[/]"
        + (f" [{flagging}]{escape(said)}[/]" if said else "")
        + " " * max(1, _NAMED - len(name) - (len(said) + 1 if said else 0))
    )
    return (
        f"{_marked(here=here)}[$text-muted]{fold or ' '}[/] [{colour}]{mark}[/] {lead}"
        f"[$text-muted]{escape(f'{_fits(what, room - 1):<{room}}{turns:>{_TURNS}}')}[/]"
        f"[{'$primary' if working else '$text-muted'}]"
        f"{escape(f'{clock:>{_CLOCK}}')}[/]"
        f"[$text-muted]{escape(f'{tokens:>{_TOKENS}}')}[/]"
    )


def floated[T](nodes: Sequence[tuple[bool, T]]) -> list[T]:
    """Nodes in the order the list puts them: whatever is working first, the rest after.

    Stable, so that nothing moves but what started or stopped: a list whose rows shuffled
    among themselves each time a clock ticked would be one nobody could keep their place in.

    Args:
      nodes: Each node, as whether it is working and the node, in the order they come.

    Returns:
      The nodes, the working ones first, each half in the order it was given in.
    """
    return [node for working, node in nodes if working] + [
        node for working, node in nodes if not working
    ]


def elsewhere(drawn: Sequence[Drawn], shape: Shape) -> list[str]:
    """The handovers the diagram has no arrow for, said rather than drawn.

    Which are the ones between agents the boxes did not put next to each other: a line
    crossing the page from the first box to the fourth is a line nothing in a terminal draws
    readably, so it is a row under the diagram instead.

    Args:
      drawn: The agents, in the order the flow takes them.
      shape: The run as a graph.

    Returns:
      One line per handover the boxes have no arrow for, which is nothing at all for the
      flows that are one agent after another.
    """
    order = {one.who: at for at, one in enumerate(drawn)}
    return [
        f"{escape(short(sender))} → {escape(short(taker))}{_DOT}×{often}"
        for (sender, taker), often in sorted(shape.handovers.items())
        if abs(order.get(sender, -1) - order.get(taker, -1)) != 1
        or sender not in order
        or taker not in order
    ]


def _kinds(counted: Sequence[Counted]) -> list[str]:
    """What a run spent its tokens on, kind by kind, as the rows under the diagram say it.

    Args:
      counted: One entry per kind, as the monitor reckons them.

    Returns:
      A row per kind, and a last row saying what a `+` means where anything wears one. The
      mark rather than a column of its own: it is on the figure it is about, and a legend
      nobody has to read unless a figure has one.
    """
    if not counted:
        return [f"[$text-muted]{t('Nothing used yet')}[/]"]
    rows = [
        f"{escape(one.kind):<26}{thousands(one.tokens):>8}{'' if one.whole else '+'}"
        for one in counted
    ]
    if not all(one.whole for one in counted):
        rows.append(
            "[$text-muted]"
            + t("+ at least this many; not every harness reports it")
            + "[/]"
        )
    return rows


def _meters(
    epic: Mapping[str, Any], lasted: float
) -> list[tuple[str, float, float, str, str]]:
    """What an epic may spend against what it has spent, one limit at a time.

    Args:
      epic: The epic, as :func:`hmz.tui.monitoring.sheets.details` reads it, with what of
        its cost is API-equivalent as `api_equivalent`.
      lasted: How long it has been going: what its time limit, a deadline from its start, is
        against -- not the time its agents spent in turns, which a flow waiting on somebody
        does not add to.

    Returns:
      Per limit it sets that can be measured -- cost, output tokens, time -- its name, what
      has gone, what may go, and those two as a row says them, the cost with what of it is
      API-equivalent. Nothing for an epic with no limit, which is what a conversation's
      infinite cost is.
    """
    from hmz.tui._internal.model.budget import Budget, Usage

    spent = dict(epic.get("usage") or {})
    if spent and epic.get("api_equivalent") is not None:
        # Said beside the usage rather than in it, which a usage of before it refuses.
        spent["api_equivalent"] = epic["api_equivalent"]
    try:
        budget = Budget.model_validate(epic.get("budget"))
        usage = Usage.model_validate(spent)
    except ValueError:
        return []
    limits: list[tuple[str, float, float | None, Callable[[float], str]]] = [
        ("cost", usage.cost, budget.cost, money),
        ("output", usage.output_tokens, budget.output_tokens, thousands),
        (
            "time",
            lasted,
            budget.duration.total_seconds() if budget.duration is not None else None,
            lasting,
        ),
    ]
    return [
        (
            named,
            have,
            may,
            _costing(usage) if named == "cost" else said(have),
            said(may),
        )
        for named, have, may, said in limits
        if may is not None and 0 < may < math.inf
    ]


def _costing(usage: Usage) -> str:
    """What an epic's cost meter says it has spent: the money, and what of it is API-equivalent.

    As every frontend says it, `$1.25 (API-equivalent $0.80)`: the part spent under a
    subscription sign-in is not what it bills.
    """
    said = money(usage.cost)
    if usage.api_equivalent > 0:
        return t(
            "{cost} (API-equivalent {equivalent})",
            cost=said,
            equivalent=money(usage.api_equivalent),
        )
    return said
