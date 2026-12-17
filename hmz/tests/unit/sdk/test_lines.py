"""An `hmz exec` line, as `Hmz.read` reads it: the options here, `-a` and `-e` by the daemon.

This machine's daemon is stood in at its calls: what `flows.parse` is asked, and what it answers
or refuses. How a daemon reads an `-a` or an `-e` is its own (`hmz.runtime.flowing.specs`).
"""

from __future__ import annotations

import datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Self, cast

import pytest

from hmz.flows import Budget
from hmz.model.kinds import EnvDriverKind, EnvSpec
from hmz.sdk import Hmz, Refused
from hmz.sdk import client as client_module
from hmz.sdk.families.flows import Flows as FlowsFamily
from hmz.sdk.lines import Line

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sdk.client import Client

#: What `flows.parse` answers of the agents and the environment of `_WHOLE`.
PARSED: dict[str, Any] = {
    "agents": [
        {
            "role": role,
            "harness": cli,
            "provider": provider,
            "model": model,
            "effort": effort,
            "cli": cli,
            "nous": "",
        }
        for role, cli, provider, model, effort in (
            ("builder", "claude", "", "opus", "high"),
            ("reviewer", "codex", "me", "o3", ""),
            ("tester", "claude", "", "haiku", ""),
        )
    ],
    "envs": [{"role": "box", "driver": "local", "provider": "", "workdir": "/srv"}],
}

#: A line that says everything a line can.
_WHOLE = [
    "-f",
    "ralph",
    "-a",
    "builder=claude/opus:high,reviewer=codex@me/o3",
    "--agents",
    "tester=claude/haiku",
    "-e",
    "box=local/srv",
    "-p",
    "rounds=3,budget.cost=5",
    "--params",
    "budget.duration=1h",
    "--profile-flow",
    "--profile-environment",
    "--resume",
    "--json",
    "--",
    "-do it",
]


class _Daemon:
    """This machine's daemon, at its calls: each written down, and `flows.parse` answered."""

    def __init__(self, parsed: dict[str, Any] | Refused) -> None:
        self.parsed = parsed
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        self.calls.append((method, params))
        if isinstance(self.parsed, Refused):
            raise self.parsed
        return self.parsed

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    @property
    def flows(self) -> FlowsFamily:
        return FlowsFamily(cast("Client", self))


@pytest.fixture
def daemon(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[dict[str, Any] | Refused], _Daemon]:
    def made(parsed: dict[str, Any] | Refused) -> _Daemon:
        one = _Daemon(parsed)

        def local(_: type[Client], **__: object) -> _Daemon:
            return one

        monkeypatch.setattr(client_module.Client, "local", classmethod(local))
        return one

    return made


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """No daemon is reached: a line that asks one fails its test."""

    def local(_: type[Client], **__: object) -> _Daemon:
        raise AssertionError("a daemon was reached")

    monkeypatch.setattr(client_module.Client, "local", classmethod(local))


def test_a_whole_line_is_read_its_agents_and_environments_by_the_daemon(
    daemon: Callable[[dict[str, Any] | Refused], _Daemon], tmp_path: Path
) -> None:
    held = daemon(PARSED)

    line = Hmz(tmp_path).read(_WHOLE)

    # Asked once, every occurrence as it was written, for the workspace as a whole path.
    assert held.calls == [
        (
            "flows.parse",
            {
                "workspace": str(tmp_path.resolve()),
                "agents": [
                    "builder=claude/opus:high,reviewer=codex@me/o3",
                    "tester=claude/haiku",
                ],
                "envs": ["box=local/srv"],
            },
        )
    ]
    assert [(one.role, one.provider, one.model) for one in line.agents] == [
        ("builder", "", "opus"),
        ("reviewer", "me", "o3"),
        ("tester", "", "haiku"),
    ]
    assert line.envs == (
        EnvSpec("box", EnvDriverKind.LOCAL, "", PurePosixPath("/srv")),
    )
    assert (line.flow, line.task) == ("ralph", "-do it")
    assert line.params == {"rounds": "3"}
    assert line.budget == Budget(cost=5.0, duration=datetime.timedelta(hours=1))
    assert (line.profile_flow, line.profile_environment) == (True, True)
    assert (line.resume, line.as_json) == (True, True)


