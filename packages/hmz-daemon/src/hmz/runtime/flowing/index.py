"""What a flowverse lists, every version of each, and the flows installed out of one.

A flowverse's `hmz.toml` names the directory its flows are searched in, `flows`, and
everything under it holding an `hmz.toml` is an entry (:func:`manifest.scan`): a `flow` the
flowverse holds, or a `ref` of `of = "flow"` to one somewhere else -- and in the same way an
`env-driver` or a `ref` of `of = "env-driver"`, which are listed apart, as its drivers, and
installed by :mod:`hmz.runtime.envdriving`. Nothing in any is imported: listing a flowverse is
reading TOML. What a ref stands for is told by its `of`, without fetching what it points at;
once that is fetched, it has to be what the ref says, and not another ref.

A flow the flowverse holds has one version, `current`: what the flowverse holds now. A ref
to a flow is listed by the id its URL ends in -- the last part of the directory after its `#`,
else the repository's or the archive's own name -- and its versions are where it points: the
one ref after its `@` where it names one, else every tag of its repository -- but for one at
a `#<dir>` of a repository holding several, the tags of the others, `<other>-v<semver>`. A tag
that is `v<semver>`, or `<id>-v<semver>` for one flow of a repository holding several, is a
version in order: the newest that is not a prerelease is the one installed when nobody
says which, and the only kind ever offered as an update. Any other tag can be installed by
name and is neither. What a repository tags is asked once, the first time a flowverse is
listed after it was fetched, and kept beside it until the next fetch. A version that turns
out to hold no flow of that id is passed over, with why, from then on -- the git ref a ref's
`@` names as much as a tag.

Each flow is listed with its entry points, as its `hmz.toml` declares them: for one the
flowverse holds, always; for a ref to a flow, where its default version is on this machine
already -- nothing is fetched to list one.

What runs is a copy of the version somebody chose, kept beside the flowverse at
`flowverses/<flowverse>/installed/<id>/` and read from there by everything that looks a flow
up. Each carries a record of what it was installed from, written into it before it is moved
into place, so that what is there and what it says it is arrive in one move.

Nothing here runs a flow.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import tempfile
import threading
import uuid
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal, NamedTuple

import semver
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from hmz.daemon._internal.model.verses import INSTALLED, MINE, fetched_at, plain
from hmz.daemon._internal.model.verses import called as _called
from hmz.daemon._internal.places import data

from .manifest import (
    FILE,
    EnvDriver,
    Flow,
    ManifestError,
    Ref,
    Skipped,
    Source,
    followed,
    opened,
    read,
    scan,
    source,
)
from .verses import (
    TAGS,
    described,
    named,
    problem,
    refers,
    source_key,
    standing,
    stem,
    under,
    where,
)

if TYPE_CHECKING:
    from .verses import Flowverse

__all__ = [
    "CURRENT",
    "RECORD",
    "Entry",
    "Fetched",
    "Index",
    "Installed",
    "Listed",
    "Update",
    "Version",
    "fetched",
    "index",
    "install",
    "installed",
    "kept",
    "uninstall",
    "updates",
]

#: What an installed flow's directory carries to say what it was installed from. Hidden, so
#: that nothing that reads a flow's directory for what the flow brings takes it for any of it.
RECORD = ".installed.json"

#: The one version of a flow a flowverse holds, or of one a ref to a flow names an archive or a
#: path of: whatever is there now.
CURRENT = "current"

#: A flow's id, as a ref's URL names it.
_ID = re.compile(r"[a-z][a-z0-9_-]*\Z")

#: An env driver's id, as a ref to an env driver's URL names it.
_DRIVER_ID = re.compile(r"[a-z][a-z0-9-]*\Z")

#: How old a half-finished install has to be before the next one of that name sweeps it away.
_STALE = 600.0

#: How many times an install moves what is in its way aside before giving up on the place.
_TRIES = 3


class Version(NamedTuple):
    """One version of a flow a flowverse lists.

    Attributes:
      version: What it is called: a tag, the ref a ref to a flow names, or `current`.
      semver: Whether it is a version in order -- `v<semver>` or `<id>-v<semver>` -- which is
        what is installed by default and offered as an update.
      prerelease: Whether it is a semver version that says it is not ready.
      ref: The git ref it is, or "" for one that is no repository's.
      commit: The commit it is at where that is known, else "".
    """

    version: str
    semver: bool
    prerelease: bool
    ref: str
    commit: str = ""


class Entry(NamedTuple):
    """One entry point of a flow, as its `hmz.toml` declares it.

    Attributes:
      key: What it is called by after the flow's id, `<id>:<key>`.
      name: What it is shown as, "" where the `hmz.toml` says nothing.
      description: One line about it, "" where the `hmz.toml` says nothing.
    """

    key: str
    name: str
    description: str


class Listed(NamedTuple):
    """One flow, or one env driver, a flowverse lists.

    Attributes:
      id: What it is listed, installed and run as.
      kind: The `type` of its `hmz.toml`: `flow` -- or, for a driver, `env-driver` -- for one
        the flowverse holds, `ref` for one it points at.
      name: What it is shown as.
      description: One line about it.
      url: Where it is: the ref's URL, or the flowverse's for one it holds.
      path: The directory of the flowverse it is in, for one it holds; "" for a ref to a flow.
      at: Its `hmz.toml`'s directory, or the archive holding it, in the flowverse.
      versions: Every version, the ones in order newest first and the rest after, by name.
      entries: Its entry points, by key; none for a ref to a flow whose default version is not on
        this machine yet.
    """

    id: str
    kind: Literal["flow", "env-driver", "ref"]
    name: str
    description: str
    url: str
    path: str
    at: Path
    versions: tuple[Version, ...]
    entries: tuple[Entry, ...] = ()

    def version(self, said: str) -> Version | None:
        """The version called this, or None."""
        return next((one for one in self.versions if one.version == said), None)

    def default(self) -> Version | None:
        """The version installed when nobody says which.

        The newest in order that is not a prerelease, else the newest prerelease, else the
        one version there is. None where there are several and none in order.
        """
        ordered = [one for one in self.versions if one.semver]
        return (
            next((one for one in ordered if not one.prerelease), None)
            or next(iter(ordered), None)
            or (self.versions[0] if len(self.versions) == 1 else None)
        )


class Index(NamedTuple):
    """Everything one flowverse lists, and what it could not.

    Attributes:
      verse: The flowverse.
      flows: Every flow it lists, by id.
      skipped: Every entry -- and every version of one -- that could not be listed, with why:
        listed rather than raised, since one bad entry is no reason the rest cannot be
        installed.
      error: Why it lists nothing at all, or "": no `hmz.toml` at its root, one that is no
        flowverse's.
      drivers: Every env driver it lists, by id: a flow and a driver may share one.
    """

    verse: str
    flows: tuple[Listed, ...] = ()
    skipped: tuple[Skipped, ...] = ()
    error: str = ""
    drivers: tuple[Listed, ...] = ()

    def find(self, flow: str) -> Listed | None:
        """The flow of this id, or None."""
        return next((one for one in self.flows if one.id == flow), None)

    def driver(self, id_: str) -> Listed | None:
        """The env driver of this id, or None."""
        return next((one for one in self.drivers if one.id == id_), None)


class Installed(BaseModel):
    """One flow installed out of a flowverse, as the record in its directory says.

    Attributes:
      verse: The flowverse it was installed from.
      id: The flow.
      version: The version installed: a tag, a ref, or `current`.
      commit: The commit it was copied out of, or "" for what is no repository.
      url: Where it came from: the ref's URL, or the flowverse's.
      path: The directory it was copied out of, inside the repository or the flowverse.
      skills: The skills its roles name by a URL, each to the ones installing it fetched into
        its own `skills/` -- which a run of it reads from there, as it does the flow's own.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    verse: str
    id: str
    version: str
    commit: str = ""
    url: str = ""
    path: str = ""
    skills: dict[str, list[str]] = Field(default_factory=dict[str, list[str]])

    @property
    def recorded_source(self) -> str:
        """The source the record identifies, or "" if missing or unreadable."""
        try:
            return source_key(self.url)
        except ValueError:
            return ""

    def matches(self, listed: Listed) -> bool:
        """Whether this listing still points to the source of the installed copy."""
        recorded = self.recorded_source
        return bool(recorded) and recorded == source_key(listed.url)

    @property
    def called(self) -> str:
        """What it is offered under: `ralph_loop` in `official`, `@<verse>/<id>` else."""
        return _called(self.verse, self.id)

    @property
    def at(self) -> Path:
        """The directory it is installed in."""
        return kept(self.verse) / self.id


