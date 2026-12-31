"""Unit tests for meta, launcher, frontend, control-plane, and connector CLI commands."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import importlib.metadata
import json
import os
import platform
import plistlib
import signal
import socket
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.sdk._internal.where as _hmz_where
from hmz.cli import main, tree
from hmz.sdk import Refused

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


def test_version_is_what_its_page_says(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-version(1); the probe of another machine reads the first of these."""

    def named(name: str, version: str) -> types.SimpleNamespace:
        return types.SimpleNamespace(metadata={"Name": name}, version=version)

    every = [
        named("hmz", "1.2.3"),
        named("hmz-sdk", "1.2.3"),
        named("hmz-cli", "1.2.3"),
        named("hmz-of-somebody", "7"),
        named("coganchor", "8"),
    ]
    held = {one.metadata["Name"]: one.version for one in every}

    def version(name: str) -> str:
        if name in held:
            return held[name]
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr("hmz.cli.version.pkg_version", version)
    monkeypatch.setattr("hmz.cli.version.distributions", lambda: every)
    # No program is asked anything: `effects.yaml` lists none for it.
    monkeypatch.setattr(subprocess, "Popen", mock.Mock(side_effect=AssertionError))

    system = os.uname()
    here = f"{system.sysname} {system.release} {system.machine}"

    for line in (["version"], ["--version"], ["version", "--no-color"]):
        assert main(line) == 0
        assert capsys.readouterr() == ("hmz 1.2.3\n", "")

    for quiet in ("-q", "--quiet"):
        assert main(["version", quiet]) == 0
        assert capsys.readouterr() == ("1.2.3\n", "")

    for verbose in ("-v", "--verbose"):
        assert main(["version", verbose]) == 0
        first, *rest = capsys.readouterr().out.splitlines()
        assert first == "hmz 1.2.3"
        assert [one.split() for one in rest] == [
            ["hmz-cli", "1.2.3"],
            ["hmz-sdk", "1.2.3"],
            ["Python", platform.python_version()],
            ["platform", *here.split()],
        ]

    assert main(["version", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "version": "1.2.3",
        "python": platform.python_version(),
        "platform": here,
        "packages": {"hmz-cli": "1.2.3", "hmz-of-somebody": "7", "hmz-sdk": "1.2.3"},
    }


@pytest.mark.parametrize("extras", [("tui", "web"), ("web",), ()])
def test_bare_hmz_says_which_extras_are_installed(
    extras: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz(1): "an overview of installed plugins and extras"."""
    # A package that is installed registers its command.
    there = dict.fromkeys(("version", "ctl", *extras))
    monkeypatch.setattr("hmz.cli.discovered_commands", lambda: there)
    assert main([]) == 0
    (said,) = (
        one
        for one in capsys.readouterr().out.splitlines()
        if one.startswith("Installed extras:")
    )
    assert said == f"Installed extras: {', '.join(extras) or 'none'}"


def _machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """This machine's directory, made as one of the test's own."""
    run = tmp_path / "run"
    (run / "hmz").mkdir(mode=0o700, parents=True)
    run.chmod(0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    return run / "hmz"


@pytest.fixture
def controller(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> mock.MagicMock:
    """A controller that is reached, with one harness installed, and directories of its own."""
    for name in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    client = mock.MagicMock()
    client.__enter__.return_value = client
    client.__exit__.return_value = None
    client.standing = ""
    client.harnesses.skills.return_value = [
        types.SimpleNamespace(name="claude", installed=True),
        types.SimpleNamespace(name="codex", installed=False),
    ]
    client.envdrivers.list.return_value = types.SimpleNamespace(
        drivers=(types.SimpleNamespace(id="local"), types.SimpleNamespace(id="ssh")),
        skipped=(),
    )
    for way in ("local", "named"):
        monkeypatch.setattr(
            f"hmz.sdk.client.Client.{way}", mock.Mock(return_value=client)
        )
    return client


@pytest.fixture
def shut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A directory nobody may look in, of which the oldest Python taken says so by raising.

    Python 3.13's `Path` does: later ones say that nothing is there.
    """
    held = tmp_path / "shut"
    for name in ("exists", "is_dir", "is_file"):
        looks = getattr(Path, name)

        def refuses(at: Path, *args: Any, looks: Any = looks, **kwargs: Any) -> bool:
            if held in at.parents:
                raise PermissionError(errno.EACCES, "Permission denied", str(at))
            return looks(at, *args, **kwargs)

        monkeypatch.setattr(Path, name, refuses)
    return held


def _checks(
    capsys: pytest.CaptureFixture[str], *argv: str, status: int = 0
) -> dict[str, dict[str, str]]:
    """What `hmz doctor --json` says of each check, by its name."""
    assert main(["doctor", "--json", *argv]) == status
    said = json.loads(capsys.readouterr().out)
    assert set(said) == {"ok", "checks"}
    assert said["ok"] is (status == 0)
    return {one["name"]: one for one in said["checks"]}


@pytest.mark.usefixtures("controller")
def test_doctor_json_reports_checks(capsys: pytest.CaptureFixture[str]) -> None:
    said = _checks(capsys)
    assert {
        "packages",
        "connectors",
        "storage",
        "settings",
        "sockets",
        "daemon",
        "coganchor",
        "service",
        "controller",
        "harnesses",
        "env-drivers",
    } == set(said)
    # hmz-doctor(1): what each check has. A script reads these names.
    for one in said.values():
        assert set(one) - {"hint"} == {"name", "status", "summary"}, one
        assert one["status"] in ("ok", "warn", "fail"), one
        assert all(isinstance(each, str) and each for each in one.values()), one


def test_doctor_modifies_no_files(
    controller: mock.MagicMock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    said = _checks(capsys)
    controller.harnesses.skills.assert_called_once()
    assert [one.name for one in tmp_path.rglob("*")] == ["run"]
    assert said["storage"]["status"] == "ok"


@pytest.mark.usefixtures("controller")
def test_doctor_says_which_storage_directories_are_not_there(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    storage = _checks(capsys)["storage"]["summary"]
    assert "can be used" not in storage
    assert "not there yet: config, data, state, cache, machine" in storage

    (tmp_path / "data" / "hmz").mkdir(parents=True)
    (tmp_path / "data" / "hmz").chmod(0o700)
    storage = _checks(capsys)["storage"]["summary"]
    assert "data directory can be used" in storage
    assert "not there yet: config, state, cache, machine" in storage


@pytest.mark.usefixtures("controller")
def test_doctor_looks_at_the_cache_directory_and_at_nothing_in_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-doctor(1) names it beside the others; `effects.yaml` opens the directory alone."""
    at = tmp_path / "cache" / "hmz"
    at.mkdir(parents=True)
    at.chmod(0o700)
    (at / "shut").mkdir(mode=0o000)
    storage = _checks(capsys)["storage"]
    assert storage["status"] == "ok"
    assert "cache directory can be used" in storage["summary"]
    assert "not there yet: config, data, state, machine" in storage["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.skipif(os.getuid() == 0, reason="root may write anywhere")
def test_doctor_fails_a_machine_directory_that_cannot_be_made(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "run").chmod(0o500)
    try:
        storage = _checks(capsys, status=1)["storage"]
    finally:
        (tmp_path / "run").chmod(0o700)
    assert storage["status"] == "fail"
    assert f"{tmp_path / 'run' / 'hmz'} cannot be made" in storage["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.skipif(os.getuid() == 0, reason="root may look anywhere")
@pytest.mark.parametrize("mode", [0o600, 0o000])
def test_doctor_reports_a_machine_directory_that_cannot_be_looked_in(
    mode: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    at = tmp_path / "run" / "hmz"
    at.mkdir(mode=0o700)
    at.chmod(mode)
    try:
        said = _checks(capsys, status=1)
    finally:
        at.chmod(0o700)
    assert said["storage"]["status"] == said["sockets"]["status"] == "fail"
    assert str(at) in said["sockets"]["summary"]


@pytest.mark.usefixtures("controller")
def test_the_setting_connector_names_the_program_before_the_path_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`settings.schema.json`: absent, or naming no file, it is the first of this version."""
    from hmz.sdk._internal.reach import connector as connector_bin
    from hmz.sdk._internal.reach import daemon

    monkeypatch.setattr(connector_bin, "_target", lambda: None)
    on_path, named = tmp_path / "bin" / "hmz-connector", tmp_path / "home" / "other"
    for one in (on_path, named):
        one.parent.mkdir()
        one.write_text(f"#!/bin/sh\necho hmz-connector {daemon.version()}\n")
        one.chmod(0o755)
    monkeypatch.setenv("PATH", str(on_path.parent))
    monkeypatch.setenv("HOME", str(named.parent))
    at = tmp_path / "config" / "hmz" / "settings.toml"
    at.parent.mkdir(parents=True)
    for said, found in (
        ("", on_path),
        (f'connector = "{named}"\n', named),
        ('connector = "~/other"\n', named),
        ('connector = "~/none"\n', on_path),
    ):
        at.write_text(said)
        assert f"found at {found} " in _checks(capsys)["connectors"]["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.parametrize("key", ["connector", "coganchor"])
def test_doctor_takes_a_program_of_a_user_there_is_none_of_for_none(
    key: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    at = tmp_path / "config" / "hmz" / "settings.toml"
    at.parent.mkdir(parents=True)
    at.write_text(f'{key} = "~nosuchuser/x"\n')
    said = _checks(capsys)
    assert "nosuchuser" not in said[f"{key}s" if key == "connector" else key]["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.parametrize("key", ["connector", "coganchor"])
def test_doctor_takes_a_program_nobody_may_look_for_for_none(
    key: str, shut: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    at = tmp_path / "config" / "hmz" / "settings.toml"
    at.parent.mkdir(parents=True)
    at.write_text(f'{key} = "{shut / key}"\n')
    said = _checks(capsys)
    assert str(shut) not in said[f"{key}s" if key == "connector" else key]["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="of systemd")
def test_doctor_says_why_it_cannot_look_for_the_login_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    looks = Path.stat

    def refuses(at: Path, *args: Any, **kwargs: Any) -> os.stat_result:
        if at.name == "hmz-daemon.service":
            raise PermissionError(errno.EACCES, "Permission denied", str(at))
        return looks(at, *args, **kwargs)

    assert _checks(capsys)["service"]["summary"] == "not installed"
    monkeypatch.setattr(Path, "stat", refuses)
    said = _checks(capsys)["service"]
    assert (said["status"], "Permission denied" in said["summary"]) == ("warn", True)


def test_doctor_waits_for_a_harness_driver_as_long_as_the_controller_does(
    controller: mock.MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    """The controller answers without a driver that says nothing for 60 seconds."""
    controller.harnesses.skills.side_effect = TimeoutError("no answer")
    said = _checks(capsys)
    assert controller.harnesses.skills.call_args.kwargs["wait"] > 60
    assert said["harnesses"]["status"] == "warn"
    assert "did not say" in said["harnesses"]["summary"]
    # That it is silent about one is no silence about the other.
    assert said["env-drivers"] == {
        "name": "env-drivers",
        "status": "ok",
        "summary": "available: local, ssh",
    }


@pytest.mark.usefixtures("controller")
@pytest.mark.parametrize(
    ("version", "release", "gives"),
    [
        ("0.6.0", "0.6.0", "run `hmz update --programs`"),
        ("0.6.0a1", "0.6.0-alpha.1", "run `hmz update --programs`"),
        ("0.6.0b1", "0.6.0-beta.1", "run `hmz update --programs`"),
        ("0.0.0", "0.0.0", "cargo build --locked -p coganchor"),
    ],
)
def test_doctor_finds_the_coganchor_that_agents_are_run_with(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    version: str,
    release: str,
    gives: str,
) -> None:
    """The one the setting names, else this release's for this machine; not one on `PATH`."""
    installed = importlib.metadata.version
    # What `packages` asks, which keeps the one there is as it is first imported.
    monkeypatch.setattr("hmz.cli.version.pkg_version", installed)

    def said_of(name: str) -> str:
        # Every package of a release is of its version, and the SDK's says which programs.
        return version if name in ("hmz-cli", "hmz-sdk") else installed(name)

    monkeypatch.setattr(importlib.metadata, "version", said_of)
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    monkeypatch.setattr("hmz.cli._internal.coganchor._target", lambda: None)
    other = tmp_path / "path" / "coganchor"
    other.parent.mkdir()
    other.write_text("#!/bin/sh\n")
    other.chmod(0o755)
    monkeypatch.setenv("PATH", str(other.parent))
    missing = _checks(capsys)["coganchor"]
    assert missing["status"] == "warn"
    # The daemon runs it, and no fence here does.
    assert str(other) in missing["summary"]
    assert "agents on this machine cannot be fenced" in missing["summary"]
    assert "the setting `coganchor`" in missing["hint"]
    assert gives in missing["hint"]

    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    missing = _checks(capsys)["coganchor"]
    assert missing["status"] == "warn"
    assert "no coganchor is built for this machine" in missing["summary"]
    assert "the setting `coganchor`" in missing["hint"]
    assert gives in missing["hint"]

    programs = tmp_path / "data" / "hmz" / "programs"
    built = programs / release / "bin" / "linux-aarch64" / "coganchor"
    for at in (built, programs / "0.5.9" / "bin" / "linux-aarch64" / "coganchor"):
        at.parent.mkdir(parents=True)
        at.touch()
    said = _checks(capsys)["coganchor"]
    assert (said["status"], said["summary"]) == ("ok", f"found at {built}")

    settings = tmp_path / "config" / "hmz" / "settings.toml"
    settings.parent.mkdir(parents=True)
    settings.write_text(f'coganchor = "{other}"\n')
    assert _checks(capsys)["coganchor"]["summary"] == f"found at {other}"


@pytest.mark.usefixtures("controller")
@pytest.mark.skipif(os.getuid() == 0, reason="root may write anywhere")
@pytest.mark.parametrize("kind", ["config", "data", "state", "cache"])
def test_doctor_fails_a_storage_directory_that_cannot_be_written(
    kind: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    at = tmp_path / kind / "hmz"
    at.mkdir(parents=True)
    at.chmod(0o500)
    try:
        storage = _checks(capsys, status=1)["storage"]
    finally:
        at.chmod(0o700)
    assert storage["status"] == "fail"
    assert str(at) in storage["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.parametrize("kind", ["data", "cache", "run"])
def test_doctor_fails_a_storage_directory_that_leads_nowhere(
    kind: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    at = tmp_path / kind / "hmz"
    at.parent.mkdir(exist_ok=True)
    at.symlink_to(tmp_path / "gone")
    storage = _checks(capsys, status=1)["storage"]
    assert storage["status"] == "fail"
    assert str(at) in storage["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.parametrize("kind", ["data", "cache"])
def test_doctor_warns_of_a_storage_directory_others_can_write(
    kind: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    at = tmp_path / kind / "hmz"
    at.mkdir(parents=True)
    at.chmod(0o777)
    storage = _checks(capsys)["storage"]
    assert storage["status"] == "warn"
    assert str(at) in storage["summary"]


@pytest.mark.usefixtures("controller")
@pytest.mark.parametrize(
    ("held", "status", "code"),
    [
        ("name = ", "fail", 1),
        ('daemons = [{name = "gpu", routes = ["nowhere"]}]', "warn", 0),
        ('daemons = [{name = "gpu", routes = ["ssh://box"]}]', "ok", 0),
    ],
)
def test_doctor_reads_the_settings_and_the_registry_in_them(
    held: str,
    status: str,
    code: int,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    at = tmp_path / "config" / "hmz" / "settings.toml"
    at.parent.mkdir(parents=True)
    at.write_text(held)
    assert _checks(capsys, status=code)["settings"]["status"] == status
    assert at.read_text() == held


def test_doctor_reports_the_harnesses_and_env_drivers_of_the_controller(
    controller: mock.MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    said = _checks(capsys)
    assert said["harnesses"]["status"] == said["env-drivers"]["status"] == "ok"
    assert "claude" in said["harnesses"]["summary"]
    assert "codex" not in said["harnesses"]["summary"]
    assert "local, ssh" in said["env-drivers"]["summary"]

    controller.harnesses.skills.return_value = []
    controller.envdrivers.list.return_value.skipped = (
        types.SimpleNamespace(at="/drivers/bad", why="its hmz.toml cannot be read"),
    )
    said = _checks(capsys)
    assert said["harnesses"]["status"] == said["env-drivers"]["status"] == "warn"
    assert "/drivers/bad" in said["env-drivers"]["summary"]
    assert "its hmz.toml cannot be read" in said["env-drivers"]["summary"]


def test_doctor_says_that_a_controller_refused_to_answer_of_its_harnesses(
    controller: mock.MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    controller.harnesses.skills.side_effect = Refused("a driver is broken", code=500)
    said = _checks(capsys)
    assert said["harnesses"]["status"] == "warn"
    assert "a driver is broken" in said["harnesses"]["summary"]
    assert said["env-drivers"]["status"] == "ok"


@pytest.mark.usefixtures("controller")
def test_doctor_fails_packages_of_more_than_one_version(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    held = {"hmz": "1.0.0", "hmz-tui": "0.9.0", "hmz-of-somebody": "7"}
    monkeypatch.setattr("hmz.cli.doctor.installed_packages", lambda: held)
    packages = _checks(capsys, status=1)["packages"]
    assert packages["status"] == "fail"
    assert "hmz-tui 0.9.0" in packages["summary"]
    assert "somebody" not in packages["summary"]


@pytest.mark.usefixtures("controller")
def test_doctor_looks_at_the_login_service_of_this_machine_alone(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert "service" in _checks(capsys, "-t", "local")
    assert "service" not in _checks(capsys, "-t", "gpu")


@pytest.mark.usefixtures("controller")
def test_doctor_quiet_shows_only_what_fails_or_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    every = _checks(capsys)
    quiet = _checks(capsys, "--quiet")
    assert quiet == {name: one for name, one in every.items() if one["status"] != "ok"}
    assert "controller" not in quiet

    at = tmp_path / "data" / "hmz"
    at.mkdir(parents=True)
    at.chmod(0o777)
    assert main(["doctor", "-q"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith("[WARN] storage: ") for line in lines)
    assert not [line for line in lines if line.startswith("[OK")]


@pytest.mark.usefixtures("controller")
def test_doctor_verbose_has_full_paths_and_versions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert str(tmp_path) not in _checks(capsys)["storage"]["summary"]
    said = _checks(capsys, "--verbose")
    for kind in ("config", "data", "state", "cache", "run"):
        assert str(tmp_path / kind / "hmz") in said["storage"]["summary"]
    assert str(tmp_path / "run/hmz/daemon.sock") in said["sockets"]["summary"]
    assert (
        f"hmz-cli {importlib.metadata.version('hmz-cli')}"
        in (said["packages"]["summary"])
    )


def test_doctor_unreachable_target_exits_3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "hmz.sdk.client.Client.named",
        mock.Mock(side_effect=OSError("connection refused")),
    )

    said = _checks(capsys, "-t", "gpu", status=3)
    assert said["controller"]["status"] == "fail"
    assert said["harnesses"]["status"] == said["env-drivers"]["status"] == "warn"


@pytest.mark.usefixtures("controller")
@pytest.mark.parametrize("argv", [(), ("-t", "local")], ids=["default", "asked"])
def test_doctor_exits_1_where_this_machine_s_controller_is_not_reached(
    argv: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz-doctor(1): 3 is for a remote target; here a required check failed."""
    monkeypatch.setattr(
        "hmz.sdk.client.Client.local",
        mock.Mock(side_effect=OSError("connection refused")),
    )
    assert _checks(capsys, *argv, status=1)["controller"]["status"] == "fail"


def test_connector_list_and_dispatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    called: list[list[str]] = []

    import os
    import subprocess
    from pathlib import Path

    from hmz.sdk._internal.reach import connector as connector_bin
    from hmz.sdk._internal.reach import local

    monkeypatch.setattr(
        connector_bin, "found", lambda: Path("/usr/local/bin/hmz-connector")
    )

    def fake_execve(_path: str, argv: list[str], _env: dict[str, str]) -> None:
        called.append(argv)

    def fake_run(argv: list[str], **_kwargs: Any) -> Any:
        called.append(argv)
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(os, "execve", fake_execve)
    monkeypatch.setattr(subprocess, "run", fake_run)

    assert main(["connector", "list", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    by_kind = {item["kind"]: item["installed"] for item in data["connectors"]}
    assert by_kind == {"p2p": True, "stdio": True, "tcp": True}

    started: list[int] = []

    monkeypatch.setattr(local, "start", lambda: started.append(len(called)))
    assert main(["connector", "stdio", "--route", "unix:"]) == 0
    assert called == [["/usr/local/bin/hmz-connector", "stdio", "--route", "unix:"]]
    assert started == [0]  # before it is carried to

    # A route elsewhere, and what is no session, start none.
    for rest in (["--route", "ssh://box"], ["--route", "unix:/s"], ["--help"]):
        assert main(["connector", "stdio", *rest]) == 0
    assert (len(started), len(called)) == (1, 4)

    # One of an older Humanize answers its clients itself.
    monkeypatch.setattr(
        local, "start", mock.Mock(side_effect=OSError(errno.EADDRINUSE, "older"))
    )
    assert main(["connector", "stdio"]) == 0
    assert len(called) == 5

    # What does not come up is said at once, and nothing is carried to it.
    monkeypatch.setattr(local, "start", mock.Mock(side_effect=OSError("no room")))
    assert main(["connector", "stdio"]) == 1
    said = capsys.readouterr()
    assert said.err == "hmz: the daemon cannot be reached: no room\n"
    assert (said.out, len(called)) == ("", 5)

    # Missing hmz-connector binary exits 4 with actionable GitHub Release install hint.
    monkeypatch.setattr(connector_bin, "found", lambda: None)

    assert main(["connector", "tcp"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector is not installed" in err
    assert "releases" in err

    # The options every command takes are this one's, and the program is given none of them.
    called.clear()
    monkeypatch.setattr(local, "start", lambda: started.append(len(called)))
    ours = ["-q", "--quiet", "-v", "--verbose", "--no-color"]
    monkeypatch.setattr(
        connector_bin, "found", lambda: Path("/usr/local/bin/hmz-connector")
    )
    begun = len(started)
    assert main(["connector", "stdio", *ours]) == 0
    assert len(started) == begun + 1  # it is this machine's controller all the same
    assert main(["connector", "stdio", "-q", "--route", "-v", "-v"]) == 0
    assert main(["connector", "tcp", "-q", "127.0.0.1:1", "--no-color"]) == 0
    assert main(["connector", "tcp", "--", "-q"]) == 0
    assert main(["connector", "p2p", "-v"]) == 0
    assert main(["connector", "p2p", "-qh"]) == 0
    assert [one[1:] for one in called] == [
        ["stdio"],
        ["stdio", "--route", "-v"],
        ["tcp", "127.0.0.1:1"],
        ["tcp", "--", "-q"],
        ["p2p"],
        ["p2p", "-h"],
    ]
    monkeypatch.setattr(connector_bin, "found", lambda: None)

    # Under --json, emits error schema with code 501.
    assert main(["connector", "p2p", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == 501
    assert "hmz-connector" in payload["error"]["message"]

    # Missing stdio connector exits 4 with hmz-connector hint.
    assert main(["connector", "stdio"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector is not installed" in err

    # Unknown connector exits 2.
    assert main(["connector", "unknown"]) == 2


def test_what_is_slow_to_say_hello_is_carried_to_all_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client at the other end is the one to wait for it: `connector stdio` says nothing."""
    from hmz.sdk._internal.reach import connector as connector_bin
    from hmz.sdk._internal.reach import local

    machine = _machine(monkeypatch, tmp_path)
    (machine / _hmz_where.RECORD).write_text(json.dumps({"pid": os.getpid()}))
    monkeypatch.setattr(connector_bin, "found", lambda: tmp_path / "hmz-connector")
    carried = mock.Mock()
    monkeypatch.setattr(os, "execve", carried)
    # Were it to be said hello, there would be no answer to be had.
    monkeypatch.setattr(local, "_PATIENCE", 0.5)
    with socket.socket(socket.AF_UNIX) as listening:
        with _hmz_where.reached(machine) as reaching:
            listening.bind(reaching)
        listening.listen()
        assert main(["connector", "stdio"]) == 0
    carried.assert_called_once()


def test_ctl_run_status_stop_and_runners(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    assert main(["ctl", "--help"]) == 0
    assert "runners" in capsys.readouterr().out

    # ctl run execs the standalone hmz-daemon binary when installed.
    import os
    from pathlib import Path

    from hmz.sdk._internal.reach import daemon as daemon_bin

    monkeypatch.setattr(daemon_bin, "found", lambda: Path("/usr/local/bin/hmz-daemon"))
    execd: list[tuple[str, list[str]]] = []

    def fake_execve(path: str, argv: list[str], _env: dict[str, str]) -> None:
        execd.append((path, argv))

    monkeypatch.setattr(os, "execve", fake_execve)
    assert main(["ctl", "run"]) == 0
    assert execd == [
        ("/usr/local/bin/hmz-daemon", ["/usr/local/bin/hmz-daemon", "run"])
    ]

    # Each of them exits 4 where hmz-daemon is absent.
    there = daemon_bin.found
    monkeypatch.setattr(daemon_bin, "found", lambda: None)
    for one in ("run", "status", "stop", "runners"):
        assert main(["ctl", one]) == 4
        said = capsys.readouterr()
        assert said.out == ""
        assert said.err.startswith(f"hmz ctl {one}: hmz-daemon is not installed")
    for one in ("status", "stop", "runners"):
        assert main(["ctl", one, "--json"]) == 4
        assert json.loads(capsys.readouterr().out)["error"]["code"] == 501
    # One that runs, or is on another machine, is asked and stopped without it.
    silent = mock.Mock(side_effect=TimeoutError)
    with monkeypatch.context() as patch:
        patch.setattr("hmz.cli.ctl._probed", silent)
        patch.setattr("hmz.sdk.client.Client.local", silent)
        patch.setattr("hmz.sdk.client.Client.named", mock.Mock(side_effect=LookupError))
        for line in (["status"], ["stop"], ["runners"]):
            assert main(["ctl", *line, "--json"]) == 3
            assert json.loads(capsys.readouterr().out)["error"]["code"] in (503, 504)
        patch.setattr("hmz.cli.ctl._probed", lambda: {"running": False})
        assert main(["ctl", "runners", "-t", "far", "--json"]) == 1
        assert json.loads(capsys.readouterr().out)["error"]["code"] == 404
    monkeypatch.setattr(daemon_bin, "found", there)

    # ctl status reports not running with exit 3.
    machine = _machine(monkeypatch, tmp_path)

    def _no_held(_at: object) -> dict[str, object]:
        return {}

    monkeypatch.setattr(_hmz_where, "held", _no_held)
    assert main(["ctl", "status", "--json"]) == 3
    status = json.loads(capsys.readouterr().out)
    assert status["running"] is False
    assert status["socket"] == str(machine / "daemon.sock")

    # ctl stop refuses where none runs, and exits 3 for one there that does not answer.
    assert main(["ctl", "stop", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == 0
    monkeypatch.setattr(
        _hmz_where, "held", mock.Mock(return_value={"pid": os.getpid()})
    )
    monkeypatch.setattr(_hmz_where, "connects", mock.Mock(side_effect=TimeoutError()))
    assert main(["ctl", "stop", "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["error"]["code"] == 504

    # ctl runners lists hosts from controller.
    fake_client = mock.MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.__exit__.return_value = None
    fake_client.hosts.list.return_value = [
        types.SimpleNamespace(
            workspace="/w", slot="", pid=123, started="2026-01-01T00:00:00Z"
        )
    ]
    fake_client.hosts.running.return_value = []
    monkeypatch.setattr(
        "hmz.sdk.client.Client.local", mock.Mock(return_value=fake_client)
    )
    assert main(["ctl", "runners", "--json"]) == 0
    runners = json.loads(capsys.readouterr().out)["runners"]
    assert len(runners) == 1
    assert runners[0]["workspace"] == "/w"


@pytest.mark.parametrize(
    ("fault", "status", "code"),
    [
        (Refused("not for you", code=403), 1, 403),
        (Refused("the daemon went away", code=503), 3, 503),
        (TimeoutError("no answer"), 3, 504),
        (ConnectionResetError("gone"), 3, 503),
    ],
)
def test_ctl_runners_says_why_the_controller_did_not_list_them(
    fault: Exception,
    status: int,
    code: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = mock.MagicMock()
    client.__enter__.return_value = client
    client.__exit__.return_value = None
    client.hosts.running.side_effect = fault
    monkeypatch.setattr("hmz.sdk.client.Client.local", mock.Mock(return_value=client))
    monkeypatch.setattr(
        "hmz.sdk._internal.reach.daemon.found", lambda: Path("/hmz-daemon")
    )
    assert main(["ctl", "runners", "--json"]) == status
    error = json.loads(capsys.readouterr().out)["error"]
    assert (error["code"], str(fault) in error["message"]) == (code, True)
    assert main(["ctl", "runners"]) == status
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith("hmz ctl runners: ")
    assert str(fault) in said.err


def _leaves_at(method: str, far: socket.socket) -> None:
    """Answers hello and each call as a controller does, and ends the session at `method`."""
    with far, far.makefile("rw", encoding="utf-8") as lines:
        for line in lines:
            asked = json.loads(line)
            if asked["method"] == method:
                return
            result: dict[str, Any] = (
                {"version": "9.9", "protocol": asked["params"]["protocol"]}
                if asked["method"] == "session.hello"
                else {"held": [], "running": []}
            )
            answer: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": asked["id"],
                "result": result,
            }
            lines.write(json.dumps(answer) + "\n")
            lines.flush()


@pytest.mark.parametrize("method", ["hosts.list", "hosts.running"])
def test_ctl_status_of_a_controller_that_ends_the_session_is_one_not_reached(
    method: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz(1), EXIT STATUS: 3 is a target disconnected during a call."""
    state = {"running": True, "pid": 7, "socket": "/s", "ingress": "/i"}
    monkeypatch.setattr("hmz.cli.ctl._probed", lambda: state)

    def connects(_at: Path, _seconds: float) -> socket.socket:
        near, far = socket.socketpair()
        threading.Thread(target=_leaves_at, args=(method, far), daemon=True).start()
        return near

    monkeypatch.setattr(_hmz_where, "connects", connects)
    assert main(["ctl", "status", "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["error"]["code"] == 503
    assert main(["ctl", "status"]) == 3
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith("hmz ctl status: ")


def test_what_the_system_refuses_ctl_stop_has_the_code_0(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """hmz(1): the command itself refuses it, and no controller answered a code."""
    _machine(monkeypatch, tmp_path)
    monkeypatch.setattr(
        _hmz_where, "held", mock.Mock(return_value={"pid": os.getpid()})
    )
    monkeypatch.setattr(_hmz_where, "connects", mock.Mock())
    kills = mock.Mock(side_effect=PermissionError(errno.EPERM, "not permitted"))
    monkeypatch.setattr(os, "kill", kills)
    assert main(["ctl", "stop", "--json"]) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == 0
    assert "not permitted" in error["message"]


def _fills(at: Path, waiting: contextlib.ExitStack[Any]) -> None:
    """Connects to a socket that accepts nobody until it takes no more."""
    while True:
        one = waiting.enter_context(socket.socket(socket.AF_UNIX))
        one.setblocking(False)
        try:
            one.connect(str(at))
        except BlockingIOError:
            return


@pytest.fixture
def unusable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """What stands where this machine's directory is to be, and is not one of this user's."""
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    (run / "hmz").write_text("")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    return run / "hmz"


@pytest.mark.skipif(sys.platform == "win32", reason="no such directory there")
@pytest.mark.parametrize("command", ["status", "stop"])
def test_ctl_says_that_the_machine_s_directory_cannot_be_used(
    command: str, unusable: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    why = f"{unusable} is not a directory only this user can write; remove it"

    assert main(["ctl", command]) == 3
    said = capsys.readouterr()
    assert (said.out, said.err) == ("", f"hmz ctl {command}: {why}\n")

    assert main(["ctl", command, "--json"]) == 3
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 503, "message": why}
    }


@pytest.mark.skipif(sys.platform == "win32", reason="no such directory there")
def test_doctor_fails_the_sockets_of_a_machine_s_directory_that_cannot_be_used(
    unusable: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["doctor", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False
    (sockets,) = (one for one in data["checks"] if one["name"] == "sockets")
    assert (sockets["status"], sockets["summary"]) == (
        "fail",
        f"{unusable} is not a directory only this user can write; remove it",
    )


@pytest.mark.skipif(sys.platform != "linux", reason="refused there as by nobody")
@pytest.mark.parametrize("filled", ["before", "as it is told to stop"])
def test_a_controller_that_accepts_nobody_any_more_is_not_one_that_is_not_running(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    filled: str,
) -> None:
    """hmz-ctl(1): 3 where the "controller socket exists but did not respond in time"."""
    monkeypatch.chdir(_machine(monkeypatch, tmp_path))
    pid = mock.Mock(return_value={"pid": os.getpid()})
    monkeypatch.setattr(_hmz_where, "held", pid)
    with contextlib.ExitStack[Any]() as waiting:
        listening = waiting.enter_context(socket.socket(socket.AF_UNIX))
        at = Path(_hmz_where.SOCKET)
        listening.bind(str(at))
        listening.listen(1)

        def told(_pid: int, _signal: int) -> None:
            _fills(at, waiting)

        kills = mock.Mock(side_effect=told)
        monkeypatch.setattr("hmz.cli.ctl.os.kill", kills)
        clock = mock.Mock(monotonic=mock.Mock(side_effect=[0, 1, 9]))
        monkeypatch.setattr("hmz.cli.ctl.time", clock)
        if filled == "before":
            _fills(at, waiting)

        assert main(["ctl", "stop", "--json"]) == 3

    assert json.loads(capsys.readouterr().out)["error"]["code"] == 504
    assert kills.call_count == (0 if filled == "before" else 1)


def test_serve_missing_connector_for_explicit_listen_exits_4(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.sdk._internal.reach import connector as connector_bin

    monkeypatch.setattr(connector_bin, "found", lambda: None)
    assert main(["serve", "--listen", "tcp://127.0.0.1:7777"]) == 4
    err = capsys.readouterr().err
    assert err.startswith("hmz serve: hmz-connector is not installed")


@pytest.mark.skipif(sys.platform == "win32", reason="no such directory there")
def test_serve_says_that_the_machine_s_directory_cannot_be_used(
    unusable: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["serve"]) == 1
    why = f"{unusable} is not a directory only this user can write; remove it"
    assert capsys.readouterr() == ("", f"hmz serve: {why}\n")


def test_serve_opens_a_listener_named_twice_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """hmz-serve(1): those of the setting and of each `--listen`, "deduplicated"."""
    from hmz.cli import serve

    opened = tmp_path / "opened"
    _serve_beside(
        tmp_path,
        monkeypatch,
        daemon=(
            "(sleep 1.5; kill -TERM $PPID) & trap 'exit 0' TERM; "
            "while :; do sleep 0.05; done"
        ),
        connector=(
            f"echo $@ >> {opened}; trap 'exit 0' TERM; while :; do sleep 0.05; done"
        ),
    )
    one, two, three = (f"tcp://127.0.0.1:{port}" for port in (7001, 7002, 7003))
    monkeypatch.setattr(serve, "_configured_listeners", lambda: [one, three, three])
    listen = [word for spec in (one, one, two) for word in ("--listen", spec)]
    assert main(["serve", *listen]) == 0
    assert sorted(opened.read_text().splitlines()) == [
        "tcp 127.0.0.1:7001",
        "tcp 127.0.0.1:7002",
        "tcp 127.0.0.1:7003",
    ]


def _program(home: Any) -> Any:
    """Where the home whose clients are a checkout's has their `hmz-daemon`: a directory made."""
    at = home / ".local" / "share" / "hmz" / "programs" / "0.0.0" / "hmz-daemon"
    at.parent.mkdir(parents=True)
    return at


@pytest.mark.parametrize("named", ["", "/opt/python3"])
def test_the_daemon_hmz_starts_runs_drivers_on_the_python_hmz_runs_on(
    tmp_path: Any, named: str
) -> None:
    """REQ-CLI-011: there is no `python3` beside `hmz-daemon` in its programs directory."""
    python = tmp_path / "bin" / "python3"
    python.parent.mkdir()
    python.symlink_to(sys.executable)
    daemon = _program(tmp_path)
    daemon.write_text('#!/bin/sh\nprintf %s "$HMZ_PYTHON|$HMZ_PYTHON_FOUND"\n')
    daemon.chmod(0o755)
    ran = subprocess.run(
        [
            python,
            "-c",
            "import sys; from hmz.cli import main; sys.exit(main())",
            "ctl",
            "run",
        ],
        env={
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": os.pathsep.join(sys.path),
            "HMZ_PYTHON": named,
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert ran.stdout == (f"{named}|" if named else f"|{python}")


@pytest.mark.parametrize("without", ["", "hmz-flowrt", "hmz-drivers"])
def test_the_daemon_serve_starts_is_told_of_a_python_that_runs_drivers(
    tmp_path: Any, without: str
) -> None:
    """REQ-CLI-011. The connector is told what the daemon is: it starts that program itself."""
    python = tmp_path / "bin" / "python3"
    python.parent.mkdir()
    python.symlink_to(sys.executable)
    connector = tmp_path / "hmz-connector"
    for program in (_program(tmp_path), connector):
        said = tmp_path / f"{program.name}.told"
        program.write_text(
            f'#!/bin/sh\nprintf %s "$HMZ_PYTHON|$HMZ_PYTHON_FOUND" > "{said}"\n'
        )
        program.chmod(0o755)
    line = (
        "import sys; from pathlib import Path; from hmz.cli import main, serve; "
        "from hmz.sdk import frontend; serve._GRACE = 0.5; "
        f"frontend.connector = lambda: Path({str(connector)!r}); sys.exit(main())"
    )
    paths = [one for one in sys.path if not without or without not in Path(one).parts]
    (tmp_path / "run").mkdir(mode=0o700)
    ran = subprocess.run(
        [python, "-c", line, "serve", "--listen", "p2p"],
        env={
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": os.pathsep.join(paths),
            "TMPDIR": str(tmp_path / "run"),
            "XDG_RUNTIME_DIR": str(tmp_path / "run"),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert "ctl exited with 0" in ran.stderr
    told = "" if without else str(python)
    assert (tmp_path / "hmz-daemon.told").read_text() == f"|{told}"
    assert (tmp_path / "hmz-connector.told").read_text() == f"|{told}"


def test_a_command_tells_nothing_else_it_starts_of_its_python(tmp_path: Any) -> None:
    """protocol/cli/effects.yaml: `HMZ_PYTHON_FOUND` is for the daemon and the connector alone."""
    python = tmp_path / "bin" / "python3"
    python.parent.mkdir()
    python.symlink_to(sys.executable)
    daemon = _program(tmp_path)
    daemon.write_text("#!/bin/sh\n")
    daemon.chmod(0o755)
    says = (
        "import os, sys; from hmz.cli import main; main(); "
        "sys.exit(' '.join(one for one in os.environ if one.startswith('HMZ_PYTHON')))"
    )
    ran = subprocess.run(
        [python, "-c", says, "version"],
        env={
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": os.pathsep.join(sys.path),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (ran.returncode, ran.stderr.strip()) == (1, "")


@pytest.fixture
def unit(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    """What `hmz service install` writes for systemd, as its lines: `(name, value)`."""
    from hmz.cli import service
    from hmz.cli._internal import where
    from hmz.sdk._internal.reach import daemon as daemon_bin

    at = tmp_path / "hmz-daemon.service"
    program = tmp_path / "hmz"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", [str(program)])
    monkeypatch.setattr(where, "configured", lambda: tmp_path)
    monkeypatch.setattr(where, "unit_path", mock.Mock(return_value=at))
    monkeypatch.setattr(daemon_bin, "found", lambda: program)
    done = subprocess.CompletedProcess[str]([], 0, "", "")
    monkeypatch.setattr(service.subprocess, "run", mock.Mock(return_value=done))

    def installed() -> list[tuple[str, str]]:
        assert main(["service", "install"]) == 0
        return [
            (name, value)
            for line in at.read_text().splitlines()
            for name, sep, value in [line.partition("=")]
            if sep
        ]

    return installed


@pytest.mark.usefixtures("unit")
@pytest.mark.parametrize("fault", ["unwritten", "not run", "refused"])
def test_a_login_service_that_cannot_be_installed_has_the_code_0(
    fault: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz(1): the command itself refuses it, and no controller answered a code."""
    from hmz.cli import service

    if fault == "unwritten":
        (tmp_path / "hmz-daemon.service").mkdir()
    elif fault == "not run":
        runs = mock.Mock(side_effect=FileNotFoundError(errno.ENOENT, "no systemctl"))
        monkeypatch.setattr(service.subprocess, "run", runs)
    else:
        done = subprocess.CompletedProcess[str]([], 1, "", "Failed to connect to bus")
        monkeypatch.setattr(service.subprocess, "run", mock.Mock(return_value=done))
    assert main(["service", "install", "--json"]) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == 0
    assert error["message"]


@pytest.fixture
def managed(unit: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """An installed login service: what its manager is asked, answering as each test says."""
    from hmz.cli import service

    del unit
    (tmp_path / "hmz-daemon.service").touch()
    asked = mock.Mock()
    monkeypatch.setattr(service.subprocess, "run", asked)
    return asked


@pytest.mark.parametrize(
    ("state", "file", "pid", "said"),
    [
        ("active", "enabled", 4242, "active, enabled, pid 4242"),
        ("failed", "disabled", 0, "inactive, disabled"),
    ],
)
def test_service_status_says_whether_it_is_enabled_and_its_pid(
    state: str,
    file: str,
    pid: int,
    said: str,
    managed: mock.Mock,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz-service(1): installed, enabled, active, its path, and its pid if it runs."""
    managed.return_value = subprocess.CompletedProcess[str](
        [], 0, f"MainPID={pid}\nActiveState={state}\nUnitFileState={file}\n", ""
    )
    assert main(["service", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "manager": "systemd",
        "installed": True,
        "enabled": file == "enabled",
        "active": state == "active",
        "pid": pid or None,
        "path": str(tmp_path / "hmz-daemon.service"),
    }
    assert main(["service", "status"]) == 0
    at = tmp_path / "hmz-daemon.service"
    assert capsys.readouterr().out == f"systemd service {said} ({at})\n"


@pytest.mark.parametrize("runs", [True, False])
@pytest.mark.parametrize("disabled", ["true", "disabled", "false", "enabled", ""])
def test_service_status_reads_what_launchd_says(
    runs: bool,
    disabled: str,
    managed: mock.Mock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from hmz.cli.service import LABEL

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("HOME", str(tmp_path))
    at = tmp_path / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    at.parent.mkdir(parents=True)
    at.touch()

    def answers(argv: Sequence[str], **_: Any) -> subprocess.CompletedProcess[str]:
        argv = list(argv)
        if argv[1] == "list":
            held = f'{{\n\t"Label" = "{LABEL}";\n\t"PID" = 4242;\n}};\n'
            return subprocess.CompletedProcess(
                argv, 0 if runs else 113, held if runs else "", ""
            )
        assert list(argv[1:]) == ["print-disabled", f"gui/{os.getuid()}"]
        line = f'\t\t"{LABEL}" => {disabled}\n' if disabled else ""
        out = f'\tdisabled services = {{\n\t\t"a.b" => true\n{line}\t}}\n'
        return subprocess.CompletedProcess(argv, 0, out, "")

    managed.side_effect = answers
    assert main(["service", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "manager": "launchd",
        "installed": True,
        "enabled": disabled not in ("true", "disabled"),
        "active": runs,
        "pid": 4242 if runs else None,
        "path": str(at),
    }


@pytest.mark.parametrize("fault", ["not run", "refused"])
def test_service_status_says_that_its_manager_does_not(
    fault: str, managed: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-service(1): 1 where the service manager failed, and not a service inactive."""
    if fault == "not run":
        managed.side_effect = FileNotFoundError(errno.ENOENT, "no systemctl")
    else:
        managed.return_value = subprocess.CompletedProcess[str](
            [], 1, "", "no systemctl"
        )
    assert main(["service", "status", "--json"]) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert (error["code"], "no systemctl" in error["message"]) == (0, True)
    assert main(["service", "status"]) == 1
    said = capsys.readouterr()
    assert (said.out, said.err.startswith("hmz service: ")) == ("", True)


@pytest.mark.usefixtures("unit")
def test_service_says_why_it_cannot_look_for_itself(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    looks = Path.stat

    def refuses(at: Path, *args: Any, **kwargs: Any) -> os.stat_result:
        if at.name == "hmz-daemon.service":
            raise PermissionError(errno.EACCES, "Permission denied", str(at))
        return looks(at, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", refuses)
    for doing in ("status", "uninstall"):
        assert main(["service", doing, "--json"]) == 1
        error = json.loads(capsys.readouterr().out)["error"]
        assert (error["code"], "Permission denied" in error["message"]) == (0, True)


@pytest.mark.parametrize("where", ["none installed", "no manager"])
@pytest.mark.usefixtures("unit")
def test_what_service_refuses_itself_has_the_code_0(
    where: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz(1): 501 is a part not installed, and 404 a controller's answer."""
    lines = [["service", "uninstall", "--json"]]
    if where == "no manager":
        monkeypatch.setattr(sys, "platform", "freebsd14")
        lines += [["service", "install", "--json"], ["service", "status", "--json"]]
    for line in lines:
        assert main(line) == 1
        assert json.loads(capsys.readouterr().out)["error"]["code"] == 0


def test_service_named_with_nothing_after_it_says_what_there_is(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz(1): "A command group named with no subcommand writes its help and exits 0"."""
    assert main(["service"]) == 0
    said = capsys.readouterr()
    assert said.err == ""
    for one in ("install", "uninstall", "status"):
        assert one in said.out


def test_the_login_service_keeps_trying_where_the_daemon_cannot_start(
    unit: Any,
) -> None:
    """hmz-service(1): it runs `hmz serve`, which ends each time its daemon does.

    systemd gives up on a unit that ends five times in ten seconds.
    """
    said = dict(unit())
    assert said["Restart"] == "always"
    assert int(said["RestartSec"]) * 5 > 10


def test_the_login_service_leaves_the_runners_where_the_daemon_ends(unit: Any) -> None:
    """hmz-ctl(1), REQ-DAEMON-025: runners go on through a restart of the controller.

    `hmz serve` ends with the daemon it started, and systemd then ends all that is left of the
    unit, runners too, unless the unit says to end that one process alone.
    """
    assert dict(unit())["KillMode"] == "process"


def test_the_login_service_goes_on_where_memory_ran_out_for_one_of_its_agents(
    unit: Any,
) -> None:
    """hmz-service(1): it runs `hmz serve`, whatever becomes of a program under a runner.

    The kernel ends that program alone; systemd then ends the unit it was in, unless told not to.
    """
    assert dict(unit())["OOMPolicy"] == "continue"


@pytest.mark.parametrize("before", [None, "older", "same"])
def test_the_login_service_runs_as_it_is_written_last(
    unit: Any,
    before: str | None,
    tmp_path: Path,
) -> None:
    """hmz-service(1): `install` starts it with the locations of who installs it.

    systemd leaves one that runs as it was started; and one that runs as is written is let be.
    """
    from hmz.cli import service

    at = tmp_path / "hmz-daemon.service"
    if before is not None:
        unit()
    if before == "older":
        at.write_text(at.read_text().replace("KillMode=process\n", ""))
    asked: Any = service.subprocess.run
    asked.reset_mock()
    unit()
    doing = [one.args[0][2] for one in asked.call_args_list]
    assert doing[0] == "daemon-reload"
    assert ("restart" in doing) == (before == "older")


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_the_login_service_is_written_for_its_user_alone(
    unit: Any, platform: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hmz-service(1): it names what runs as the user at login, which nobody else may write.

    One already there keeps the mode its user gave it.
    """
    del unit
    at = tmp_path / "hmz-daemon.service"
    if platform == "darwin":
        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setenv("HOME", str(tmp_path))
        agents = tmp_path / "Library" / "LaunchAgents"
        at = agents / "ai.humanfia.hmz.daemon.plist"
    was = os.umask(0)
    try:
        assert main(["service", "install"]) == 0
        assert at.stat().st_mode & 0o7777 == 0o600
        at.chmod(0o644)
        assert main(["service", "install"]) == 0
        assert at.stat().st_mode & 0o7777 == 0o644
    finally:
        os.umask(was)


@pytest.mark.parametrize("ends", ["refused", "not run", "interrupted"])
@pytest.mark.parametrize("step", ["daemon-reload", "enable", "restart"])
def test_a_login_service_not_seen_to_start_anew_is_started_by_the_next_install(
    unit: Any,
    step: str,
    ends: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz-service(1): what is said to be installed runs with the locations of who installs it.

    One that ended before the older process did has the service as it is to be on disk already.
    """
    from hmz.cli import service

    at = tmp_path / "hmz-daemon.service"
    unit()
    written = at.read_bytes()
    at.write_bytes(written.replace(b"KillMode=process\n", b""))
    asked: Any = service.subprocess.run
    done = asked.return_value

    def runs(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        if argv[2] != step:
            return done
        if ends == "interrupted":
            raise KeyboardInterrupt
        if ends == "not run":
            raise FileNotFoundError(errno.ENOENT, "no systemctl")
        return subprocess.CompletedProcess([], 1, "", "Failed to connect to bus")

    asked.side_effect = runs
    capsys.readouterr()
    said = {"interrupted": 130}.get(ends, 1)
    assert main(["service", "install"]) == said
    assert "installed" not in capsys.readouterr().out

    asked.side_effect = None
    asked.reset_mock()
    unit()
    assert "restart" in [one.args[0][2] for one in asked.call_args_list]
    # Which is all there is to it: the next one finds it as it is to be.
    assert at.read_bytes() == written
    asked.reset_mock()
    unit()
    assert "restart" not in [one.args[0][2] for one in asked.call_args_list]


class _Manager:
    """A systemd that holds one unit: the text it loaded, and the one the service runs by."""

    def __init__(self, at: Path) -> None:
        self.at = at
        self.loaded = b""
        self.runs = b""
        #: What is done as the service is told to start anew, before it is.
        self.meanwhile: Callable[[], object] | None = None

    def __call__(
        self, argv: list[str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        doing = argv[2]
        if doing == "restart" and (meanwhile := self.meanwhile):
            self.meanwhile = None
            meanwhile()
        if doing == "daemon-reload":
            self.loaded = self.at.read_bytes() if self.at.exists() else b""
        elif doing == "restart" or not self.runs:
            self.runs = self.loaded
        return subprocess.CompletedProcess(argv, 0, "", "")

    @property
    def goes_by(self) -> list[bytes]:
        """The directives the service runs by."""
        return [line for line in self.runs.splitlines() if not line.startswith(b"#")]


@pytest.mark.parametrize("locks", [True, False])
@pytest.mark.parametrize(
    "path", ["/s", "/a/much/longer/way/to/the/programs" * 9], ids=["shorter", "longer"]
)
def test_two_installs_of_the_login_service_at_once_leave_one_of_them_whole(
    unit: Any,
    locks: bool,
    path: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """hmz-service(1): what is said to be installed is what is written, and what runs.

    The second comes in as the first starts the service anew, where the file system lets it.
    """
    from hmz.cli import service

    at = tmp_path / "hmz-daemon.service"
    monkeypatch.setenv("PATH", path)
    unit()
    second = at.read_bytes()
    monkeypatch.setenv("PATH", "/of/the/first/one")
    unit()
    first = at.read_bytes()
    assert len(first) != len(second)
    at.write_bytes(first.replace(b"KillMode=process\n", b""))

    manager = _Manager(at)
    manager.runs = b"[Service]\n"
    monkeypatch.setattr(service.subprocess, "run", manager)
    if not locks:
        refuses = mock.Mock(side_effect=OSError(errno.ENOLCK, "no locks here"))
        monkeypatch.setattr(fcntl, "flock", refuses)
    said: list[int] = []

    def comes_in() -> None:
        monkeypatch.setenv("PATH", path)
        other.start()
        other.join(2)
        # Where it can, the second waits for the first.
        assert other.is_alive() == locks

    other = threading.Thread(target=lambda: said.append(main(["service", "install"])))
    manager.meanwhile = comes_in
    unit()
    other.join(20)
    assert said == [0]
    assert at.read_bytes() == second
    assert manager.goes_by == second.splitlines()


@pytest.mark.parametrize("over_nfs", [False, True])
def test_a_login_service_installed_as_it_is_removed_is_there_afterwards(
    unit: Any, over_nfs: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hmz-service(1): each does what it says, one after the other."""
    from hmz.cli import service

    locks = fcntl.flock

    def flock(held: int, how: int) -> None:
        """Locks as NFS does, where a lock for one alone is for who may write."""
        may = fcntl.fcntl(held, fcntl.F_GETFL) & os.O_ACCMODE
        if how & fcntl.LOCK_EX and may == os.O_RDONLY:
            raise OSError(errno.EBADF, os.strerror(errno.EBADF))
        locks(held, how)

    if over_nfs:
        monkeypatch.setattr(fcntl, "flock", flock)
    at = tmp_path / "hmz-daemon.service"
    unit()
    written = at.read_bytes()
    manager = _Manager(at)
    said: list[int] = []
    other = threading.Thread(target=lambda: said.append(main(["service", "install"])))

    def runs(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if argv[2] == "disable":
            other.start()
            other.join(1)
            assert other.is_alive(), "it did not wait for the removal"
            return subprocess.CompletedProcess(argv, 0, "", "")
        return manager(argv)

    monkeypatch.setattr(service.subprocess, "run", runs)
    assert main(["service", "uninstall"]) == 0
    other.join(20)
    assert said == [0]
    assert at.read_bytes() == written
    assert manager.goes_by == written.splitlines()


def test_a_login_service_nobody_may_write_is_removed(unit: Any, tmp_path: Path) -> None:
    """hmz-service(1): `uninstall` removes it, which takes no more than its directory."""
    at = tmp_path / "hmz-daemon.service"
    unit()
    at.chmod(0o444)
    assert main(["service", "uninstall"]) == 0
    assert not at.exists()


@pytest.mark.parametrize("before", ["written", "locked"])
def test_a_login_service_installed_twice_at_first_runs_as_the_last_one_wrote_it(
    unit: Any, before: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hmz-service(1): also where one began before the other had written the service."""
    from hmz.cli import service

    at = tmp_path / "hmz-daemon.service"
    manager = _Manager(at)
    monkeypatch.setattr(service.subprocess, "run", manager)
    where, name = (service, "_unit") if before == "written" else (fcntl, "flock")
    real = getattr(where, name)
    first: list[int] = []

    def meanwhile(*given: Any) -> Any:
        """The other install, whole, just before this one gets as far."""
        monkeypatch.setattr(where, name, real)
        monkeypatch.setenv("PATH", "/of/the/first/one")
        first.append(main(["service", "install"]))
        return real(*given)

    monkeypatch.setattr(where, name, meanwhile)
    monkeypatch.setenv("PATH", "/of/the/second/one")
    unit()
    assert first == [0]
    written = at.read_bytes()
    assert b"/of/the/second/one" in written
    assert manager.goes_by == written.splitlines()


@pytest.mark.usefixtures("unit", "controller")
def test_a_masked_login_service_is_not_installed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-service(1): the mask a user put in its place stays, and is no service."""
    at = tmp_path / "hmz-daemon.service"
    at.symlink_to("/dev/null")
    assert main(["service", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["installed"] is False
    assert main(["service", "uninstall"]) == 1
    assert at.is_symlink()
    capsys.readouterr()
    assert _checks(capsys)["service"]["summary"] == "not installed"


def _beside_on_path(path: Any, monkeypatch: pytest.MonkeyPatch) -> str:
    """Has an `hmz-connector` on the caller's `PATH`; the path kept of it."""
    from hmz.sdk._internal.reach import connector as connector_bin
    from hmz.sdk._internal.reach import daemon

    monkeypatch.setattr(connector_bin, "_target", lambda: None)
    connector = path / "a 100% b" / connector_bin.BINARY
    connector.parent.mkdir()
    connector.write_text(f"#!/bin/sh\necho hmz-connector {daemon.version()}\n")
    connector.chmod(0o755)
    monkeypatch.setenv("PATH", f"here::{connector.parent}:./there:/usr/bin")
    return f"{connector.parent}:/usr/bin"


def test_the_login_service_looks_for_programs_where_its_installer_does(
    unit: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hmz-service(1) records `PATH`: a manager's own has no `~/.local/bin`."""
    kept = _beside_on_path(tmp_path, monkeypatch)
    said = [json.loads(value) for name, value in unit() if name == "Environment"]
    assert f"PATH={kept.replace('%', '%%')}" in said


def test_the_launch_agent_looks_for_programs_where_its_installer_does(
    unit: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hmz-service(1) records `PATH`, which launchd gives a job none of the user's own of."""
    del unit
    kept = _beside_on_path(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["service", "install"]) == 0
    (at,) = (tmp_path / "Library" / "LaunchAgents").iterdir()
    assert plistlib.loads(at.read_bytes())["EnvironmentVariables"]["PATH"] == kept


def test_the_login_service_has_the_manager_s_path_where_its_installer_has_none(
    unit: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "")
    assert not [value for _, value in unit() if "PATH" in value]


def _serve_beside(
    path: Any, monkeypatch: pytest.MonkeyPatch, daemon: str, connector: str
) -> None:
    """Has `hmz serve` find these two scripts as its `hmz-daemon` and `hmz-connector`."""
    from hmz.sdk._internal.reach import connector as connector_bin
    from hmz.sdk._internal.reach import daemon as daemon_bin

    _machine(monkeypatch, path)
    for module, script in ((daemon_bin, daemon), (connector_bin, connector)):
        program = path / module.BINARY
        program.write_text(f"#!/bin/sh\n{script}\n")
        program.chmod(0o755)
        monkeypatch.setattr(module, "found", lambda at=program: at)


def test_serve_ends_with_the_controller_it_started(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    """hmz-serve(1): it stops its connectors and exits 1 where its controller exits."""
    ended = tmp_path / "ended"
    _serve_beside(
        tmp_path,
        monkeypatch,
        daemon=f"while [ ! -e {tmp_path}/up ]; do sleep 0.05; done; exit 3",
        connector=(
            f"trap 'echo x > {ended}; exit 0' TERM; echo > {tmp_path}/up; "
            "while :; do sleep 0.05; done"
        ),
    )

    assert main(["serve", "--listen", "tcp://127.0.0.1:7777"]) == 1

    assert ended.is_file()
    assert "ctl exited with 3" in capfd.readouterr().err


@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize(
    ("mode", "why"),
    [(0o644, errno.EACCES), (0o755, errno.ENOEXEC)],
    ids=["not executable", "of another platform"],
)
def test_serve_ends_where_its_connector_cannot_be_run(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Any,
    mode: int,
    why: int,
    quiet: bool,
) -> None:
    """hmz-serve(1): refused, exit 1: it says why, and stops the controller it started."""
    ended = tmp_path / "ended"
    _serve_beside(
        tmp_path,
        monkeypatch,
        daemon=f"trap 'echo x > {ended}; exit 0' TERM; while :; do sleep 0.05; done",
        connector="exit 0",
    )
    connector = tmp_path / "hmz-connector"
    connector.write_bytes(b"\x7fELF of no machine there is")
    connector.chmod(mode)
    # Long enough for the controller to be one that is told to stop.
    popen = subprocess.Popen

    def starts(argv: list[str], **how: Any) -> Any:
        started = popen(argv, **how)
        if argv[-1] == "run":
            time.sleep(0.5)
        return started

    monkeypatch.setattr(subprocess, "Popen", starts)

    asked = ["serve", "--listen", "tcp://127.0.0.1:7777", *(["-q"] if quiet else [])]
    assert main(asked) == 1

    said = capfd.readouterr().err
    reason = f"[Errno {why}] {os.strerror(why)}: '{connector}'"
    assert said == f"hmz serve: failed to start connector-tcp: {reason}\n"
    assert ended.is_file()


def test_serve_goes_on_through_a_hangup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """hmz-serve(1): SIGHUP is ignored, and SIGTERM ends it cleanly."""
    _serve_beside(
        tmp_path,
        monkeypatch,
        daemon=(
            "trap 'exit 0' TERM; kill -HUP $PPID; sleep 0.5; kill -TERM $PPID; "
            "while :; do sleep 0.05; done"
        ),
        connector="exit 0",
    )
    was = signal.signal(signal.SIGHUP, signal.default_int_handler)
    try:
        assert main(["serve"]) == 0
        assert signal.getsignal(signal.SIGHUP) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGHUP, was)


def test_serve_says_how_a_service_finds_the_connector_it_skips_a_listener_for(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    """hmz-serve(1): it logs the hint and skips a listener that only the settings have."""
    from hmz.cli import serve
    from hmz.sdk._internal.reach import connector as connector_bin

    _serve_beside(tmp_path, monkeypatch, daemon="exit 3", connector="exit 0")
    monkeypatch.setattr(connector_bin, "found", lambda: None)
    monkeypatch.setattr(serve, "_configured_listeners", lambda: ["p2p"])

    assert main(["serve"]) == 1

    said = capfd.readouterr().err
    assert "skipping configured listener 'p2p'" in said
    assert "run `hmz service uninstall` and `hmz service install`" in said
    # Which ends the epics of a service that its control group ends with.
    assert "On Linux, let running epics finish first" in said


def test_serve_goes_on_beside_a_controller_that_came_before_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """hmz-serve(1): it sees that a controller runs, and ends with the one it started alone."""
    from hmz.cli import serve

    # None is there, then a client starts one, and the one started here is refused.
    controllers = iter([None, None])
    theirs = (os.getpid(), "")
    monkeypatch.setattr(serve, "_controller", lambda: next(controllers, theirs))
    monkeypatch.setattr(serve, "recorded", lambda: theirs)
    _serve_beside(
        tmp_path,
        monkeypatch,
        daemon="(sleep 1; kill -TERM $PPID) & exit 1",
        connector="exit 0",
    )
    assert main(["serve"]) == 0


@pytest.mark.parametrize("comes", [True, False])
def test_serve_looks_a_while_for_the_controller_that_came_first(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Any,
    comes: bool,
) -> None:
    """hmz-serve(1): one that holds this machine is let be, though it does not answer yet."""
    from hmz.cli import serve

    # The record of another that has the lock is written later than the one here is refused.
    came = tmp_path / "came"
    monkeypatch.setattr(serve, "_GRACE", 1.5)
    monkeypatch.setattr(
        serve, "_controller", lambda: (os.getpid(), "") if came.exists() else None
    )
    monkeypatch.setattr(serve, "recorded", lambda: (os.getpid(), ""))
    late = f"(sleep 0.8; echo > {came}; sleep 1.5; kill -TERM $PPID) & exit 1"
    _serve_beside(
        tmp_path,
        monkeypatch,
        daemon=late if comes else "exit 1",
        connector="exit 0",
    )

    assert main(["serve"]) == (0 if comes else 1)
    assert ("ctl exited with 1" in capfd.readouterr().err) is not comes


def test_a_controller_is_told_by_its_pid_and_when_it_started(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """hmz-serve(1): one given the pid of the controller before it is another one."""
    from hmz.cli.serve import recorded

    machine = _machine(monkeypatch, tmp_path)
    assert recorded() is None
    pid = os.getpid()
    for started in ("2026-01-01T00:00:00Z", "2026-01-01T00:00:09Z"):
        said = {"pid": pid, "started": started, "kind": "daemon", "protocol": 1}
        (machine / "daemon.json").write_text(json.dumps(said))
        assert recorded() == (pid, started)


@pytest.mark.parametrize(
    "gone",
    [
        pytest.param(True, id="gone"),
        pytest.param(
            False,
            id="busy",
            marks=pytest.mark.skipif(
                sys.platform == "darwin", reason="a full socket there refuses too"
            ),
        ),
    ],
)
def test_serve_tells_a_controller_that_is_gone_from_one_that_is_busy(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Any,
    gone: bool,
) -> None:
    """hmz-serve(1): one that ended unreaped keeps its pid and record, and listens no more."""
    from hmz.cli import serve

    monkeypatch.setattr(serve, "_LOOKS", 0.3)
    # Short enough for a socket's name.
    short = os.environ["XDG_RUNTIME_DIR"]
    _serve_beside(
        tmp_path,
        monkeypatch,
        daemon="trap 'exit 0' TERM; kill -TERM $PPID; while :; do sleep 0.05; done",
        connector="exit 0",
    )
    monkeypatch.setenv("XDG_RUNTIME_DIR", short)
    home = _hmz_where.at()
    left = subprocess.Popen(["true"])
    os.waitid(os.P_PID, left.pid, os.WEXITED | os.WNOWAIT)
    said = {"pid": left.pid, "started": "2026-01-01T00:00:00Z"}
    (home / "daemon.json").write_text(json.dumps(said))
    listens = socket.socket(socket.AF_UNIX)
    listens.bind(str(home / "daemon.sock"))
    listens.listen(0)
    waiting: list[socket.socket] = []

    def later() -> None:
        if gone:
            listens.close()
            return
        # As many as it has room for: the next is told to try again.
        with contextlib.suppress(BlockingIOError):
            while True:
                waiting.append(socket.socket(socket.AF_UNIX))
                waiting[-1].setblocking(False)
                waiting[-1].connect(str(home / "daemon.sock"))
        threading.Timer(1.5, os.kill, (os.getpid(), signal.SIGTERM)).start()

    threading.Timer(0.5, later).start()
    try:
        assert main(["serve"]) == 0
    finally:
        for one in (listens, *waiting):
            one.close()
        left.wait()
    ended = f"the controller (pid {left.pid}) ended; starting one"
    assert (ended in capfd.readouterr().err) is gone


def test_service_install_missing_daemon_exits_4(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.sdk._internal.reach import daemon as daemon_bin

    monkeypatch.setattr(daemon_bin, "found", lambda: None)
    assert main(["service", "install", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == 501
    assert "hmz-daemon" in payload["error"]["message"]


def test_entry_point_command_dispatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class CustomEP:
        name = "hello-plugin"
        value = "custom:run"

        def load(self) -> Any:
            def _run(argv: list[str]) -> int:
                sys.stdout.write(f"plugin:{','.join(argv)}\n")
                return 0

            return _run

    def fake_entry_points(*, group: str = "") -> list[Any]:
        if group == "hmz.commands":
            return [CustomEP()]
        return []

    monkeypatch.setattr(importlib.metadata, "entry_points", fake_entry_points)
    assert main(["hello-plugin", "a", "b"]) == 0
    assert capsys.readouterr().out == "plugin:a,b\n"


def test_remote_ping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client = mock.MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.__exit__.return_value = None
    fake_client.version = "0.5.0"
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=fake_client))

    assert main(["remote", "ping", "local", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["name"] == "local"
    assert data["ok"] is True
    assert data["version"] == "0.5.0"
    assert isinstance(data["latency_ms"], float)
