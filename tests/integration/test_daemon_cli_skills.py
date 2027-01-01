"""`hmz skill`, for real: the skill written into a home, and read as a harness reads it.

Where each harness reads its skills is asked of this machine's daemon (`harnesses.skills`),
stood in by a daemon of this process; the files are written by the command itself.
"""

from __future__ import annotations

import json
import re
from importlib.metadata import version
from pathlib import Path

import pytest
import yaml

from hmz import cli
from hmz.cli import tree
from hmz.sdk.client import Client

pytestmark = [pytest.mark.timeout(60), pytest.mark.usefixtures("daemon")]


def test_the_daemon_says_where_each_harness_reads_its_skills() -> None:
    with Client.local(kind="cli") as client:
        found = {one.name: one for one in client.harnesses.skills()}
        said = client.call("harnesses.skills")

    claude = found["claude"]
    assert "claude" in claude.aliases
    assert claude.folders[0] == str(Path.home() / ".claude" / "skills")
    # Not installed in the suite's home, and a harness with no folder is listed too.
    assert claude.installed is False
    assert any(not one.folders for one in found.values())
    assert [one["harness"] for one in said["harnesses"]] == list(found)


def test_the_skill_added_for_claude_is_one_claude_would_load(
    capsys: pytest.CaptureFixture[str],
) -> None:
    card = Path.home() / ".claude" / "skills" / "hmz" / "SKILL.md"

    assert cli.main(["skill", "add", "--for", "claude", "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == {
        "version": version("hmz"),
        "written": [{"harness": "claude", "path": str(card), "changed": True}],
    }
    # As Claude Code finds one: a folder of its name, whose SKILL.md says what it is for.
    _, head, _ = card.read_text("utf-8").split("---\n", 2)
    said = yaml.safe_load(head)
    assert said["name"] == card.parent.name == "hmz"
    assert said["description"].startswith(
        "Works with Humanize through the hmz command line"
    )
    # What it tells an agent to type is what there is to type: every line of it is read.
    listed = re.findall(
        r"^ *- `hmz ([a-z][a-z_.-]*(?: [a-z][a-z_.-]*)*)",
        card.read_text("utf-8"),
        re.MULTILINE,
    )
    assert "skill add" in [one.strip() for one in listed]
    for line in listed:
        with pytest.raises(SystemExit) as raised:
            tree.runs([*line.split(), "--help"])
        assert raised.value.code == 0
    capsys.readouterr()

    assert cli.main(["skill", "list", "--for", "claude", "--json"]) == 0
    (one,) = json.loads(capsys.readouterr().out)["harnesses"]
    assert (one["state"], one["version"]) == ("current", version("hmz"))
    assert one["installed"] is False

    assert cli.main(["skill", "rm", "--yes"]) == 0
    assert capsys.readouterr().out == f"Removed: {card}\n"
    assert not card.parent.exists()


def test_adding_where_no_harness_is_installed_is_refused_and_writes_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["skill", "add"]) == 1

    assert capsys.readouterr().err == (
        "hmz skill add: No harness is installed here. Name a harness with `--for` or "
        "a folder with `--dir`.\n"
    )
    assert list(Path.home().iterdir()) == []