class Update(NamedTuple):
    """A flow with a newer version in order than the one installed.

    Attributes:
      installed: What is installed.
      version: The newest version after it -- a prerelease only for a flow that is on one.
    """

    installed: Installed
    version: str


def kept(verse: str) -> Path:
    """Where the flows installed out of one flowverse are, whether or not any are."""
    return under() / verse / INSTALLED


def _current(commit: str = "") -> Version:
    """The one version of a flow a flowverse holds, or of one an archive or a path is."""
    return Version(CURRENT, semver=False, prerelease=False, ref="", commit=commit)


def _ordered(tag: str, prefix: str) -> semver.Version | None:
    """The semver a tag is, `v<semver>` or `<prefix>-v<semver>`, or None for another tag."""
    for head in ("v", f"{prefix}-v" if prefix else ""):
        if head and tag.startswith(head) and semver.Version.is_valid(tag[len(head) :]):
            return semver.Version.parse(tag[len(head) :])
    return None


def _foreign(tag: str, prefix: str) -> bool:
    """Whether a tag is another flow's of a repository holding several, `<other>-v<semver>`."""
    if not prefix or _ordered(tag, prefix) is not None:
        return False
    at = tag.find("-v")
    while at > 0:
        if semver.Version.is_valid(tag[at + 2 :]):
            return True
        at = tag.find("-v", at + 1)
    return False


