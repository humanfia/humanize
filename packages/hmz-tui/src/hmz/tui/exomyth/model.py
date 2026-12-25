"""An epic's timeline read for drawing, drawn a row of cells at a time, and weighed.

No widget and no daemon: the lanes and the rows of the chart, a lane as cells across a window of
time and the ruler over it, the flame of where a stretch of time went and its slices by name, and
what the pane under the chart says of a span, a process or a stretch.
"""

from __future__ import annotations

import bisect
import dataclasses
import json
import math
from typing import TYPE_CHECKING, NamedTuple

from rich.cells import get_character_cell_size, set_cell_size
from rich.markup import escape

from hmz.tui._internal.model.figures import thousands
from hmz.tui._internal.words import t

if TYPE_CHECKING:
    from typing import Any

__all__ = [
    "_DOT",
    "_LISTED",
    "Cell",
    "Flamed",
    "Laid",
    "Lane",
    "Row",
    "Slice",
    "_deepest",
    "_ruled",
    "_spans",
    "bar",
    "described",
    "flamed",
    "icicle",
    "listed",
    "portrayed",
    "ruler",
    "sliced",
    "spaced",
    "summed",
]


#: The version of the timeline document this draws (`hmz.runtime.tracing.timeline.VERSION`,
#: which the interface does not import: it reads the runs through `hmz.daemon`).
_VERSION = 1


#: A cell filled from the left by none to eight eighths of itself.
_EIGHTHS = " ▏▎▍▌▋▊▉█"

#: What a cell holding only spans narrower than itself is drawn as.
_TINY = "▌"


#: The dot the interface separates the parts of a line with.
_DOT = " · "


#: How many cells apart the ruler's ticks are, at least.
_TICKS = 12

#: How many levels of the flame are drawn, at most.
_LEVELS = 6


#: The categories, in the order a stretch of time sums them; any other after, by name.
_CATEGORIES = ("flow", "session", "turn", "llm", "tool", "message", "event", "process")

#: How many stacks the list under the flame holds, at most.
_LISTED = 400

#: How many of a span's args its pane says, and how much of each.
_ARGS = 12
_ARG = 200


def spaced(us: float) -> str:
    """A stretch of time, as short as it reads.

    Args:
      us: Microseconds.

    Returns:
      `0s`, `12µs`, `3.5ms`, `1.25s`, `2m05s`, `1h04m`.
    """
    if us < 0:
        return f"-{spaced(-us)}"
    if not us:
        return "0s"
    # Each unit up to what would round to a thousand of it, or sixty: `1s`, not `1000ms`.
    if us < 999.5:  # noqa: PLR2004
        return f"{us:.0f}µs"
    if us < 999.5e3:  # noqa: PLR2004
        return f"{_figures(us / 1e3)}ms"
    if us < 59.95e6:  # noqa: PLR2004
        return f"{_figures(us / 1e6)}s"
    seconds = round(us / 1e6)
    if seconds < 3600:  # noqa: PLR2004
        return f"{seconds // 60}m{seconds % 60:02d}s"
    minutes = round(seconds / 60)
    return f"{minutes // 60}h{minutes % 60:02d}m"


def _figures(value: float) -> str:
    """A number of three figures or so, without the zeros that say nothing."""
    places = 0 if value >= 100 else 1 if value >= 10 else 2  # noqa: PLR2004
    return f"{value:.{places}f}".rstrip("0").rstrip(".") if places else f"{value:.0f}"


class Lane(NamedTuple):
    """One depth of one track: spans that never overlap, sorted by start.

    Attributes:
      process: Whose.
      track: Which track of the document.
      depth: How deep.
      ids: The spans, by id, in order.
      starts: Where each starts, µs.
      ends: Where each ends, µs; sorted too, since none overlaps the next.
    """

    process: int
    track: int
    depth: int
    ids: list[int]
    starts: list[int]
    ends: list[int]


