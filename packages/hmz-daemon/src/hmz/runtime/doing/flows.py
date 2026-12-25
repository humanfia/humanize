"""The flows there are, and the places they come from, as two objects rather than two modules.

What a flow is, is :mod:`hmz.flows`; finding one, reading one and running one is
:mod:`hmz.runtime.flowing`, and where the fetched ones are kept is the `verses` inside it.
All of it is reached from here so that a command line, an interface and a
daemon ask the one object rather than three modules apiece -- and so that the handful of
answers all three of them need spelled the same way, such as where a flowverse came from, are
spelled once.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import os
    from pathlib import Path

    from hmz.runtime.flowing import (
        Declaration,
        Flowverse,
        Index,
        Installed,
        LiveCall,
        Offer,
        Update,
    )
    from hmz.runtime.flowing.manifest import Skipped

__all__ = ["Flows", "Flowverses"]

#: For a directory under the flowverses home that is not a clone of anything, or is one whose
#: origin cannot be read. Its flows are still offered, so it is still listed -- but where it
#: came from is a question it has no answer to, which is not the same as having come from here.
_NOWHERE = "-"


class Flowverses:
    """Where flows come from: what places there are, what their indexes list, and what is installed.

    The same directories every way in walks, so that a flowverse added or a flow installed from
    a command line is one the interface offers a moment later.

    Args:
      workspace: The workspace whose own flows are one of the places, or None for the directory
        being run in.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace

    def all(self) -> list[Flowverse]:
        """Every place there is, in the order their flows are offered."""
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.flowverses()

    def nearest(self) -> list[Flowverse]:
        """The places a bare name searches, in lookup order."""
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.nearest()

    def find(self, name: str) -> Flowverse | None:
        """The place called this, or None for a name none answers to."""
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.named(name)

    def add(self, url: str, name: str = "") -> Flowverse:
        """Names a flowverse with a ref to a flowverse in your own flows, and fetches it.

        Args:
          url: `git+<url>[@<ref>][#<dir>]`, an archive's `https://` URL, or an absolute path
            to a directory or an archive.
          name: What to keep it under, defaulting to the name its URL ends in.

        Returns:
          The flowverse, fetched.

        Raises:
          ValueError: If the URL is none of those, the name is taken, is one of the ones
            always there, or is not one a directory may be called, or what is there is no
            flowverse.
          OSError: If it cannot be fetched or kept.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.add(url, name)

    def fetch(self, name: str) -> Flowverse:
        """Fetches one again, or for the first time.

        Args:
          name: What it is listed under.

        Returns:
          The flowverse, as it now stands.

        Raises:
          ValueError: If no place answers to that name, or it is one nothing fetches.
          OSError: If git or the download refused.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.fetch(name)

    def remove(self, name: str) -> bool:
        """Takes one away: the ref naming it, what was fetched, and every flow installed out of it.

        Args:
          name: What it is listed under.

        Returns:
          Whether there was one to take away.

        Raises:
          ValueError: If it is one of the ones that are always there.
          OSError: If the directory will not go.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.remove(name)

    def holds(self, one: Flowverse) -> list[Offer]:
        """What one place holds to run, by the name each flow is offered under.

        Reading a flow means running it, so this is the one question about a place with no
        cheap answer -- and it is asked of the place named rather than of all of them.

        Args:
          one: The flowverse.

        Returns:
          One offer per flow installed out of it, or written into it for your own two.
          Never a flow its index only lists.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import offers

            return offers(one)

    def index(self, name: str) -> Index:
        """Every flow one place lists, with its versions, as it was last fetched.

        Args:
          name: The flowverse.

        Returns:
          Its flows by id, each with every version, what could not be listed with why, and
          why it lists nothing where something is wrong with it. Nothing for a place that has
          not been fetched.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing.index import index

            return index(name)

    def install(self, flow: str, version: str = "") -> list[Installed]:
        """Installs one version of a flow a flowverse lists.

        Args:
          flow: The name it is offered under once installed: `ralph_loop` for one of
            `official`'s, `@<flowverse>/<id>` for one of another's.
          version: The version, or "" for the newest `v<semver>` that is not a prerelease.
            Naming another version of a flow that is installed switches it to that one.

        Returns:
          What is installed now: the one flow.

        Raises:
          ValueError: If that is no flow's name, the flowverse lists no such version, or the
            version holds no flow of that id.
          OSError: If a repository or archive cannot be fetched, or the flow cannot be copied.
        """
        with _within(self._workspace):
            from hmz.daemon._internal.model.verses import split
            from hmz.runtime.flowing.index import install

            return install(*split(flow), version)

    def uninstall(self, flow: str) -> bool:
        """Takes one installed flow away.

        Args:
          flow: The name it is offered under, as :meth:`install` takes it.

        Returns:
          Whether there was one to take away.

        Raises:
          ValueError: If that is no flow's name.
          OSError: If it will not go.
        """
        with _within(self._workspace):
            from hmz.daemon._internal.model.verses import split
            from hmz.runtime.flowing.index import uninstall

            return uninstall(*split(flow))

    def installed(self) -> list[Installed]:
        """Every flow installed out of a flowverse, and the version each is at."""
        with _within(self._workspace):
            from hmz.runtime.flowing.index import installed

            return installed()

    def updates(self) -> list[Update]:
        """Every installed flow its flowverse lists a newer `v<semver>` version of."""
        with _within(self._workspace):
            from hmz.runtime.flowing.index import updates

            return updates()

    def edited(self, one: Flowverse) -> bool:
        """Whether one has anything written into it that fetching it again would undo.

        Asked by whatever fetches without being asked to. A fetch resets the clone to what the
        repository says now, which is a fair thing to do on a key somebody pressed and not a
        fair thing to do behind them.

        Args:
          one: The flowverse.

        Returns:
          Whether there is anything of somebody's own in it, and False for one that is not a
          clone of a repository -- there being no fetch to take anything away.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return one.kind == "git" and verses.edited(one.at)

    def problem(self, one: Flowverse) -> str:
        """Why one lists nothing, or "": no `hmz.toml` at its root, one no flowverse's.

        Args:
          one: The flowverse.

        Returns:
          The reason in a line, "" for one not fetched yet and for your own two.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.problem(one)

    def origin(self, one: Flowverse) -> str:
        """Who named one: `builtin`, `workspace` or `user`, "" for your own two.

        `builtin` for `official`, `workspace` for one a ref in this project's `.hmz/flows`
        names, `user` for any other -- one in your own flows, `hmz flowverse add`'s or your own
        hand's, and one nothing names any more.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.origin(one)

    def skipped(self) -> list[Skipped]:
        """Every ref to a flowverse of your own, or of this project's, that names no flowverse.

        Returns:
          Each with why: a name another names already, one always listed, or one that is no
          directory's.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.skipped()

    def standing(self, one: Flowverse) -> str:
        """Which commit its clone stands at, which a fetch moves only where it brought something.

        Asked either side of a fetch by whatever fetches without being asked to. Most of those
        fetches bring nothing down -- the repository has not moved since the last one -- and
        everything that reads a place's flows reads them by running them, so what is done
        about a fetch that landed is worth doing only about the ones that landed something.

        Args:
          one: The flowverse.

        Returns:
          The commit, and "" for a directory that is not a clone -- which is what a place
          nobody has fetched yet reads as, and compares unequal to whatever it stands at once
          it has been.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.standing(one.at)

    def where(self, name: str) -> Path:
        """The directory one place is kept in, whether or not anything has been fetched into it."""
        with _within(self._workspace):
            from hmz.runtime.flowing import verses

            return verses.where(name)

    def plain(self, url: str) -> str:
        """A URL with whatever was signed into it taken out, as it may be printed."""
        from hmz.daemon._internal.model.verses import plain

        return plain(url)

    def whence(self, one: Flowverse, nowhere: str = _NOWHERE) -> str:
        """Where a place came from, as it may be shown to somebody.

        Asked of which flowverse it is rather than of whether its URL is empty. An empty URL
        means two different things -- the two directories your own flows live in, and a
        directory whose origin could not be read -- and answering both with the first would
        put your name on somebody else's flows.

        Args:
          one: The flowverse.
          nowhere: What to say for a directory that is not a clone of anything, or is one
            whose origin cannot be read. Whoever is showing it says it: a listing has a
            column of them and a sheet has a sentence.

        Returns:
          The URL with anything secret in it taken out, or what it is instead for the ones
          that have none. Scrubbed here rather than at each of the places that shows it: this
          line is printed every time the places are listed, and a token printed once is a
          token in the log of every job that ran it.
        """
        with _within(self._workspace):
            from hmz.daemon._internal.model.verses import MINE, plain
            from hmz.runtime.flowing.verses import shown

            if one.name in MINE:
                return f"your own flows in {shown(one.name)}"
            return plain(one.url) if one.url else nowhere