def _entries(flow: Flow) -> tuple[Entry, ...]:
    """A flow's entry points, by key."""
    return tuple(
        Entry(key, one.name, one.description)
        for key, one in sorted(flow.entries.items())
    )


def _prefix(said: Source) -> str:
    """What a repository holding several flows prefixes the tags of the one at `#<dir>` with."""
    return PurePosixPath(said.path).name if said.path else ""


def _id(said: Source) -> str:
    """The id a ref's URL names its flow by."""
    if said.kind == "git":
        tail = said.path or said.url.rstrip("/")
        return PurePosixPath(tail).name.removesuffix(".git")
    return stem(Path(PurePosixPath(said.url.rstrip("/")).name))


def index(one: Flowverse | str, *, resolve: bool = True) -> Index:
    """Reads every flow one flowverse lists, and every version of each.

    Read off what was fetched, as it stands; the one thing that may reach a network is asking
    a ref's repository for its tags, once per fetch of the flowverse.

    Args:
      one: The flowverse, or its name.
      resolve: Whether to ask git: for tags not yet asked for, and for the commit a clone
        stands at. Without, a ref to a flow whose tags are not known yet is listed with no
        versions, and a flow the flowverse holds with no commit.

    Returns:
      What it lists, and what it could not. Nothing at all for one that has not been fetched
      and a name none answers to; for your own two, only what in them is not taken.
    """
    verse = named(one) if isinstance(one, str) else one
    if verse is None:
        return Index(one if isinstance(one, str) else "")
    if verse.name in MINE:
        from .finding import held
        from .verses import skipped

        passed = list(held(verse.at, mine=True).skipped)
        passed += [each for each in skipped() if each.at.is_relative_to(verse.at)]
        return Index(verse.name, skipped=tuple(passed))
    if not verse.fetched or not verse.url:
        return Index(verse.name, error=problem(verse))
    try:
        root, said = described(verse)
    except ManifestError as why:
        return Index(verse.name, error=str(why))
    found, skipped_ = scan(
        said.under(root), ("flow", "env-driver"), ("flow", "env-driver")
    )
    cache = _Tags(verse)
    flows: list[Listed] = []
    drivers: list[Listed] = []
    seen: dict[tuple[bool, str], Path] = {}
    commit = standing(verse.at) if resolve and verse.kind == "git" else ""
    for entry in found:
        manifest = entry.manifest
        if isinstance(manifest, Flow | EnvDriver):
            path = entry.at.relative_to(root).as_posix()
            listed = Listed(
                manifest.id,
                manifest.type,
                manifest.name,
                manifest.description,
                str(verse.at.resolve())
                if isinstance(manifest, Flow) and verse.kind == "path"
                else verse.url,
                path,
                entry.at,
                (_current(commit),),
                _entries(manifest) if isinstance(manifest, Flow) else (),
            )
        elif isinstance(manifest, Ref):
            listed = _referred(entry.at, manifest, cache, skipped_, resolve=resolve)
            if listed is None:
                continue
        else:  # pragma: no cover -- scan takes no flowverse
            continue
        driver = isinstance(manifest, EnvDriver) or (
            isinstance(manifest, Ref) and manifest.of == "env-driver"
        )
        what = "an env driver" if driver else "a flow"
        if (driver, listed.id) in seen:
            skipped_.append(
                Skipped(
                    entry.at,
                    f"{seen[driver, listed.id]} is {what} called {listed.id} already",
                )
            )
            continue
        seen[driver, listed.id] = entry.at
        (drivers if driver else flows).append(listed)
    cache.save()
    return Index(
        verse.name,
        tuple(sorted(flows, key=lambda one: one.id)),
        tuple(skipped_),
        drivers=tuple(sorted(drivers, key=lambda one: one.id)),
    )


