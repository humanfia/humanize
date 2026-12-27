"""Where flows come from: every place there is one, and what each of them is called.

A flowverse is a directory, or an archive of one, whose root holds an `hmz.toml` of
`type = "flowverse"` (:mod:`manifest`): its `flows` subdirectory is searched all the way down
for the flows it lists, each a flow it holds or a ref to one somewhere else
(:mod:`index`). It comes from one of three places: a git repository, `git+<url>[@<ref>][#<dir>]`,
cloned shallow into `~/.local/share/hmz/flowverses/<name>/clones/<digest>/`; an archive on the web,
kept under `downloads/` by source URL; or a local directory or archive. Nothing in it
runs: what runs is what somebody chose to install out of it, which is kept beside it, in
`installed/`, and offered under the flowverse's name. Fetching one again changes what may be
installed, and never what runs.

A flowverse is named by a ref to it: an `hmz.toml` of `type = "ref"` whose `[ref]` holds
`of = "flowverse"` and its `url`, in a directory of your own flows -- this project's
`.hmz/flows` or the one in your home -- whose directory's name is the flowverse's.
`hmz flowverse add` writes one into the one in your home; one of a name already taken is
passed over, with why.

What a flow is called says which flowverse it is of. Humanize's own are said bare, by the
`id` of their `hmz.toml` -- `ralph_loop` -- and every other place's after an `@` and its name:
`@theirs/review`, `@local/scheduler`. Anything starting with `.`, `/` or `~` is a path
instead, and nothing else is. How those names are put together and taken apart is
:mod:`hmz.model.verses`, which every end reads.

Three are always there, and none of them can be added or taken away. `official` is Humanize's
own, a ref to a flowverse built in, and is there whether or not it has been fetched yet: a list that
only mentioned it once somebody had thought to add it would be a list that hid what there is.
And `local` and `user` are the flows of your own: this project's own flows directory, and the
one in your home. Those two are places rather than flowverses -- nothing fetches them, nothing
is installed into them, and what is in one is whatever you put there -- but they are listed
with the rest all the same, because everything that goes looking for a flow has one question
to ask and one list to ask it of. A bare `goal` finds your user flow before Humanize's.
The project's flow is `@local/goal`, even when it is the only one of that id.

Humanize keeps no flow in the package: every flow of its own is installed out of `official`
like any other, and until one is there is nothing to run but a chat, which is no flow.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO, TYPE_CHECKING, Literal

from hmz.daemon._internal.model.verses import (
    KEPT,
    LOCAL,
    MINE,
    NAMED,
    OFFICIAL,
    USER,
    fetched_at,
    kept_at,
    lookup_order,
    pathed,
    plain,
    tilded,
    url_key,
)
from hmz.daemon._internal.places import data, here

from .manifest import (
    ARCHIVES,
    FILE,
    FORMAT,
    ManifestError,
    Ref,
    Skipped,
    Source,
    opened,
    read,
    source,
)
from .manifest import (
    Flowverse as Described,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from http.client import HTTPMessage

__all__ = [
    "OFFICIAL_URL",
    "TAGS",
    "Flowverse",
    "add",
    "clone",
    "described",
    "download",
    "edited",
    "fetch",
    "flowverses",
    "holds",
    "named",
    "nearest",
    "origin",
    "pathed",
    "problem",
    "refresh",
    "remove",
    "shown",
    "skipped",
    "source_key",
    "spelled",
    "standing",
    "stem",
    "tags",
    "under",
    "where",
]

#: Humanize's own flowverse, which is listed as :data:`hmz.model.verses.OFFICIAL` whether or
#: not it has been fetched: what there is to install is not the same question as what has been
#: downloaded, and somebody who has never fetched it should still be able to see it and say so.
OFFICIAL_URL = "git+https://github.com/humanfia/flowverse"

#: The names a flowverse cannot be added under, being the three that are always listed.
_ALWAYS = (OFFICIAL, LOCAL, USER)

#: How long a fetch is given before it is called off. A clone of a repository of text files is
#: seconds; a minute is the difference between slow and not answering.
_PATIENCE = 60.0

#: A commit written out, which a ref after `@` may be as well as a branch or a tag.
_COMMIT = re.compile(r"[0-9a-f]{40}\Z")

#: What git is run with: never a prompt for a password nobody is there to type.
_QUIET = {"GIT_TERMINAL_PROMPT": "0"}

#: What answers whichever host asks: handed on for a repository the user named, and never for
#: one somebody else did. The last two are settings of git's own, one of which may be a password.
_ANSWERS = (
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
)
_SETTINGS = ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")

#: A token of GitHub's own, which for what somebody else named is there only where GitHub has it.
_GITHUB = ("GH_TOKEN", "GITHUB_TOKEN")

#: What such a program needs to ask its user, and each setting there is said to be by its number.
_DISPLAY = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")
_NUMBERED = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")

#: What a URL says before its path: read as it is written, where `urlsplit` would leave
#: characters out and so come to another host than git does.
_NETLOC = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://([^/?#]+)/")

#: The most an archive downloaded for a flowverse or a flow may weigh: far beyond any of them.
_MOST_BYTES = 1 << 30

#: Where, inside a flowverse's own directory, what its refs' repositories tag is kept, as
#: it was when the flowverse was last fetched (:mod:`index`).
TAGS = "tags.json"


@dataclass(frozen=True, slots=True)
class Flowverse:
    """One place flows come from.

    Attributes:
      name: What it is called, which is the directory it is kept in and the name its flows are
        offered under.
      url: Where it is, as its ref says -- `git+<url>[@<ref>][#<dir>]`, an archive's
        `https://` URL, or a path -- or "" for one that is nowhere: the two directories your
        own flows live in, and a flowverse's directory nothing names any more.
      at: Where its content is read from: the clone of a repository, the archive downloaded,
        the directory or archive on this machine, or for your own two the directory itself.
      fetched: Whether there is anything at `at` yet. False for one named but never fetched,
        which `official` is until somebody asks for it; true for your own two, a directory
        that is not there holding no flows rather than a download somebody is waiting for.
      fixed: Whether it is always listed and cannot be removed.
      kind: Where it comes from: `git`, `archive` or `path`, as :func:`manifest.source` reads
        its URL, or "" for one with none.
      ref: The ref that names it -- its directory, or the archive holding it -- or
        None for one no file names: `official`, your own two, one nothing names any more.
    """

    name: str
    url: str
    at: Path
    fetched: bool
    fixed: bool
    kind: Literal["git", "archive", "path", ""] = ""
    ref: Path | None = None

    @property
    def source(self) -> Source | None:
        """Its URL, read; None for one with none."""
        if not self.url:
            return None
        try:
            return source(self.url, local=True)
        except ValueError:
            return None


def under() -> Path:
    """Where every flowverse is kept, which is one directory of Humanize's data directory."""
    return data() / KEPT


