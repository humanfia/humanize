"""Where `coganchor` is found, and the line that does what an internal command does."""

from __future__ import annotations

import hashlib
import platform
from pathlib import Path

import pytest

from hmz.coganchor import binary
from tests.support.homes import setting


@pytest.mark.parametrize(
    ("system", "machine", "where"),
    [
        ("Linux", "x86_64", "linux-x86_64"),
        ("linux", "aarch64", "linux-aarch64"),
        ("Darwin", "arm64", "darwin-aarch64"),
        ("Darwin", "x86_64", "darwin-x86_64"),
        ("Linux", "AMD64", "linux-x86_64"),
        ("Linux", "riscv64", None),
        ("FreeBSD", "amd64", None),
    ],
)
def test_names_the_build_for_a_machine(
    system: str, machine: str, where: str | None
) -> None:
    assert binary.named(system, machine) == where


def test_the_variable_chooses_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = tmp_path / "coganchor"
    program.write_text("")
    setting(binary.VARIABLE, value=str(program))
    assert binary.chosen() == program
    assert binary.found() == program


def test_the_variable_naming_nothing_chooses_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting(binary.VARIABLE, value=str(tmp_path / "absent"))
    assert binary.chosen() is None
    setting(binary.VARIABLE, value="~nosuchuser/coganchor")
    assert binary.chosen() is None
    setting(binary.VARIABLE, value="  ")
    assert binary.chosen() is None
    setting(binary.VARIABLE, value="")
    assert binary.chosen() is None


def test_the_variable_naming_what_nobody_may_look_for_chooses_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python 3.13's `Path` raises there, where later ones say that nothing is."""

    def refuses(at: Path) -> bool:
        raise PermissionError(13, "Permission denied", str(at))

    setting(binary.VARIABLE, value=str(tmp_path / "shut" / "coganchor"))
    monkeypatch.setattr(Path, "is_file", refuses)
    assert binary.chosen() is None


@pytest.mark.parametrize(
    ("command", "argv", "line"),
    [
        (
            "fence",
            ["--policy={}", "--", "ls"],
            ["internal", "fence", "--policy={}", "--", "ls"],
        ),
    ],
)
def test_translates_internal_commands(
    command: str, argv: list[str], line: list[str]
) -> None:
    assert binary.translated(command, argv) == line


@pytest.mark.parametrize("command", ["hook", "anchor", "cred"])
def test_refuses_a_command_it_does_not_run(command: str) -> None:
    with pytest.raises(ValueError, match=command):
        binary.translated(command, [])


@pytest.fixture
def built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A build the variable names, on a machine that is Linux on x86-64."""
    program = tmp_path / "coganchor"
    program.write_bytes(b"\x7fELF built")
    setting(binary.VARIABLE, value=str(program))
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    return program


def test_without_the_variable_a_checkouts_own_build_is_found(
    built: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting(binary.VARIABLE, value="")
    target = Path(binary.__file__).resolve().parents[5] / "target"
    builds = (target / "release/coganchor", target / "debug/coganchor")

    assert binary.found() == next((one for one in builds if one.is_file()), None)
    assert binary.found() != built


def test_here_is_the_build(built: Path) -> None:
    assert binary.here() == built
    assert binary.shelf().name == "bin"


def test_here_without_a_build_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(binary, "found", lambda: None)
    with pytest.raises(FileNotFoundError, match="no coganchor is built"):
        binary.here()


def test_a_machine_is_shipped_the_build_the_install_carries_for_it(
    built: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    other = tmp_path / "linux-aarch64"

    def packaged(system: str, machine: str) -> Path | None:
        return other if binary.named(system, machine) else None

    monkeypatch.setattr(binary, "packaged", packaged)
    # Whatever the variable names to run here.
    assert binary.shipped("Linux", "amd64") == other
    assert binary.shipped("Linux", "arm64") == other
    assert binary.shipped("Linux", "riscv64") is None


def test_where_the_install_carries_none_a_machine_like_this_one_is_shipped_this_ones(
    built: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def packaged(system: str, machine: str) -> Path | None:
        del system, machine
        return None

    monkeypatch.setattr(binary, "packaged", packaged)
    assert binary.shipped("Linux", "amd64") == built


def test_a_build_is_named_by_the_start_of_its_sha256(built: Path) -> None:
    assert binary.digest(built) == hashlib.sha256(b"\x7fELF built").hexdigest()[:16]
    built.write_bytes(b"rebuilt, and longer")
    assert (
        binary.digest(built) == hashlib.sha256(b"rebuilt, and longer").hexdigest()[:16]
    )