class Row(NamedTuple):
    """One row of the chart: a lane, and what the column of names says beside it.

    Attributes:
      process: Whose.
      lane: The lane, by index, or -1 for a process with nothing in it.
      label: What the column of names says, indented as deep as the process is.
      head: Whether it is its process's first row.
    """

    process: int
    lane: int
    label: str
    head: bool


class Laid:
    """One timeline document, read for drawing: columns by span id, and lanes.

    Attributes:
      strings: The document's string table.
      processes: Its processes.
      tracks: Its tracks.
      layout: Its layout digest.
      live: Whether the epic is still going.
      end: The last moment anything did, µs, and at least 1.
      starts: Every span's start, by id; likewise `durs`, `depths`, `cats`, `names`,
        `models`, `ins` and `outs`.
      lanes: Every lane, a track's in depth order.
    """

    def __init__(self, document: dict[str, Any]) -> None:
        """Reads one document.

        Args:
          document: `Timeline.document`.

        Raises:
          ValueError: If it is of a version this does not know.
        """
        if document.get("version") != _VERSION:
            raise ValueError(
                t(
                    "This timeline is version {theirs}; this view reads version {ours}.",
                    theirs=document.get("version"),
                    ours=_VERSION,
                )
            )
        self.strings: list[str] = document["strings"]
        self.processes: list[dict[str, Any]] = document["processes"]
        self.tracks: list[dict[str, Any]] = document["tracks"]
        self.layout = str(document["layout"])
        self.live = bool(document["live"])
        self.end = max(int(document["summary"]["end"]), 1)
        self.starts: list[int] = []
        self.durs: list[int] = []
        self.depths: list[int] = []
        self.cats: list[int] = []
        self.names: list[int] = []
        self.models: list[int] = []
        self.ins: list[int] = []
        self.outs: list[int] = []
        self.lanes: list[Lane] = []
        self._firsts: list[int] = []
        #: Each track's lanes, by depth.
        self._lanes: list[list[int]] = []
        for at, track in enumerate(self.tracks):
            columns: dict[str, list[int]] = track["spans"]
            first = len(self.starts)
            self._firsts.append(first)
            self.starts += columns["start"]
            self.durs += columns["dur"]
            self.depths += columns["depth"]
            self.cats += columns["cat"]
            self.names += columns["name"]
            self.models += columns["model"]
            self.ins += columns["in"]
            self.outs += columns["out"]
            deep = [
                Lane(int(track["process"]), at, depth, [], [], [])
                for depth in range(int(track["depths"]))
            ]
            for index, (start, dur, depth) in enumerate(
                zip(columns["start"], columns["dur"], columns["depth"], strict=True)
            ):
                lane = deep[depth]
                lane.ids.append(first + index)
                lane.starts.append(start)
                lane.ends.append(start + dur)
            self._lanes.append(
                list(range(len(self.lanes), len(self.lanes) + len(deep)))
            )
            self.lanes += deep
        #: Each process's children, in id order.
        self._children: dict[int, list[int]] = {}
        for one in self.processes:
            self._children.setdefault(int(one["parent"]), []).append(int(one["id"]))
        #: Each process, by its key.
        self._keyed = {self.key(at): at for at in range(len(self.processes))}

    def key(self, process: int) -> str:
        """What one process is called in every layout of the epic: its session key."""
        return str(self.processes[process]["key"])

    def place(self, ident: int) -> tuple[str, int, int, int]:
        """Where one span is, in a way that outlasts laying the epic out again.

        Args:
          ident: The span.

        Returns:
          Its process's key, which of that process's tracks, its depth and its start.
        """
        track = self.track_of(ident)
        process = int(self.tracks[track]["process"])
        tracks: list[int] = self.processes[process]["tracks"]
        return (
            self.key(process),
            tracks.index(track),
            self.depths[ident],
            self.starts[ident],
        )

    def placed(self, place: tuple[str, int, int, int]) -> int:
        """The span at a place :meth:`place` said, or -1 where there is none now."""
        key, nth, depth, start = place
        process = self._keyed.get(key)
        tracks: list[int] = [] if process is None else self.processes[process]["tracks"]
        if nth >= len(tracks) or depth >= len(self._lanes[tracks[nth]]):
            return -1
        lane = self.lanes[self._lanes[tracks[nth]][depth]]
        at = bisect.bisect_left(lane.starts, start)
        return lane.ids[at] if at < len(lane.ids) and lane.starts[at] == start else -1

    def track_of(self, ident: int) -> int:
        """The track one span is in."""
        return bisect.bisect_right(self._firsts, ident) - 1

    def lane_of(self, ident: int) -> int:
        """The lane one span is in, by index."""
        return self._lanes[self.track_of(ident)][self.depths[ident]]

    def above(self, lane: int) -> int:
        """The lane over one in its track, or -1 for one at depth 0."""
        held = self.lanes[lane]
        return self._lanes[held.track][held.depth - 1] if held.depth else -1

    def process_of(self, ident: int) -> int:
        """The process one span is in."""
        return int(self.tracks[self.track_of(ident)]["process"])

    def parents(self, process: int) -> list[int]:
        """Every process one hangs from, nearest first."""
        held: list[int] = []
        at = int(self.processes[process]["parent"])
        while 0 <= at < len(self.processes) and at not in held:
            held.append(at)
            at = int(self.processes[at]["parent"])
        return held

    def folds(self, process: int) -> bool:
        """Whether one process has anything to fold away: a second lane, or a process under it."""
        tracks: list[int] = self.processes[process]["tracks"]
        lanes = sum(len(self._lanes[one]) for one in tracks)
        return lanes > 1 or bool(self._children.get(process))

    def rows(self, folded: set[int]) -> list[Row]:
        """The rows of the chart: every process under the one it hangs from, a lane apiece.

        Args:
          folded: The processes folded to a row, which hides what hangs from them too.

        Returns:
          The rows, top first.
        """
        held: list[Row] = []
        roots = [
            at
            for at, one in enumerate(self.processes)
            if not 0 <= int(one["parent"]) < len(self.processes)
        ]
        waiting = [(one, 0) for one in reversed(roots)]
        seen: set[int] = set()
        while waiting:
            process, level = waiting.pop()
            if process in seen:
                continue
            seen.add(process)
            one = self.processes[process]
            tracks: list[int] = one["tracks"]
            lanes = [lane for track in tracks for lane in self._lanes[track]]
            mark = (
                ("▸ " if process in folded else "▾ ") if self.folds(process) else "  "
            )
            name = f"{'  ' * level}{mark}{self.strings[int(one['name'])]}"
            if process in folded:
                held.append(Row(process, lanes[0] if lanes else -1, name, head=True))
                continue
            if not lanes:
                held.append(Row(process, -1, name, head=True))
            for at, lane in enumerate(lanes):
                track = self.lanes[lane].track
                label = name if not at else ""
                if at and not self.lanes[lane].depth and track != tracks[0]:
                    label = (
                        f"{'  ' * level}  {self.strings[self.tracks[track]['name']]}"
                    )
                held.append(Row(process, lane, label, head=not at))
            waiting += [
                (child, level + 1)
                for child in reversed(self._children.get(process, []))
            ]
        return held

    def found(self, sought: str) -> list[int]:
        """Every span whose name holds some words, ignoring case, by start.

        Args:
          sought: The words.

        Returns:
          Their ids.
        """
        sought = sought.casefold()
        named = {at for at, one in enumerate(self.strings) if sought in one.casefold()}
        held = [at for at, name in enumerate(self.names) if name in named]
        return sorted(held, key=self.starts.__getitem__)


