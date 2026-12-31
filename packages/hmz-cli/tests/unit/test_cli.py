"""`hmz.cli.main`: which command a line names, and opening the interface when it names none."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import types
from importlib.metadata import version
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.sdk._internal.reach.daemons as _hmz_reach_daemons
import hmz.sdk._internal.reach.local as _hmz_reach_local
from hmz.cli import COMMANDS, main, many, opens, output, summaries

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.mark.parametrize(
    ("count", "thing", "said"),
    [
        (0, "session", "0 sessions"),
        (1, "session", "1 session"),
        ("1", "turn", "1 turn"),
        (2, "turn", "2 turns"),
        ("many", "run", "many runs"),
    ],
)
def test_many_says_a_count_as_english_does(
    count: int | str, thing: str, said: str
) -> None:
    assert many(count, thing) == said


def test_the_commands_are_these() -> None:
    assert list(COMMANDS) == [
        "version",
        "doctor",
        "update",
        "migrate",
        "serve",
        "service",
        "tui",
        "web",
        "ctl",
        "connector",
        "run",
    ]
    for run, summary in COMMANDS.values():
        assert callable(run)
        assert summary


def test_version_is_the_installed_one(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert capsys.readouterr().out == f"hmz {version('hmz')}\n"


def test_help_names_every_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert out.startswith(
        "Usage: hmz [OPTIONS] [COMMAND] [ARGS...]\n       hmz -V | --version\n"
    )
    # Each once, in a column as wide as the longest name, its summary beside it -- and under
    # it where the summary is longer than the line.
    wide = max(len(name) for name in summaries())
    assert set(COMMANDS) <= set(summaries())
    for name, summary in summaries().items():
        assert out.count(f"\n  {name.ljust(wide)}  {summary.split()[0]}") == 1, name
    # Under what each is about, then what they share and what to run next.
    headings = [line for line in out.splitlines() if line.endswith(":")]
    assert headings[0] == "Meta and launcher:"
    assert "Domain resources:" in headings
    assert headings[-4:] == [
        "Shared conventions:",
        "Options:",
        "Exit codes:",
        "Next steps:",
    ]


def test_no_color_is_the_help_of_hmz_without_escapes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")

    assert main(["--help"]) == 0
    assert "\x1b[1mNext steps\x1b[0m:" in capsys.readouterr().out

    assert main(["--help", "--no-color"]) == 0
    assert "\x1b[" not in capsys.readouterr().out


def test_the_summaries_are_of_every_command_those_that_read_their_own_line_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = summaries()
    assert list(found)[: len(COMMANDS)] == list(COMMANDS)
    assert found["run"] == "run, follow, and manage flows"
    assert found["remote"] == "list, add and remove the daemons of other machines"
    assert found["help"] == "show the help of hmz or of one command"

    # A name in both is routed to the first, and is listed as it.
    monkeypatch.setitem(COMMANDS, "remote", (main, "an older remote"))
    assert summaries()["remote"] == "an older remote"


@pytest.mark.parametrize("argv", [["bogus"], ["--version", "extra"], ["-x"], ["Exec"]])
def test_a_line_naming_no_command_is_refused(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(argv)
    assert raised.value.code == 2
    assert "usage: hmz" in capsys.readouterr().err


def test_main_reads_this_processs_own_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["hmz", "--version"])
    assert main() == 0
    assert capsys.readouterr().out.startswith("hmz ")


def test_internal_is_no_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["internal", "tools"])
    assert raised.value.code == 2
    assert "internal" in capsys.readouterr().err


class _App:
    """The terminal interface, as `opens` sees it."""

    made: list[dict[str, Any]]
    return_code: int | None = None

    def __init__(self, **kwargs: Any) -> None:
        type(self).made.append(kwargs)

    def run(self) -> None:
        pass


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> type[_App]:
    """The interface, mocked, keeping what each one was opened with.

    Opened from no terminal in particular: what opening it writes into the environment for
    one terminal is put back after the test, whichever terminal the suite was started from.
    """
    for name in ("TMUX", "TERM_PROGRAM", "LC_TERMINAL", "TEXTUAL_DISABLE_KITTY_KEY"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)

    class App(_App):
        made: list[dict[str, Any]] = []  # noqa: RUF012 -- one list per test

    tui = types.ModuleType("hmz.tui")
    tui.Humanize = App  # pyright: ignore[reportAttributeAccessIssue]
    monkeypatch.setitem(sys.modules, "hmz.tui", tui)
    return App


@pytest.fixture
def attach(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """Attaching to the runs this machine's daemon holds, mocked."""
    held = mock.Mock()
    monkeypatch.setattr(_hmz_reach_local, "attach", held)
    return held


