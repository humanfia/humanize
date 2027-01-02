"""Flow references as hmz-run(1) GRAMMAR writes them: `:entry`, a path, or an id with its address.

The daemon reads them with a parser of its own; both are held to one table of examples.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Literal

from hmz.flows.errors import FlowRefError

__all__ = ["GITHUB", "FlowId", "FlowRef", "parse"]

#: The one host whose first two segments are the repository.
GITHUB = "github.com"

_LOWER = frozenset("abcdefghijklmnopqrstuvwxyz")
_DIGIT = frozenset("0123456789")
_LOWER_ALNUM = _LOWER | _DIGIT
_ALPHA = _LOWER | frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
_ENTRY_FIRST = _ALPHA | _DIGIT | {"_"}
_ENTRY = _ENTRY_FIRST | {".", "-"}
_SEGMENT = _ALPHA | _DIGIT | frozenset("._-~")
#: What git-check-ref-format(1) refuses anywhere in a name.
_NOT_IN_VERSION = frozenset(" ~^:?*[\\\x7f") | {chr(one) for one in range(0x20)}
#: The most digits a port has.
_PORT_DIGITS = 5
#: The segments of a repository on `github.com`: its owner and its name.
_GITHUB_REPOSITORY = 2

#: How a path begins, where it is more than `.` or `..`.
_PATH_STARTS = ("./", "../", "/", "~/")

#: The forms, for a refusal to name.
_FORMS = (
    "write a path (`./DIR`, `../DIR`, `/DIR`, `~/DIR`), an id "
    "(`github.com/OWNER/REPO[/DIR][@VERSION]`, `HOST/REPO[//DIR][@VERSION]`), "
    "either with `:ENTRY` after it, or `:ENTRY` alone"
)


@dataclass(frozen=True, slots=True)
class FlowId:
    """The address of a flow: where its repository is, the directory in it, and its version.

    Attributes:
      host: The host, with `:port` where one was given.
      repository: The repository's path on that host: two segments on `github.com`.
      directory: The directory of the flow in the repository, None for its root.
      version: A commit, tag or branch, None for the default branch.
    """

    host: str
    repository: str
    directory: str | None = None
    version: str | None = None

    def __str__(self) -> str:
        """The id as it is written."""
        text = f"{self.host}/{self.repository}"
        if self.directory is not None:
            text += ("/" if self.host == GITHUB else "//") + self.directory
        if self.version is not None:
            text += f"@{self.version}"
        return text


@dataclass(frozen=True, slots=True)
class FlowRef:
    """A flow reference, read.

    Attributes:
      kind: `own` for `:entry`, `path` or `id`.
      entry: The entry named after the last `:`, None where none was.
      path: The path as written, for `path`.
      id: The address, for `id`.
    """

    kind: Literal["own", "path", "id"]
    entry: str | None = None
    path: str | None = None
    id: FlowId | None = None

    def __str__(self) -> str:
        """The reference as it is written: what `parse` reads as this one."""
        place = (
            self.path
            if self.kind == "path"
            else str(self.id)
            if self.kind == "id"
            else ""
        )
        return place if self.entry is None else f"{place}:{self.entry}"


def parse(text: str) -> FlowRef:
    """Reads `text` by the rule `flow-ref`; nothing is stripped or changed.

    Raises:
      FlowRefError: For any other text, naming it with its controls escaped.
    """
    if not isinstance(text, str):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise FlowRefError(f"{text!r} is no flow reference: {_FORMS}")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise FlowRefError(f"{text!r} is no flow reference: it is no text") from None
    if text.startswith(":"):
        _entry(text, text[1:])
        return FlowRef("own", text[1:])
    if text[:1] in {".", "/", "~"}:
        return _path(text)
    return _id(text)


def _refused(text: str, why: str) -> FlowRefError:
    return FlowRefError(f"{text!r} is no flow reference: {why}")


def _is_entry(entry: str) -> bool:
    return bool(entry) and entry[0] in _ENTRY_FIRST and set(entry) <= _ENTRY


def _no_entry(entry: str) -> str:
    return f"{entry!r} is no entry: a letter, digit or `_`, then those, `.` and `-`"


def _entry(text: str, entry: str) -> None:
    if not _is_entry(entry):
        raise _refused(text, _no_entry(entry))


def _path(text: str) -> FlowRef:
    if any(unicodedata.category(one) == "Cc" for one in text):
        raise _refused(text, "a path holds no control character")
    place, colon, entry = text.rpartition(":")
    if not colon or "/" in entry:
        place, entry = text, None
    if not (place in {".", ".."} or place.startswith(_PATH_STARTS)):
        raise _refused(
            text, f"a path is `.`, `..` or begins `./`, `../`, `/` or `~/`; {_FORMS}"
        )
    if entry is not None and not _is_entry(entry):
        raise _refused(
            text,
            f"{_no_entry(entry)}; a path that holds this `:` is written with `/` at its end: "
            f"{text + '/'!r}",
        )
    return FlowRef("path", entry, path=place)


def _id(text: str) -> FlowRef:
    host, slash, rest = text.partition("/")
    if not slash:
        raise _refused(text, _FORMS)
    github = host == GITHUB
    if not github:
        _host(text, host)
    if "@" in rest:
        where, _, after = rest.partition("@")
        version, colon, entry = after.partition(":")
        _version(text, version)
    else:
        where, colon, entry = rest.partition(":")
        version = None
    if colon:
        _entry(text, entry)
    if github:
        segments = where.split("/")
        for one in segments:
            _segment(text, one, github=True)
        if len(segments) < _GITHUB_REPOSITORY:
            raise _refused(text, f"on {GITHUB} an id names its owner and repository")
        if segments[1].endswith(".git"):
            raise _refused(text, f"a repository on {GITHUB} is named without `.git`")
        repository = "/".join(segments[:_GITHUB_REPOSITORY])
        directory = "/".join(segments[_GITHUB_REPOSITORY:]) or None
    else:
        repository, twice, directory = where.partition("//")
        for one in [*repository.split("/"), *(directory.split("/") if twice else [])]:
            _segment(text, one, github=False)
        if not twice:
            directory = None
    return FlowRef(
        "id", entry if colon else None, id=FlowId(host, repository, directory, version)
    )


def _host(text: str, host: str) -> None:
    name, colon, port = host.partition(":")
    labels = name.split(".")
    ok = (
        all(
            one
            and set(one) <= _LOWER_ALNUM | {"-"}
            and one[0] != "-"
            and one[-1] != "-"
            for one in labels
        )
        and name != GITHUB
        and (
            (colon and 1 <= len(port) <= _PORT_DIGITS and set(port) <= _DIGIT)
            or (not colon and len(labels) > 1 and labels[-1][0] in _LOWER)
        )
    )
    if not ok:
        raise _refused(
            text,
            f"{host!r} is no host: small letters, digits, `-` and `.`, with its port "
            "where its last label does not begin with a letter",
        )


def _segment(text: str, segment: str, *, github: bool) -> None:
    if (
        not segment
        or not set(segment) <= _SEGMENT
        or segment in {".", "..", ".git"}
        or segment.startswith("-")
        or (github and segment.startswith("~"))
    ):
        raise _refused(
            text,
            f"{segment!r} is no segment of an id: letters, digits, `.`, `_`, `-` and `~`, "
            "not `.`, `..` or `.git`, not beginning `-`"
            + (f", nor `~` on {GITHUB}" if github else ""),
        )


def _version(text: str, version: str) -> None:
    components = version.split("/")
    ok = (
        version
        and version != "@"
        and not version.startswith("-")
        and not version.endswith(".")
        and ".." not in version
        and "@{" not in version
        and all(
            one and not one.startswith(".") and not one.endswith(".lock")
            for one in components
        )
        and not any(
            one in _NOT_IN_VERSION or unicodedata.category(one) == "Cf"
            for one in version
        )
    )
    if not ok:
        raise _refused(
            text,
            f"{version!r} is no version: a whole commit id, or a tag or branch name "
            "git-check-ref-format(1) allows, that holds no invisible character",
        )