class Cell(NamedTuple):
    """One cell of a row as drawn: what it says, and how it is coloured.

    Attributes:
      text: What it says: one cell's worth, or "" behind a character two cells wide.
      hue: What it is coloured as -- a category, or `~` and a kind of process -- or "".
      span: What it is part of -- a span's id, a stack's place in the list -- or -1.
      how: `fill` for a cell the span covers, with its name written on it; `start` for one
        it covers from part way in, whose character is the gap before it; `end` for one it
        covers up to part way, whose character is the part covered; `tiny` for one holding
        spans narrower than itself; "" for none.
    """

    text: str
    hue: str = ""
    span: int = -1
    how: str = ""


_NOTHING = Cell(" ")


def _spread(text: str, width: int) -> list[str]:
    """Some words cut to a width with an ellipsis, a string per cell they take.

    Args:
      text: The words.
      width: How many cells.

    Returns:
      `width` strings: a character two cells wide is followed by "".
    """
    said = f" {text}"
    if sum(map(get_character_cell_size, said)) > width:
        said = f"{set_cell_size(said, width - 1)}…" if width > 2 else ""  # noqa: PLR2004
    held: list[str] = []
    for one in said:
        size = get_character_cell_size(one)
        if not size:
            if held:
                held[-1] += one
            continue
        if len(held) + size > width:
            break
        held += [one, ""] if size > 1 else [one]
    return held + [" "] * (width - len(held))


