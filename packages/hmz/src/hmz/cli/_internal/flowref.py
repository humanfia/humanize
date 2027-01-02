"""A flow argument, read before any daemon is asked: a path or an id, and nothing else.

What is neither is refused here, with the form of an id first, as hmz-run(1) says: a short
name of an earlier release is no flow any more, and no daemon is reached for it.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.cli._internal.words import t

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["fetched", "kind", "refused"]

#: How a path begins, where it is more than `.` or `..`.
_PATH_STARTS = ("./", "../", "/", "~/")
#: The host whose ids name an owner and a repository with no `//`.
_GITHUB = "github.com"
#: What the labels of a host are written in.
_LABEL = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
#: The most digits a port has.
_PORT_DIGITS = 5


def kind(flow: str) -> str | None:
    """Whether a flow argument is a path or an id, by how it begins, as hmz-run(1) has it.

    Only as far as telling one from text that is neither: what is wrong inside a path or an id
    the daemon says as it is asked, in the words of its parser.

    Args:
      flow: The argument, as it was given.

    Returns:
      `path`, `id`, or None for text that is neither -- `:ENTRY` alone among it.
    """
    if flow.startswith((".", "/", "~")):
        place, colon, entry = flow.rpartition(":")
        if not colon or "/" in entry:
            place = flow
        return (
            "path" if place in {".", ".."} or place.startswith(_PATH_STARTS) else None
        )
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


#: The file a flow's package is described by.
_MANIFEST = "hmz.toml"


def refused(flow: str, here: Path | None = None) -> str | None:
    """Why a flow argument is refused, or None for a path or an id.

    Args:
      flow: The argument, as it was given.
      here: The directory it was given in, the current one for None.

    Returns:
      The message, which gives the form of an id and `hmz flow list` first and, where `here`
      has a directory of that name with an `hmz.toml`, `./` before it.
    """
    if kind(flow) is not None:
        return None
    said = t(
        "{flow} is no path and no id: a flow is named by its id, as "
        "github.com/OWNER/REPO[/DIR][@VERSION] or HOST/REPO[//DIR][@VERSION] "
        "(`hmz flow list` lists those of the catalogue), or by a path, as ./DIR",
        flow=repr(flow),
    )
    at = (Path.cwd() if here is None else here) / flow
    try:
        is_code = (
            bool(flow)
            and not flow.startswith(("/", ":"))
            and (at / _MANIFEST).is_file()
        )
    except (OSError, ValueError):
        is_code = False
    if is_code:
        said += t(
            "; ./{flow} is the code of this directory, not the published flow",
            flow=flow,
        )
    return said


def fetched(said: Mapping[str, Any]) -> list[str]:
    """What the flow of an answer was fetched as, a line for each repository.

    Args:
      said: An answer that may carry `fetched`: a flow's declaration, or the answer of a check.

    Returns:
      A line for each repository, none for a flow named by a path.
    """
    lines = []
    for one in said.get("fetched") or ():
        version = one.get("version")
        line = t(
            "{repository} at {version} is commit {commit} on {machine}",
            repository=one.get("repository", ""),
            version=version or t("its default branch"),
            commit=one.get("commit", ""),
            machine=one.get("machine", ""),
        )
        if one.get("before"):
            line += t(", where it was {before} the time before", before=one["before"])
        if one.get("first"):
            line += t(
                "; its author's code runs there as you, outside the sandbox, as it is "
                "the first of that repository there"
            )
        lines.append(line)
    return lines
