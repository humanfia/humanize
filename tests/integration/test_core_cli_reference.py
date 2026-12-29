"""The CLI reference says of the declared commands what the commands say of themselves.

The part of `docs/reference/cli.md` between its markers is written by
`tools/cli_reference.py` from the declarations, and is held here to be what that writes now:
a command added or changed without the page is a page that says something untrue.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import TYPE_CHECKING

from hmz import cli
from hmz.cli import tree

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import ModuleType

    import pytest

    from hmz.cli.tree import Command

ROOT = Path(__file__).resolve().parents[2]

#: What a text shows as code: a fenced block, or what stands in backticks.
_CODE = re.compile(r"^ *```.*?^ *```$|`[^`\n]+`", re.MULTILINE | re.DOTALL)

#: `hmz` as it is typed there, and the words after it that may name a command.
_TYPED = re.compile(
    r"(?:^|[`|(] ?|\$ |&& |; )hmz((?: [a-z][a-z._-]*)+)(?![\w:/@=.])", re.MULTILINE
)

#: What a page says of an earlier release, by that release's own names, and what it quotes of
#: the messages of `hmz` that are no command.
_NOT_NOW = {
    "docs/reference/environment.md": {"internal"},
    "docs/reference/daemon.md": {"psk"},
    "docs/user/daemon.md": {"daemon"},
    "docs/user/troubleshooting.md": {"internal"},
}
_QUOTED = {"is", "could"}

#: An option as a help names it: in backticks, with what it takes where it takes something.
_OPTION = re.compile(r"`(--[a-z][a-z-]*)(?: [A-Z][A-Z.]*)?`")


def _script() -> ModuleType:
    at = ROOT / "tools" / "cli_reference.py"
    spec = importlib.util.spec_from_file_location("cli_reference", at)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_reference_is_what_the_declarations_write_now() -> None:
    script = _script()

    assert script.PAGE.read_text(encoding="utf-8") == script.written(), (
        "docs/reference/cli.md is stale: run `uv run python tools/cli_reference.py`"
    )
    assert script.main(["--check"]) == 0


def test_every_command_is_listed_and_every_declared_one_has_a_section() -> None:
    script = _script()

    listing = script.listing()
    for name in cli.summaries():
        assert f"| `{name}` |" in listing, name
    section = script.section()

    def leaves(path: tuple[str, ...], command: Command) -> Iterator[str]:
        if not command.commands:
            yield " ".join(path)
        for one in command.commands:
            yield from leaves((*path, one.name), one)

    for name, command in tree.commands().items():
        assert f"## hmz {name}\n" in section
        # A command under a group, however deep, has a section of its own.
        for leaf in leaves((name,), command):
            if command.commands:
                assert f"### hmz {leaf}\n" in section, leaf
    # What a table would take for a column, or a page for a tag, is written so it is not.
    assert "`string\\|null`" in section


def test_a_stale_page_is_said_and_left_alone_under_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script()
    page = tmp_path / "docs" / "cli.md"
    page.parent.mkdir()
    stale = (
        f"before\n{script.LISTED[0]}\nold\n{script.LISTED[1]}\nbetween\n"
        f"{script.DECLARED[0]}\n{script.DECLARED[1]}\nafter\n"
    )
    page.write_text(stale, encoding="utf-8")
    monkeypatch.setattr(script, "PAGE", page)
    monkeypatch.setattr(script, "ROOT", tmp_path)

    assert script.main(["--check"]) == 1
    assert "is stale" in capsys.readouterr().err
    assert page.read_text(encoding="utf-8") == stale

    assert script.main([]) == 0
    written = page.read_text(encoding="utf-8")
    assert written.startswith(f"before\n{script.LISTED[0]}\n\n| About | Command |")
    assert "\nbetween\n" in written
    assert written.endswith(f"{script.DECLARED[1]}\nafter\n")
    assert "old" not in written.split("between")[0].split("| About")[0]
    assert script.main(["--check"]) == 0


def _unknown(said: str) -> Iterator[str]:
    """Every command a text names as typed that there is none of."""
    there = cli.summaries()
    declared = tree.commands()
    for typed in _TYPED.findall("\n".join(_CODE.findall(said))):
        name, *rest = typed.split()
        if name in _QUOTED:
            continue
        if name not in there:
            yield f"hmz {name}"
            continue
        path, here = [name], declared.get(name)
        # `run` takes a flow's line as well, whose task may be any word.
        while rest and here is not None and here.commands and name != "help":
            under = {one.name: one for one in here.commands}
            if rest[0] not in under:
                yield f"hmz {' '.join(path)} {rest[0]}"
                break
            path.append(rest[0])
            here = under[rest.pop(0)]


def test_no_help_of_a_command_names_one_that_is_not_there() -> None:
    named = {
        gone: said
        for command in tree.commands().values()
        for said in command.texts()
        for gone in _unknown(said)
    }

    assert named == {}


def test_no_help_of_a_command_names_an_option_there_is_none_of() -> None:
    def options(command: Command) -> Iterator[str]:
        yield from (name for arg in command.args for name in arg.flags)
        for under in command.commands:
            yield from options(under)

    declared = tree.commands().values()
    there = {name for command in declared for name in options(command)}
    there |= {name for arg in tree.COMMON for name in arg.flags}
    named = {
        gone: said
        for command in declared
        for said in command.texts()
        for gone in _OPTION.findall(said)
        if gone not in there
    }

    assert named == {}


def test_no_page_names_a_command_that_is_not_there() -> None:
    named: dict[str, set[str]] = {}
    for page in [*(ROOT / "docs").rglob("*.md"), ROOT / "README.md"]:
        if "node_modules" in page.parts:
            continue
        at = page.relative_to(ROOT).as_posix()
        gone = {
            one
            for one in _unknown(page.read_text(encoding="utf-8"))
            if one.split()[1] not in _NOT_NOW.get(at, set())
        }
        if gone:
            named[at] = gone

    assert named == {}