def bar(
    laid: Laid, lane: Lane, t0: float, scale: float, width: int, chosen: int = -1
) -> list[Cell]:
    """One lane across a window of time, a cell apiece.

    Args:
      laid: The timeline.
      lane: The lane.
      t0: Where the window starts, µs.
      scale: How many µs a cell is.
      width: How many cells.
      chosen: The span under the cursor, which a cell of spans narrower than itself says it
        holds where it does.

    Returns:
      `width` cells.
    """
    cells = [_NOTHING] * width
    starts, ends, ids = lane.starts, lane.ends, lane.ids
    t1 = t0 + width * scale
    # From the first span ending at the window or after: one of no length at its very start
    # is a span too.
    at = bisect.bisect_left(ends, t0)
    while at < len(ids) and starts[at] < t1:
        ident = ids[at]
        hue = laid.strings[laid.cats[ident]]
        x0, x1 = (starts[at] - t0) / scale, (ends[at] - t0) / scale
        first = math.floor(x0)
        if x1 <= first + 1:
            # Inside one cell, with every span after it that ends inside that cell too.
            after = bisect.bisect_right(ends, t0 + (first + 1) * scale, at + 1)
            if 0 <= first < width and not cells[first].how:
                held = chosen if ident <= chosen <= ids[after - 1] else ident
                cells[first] = Cell(_TINY, hue, held, "tiny")
            at = after
            continue
        body = first
        if x0 > first >= 0:
            gap = round((x0 - first) * 8)
            if gap < 8:  # noqa: PLR2004
                body = first + 1
                if not cells[first].how:
                    cells[first] = Cell(
                        _EIGHTHS[gap], hue, ident, "start" if gap else "fill"
                    )
            else:
                body = first + 1
        last = math.floor(x1)
        covered = round((x1 - last) * 8)
        if covered >= 8:  # noqa: PLR2004
            last += 1
        elif covered and last < width:
            cells[last] = Cell(_EIGHTHS[covered], hue, ident, "end")
        body, last = max(body, 0), min(last, width)
        if last > body:
            name = laid.strings[laid.names[ident]]
            cells[body:last] = [
                Cell(one, hue, ident, "fill") for one in _spread(name, last - body)
            ]
            before = cells[body - 1] if body else _NOTHING
            if (
                last - body > 1
                and before.how in ("fill", "end")
                and before.span != ident
            ):
                # Hard against the span before: the space its name starts with is an
                # eighth of a gap instead, so that two bars are not read as one.
                cells[body] = Cell(_EIGHTHS[1], hue, ident, "start")
        at += 1
    return cells