def holds(one: Flowverse) -> Path:
    """The directory one flowverse's flows are read from: what was installed out of it.

    Except for your own two, which are read where they stand. Never the flowverse's content
    itself: a flow it lists that nobody installed is not a flow to run.
    """
    from .index import kept

    return one.at if one.name in MINE else kept(one.name)


def where(name: str) -> Path:
    """The directory one flowverse is kept in, in this machine's data directory.

    Raises:
      ValueError: If the name is not one a flowverse may have.
    """
    kept = kept_at(name)
    return data() / kept


def _mine(name: str) -> Path:
    """The directory of one of the two places flows of your own live."""
    return here() / "flows" if name == LOCAL else data() / "flows"


def _pointed() -> tuple[list[Flowverse], list[Skipped]]:
    """Every flowverse a ref to a flowverse of your own names, and every one passed over, and why.

    Your refs first, then this project's, each searched all the way down. The name is the
    directory the ref is in; one of a name taken -- by one of the three always there, or by a
    ref read before it -- is passed over.
    """
    from .finding import held

    taken: dict[str, Path] = {}
    verses: list[Flowverse] = []
    passed: list[Skipped] = []
    for mine in (USER, LOCAL):
        top = _mine(mine)
        # Shallowest first, so that the one `add` writes wins its name over a deeper one.
        refs = sorted(
            held(top, mine=True).refs,
            key=lambda one: (len(one[0].relative_to(top).parts), one[0]),
        )
        for at, said in refs:
            name = stem(at)
            why = ""
            if not NAMED.match(name):
                why = f"{name!r} is not a flowverse name"
            elif name in _ALWAYS:
                why = f"{name} is always a flowverse of its own; name the directory otherwise"
            elif name in taken:
                why = f"{taken[name]} names a flowverse {name} already"
            if why:
                passed.append(Skipped(at, why))
                continue
            taken[name] = at
            verses.append(
                _of(name, said.url, at.parent if at.is_file() else at, ref=at)
            )
    return verses, passed