class Flows:
    """The flows there are: what is offered, what one of them takes, and what one says it is.

    Args:
      workspace: The workspace whose own flows are offered with the rest, or None for the
        directory being run in.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace
        self._verses = Flowverses(workspace)

    @property
    def verses(self) -> Flowverses:
        """Where the flows come from."""
        return self._verses

    def all(self) -> list[Offer]:
        """Every flow there is to run, by the name `-f` takes."""
        with _within(self._workspace):
            from hmz.runtime.flowing import found

            return found()

    def skipped(self) -> list[tuple[str, Skipped]]:
        """What looks like a flow where flows are kept and is not taken, and why.

        Returns:
          Each with the flowverse it is in: a directory or archive whose `hmz.toml` cannot be
          read, is of a type not taken there, or repeats an id.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing.finding import skipped

            return skipped()

    def find(self, named: str) -> str:
        """The file one flow is written in.

        Args:
          named: The flow, by the name it is offered under or by a path to it, which starts
            with `.`, `/` or `~`.

        Returns:
          The path to run, resolved -- and "" where nothing answers to it, rather than an
          exception whoever asked would have to tell apart from a flow that is genuinely
          called that. Whether a flow is there is answered by anything coming back at all:
          a name is never read as a path, so `demo.py` is no flow even where there is a file
          of that name, and `./demo.py` is the one there is.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import find

            return find(named)

    def missing(self, named: str, *, own: bool) -> str:
        """Why a name is missing in this workspace, as the runner reports it."""
        with _within(self._workspace):
            from hmz.runtime.flowing.finding import missing

            return missing(named, own=own)

    def about(self, named: str) -> str:
        """The line a flow says about itself, and "" for one that says nothing."""
        with _within(self._workspace):
            from hmz.runtime.flowing import about

            return about(named)

    def declared(self, named: str | os.PathLike[str]) -> Declaration:
        """Everything a flow declares: its agent and environment roles, params and marks.

        What a picker offers a flow's roles from, and what a line naming them is read
        against -- the roles the runtime fills among them, marked as such.

        Args:
          named: The flow, by the name `-f` takes, a path, or a ref.

        Returns:
          The declaration, named and described as its entry point is in the flow's
          `hmz.toml` where it says.

        Raises:
          FlowException: If the flow cannot be loaded -- not there, not a ref, written wrong
            -- as the flow API names what went wrong.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import described
            from hmz.runtime.flowing.verses import spelled

            return described(spelled(named))

    def resumes(self, named: str | os.PathLike[str]) -> bool:
        """Whether a flow says it can be picked up where the last run of it left off."""
        with _within(self._workspace):
            return self.declared(named).resumable

    def fork(
        self, named: str, into: str | os.PathLike[str] | None = None
    ) -> tuple[str, str]:
        """Copies a flow into this project's own flows, whole -- what it imports and all.

        Args:
          named: The flow, by the name it is offered under.
          into: Where to put it, defaulting to this project's own flows.

        Returns:
          The directory and qualified name of the copy. A custom destination has no
          offered name and returns an empty string for it.

        Raises:
          ValueError: If nothing of that name is a flow, or there is already one of that
            name here -- which is a copy to edit, run or take away rather than one to write
            over.
          OSError: If it cannot be copied.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import fork

            return fork(named, into)

    def running(self) -> tuple[LiveCall, ...]:
        """Every flow call going in this process now, oldest first.

        Each says its flow, how deep it is and which call made it: the running tree, read the
        same way from anywhere, inside a flow or out.
        """
        with _within(self._workspace):
            from hmz.runtime.flowing import running

            return running()


def _within(
    workspace: str | os.PathLike[str] | None,
) -> contextlib.AbstractContextManager[None]:
    """Where `here` is while flows are asked about: the workspace, where one was named."""
    from hmz.daemon._internal.places import working_in

    return contextlib.nullcontext() if workspace is None else working_in(workspace)