def ruler(t0: float, scale: float, width: int) -> str:
    """The time across a window, a tick every so often with the time it is.

    Args:
      t0: Where the window starts, µs.
      scale: How many µs a cell is.
      width: How many cells.

    Returns:
      `width` characters.
    """
    least = _TICKS * scale
    power = 10 ** math.floor(math.log10(max(least, 1.0)))
    step = next(one * power for one in (1, 2, 5, 10) if one * power >= least)
    held = [" "] * width
    tick = math.ceil(t0 / step) * step
    while (x := round((tick - t0) / scale)) < width:
        said = f"│{spaced(tick)}"
        if x >= 0:
            # The time only where it fits whole: `80m` cut from `80ms` is another time.
            said = said if x + len(said) <= width else said[:1]
            held[x : x + len(said)] = said
        tick += step
    return "".join(held)


def _walked(laid: Laid, t0: float, t1: float) -> list[tuple[int, float, int, int]]:
    """Every span in a stretch of time, each after the one it is under.

    Args:
      laid: The timeline.
      t0: Where the stretch starts, µs.
      t1: Where it ends.

    Returns:
      `(span, how long of it is inside the stretch, the span it is under or -1, its lane)`,
      lane by lane, a track's in depth order.
    """
    held: list[tuple[int, float, int, int]] = []
    for index, lane in enumerate(laid.lanes):
        lo = bisect.bisect_right(lane.ends, t0)
        hi = bisect.bisect_left(lane.starts, t1, lo)
        over = laid.above(index)
        parents = laid.lanes[over] if over >= 0 else None
        for at in range(lo, hi):
            start, end = lane.starts[at], lane.ends[at]
            up = -1
            if parents is not None:
                under = bisect.bisect_right(parents.starts, start) - 1
                if under >= 0 and parents.ends[under] >= start:
                    up = parents.ids[under]
            held.append((lane.ids[at], min(end, t1) - max(start, t0), up, index))
    return held


@dataclasses.dataclass(slots=True)
class Flamed:
    """One stack of the flame: what is under it, and what it weighs.

    Attributes:
      name: What it is.
      hue: What it is coloured as, as :class:`Cell` says.
      weight: What it weighs: its own spans, or those under it where they weigh more -- or
        both, counting spans -- so that a span that says what its calls came to is not
        weighed twice.
      own: What its own spans weigh.
      count: How many spans, its own and those under it.
      children: What is under it, heaviest first.
    """

    name: str
    hue: str
    weight: float = 0.0
    own: float = 0.0
    count: int = 0
    children: list[Flamed] = dataclasses.field(default_factory=list["Flamed"])


def _group(laid: Laid, process: int) -> str:
    """The stack one process is weighed in: its agent and the role it fills, or its name."""
    one = laid.processes[process]
    kind, name = str(one["kind"]), laid.strings[int(one["name"])]
    if kind != "session":
        return name or kind
    agent, role, label = (
        laid.strings[int(one.get(field, 0))] for field in ("agent", "role", "label")
    )
    agent, by = agent or name, role or label
    return f"{agent} ({by})" if by and by not in agent else agent


