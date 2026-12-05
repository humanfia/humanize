"""The settings a session runs under, and the calls taking one -- the target never reached."""

from __future__ import annotations

import errno
import io
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import binary, controller, remote, transport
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
from tests.unit.coganchor.doubles_controller import controlled
from tests.unit.coganchor.doubles_u8 import Exec

if TYPE_CHECKING:
    from collections.abc import Callable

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
        ({"harness": "same", "target": "peer://t@h:1"}, "peer:// target"),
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


def test_the_command_is_the_agent_under_a_cog_anchoring_it() -> None:
    launch = AnchorConfig(target="ssh://box").command(["claude", "-p"])
    assert launch == ["claude", "-p"]
    assert launch.cog is not None
    assert launch.cog["target"] == "ssh://box"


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
    assert (
        config.command(["a"], **asked).cog
        == replace(config, **settled).command(["a"]).cog
    )


def test_a_supervised_cli_is_told_the_virtual_home_to_build_around_it() -> None:
    home = Virtual(variable="CODEX_HOME", default=".codex", rewrites=("config.toml",))
    launch = AnchorConfig(target="ssh://box", home=home).command(["codex"])
    assert launch.cog is not None
    assert launch.cog["home"] == home.dumps()


def test_a_swap_that_is_not_two_paths_is_refused() -> None:
    with pytest.raises(ValueError, match="unsupported redirect"):
        AnchorConfig().command(["a"], swaps=[("/a", "relative")])


def test_a_harness_elsewhere_is_the_same_cog_put_there_by_the_controller() -> None:
    launch = AnchorConfig(harness="same", target="ssh://box").command(["claude"])
    assert launch == ["claude"]
    assert launch.cog is not None
    assert launch.cog["harness"] == "same"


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
        ({"target": "peer://ticket@h:1"}, "/w"),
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
    """Answers as a target would: `run` says what each short command exits with."""

    def __init__(self, run: Callable[[Exec], None]) -> None:
        self.run = run
        self.info: dict[str, Any] = {}
        self.ran: list[Exec] = []
        self.closed = False
        self.token: str | None = None

    def start(self, token: str | None = None) -> dict[str, Any]:
        self.token = token
        self.info = {"version": 1, "hostname": "far", "pid": 7}
        return self.info

    def listdir(self, path: str) -> dict[str, Any]:
        return {"entries": [{"name": "a"}, {"name": "b"}]}

    def start_exec(
        self,
        argv: list[str],
        cwd: str,
        env: dict[str, str],
        on_output: Any,
        on_exit: Any,
        **options: Any,
    ) -> Exec:
        held = Exec(argv, cwd, env, on_output, on_exit, options)
        self.ran.append(held)
        self.run(held)
        return held

    def rmdir(self, path: str) -> None:
        raise OSError(errno.ENOTEMPTY, "not empty")

    def close(self) -> None:
        self.closed = True


class Link:
    def __init__(self) -> None:
        self.channel = object()
        self.closed = False
        self.asked: tuple[Target, list[str], str | None] | None = None

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def reached(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[Callable[[Exec], None]], tuple[Client, Link]]:
    def reach(run: Callable[[Exec], None]) -> tuple[Client, Link]:
        client, link = Client(run), Link()

        def connected(
            target: Target, exports: list[str], token: str | None = None
        ) -> Link:
            link.asked = (target, exports, token)
            return link

        monkeypatch.setattr(transport, "connect", connected)

        def opened(channel: object) -> Client:
            return client

        monkeypatch.setattr(remote, "RemoteClient", opened)
        return client, link

    return reach


def nothing_there(held: Exec) -> None:
    held.answer(code=127)


def test_checking_a_target_asks_the_controller_what_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    far = controlled(monkeypatch)
    far.dirs |= {"/w", "/w/a", "/w/b"}

    said = check(AnchorConfig(target="ssh://box", workspace="/w", token="tok"))

    assert said == {
        "hostname": "box",
        "platform": "linux",
        "pid": 7,
        "exports": [],
        "fence": {"fs": True, "net": False},
        "target": "ssh://box",
        "workspace": "/w",
        "entries": 2,
    }
    assert far.opened == [("ssh://box", [{"virtual": "/w", "real": "/w"}], "tok")]
    assert far.closed == ["a1"]
    assert far.sessions == 1
    assert far.execs == []


def test_a_workspace_not_on_the_target_is_its_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    far = controlled(monkeypatch)

    with pytest.raises(OSError, match="/w") as missing:
        check(AnchorConfig(target="ssh://box", workspace="/w"))

    assert missing.value.errno == errno.ENOENT
    assert far.closed == ["a1"]


def test_driving_nothing_is_refused(
    reached: Callable[[Callable[[Exec], None]], tuple[Client, Link]],
) -> None:
    _, link = reached(nothing_there)
    with pytest.raises(ValueError, match="no agent given"):
        drive([], AnchorConfig(native=True, target="ssh://box", workspace="/w"))
    assert link.asked is None


class Turned:
    """A turn of the controller's that ends at once, with `status`, having said nothing."""

    asked: list[dict[str, Any]] = []  # noqa: RUF012 -- a record shared by every one started
    status = 0

    def __init__(self, cog: dict[str, Any], argv: list[str], **asked: Any) -> None:
        Turned.asked.append({"cog": cog, "argv": argv, **asked})
        self.pid = None
        self.returncode = None
        self.stdin = io.BytesIO()
        self.stdout = io.BytesIO()
        self.stderr = io.BytesIO()

    def poll(self) -> int:
        return Turned.status

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        return Turned.status

    def send_signal(self, signum: int) -> None:
        raise AssertionError(f"signal {signum} sent to a turn that was never signalled")


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> type[Turned]:
    """Every turn the controller is asked for, ending at once with `Turned.status`."""
    Turned.asked, Turned.status = [], 0
    monkeypatch.setattr(controller.shared(), "start_turn", Turned)
    return Turned


@pytest.mark.parametrize("native", [False, True])
def test_a_session_is_a_turn_under_a_cog_carrying_this_processs_streams(
    spawned: type[Turned], native: bool
) -> None:
    spawned.status = 5
    config = AnchorConfig(native=native, target="ssh://box", workspace="/w")

    assert connect(["claude", "-p"], config) == 5
    ((asked,),) = [spawned.asked]
    assert asked["argv"] == ["claude", "-p"]
    assert asked["cog"] == config.command(["claude", "-p"]).cog
    assert ("native" in asked["cog"]) is native


def test_driving_is_connecting_natively(spawned: type[Turned]) -> None:
    spawned.status = 3
    config = AnchorConfig(target="ssh://box", workspace="/w")

    assert drive(["claude"], config) == 3
    assert [one["cog"] for one in spawned.asked] == [
        replace(config, native=True).command(["claude"]).cog
    ]


def test_a_turn_a_signal_ended_says_so_as_a_shell_does(spawned: type[Turned]) -> None:
    spawned.status = -15

    assert connect(["claude"], AnchorConfig(target="ssh://box")) == 128 + 15


def test_a_cli_the_target_has_not_got_is_not_installed_and_says_how_to_fix_it(
    spawned: type[Turned],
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


def test_a_harness_elsewhere_is_one_turn_carrying_its_streams(
    spawned: type[Turned],
) -> None:
    spawned.status = 3

    assert connect(["claude"], AnchorConfig(harness="ssh://box")) == 3
    ((asked,),) = [spawned.asked]
    assert asked["cog"]["harness"] == "ssh://box"
