"""`hmz env trust` and `hmz env distrust`, asked of a client that is mocked.

protocol/cli/hmz-env.1.scd: *trust*, *distrust*; protocol/daemon/openrpc.json: `folders.trust`,
`folders.distrust`.
"""

from __future__ import annotations

import json
from types import SimpleNamespace as Said
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.sdk
from hmz.cli import main, tree

if TYPE_CHECKING:
    from pathlib import Path

DIGEST = "cd" * 32
FOUND = (".claude/settings.json: hooks.*.*.hooks.*", ".codex/config.toml: mcp_servers")


@pytest.fixture
def folders(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> mock.Mock:
    """The folders family of the client the command reaches, asked from a directory."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    monkeypatch.chdir(tmp_path)
    return client.folders


def _trusted(
    env: str = "", root: str = "/w/project", found: tuple[str, ...] = FOUND
) -> Said:
    answer: dict[str, Any] = {
        "env": env,
        "root": root,
        "digest": DIGEST,
        "found": list(found),
    }
    return Said(env=env, root=root, digest=DIGEST, found=found, answer=answer)


def test_a_folder_of_this_machine_is_trusted_and_what_was_found_is_named(
    folders: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    folders.trust.return_value = _trusted()

    assert main(["env", "trust", "~/project"]) == 0

    # `~` is the daemon's machine's to expand.
    folders.trust.assert_called_once_with("~/project", None)
    assert capsys.readouterr().out.splitlines() == [
        "Trusted /w/project",
        f"  {FOUND[0]}",
        f"  {FOUND[1]}",
    ]


def test_a_path_not_beginning_at_a_root_is_taken_from_the_current_directory(
    folders: mock.Mock, tmp_path: Path
) -> None:
    folders.trust.return_value = _trusted()

    assert main(["env", "trust", "sub/dir", "-q"]) == 0
    folders.trust.assert_called_once_with(str(tmp_path / "sub" / "dir"), None)

    folders.trust.reset_mock()
    assert main(["env", "trust", "/srv/app", "-q"]) == 0
    folders.trust.assert_called_once_with("/srv/app", None)


def test_a_folder_of_another_machine_is_trusted_there(
    folders: mock.Mock, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    folders.trust.return_value = _trusted("ssh@box", "/srv/app", ())

    assert main(["env", "trust", "--env", "ssh@box", "app"]) == 0

    # Even so, a path not beginning `/` or `~` is of the directory it was typed in.
    folders.trust.assert_called_once_with(str(tmp_path / "app"), "ssh@box")
    assert capsys.readouterr().out == "Nothing to trust in /srv/app on ssh@box\n"


def test_a_character_of_control_is_shown_by_its_code(
    folders: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    folders.trust.return_value = _trusted(
        "ssh@b\x9box", "/w/a\x1b[2J\u202e", ("a\x07/.mcp.json: mcpServers.*.command",)
    )

    assert main(["env", "trust", "/w/project"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Trusted /w/a\\x1b[2J\\u202e on ssh@b\\x9box",
        "  a\\x07/.mcp.json: mcpServers.*.command",
    ]


def test_json_prints_what_the_daemon_answered(
    folders: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    folders.trust.return_value = _trusted()

    assert main(["env", "trust", "/w/project", "--json"]) == 0

    said = capsys.readouterr()
    assert said.err == ""
    assert json.loads(said.out) == {
        "env": "",
        "root": "/w/project",
        "digest": DIGEST,
        "found": list(FOUND),
    }


def test_a_trust_is_forgotten(
    folders: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    folders.distrust.return_value = Said(
        env="", root="/w/project", answer={"env": "", "root": "/w/project"}
    )

    assert main(["env", "distrust", "/w/project/src"]) == 0
    folders.distrust.assert_called_once_with("/w/project/src", None)
    assert capsys.readouterr().out == "/w/project is no longer trusted\n"

    assert main(["env", "distrust", "--env", "ssh@box", "~/app", "--json"]) == 0
    folders.distrust.assert_called_with("~/app", "ssh@box")
    assert json.loads(capsys.readouterr().out) == {"env": "", "root": "/w/project"}


def test_a_refusal_ends_with_1_in_the_daemons_words(
    folders: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    folders.trust.side_effect = hmz.sdk.Refused(
        "There is no folder /nowhere.", code=404
    )

    assert main(["env", "trust", "/nowhere"]) == 1
    assert capsys.readouterr().err == "hmz env trust: There is no folder /nowhere.\n"


@pytest.mark.parametrize("command", ["trust", "distrust"])
@pytest.mark.parametrize(
    "option",
    [["-w", "/w"], ["--workspace", "/w"], ["--slot", "chat:1"], ["--chat", "c1"]],
)
def test_neither_takes_a_host(
    folders: mock.Mock, command: str, option: list[str]
) -> None:
    """The page: every form but trust and distrust takes -w, --slot and --chat."""
    with pytest.raises(SystemExit) as unread:
        main(["env", command, "/w", *option])
    assert unread.value.code == 2
    folders.trust.assert_not_called()
    folders.distrust.assert_not_called()