def flamed(
    laid: Laid, t0: float, t1: float, *, weight: str = "time", apart: bool = False
) -> Flamed:
    """Where a stretch of time went: each agent, flow or program, then its spans as they nest.

    Args:
      laid: The timeline.
      t0: Where the stretch starts, µs.
      t1: Where it ends.
      weight: What a span weighs: `time` inside the stretch, tokens `in` or `out`, or `count`.
      apart: Whether each session is a stack of its own under its agent, rather than merged.

    Returns:
      The whole, whose children are the agents (with the role each fills), flows and
      programs. A session's own span, and a flow's, is its stack; what is under it is by name.
    """
    whole = Flamed("all", "")
    kept: dict[tuple[int, str, str], Flamed] = {}

    def child(up: Flamed, name: str, hue: str) -> Flamed:
        held = kept.get((id(up), name, hue))
        if held is None:
            held = kept[id(up), name, hue] = Flamed(name, hue)
            up.children.append(held)
        return held

    tops: list[Flamed] = []
    for process, one in enumerate(laid.processes):
        kind = str(one["kind"])
        top = child(whole, _group(laid, process), f"~{kind}")
        if apart and kind != "flow":
            name = laid.strings[int(one["name"])]
            said = f"{name} {one.get('pid', 0)}" if kind == "os" else name
            top.children.append(top := Flamed(said, f"~{kind}"))
        tops.append(top)
    tokens = {"in": laid.ins, "out": laid.outs}.get(weight)
    frames: dict[int, Flamed] = {}
    for ident, lasting, up, lane in _walked(laid, t0, t1):
        cat, name = laid.strings[laid.cats[ident]], laid.strings[laid.names[ident]]
        held = laid.lanes[lane]
        under = frames.get(up)
        if under is not None:
            frame = child(under, name, cat)
        elif not held.depth and (
            cat == "session"
            or name == laid.strings[int(laid.processes[held.process]["name"])]
        ):
            frame = tops[held.process]
        else:
            frame = child(tops[held.process], name, cat)
        frames[ident] = frame
        frame.own += (
            lasting if weight == "time" else 1 if tokens is None else tokens[ident]
        )
        frame.count += 1
    walked: list[Flamed] = []
    waiting = [whole]
    while waiting:
        node = waiting.pop()
        walked.append(node)
        waiting += node.children
    # Every stack after the one it is part of: weighed from the leaves up.
    for node in reversed(walked):
        under = sum(one.weight for one in node.children)
        node.weight = node.own + under if weight == "count" else max(node.own, under)
        node.count += sum(one.count for one in node.children)
        node.children = sorted(
            (one for one in node.children if one.weight > 0),
            key=lambda one: -one.weight,
        )
    return whole


def listed(whole: Flamed) -> list[tuple[int, Flamed]]:
    """The stacks under the whole, each under the one it is part of, as the list says them.

    Args:
      whole: What :func:`flamed` gave.

    Returns:
      `(level, stack)`, the first few hundred.
    """
    held: list[tuple[int, Flamed]] = []
    waiting = [(0, one) for one in reversed(whole.children)]
    while waiting and len(held) < _LISTED:
        level, node = waiting.pop()
        held.append((level, node))
        waiting += [(level + 1, one) for one in reversed(node.children)]
    return held


def _deepest(whole: Flamed) -> int:
    """How many levels of the flame are drawn: as deep as its stacks go, a few at most."""
    deep = 0
    waiting = [(0, whole)]
    while waiting:
        level, node = waiting.pop()
        deep = max(deep, level)
        if level < _LEVELS:
            waiting += [(level + 1, one) for one in node.children]
    return deep


def icicle(whole: Flamed, width: int) -> list[list[Cell]]:
    """The flame drawn: a row per level, each stack as wide as its share of the whole.

    Args:
      whole: What :func:`flamed` gave.
      width: How many cells.

    Returns:
      A row of `width` cells per level, as deep as the stacks go and a few at most; a
      cell's `span` is its stack's place in :func:`listed`, or -1 past the end of it.
    """
    rows = [[_NOTHING] * width for _ in range(_deepest(whole))]
    if whole.weight <= 0:
        return rows
    order = {id(node): at for at, (_, node) in enumerate(listed(whole))}
    waiting = [(whole, 0.0, 0)]
    while waiting:
        node, x, level = waiting.pop()
        if level >= len(rows):
            continue
        for child in node.children:
            wide = child.weight / whole.weight * width
            a, b = round(x), min(round(x + wide), width)
            mine = order.get(id(child), -1)
            if b > a:
                said = _spread(child.name, b - a)
                rows[level][a:b] = [
                    Cell(_EIGHTHS[1], child.hue, mine, "start")
                    if not at and b - a > 1
                    else Cell(one, child.hue, mine, "fill")
                    for at, one in enumerate(said)
                ]
            waiting.append((child, x, level + 1))
            x += wide
    return rows


