"""`hmz flowverses`: where flows are installed from, and what is installed out of them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.cli.tree import YES, Arg, Command, Example, Field, sure, table, whole
from hmz.words import t

if TYPE_CHECKING:
    from hmz.cli.tree import Call
    from hmz.sdk.families.flowverses import Kept, Skipped

__all__ = ["COMMANDS"]


def _changed(call: Call, kept: Kept) -> None:
    """Says what a change did: the daemon's words, or everything it answered."""
    call.answers(kept.answer, [kept.said or t("Done.")])


def _list(call: Call) -> None:
    kept = call.client.flowverses.list(whole("."))
    newer = {one.flow: one.to for one in kept.updates}
    lines = [t("Flowverses")]
    lines.extend(
        f"  {line}"
        for line in table(
            [
                [
                    one.name,
                    one.origin,
                    one.url or t("local"),
                    str(one.installed),
                    one.error or ("" if one.fetched else t("Not fetched yet.")),
                ]
                for one in kept.verses
            ]
        )
    )
    lines.append(t("Installed"))
    if kept.installed:
        lines.extend(
            f"  {line}"
            for line in table(
                [
                    [
                        one.flow,
                        one.version,
                        one.verse,
                        t("{version} out", version=newer[one.flow])
                        if one.flow in newer
                        else "",
                    ]
                    for one in kept.installed
                ]
            )
        )
    else:
        lines.append(f"  {t('No flows installed yet.')}")
    _skipped(lines, kept.skipped)
    call.answers(kept.answer, lines)


def _skipped(lines: list[str], skipped: tuple[Skipped, ...]) -> None:
    """Adds what was passed over and why, under how many."""
    if skipped:
        lines.append(t("{n} skipped", n=len(skipped)))
        lines.extend(
            f"  {line}" for line in table([[one.at, one.why] for one in skipped])
        )


def _show(call: Call) -> None:
    index = call.client.flowverses.get(call.name, whole("."))
    lines = [
        "  ".join(
            part for part in (index.name, index.url or t("local"), index.origin) if part
        )
    ]
    if index.edited:
        lines.append(
            t(
                "Something is written into it: fetching resets it to what its "
                "repository says."
            )
        )
    if index.error:
        lines.append(index.error)
    versions = [
        [
            one.flow,
            (
                t("{version} (pre)", version=each.version)
                if each.prerelease
                else each.version
            )
            + ("" if each.semver or len(one.versions) == 1 else " *"),
            t("Installed") if each.version == one.installed else "-",
            one.description,
        ]
        for one in index.flows
        for each in one.versions
    ]
    if versions:
        lines.extend(table(versions))
    elif not index.error:
        lines.append(
            t("This flowverse lists no flow.")
            if index.fetched
            else t("Not fetched yet.")
        )
    # A flow of one entry point is started by its name alone.
    entries = [
        [
            f"{one.flow}:{each.key}" if len(one.entries) > 1 else one.flow,
            each.name,
            each.description,
        ]
        for one in index.flows
        for each in one.entries
    ]
    if entries:
        lines.append(t("Entry points"))
        lines.extend(f"  {line}" for line in table(entries))
    _skipped(lines, index.skipped)
    call.answers(index.answer, lines)


def _add(call: Call) -> None:
    # A path on this disk written from here is named whole: the daemon stands elsewhere.
    url: str = call.url
    if url.startswith(("./", "../")):
        url = whole(url)
    _changed(call, call.client.flowverses.add(url, call.name, workspace=whole(".")))


def _fetch(call: Call) -> None:
    _changed(call, call.client.flowverses.fetch(call.name, workspace=whole(".")))


def _remove(call: Call) -> None:
    sure(call, t("Remove {name} and every flow installed out of it?", name=call.name))
    _changed(call, call.client.flowverses.remove(call.name, workspace=whole(".")))


def _install(call: Call) -> None:
    _changed(
        call,
        call.client.flowverses.install(call.flow, call.version, workspace=whole(".")),
    )


def _uninstall(call: Call) -> None:
    sure(call, t("Uninstall {name}?", name=call.flow))
    _changed(call, call.client.flowverses.uninstall(call.flow, workspace=whole(".")))


