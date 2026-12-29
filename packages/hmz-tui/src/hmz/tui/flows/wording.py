"""How a flow, a version and a flowverse are worded on `/flow` and on the Flows page.

Where each comes from and who named it, how a flowverse stands, what a version's row says of it
and what installing it is called, what was skipped, what a listed flow says of itself, and what a
run of a flow may spend.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.markup import escape

from hmz.tui._internal.words import t
from hmz.tui.pick.flowsetup import spent, why_not
from hmz.tui.pick.marks import _INFORCE, _shade, bad, iffy

from .shelf import GIT, newer, source_of

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.tui._internal.model.budget import Budget

    from .shelf import Flowverse, Index, Installed, Listed, Shelf, Skipped, Version

__all__ = [
    "_BROKEN",
    "_FETCHED",
    "_NEWER",
    "_listed_chip",
    "_searched",
    "_spending",
    "_wont_load",
    "about_flow",
    "flow_line",
    "offered",
    "origin_said",
    "passed_over",
    "runs_as_you",
    "standing",
    "version_marks",
    "where_cut",
    "where_from",
]


#: What says a row's flow is behind what its flowverse lists.
_NEWER = "↑"


#: How a flowverse stands, by what its row says of it.
_FETCHED, _UNFETCHED, _EDITED, _NO_ORIGIN, _BROKEN = (
    "fetched",
    "not fetched",
    "edited",
    "no origin",
    "broken",
)


def origin_said(one: Flowverse) -> str:
    """Who named a flowverse, in words, or "" where the daemon does not say."""
    if one.origin == "builtin":
        return t("Humanize’s own")  # noqa: RUF001 -- the page's
    if one.origin == "workspace":
        return t("named in this workspace")
    if one.origin == "user":
        return t("named in your flows")
    return ""


def offered(version: Version, held: Installed | None) -> str:
    """What installing a version is called, beside what is installed of its flow.

    Args:
      version: The version.
      held: What is installed of its flow, or None.

    Returns:
      `Install v1.2.0` for a flow not installed, `Installed` for the version that is, and
      `Update to` or `Switch to` it as it is a newer version in order or not.
    """
    if held is None:
        return t("Install {version}", version=version.version)
    if held.version == version.version:
        return t("Installed")
    if newer(version, held):
        return t("Update to {version}", version=version.version)
    return t("Switch to {version}", version=version.version)


def where_from(url: str, kind: str = "") -> str:
    """Where a flowverse or a ref to a flow is, as a row says it: what kind of place, and its URL.

    Args:
      url: Its URL, with nothing signed into it, or "".
      kind: What kind of place it is, as the daemon says, or "" to read it off the URL.

    Returns:
      `git git+https://…`, `archive https://…` or `local /a/path`, plain; or what says that
      nothing names it, for no URL.
    """
    kind = (kind or source_of(url)) if url else ""
    if not kind:
        return t("no ref names it any more")
    return f"{kind} {url}"


def standing(one: Flowverse) -> str:
    """How a flowverse stands, as its row says it, before it is put into words.

    Nowhere for one nothing names; broken for one that lists nothing for a reason, with the
    reason its row says; not fetched yet; fetched with something written into its clone; or
    fetched.
    """
    if not one.url:
        return _NO_ORIGIN
    if one.error:
        return _BROKEN
    if not one.fetched:
        return _UNFETCHED
    return _EDITED if one.edited else _FETCHED


def where_cut(one: Version) -> list[str]:
    """Where a version was cut, as its row says it: its git ref and commit, where known."""
    return [part for part in (one.ref, one.commit[:12]) if part]


def version_marks(
    one: Version,
    held: Installed | None,
    *,
    default: Version | None = None,
    listed: Listed | None = None,
) -> list[str]:
    """What a version's row says of it, plain: installed, an update, the default, and its kind.

    Args:
      one: The version.
      held: What is installed of its flow, or None.
      default: The version installed when none is named, or None.
      listed: The flow, for whether it is a ref to a flow pinned to one ref.

    Returns:
      Each mark: ticked where it is the one installed, an arrow where it is an update of it,
      `default`, `prerelease`, and for one that is no `v<semver>` tag, `other tag` -- or
      `pinned` for the one ref a ref to a flow names. Nothing of the kind for `current`, the one
      version of a flow a flowverse holds.
    """
    marks: list[str] = []
    if held is not None and held.version == one.version:
        marks.append(f"{_INFORCE} {t('Installed')}")
    elif newer(one, held):
        marks.append(f"{_NEWER} {t('update')}")
    if default is not None and default.version == one.version:
        marks.append(t("default"))
    if one.prerelease:
        marks.append(t("prerelease"))
    if not one.semver and listed is not None and listed.kind != "flow":
        pinned = (
            listed.source == GIT
            and "@" in (listed.url.partition("#")[0].rpartition("/")[2])
        )
        marks.append(t("pinned") if pinned else t("other tag"))
    return marks


def passed_over(skipped: Sequence[Skipped]) -> list[str]:
    """What was skipped, a line each, as markup in the colour of something worth knowing."""
    return [
        iffy(
            escape(
                t(
                    "Skipped {where}: {why}",
                    where=f"{one.whose}: {one.at}" if one.whose else str(one.at),
                    why=one.why,
                )
            )
        )
        for one in skipped
    ]


def flow_line(found: Listed) -> list[str]:
    """What a flow a flowverse lists says of itself on its row, plain, a part each.

    Its name where that is not its id, its description, and for a ref to a flow where it points.
    """
    said = [found.name] if found.name and found.name != found.id else []
    if found.description:
        said.append(found.description)
    if found.kind == "ref":
        said.append(t("points at {where}", where=where_from(found.url)))
    return said


def runs_as_you() -> str:
    """What installing or updating one may do, said wherever that is done."""
    return t(
        "A package may run a command of its own as it is installed or updated, with all "
        "your rights and outside the sandbox. Install only what you trust."
    )


def about_flow(found: Listed, shelf: Shelf | None = None) -> list[str]:
    """What one flow a flowverse lists is, a line each, as markup.

    Args:
      found: The flow.
      shelf: What is read of the daemon, for the entry points of the flow where it is
        installed -- which only an installed flow is offered as -- or None.

    Returns:
      Its name and description; where it is -- held in the flowverse, or a ref to a flow and where
      it points; its default version; and the entry points it is run by.
    """
    lines: list[str] = []
    named = found.name or found.id
    if found.description:
        lines.append(f"[b]{escape(named)}[/]  {escape(found.description)}")
    elif named != found.id:
        lines.append(f"[b]{escape(named)}[/]")
    if found.kind == "ref":
        lines.append(escape(t("A ref to {where}", where=where_from(found.url))))
    elif found.path:
        lines.append(escape(t("Held in the flowverse at {path}", path=found.path)))
    if found.default:
        lines.append(escape(t("Default version: {version}", version=found.default)))
    else:
        lines.append(escape(t("No default version; pick one to install.")))
    entries = shelf.entries(found.called) if shelf is not None and found.called else []
    if entries:
        lines.append(escape(t("Entry points:")))
        lines.extend(
            "  "
            + escape(one.name.rpartition(":")[2])
            + (f"  [$text-muted]{escape(one.about)}[/]" if one.about else "")
            for one in entries
        )
    elif found.entries and not (
        shelf is not None
        and found.called in {one.called for one in shelf.installs().values()}
    ):
        # Not installed: what its `hmz.toml` declares, read without importing it.
        lines.append(escape(t("Entry points:")))
        lines.extend(
            "  "
            + escape(key)
            + (
                f"  [$text-muted]{escape(about)}[/]"
                if (about := " · ".join(part for part in (name, said) if part))
                else ""
            )
            for key, name, said in found.entries
        )
    return lines


def _searched(found: Listed | None) -> str:
    """What a search of a flowverse's flows reads of one, beside its id."""
    return "" if found is None else " ".join(flow_line(found))


