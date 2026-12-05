"""The settings a session runs under, and the calls taking one -- the target never reached."""

from __future__ import annotations

import errno
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from hmz.coganchor import binary, controller
from hmz.coganchor.anchor import (
    UNMIRRORED,
    AnchorConfig,
    NotInstalled,
    Unmirrored,
    check,
    connect,
    drive,
)
from hmz.coganchor.fence import Fence
from hmz.coganchor.homes import Virtual
from hmz.coganchor.places import AFAR, NATIVE_CLI, SUPERVISED
from hmz.coganchor.transport import Target

# ------------------------------------------------------------------------ the settings


def test_the_defaults_are_this_directory_supervised_here() -> None:
    config = AnchorConfig()
    assert (config.target, config.harness, config.net) == ("local", "local", "local")
    assert config.capabilities == frozenset({SUPERVISED})


@pytest.mark.parametrize(
    ("settings", "capabilities"),
    [
        ({"native": True, "target": "ssh://box"}, {NATIVE_CLI}),
        ({"target": "ssh://box"}, {SUPERVISED}),
        ({"target": "ssh://box", "harness": "same"}, {SUPERVISED, AFAR}),
        ({"harness": "docker://c"}, {SUPERVISED, AFAR}),
        ({"harness": "same"}, {SUPERVISED}),
    ],
)
def test_a_session_says_how_it_is_reached(
    settings: dict[str, Any], capabilities: set[str]
) -> None:
    assert AnchorConfig(**settings).capabilities == capabilities


PATH_BY_PATH = Fence(write=("/w",))
LEVELLED = Fence(write=("/w",), drawn=(("/", "read"), (".", "write")))
CUT = Fence(write=("/w",), drawn=(("/", "read"), (".", "write")), online=False)


@pytest.mark.parametrize(
    ("settings", "says"),
    [
        ({"target": "nowhere"}, "unsupported target"),
        ({"harness": "nowhere"}, "unsupported target"),
        ({"native": True, "harness": "ssh://box"}, "native session has no harness"),
        ({"harness": "ssh://box", "target": "tcp://h:1"}, "tcp:// target"),
        ({"harness": "same", "target": "tcp://h:1"}, "tcp:// target"),
        ({"net": "both"}, "unsupported net"),
        ({"redirects": (("/a", "b"),)}, "unsupported redirect"),
        ({"redirects": (("a", "/b"),)}, "unsupported redirect"),
        ({"hushes": ("",)}, "unsupported hush"),
        ({"hushes": ("A=B",)}, "unsupported hush"),
        ({"projects": (("", "/c"),)}, "unsupported projection"),
        ({"projects": (("A=B", "/c"),)}, "unsupported projection"),
        ({"projects": (("A", "c"),)}, "unsupported projection"),
        ({"fence": PATH_BY_PATH}, "drawn path by path"),
        ({"fence": LEVELLED, "harness": "ssh://box"}, "cannot hold a harness"),
        ({"fence": CUT, "net": "remote"}, "past it"),
    ],
)
def test_what_the_command_line_refuses_the_settings_refuse(
    settings: dict[str, Any], says: str
) -> None:
    with pytest.raises(ValueError, match=says):
        AnchorConfig(**settings)


@pytest.mark.parametrize(
    "settings",
    [
        {"redirects": (("/a", "/b"),), "hushes": ("OPENAI_API_KEY",)},
        {"projects": (("CODEX_HOME", "/c"),)},
        {"fence": Fence(write=("/",))},
        {"fence": LEVELLED},
        {"fence": CUT},
        {"native": True, "target": "ssh://box", "harness": "local"},
        {"harness": "ssh://h", "target": "docker://c"},
        {"home": Virtual(variable="CODEX_HOME", default=".codex")},
        {"home": Virtual(variable="X", default=".x"), "harness": "same"},
    ],
)
def test_what_is_well_written_is_taken(settings: dict[str, Any]) -> None:
    AnchorConfig(**settings)