def _referred(
    at: Path,
    ref: Ref,
    cache: _Tags,
    skipped: list[Skipped],
    *,
    resolve: bool,
) -> Listed | None:
    """A ref to a flow or a ref to an env driver, listed with its versions.

    None where it cannot be, with why in `skipped`.
    """
    said = ref.source
    flow = _id(said)
    if ref.of == "env-driver":
        if not _DRIVER_ID.match(flow):
            skipped.append(
                Skipped(at, f"{plain(ref.url)} names no env driver id, [a-z][a-z0-9-]*")
            )
            return None
    elif not _ID.match(flow):
        skipped.append(
            Skipped(at, f"{plain(ref.url)} names no flow id, [a-z][a-z0-9_-]*")
        )
        return None
    if said.kind != "git":
        versions = (_current(),)
    elif said.ref:
        commit = cache.resolved(said.url, said.ref)
        if commit and (bad := cache.bad(said.url, commit, said.path)) is not None:
            # Listed still, with no version: the one there is was found to hold no flow.
            skipped.append(Skipped(at, f"{said.ref}: {bad}"))
            versions = ()
        else:
            held = _ordered(said.ref, _prefix(said))
            versions = (
                Version(
                    said.ref, held is not None, bool(held and held.prerelease), said.ref
                ),
            )
    else:
        try:
            tagged = cache.tags(said.url, resolve=resolve)
        except OSError as why:
            skipped.append(Skipped(at, f"the tags of {plain(said.url)}: {why}"))
            return None
        prefix = _prefix(said)
        ordered: list[tuple[semver.Version, Version]] = []
        others: list[Version] = []
        for tag, sha in tagged:
            if _foreign(tag, prefix):
                continue
            if (bad := cache.bad(said.url, sha, said.path)) is not None:
                skipped.append(Skipped(at, f"{tag}: {bad}"))
                continue
            held = _ordered(tag, prefix)
            if held is None:
                others.append(
                    Version(tag, semver=False, prerelease=False, ref=tag, commit=sha)
                )
            else:
                ordered.append(
                    (
                        held,
                        Version(
                            tag,
                            semver=True,
                            prerelease=bool(held.prerelease),
                            ref=tag,
                            commit=sha,
                        ),
                    )
                )
        ordered.sort(key=lambda pair: pair[0], reverse=True)
        others.sort(key=lambda one: one.version)
        versions = (*(one for _, one in ordered), *others)
        if not versions and resolve:
            skipped.append(Skipped(at, f"{plain(said.url)} has no tags to install"))
            return None
    # Relative paths from different workspaces can have identical spellings. Record the
    # actual source so the next install can compare it without the original ref.
    url = ref.url
    if said.kind == "path" and ref.of == "flow":
        url = str(said.at(at.parent if at.is_file() else at).resolve())
    listed = Listed(flow, "ref", flow, "", url, "", at, tuple(versions))
    return listed._replace(entries=_ahead(listed, said, cache))


def _ahead(listed: Listed, said: Source, cache: _Tags) -> tuple[Entry, ...]:
    """A ref's entry points, read off its default version where that is here already.

    A repository's where a checkout of the commit is kept, a path's where it is: nothing is
    fetched, and an archive on the web is not looked for. None where none of that is so, or
    what is there holds no flow of its id.
    """
    chosen = listed.default()
    if chosen is None:
        return ()
    if said.kind == "git":
        from .loading import cached

        commit = chosen.commit or cache.resolved(said.url, chosen.ref) or chosen.ref
        checkout = cached(said.url, commit)
        if checkout is None:
            return ()
        checkout = checkout.resolve()
        at = (checkout / said.path).resolve() if said.path else checkout
        if not at.is_relative_to(checkout):
            return ()
    elif said.kind == "path":
        # A directory only: an archive is hashed and unpacked to be read, which a listing
        # leaves to an install.
        at = said.at(listed.at.parent if listed.at.is_file() else listed.at)
        if not at.is_dir():
            return ()
    else:
        return ()
    try:
        held = read(at)
    except ManifestError:
        return ()
    return _entries(held) if isinstance(held, Flow) and held.id == listed.id else ()