_NAME = Arg(("name",), "the name of the flowverse, as `hmz flowverses list` prints it")

#: What `flowverses.list` answers, which every change answers too.
_KEPT = (
    Field("verses", "list", "the flowverses"),
    Field("verses[].name", "string", "the name of the flowverse"),
    Field(
        "verses[].url",
        "string",
        "where it is, without credentials; empty for one nothing names any more",
    ),
    Field(
        "verses[].source",
        "string",
        "where it comes from: `git`, `archive` or `local`; empty for one nothing names "
        "any more",
    ),
    Field(
        "verses[].origin",
        "string",
        "who named it: `builtin` for official, `workspace` for the workspace's "
        "refs to flowverses, `user` for any other",
    ),
    Field("verses[].fetched", "boolean", "whether it has been fetched"),
    Field("verses[].fixed", "boolean", "whether it is built in and cannot be removed"),
    Field(
        "verses[].edited",
        "boolean",
        "whether something is written into its clone, which fetching resets",
    ),
    Field("verses[].installed", "integer", "how many flows are installed from it"),
    Field(
        "verses[].error",
        "string",
        "why it lists no flow: no or no valid hmz.toml at its root; empty for none",
    ),
    Field("installed", "list", "the installed flows"),
    Field(
        "installed[].flow",
        "string",
        "the name the flow is started by, and the name `hmz "
        "flowverses install` and `uninstall` take",
    ),
    Field("installed[].verse", "string", "the flowverse it was installed from"),
    Field("installed[].id", "string", "the id of the flow"),
    Field(
        "installed[].version",
        "string",
        "the version installed: a tag, a ref, or `current`",
    ),
    Field(
        "installed[].commit",
        "string",
        "the commit it was installed at, or empty where it came from no repository",
    ),
    Field("installed[].url", "string", "where it came from, without credentials"),
    Field(
        "installed[].path",
        "string",
        "the folder of the repository or flowverse it was copied out of",
    ),
    Field(
        "installed[].skills",
        "object",
        "each skill URL its roles name, to the skills fetched from it",
    ),
    Field(
        "updates", "list", "the installed flows that have a newer `v<semver>` version"
    ),
    Field("updates[].flow", "string", "the name of the flow"),
    Field("updates[].from", "string", "the version installed"),
    Field("updates[].to", "string", "the newest version"),
    Field(
        "skipped",
        "list",
        "the refs to flowverses passed over because their name is taken, each `at` and `why`",
    ),
)

#: What a change answers: what it did, and the flowverses as they are after it.
_CHANGED = (Field("said", "string", "what was done, in words"), *_KEPT)

#: What an install answers besides: every flow it came to.
_INSTALLED = (
    _CHANGED[0],
    Field(
        "touched",
        "list",
        "the flow installed, as `installed` lists it",
    ),
    *_KEPT,
)