def refers(one: Flowverse) -> bool:
    """Whether what the refs of a flowverse name is named by somebody else than the user.

    True of a flowverse that was fetched, and of any that this project names. The refs of a
    directory or an archive on this machine that the user added are the user's own.
    """
    return one.kind != "path" or origin(one) == "workspace"


def stem(at: Path) -> str:
    """A directory's name, or an archive's without what says it is one."""
    name = at.name
    lower = name.lower()
    for one in sorted(ARCHIVES, key=len, reverse=True):
        if lower.endswith(one):
            return name[: -len(one)]
    return name


def _of(name: str, url: str, base: Path, *, ref: Path | None = None) -> Flowverse:
    """A flowverse by its name and the URL that says where it is.

    Args:
      name: Its name.
      url: Where it is.
      base: What a relative path is taken from: the directory holding the ref.
      ref: The ref naming it, or None for the one built in.
    """
    said = source(url, local=True)
    if said.kind == "path":
        at = said.at(base)
        return Flowverse(
            name, url, at, fetched=at.exists(), fixed=False, kind="path", ref=ref
        )
    at = data() / fetched_at(name, url, resolve=Path.resolve)
    if said.kind == "git":
        return Flowverse(
            name,
            url,
            at,
            fetched=(at / ".git").exists(),
            fixed=name == OFFICIAL,
            kind="git",
            ref=ref,
        )
    return Flowverse(
        name, url, at, fetched=at.is_file(), fixed=False, kind="archive", ref=ref
    )


def source_key(url: str) -> str:
    """Identify the complete source, including the Git ref and subdirectory.

    Never resolve a legacy relative install record against the current workspace.
    Current path entries are resolved at their own refs.
    """
    if "://" not in url:
        path = Path(os.path.expanduser(url))
        return str(path.resolve()) if path.is_absolute() else ""

    return url_key(url, resolve=Path.resolve)


def flowverses() -> list[Flowverse]:
    """Every place flows come from, in the order they are offered.

    Returns:
      `official` first, then flowverses named by a ref, then those whose directories
      remain without a ref. Each group is sorted by flowverse name. Installed flows
      remain on offer even if the ref is gone. The project's flows (`local`) and
      your home directory's flows (`user`) come last, in that order.
    """
    held = [_of(OFFICIAL, OFFICIAL_URL, data())]
    pointed, _ = _pointed()
    held.extend(sorted(pointed, key=lambda one: one.name))
    names = {one.name for one in held}
    for kept in sorted(_directories(under())):
        if kept.name in names or kept.name in _ALWAYS or not NAMED.match(kept.name):
            continue
        held.append(Flowverse(kept.name, "", kept, fetched=False, fixed=False))
    # Last, because that is the order they are read in and not the order they are looked in:
    # a menu of flows opens on the ones there are to run rather than on a directory that is
    # empty in most projects. Which one wins a name is :func:`nearest`.
    held.extend(
        Flowverse(name, "", _mine(name), fetched=True, fixed=True) for name in MINE
    )
    return held