class _Asked(BaseModel):
    """What one repository was found to be: its tags, and its commits that hold no flow.

    And the commit each ref a ref's `@` names was at when it was installed. A commit is
    kept with the directory it holds no flow at, `<commit>#<dir>` (`<commit>#`
    for the root): a commit may hold one flow of a repository and not another.
    """

    tags: list[tuple[str, str]] | None = None
    error: str = ""
    bad: dict[str, str] = Field(default_factory=dict[str, str])
    refs: dict[str, str] = Field(default_factory=dict[str, str])


def _at(commit: str, path: str) -> str:
    """What a commit found to hold no flow at a directory of it is kept as."""
    return f"{commit}#{path}"


_ASKED: TypeAdapter[dict[str, _Asked]] = TypeAdapter(dict[str, _Asked])


#: Held while what is kept is read, merged and written again, so that two listings or
#: installs at once in one process never write over what the other found.
_SAVING = threading.Lock()


class _Tags:
    """What the repositories a flowverse's refs to flows name tag, kept until it is fetched again.

    And the commits found to hold no flow where a ref to a flow says, which stay passed over. What
    one of these found is merged into what is kept when it is saved, never written over it:
    a listing that started before an install found a commit holding no flow does not lose
    that when it saves the tags it asked for.
    """

    def __init__(self, verse: Flowverse) -> None:
        self._at = where(verse.name) / TAGS
        self._theirs = refers(verse)
        self._held = self._read()
        self._asked: set[str] = set()
        self._marked: dict[str, dict[str, str]] = {}
        self._refs: dict[str, dict[str, str]] = {}

    def _read(self) -> dict[str, _Asked]:
        try:
            return _ASKED.validate_json(self._at.read_bytes())
        except (OSError, ValueError):
            return {}

    def tags(self, url: str, *, resolve: bool) -> list[tuple[str, str]]:
        held = self._held.get(url)
        if held is not None and held.error:
            # Asked once a fetch, unreachable or not: asked again, it is asked again next
            # listing and every one after, each as long as git is given.
            raise OSError(held.error)
        if held is not None and held.tags is not None:
            return list(held.tags)
        if not resolve:
            return []
        from . import verses

        asked = self._held.setdefault(url, _Asked())
        self._asked.add(url)
        try:
            found = verses.tags(url, theirs=self._theirs)
        except OSError as why:
            asked.error = str(why) or type(why).__name__
            raise
        asked.tags = found
        return found

    def bad(self, url: str, commit: str, path: str) -> str | None:
        held = self._held.get(url)
        return held.bad.get(_at(commit, path)) if held is not None else None

    def mark(self, url: str, commit: str, path: str, why: str) -> None:
        self._held.setdefault(url, _Asked()).bad[_at(commit, path)] = why
        self._marked.setdefault(url, {})[_at(commit, path)] = why

    def resolved(self, url: str, ref: str) -> str:
        """The commit a ref of a repository was at when installed, "" for not known."""
        held = self._held.get(url)
        return held.refs.get(ref, "") if held is not None else ""

    def resolve(self, url: str, ref: str, commit: str) -> None:
        self._held.setdefault(url, _Asked()).refs[ref] = commit
        self._refs.setdefault(url, {})[ref] = commit

    def save(self) -> None:
        if not (self._asked or self._marked or self._refs):
            return
        with _SAVING, contextlib.suppress(OSError):
            kept = self._read()
            for url in self._asked:
                mine = self._held[url]
                one = kept.setdefault(url, _Asked())
                one.tags, one.error = mine.tags, mine.error
            for url, bad in self._marked.items():
                kept.setdefault(url, _Asked()).bad.update(bad)
            for url, refs in self._refs.items():
                kept.setdefault(url, _Asked()).refs.update(refs)
            self._at.parent.mkdir(parents=True, exist_ok=True)
            beside = self._at.with_name(f".{TAGS}.{uuid.uuid4().hex}")
            beside.write_bytes(_ASKED.dump_json(kept, indent=2))
            beside.replace(self._at)
            self._held = kept
        self._asked.clear()
        self._marked.clear()
        self._refs.clear()


