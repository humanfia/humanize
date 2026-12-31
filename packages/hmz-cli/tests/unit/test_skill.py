"""`hmz skill`: the skill written from the commands, into the folders a harness reads."""

from __future__ import annotations

import importlib.metadata
import io
import json
import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest
import yaml

from hmz.cli import main, tree
from hmz.cli.tree import Command, Example
from hmz.sdk.client import Client

if TYPE_CHECKING:
    from pathlib import Path

SKILLS = tree.commands()["skill"]


def _released(monkeypatch: pytest.MonkeyPatch, number: str) -> None:
    """The installed metadata saying this is hmz `number`, and anything else as it is."""
    real = importlib.metadata.version

    def version(name: str) -> str:
        return number if name == "hmz" else real(name)

    monkeypatch.setattr(importlib.metadata, "version", version)


def _harness(name: str, *folders: Path, installed: bool = False) -> Any:
    aliases, held = (name, f"{name}-code"), tuple(map(str, folders))
    return SimpleNamespace(
        name=name, aliases=aliases, installed=installed, folders=held
    )


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """This machine's daemon, as `hmz skill` reaches it: what `Client.local` hands out."""
    client = mock.Mock()
    monkeypatch.setattr(Client, "local", mock.Mock(return_value=client))
    return client


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daemon: mock.Mock) -> Path:
    """A home with four harnesses known and two of them installed."""
    at = tmp_path / "home"
    at.mkdir()
    monkeypatch.setenv("HOME", str(at))
    daemon.harnesses.skills.return_value = [
        _harness("claude", at / ".claude/skills", installed=True),
        _harness("codex", at / ".codex/skills", at / ".agents/skills"),
        _harness(
            "opencode",
            at / ".config/opencode/skills",
            at / ".agents/skills",
            installed=True,
        ),
        _harness("litellm"),
    ]
    _released(monkeypatch, "1.2.3")
    return at


def _front(card: Path) -> dict[str, Any]:
    _, block, _ = card.read_text(encoding="utf-8").split("---\n", 2)
    return yaml.safe_load(block)


def _said(capsys: pytest.CaptureFixture[str]) -> Any:
    return json.loads(capsys.readouterr().out)


def test_the_skill_is_written_for_each_installed_harness(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claude = home / ".claude/skills/hmz/SKILL.md"
    opencode = home / ".config/opencode/skills/hmz/SKILL.md"

    assert main(["skill", "add"]) == 0

    assert capsys.readouterr().out == (
        f"Installed for claude: {claude}\nInstalled for opencode: {opencode}\n"
    )
    assert not (home / ".codex").exists()
    front = _front(claude)
    assert "hmz" in front.pop("description")
    assert front == {
        "name": "hmz",
        "metadata": {"written-by": "hmz skills add", "hmz-version": "1.2.3"},
    }
    assert claude.read_text(encoding="utf-8") == opencode.read_text(encoding="utf-8")

    assert main(["skill", "add", "--json"]) == 0
    assert _said(capsys) == {
        "version": "1.2.3",
        "written": [
            {"harness": "claude", "path": str(claude), "changed": False},
            {"harness": "opencode", "path": str(opencode), "changed": False},
        ],
    }


def test_a_card_written_is_read_by_whom_the_users_new_files_are(home: Path) -> None:
    """And one there already keeps the mode it has."""
    claude = home / ".claude/skills/hmz/SKILL.md"
    was = os.umask(0o027)
    try:
        assert main(["skill", "add"]) == 0
        assert claude.stat().st_mode & 0o777 == 0o640
        claude.chmod(0o600)
        claude.write_text(claude.read_text().replace("1.2.3", "1.2.2"))
        assert main(["skill", "add"]) == 0
    finally:
        os.umask(was)
    assert "1.2.3" in claude.read_text()
    assert claude.stat().st_mode & 0o777 == 0o600


def test_the_skill_is_written_for_a_harness_named_and_into_a_folder_given(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shared = home / ".agents/skills"
    argv = ["skill", "add", "--for", "codex-code", "--dir", str(shared), "--json"]

    assert main(argv) == 0

    assert _said(capsys)["written"] == [
        {
            "harness": "codex",
            "path": str(home / ".codex/skills/hmz/SKILL.md"),
            "changed": True,
        },
        {"harness": None, "path": str(shared / "hmz/SKILL.md"), "changed": True},
    ]
    assert not (home / ".claude").exists()


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (
            ["--for", "nobody"],
            "There is no harness named nobody. `hmz skill list` prints the names.",
        ),
        (
            ["--for", "litellm"],
            (
                "The harness litellm loads no skills from a folder of its own. "
                "Give a folder with `--dir`."
            ),
        ),
    ],
)
def test_a_harness_with_nowhere_to_write_is_refused(
    home: Path, argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["skill", "add", *argv]) == 1

    assert capsys.readouterr().err == f"hmz skill add: {message}\n"
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("verb", ["add", "list", "rm"])
def test_a_folder_named_by_nothing_is_no_folder(
    home: Path, verb: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["skill", verb, "--dir", ""])

    assert raised.value.code == tree.UNREAD
    assert "--dir" in capsys.readouterr().err
    assert list(home.iterdir()) == []


