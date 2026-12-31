"""What the CLI keeps by itself, with no daemon: its files, an earlier `settings.yaml`, a unit."""

from __future__ import annotations

import os
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli._internal import where
from hmz.cli._internal.migration.records import appended
from hmz.sdk.frontend import settings_from_yaml

if TYPE_CHECKING:
    from collections.abc import Callable

# ------------------------------------------------------- the end of a record that is copied


def test_a_line_is_appended_to_no_record_that_is_not_there(tmp_path: Path) -> None:
    """A record gone meanwhile is not made anew, of that one line and as the umask has it."""
    with pytest.raises(FileNotFoundError):
        appended(tmp_path / "epic.jsonl", {"event": "migrated"})
    assert not list(tmp_path.iterdir())


def test_a_line_is_appended_whole_in_place_of_one_left_half_written(
    tmp_path: Path,
) -> None:
    at = tmp_path / "epic.jsonl"
    at.write_bytes(b'{"a": 1}\n{"ha')
    at.chmod(0o640)
    appended(at, {"b": 2})
    assert at.read_bytes() == b'{"a": 1}\n{"b": 2}\n'
    assert at.stat().st_mode & 0o7777 == 0o640


# ------------------------------------------------------------------ an earlier settings.yaml


def test_a_yaml_file_is_converted_fixed_as_toml_holds_its_keys() -> None:
    # `on` and `123` are keys YAML reads as a boolean and a number, which TOML names a
    # runtime by as text: an `-e` naming either is the runtime saved under it.
    said = settings_from_yaml(
        "runtimes:\n  ssh:\n    on:\n      host: one.example.test\n"
        "    123:\n      host: two.example.test\n"
        "workspaces:\n  /x:\n    flows:\n      build:\n        envs:\n"
        "          one: ssh@on/x\n          two: ssh@123/x\n          host: ssh@gpu/x\n"
    )

    held = tomllib.loads(said)
    assert "runtimes" not in held
    assert held["machines"]["ssh"] == {
        "on": {"host": "one.example.test"},
        "123": {"host": "two.example.test"},
    }
    assert held["workspaces"]["/x"]["flows"]["build"]["envs"] == {
        "one": "ssh@on/x",
        "two": "ssh@123/x",
        "host": "ssh@[gpu]/x",
    }


# ----------------------------------------------------------- where systemd looks for a unit


@pytest.fixture
def shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str | None], list[list[str]]]:
    """Has the user's systemd manager show an environment, or answer that it cannot."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    # The shell's own is not where systemd looks.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))

    def shows(said: str | None) -> list[list[str]]:
        asked: list[list[str]] = []

        def run(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            asked.append(step)
            if said is None:
                return subprocess.CompletedProcess(step, 1, "", "Failed to connect\n")
            return subprocess.CompletedProcess(step, 0, said, "")

        monkeypatch.setattr(subprocess, "run", run)
        return asked

    return shows


def test_a_unit_is_looked_for_where_the_users_manager_has_its_configuration(
    tmp_path: Path, shown: Callable[[str | None], list[list[str]]]
) -> None:
    asked = shown(f"HOME={tmp_path}\nXDG_CONFIG_HOME={tmp_path / 'cfg'}\n")

    assert where.configured() == tmp_path / "cfg"
    assert asked == [["systemctl", "--user", "show-environment"]]


@pytest.mark.parametrize(
    "said",
    [None, "LANG=C.UTF-8\n", "XDG_CONFIG_HOME=cfg\n"],
    ids=["unasked", "unset", "relative"],
)
def test_a_unit_is_in_dot_config_where_the_manager_names_no_absolute_directory(
    tmp_path: Path,
    shown: Callable[[str | None], list[list[str]]],
    said: str | None,
) -> None:
    shown(said)

    assert where.configured() == tmp_path / ".config"


def test_a_unit_is_in_dot_config_where_there_is_no_systemctl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(step[0])

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))
    monkeypatch.setattr(subprocess, "run", missing)

    assert where.configured() == tmp_path / ".config"


def test_a_workspace_of_an_earlier_release_is_known_by_where_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmp = tmp_path.resolve()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp))
    holding = tmp / f"humanize-{os.getuid()}" / "nofolder"

    # As 0.3 made one, in its machine directory, and 0.2 straight in the temporary directory.
    assert where.earlier_folderless(holding / "tmpab12cd34")
    assert where.earlier_folderless(str(tmp / "hmz-ab12_d34"))
    assert not where.earlier_folderless(tmp / "hmz-project")
    # A test's directory of this release, named by its day.
    assert not where.earlier_folderless(tmp / "hmz-20261231")
    assert not where.earlier_folderless(tmp / "deeper" / "hmz-ab12_d34")
    assert not where.earlier_folderless(holding)
    assert not where.earlier_folderless(holding / "one" / "inside")

    assert list(where.legacy_folderless()) == []
    holding.mkdir(parents=True)
    assert list(where.legacy_folderless()) == [holding]
    # Nothing is taken through a link somebody else could have put there.
    holding.rename(tmp / "elsewhere")
    holding.symlink_to(tmp / "elsewhere")
    assert list(where.legacy_folderless()) == []