def installed(verse: str = "") -> list[Installed]:
    """Every flow installed out of a flowverse, or out of one of them.

    Read off the records the installed flows carry, so that a directory with none -- one
    somebody made by hand, one a killed install left half-moved -- is not taken for one.

    Returns:
      One apiece, by flowverse and then by id.
    """
    roots = (
        [kept(verse)] if verse else [kept(one.name) for one in _directories(under())]
    )
    found: list[Installed] = []
    for root in roots:
        for at in _directories(root):
            one = _record(at)
            if one is not None and (one.verse, one.id) == (root.parent.name, at.name):
                found.append(one)
    return found


def _record(at: Path) -> Installed | None:
    """What one installed flow's directory says it is, or None where it says nothing that reads."""
    try:
        return Installed.model_validate(
            json.loads((at / RECORD).read_text(encoding="utf-8"))
        )
    except (OSError, ValueError):
        return None


def updates() -> list[Update]:
    """Installed flows with newer versions from the same source.

    Returns:
      One per flow with something newer, naming the newest. A prerelease is offered only to a
      flow that is on one already. A flow installed at a version not in order -- `current`,
      another tag -- is never offered one.
    """
    indexes: dict[str, Index] = {}
    found: list[Update] = []
    for one in installed():
        listed = indexes.get(one.verse)
        if listed is None:
            listed = indexes[one.verse] = index(one.verse)
        flow = listed.find(one.id)
        if flow is None or flow.kind != "ref" or not one.matches(flow):
            continue
        prefix = _prefix(source(flow.url, local=True))
        now = _ordered(one.version, prefix)
        if now is None:
            continue
        newer = [
            each
            for each in flow.versions
            if each.semver
            and (held := _ordered(each.version, prefix)) is not None
            and held > now
            and (not held.prerelease or now.prerelease)
        ]
        if newer:
            found.append(Update(one, newer[0].version))
    return found


def install(verse: str, flow: str, version: str = "") -> list[Installed]:
    """Installs one version of a flow a flowverse lists, in place of one installed.

    Copied into a directory beside the one it is to be kept in, its record written into that,
    and then moved into place in one rename -- moving whatever was there aside first.

    Args:
      verse: The flowverse.
      flow: The flow's id.
      version: The version, or "" for the default: the newest in order that is not a
        prerelease.

    Returns:
      What is installed now, as a list of the one flow.

    Raises:
      ValueError: For no such flowverse, flow or version, one not fetched or listing nothing,
        a change of source, or a version that holds no flow of that id.
      OSError: If what it is copied from, or a skill its roles name by a URL, cannot be
        fetched, or it cannot be copied into place.
    """
    one, entry, chosen = _chosen(verse, flow, version, driver=False)
    have = _record(kept(verse) / flow)
    # Update buttons also send a version. Only a fresh install can choose a new source.
    if have is not None and not have.matches(entry):
        if not have.recorded_source:
            raise ValueError(
                f"{have.called} has no usable source in its install record. "
                "Verify its source, then uninstall and reinstall it."
            )
        raise ValueError(
            f"{have.called} was installed from {plain(have.url)}. "
            f"The flowverse now lists a different source, {plain(entry.url)}. "
            "Verify the new source, then uninstall and reinstall the flow to switch."
        )
    if (
        have is not None
        and chosen.commit
        and (have.version, have.commit) == (chosen.version, chosen.commit)
    ):
        return [have]
    source, commit, path = _fetched(one, entry, chosen, driver=False)
    return [_put(verse, flow, chosen.version, commit, entry.url, path, source)]


class Fetched(NamedTuple):
    """One version of something a flowverse lists, fetched.

    Attributes:
      at: The directory holding its `hmz.toml`: in the flowverse, a clone or an archive
        unpacked, none of it to be written into.
      listed: What the flowverse lists it as.
      version: The version: a tag, a ref, or `current`.
      commit: The commit it is at, or "" for what is no repository.
      path: The directory it is in, inside the repository or the flowverse.
    """

    at: Path
    listed: Listed
    version: str
    commit: str
    path: str