class Slice(NamedTuple):
    """Every span of a stretch of time going by one name, summed.

    Attributes:
      name: Their name.
      cat: Their category.
      spans: How many.
      total: µs of them inside the stretch.
      own: µs of that outside the spans under them, none less than nothing.
      mean: `total` a span.
      p50: The median span's µs.
      p95: The 95th percentile's.
      longest: The longest's.
      ins: Tokens in.
      outs: Tokens out.
    """

    name: str
    cat: str
    spans: int
    total: float
    own: float
    mean: float
    p50: float
    p95: float
    longest: float
    ins: int
    outs: int


def sliced(laid: Laid, t0: float, t1: float) -> list[Slice]:
    """Every name the spans of a stretch of time go by, with what they came to.

    Args:
      laid: The timeline.
      t0: Where the stretch starts, µs.
      t1: Where it ends.

    Returns:
      A slice per name and category, the most time first.
    """
    walked = _walked(laid, t0, t1)
    lasted = {ident: lasting for ident, lasting, _, _ in walked}
    own = dict(lasted)
    named: dict[tuple[int, int], list[int]] = {}
    for ident, lasting, up, _ in walked:
        if up in own:
            own[up] -= lasting
        named.setdefault((laid.names[ident], laid.cats[ident]), []).append(ident)
    held: list[Slice] = []
    for (name, cat), ids in named.items():
        times = sorted(lasted[one] for one in ids)
        total = sum(times)
        held.append(
            Slice(
                laid.strings[name],
                laid.strings[cat],
                len(ids),
                total,
                sum(max(own[one], 0) for one in ids),
                total / len(ids),
                _rank(times, 0.5),
                _rank(times, 0.95),
                times[-1],
                sum(laid.ins[one] for one in ids),
                sum(laid.outs[one] for one in ids),
            )
        )
    return sorted(held, key=lambda one: -one.total)


def _rank(times: list[float], share: float) -> float:
    """The time a share of some sorted times are no longer than."""
    return times[min(max(math.ceil(share * len(times)) - 1, 0), len(times) - 1)]


def described(laid: Laid, said: dict[str, Any]) -> str:
    """What the pane under the chart says of one span.

    Args:
      laid: The timeline.
      said: `Timeline.span` of it.

    Returns:
      Lines of markup.
    """
    ident = int(said["id"])
    process = laid.processes[int(said["process"])]
    track = laid.tracks[int(said["track"])]
    lines = [
        f"[b]{escape(str(said['name']))}[/]",
        _DOT.join(
            (
                escape(str(said["cat"])),
                escape(laid.strings[int(process["name"])]),
                escape(laid.strings[int(track["name"])]),
                t("depth {n}", n=said["depth"]),
            )
        ),
        _DOT.join(
            (
                t("start {time}", time=spaced(said["start"])),
                t("lasted {time}", time=spaced(said["dur"])),
                escape(str(said["at"])),
            )
        ),
    ]
    model = laid.strings[laid.models[ident]]
    if model or laid.ins[ident] or laid.outs[ident]:
        lines.append(
            _DOT.join(
                (
                    *((escape(model),) if model else ()),
                    f"{thousands(laid.ins[ident])} in",
                    f"{thousands(laid.outs[ident])} out",
                )
            )
        )
    args: dict[str, Any] = said["args"] or {}
    for key, value in list(args.items())[:_ARGS]:
        text = value if isinstance(value, str) else json.dumps(value, default=str)
        text = " ".join(text.split())
        text = text if len(text) <= _ARG else f"{text[: _ARG - 1]}…"
        lines.append(f"[$text-muted]{escape(str(key))}[/] {escape(text)}")
    if len(args) > _ARGS:
        lines.append(f"[$text-muted]+{t('{n} more', n=len(args) - _ARGS)}[/]")
    return "\n".join(lines)