def origin(one: Flowverse) -> Literal["builtin", "workspace", "user", ""]:
    """Who named a flowverse: Humanize, this project, or you.

    Returns:
      `builtin` for `official`; `workspace` for one a ref to a flowverse in this project's
      `.hmz/flows` names; `user` for every other -- one in your own flows, whether
      `hmz flowverse add` wrote it or you did, which nothing tells apart, and one nothing names
      any more; "" for your own two, which no ref names.
    """
    if one.name in MINE:
        return ""
    if one.name == OFFICIAL and one.ref is None:
        return "builtin"
    if one.ref is not None and one.ref.is_relative_to(_mine(LOCAL)):
        return "workspace"
    return "user"


def skipped() -> list[Skipped]:
    """Every ref to a flowverse of yours that names no flowverse, and why: a name taken."""
    return _pointed()[1]


def nearest() -> list[Flowverse]:
    """The places a bare name searches, in lookup order."""
    return lookup_order({one.name: one for one in flowverses()})


def named(name: str) -> Flowverse | None:
    """The flowverse called this, or None for a name none answers to."""
    return next((one for one in flowverses() if one.name == name), None)


def spelled(flow: str | os.PathLike[str]) -> str:
    """A flow as `-f` takes it: a string as it is, and a path handed over as one a path.

    `Path("./x")` is `x` as a string, which is a name; so a relative one is `./`'d.
    """
    if isinstance(flow, str):
        return flow
    at = os.fspath(flow)
    return at if pathed(at) else f"./{at}"


def shown(name: str) -> str:
    """Where one of the two places your own flows live is, as a person is told.

    Returns:
      This project's relative to wherever Humanize is being run, and yours where they are in
      use -- in the data directory, wherever `XDG_DATA_HOME` moves it -- from `~` where they
      are under the home directory.
    """
    home = Path(os.path.expanduser("~"))
    return ".hmz/flows" if name == LOCAL else tilded(data() / "flows", home)


def described(one: Flowverse) -> tuple[Path, Described]:
    """The root of a flowverse's content, and what its `hmz.toml` says.

    Raises:
      ManifestError: If it has not been fetched, holds no `hmz.toml` where one is looked for,
        or holds one that is not a flowverse's -- each said in a line.
    """
    said = one.source
    if said is None or not one.fetched:
        raise ManifestError(f"{one.name} has not been fetched")
    if one.kind == "git":
        root = one.at / said.path if said.path else one.at
        if not root.is_dir():
            raise ManifestError(f"{plain(one.url)} has no directory {said.path}")
    else:
        root = opened(one.at)
    if not (root / FILE).is_file():
        inside = f" in {said.path}" if one.kind == "git" and said.path else ""
        raise ManifestError(f"{plain(one.url)} has no {FILE}{inside}")
    manifest = read(root)
    if isinstance(manifest, Ref):
        raise ManifestError(
            f"the {FILE} of {plain(one.url)} is a ref to a {manifest.of} itself; a ref "
            "is followed once, never on to another"
        )
    if not isinstance(manifest, Described):
        raise ManifestError(
            f"the {FILE} of {plain(one.url)} is a {manifest.type}, not a flowverse"
        )
    return root, manifest


def problem(one: Flowverse) -> str:
    """What is wrong with a flowverse that lists nothing because of it, or "" for nothing.

    One not fetched yet has nothing wrong with it; one your own flows are in neither.
    """
    if one.name in MINE:
        return ""
    if not one.url:
        return "no ref names it any more; remove it"
    if not one.fetched:
        return "" if one.kind != "path" else f"there is nothing at {one.at}"
    try:
        described(one)
    except ManifestError as why:
        return str(why)
    return ""


