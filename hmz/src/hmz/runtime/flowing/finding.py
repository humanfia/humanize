"""Where a flow is, what it is called, and the flow a name comes to.

A flow is named rather than pathed: `hmz exec -f ralph_loop` is a name, and a path -- which
starts with `.`, `/` or `~`, and nothing else does -- is what is left for a flow that is nowhere
any of them are kept. A name is looked for in the places flows come from, which is every
[flowverse](verses.py) there is -- Humanize's own, which is `official` and is whatever was
installed out of its index, whatever was installed out of the indexes somebody added, and the
flows of your own here and in your home directory. Those last two are `local` and `user`, and
are flowverses like the rest of them. A flow an index lists and nobody installed is not among
them: it is a flow to install (:mod:`index`), and a name that only an index answers to says so.

A flow is a directory holding an `hmz.toml`, or an archive of one (:mod:`manifest`), found
anywhere under the directory a place keeps its flows in: every directory and archive holding
one is a flow, and nothing under it is looked at. Its `id` is what it is called, and each entry
point it declares is `<id>:<key>` -- or plain `<id>`, for a flow that has just the one.
Humanize's own are called bare and every other place's after an `@`: `@theirs/review`,
`@local/goal`. Which flow a bare name means is nearest first -- yours, then everybody else's --
so a flow of your own may stand in for one of Humanize's by taking its id, and `@local/goal` is
the spelling that says which one it is.

What a place holds is read off the `hmz.toml` of each flow, without importing any of them:
importing one is :mod:`loading`'s to do, once per flow and afresh when its files change, so a
flow rewritten between two runs of it -- by hand, or by an agent it is itself driving -- is the
flow that runs next.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from hmz import here
from hmz.model.verses import AT, MINE, called, renamed, split

from .manifest import Flow, FlowverseRef, ManifestError, Skipped, opened, scan
from .verses import flowverses, holds, named, nearest, pathed

if TYPE_CHECKING:
    from .declaring import Declaration
    from .engine import FlowImpl
    from .verses import Flowverse

__all__ = [
    "ENTRY",
    "Held",
    "Offer",
    "about",
    "at",
    "beside",
    "described",
    "entry",
    "find",
    "fork",
    "found",
    "held",
    "inside",
    "offered",
    "offers",
    "placed",
    "pointed",
    "resolved",
    "shown",
    "skipped",
    "within",
]

#: What a package keeps its own code in. A flow's `__init__` entry point is this file of its
#: directory.
ENTRY = "__init__.py"


def placed(file: str | os.PathLike[str]) -> Path:
    """Where a flow's file is, the one way every flow's file is said, links followed.

    Every link is followed, the file's own included -- one flow is one file, however many
    links lead to it -- but an `__init__.py`'s own: that is what makes its directory a
    package, and a link standing in for one leads to a file of some other name in some other
    directory. So for one, only the directory it is in is followed.

    Args:
      file: The file, as found or as the code defined in it says.

    Returns:
      The path, absolute.
    """
    file = Path(file)
    if file.name != ENTRY:
        return Path(os.path.realpath(file))
    return Path(os.path.realpath(file.parent)) / ENTRY


#: What a flow's id is separated from the key of one of its entry points by.
_INSIDE = ":"


class Offer(NamedTuple):
    """One flow there is to run, as whatever is offering them lists it.

    Attributes:
      whose: Where it came from: a flowverse by name, or `local` and `user` for the flows of
        this project and of yours.
      name: What to call it, which is what `-f` takes: `ralph_loop`, `humanize1:gen-plan`,
        `@local/x`.
      about: The line it says about itself, or "" for one that says nothing.
    """

    whose: str
    name: str
    about: str = ""


class Held(NamedTuple):
    """What one directory of flows holds.

    Attributes:
      flows: Every flow in it, each where it is -- the directory holding its `hmz.toml`, or
        the archive -- and what its `hmz.toml` says; the first of an id where two share one.
      refs: Every flowverse-ref in it, likewise: only in a directory of your own.
      skipped: Everything in it that looked like one of those and is not taken, with why.
    """

    flows: list[tuple[Path, Flow]]
    refs: list[tuple[Path, FlowverseRef]]
    skipped: list[Skipped]


def held(under: Path, *, mine: bool = False) -> Held:
    """What one directory of flows holds, searched all the way down, nothing imported.

    Args:
      under: The directory, which may not be there at all.
      mine: Whether it is one of your own, `local` or `user`, which may hold flowverse-refs
        beside flows. An installed flowverse's holds flows alone.

    Returns:
      Its flows, its flowverse-refs and what was skipped, each in the order searched.
    """
    allowed = ("flow", "flow-ref", "flowverse-ref") if mine else ("flow",)
    found, skipped = scan(under, allowed)
    flows: list[tuple[Path, Flow]] = []
    refs: list[tuple[Path, FlowverseRef]] = []
    ids: dict[str, Path] = {}
    for one in found:
        said = one.manifest
        if isinstance(said, Flow):
            first = ids.get(said.id)
            if first is not None:
                skipped.append(
                    Skipped(one.at, f"{first} is a flow called {said.id} already")
                )
                continue
            ids[said.id] = one.at
            flows.append((one.at, said))
        elif isinstance(said, FlowverseRef):
            refs.append((one.at, said))
        else:
            skipped.append(
                Skipped(one.at, "a flow-ref is followed only inside a flowverse")
            )
    return Held(flows, refs, skipped)


def found() -> list[Offer]:
    """Every flow there is to run, and where each came from.

    Every place asked the same question, which is :func:`offers`, and asked it in the order
    they are offered in: the ones installed out of Humanize's own index, then the ones installed
    out of whatever flowverses have been added, then this project's own flows and yours.

    Returns:
      One per entry point of every flow there is to run, which is never one an index merely
      lists: `<id>` for a flow with one entry point and `<id>:<key>` apiece for one with
      several -- Humanize's own bare and every other after `@<where it came from>/`, so a
      flow of yours that happens to share an id with one of Humanize's is a different flow
      here rather than the same one.
    """
    return [one for verse in flowverses() for one in offers(verse)]


def entry(under: Path, name: str, *, mine: bool = False) -> Path | None:
    """The directory of the flow called `name` in one directory of flows.

    Args:
      under: The directory the flows are in.
      name: The flow's id.
      mine: Whether it is one of your own, as :func:`held` takes it.

    Returns:
      The directory holding its `hmz.toml` -- for an archive, the one it was unpacked into --
      or None where there is no such flow, or its archive cannot be unpacked.
    """
    for at_, said in held(under, mine=mine).flows:
        if said.id == name:
            try:
                return opened(at_)
            except ManifestError:
                return None
    return None


def within(one: Flowverse, name: str) -> Path | None:
    """The directory of the flow called `name` in one flowverse, wherever it keeps it.

    Args:
      one: The flowverse.
      name: The flow's id.

    Returns:
      The directory, or None where the flowverse holds no such flow.
    """
    return entry(holds(one), name, mine=one.name in MINE)


def beside(at_: Path, name: str) -> Path | None:
    """The flow a name means from inside one flow: one of the same place, by its id.

    Args:
      at_: The directory of the flow asking.
      name: The flow's id.

    Returns:
      Its directory: of the flow of that id in the place the flow asking is in, or -- for a
      flow in no place, one named by its path -- of a flow directory of that id beside it.
      None where there is neither.
    """
    from hmz import cache

    real = Path(os.path.realpath(at_))
    for verse in flowverses():
        root = Path(os.path.realpath(holds(verse)))
        if real.is_relative_to(root):
            return within(verse, name)
    if real.parent == Path(os.path.realpath(cache() / "archives")):
        # Unpacked out of an archive: what is beside it is other archives, nothing of its.
        return None
    return _sibling(real.parent, name)


def _sibling(under: Path, name: str) -> Path | None:
    """The flow directory of that id directly inside one directory, its others unsearched."""
    from .manifest import FILE, read

    try:
        children = sorted(under.iterdir())
    except OSError:
        return None
    for child in children:
        if child.name.startswith((".", "_")):
            continue
        try:
            if not (child / FILE).is_file():
                continue
            said = read(child)
        except (OSError, ManifestError):
            continue
        if isinstance(said, Flow) and said.id == name:
            return child
    return None


def _names(said: Flow) -> list[tuple[str, str]]:
    """What each entry point of a flow is offered as, and the line it says about itself."""
    keys = sorted(said.entries)
    if len(keys) == 1:
        only = said.entries[keys[0]]
        return [(said.id, only.description or said.description)]
    return [(f"{said.id}{_INSIDE}{key}", said.entries[key].description) for key in keys]


def offered(under: Path, *, mine: bool = False) -> list[str]:
    """Every flow in one directory of flows, by the name each is offered under.

    Args:
      under: The directory the flows are in, which may not be there at all.
      mine: Whether it is one of your own, as :func:`held` takes it.

    Returns:
      One name per entry point, alphabetically: `<id>` for a flow with one, `<id>:<key>`
      for one with several. Nothing at all where there is no such directory.
    """
    return sorted(
        name for _, said in held(under, mine=mine).flows for name, _ in _names(said)
    )


def offers(one: Flowverse) -> list[Offer]:
    """Every flow one flowverse offers, and the name each is offered by.

    The one place that rule is written down. :func:`found` asks this of every flowverse in
    turn, and so does anything that wants a single one's.

    Args:
      one: The flowverse.

    Returns:
      One per entry point, alphabetically: `@<flowverse>/<id>[:<key>]`, except for
      Humanize's own, which are called bare. The line each says is its entry point's
      `description` in the flow's `hmz.toml`, or the flow's own for a flow with one entry
      point. Nothing is imported to say so. Nothing at all for a flowverse nothing has been
      installed out of, `official` included.
    """
    return sorted(
        (
            Offer(one.name, called(one.name, name), said)
            for _, flow in held(holds(one), mine=one.name in MINE).flows
            for name, said in _names(flow)
        ),
        key=lambda offer: offer.name,
    )


def skipped() -> list[tuple[str, Skipped]]:
    """Everything in a place flows are kept in that looks like a flow and is not taken.

    Returns:
      Each with the flowverse it is in, in the order the places are offered: a directory or
      archive whose `hmz.toml` cannot be read, is of a type not taken there, or repeats an id.
    """
    return [
        (verse.name, one)
        for verse in flowverses()
        for one in held(holds(verse), mine=verse.name in MINE).skipped
    ]


def pointed() -> list[tuple[str, str]]:
    """Every flowverse-ref among your own flows, here and in your home directory.

    Returns:
      Each as the name of the directory it is in and the URL it holds, nearest first.
    """
    return [
        (at_.name, said.url)
        for verse in flowverses()
        if verse.name in MINE
        for at_, said in held(holds(verse), mine=True).refs
    ]


def about(named_: str) -> str:
    """The line one flow says about itself, for whoever is choosing between them.

    Args:
      named_: What the flow is called, as :func:`found` calls it.

    Returns:
      What :func:`shown` says it says; "" for a flow that says nothing or cannot be read.
    """
    from hmz.flows import FlowException

    try:
        flow = resolved(named_)
    except (FlowException, OSError):
        return ""
    home = flow.home
    if home is None:
        return flow.description or ""
    return shown(flow)[1]


def described(named_: str) -> Declaration:
    """Everything the flow a name comes to declares, named and described as it is shown.

    Args:
      named_: What the flow is called, as :func:`resolved` takes it.

    Returns:
      Its declaration, with the name and line :func:`shown` gives it.

    Raises:
      FlowException: As :func:`resolved` raises it, or describing it does.
    """
    import dataclasses

    flow = resolved(named_)
    name, line = shown(flow)
    return dataclasses.replace(flow.describe(), name=name, description=line or None)


def shown(flow: FlowImpl) -> tuple[str, str]:
    """What a flow is shown as, and the line it says: its `hmz.toml`'s, over `@flow`'s.

    The line is what a list of flows shows too: the entry point's `description`, else -- for
    a flow with one entry point -- the flow's own, and only then the one `@flow` gives it,
    which a list does not import the flow to read.

    Args:
      flow: The flow, loaded.

    Returns:
      The `name` of the entry point its `hmz.toml` declares it as, else the one `@flow` gives
      it; and the line.
    """
    home = flow.home
    said = (
        None
        if home is None
        else home.manifest.entries.get(flow.ref.rpartition(_INSIDE)[2])
    )
    if home is None or said is None:
        return flow.name, flow.description or ""
    own = home.manifest.description if len(home.manifest.entries) == 1 else ""
    return said.name or flow.name, said.description or own or flow.description or ""


def resolved(named_: str) -> FlowImpl:
    """The flow a name comes to, loaded, as a way in runs it.

    Anything :func:`hmz.flows.load` takes where no flow is asking: a bare name nearest first,
    `[@<flowverse>/]<id>`, either with `:<key>`, a path, or a `git+<url>[#<subdir>]` ref,
    which is fetched here, on this thread.

    Args:
      named_: What the flow is called.

    Returns:
      The flow.

    Raises:
      FlowRefError: If `named_` is no ref, or is relative to a flow when none is asking.
      FlowNotFound: If nothing answers to it -- saying so where an index lists it and it is
        only not installed, where an index it could be in has not been fetched, and where it
        is said the way names were before the `@`, or is a path with no `./` before it.
      FlowDefinitionError: If what it names is written wrong or will not import.
      FlowLoadConflict: If loading it would replace a module a run going now uses.
    """
    from hmz.flows import FlowNotFound, FlowRefError

    from .engine import FlowImpl
    from .loading import load

    try:
        found_ = load(named_, {})
    except FlowNotFound as missing:
        # Only for a name nothing answers to: one that found its module and then no flow in
        # it is a flow to correct, whatever has been installed.
        if "#" in named_ or find(named_):
            raise
        why = _missing(named_)
        if not why:
            raise
        raise FlowNotFound(f"{named_}: {why}") from missing
    except FlowRefError:
        # A name said the way names were before the `@` is no name now, and is told what is.
        asked = _split(named_)[0]
        now = renamed(asked, [one.name for one in flowverses()])
        if now == asked:
            raise
        raise FlowNotFound(
            f"{named_}: a flow of {asked.partition('/')[0]} is called {now} now"
        ) from None
    if isinstance(found_, FlowImpl):
        flow = found_
    else:
        # Fetched on this thread: a way in asks before anything runs, and has no loop yet.
        _ = found_.name
        fetched = found_.flow
        assert fetched is not None  # noqa: S101 -- asking its name fetched it
        flow = fetched
    return flow


def _missing(named_: str) -> str:
    """Why a flow that was named is not there, where something other than a typo is why.

    An index lists flows nobody has installed, so "no such flow" would be the answer to a name
    that is right, given by the one thing that knows where it could be had. And an index is
    offered before it is fetched -- `official` is there from the start -- so a name could be
    right about an index that has not been downloaded yet. A name that said which place it came
    from is a question about that place alone; a bare one is asked of every one of them. And
    names were said otherwise before the `@` -- `local/x`, `theirs/x` -- and a path did not
    have to start with `./`, so a name that is one of those is told what it is now.

    Args:
      named_: What was asked for, as it was written.

    Returns:
      The reason, or "" where no index lists it and every one it could be in was fetched.
    """
    from .index import index

    asked = _split(named_)[0]
    try:
        whose, flow = split(asked)
    except ValueError:
        return ""
    outright = asked.startswith(AT)
    places = [
        one
        for one in flowverses()
        if one.url and (one.name == whose if outright else True)
    ]
    listing = [
        one.name
        for one in places
        if any(listed.rpartition("/")[2] == flow for listed in index(one).flows())
    ]
    if listing:
        return f"not installed -- install it from /flow (flowverse {listing[0]})"
    now = renamed(asked, [one.name for one in flowverses()])
    if now != asked:
        return f"a flow of {asked.partition('/')[0]} is called {now} now"
    if _path(asked):
        return f"a path starts with ./, / or ~, as ./{asked} does"
    waiting = [one.name for one in places if not one.fetched]
    if not waiting:
        return ""
    which = "flowverse has" if len(waiting) == 1 else "flowverses have"
    return f"the {' and '.join(waiting)} {which} not been fetched yet -- fetch it from /flow"


def _split(named_: str) -> tuple[str, str]:
    """One flow's name, split into the file and the flow inside it.

    Args:
      named_: What the flow is called.

    Returns:
      The file's name and the name inside it, which is "" for a file's own flow. A colon in a
      path -- a Windows drive, a URL somebody pasted -- is not one of these: only the last
      one is read, and only where what follows it is a name rather than a path.
    """
    at, sep, inside = named_.rpartition(_INSIDE)
    if not sep or os.sep in inside or "/" in inside:
        return named_, ""
    return at, inside


def find(named_: str) -> str:
    """Where the flow called this is.

    Args:
      named_: A flow's name -- `ralph_loop`, `@local/scheduler`, `humanize1:gen-plan` -- or
        the path to a flow, which starts with `.`, `/` or `~`: its directory, or an archive
        of it.

    Returns:
      The directory holding its `hmz.toml` -- for an archive, the one it was unpacked into:
      the flow the flowverse named holds, else the nearest flow of a bare name, else the
      directory the path names, whatever it holds -- and "" if nothing answers to it. A name
      that happens to be a directory where this runs is a name and not a path. Resolved,
      since a flow is free to change the working directory the name was resolved against.
    """
    at_, _ = _split(named_)
    if pathed(at_):
        return _path(os.path.expanduser(at_))
    try:
        whose, flow = split(at_)
    except ValueError:
        return ""
    if at_.startswith(AT):
        # Named outright -- `@local/scheduler` -- which is the spelling that says which place
        # it came from, and so the one that cannot be stood in for.
        verse = named(whose)
        places = [] if verse is None else [verse]
    else:
        # Nearest wins: this project, then yours, then whatever there is to run -- so a flow
        # of your own may stand in for one of Humanize's by taking its id.
        places = nearest()
    for verse in places:
        found_ = within(verse, flow)
        if found_ is not None:
            return os.path.realpath(found_)
    return ""


def _path(said: str) -> str:
    """The directory a path names a flow by, or "" for one that names none.

    A directory, whatever it holds -- loading one with no `hmz.toml` says so -- or an archive,
    unpacked. A relative one is read from the workspace :func:`hmz.working_in` names, where
    there is one, rather than from wherever the process serving that workspace happens to be
    run in.
    """
    path = Path(os.path.join(here().parent, said))
    if path.is_dir():
        return os.path.realpath(path)
    if path.is_file():
        try:
            return os.path.realpath(opened(path))
        except ManifestError:
            return ""
    return ""


def at(named_: str) -> str:
    """The flow's own directory, which is where what it brings with it lives.

    Args:
      named_: A flow's name, as :func:`find` takes it.

    Returns:
      The directory its `hmz.toml` is in, and "" for a name nothing answers to.
    """
    return find(named_)


def inside(named_: str) -> str:
    """Which of the flows in a file this name asks for.

    Args:
      named_: What the flow is called.

    Returns:
      The name after the colon, or "" for the flow a file holds under its own name.
    """
    return _split(named_)[1]


def fork(named_: str, into: str | os.PathLike[str] | None = None) -> str:
    """Copies one flow into this project's own, to be changed however you like.

    A flow is a directory, which is what makes this a copy rather than a rewrite: its
    `hmz.toml`, its entry points, whatever they import beside them and the `skills/` it brings
    all come across, and what lands is a flow of yours under the id it already had. Yours are
    looked in first, so from then on that id means the copy -- `@theirs/rlar` forked is
    `@local/rlar`, and `-f rlar` runs what you have since made of it. A flow that came as an
    archive lands as the directory it unpacks to.

    Which is the way to change a flow at all: an installed flow is somebody else's release and
    is installed again over whatever was written into it, so an edit made there is an edit
    that goes away with the next update.

    Args:
      named_: The flow to copy, by the name it is offered under.
      into: Where to put it, defaulting to this project's own flows.

    Returns:
      The directory it was copied to.

    Raises:
      ValueError: If there is no such flow, or there is already something of its id there --
        which is a copy to edit, run or take away rather than one to write over.
    """
    import shutil
    import tempfile

    from .index import RECORD
    from .manifest import read

    found_ = find(named_)
    if not found_:
        raise ValueError(f"there is no flow called {named_} to copy")
    try:
        said = read(Path(found_))
    except ManifestError as why:
        raise ValueError(f"{named_} is no flow to copy: {why}") from None
    if not isinstance(said, Flow):
        raise ValueError(f"{named_} is a {said.type}, not a flow to copy")  # noqa: TRY004
    name = said.id
    mine_ = (
        Path(os.path.expanduser(str(into))) if into is not None else here() / "flows"
    )
    for at_, other in held(mine_, mine=True).flows:
        if other.id == name:
            raise ValueError(
                f"there is already a flow of your own called {name}, at {at_}"
            )
    # This project's own through its directory, which moves one kept under the name it had
    # before: a copy made into a new `.hmz/` would hide every flow still in the old one.
    mine = os.path.expanduser(str(into)) if into is not None else str(here() / "flows")
    at_ = os.path.join(mine, name)
    if os.path.lexists(at_):
        raise ValueError(f"there is already a flow of your own at {at_}")
    os.makedirs(mine, exist_ok=True)
    # Copied beside and then moved into place: a copy that fails partway -- a disk that filled,
    # a file that could not be read -- would otherwise leave half a flow under the name, which
    # is a flow that will not run, cannot be forked again, and hides the one it was copied from.
    holding = tempfile.mkdtemp(dir=mine, prefix=f".{name}.")
    try:
        held_ = os.path.join(holding, name)
        # The whole directory: what a flow is made of travels with it, which is what makes a
        # copy of one a flow rather than half of one. Not the record an installed one carries,
        # which would say the copy is a release of somebody else's.
        shutil.copytree(
            found_, held_, ignore=shutil.ignore_patterns(RECORD, "__pycache__")
        )
        os.replace(held_, at_)
    finally:
        shutil.rmtree(holding, ignore_errors=True)
    return at_