COMMANDS = (
    Command(
        "flowverses",
        "add flowverses and install, update and uninstall their flows",
        says="A flowverse is a directory or archive, often a git repository, "
        "whose hmz.toml lists flows it holds and flows it points at. "
        "These commands list the flowverses and the flows installed "
        "from them, show the flows and versions one lists, add, "
        "fetch and remove a flowverse, and install, update, switch "
        "and uninstall a flow. Flows cannot be installed, "
        "uninstalled or removed while an epic is running.",
        commands=(
            Command(
                "list",
                "list the flowverses, the installed flows and their newer versions",
                examples=(
                    Example(
                        "hmz flowverses list",
                        "list the flowverses and the installed flows",
                    ),
                    Example(
                        "hmz flowverses list --json "
                        "| jq -r '.updates[] | \"\\(.flow) \\(.to)\"'",
                        "print each installed flow that has a newer version and that "
                        "version, with jq",
                    ),
                ),
                prints="Under Flowverses, one line per flowverse: its name, who "
                "named it, its URL, how many flows are installed from it; under "
                "Installed, one line per installed flow: its name, its version, "
                "its flowverse, and the newer version where there is one; then "
                "the refs to flowverses passed over and why.",
                output=_KEPT,
                methods=("flowverses.list",),
                see=("flowverses show", "flowverses install", "flows list"),
                run=_list,
            ),
            Command(
                "show",
                "show the flows one flowverse lists and every version of each",
                args=(_NAME,),
                examples=(
                    Example(
                        "hmz flowverses show official",
                        "show the flows and versions the flowverse `official` lists",
                    ),
                    Example(
                        "hmz flowverses show official --json "
                        "| jq -r '.flows[] | select(.installed == \"\") | .flow'",
                        "print the flows of `official` that are not installed, with jq",
                    ),
                ),
                prints="Prints the flowverse's name, URL and who named it, or why "
                "it lists nothing, then one line per version under each flow, the "
                "`v<semver>` ones newest first and the rest marked `*`: the "
                "flow as `hmz flowverses install` takes it, the version, "
                "whether it is installed, and its description; then each entry "
                "point, and what it skipped and why.",
                output=(
                    Field("name", "string", "the name of the flowverse"),
                    Field(
                        "url",
                        "string",
                        "where it is fetched from, without credentials; empty for a "
                        "local one",
                    ),
                    Field(
                        "source",
                        "string",
                        "where it comes from: `git`, `archive` or `local`; empty for "
                        "one nothing names any more",
                    ),
                    Field(
                        "origin",
                        "string",
                        "who named it: `builtin` for official, `workspace` for the "
                        "workspace's refs to flowverses, `user` for any other",
                    ),
                    Field("fetched", "boolean", "whether it has been fetched"),
                    Field(
                        "fixed",
                        "boolean",
                        "whether it is built in and cannot be removed",
                    ),
                    Field(
                        "edited",
                        "boolean",
                        "whether something is written into its clone, which fetching "
                        "resets",
                    ),
                    Field(
                        "error",
                        "string",
                        "why it lists no flow: no or no valid hmz.toml at its root; "
                        "empty for none",
                    ),
                    Field("flows", "list", "the flows it lists"),
                    Field("flows[].id", "string", "the id of the flow"),
                    Field(
                        "flows[].flow",
                        "string",
                        "the name `hmz flowverses install` takes for it",
                    ),
                    Field(
                        "flows[].kind",
                        "string",
                        "`flow` for one the flowverse holds, `ref` for one it "
                        "points at",
                    ),
                    Field("flows[].name", "string", "the name it is shown as"),
                    Field("flows[].description", "string", "one line about it"),
                    Field(
                        "flows[].url",
                        "string",
                        "where it is, without credentials: the ref's URL, or the "
                        "flowverse's",
                    ),
                    Field(
                        "flows[].path",
                        "string",
                        "the folder of the flowverse it is in; empty for a ref to a flow",
                    ),
                    Field(
                        "flows[].installed", "string", "the version installed, or empty"
                    ),
                    Field(
                        "flows[].default",
                        "string",
                        "the version installed when none is named, or empty where one "
                        "must be",
                    ),
                    Field(
                        "flows[].versions",
                        "list",
                        "every version, the `v<semver>` ones newest first and the rest "
                        "after, each `version`, `semver`, `prerelease`, `ref` and "
                        "`commit`",
                    ),
                    Field(
                        "flows[].entries",
                        "list",
                        "its entry points, each `key`, `name` and `description`; "
                        "empty for a ref to a flow whose default version is not fetched yet",
                    ),
                    Field(
                        "skipped",
                        "list",
                        "what it could not list, each `at` and `why`",
                    ),
                ),
                methods=("flowverses.get",),
                see=("flowverses install", "flowverses fetch", "flowverses list"),
                run=_show,
            ),
            Command(
                "add",
                "add a flowverse by where it is",
                args=(
                    Arg(
                        ("url",),
                        "where the flowverse is: `git+URL[@REF][#DIR]`, an https:// "
                        "URL of an archive, or a directory or archive on this machine",
                    ),
                    Arg(
                        ("--name",),
                        "the name to keep the flowverse under; the name its URL "
                        "ends in when not given",
                        metavar="NAME",
                    ),
                ),
                examples=(
                    Example(
                        "hmz flowverses add git+https://github.com/acme/flows",
                        "add the flowverse kept in the GitHub repository `acme/flows`",
                    ),
                    Example(
                        "hmz flowverses add ./team-flows.tar.gz --name team",
                        "add a flowverse from an archive on this machine and keep it "
                        "under the name `team`",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=_CHANGED,
                methods=("flowverses.add",),
                see=("flowverses show", "flowverses install", "flowverses remove"),
                run=_add,
            ),
            Command(
                "fetch",
                "fetch a flowverse again to see its new flows and versions",
                says="Fetches the flowverse again -- a repository pulled, an "
                "archive downloaded -- and asks its refs' repositories "
                "for their tags again, so that `hmz flowverses list` shows "
                "the newer versions. Fetching resets anything written into "
                "a clone.",
                args=(_NAME,),
                examples=(
                    Example(
                        "hmz flowverses fetch official",
                        "fetch the flowverse `official` again",
                    ),
                    Example(
                        "hmz flowverses fetch official --json | jq -r '.updates[].flow'",
                        "fetch `official` and print the flows that now have a newer "
                        "version, with jq",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=_CHANGED,
                methods=("flowverses.fetch",),
                see=("flowverses list", "flowverses install"),
                run=_fetch,
            ),
            Command(
                "remove",
                "remove a flowverse and every flow installed from it",
                says="Removes the ref naming the flowverse and what "
                "was fetched of it, and uninstalls every flow installed "
                "from it. Asks first unless `-y` is given; any answer other than "
                "yes changes nothing and exits with status 1. Refused while an "
                "epic is running.",
                args=(_NAME, YES),
                examples=(
                    Example(
                        "hmz flowverses remove team",
                        "remove the flowverse `team` after confirming",
                    ),
                    Example(
                        "hmz flowverses remove team -y",
                        "remove the flowverse `team` without asking",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=_CHANGED,
                methods=("flowverses.remove",),
                see=("flowverses list", "flowverses uninstall"),
                run=_remove,
            ),
            Command(
                "install",
                "install a flow, or update or switch its version",
                says="Installs the newest `v<semver>` version of a flow that is "
                "not a prerelease, or the version `--version` names: a tag, "
                "or `current` for a flow the flowverse holds. For a flow "
                "already installed this updates it or switches its version. "
                "Refused while an epic is running.",
                args=(
                    Arg(
                        ("flow",),
                        "the flow, as `hmz flowverses show` prints it: bare for the "
                        "official flowverse, `@FLOWVERSE/FLOW` for another",
                    ),
                    Arg(
                        ("--version",),
                        "the version to install; the newest `v<semver>` when not given",
                        metavar="VERSION",
                    ),
                ),
                examples=(
                    Example(
                        "hmz flowverses install ralph_loop",
                        "install the newest version of `ralph_loop`, or update it to "
                        "that version",
                    ),
                    Example(
                        "hmz flowverses install @team/review --version v1.2.0",
                        "install version v1.2.0 of the flow `review` from the "
                        "flowverse `team`",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=_INSTALLED,
                methods=("flowverses.install",),
                see=("flowverses show", "flowverses list", "flows show"),
                run=_install,
            ),
            Command(
                "uninstall",
                "uninstall a flow",
                says="Uninstalls a flow installed from a flowverse. Asks first "
                "unless `-y` is given; any answer other than yes changes nothing "
                "and exits with status 1. Refused while an epic is running.",
                args=(
                    Arg(
                        ("flow",),
                        "the installed flow, as `hmz flowverses list` prints it",
                    ),
                    YES,
                ),
                examples=(
                    Example(
                        "hmz flowverses uninstall ralph_loop",
                        "uninstall the flow `ralph_loop` after confirming",
                    ),
                    Example(
                        "hmz flowverses uninstall @team/review -y",
                        "uninstall the flow `review` of the flowverse `team` without "
                        "asking",
                    ),
                ),
                prints="Prints what was done, in one line.",
                output=_CHANGED,
                methods=("flowverses.uninstall",),
                see=("flowverses list", "flowverses install"),
                run=_uninstall,
            ),
        ),
    ),
)