def add(url: str, name: str = "") -> Flowverse:
    """Names a flowverse with a ref to a flowverse in your own flows, and fetches it.

    The ref is `<name>/hmz.toml` in the flows directory in your home; nothing is installed
    out of the flowverse.

    Args:
      url: Where it is: `git+<url>[@<ref>][#<dir>]`, an archive's `https://` URL, or a
        directory or an archive on this machine, as an absolute path.
      name: What to call it, defaulting to the name its URL ends in.

    Returns:
      The flowverse, fetched.

    Raises:
      ValueError: If the URL is none of those, the name is not one a flowverse may have, one
        is already called that, it is one of the three that are always listed, or what is
        there is no flowverse. Nothing is left behind.
      OSError: If it could not be fetched, or the ref not written. Nothing is left behind.
    """
    said = url.strip()
    if not said:
        raise ValueError("no flowverse to add")
    try:
        read_ = source(said, local=True)
    except ValueError as why:
        raise ValueError(str(why)) from None
    if read_.kind == "path" and not Path(said).expanduser().is_absolute():
        raise ValueError(f"{said!r} is a relative path; name it whole")
    called = name or _called(read_)
    if called in _ALWAYS:
        raise ValueError(f"{called} is always listed; pick another name")
    where(called)  # a name that is no directory's
    if named(called) is not None:
        raise ValueError(f"there is already a flowverse called {called!r}")
    home = _mine(USER)
    if (home / called).exists():
        raise ValueError(f"{home / called} is there already; pick another name")
    _written(home, called, said)
    try:
        one = fetch(called)
        if problem(one):
            raise ValueError(f"{plain(said)} is no flowverse: {problem(one)}")  # noqa: TRY301
    except BaseException:
        shutil.rmtree(home / called, ignore_errors=True)
        shutil.rmtree(under() / called, ignore_errors=True)
        raise
    return one


def _written(home: Path, name: str, url: str) -> None:
    """Writes a ref to a flowverse, beside its place and moved into it, never half there."""
    import tomlkit

    home.mkdir(parents=True, exist_ok=True)
    holding = Path(tempfile.mkdtemp(dir=home, prefix=f".{name}."))
    try:
        (holding / FILE).write_text(
            tomlkit.dumps(
                {
                    "format": FORMAT,
                    "type": "ref",
                    "ref": {"of": "flowverse", "url": url},
                }
            ),
            encoding="utf-8",
        )
        holding.rename(home / name)
    except BaseException:
        shutil.rmtree(holding, ignore_errors=True)
        raise


def _called(said: Source) -> str:
    """What a flowverse at this URL is called by default: the name its URL ends in."""
    if said.kind == "git":
        tail = said.path or said.url.rstrip("/")
        name = PurePosixPath(tail).name.removesuffix(".git")
    else:
        name = stem(Path(PurePosixPath(said.url.rstrip("/")).name))
    return name or "flowverse"


def fetch(name: str) -> Flowverse:
    """Fetches a flowverse again, or for the first time.

    A repository is cloned or brought up to what it says now, an archive downloaded again, and
    one on this machine read where it is. Either way what its refs' repositories tag is
    asked again the next time it is listed. What is installed out of it is left exactly as it
    is: a newer version is an update to offer, not one to take.

    Raises:
      ValueError: If there is no such flowverse, or it is one that is not fetched from
        anywhere -- your own flows are a directory you keep.
      OSError: If git is not there, or the fetch failed. What was said is attached.
    """
    one = named(name)
    if one is None:
        raise ValueError(f"no flowverse called {name!r}")
    said = one.source
    if said is None:
        why = (
            f"a directory of flows of your own, {shown(name)}"
            if name in MINE
            else "a flowverse nothing names any more; remove it"
        )
        raise ValueError(f"{name} is {why}; there is nothing to fetch")
    if one.kind == "git":
        theirs = origin(one) == "workspace"
        if one.fetched:
            # The ref supplies the current login even if the clone's origin is stale.
            refresh(one.at, said.ref, url=said.url, theirs=said.url if theirs else "")
        else:
            clone(said.url, one.at, said.ref, theirs=theirs)
    elif one.kind == "archive":
        download(said.url, one.at)
    with contextlib.suppress(OSError):
        (where(name) / TAGS).unlink()
    return named(name) or one


