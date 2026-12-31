"""Where `coganchor` is found, and the line that does what an internal command does."""

from __future__ import annotations

import hashlib
import importlib.metadata
import platform
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import binary
from hmz.coganchor._internal.places import data
from hmz.coganchor.fence import needs
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], None]]:
    """Has `hmz-drivers` be installed at a version, as its package says it."""

    def at(version: str) -> None:
        said = {"hmz-drivers": version}
        monkeypatch.setattr(importlib.metadata, "version", said.__getitem__)
        binary.release.cache_clear()

    yield at
    binary.release.cache_clear()


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout that has built nothing and has the module in it, on Linux on x86-64."""
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    root = tmp_path / "checkout"
    module = root / "packages/hmz-drivers/_kit/hmz/coganchor/binary.py"
    monkeypatch.setattr(binary, "__file__", str(module))
    # The suite has it name a stand-in.
    setting(binary.VARIABLE, value="")
    return root


def _puts(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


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


@pytest.fixture
def fetched(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], None]]:
    """Has the daemon have fetched this from the tag of a release: no package is installed."""

    def none(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    def at(version: str) -> None:
        kit = data() / "drivers" / version / "_kit"
        monkeypatch.setattr(binary, "__file__", str(kit / "hmz/coganchor/binary.py"))
        monkeypatch.setattr(importlib.metadata, "version", none)
        binary.release.cache_clear()

    yield at
    binary.release.cache_clear()


@pytest.mark.parametrize("version", ["0.6.0", "0.6.0-beta.1"])
def test_drivers_fetched_for_a_release_have_the_programs_of_it(
    checkout: Path, fetched: Callable[[str], None], version: str
) -> None:
    """REQ-DAEMON-085: they are in `hmz/drivers/<version>/`, and no index has a package of them."""
    del checkout
    fetched(version)
    kept = _puts(data() / "programs" / version / "bin/linux-x86_64/coganchor")
    assert binary.release() == version
    assert binary.found() == kept
    assert "hmz update --programs" in binary.hint()


@pytest.mark.parametrize(
    ("version", "release"),
    [
        ("0.6.0", "0.6.0"),
        ("0.6.12", "0.6.12"),
        ("0.6.0a1", "0.6.0-alpha.1"),
        ("0.6.0a12", "0.6.0-alpha.12"),
        ("0.6.0b1", "0.6.0-beta.1"),
        ("1.10.0b12", "1.10.0-beta.12"),
        ("0.0.0", "0.0.0"),
    ],
)
def test_a_release_has_its_builds_among_the_programs_of_its_version(
    checkout: Path, installed: Callable[[str], None], version: str, release: str
) -> None:
    """effects.yaml of envdriver and harnessdriver: `hmz/programs/*/bin/*/coganchor`."""
    installed(version)
    _puts(data() / "programs/0.5.9/bin/linux-x86_64/coganchor")
    assert binary.found() is None
    assert binary.shelf() == data() / "programs" / release / "bin"

    here = _puts(binary.shelf() / "linux-x86_64/coganchor")
    other = _puts(binary.shelf() / "darwin-aarch64/coganchor")
    assert binary.found() == binary.here() == here
    assert binary.shipped("Linux", "amd64") == here
    assert binary.shipped("Darwin", "arm64") == other
    assert binary.shipped("Darwin", "x86_64") is None
    assert binary.shipped("Linux", "riscv64") is None


@pytest.mark.parametrize("said", [None, "", "data/of/no/root"])
def test_the_programs_are_at_home_where_no_whole_path_says_otherwise(
    checkout: Path,
    installed: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: str | None,
) -> None:
    installed("0.6.0")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    if said is None:
        monkeypatch.delenv("XDG_DATA_HOME")
    else:
        monkeypatch.setenv("XDG_DATA_HOME", said)
    assert binary.found() is None
    at = tmp_path / "home/.local/share/hmz/programs/0.6.0/bin/linux-x86_64/coganchor"
    assert _puts(at) == binary.found()


def test_the_setting_comes_before_a_release_and_that_before_the_checkout(
    checkout: Path, installed: Callable[[str], None], tmp_path: Path
) -> None:
    installed("0.6.0")
    debug = _puts(checkout / "target/debug/coganchor")
    assert binary.found() == debug
    release = _puts(checkout / "target/release/coganchor")
    assert binary.found() == binary.shipped("Linux", "x86_64") == release
    kept = _puts(binary.shelf() / "linux-x86_64/coganchor")
    assert binary.found() == kept
    mine = _puts(tmp_path / "mine")
    setting(binary.VARIABLE, value=str(mine))
    assert binary.found() == mine
    # What is copied to another machine is the release's, whatever is named to run here.
    assert binary.shipped("Linux", "x86_64") == kept


def test_a_build_beside_the_module_is_none(
    checkout: Path, installed: Callable[[str], None]
) -> None:
    """The wheel carries none: one there is what an earlier release left."""
    installed("0.6.0")
    _puts(Path(binary.__file__).parent / "bin/linux-x86_64/coganchor")
    assert binary.found() is None
    assert binary.shipped("Linux", "x86_64") is None


def test_programs_nobody_may_look_at_are_none(
    checkout: Path, installed: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python 3.13's `Path` raises there, where later ones say that nothing is."""

    def refuses(at: Path) -> bool:
        if at.is_relative_to(checkout):
            return False
        raise PermissionError(13, "Permission denied", str(at))

    installed("0.6.0")
    monkeypatch.setattr(Path, "is_file", refuses)
    assert binary.found() is None
    assert binary.shipped("Darwin", "arm64") is None


def test_here_is_the_build(built: Path) -> None:
    assert binary.here() == built


@pytest.mark.parametrize(
    ("version", "gives"),
    [
        ("0.6.0b1", "run `hmz update --programs`"),
        ("0.0.0", "cargo build --locked -p coganchor"),
    ],
)
def test_where_there_is_no_build_what_gives_one_is_said(
    checkout: Path, installed: Callable[[str], None], version: str, gives: str
) -> None:
    installed(version)
    with pytest.raises(FileNotFoundError, match="no coganchor is built") as why:
        binary.here()
    for told in (str(why.value), needs(net=False)):
        assert gives in told
        assert "the setting coganchor" in told


def test_where_the_release_has_none_the_checkouts_is_shipped(
    checkout: Path, built: Path
) -> None:
    """This machine's own to one like it, and one built for it to any other."""
    assert binary.shipped("Linux", "amd64") == built
    assert binary.shipped("Linux", "arm64") is None
    triple = "aarch64-unknown-linux-musl"
    cross = _puts(checkout / "target" / triple / "release/coganchor")
    assert binary.shipped("Linux", "arm64") == cross


def test_a_build_is_named_by_the_start_of_its_sha256(built: Path) -> None:
    assert binary.digest(built) == hashlib.sha256(b"\x7fELF built").hexdigest()[:16]
    built.write_bytes(b"rebuilt, and longer")
    assert (
        binary.digest(built) == hashlib.sha256(b"rebuilt, and longer").hexdigest()[:16]
    )
