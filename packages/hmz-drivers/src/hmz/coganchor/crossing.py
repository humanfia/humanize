"""A project's own configuration that would act on a machine that is not its own.

A project's settings can make a CLI run hooks, spawn MCP servers, ask a helper for a key,
load plugins or set its own environment. Even a hook that only sends a request does so from
the CLI's machine, which may be here or a third machine when the work is elsewhere.

Before starting a CLI apart from its work, check the project's files on the work's machine.
Each CLI's :attr:`~hmz.coganchor.backends.Profile.launchers` says which settings to refuse.
"""

from __future__ import annotations

import errno
import json
import os
import re
import tomllib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from hmz.coganchor.anchor import AnchorConfig
    from hmz.coganchor.backends import Launcher

__all__ = ["apart", "found", "held", "refuse"]

#: What a read that found nothing to read says.
_ABSENT = (errno.ENOENT, errno.ENOTDIR, errno.EISDIR)

#: Keys whose presence alone turns something on, a table with nothing in it included.
_TURNS_ON = ("formatter", "lsp")

#: What opencode and mimocode fill in where the text of a JSON file has it, before they read it.
_FILLED = re.compile(r"\{(?:env|file):")
#: One of them, no escape being in front of it, and whether it ends.
_WHOLE = re.compile(r"(?<!\\)\{(?:env|file):[^}]*+(?P<ends>\})?")
#: What is left of a string, each whole one being a NUL, that could still be filled in.
_LEFT = re.compile(r"\{(?:(?:e(?:nv?)?|f(?:i(?:le?)?)?)?\0|(?:env|file):)")
#: What only some take for the end of a line: in a comment of JSON, and in YAML.
_TORN = re.compile(r"\r(?!\n)|[\u2028\u2029]")
_TORN_YAML = re.compile(r"\r(?!\n)|[\x85\u2028\u2029]")
#: The strings and comments of a JSON text: a string that is a value as `value`, and as `torn`
#: what only some end a comment at.
_LEXEME = re.compile(
    r"""
    (?P<string>"(?:[^"\\]|\\.)*+"|'(?:[^'\\]|\\.)*+')
    (?P<value>(?=(?:\s|//[^\n]*+|/\*.*?\*/)*+(?:[,\]}]|\Z)))?
    |//(?:[^\n\r\u2028\u2029]|\r(?=\n))*+(?P<torn>[\r\u2028\u2029])?
    |/\*.*?\*/
    """,
    re.DOTALL | re.VERBOSE,
)


def apart(config: AnchorConfig) -> bool:
    """Whether a CLI whose turns land where `config` says runs on another machine than they do.

    Not for a native turn, the CLI being the target's own; nor for a harness put on the
    target itself. For every other: a supervised turn's CLI is here, the work there, and a
    harness put on a third machine is on neither.

    Args:
      config: Where the turns land, and where their harness runs.

    Returns:
      Whether the two are two machines.
    """
    from hmz.coganchor.anchor import elsewhere, harnessed
    from hmz.coganchor.transport import Target

    if config.native:
        return False
    if not elsewhere(config):
        return True
    return harnessed(config.harness, config.target) != Target.parse(config.target)


def held(
    launchers: Sequence[Launcher], read: Callable[[str], bytes | None]
) -> list[str]:
    """Which project settings could act on the CLI's machine, read from the project's files.

    Args:
      launchers: Project files and keys from the CLI's profile.
      read: The content of one of those files by its path relative to the project, or None
        where there is no such file -- or, for a path ending in `/`, anything but None where
        that directory holds something. ValueError for one that is there and cannot be
        read.

    Returns:
      Matching files and keys in profile order, including files whose settings cannot be
      checked because they cannot be read or parsed.
    """
    said: list[str] = []
    for launcher in launchers:
        try:
            content = read(launcher.path)
        except ValueError:
            said.append(f"{launcher.path} (unreadable)")
            continue
        if content is None:
            continue
        if not launcher.keys:
            said.append(launcher.path)
            continue
        try:
            parsed = _parsed(launcher.path, content)
        except ValueError:
            said.append(f"{launcher.path} (unreadable)")
            continue
        said.extend(
            f"{launcher.path}: {key}" for key in launcher.keys if _holds(parsed, key)
        )
    return said


def found(
    config: AnchorConfig, launchers: Sequence[Launcher], cwd: str | None
) -> list[str]:
    """Which project settings could act on the CLI's machine, read from the work's machine.

    Looked for in the directory a session works in and in every one above it up to the
    workspace, which is where the CLIs that walk up for their project's settings stop.

    Args:
      config: Where the work lands.
      launchers: Project files and keys from the CLI's profile.
      cwd: The directory the session works in, as the target names it, or None for the
        workspace.

    Returns:
      Each directory's findings, in words, the directory named where it is not the
      workspace.

    Raises:
      ValueError: If the target cannot be read.
      OSError: If it cannot be reached.
    """
    if not launchers:
        return []
    from hmz.coganchor.opened import Opened, TargetError

    said: list[str] = []
    opened, workspace = Opened.at(config)
    where = os.path.abspath(cwd) if cwd is not None else workspace  # noqa: PTH100
    with opened:

        def read(path: str) -> bytes | None:
            try:
                if path.endswith("/"):
                    # A directory of programs, which is there when anything is in it.
                    return b"" if opened.listdir(path.rstrip("/")) else None
                return opened.read(path)
            except TargetError as why:
                # The target answered, and said why: nothing there, or something there
                # nobody here may read -- which may say anything, and is taken to.
                if why.errno in _ABSENT:
                    return None
                raise ValueError(why.strerror) from why

        for directory in _upward(where, workspace):
            named = os.path.relpath(directory, workspace)
            said.extend(
                one if named == "." else f"{named}/{one}"
                for one in held(
                    launchers,
                    lambda path, at=directory: read(os.path.join(at, path)),  # noqa: PTH118
                )
            )
    return said