def test_a_folder_reached_by_two_names_is_written_once(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / ".agents").mkdir()
    (home / ".agents/skills").symlink_to(home / ".codex/skills")
    argv = ["--for", "codex", "--dir", str(home / ".agents/skills"), "--json"]

    assert main(["skill", "add", *argv]) == 0
    (written,) = _said(capsys)["written"]
    assert written["harness"] == "codex"

    assert main(["skill", "rm", "--yes", *argv]) == 0
    assert len(_said(capsys)["removed"]) == 1


def test_adding_with_no_harness_installed_is_refused(
    home: Path, daemon: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    daemon.harnesses.skills.return_value = [
        SimpleNamespace(**{**vars(one), "installed": False})
        for one in daemon.harnesses.skills.return_value
    ]

    assert main(["skill", "add", "--json"]) == 1

    assert _said(capsys) == {
        "error": {
            "code": 0,
            "message": "No harness is installed here. Name a harness with `--for` or "
            "a folder with `--dir`.",
        }
    }
    assert list(home.iterdir()) == []


def test_a_skill_hmz_did_not_write_is_neither_replaced_nor_removed(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    theirs = home / ".config/opencode/skills/hmz"
    theirs.mkdir(parents=True)
    (theirs / "SKILL.md").write_text("---\nname: hmz\n---\nmine\n", encoding="utf-8")
    refusal = (
        f"{theirs} holds a skill named hmz that hmz did not write, so it was left as "
        "it is.\n"
    )

    assert main(["skill", "add"]) == 1
    assert capsys.readouterr().err == f"hmz skill add: {refusal}"
    # Refused before anything was written, the harness before it included.
    assert not (home / ".claude").exists()

    assert main(["skill", "rm", "--for", "opencode", "--yes"]) == 1
    assert capsys.readouterr().err == f"hmz skill rm: {refusal}"

    # Unnamed, it is not hmz's to remove, and nothing is.
    assert main(["skill", "rm", "--yes"]) == 0
    assert capsys.readouterr().out == "No hmz skill is installed.\n"
    assert (theirs / "SKILL.md").read_text(encoding="utf-8").endswith("mine\n")


def test_the_list_says_where_each_harness_reads_and_what_is_there(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["skill", "add", "--for", "claude", "--for", "codex"]) == 0
    foreign = home / ".config/opencode/skills/hmz"
    foreign.mkdir(parents=True)
    (foreign / "notes.txt").write_text("mine", encoding="utf-8")
    _released(monkeypatch, "1.3.0")
    assert main(["skill", "add", "--for", "claude"]) == 0
    capsys.readouterr()

    assert main(["skill", "list", "--json"]) == 0

    assert _said(capsys) == {
        "version": "1.3.0",
        "harnesses": [
            {
                "harness": "claude",
                "installed": True,
                "directory": str(home / ".claude/skills"),
                "path": str(home / ".claude/skills/hmz/SKILL.md"),
                "state": "current",
                "version": "1.3.0",
            },
            {
                "harness": "codex",
                "installed": False,
                "directory": str(home / ".codex/skills"),
                "path": str(home / ".codex/skills/hmz/SKILL.md"),
                "state": "older",
                "version": "1.2.3",
            },
            {
                "harness": "opencode",
                "installed": True,
                "directory": str(home / ".config/opencode/skills"),
                "path": str(foreign / "SKILL.md"),
                "state": "foreign",
                "version": None,
            },
        ],
    }

    assert main(["skill", "list", "--dir", str(home / "none")]) == 0
    assert capsys.readouterr().out == f"-  {home / 'none'}  Not installed\n"

    # A harness named twice, by whichever of its names, is one harness.
    assert main(["skill", "list", "--for", "codex", "--for", "codex-code"]) == 0
    assert capsys.readouterr().out.count("\n") == 1

    assert main(["skill", "list"]) == 0
    assert capsys.readouterr().out == (
        f"claude                 {home / '.claude/skills'}           Current\n"
        f"codex (not installed)  {home / '.codex/skills'}            Older\n"
        f"opencode               {home / '.config/opencode/skills'}  Not written by hmz\n"
    )

    # A folder harnesses share is listed once the skill is in it, and is nobody's own.
    shared = home / ".agents/skills"
    assert main(["skill", "add", "--dir", str(shared)]) == 0
    capsys.readouterr()
    assert main(["skill", "list"]) == 0
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.split() == ["-", str(shared), "Current"]
    assert main(["skill", "rm", "--yes", "--json"]) == 0
    removed = _said(capsys)["removed"]
    assert {"harness": None, "path": str(shared / "hmz/SKILL.md")} in removed


def test_removing_takes_what_add_wrote_and_leaves_what_is_beside_it(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["skill", "add", "--for", "claude", "--for", "codex"]) == 0
    claude = home / ".claude/skills/hmz"
    codex = home / ".codex/skills/hmz"
    (codex / "notes.txt").write_text("mine", encoding="utf-8")
    capsys.readouterr()

    assert main(["skill", "rm", "--yes", "--json"]) == 0

    assert _said(capsys) == {
        "removed": [
            {"harness": "claude", "path": str(claude / "SKILL.md")},
            {"harness": "codex", "path": str(codex / "SKILL.md")},
        ]
    }
    assert not claude.exists()
    assert (home / ".claude/skills").is_dir()
    assert [one.name for one in codex.iterdir()] == ["notes.txt"]


class _Terminal(io.StringIO):
    """What somebody at a terminal types."""

    def isatty(self) -> bool:
        return True


def test_removing_asks_first(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["skill", "add", "--for", "claude", "--for", "codex"]) == 0
    claude = home / ".claude/skills/hmz"
    codex = home / ".codex/skills/hmz"
    capsys.readouterr()

    # Nobody to ask, and a document to answer with, are both nobody asked.
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["skill", "rm"]) == 1
    assert capsys.readouterr().err == (
        "hmz skill rm: Nobody is at a terminal to ask; run it again with `-y`.\n"
    )
    monkeypatch.setattr("sys.stdin", _Terminal("n\ny\n"))
    assert main(["skill", "rm", "--json"]) == 1
    assert _said(capsys)["error"]["message"].startswith("Nobody is at a terminal")
    assert claude.exists()

    assert main(["skill", "rm"]) == 0

    said = capsys.readouterr()
    assert said.err == f"Remove {claude}? [y/N] Remove {codex}? [y/N] "
    assert said.out == f"Removed: {codex / 'SKILL.md'}\n"
    assert claude.exists()
    assert not codex.exists()


def _fake(name: str, methods: tuple[str, ...], line: str = "") -> Command:
    return Command(
        name,
        "Open",
        examples=(Example(line, "Search"),) if line else (),
        methods=methods,
        run=lambda _: None,
    )


@pytest.mark.usefixtures("home")
def test_the_skill_says_what_the_commands_declare(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    chat = Command(
        "chat",
        "Back",
        commands=(
            # One that calls the method too, which the command made for it comes before.
            _fake("peek", ("chat.list", "chat.get"), "hmz chat peek"),
            _fake("new", ("chat.start",), "hmz chat new hello"),
            _fake("show", ("chat.get",)),
        ),
    )
    epic = Command("epic", "Close", commands=(_fake("list", ("runs.list",)),))
    held = {"chat": chat, "epic": epic, "help": _fake("help", ()), "skill": SKILLS}
    monkeypatch.setattr(tree, "commands", lambda: held)

    assert main(["skill", "show"]) == 0

    text = capsys.readouterr().out
    assert text.startswith("---\nname: hmz\ndescription: ")
    assert "- `hmz help --json`: " in text
    assert (
        "- `hmz chat COMMAND ...`: Back\n"
        "  - `hmz chat peek`: Open\n"
        "  - `hmz chat new`: Open\n"
        "  - `hmz chat show`: Open\n"
        "- `hmz epic COMMAND ...`: Close\n"
        "  - `hmz epic list`: Open\n"
        "- `hmz help`: Open\n"
        "- `hmz skill COMMAND ...`: "
    ) in text
    assert "  - `2`: the command line could not be read\n" in text
    assert text.count("`--target`, never exit with status 3") == 1
    assert (
        "when they refuse: `hmz skill add`, `hmz skill list`, `hmz skill rm`, "
        "`hmz skill show`\n"
    ) in text
    # A job is written where there is a command for each of its steps, and only there.
    assert text.endswith(
        "## Common sequences\n"
        "\n"
        "Each step is a line as the command's own help gives it; replace its values "
        "with your own.\n"
        "\n"
        "### Start a chat and read the answer\n"
        "\n"
        "1. `hmz chat new hello`: Search\n"
        "2. `hmz chat show`: Open\n"
    )
    assert "List the runs" not in text

    monkeypatch.setattr(tree, "commands", lambda: {"skill": SKILLS})
    assert main(["skill", "show"]) == 0
    text = capsys.readouterr().out
    assert "hmz help --json" not in text
    assert "Common sequences" not in text


def test_a_skill_too_long_for_one_file_keeps_its_commands_beside_it(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    many = Command(
        "many", "Back", commands=tuple(_fake(f"n{at}", ()) for at in range(600))
    )
    monkeypatch.setattr(tree, "commands", lambda: {"many": many, "skill": SKILLS})

    assert main(["skill", "show", "--json"]) == 0

    card, reference = _said(capsys)["files"]
    assert (card["name"], reference["name"]) == ("SKILL.md", "reference.md")
    assert card["text"].count("\n") < 100
    assert "[reference.md](reference.md)" in card["text"]
    assert "- `hmz many COMMAND ...`: Back\n" in card["text"]
    assert "hmz many n599" not in card["text"]
    assert "  - `hmz many n599`: Open\n" in reference["text"]

    assert main(["skill", "add", "--for", "claude"]) == 0
    skill = home / ".claude/skills/hmz"
    assert sorted(one.name for one in skill.iterdir()) == ["SKILL.md", "reference.md"]

    # Written again by an hmz of fewer commands, it is one file again; and removed whole.
    monkeypatch.setattr(tree, "commands", lambda: {"skill": SKILLS})
    assert main(["skill", "add", "--for", "claude"]) == 0
    assert [one.name for one in skill.iterdir()] == ["SKILL.md"]
    (skill / "reference.md").write_text("old", encoding="utf-8")
    assert main(["skill", "rm", "--for", "claude", "-y"]) == 0
    assert not skill.exists()


def test_a_folder_given_alone_asks_no_daemon(
    home: Path, daemon: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = home / "skills"

    assert main(["skill", "add", "--dir", str(folder)]) == 0

    assert capsys.readouterr().out == f"Installed: {folder / 'hmz/SKILL.md'}\n"
    daemon.harnesses.skills.assert_not_called()


def test_a_daemon_not_reached_is_a_refusal(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gone = mock.Mock(side_effect=ConnectionRefusedError("refused"))
    monkeypatch.setattr(Client, "local", gone)

    assert main(["skill", "list", "--json"]) == 1

    assert _said(capsys) == {
        "error": {"code": 503, "message": "the daemon cannot be reached: refused"}
    }
    gone.assert_called_once_with(kind="cli")