# ------------------------------------------------------------------------ the command


@pytest.fixture
def built(monkeypatch: pytest.MonkeyPatch) -> Path:
    """The `coganchor` this machine runs."""
    monkeypatch.setattr(binary, "here", lambda: Path("/opt/coganchor"))
    return Path("/opt/coganchor")


def test_the_command_is_coganchor_anchoring_the_agent(built: Path) -> None:
    line = AnchorConfig(target="ssh://box").command(["claude", "-p"])
    assert line[:2] == [str(built), "cog"]
    assert "--target=ssh://box" in line
    assert line[-2:] == ["claude", "-p"]


@pytest.mark.parametrize(
    ("asked", "settled"),
    [
        ({"swaps": [("/a", "/b")]}, {"redirects": (("/x", "/y"), ("/a", "/b"))}),
        ({"private": ["KEY"]}, {"private": ("OLD", "KEY")}),
        ({"chdir": "/w/sub"}, {"chdir": "/w/sub"}),
    ],
)
def test_one_turn_adds_to_the_settings_what_it_is_given(
    asked: dict[str, Any], settled: dict[str, Any]
) -> None:
    config = AnchorConfig(redirects=(("/x", "/y"),), private=("OLD",), chdir="/w")
    assert config.command(["a"], **asked) == replace(config, **settled).command(["a"])


def test_a_supervised_cli_is_told_the_virtual_home_to_build_around_it() -> None:
    home = Virtual(variable="CODEX_HOME", default=".codex", rewrites=("config.toml",))
    line = AnchorConfig(target="ssh://box", home=home).command(["codex"])
    assert f"--home={home.dumps()}" in line


def test_a_swap_that_is_not_two_paths_is_refused() -> None:
    with pytest.raises(ValueError, match="unsupported redirect"):
        AnchorConfig().command(["a"], swaps=[("/a", "relative")])


def test_a_harness_elsewhere_is_the_same_line_naming_where_it_runs(built: Path) -> None:
    line = AnchorConfig(harness="same", target="ssh://box").command(["claude"])
    assert line[:2] == [str(built), "cog"]
    assert "--harness=same" in line
    assert line[-1] == "claude"


# -------------------------------------------------------------------------- the mount


def test_the_workspace_defaults_to_this_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    target, workspace, export = AnchorConfig().mount()
    assert target == Target("local")
    assert Path(workspace).resolve() == tmp_path.resolve()
    assert export == workspace


@pytest.mark.parametrize(
    ("settings", "export"),
    [
        ({"target": "local:/real"}, "/w:/real"),
        ({"target": "local:/real", "remote_path": "/other"}, "/w:/other"),
        ({"target": "ssh://box"}, "/w"),
        ({"target": "ssh://box", "remote_path": "/srv/w"}, "/w:/srv/w"),
    ],
)
def test_the_export_names_where_the_work_really_is(
    settings: dict[str, Any], export: str
) -> None:
    _, workspace, said = AnchorConfig(workspace="/w", **settings).mount()
    assert workspace == "/w"
    assert said == export


def test_the_errors_of_its_own_are_os_errors_of_their_kind() -> None:
    assert issubclass(NotInstalled, FileNotFoundError)
    assert issubclass(Unmirrored, OSError)
    assert UNMIRRORED.startswith("cannot keep")


# ------------------------------------------------------------------- a target reached


class Client:
    """An anchor of the controller's, answering as a target would."""

    def __init__(self) -> None:
        self.info: dict[str, Any] = {"hostname": "far", "pid": 7}
        self.closed = False
        self.asked: tuple[str, list[str], str | None] | None = None

    def listdir(self, path: str) -> dict[str, Any]:
        return {"entries": [{"name": "a"}, {"name": "b"}]}

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def reached(monkeypatch: pytest.MonkeyPatch) -> Client:
    client = Client()

    def opened(target: str, exports: list[str], token: str | None = None) -> Client:
        client.asked = (target, exports, token)
        return client

    monkeypatch.setattr(controller, "open_anchor", opened)
    return client


