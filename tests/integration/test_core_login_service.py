"""The login service under a systemd user manager: what is installed runs, and what outlives it.

By `hmz-daemon service`, and over what `hmz service` of 0.5 wrote into the same file.

The manager is the test's own, a `systemd --user` with the test's home and runtime directory, in a
control group that this user's manager lends it: neither that manager's units nor its files are
touched. Where nobody's manager runs, as in a container or on a Mac, there is none to lend one.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.reach import daemon as daemon_bin
from hmz.sdk._internal.reach import local
from tests.support import homes, records
from tests.support.doubles_daemon import SAYS, Heard, hosting, project, until, written

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [
    pytest.mark.timeout(240),
    pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built"),
]

_UNIT = "hmz-daemon.service"
_SYSTEMD = Path("/usr/lib/systemd")
#: What a manager needs to come up and to end. Without the units of whoever runs the suite.
_OWN_UNITS = (
    *("default.target", "basic.target", "sockets.target", "timers.target"),
    *("paths.target", "shutdown.target", "exit.target", "systemd-exit.service"),
)


def _asks(env: dict[str, str], *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, env=env, capture_output=True, text=True, check=False, timeout=60
    )


def _lender() -> dict[str, str]:
    """The environment that reaches the user manager of whoever runs the suite."""
    if not sys.platform.startswith("linux"):
        pytest.skip("systemd is Linux's")
    if not (_SYSTEMD / "systemd").exists() or shutil.which("systemd-run") is None:
        pytest.skip("systemd is not installed")
    run = f"/run/user/{os.getuid()}"
    env = {"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": run}
    asked = _asks(env, "systemctl", "--user", "show-environment")
    if asked.returncode:
        pytest.skip(f"no systemd user manager runs for this user: {asked.stderr}")
    return env


class Login:
    """A user's session on a machine: their systemd manager, and `hmz-daemon` run beside it."""

    def __init__(self, lender: dict[str, str], units: Path) -> None:
        self._lender = lender
        self._scope = ""
        self.unit = Path.home() / ".config" / "systemd" / "user" / _UNIT
        none = units.with_name("no-generators")
        # What the manager has of the user: nothing of the shell that starts it.
        self._env = {
            "HOME": os.environ["HOME"],
            "PATH": "/usr/bin:/bin",
            "SHELL": "/bin/sh",
            "TMPDIR": os.environ["TMPDIR"],
            "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"],
            "SYSTEMD_UNIT_PATH": f"{self.unit.parent}:{units}",
            # Generators would give it `/etc/environment`, and so another home's places.
            "SYSTEMD_GENERATOR_PATH": str(none),
            "SYSTEMD_ENVIRONMENT_GENERATOR_PATH": str(none),
        }
        self.unit.parent.mkdir(parents=True)
        units.mkdir()
        none.mkdir()
        for name in _OWN_UNITS:
            shutil.copy(_SYSTEMD / "user" / name, units)

    def begins(self) -> None:
        self._scope = f"hmz-test-{uuid.uuid4().hex}.scope"
        subprocess.Popen(
            [
                *("systemd-run", "--user", "--scope", "--quiet", "--collect"),
                *("--property=Delegate=yes", f"--unit={self._scope}", "env", "-i"),
                *(f"{name}={value}" for name, value in self._env.items()),
                *(str(_SYSTEMD / "systemd"), "--user"),
            ],
            env=self._lender,
            stdin=subprocess.DEVNULL,
        )
        assert until(lambda: not self.systemctl("show-environment").returncode)
        # Where the service is written: nothing is asked of it unless that is the test's own.
        given = self.systemctl("show-environment").stdout.splitlines()
        assert f"HOME={self._env['HOME']}" in given
        assert not [one for one in given if one.startswith("XDG_CONFIG_HOME=")]

    def ends(self) -> None:
        """Ends the manager, and by force what is left of it, as the last logout does."""
        self.systemctl("exit")
        until(lambda: bool(self.systemctl("show-environment").returncode))
        _asks(
            self._lender,
            *("systemctl", "--user", "kill", "--signal=SIGKILL", self._scope),
        )

    def systemctl(self, *argv: str) -> subprocess.CompletedProcess[str]:
        return _asks(self._env, "systemctl", "--user", *argv)

    def service(
        self, doing: str, *options: str, **env: str
    ) -> subprocess.CompletedProcess[str]:
        """Has `hmz-daemon` manage its service, as from a shell of this session."""
        given = {**os.environ, **env}
        given.pop("DBUS_SESSION_BUS_ADDRESS", None)
        return _asks(given, str(daemon_bin.found()), "service", doing, *options)

    def status(self) -> dict[str, Any]:
        said = self.service("status", "--json")
        assert said.returncode == 0, said.stdout
        return json.loads(said.stdout)

    def main(self, but: int | None = None) -> int:
        """The pid of the service's process, once one other than `but` is active."""
        assert until(lambda: self.status()["pid"] not in (None, but))
        return self.status()["pid"]