def remove(name: str) -> bool:
    """Takes a flowverse away: the ref naming it, what was fetched of it, what was installed.

    The flows installed out of it go with it because nothing else would ever reach them. Its
    directory is moved out of its place in one rename before anything in it is deleted, so
    that a delete that fails partway leaves a hidden directory nothing lists.

    Returns:
      Whether there was one to take away.

    Raises:
      ValueError: If it is one of the three that are always there.
      OSError: If it will not go.
    """
    one = named(name)
    if one is None:
        return False
    if one.fixed:
        raise ValueError(f"{name} is always here; it is not one to take away")
    if one.ref is not None:
        if one.ref.is_dir():
            (one.ref / FILE).unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                one.ref.rmdir()  # what else is in it is somebody's own
        else:
            one.ref.unlink(missing_ok=True)
    place = where(name)
    if place.is_dir():
        holding = Path(tempfile.mkdtemp(dir=place.parent, prefix=f".{name}."))
        try:
            place.rename(holding / name)
        finally:
            shutil.rmtree(holding, ignore_errors=True)
    return True


def flows(one: Flowverse) -> list[str]:
    """The flows one flowverse offers to run, by the name each is offered under.

    Returns:
      One name per entry point of every flow in the directory it holds them in, however deep,
      alphabetically: `<id>` for a flow with one entry point and `<id>:<key>` for one with
      several. Nothing at all for a flowverse nothing has been installed out of.
    """
    from .finding import offered

    return offered(holds(one), mine=one.name in MINE)


def refresh(
    at: Path, ref: str | None = None, *, url: str = "origin", theirs: str = ""
) -> None:
    """Takes what a fetched repository says now, whatever is in the clone of it.

    Fetched and reset rather than pulled: what Humanize keeps is a copy of somebody else's
    repository, not a branch of your own.

    Args:
      at: The clone.
      ref: The branch, tag or commit to fetch, or None for the default branch.
      url: The repository to fetch from, defaulting to the clone's origin.
      theirs: The URL somebody else than the user named it by, or "" where the user did
        (:func:`told`).

    Raises:
      OSError: If git is not there, or the fetch failed. What git said is attached.
    """
    _git("-C", str(at), "fetch", "--depth", "1", url, ref or "HEAD", theirs=theirs)
    _git("-C", str(at), "reset", "--hard", "FETCH_HEAD", theirs=theirs)


def edited(at: Path) -> bool:
    """Whether a clone has anything written into it that fetching it again would undo.

    Tracked files only, which is exactly what `reset --hard` takes back. False where git
    cannot be asked -- a directory that is not a clone has nothing a fetch could take away.
    """
    return bool(_asked("-C", str(at), "status", "--porcelain", "--untracked-files=no"))


def standing(at: Path) -> str:
    """Which commit a clone stands at, or "" for a directory that is not a clone."""
    return _asked("-C", str(at), "rev-parse", "HEAD")


def clone(url: str, at: Path, ref: str | None = None, *, theirs: bool = False) -> None:
    """Clones a repository shallow, and leaves nothing behind where it could not.

    Cloned beside and then moved into place, so that what is at `at` is either nothing or a
    whole repository and never the middle of one; two callers cloning one place at once each
    get a whole repository, whoever loses the move throwing their own copy away.

    Args:
      url: Where the repository is, as git takes it.
      at: The directory to clone into.
      ref: The branch or tag to clone, or None for the default branch.
      theirs: Whether somebody else than the user named it (:func:`told`).

    Raises:
      OSError: If git is not there, the clone failed, or what is in the way will not go.
    """
    at.parent.mkdir(parents=True, exist_ok=True)
    _swept(at)
    beside = Path(tempfile.mkdtemp(dir=at.parent, prefix=f".{at.name}."))
    beside.rmdir()  # git clones into a directory it makes; this was only to take the name
    # --branch accepts short branch and tag names. Fetch full refs and commits directly.
    direct = bool(ref and (ref.startswith("refs/") or _COMMIT.match(ref)))
    branch = ("--branch", ref) if ref and not direct else ()
    try:
        by = url if theirs else ""
        _git("clone", "--depth", "1", *branch, url, str(beside), theirs=by)
        if direct:
            refresh(beside, ref, theirs=by)
    except BaseException:
        shutil.rmtree(beside, ignore_errors=True)
        raise
    if _moved(beside, at):
        return
    # Nothing that answers for a commit is in the way, so what is there is half a clone a run
    # killed partway left behind, or a directory somebody made by hand.
    shutil.rmtree(at, ignore_errors=True)
    if _moved(beside, at):
        return
    shutil.rmtree(beside, ignore_errors=True)
    raise OSError(f"{at} is in the way of a clone of {plain(url)}, and will not go")


