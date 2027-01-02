"""A flow as the interface names one: a path or an id, and what is said of it before it loads.

Whether a text is a path or an id at all, as the rule flow-ref of hmz-run(1) begins one -- what
is wrong inside one the daemon says as it is asked -- and the flows a `$` line names; what is
said beside the key that loads a flow or starts it, and what an answer says was
fetched.
"""

from __future__ import annotations

from collections.abc import Container, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from rich.markup import escape

from hmz.tui.words import t

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["Named", "Place", "fetched", "kind", "place", "runs_there"]

#: How a path begins, where it is more than `.` or `..`.
_PATH_STARTS = ("./", "../", "/", "~/")
#: The host whose ids name an owner and a repository with no `//`.
_GITHUB = "github.com"
#: The segments of a repository on `github.com`: its owner and its name.
_GITHUB_REPOSITORY = 2
#: What the labels of a host are written in.
_LABEL = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
#: The most digits a port has.
_PORT_DIGITS = 5


def kind(flow: str) -> str | None:
    """Whether a text is a path or an id, by how it begins.

    Args:
      flow: The text, as it was typed.

    Returns:
      `path`, `id`, or None for text that is neither -- `:ENTRY` alone among it, there being
      no loaded package here for an entry to be of.
    """
    if flow.startswith((".", "/", "~")):
        spot, colon, entry = flow.rpartition(":")
        if not colon or "/" in entry:
            spot = flow
        return "path" if spot in {".", ".."} or spot.startswith(_PATH_STARTS) else None
    host, slash, rest = flow.partition("/")
    if not slash or not rest or rest.startswith(("@", ":")):
        return None
    return "id" if host == _GITHUB or _is_host(host) else None


def _is_host(host: str) -> bool:
    """Whether `host` is written as the host of an id: labels, and a port where it needs one."""
    name, colon, port = host.partition(":")
    labels = name.split(".")
    if not all(
        one and set(one) <= _LABEL and one[0] != "-" and one[-1] != "-"
        for one in labels
    ):
        return False
    if colon:
        return 1 <= len(port) <= _PORT_DIGITS and port.isdigit()
    return len(labels) > 1 and labels[-1][0].isalpha()


@dataclass(frozen=True)
class Place:
    """Where a flow is, as its reference writes it.

    Attributes:
      path: The path, for a flow named by one; "" for an id.
      host: The host of its repository, for an id.
      repository: Its repository on that host, for an id.
      directory: The directory of the flow in it, "" for its root.
      version: The version the id writes, "" for the default branch.
    """

    path: str = ""
    host: str = ""
    repository: str = ""
    directory: str = ""
    version: str = ""


def place(flow: str) -> Place | None:
    """Where a flow is, read off its reference; its entry is left out.

    Args:
      flow: The flow, by its path or its id.

    Returns:
      The place, or None for text that is neither.
    """
    read = kind(flow)
    if read is None:
        return None
    if read == "path":
        spot, colon, entry = flow.rpartition(":")
        return Place(path=spot if colon and "/" not in entry else flow)
    host, _, rest = flow.partition("/")
    where, at, after = rest.partition("@")
    version = ""
    if at:
        version = after.partition(":")[0]
    else:
        where = where.partition(":")[0]
    if host == _GITHUB:
        segments = where.split("/")
        repository = "/".join(segments[:_GITHUB_REPOSITORY])
        directory = "/".join(segments[_GITHUB_REPOSITORY:])
    else:
        repository, _, directory = where.partition("//")
    return Place(host=host, repository=repository, directory=directory, version=version)


def runs_there(flow: str, machine: str) -> str:
    """What is said beside the key that loads a flow or starts it.

    Args:
      flow: The flow, by its path or its id.
      machine: The machine its code runs on, as it is called here.

    Returns:
      The path, or the host, repository, directory and version; the machine; and that its
      code runs there as you, outside the sandbox -- as markup.
    """
    at = place(flow)
    if at is None or at.path:
        where = t("the path {path}", path=escape(at.path if at else flow))
    else:
        where = t(
            "{host}, repository {repository}, directory {directory}, version {version}",
            host=escape(at.host),
            repository=escape(at.repository),
            directory=escape(at.directory) if at.directory else t("its root"),
            version=escape(at.version) if at.version else t("its default branch"),
        )
    return t(
        "Loading or starting it runs the code of {where} on {machine}, as you, outside "
        "the sandbox.",
        where=where,
        machine=escape(machine),
    )


def fetched(said: Mapping[str, Any] | Any) -> list[str]:
    """What an answer says was fetched, a line each.

    Args:
      said: An answer that may carry `fetched`, or a declaration read off one.

    Returns:
      A line for each repository, as markup; none for a flow named by a path.
    """
    rows = (
        said.get("fetched")
        if isinstance(said, Mapping)
        else getattr(said, "fetched", ())
    )
    lines: list[str] = []
    for one in rows or ():
        line = t(
            "{repository} at {version} is commit {commit} on {machine}",
            repository=escape(str(one.get("repository") or "")),
            version=escape(str(one.get("version") or t("its default branch"))),
            commit=escape(str(one.get("commit") or "")),
            machine=escape(str(one.get("machine") or "")),
        )
        if one.get("before"):
            line += t(
                ", where it was {before} the time before",
                before=escape(str(one["before"])),
            )
        if one.get("first"):
            line += t(
                "; its author's code runs there as you, outside the sandbox, as it is "
                "the first of that repository there"
            )
        lines.append(line)
    return lines


class Named(Container[str], Iterable[str]):
    """The flows a `$` line can name: any path or id, those of the catalogue offered.

    A text is among them where it is a path or an id (:func:`kind`); what is walked is what
    the catalogue lists, read only as it is walked, for what is offered as a `$` is typed.
    """

    def __init__(self, listed: Callable[[], tuple[str, ...]]) -> None:
        """Holds how the catalogue's flows are read.

        Args:
          listed: What reads the ids the catalogue lists.
        """
        self._listed = listed

    def __contains__(self, one: object) -> bool:
        """Whether a text names a flow: is a path or an id."""
        return isinstance(one, str) and kind(one) is not None

    def __iter__(self) -> Iterator[str]:
        """The ids the catalogue lists."""
        return iter(self._listed())