def test_bare_hmz_prints_help_and_does_not_open_tui(
    attach: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Usage: hmz [OPTIONS] [COMMAND] [ARGS...]\n")
    attach.assert_not_called()


@pytest.mark.parametrize(("code", "status"), [(None, 0), (0, 0), (3, 3)])
def test_tui_opens_the_interface_on_the_runs_held_here(
    app: type[_App], attach: mock.Mock, code: int | None, status: int
) -> None:
    app.return_code = code
    assert main(["tui"]) == status
    attach.assert_called_once_with("tui", figures=True)
    assert app.made == [{"link": attach.return_value}]


@pytest.mark.parametrize(
    ("environ", "set_"),
    [
        ({"TERM_PROGRAM": "iTerm.app"}, True),
        ({"LC_TERMINAL": "iTerm2"}, True),
        ({"TERM_PROGRAM": "iTerm.app", "TMUX": "/tmp/tmux"}, False),
        ({"TERM_PROGRAM": "Apple_Terminal"}, False),
    ],
)
def test_opening_keeps_extended_keys_off_a_direct_iterm(
    app: type[_App],
    attach: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    environ: dict[str, str],
    set_: bool,
) -> None:
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    main(["tui"])
    assert (os.environ.get("TEXTUAL_DISABLE_KITTY_KEY") == "1") is set_
    assert app.made == [{"link": attach.return_value}]


def test_no_color_is_told_to_the_interface_and_to_nothing_it_starts(
    app: type[_App], attach: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    inherited: list[str | None] = []

    def attached(*_: object, **__: object) -> str:
        # Where none runs, a daemon is started here, and with it all that it starts.
        inherited.append(os.environ.get("NO_COLOR"))
        return "the link"

    attach.side_effect = attached
    assert main(["tui", "--no-color"]) == 0
    assert inherited == [None]
    assert "NO_COLOR" not in os.environ
    assert app.made == [{"link": "the link", "no_color": True}]


def test_opening_leaves_an_explicit_extended_keys_setting_alone(
    app: type[_App], attach: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
    monkeypatch.setenv("TEXTUAL_DISABLE_KITTY_KEY", "0")
    main(["tui"])
    assert os.environ["TEXTUAL_DISABLE_KITTY_KEY"] == "0"
    del app, attach


def test_a_daemon_of_an_older_humanize_is_said_and_not_opened(
    app: type[_App], attach: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    attach.side_effect = _hmz_reach_local.Older("held by an older Humanize")
    assert opens(app) == 1
    assert capsys.readouterr().err == "hmz tui: held by an older Humanize\n"
    assert app.made == []


def test_a_daemon_that_cannot_be_reached_is_said_and_not_opened(
    app: type[_App], attach: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    attach.side_effect = OSError("no fork")
    assert opens(app) == 3
    assert (
        capsys.readouterr().err
        == "hmz tui: the controller cannot be reached: no fork\n"
    )
    assert app.made == []


def test_another_machines_controller_is_waited_for_while_hmz_is_installed_there(
    app: type[_App], attach: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    done: list[str] = []

    class Remotes:
        """What reaches the box, where `hmz` is being brought to this version."""

        def client(self, name: str, _made: type | None = None) -> mock.Mock:
            assert name == "box"
            assert "closed" not in done, "what installs it was stopped"
            done.append("asked")
            if done.count("asked") <= 2:
                state = {"state": ("installing", "connecting")[len(done) - 1]}
                raise unreached("hmz 1.2.3", state)
            session = mock.Mock()
            session.call.return_value = {"client": "c1", "sub": "s1"}
            session.wait.return_value = True
            return session

        def state(self, name: str) -> dict[str, str]:
            return {"state": "up", "detail": "", "version": "1.2.3"}

        def close(self) -> None:
            done.append("closed")

    unreached = _hmz_reach_daemons.Unreached
    registry = mock.Mock()
    registry.return_value.remotes.return_value = Remotes()
    monkeypatch.setattr(_hmz_reach_daemons, "Daemons", registry)
    monkeypatch.setattr("time.sleep", mock.Mock())

    assert opens(app, target="box", workspace="/w") == 0

    assert done == ["asked"] * 3
    (made,) = app.made
    assert made["afar"] == ("box", "/w")
    assert made["link"].client == "c1"
    attach.assert_not_called()


def test_a_daemon_is_reached_by_what_the_sdk_offers_and_no_other_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-020: where `Client.local` raises, a daemon that runs is told of nothing."""
    run = tmp_path / "run"
    (run / "hmz").mkdir(mode=0o700, parents=True)
    run.chmod(0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    said = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z", "protocol": "1.0"}
    (run / "hmz/daemon.json").write_text(json.dumps(said))
    reaches = mock.Mock(side_effect=OSError("nothing is reached"))
    monkeypatch.setattr("hmz.sdk.client.Client.local", reaches)
    monkeypatch.chdir(run / "hmz")
    with socket.socket(socket.AF_UNIX) as listening:
        # By its name alone: the whole path may be longer than an address holds.
        listening.bind("daemon.sock")
        listening.listen()
        listening.setblocking(False)

        assert main(["run", "list"]) == 3

        with pytest.raises(BlockingIOError):
            listening.accept()
    reaches.assert_called_once()
    assert "nothing is reached" in capsys.readouterr().err


def test_an_interface_not_installed_is_said_before_anything_else_is_asked(
    attach: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setitem(sys.modules, "hmz.tui", None)

    assert main(["tui"]) == 4
    assert capsys.readouterr().err == (
        "hmz tui: hmz-tui is not installed; install with: uv tool install 'hmz[tui]'\n"
    )
    attach.assert_not_called()


def test_web_where_the_page_is_not_installed_says_what_to_install(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "hmz.web", None)

    assert main(["web", "--no-open"]) == 4
    assert capsys.readouterr().err == (
        "hmz web: hmz-web is not installed; install with: uv tool install 'hmz[web]'\n"
    )
    # The line's own help needs none of it.
    with pytest.raises(SystemExit) as ended:
        main(["web", "--help"])
    assert ended.value.code == 0


def test_an_address_nobody_reads_is_no_controller_that_cannot_be_reached(
    tmp_path: Path,
) -> None:
    """hmz-web(1): 3 only where the controller "could not be reached or started"."""
    # Its own process: what is still unwritten as Python ends is written again.
    serves = (
        "import sys, types; from hmz.cli import main, web\n"
        "def serve(*, shown, **_): shown('http://127.0.0.1:7777/')\n"
        "web._page = lambda: types.SimpleNamespace(serve=serve)\n"
        "sys.exit(main(['web', '--no-open']))"
    )
    read, write = os.pipe()
    os.close(read)
    try:
        ran = subprocess.run(
            [sys.executable, "-c", serves],
            env={
                "HOME": str(tmp_path),
                "PATH": "/usr/bin:/bin",
                "PYTHONPATH": os.pathsep.join(sys.path),
            },
            stdout=write,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    finally:
        os.close(write)
    assert (ran.returncode, ran.stderr) == (
        1,
        "hmz web: the web interface cannot be served: [Errno 32] Broken pipe\n",
    )


def test_a_clock_is_up_while_the_runs_are_reached_and_down_before_the_interface(
    app: type[_App], attach: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str | None] = []

    def spins(_: output.Out, says: Callable[[], str] | None) -> None:
        said.append(says and says())

    monkeypatch.setattr(output.Out, "spins", spins)
    attach.side_effect = lambda _, **__: said.append("attached")  # pyright: ignore[reportUnknownLambdaType]
    assert opens(app) == 0
    assert said == ["connecting to the runs held here", "attached", None]
    assert len(app.made) == 1