def fetched(
    verse: str, id_: str, version: str = "", *, driver: bool = False
) -> Fetched:
    """Fetches one version of a flow, or of an env driver, a flowverse lists.

    Args:
      verse: The flowverse.
      id_: The flow's or the driver's id.
      version: The version, or "" for the default, as :func:`install` takes it.
      driver: Whether it is an env driver rather than a flow.

    Raises:
      ValueError: For no such flowverse, entry or version, one not fetched or listing
        nothing, and a version that holds no entry of that type and id.
      OSError: If it cannot be fetched.
    """
    one, entry, chosen = _chosen(verse, id_, version, driver=driver)
    at, commit, path = _fetched(one, entry, chosen, driver=driver)
    return Fetched(at, entry, chosen.version, commit, path)


def _chosen(
    verse: str, id_: str, version: str, *, driver: bool
) -> tuple[Flowverse, Listed, Version]:
    """The flowverse, what it lists by an id and the version of it asked for.

    Raises:
      ValueError: For no such flowverse, entry or version, and one not fetched or listing
        nothing.
    """
    what = "env driver" if driver else "flow"
    one = named(verse)
    if one is None:
        raise ValueError(f"no flowverse called {verse!r}")
    if one.name in MINE:
        raise ValueError(f"{verse} is a directory of your own flows, not a flowverse")
    if not one.fetched:
        raise ValueError(f"{verse} has not been fetched yet; fetch it first")
    listed = index(one)
    if listed.error:
        raise ValueError(f"{verse}: {listed.error}")
    entry = listed.driver(id_) if driver else listed.find(id_)
    if entry is None:
        why = _passed_over(listed, id_, driver=driver)
        raise ValueError(f"{verse} lists no {what} called {id_}{why and f': {why}'}")
    chosen = entry.version(version) if version else entry.default()
    if chosen is None:
        names = ", ".join(one.version for one in entry.versions) or "none"
        raise ValueError(
            f"{verse} lists no version {version} of {id_}; there are: {names}"
            if version
            else f"{id_} has no version in order to install by default; name one: {names}"
        )
    return one, entry, chosen


def _passed_over(listed: Index, id_: str, *, driver: bool) -> str:
    """Why the ref to what is called this was passed over, "" for where there is none."""
    for one in listed.skipped:
        try:
            held = read(one.at)
        except ManifestError:
            continue
        if (
            isinstance(held, Ref)
            and (held.of == "env-driver") is driver
            and _id(held.source) == id_
        ):
            return one.why
    return ""


def _fetched(
    one: Flowverse, entry: Listed, chosen: Version, *, driver: bool
) -> tuple[Path, str, str]:
    """The directory a version of a flow is, the commit it is at, and the path it is at.

    Raises:
      ValueError: If it holds no flow of the id it is listed under.
      OSError: If it cannot be fetched.
    """
    from hmz.flows import FlowNotFound

    from .loading import pinned

    if entry.kind != "ref":
        try:
            at = opened(entry.at)
        except ManifestError as why:
            raise ValueError(str(why)) from None
        _held(at, entry.id, f"{entry.path} of {one.name}", driver=driver)
        return at, chosen.commit, entry.path
    said = source(entry.url, local=True)
    shown = plain(entry.url)
    if said.kind == "git":
        try:
            # By the commit listed where it is known: a name may be a branch as well.
            checkout = pinned(
                said.url, chosen.commit or chosen.ref, theirs=refers(one)
            ).resolve()
        except FlowNotFound as why:
            raise OSError(str(why)) from why
        at = (checkout / said.path).resolve() if said.path else checkout
        if not at.is_relative_to(checkout):
            raise ValueError(f"{said.path} climbs out of {shown}")
        cache = _Tags(one)
        if said.ref and not chosen.commit:
            # Kept, so that the next listing knows the commit the ref was at -- to pass it
            # over where it holds no flow, and to read its entry points off this checkout.
            cache.resolve(said.url, said.ref, checkout.name)
        try:
            _held(at, entry.id, f"{shown} at {chosen.version}", driver=driver)
        except ValueError as why:
            cache.mark(
                said.url,
                checkout.name,
                said.path,
                str(why).partition(": ")[2] or str(why),
            )
            cache.save()
            raise
        cache.save()
        return at, checkout.name, said.path
    if said.kind == "archive":
        place = data() / fetched_at(one.name, said.url, resolve=Path.resolve)
        from . import verses

        verses.download(said.url, place)
        archive = place
    else:
        archive = said.at(entry.at.parent if entry.at.is_file() else entry.at)
    try:
        at = opened(archive)
    except ManifestError as why:
        raise ValueError(f"{shown}: {why}") from None
    _held(at, entry.id, shown, driver=driver)
    return at, "", ""