def _moved(beside: Path, at: Path) -> bool:
    """Moves a finished clone into place; whether a repository is there now, its or another's."""
    try:
        beside.rename(at)
    except OSError:
        if not standing(at):
            return False
        shutil.rmtree(beside, ignore_errors=True)
    return True


def _swept(at: Path) -> None:
    """Takes away what clones of one name left beside it when they were killed, once stale."""
    import time

    stale = time.time() - _PATIENCE
    for one in at.parent.glob(f".{at.name}.*"):
        try:
            if one.is_dir() and one.stat().st_mtime < stale:
                shutil.rmtree(one, ignore_errors=True)
        except OSError:
            continue


def download(url: str, at: Path) -> None:
    """Downloads an archive to a file, written beside it and moved into place.

    Over HTTPS only, through no proxy, and no more than a gigabyte.

    Raises:
      OSError: If it cannot be fetched, or is too large.
    """
    if not url.startswith("https://"):
        raise OSError(f"{plain(url)} is not an https:// URL")
    at.parent.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HttpsOnly())
    handle, beside = tempfile.mkstemp(dir=at.parent, prefix=f".{at.name}.")
    try:
        with (
            os.fdopen(handle, "wb") as writing,
            opener.open(url, timeout=_PATIENCE) as got,
        ):
            total = 0
            for chunk in iter(lambda: got.read(1 << 20), b""):
                total += len(chunk)
                if total > _MOST_BYTES:
                    raise OSError(
                        f"{plain(url)} is larger than {_MOST_BYTES >> 20} MiB"
                    )
                writing.write(chunk)
        Path(beside).replace(at)
    except (urllib.error.URLError, TimeoutError, ValueError) as why:
        raise OSError(f"{plain(url)} could not be downloaded: {why}") from why
    finally:
        Path(beside).unlink(missing_ok=True)


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to another `https://` URL, as a release's archive takes one."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not newurl.startswith("https://"):
            raise urllib.error.URLError(f"redirected to {plain(newurl)}, not https://")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def told(theirs: str = "") -> tuple[list[str], dict[str, str]]:
    """The `git` a repository is asked with, and the environment it is started in.

    For a repository the user named, everything there is. For one somebody else named,
    whatever answers any host that asks is left out, and a token of GitHub's is there only
    where GitHub has the repository. What is kept for one host -- a credential helper, an
    ssh key -- is there for either.

    Args:
      theirs: The URL somebody else than the user named the repository by, or "" for one the
        user named.
    """
    if not theirs:
        return ["git"], {**os.environ, **_QUIET}
    # A program to ask that the user's settings name answers any host as well.
    return ["git", "-c", "core.askPass="], narrowed(github=is_github(theirs))


def narrowed(*, github: bool) -> dict[str, str]:
    """The environment of a git started for what somebody else than the user named.

    Args:
      github: Whether GitHub has all it is started for.
    """
    left = {*_withheld(github=github), *_DISPLAY}
    return {
        name: value
        for name, value in os.environ.items()
        if name not in left and not name.startswith(_NUMBERED)
    } | _QUIET


def _withheld(*, github: bool) -> tuple[str, ...]:
    return (*_ANSWERS, *(() if github else _GITHUB), *_SETTINGS)