@pytest.mark.usefixtures("offline")
def test_a_line_with_no_agent_or_environment_reaches_no_daemon(tmp_path: Path) -> None:
    line = Hmz(tmp_path).read(["--flow", "chat", "hello"])

    assert line == Line("chat", "hello")
    assert line.agents == line.envs == ()
    assert line.params == {}
    assert line.budget is None
    assert (line.profile_flow, line.profile_environment) == (False, False)
    assert (line.resume, line.as_json) == (False, False)


@pytest.mark.usefixtures("offline")
@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (["task"], "the following arguments are required: -f/--flow"),
        (["-f", "x"], "the following arguments are required: task"),
        (["-f", "x", "--nope", "t"], "unrecognized arguments: --nope"),
        (["-f", "x", "-p", "rounds", "t"], "-p"),
        (["-f", "x", "-p", "budget.nope=1", "t"], "not a limit"),
        (["-f", "x", "-p", "budget.cost=lots", "t"], "budget.cost"),
        (["-f", "x", "-p", "budget.output_tokens=1.5", "t"], "budget.output_tokens"),
        (["-f", "x", "-p", "budget.graceful=perhaps", "t"], "true or false"),
        # Read before the daemon is asked what the agents are.
        (["-f", "x", "-a", "b=claude/o", "-p", "rounds", "t"], "-p"),
        (["-f", "x", "-e", "", "t"], "an item is empty"),
        (
            ["-f", "x", "-e", "x=local/a,x=local/b", "t"],
            "-e: the role 'x' is given twice",
        ),
        (["-f", "x", "-a", "x=claude/a", "-a", "x=codex/b", "t"], "given twice"),
    ],
)
def test_a_line_that_is_not_one_exits_saying_why_before_any_daemon(
    argv: list[str], says: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        Hmz(tmp_path).read(argv)

    assert exited.value.code == 2
    assert says in capsys.readouterr().err


def test_what_the_daemon_cannot_read_is_a_line_that_is_not_one(
    daemon: Callable[[dict[str, Any] | Refused], _Daemon],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    said = "-a 'b=codxe/m': unknown CLI 'codxe'"
    daemon(Refused(said, code=400))

    with pytest.raises(SystemExit) as exited:
        Hmz(tmp_path).read(["-f", "x", "-a", "b=codxe/m", "t"])

    assert exited.value.code == 2
    assert capsys.readouterr().err.splitlines()[-1] == f"hmz exec: error: {said}"


def test_a_daemon_gone_while_it_read_the_line_is_one_not_reached(
    daemon: Callable[[dict[str, Any] | Refused], _Daemon], tmp_path: Path
) -> None:
    daemon(Refused("the daemon went away", code=503))

    with pytest.raises(OSError, match="the daemon went away"):
        Hmz(tmp_path).read(["-f", "x", "-e", "box=local/srv", "t"])


@pytest.mark.usefixtures("offline")
@pytest.mark.parametrize(
    ("argv", "status"), [(["--help"], 0), (["-f", "x", "-p", "rounds", "t"], 2)]
)
def test_a_line_needs_no_workspace_until_the_daemon_is_asked(
    argv: list[str], status: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()

    with pytest.raises(SystemExit) as exited:
        Hmz().read(argv)

    assert exited.value.code == status


@pytest.mark.usefixtures("offline")
def test_help_loads_no_flow_and_reaches_no_daemon(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        Hmz(tmp_path).read(["--help"])

    assert exited.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "hmz exec" in help_text
    assert "none alone disables backups" in help_text
    assert "cannot be combined with named targets" in help_text


@pytest.mark.usefixtures("offline")
@pytest.mark.parametrize(
    ("argv", "backup"),
    [
        ([], None),
        (["--backup", "lab", "--backup", "home"], ("lab", "home")),
        (["--backup", "none"], ()),
    ],
)
def test_the_backup_targets_are_read_off_the_line(
    argv: list[str], backup: tuple[str, ...] | None, tmp_path: Path
) -> None:
    assert Hmz(tmp_path).read(["-f", "x", *argv, "t"]).backup == backup


@pytest.mark.usefixtures("offline")
@pytest.mark.parametrize("backup", [("none", "lab"), ("lab", "none")])
def test_none_cannot_be_combined_with_named_backup_targets(
    backup: tuple[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        Hmz(tmp_path).read(
            ["-f", "x", "--backup", backup[0], "--backup", backup[1], "t"]
        )

    output = capsys.readouterr()
    assert exited.value.code == 2
    assert output.out == ""
    assert "--backup none cannot be combined with named targets" in output.err
    assert "use --backup none alone to disable backups" in output.err
    assert "or --backup NAME to select targets" in output.err