def _held(at: Path, flow: str, what: str, *, driver: bool = False) -> None:
    """Refuses a directory that holds no flow -- or no env driver -- of this id.

    Raises:
      ValueError: Saying what it holds instead: another type, or a ref, which is not
        followed on from here.
    """
    kind = "env driver" if driver else "flow"
    try:
        said = followed("env-driver" if driver else "flow", read(at), f"its {FILE}")
    except ManifestError as why:
        raise ValueError(f"{what} holds no {kind}: {why}") from None
    if not isinstance(said, Flow | EnvDriver):  # pragma: no cover -- followed says so
        raise ValueError(f"{what} holds no {kind}: its {FILE} is a {said.type}")  # noqa: TRY004
    if said.id != flow:
        # One is found by its id, so one installed under another name is never found.
        raise ValueError(
            f"{what} holds no {kind} {flow}: its {FILE} calls it {said.id}"
        )


def _put(
    verse: str, flow: str, version: str, commit: str, url: str, path: str, source: Path
) -> Installed:
    """Copies one version of a flow into place.

    Raises:
      OSError: If a skill its roles name by a URL cannot be fetched, or the flow cannot be
        copied.
    """
    from .skills import packed

    root = kept(verse)
    root.mkdir(parents=True, exist_ok=True)
    _swept(root, flow)
    holding = Path(tempfile.mkdtemp(dir=root, prefix=f".{flow}."))
    try:
        held = holding / flow
        # The whole directory: its `hmz.toml`, what a flow imports beside its entry points
        # and the skills it brings are the flow as much as its entry points are.
        shutil.copytree(
            source,
            held,
            symlinks=True,
            ignore=shutil.ignore_patterns(".git", "__pycache__", RECORD),
        )
        try:
            # Fetched now, into the copy, so that a run of the installed flow reads every skill
            # it works by out of the flow and reaches no network for one.
            skills = packed(held)
        except OSError as why:
            raise OSError(
                f"@{verse}/{flow} {version} names a skill that cannot be fetched: {why}"
            ) from why
        record = Installed(
            verse=verse,
            id=flow,
            version=version,
            commit=commit,
            # Keep the resolved source even if a local repository link later moves.
            url=source_key(url),
            path=path,
            skills=skills,
        )
        (held / RECORD).write_text(record.model_dump_json(indent=2), encoding="utf-8")
        _moved(held, root / flow, holding)
    finally:
        shutil.rmtree(holding, ignore_errors=True)
    return record


def _moved(held: Path, at: Path, holding: Path) -> None:
    """Moves a flow into place, moving aside whatever version is already there.

    Raises:
      OSError: If something stays in the way however often it is moved.
    """
    for tries in range(_TRIES):
        try:
            held.rename(at)
        except OSError:
            if not at.exists():
                raise
        else:
            return
        if tries == _TRIES - 1:
            break
        with contextlib.suppress(FileNotFoundError):
            at.rename(holding / f".was{tries}")
    raise OSError(f"{at} is in the way of the install, and will not move")


def _swept(root: Path, name: str) -> None:
    """Takes away what installs of one name left beside it when they were killed, once stale."""
    import time

    stale = time.time() - _STALE
    for one in root.glob(f".{name}.*"):
        with contextlib.suppress(OSError):
            if one.is_dir() and one.stat().st_mtime < stale:
                shutil.rmtree(one, ignore_errors=True)


def uninstall(verse: str, flow: str) -> bool:
    """Takes away one flow installed out of a flowverse.

    Returns:
      Whether there was one to take away.

    Raises:
      OSError: If it will not go.
    """
    at = kept(verse) / flow
    one = _record(at)
    if one is None or one.id != flow:
        return False
    holding = Path(tempfile.mkdtemp(dir=at.parent, prefix=f".{at.name}."))
    try:
        # Out of its place in one move, so that what is listed never holds half a flow.
        at.rename(holding / at.name)
    except FileNotFoundError:
        return False
    finally:
        shutil.rmtree(holding, ignore_errors=True)
    return True


def _directories(at: Path) -> list[Path]:
    """Every directory directly inside one that is not hidden, alphabetically."""
    try:
        return sorted(
            one for one in at.iterdir() if one.is_dir() and not one.name.startswith(".")
        )
    except OSError:
        return []