def refuse(
    config: AnchorConfig, launchers: Sequence[Launcher], cwd: str | None, cli: str
) -> None:
    """Refuses project settings that could act on the CLI's machine apart from the work.

    Args:
      config: Where the session's turns land, and where their harness runs.
      launchers: Which project files and settings to check for this CLI.
      cwd: The directory it works in, as the target names it, or None for the workspace.
      cli: What the CLI is called, for the refusal.

    Raises:
      NotImplementedError: If the CLI runs apart from the work and such settings are found.
      ValueError: If the target cannot be read.
      OSError: If it cannot be reached.
    """
    if not apart(config):
        return
    said = found(config, launchers, cwd)
    if said:
        raise NotImplementedError(
            f"{cli} runs on a different machine from its work on {config.target}. "
            f"These project settings could act on {cli}'s machine ({'; '.join(said)}). "
            f"Run {cli} natively on {config.target} or remove those settings"
        )


def _upward(where: str, workspace: str) -> list[str]:
    """`where` and every directory above it up to `workspace`; none outside it."""
    # By whole components, which holds every directory under a workspace of `/` and reads a
    # leading `//` as `/`, as the target does; spelled from the workspace, as it was exported.
    below = os.path.relpath(where, workspace)
    if below == os.pardir or below.startswith(os.pardir + os.sep):
        return []
    parts = [] if below == os.curdir else below.split(os.sep)  # noqa: PTH206
    return [
        os.path.join(workspace, *parts[:depth])  # noqa: PTH118
        for depth in range(len(parts), -1, -1)
    ]


def _parsed(path: str, content: bytes) -> Any:
    """A configuration file's content, as its kind is read.

    Raises:
      ValueError: If it is not that kind, or a CLI could read it as saying something else.
    """
    if path.endswith(".toml"):
        return tomllib.loads(content.decode())
    if path.endswith((".yml", ".yaml")):
        import yaml

        text = content.decode()
        if _TORN_YAML.search(text):
            raise ValueError("Its lines end in more than one way.")
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as why:
            raise ValueError(str(why)) from why
    text = content.decode()
    # Plain JSON first, which most of them are: json5 takes many seconds over a file as large
    # as Claude Code's `.claude.json` grows.
    try:
        parsed = json.loads(text)
    except ValueError:
        # JSON with comments and trailing commas, as most of these CLIs read their JSON: a file
        # one of them reads that this could not would be one whose hooks went unseen.
        import json5

        parsed = json5.loads(text)
    if not _alike(text):
        raise ValueError("It can be read in more than one way.")
    return parsed


def _alike(text: str) -> bool:
    """Whether a text, which is JSON, says the same to a CLI that fills it in or ends its lines so.

    What is filled in has to be whole within a string that is a value, and leave nothing there
    that could be filled in after it. In double quotes, which alone a file's text is escaped for.
    """
    filled = len(_FILLED.findall(text))
    if not filled and not _TORN.search(text):
        return True
    for one in _LEXEME.finditer(text):
        if one["torn"] is not None:
            return False
        string = one["string"]
        if filled and one["value"] is not None and string.startswith('"'):
            left = _WHOLE.sub(lambda one: "\0" if one["ends"] else one[0], string)
            if _LEFT.search(left):
                return False
            filled -= len(_FILLED.findall(string))
    return not filled


def _holds(parsed: object, key: str) -> bool:
    """Whether a parsed file holds something at a dotted key path, in whatever case."""
    level = [parsed]
    # As Go reads JSON, and only ever more than a CLI that tells the cases apart.
    for part in key.casefold().split("."):
        deeper: list[object] = []
        for one in level:
            if isinstance(one, dict):
                table: dict[str, object] = one  # pyright: ignore[reportUnknownVariableType]
                if part == "*":
                    deeper.extend(table.values())
                else:
                    deeper.extend(
                        said
                        for name, said in table.items()
                        if str(name).casefold() == part
                    )
            elif isinstance(one, list) and part == "*":
                deeper.extend(one)  # pyright: ignore[reportUnknownArgumentType]
        level = deeper
    return any(_something(one) or (key in _TURNS_ON and one == {}) for one in level)


def _something(value: object) -> bool:
    """Whether a setting says anything: not null or false, nor an empty string, table or list."""
    if value is None or value is False:
        return False
    if isinstance(value, (str, list, dict)):
        return bool(value)  # pyright: ignore[reportUnknownArgumentType]
    return True