def portrayed(laid: Laid, process: int) -> str:
    """What the pane under the chart says of one process.

    Args:
      laid: The timeline.
      process: The process.

    Returns:
      Lines of markup.
    """
    one = laid.processes[process]
    tracks: list[int] = one["tracks"]
    parent = int(one["parent"])
    start, end = int(one.get("start", 0)), int(one.get("end", 0))
    facts = [
        f"{t(field)} {escape(said)}"
        for field in ("agent", "role", "backend", "model", "label")
        if (said := laid.strings[int(one.get(field, 0))])
    ]
    more = [
        *((t("pid {pid}", pid=one["pid"]),) if one.get("pid") else ()),
        *(
            (
                t(
                    "parent {name}",
                    name=escape(laid.strings[int(laid.processes[parent]["name"])]),
                ),
            )
            if 0 <= parent < len(laid.processes)
            else ()
        ),
        *(
            (t("record {path}", path=escape(said)),)
            if (said := laid.strings[int(one.get("record", 0))])
            else ()
        ),
    ]
    return "\n".join(
        (
            f"[b]{escape(laid.strings[int(one['name'])])}[/]",
            _DOT.join((escape(str(one["kind"])), escape(laid.key(process)))),
            *(_DOT.join(line) for line in (facts, more) if line),
            _DOT.join(
                (
                    t("start {time}", time=spaced(start)),
                    t("lasted {time}", time=spaced(end - start)),
                    t("{n} tracks", n=len(tracks)),
                    _spans(sum(int(laid.tracks[at]["count"]) for at in tracks)),
                )
            ),
        )
    )


def summed(laid: Laid, t0: float, t1: float) -> str:
    """What the pane under the chart says of a stretch of time: what lies in it, by category.

    Args:
      laid: The timeline.
      t0: Where the stretch starts, µs.
      t1: Where it ends.

    Returns:
      Lines of markup: how long, how many spans and tokens, then each category's spans, time
      inside the stretch, and tokens in and out.
    """
    by: dict[str, list[float]] = {}
    for ident, lasting, _, _ in _walked(laid, t0, t1):
        held = by.setdefault(laid.strings[laid.cats[ident]], [0, 0, 0, 0])
        for at, value in enumerate((1, lasting, laid.ins[ident], laid.outs[ident])):
            held[at] += value
    count, _, ins, outs = (sum(one[at] for one in by.values()) for at in range(4))
    order = [one for one in _CATEGORIES if one in by]
    order += sorted(set(by) - set(order))
    return "\n".join(
        (
            f"[b]{t('Range')}[/]",
            _DOT.join(
                (
                    t("from {time}", time=spaced(t0)),
                    t("to {time}", time=spaced(t1)),
                    t("lasted {time}", time=spaced(t1 - t0)),
                )
            ),
            _DOT.join(
                (
                    _spans(int(count)),
                    t("{tokens} in", tokens=thousands(ins)),
                    t("{tokens} out", tokens=thousands(outs)),
                )
            ),
            (
                f"[$text-muted]{t('Category').lower():<10}{t('spans'):>7}{t('time'):>9}"
                f"{t('In').lower():>9}{t('Out').lower():>9}[/]"
            ),
            *(
                f"{escape(f'{cat:<10}')}{int(by[cat][0]):>7}{spaced(by[cat][1]):>9}"
                f"{thousands(by[cat][2]):>9}{thousands(by[cat][3]):>9}"
                for cat in order
            ),
        )
    )


def _spans(count: int) -> str:
    """How many spans, as the page says it."""
    return (
        t("{count} span", count=count)
        if count == 1
        else t("{count} spans", count=count)
    )


def _ruled(
    t0: float, scale: float, width: int, picked: tuple[float, float] | None
) -> str:
    """The ruler as markup, the range picked turned round on it where it is on screen."""
    said = ruler(t0, scale, width)
    if picked is None:
        return escape(said)
    a = min(max(math.floor((picked[0] - t0) / scale), 0), width)
    b = min(max(math.ceil((picked[1] - t0) / scale), a + 1), width)
    if a >= width or (picked[1] - t0) / scale < 0:
        return escape(said)
    return f"{escape(said[:a])}[reverse]{escape(said[a:b])}[/]{escape(said[b:])}"