@pytest.fixture
def login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Login]:
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    made = Login(_lender(), tmp_path / "units")
    # Which Python runs flows, the login shell of the user says.
    (Path.home() / ".profile").write_text(f"export HMZ_PYTHON='{sys.executable}'\n")
    try:
        made.begins()
        with hosting():
            yield made
    finally:
        made.ends()


def _daemon(but: int = 0) -> int:
    """The pid of this machine's daemon, once one other than `but` answers."""

    def answers() -> bool:
        pid = where.held(where.at()).get("pid")
        if not isinstance(pid, int) or pid == but or not where.alive(pid):
            return False
        try:
            where.connects(where.at(), 1.0).close()
        except OSError:
            return False
        return True

    assert until(answers)
    return where.held(where.at())["pid"]


def _parent(pid: int) -> int:
    said = Path(f"/proc/{pid}/stat").read_text()
    return int(said.rpartition(")")[2].split()[1])


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    at = project(tmp_path, monkeypatch)
    written(at, "says", SAYS)
    return at


def _given(pid: int, name: str) -> str | None:
    """What a process was started with for one variable.

    Of the others nothing: an assertion that fails prints what it compared.
    """
    held = Path(f"/proc/{pid}/environ").read_text().split("\0")
    said = [one.removeprefix(f"{name}=") for one in held if one.startswith(f"{name}=")]
    return said[0] if said else None


def _going() -> local.Daemon:
    """A host with an epic going, which ends once there is a file `go`."""
    held = local.host()
    heard = Heard()
    link = held.link(name="starter")
    link.heard(heard)
    assert link.start("./says", "the parser", budget={"cost": 1})["run"] == 1
    assert until(lambda: heard.of("started"))
    assert until(lambda: records.epics(Path.cwd()))
    return held


def _goes_on(held: local.Daemon, workspace: Path) -> None:
    """Checks that the epic is where it was, under the daemon there is now."""
    assert held.alive, "the host went with the service"
    assert local.host().pid == held.pid, "the next daemon started another host"
    (epic,) = records.epics(workspace)
    assert records.going(epic)


def _finishes(workspace: Path) -> None:
    (epic,) = records.epics(workspace)
    (workspace / "go").write_text("")
    assert until(lambda: not records.going(epic))
    ran = records.read(epic)
    assert ran is not None
    assert ran.how == "done"


def test_it_is_installed_started_told_of_and_removed(login: Login) -> None:
    """hmz-daemon(1), under the manager itself. REQ-DAEMON-083, REQ-DAEMON-084."""
    nothing = {"manager": "systemd", "installed": False, "enabled": False}
    nothing |= {"active": False, "pid": None, "path": str(login.unit)}
    assert login.status() == nothing

    said = login.service("install")
    assert (said.returncode, said.stdout) == (
        0,
        f"hmz-daemon service: installed {login.unit}\n",
    )
    pid = login.main()
    assert login.status() == nothing | {
        "installed": True,
        "enabled": True,
        "active": True,
        "pid": pid,
    }
    said = login.service("status")
    assert said.stdout == f"systemd service active, enabled, pid {pid} ({login.unit})\n"
    daemon = _daemon()
    assert _parent(daemon) == pid

    assert login.systemctl("stop", _UNIT).returncode == 0
    said = login.service("status")
    assert said.stdout == f"systemd service inactive, enabled ({login.unit})\n"
    assert not where.alive(daemon)

    said = login.service("uninstall")
    assert said.stdout == f"hmz-daemon service: uninstalled {login.unit}\n"
    assert login.status() == nothing
    assert login.service("uninstall").returncode == 1