def unsigned(*, github: bool) -> str:
    """What to say after why git failed for what somebody else than the user named.

    The names of the variables with a sign-in that were not handed on, and what to do; "" where
    none is set.

    Args:
      github: Whether GitHub has all it was started for.
    """
    names = [name for name in _withheld(github=github) if os.environ.get(name)]
    if not names:
        return ""
    *most, last = names
    listed = f"{', '.join(most)} and {last}" if most else last
    return (
        f"; as somebody else than you named it, git was not given {listed}: a sign-in for "
        "it takes a credential helper set up for its host"
    )


def failed(said: str, theirs: str) -> OSError:
    """What is raised where git failed: what it said, and what it was not given.

    Args:
      said: Why, as git says it.
      theirs: The URL somebody else than the user named the repository by, or "".
    """
    return OSError(said + (unsigned(github=is_github(theirs)) if theirs else ""))


def _host(url: str) -> str:
    """The host git asks for a repository, in small letters, or "" for a path."""
    if (found := _NETLOC.match(url)) is not None:
        said = found[1]
    else:
        # `<user>@<host>:<path>`; one whose first `:` is after a `/` is a path.
        said, colon, _ = url.partition(":")
        if not colon or "://" in url or "/" in said:
            return ""
    _, at, host = said.partition("@")
    return (host if at else said).partition(":")[0].lower()


def is_github(url: str) -> bool:
    """Whether a repository is on GitHub's own hosts, which a token of GitHub's is for."""
    host = _host(url)
    return host == "github.com" or host.endswith(".ghe.com")


def _git(*said: str, theirs: str = "") -> None:
    """Runs one git command, and says what it said if it would not.

    Raises:
      OSError: If git is not there, or the command failed.
    """
    git, around = told(theirs)
    try:
        done = subprocess.run(
            [*git, *said],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=around,
            text=True,
            check=False,
            timeout=_PATIENCE,
        )
    except FileNotFoundError as gone:
        raise OSError(
            "git is not installed here, and this is a git repository"
        ) from gone
    except subprocess.TimeoutExpired as slow:
        raise OSError(f"git {said[0]} took longer than {_PATIENCE:.0f}s") from slow
    if done.returncode != 0:
        raise failed(done.stderr.strip() or f"git {said[0]} failed", theirs)


def _asked(*said: str) -> str:
    """Runs one git command to read it, answering "" where it could not be run or answer."""
    try:
        done = subprocess.run(
            ["git", *said],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **_QUIET},
            text=True,
            check=False,
            timeout=_PATIENCE,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def tags(url: str, *, theirs: bool = False) -> list[tuple[str, str]]:
    """Every tag a repository has, and the commit each is at, as `git ls-remote` says.

    Args:
      url: Where the repository is, as git takes it.
      theirs: Whether somebody else than the user named it (:func:`told`).

    Raises:
      OSError: If git is not there, or the repository could not be reached.
    """
    git, around = told(url if theirs else "")
    try:
        done = subprocess.run(
            [*git, "ls-remote", "--tags", url],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=around,
            text=True,
            check=False,
            timeout=_PATIENCE,
        )
    except FileNotFoundError as gone:
        raise OSError("git is not installed here") from gone
    except subprocess.TimeoutExpired as slow:
        raise OSError(f"git ls-remote took longer than {_PATIENCE:.0f}s") from slow
    if done.returncode != 0:
        raise failed(
            done.stderr.strip() or "git ls-remote failed", url if theirs else ""
        )
    found: dict[str, str] = {}
    peeled: dict[str, str] = {}
    for line in done.stdout.splitlines():
        sha, _, name = line.partition("\t")
        if not name.startswith("refs/tags/"):
            continue
        tag = name.removeprefix("refs/tags/")
        if tag.endswith("^{}"):
            peeled[tag.removesuffix("^{}")] = sha.strip()
        else:
            found[tag] = sha.strip()
    return sorted((tag, peeled.get(tag, sha)) for tag, sha in found.items())


def _directories(at: Path) -> Iterator[Path]:
    """Every directory directly inside one, and nothing at all where there is no such place."""
    try:
        yield from (path for path in at.iterdir() if path.is_dir())
    except OSError:
        return