def _listed_chip(
    listed: Index, name: str, held: Installed | None, update: str | None, *, here: bool
) -> tuple[str, int]:
    """What a flow of a flowverse says at its far end: its default version, and what is here.

    Args:
      listed: The flowverse's flows.
      name: The flow's id.
      held: What is installed of it, or None.
      update: The newer version the daemon offers of what is installed, or None.
      here: Whether the cursor is on its row.

    Returns:
      The markup, and how many cells it takes.
    """
    shown = listed.shown(name)
    version = shown.version if shown is not None else ""
    if held is None:
        return _shade("$secondary", version, here=here), len(version)
    if update:
        said = f"{_INFORCE} {held.version}  {_NEWER} {update}"
        return _shade("$warning", said, here=here), len(said)
    said = f"{_INFORCE} {t('{version} installed', version=held.version)}"
    return _shade("$success", said, here=here), len(said)


def _wont_load(flow: str, also: str = "") -> str:
    """What to say about a flow that will not load: which flow, why, and what follows.

    In red, that being what it is: a flow that will not load is the one thing on this menu
    that is wrong rather than merely unset, and a line about it in the same grey as the rest
    is a line that reads as description.

    Args:
      flow: The flow, by the name it was offered under.
      also: What follows from it here, where anything does, as a sentence.

    Returns:
      The line, ready to draw.
    """
    why = why_not(flow)
    said = (
        t("The flow {name} failed to load: {why}", name=escape(flow), why=escape(why))
        if why
        else t("The flow {name} failed to load.", name=escape(flow))
    )
    if also:
        # Its own sentence, after whatever the reason ended in.
        said = f"{said.rstrip('.')}. {also}"
    return bad(said)


def _spending(held: Budget | None) -> str:
    """What a run of this flow may spend, said the way a row about it says it.

    Said on the row rather than only inside the sheet it opens, because a budget nobody can
    see without opening something is one nobody checks: the row is where a person finds out
    what the run they are about to start is held to -- or that it is held to nothing yet,
    which is a run that will not start.

    Args:
      held: What was set here, or None for none.

    Returns:
      The caps, or what having none comes to.
    """
    if held is None:
        return t("none set; an epic needs one")
    return t("stops at {limits}", limits=spent(held))