def test_an_epic_goes_on_however_the_service_ends(
    login: Login, workspace: Path
) -> None:
    """REQ-DAEMON-025: under systemd, which could end all that is in the unit's control group."""
    assert login.service("install").returncode == 0
    was, first = login.main(), _daemon()
    held = _going()

    assert login.systemctl("restart", _UNIT).returncode == 0
    was, first = login.main(was), _daemon(first)
    _goes_on(held, workspace)

    # By force: the daemon it leaves behind is let be by the next one.
    os.kill(was, signal.SIGKILL)
    was = login.main(was)
    assert _daemon() == first
    _goes_on(held, workspace)
    os.kill(first, signal.SIGKILL)
    first = _daemon(first)
    assert _parent(first) == was
    _goes_on(held, workspace)

    assert login.service("uninstall").returncode == 0
    assert until(lambda: not where.alive(first))
    assert held.alive
    _goes_on(held, workspace)
    _finishes(workspace)


def test_it_starts_at_login_and_settles_what_the_logout_ended(
    login: Login, workspace: Path
) -> None:
    """REQ-DAEMON-026: systemd ends every process of a manager that ends."""
    assert login.service("install").returncode == 0
    was, first = login.main(), _daemon()
    held = _going()
    login.ends()
    assert until(lambda: not held.alive)

    login.begins()
    assert login.main(was)
    _daemon(first)
    (epic,) = records.epics(workspace)
    # Its runner is gone already: what the next daemon makes of it is written a little later.
    assert until(lambda: (ran := records.read(epic)) is not None and ran.how)
    ran = records.read(epic)
    assert ran is not None
    assert ran.how == "failed"


def test_installed_anew_it_runs_as_it_is_written_now(
    login: Login, workspace: Path
) -> None:
    """hmz-daemon(1): it starts the service with the locations of who installs it.

    Also where 0.5.0-beta.1 installed the one that runs, whose runs end as it stops.
    """
    assert login.service("install").returncode == 0
    older = [
        line
        for line in login.unit.read_text().splitlines()
        if not line.startswith(("KillMode=", "RestartSec=", 'Environment="PATH='))
    ]
    login.unit.write_text("\n".join(older) + "\n")
    assert login.systemctl("daemon-reload").returncode == 0
    assert login.systemctl("restart", _UNIT).returncode == 0
    was, first = login.main(), _daemon()
    held = _going()

    path = f"/opt/of-the-installer:{os.environ['PATH']}"
    assert login.service("install", PATH=path).returncode == 0
    now = login.main(was)
    assert _given(now, "PATH") == path
    _daemon(first)
    _goes_on(held, workspace)

    # As it runs already, it is let be.
    assert login.service("install", PATH=path).returncode == 0
    assert login.main() == now
    _finishes(workspace)


def _running(pid: int) -> list[str]:
    return Path(f"/proc/{pid}/cmdline").read_text().split("\0")[:-1]


def _runs(login: Login, program: Path) -> None:
    """Has the service there be one that runs `serve` of a program, as `hmz` 0.5 wrote it."""
    environment = "\n".join(
        f'Environment="{name}={os.environ[name]}"'
        for name in ("PATH", "TMPDIR", "XDG_RUNTIME_DIR", *homes.BASES)
        if name in os.environ
    )
    login.unit.write_text(
        "[Unit]\nDescription=hmz service\n\n"
        f"[Service]\n{environment}\n"
        f'ExecStart="/bin/sh" "-c" "exec \\"$$0\\" \\"$$@\\"" "{program}" "serve"\n'
        "Restart=always\nRestartSec=5\nKillMode=process\nOOMPolicy=continue\n\n"
        "[Install]\nWantedBy=default.target\n"
    )
    assert login.systemctl("daemon-reload").returncode == 0
    assert login.systemctl("enable", "--now", _UNIT).returncode == 0


def test_one_of_an_hmz_daemon_in_another_place_is_taken_over(
    login: Login, workspace: Path, tmp_path: Path
) -> None:
    """REQ-DAEMON-083 (Another service is there), REQ-DAEMON-084."""
    daemon = daemon_bin.found()
    assert daemon is not None
    elsewhere = tmp_path / "elsewhere" / "hmz-daemon"
    elsewhere.parent.mkdir()
    elsewhere.symlink_to(daemon)
    _runs(login, elsewhere)
    was, before = login.main(), _daemon()
    assert _running(was) == [str(elsewhere), "serve"]
    assert _parent(before) == was
    held = _going()

    assert login.service("install").returncode == 0
    now, after = login.main(was), _daemon(before)
    assert _parent(after) == now
    assert _running(now) == [str(daemon), "serve"]
    _goes_on(held, workspace)

    assert login.service("uninstall").returncode == 0
    assert not login.unit.exists()
    assert until(lambda: not where.alive(after))
    _goes_on(held, workspace)
    _finishes(workspace)


