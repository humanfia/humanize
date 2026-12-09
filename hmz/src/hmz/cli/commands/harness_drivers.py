"""`hmz harness-drivers`: the harness drivers there are, and installing and removing one."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.cli.tree import YES, Arg, Command, Example, Field, sure, table, whole
from hmz.words import t

if TYPE_CHECKING:
    from hmz.cli.tree import Call
    from hmz.sdk.families.harnessdrivers import (
        HarnessDriverPackage,
        HarnessDriversKept,
    )

__all__ = ["COMMANDS"]


def _where(one: HarnessDriverPackage) -> str:
    """The place a driver is found in, with its flowverse where it came out of one."""
    return f"{one.origin} @{one.verse}" if one.verse else one.origin


def _state(one: HarnessDriverPackage) -> str:
    """What is wrong with a driver, or "" for nothing."""
    if not one.loads:
        return t("Does not load: {why}", why=one.error)
    return "" if one.ready else t("Dependencies not installed yet.")


def _lines(kept: HarnessDriversKept) -> list[str]:
    lines = [t("Harness drivers")]
    if kept.harness_drivers:
        lines.extend(
            f"  {line}"
            for line in table(
                [
                    [
                        one.id,
                        one.name,
                        _where(one),
                        one.installed.version if one.installed is not None else "",
                        _state(one),
                    ]
                    for one in kept.harness_drivers
                ]
            )
        )
    else:
        lines.append(f"  {t('No harness drivers found.')}")
    if kept.shadowed:
        lines.append(t("Shadowed"))
        lines.extend(
            f"  {line}"
            for line in table([[one.id, _where(one), one.at] for one in kept.shadowed])
        )
    if kept.skipped:
        lines.append(t("{n} skipped", n=len(kept.skipped)))
        lines.extend(
            f"  {line}" for line in table([[one.at, one.why] for one in kept.skipped])
        )
    return lines


def _list(call: Call) -> None:
    kept = call.client.harnessdrivers.list(whole("."))
    call.answers(kept.answer, _lines(kept))


def _show(call: Call) -> None:
    shown = call.client.harnessdrivers.get(call.id, whole("."))
    one = shown.driver
    lines = [f"{one.id}  {one.name}  {_where(one)}"]
    if one.description:
        lines.append(one.description)
    rows = [
        [t("Aliases"), ", ".join(one.aliases) or "-"],
        [t("Agent mixins"), ", ".join(one.agent_mixins) or "-"],
        [t("Reflective tools"), ", ".join(one.reflective) or "-"],
        [t("Environment"), t("Yes") if one.environment else t("No")],
    ]
    if one.at:
        rows[:0] = [[t("Folder"), one.at], [t("Object"), one.object]]
        rows.append([t("Dependencies"), ", ".join(one.dependencies) or "-"])
    if one.site:
        rows.append(
            [
                t("Site"),
                one.site
                if one.ready
                else t("{site} (not installed yet)", site=one.site),
            ]
        )
    if one.installed is not None:
        rows.append(
            [t("Installed"), f"{one.installed.version} {one.installed.url}".strip()]
        )
    if not one.loads:
        rows.append([t("Error"), one.error])
    lines.extend(table(rows))
    if shown.shadowed:
        lines.append(t("Shadowed"))
        lines.extend(
            f"  {line}"
            for line in table([[_where(each), each.at] for each in shown.shadowed])
        )
    call.answers(shown.answer, lines)


def _install(call: Call) -> None:
    source: str = call.source
    if source.startswith(("./", "../")) or source in (".", ".."):
        # A path on this disk written from here is named whole: the daemon stands elsewhere.
        source = whole(source)
    kept = call.client.harnessdrivers.install(source, workspace=whole("."))
    call.answers(kept.answer, [kept.said or t("Done.")])


def _remove(call: Call) -> None:
    sure(call, t("Remove {name}?", name=call.id))
    kept = call.client.harnessdrivers.remove(call.id, workspace=whole("."))
    call.answers(kept.answer, [kept.said or t("Done.")])


def _driver(at: str) -> tuple[Field, ...]:
    """The fields of one driver, under where it is in the answer: "" for its top."""

    def f(name: str, kind: str, says: str) -> Field:
        return Field(f"{at}.{name}" if at else name, kind, says)

    return (
        f("id", "string", "the id of the harness driver, as `-a` names it"),
        f("name", "string", "the product it drives"),
        f("description", "string", "one line about it"),
        f(
            "origin",
            "string",
            "where it was found: `local`, `user`, `flowverse`, `builtin`, or `legacy` "
            "for one of Humanize's own that is not a package",
        ),
        f("verse", "string", "the flowverse it was installed from, or empty"),
        f("at", "string", "its folder or archive, or empty for a legacy one"),
        f("object", "string", "the object that implements it, `module:attr`"),
        f("aliases", "list", "the other names `-a` may call it by"),
        f("agent_mixins", "list", "the agent mixins it serves"),
        f(
            "reflective",
            "list",
            "the modes of reflective tool it takes, `cli` and `mcp`",
        ),
        f("environment", "boolean", "whether its turns work in an environment"),
        f("dependencies", "list", "the Python packages it depends on"),
        f(
            "requires_python",
            "string",
            "the Python versions it runs on, or empty for any",
        ),
        f("url", "string", "where it is published, without credentials"),
        f(
            "installed",
            "object",
            "what it was installed from, `version`, `commit`, `url` and `path`; null "
            "for one not installed",
        ),
        f(
            "site",
            "string",
            "the folder its dependencies are installed in, or empty for none",
        ),
        f("ready", "boolean", "whether its dependencies are installed"),
        f("loads", "boolean", "whether its object imports and is a harness driver"),
        f("error", "string", "why it does not load, or empty"),
    )


#: What `harnessdrivers.list` answers, which every change answers too.
_KEPT = (
    Field(
        "harness_drivers",
        "list",
        "every harness driver, the nearest package of each id first",
    ),
    *_driver("harness_drivers[]"),
    Field("shadowed", "list", "the harness driver packages a nearer place hides"),
    Field("skipped", "list", "what could not be taken, each `at` and `why`"),
)

COMMANDS = (
    Command(
        "harness-drivers",
        "list, install and remove harness drivers",
        says="A harness driver drives one coding agent CLI, the `claude` of "
        "`-a ROLE=claude/MODEL`. A harness driver package is a folder or archive "
        'whose hmz.toml says `type = "harness-driver"`, found in this project\'s '
        ".hmz/harnessdrivers, your own, those installed from a flowverse and "
        "Humanize's own, the nearest first; Humanize's own drivers that are not "
        "packages yet are listed as legacy. These commands list them, show one, "
        "install a package with the Python packages it depends on, and remove one. "
        "Harness drivers cannot be installed or removed while an epic is running.",
        commands=(
            Command(
                "list",
                "list the harness drivers",
                examples=(
                    Example("hmz harness-drivers list", "list the harness drivers"),
                    Example(
                        "hmz harness-drivers list --json | jq -r '.harness_drivers[].name'",
                        "print the product each harness driver drives, with jq",
                    ),
                ),
                prints="Under Harness drivers, one line per driver: its id, the "
                "product it drives, where it was found, the version installed, and "
                "whether it does not load or its dependencies still have to be "
                "installed; then the packages a nearer place hides, and what was "
                "skipped and why.",
                output=_KEPT,
                methods=("harnessdrivers.list",),
                see=("harness-drivers show", "harness-drivers install"),
                run=_list,
            ),
            Command(
                "show",
                "show one harness driver",
                args=(
                    Arg(
                        ("id",),
                        "the id of the harness driver, or any name it answers to",
                    ),
                ),
                examples=(
                    Example(
                        "hmz harness-drivers show claude",
                        "show the harness driver `claude`",
                    ),
                ),
                prints="Prints the driver's id, product and place, then its folder, "
                "object, aliases, agent mixins, reflective tools, environment, "
                "dependencies, site and what it was installed from, and the packages "
                "of its id a nearer place hides.",
                output=(
                    *_driver(""),
                    Field(
                        "shadowed",
                        "list",
                        "the harness driver packages of this id a nearer place hides",
                    ),
                ),
                methods=("harnessdrivers.get",),
                see=("harness-drivers list",),
                run=_show,
            ),
            Command(
                "install",
                "install a harness driver package and what it depends on",
                says="Copies the harness driver package into your own and installs "
                "the Python packages it depends on with uv. An installed one of the "
                "same id is replaced. Refused while an epic is running.",
                args=(
                    Arg(
                        ("source",),
                        "where the harness driver package is: a folder or archive, "
                        "`git+URL[@REF][#DIR]`, or an https:// URL of an archive",
                    ),
                ),
                examples=(
                    Example(
                        "hmz harness-drivers install ./my-driver",
                        "install the harness driver package in the folder `my-driver`",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=(
                    Field("said", "string", "what was done, in words"),
                    Field(
                        "touched",
                        "object",
                        "the harness driver installed, as `drivers` lists it",
                    ),
                    *_KEPT,
                ),
                methods=("harnessdrivers.install",),
                see=("harness-drivers list", "harness-drivers remove"),
                run=_install,
            ),
            Command(
                "remove",
                "remove an installed harness driver package",
                says="Removes your installed copy of the harness driver package. Asks "
                "first unless `-y` is given; any answer other than yes changes nothing "
                "and exits with status 1. Refused while an epic is running.",
                args=(
                    Arg(("id",), "the installed harness driver package's id"),
                    YES,
                ),
                examples=(
                    Example(
                        "hmz harness-drivers remove my-driver",
                        "remove the harness driver package `my-driver` after confirming",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=(
                    Field("said", "string", "what was done, in words"),
                    Field("removed", "boolean", "whether there was one to remove"),
                    *_KEPT,
                ),
                methods=("harnessdrivers.remove",),
                see=("harness-drivers list", "harness-drivers install"),
                run=_remove,
            ),
        ),
    ),
)
