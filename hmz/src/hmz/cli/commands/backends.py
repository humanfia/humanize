"""`hmz backends`: the env backends there are, and installing and removing one."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.cli.tree import YES, Arg, Command, Example, Field, sure, table, whole
from hmz.words import t

if TYPE_CHECKING:
    from hmz.cli.tree import Call
    from hmz.sdk.families.backends import Backend, Kept

__all__ = ["COMMANDS"]


def _where(one: Backend) -> str:
    """The place a backend is found in, with its flowverse where it came out of one."""
    return f"{one.origin} @{one.verse}" if one.verse else one.origin


def _lines(kept: Kept) -> list[str]:
    lines = [t("Env backends")]
    if kept.backends:
        lines.extend(
            f"  {line}"
            for line in table(
                [
                    [
                        one.id,
                        _where(one),
                        one.installed.version if one.installed is not None else "",
                        "" if one.ready else t("Dependencies not installed yet."),
                    ]
                    for one in kept.backends
                ]
            )
        )
    else:
        lines.append(f"  {t('No env backends found.')}")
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
    kept = call.client.backends.list(whole("."))
    call.answers(kept.answer, _lines(kept))


def _show(call: Call) -> None:
    shown = call.client.backends.get(call.id, whole("."))
    one = shown.backend
    lines = [f"{one.id}  {one.name}  {_where(one)}"]
    if one.description:
        lines.append(one.description)
    rows = [
        [t("Folder"), one.at],
        [t("Object"), one.object],
        [t("Env mixins"), ", ".join(one.env_mixins) or "-"],
        [t("Pool"), one.pool],
        [t("Dependencies"), ", ".join(one.dependencies) or "-"],
    ]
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
    kept = call.client.backends.install(source, call.version, workspace=whole("."))
    call.answers(kept.answer, [kept.said or t("Done.")])


def _remove(call: Call) -> None:
    sure(call, t("Remove {name}?", name=call.id))
    kept = call.client.backends.remove(call.id, workspace=whole("."))
    call.answers(kept.answer, [kept.said or t("Done.")])


def _backend(at: str) -> tuple[Field, ...]:
    """The fields of one backend, under where it is in the answer: "" for its top."""

    def f(name: str, kind: str, says: str) -> Field:
        return Field(f"{at}.{name}" if at else name, kind, says)

    return (
        f("id", "string", "the id of the env backend, as `-e` names it"),
        f("name", "string", "the name it is shown as"),
        f("description", "string", "one line about it"),
        f(
            "origin",
            "string",
            "where it was found: `local`, `user`, `flowverse` or `builtin`",
        ),
        f(
            "verse",
            "string",
            "the flowverse it was installed from, or empty",
        ),
        f("at", "string", "its folder or archive"),
        f("object", "string", "the object that implements it, `module:attr`"),
        f("env_mixins", "list", "the env mixins it can grant"),
        f(
            "pool",
            "string",
            "the env pool it offers: `accelerated`, `compute` or `none`",
        ),
        f(
            "here_default",
            "boolean",
            "whether it may open an env no `-e` names",
        ),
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
    )


#: What `backends.list` answers, which every change answers too.
_KEPT = (
    Field("backends", "list", "the env backend each id is answered by"),
    *_backend("backends[]"),
    Field("shadowed", "list", "the env backends a nearer place hides, as `backends`"),
    Field("skipped", "list", "what could not be taken, each `at` and `why`"),
)

COMMANDS = (
    Command(
        "backends",
        "list, install and remove env backends",
        says="An env backend opens the environments of one kind, the `docker` "
        "of `-e docker@NAME/PATH`. Each is a folder or archive whose hmz.toml "
        'says `type = "env-backend"`, found in this project\'s .hmz/backends, '
        "your own, those installed from a flowverse and Humanize's own, the "
        "nearest first. These commands list them, show one, install one with "
        "the Python packages it depends on, and remove one. Backends cannot be "
        "installed or removed while an epic is running.",
        commands=(
            Command(
                "list",
                "list the env backends",
                examples=(
                    Example("hmz backends list", "list the env backends"),
                    Example(
                        "hmz backends list --json | jq -r '.skipped[].why'",
                        "print why each skipped env backend was skipped, with jq",
                    ),
                ),
                prints="Under Env backends, one line per env backend: its id, "
                "where it was found, the version installed, and whether its "
                "dependencies still have to be installed; then the ones a "
                "nearer place hides, and what was skipped and why.",
                output=_KEPT,
                methods=("backends.list",),
                see=("backends show", "backends install"),
                run=_list,
            ),
            Command(
                "show",
                "show one env backend",
                args=(Arg(("id",), "the id of the env backend"),),
                examples=(
                    Example(
                        "hmz backends show docker", "show the env backend `docker`"
                    ),
                ),
                prints="Prints the env backend's id, name and place, then its "
                "folder, object, env mixins, pool, dependencies, site and what "
                "it was installed from, and the ones of its id a nearer place "
                "hides.",
                output=(
                    *_backend(""),
                    Field(
                        "shadowed",
                        "list",
                        "the env backends of this id a nearer place hides",
                    ),
                ),
                methods=("backends.get",),
                see=("backends list",),
                run=_show,
            ),
            Command(
                "install",
                "install an env backend and what it depends on",
                says="Copies the env backend into your own, or, for "
                "`@FLOWVERSE/ID`, into that flowverse's, and installs the Python "
                "packages it depends on with uv. An installed one of the same id "
                "is replaced. Refused while an epic is running.",
                args=(
                    Arg(
                        ("source",),
                        "where the env backend is: a folder or archive, "
                        "`git+URL[@REF][#DIR]`, an https:// URL of an archive, or "
                        "`@FLOWVERSE/ID`",
                    ),
                    Arg(
                        ("--version",),
                        "for `@FLOWVERSE/ID`, the version to install; the newest "
                        "`v<semver>` when not given",
                        metavar="VERSION",
                    ),
                ),
                examples=(
                    Example(
                        "hmz backends install ./e2b-backend",
                        "install the env backend in the folder `e2b-backend`",
                    ),
                    Example(
                        "hmz backends install @team/e2b --version v1.0.0",
                        "install version v1.0.0 of the env backend `e2b` from the "
                        "flowverse `team`",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=(
                    Field("said", "string", "what was done, in words"),
                    Field(
                        "touched",
                        "object",
                        "the env backend installed, as `backends` lists it",
                    ),
                    *_KEPT,
                ),
                methods=("backends.install",),
                see=("backends list", "backends remove", "flowverses show"),
                run=_install,
            ),
            Command(
                "remove",
                "remove an installed env backend",
                says="Removes the nearest installed copy of the env backend, or "
                "with `@FLOWVERSE/ID` the one installed from that flowverse. Asks "
                "first unless `-y` is given; any answer other than yes changes "
                "nothing and exits with status 1. Refused while an epic is "
                "running.",
                args=(
                    Arg(
                        ("id",),
                        "the installed env backend: its id, or `@FLOWVERSE/ID`",
                    ),
                    YES,
                ),
                examples=(
                    Example(
                        "hmz backends remove e2b",
                        "remove the env backend `e2b` after confirming",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=(
                    Field("said", "string", "what was done, in words"),
                    Field("removed", "boolean", "whether there was one to remove"),
                    *_KEPT,
                ),
                methods=("backends.remove",),
                see=("backends list", "backends install"),
                run=_remove,
            ),
        ),
    ),
)