def test_one_of_0_5_that_no_longer_starts_runs_once_it_is_installed_again(
    login: Login,
) -> None:
    """`hmz` has no such command any more: installed anew, the service runs."""
    _runs(login, Path(sys.executable).parent / "hmz")
    ended = ("show", "--property=ExecMainStatus", "--value", _UNIT)
    assert until(lambda: login.systemctl(*ended).stdout.strip() == "2")

    assert login.service("install").returncode == 0
    pid = login.main()
    assert _running(pid) == [str(daemon_bin.found()), "serve"]
    assert _parent(_daemon()) == pid
    told = login.status()
    assert (told["enabled"], told["active"]) == (True, True)


def test_one_installed_half_way_is_started_anew_by_the_next_install(
    login: Login, tmp_path: Path
) -> None:
    """hmz-daemon(1): 1 where the manager fails, and 0 only once it runs as it is written."""
    programs = tmp_path / "programs"
    programs.mkdir()
    fails = tmp_path / "fails"
    fake = programs / "systemctl"
    fake.write_text(
        f"#!/bin/sh\n[ ! -e '{fails}' ] || case $* in *enable*) exit 1;; esac\n"
        'exec /usr/bin/systemctl "$@"\n'
    )
    fake.chmod(0o755)
    assert login.service("install").returncode == 0
    was, first = login.main(), _daemon()

    path = f"{programs}:{os.environ['PATH']}"
    fails.touch()
    assert login.service("install", PATH=path).returncode == 1
    assert login.main() == was
    fails.unlink()
    said = login.service("install", PATH=path)
    assert (said.returncode, said.stderr) == (0, "")
    now = login.main(was)
    assert _given(now, "PATH") == path
    _daemon(first)
    asked = login.systemctl("show", "--property=NeedDaemonReload", _UNIT)
    assert asked.stdout == "NeedDaemonReload=no\n"

    assert login.service("install", PATH=path).returncode == 0
    assert login.main() == now


def test_installed_by_several_at_once_it_runs_as_it_is_written(login: Login) -> None:
    """hmz-daemon(1): each says it is installed, and the last of them is what there is."""
    assert login.service("install").returncode == 0
    login.main()
    paths = [f"{'/of/another' * n}:{os.environ['PATH']}" for n in (1, 9, 3, 14)]
    with ThreadPoolExecutor() as pool:
        going = [pool.submit(login.service, "install", PATH=one) for one in paths]
        said = [one.result() for one in going]
    assert [(one.returncode, one.stderr) for one in said] == [(0, "")] * len(paths)

    written = login.unit.read_text()
    (path,) = [one for one in paths if f'Environment="PATH={one}"' in written]
    assert _given(login.main(), "PATH") == path
    # As a whole: the same install once more finds nothing to do.
    was = login.main()
    assert login.service("install", PATH=path).returncode == 0
    assert login.main() == was
    assert login.unit.read_text() == written


def test_one_that_is_masked_is_not_installed(login: Login) -> None:
    """hmz-daemon(1): and `uninstall` leaves the mask, which is no service of its making."""
    assert login.systemctl("mask", _UNIT).returncode == 0
    assert login.unit.is_symlink()
    assert login.status()["installed"] is False
    said = login.service("install")
    assert (said.returncode, "masked" in said.stderr) == (1, True), said.stderr
    assert login.service("uninstall").returncode == 1
    assert login.unit.is_symlink()


def test_without_its_manager_it_says_so(login: Login) -> None:
    """hmz-daemon(1): 1 where the service manager fails, and the file is as it was."""
    assert login.service("install").returncode == 0
    login.ends()
    assert until(lambda: bool(login.systemctl("show-environment").returncode))
    for doing in ("status", "uninstall"):
        said = login.service(doing)
        assert (said.returncode, said.stdout) == (1, "")
        assert said.stderr.startswith("hmz-daemon service: ")
        assert login.unit.exists()