def test_checking_a_target_asks_it_what_it_is(reached: Client) -> None:
    said = check(AnchorConfig(target="ssh://box", workspace="/w", token="tok"))
    assert said == {
        "hostname": "far",
        "pid": 7,
        "target": "ssh://box",
        "workspace": "/w",
        "entries": 2,
    }
    assert reached.asked == ("ssh://box", ["/w"], "tok")
    assert reached.closed


def test_driving_nothing_is_refused(reached: Client) -> None:
    with pytest.raises(ValueError, match="no agent given"):
        drive([], AnchorConfig(native=True, target="ssh://box", workspace="/w"))
    assert reached.asked is None


class Spawned:
    """`subprocess.Popen` for a line that ends at once, with `status`, having been waited for."""

    lines: list[list[str]] = []  # noqa: RUF012 -- a record shared by every one started
    status = 0

    def __init__(self, argv: list[str]) -> None:
        Spawned.lines.append(argv)

    def wait(self) -> int:
        return Spawned.status

    def send_signal(self, signum: int) -> None:
        raise AssertionError(f"signal {signum} sent to a line that was never signalled")


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> type[Spawned]:
    """Every line spawned here, ending at once with `Spawned.status`."""
    Spawned.lines, Spawned.status = [], 0
    monkeypatch.setattr(subprocess, "Popen", Spawned)
    return Spawned


@pytest.mark.parametrize("native", [False, True])
def test_a_session_is_coganchor_cog_carrying_this_processs_streams(
    spawned: type[Spawned], built: Path, native: bool
) -> None:
    spawned.status = 5
    config = AnchorConfig(native=native, target="ssh://box", workspace="/w")

    assert connect(["claude", "-p"], config) == 5
    ((program, cog, *rest),) = spawned.lines
    assert (program, cog) == (str(built), "cog")
    assert ("--native" in rest) is native
    assert spawned.lines == [config.command(["claude", "-p"])]


def test_driving_is_connecting_natively(spawned: type[Spawned], built: Path) -> None:
    spawned.status = 3
    config = AnchorConfig(target="ssh://box", workspace="/w")

    assert drive(["claude"], config) == 3
    assert spawned.lines == [replace(config, native=True).command(["claude"])]


def test_a_line_a_signal_ended_says_so_as_a_shell_does(
    spawned: type[Spawned], built: Path
) -> None:
    spawned.status = -15

    assert connect(["claude"], AnchorConfig(target="ssh://box")) == 128 + 15


def test_a_cli_the_target_has_not_got_is_not_installed_and_says_how_to_fix_it(
    spawned: type[Spawned], built: Path
) -> None:
    spawned.status = 127
    config = AnchorConfig(
        native=True, target="ssh://box", workspace="/w", installs="npm i -g claude"
    )

    with pytest.raises(NotInstalled) as raised:
        connect(["claude", "-p"], config)

    assert raised.value.errno == errno.ENOENT
    assert "claude is not installed on ssh://box" in str(raised.value)
    assert "npm i -g claude" in str(raised.value)


def test_a_harness_elsewhere_is_a_turn_the_controller_runs(
    monkeypatch: pytest.MonkeyPatch, spawned: type[Spawned]
) -> None:
    started: list[tuple[dict[str, object], list[str]]] = []

    def turns_start(cog: dict[str, object], argv: list[str]) -> Spawned:
        started.append((cog, argv))
        return Spawned(argv)

    monkeypatch.setattr(controller, "turns_start", turns_start)
    spawned.status = 3

    assert connect(["claude"], AnchorConfig(harness="ssh://box", target="ssh://w")) == 3
    ((cog, argv),) = started
    assert argv == ["claude"]
    assert cog["harness"] == "ssh://box"
    assert cog["target"] == "ssh://w"
