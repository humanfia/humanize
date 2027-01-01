"""Unit tests for meta, launcher, frontend, control-plane, and connector CLI commands."""

from __future__ import annotations

import errno
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import types
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from hmz.cli import main, tree
from hmz.sdk import Refused


def test_version_is_what_its_page_says(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-version(1); the probe of another machine reads the first of these."""

    def named(name: str, version: str) -> types.SimpleNamespace:
        return types.SimpleNamespace(metadata={"Name": name}, version=version)

    every = [
        named("hmz", "1.2.3"),
        named("hmz-sdk", "1.2.3"),
        named("hmz-flowrt", "1.2.3"),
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
            ["hmz-flowrt", "1.2.3"],
            ["hmz-sdk", "1.2.3"],
            ["Python", platform.python_version()],
            ["platform", *here.split()],
        ]

    assert main(["version", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "version": "1.2.3",
        "python": platform.python_version(),
        "platform": here,
        "packages": {"hmz-flowrt": "1.2.3", "hmz-of-somebody": "7", "hmz-sdk": "1.2.3"},
    }


def test_bare_hmz_writes_its_help_and_nothing_else(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz(1): "writes its concise help to standard output and exits 0"."""
    assert main(["--help"]) == 0
    page = capsys.readouterr()
    assert main([]) == 0
    assert capsys.readouterr() == page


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
    """The one the setting names, this release's, or the checkout's; not one on `PATH`."""
    installed = importlib.metadata.version
    # What `packages` asks, which keeps the one there is as it is first imported.
    monkeypatch.setattr("hmz.cli.version.pkg_version", installed)

    def said_of(name: str) -> str:
        # Every package of a release is of its version, and the SDK's says which programs.
        return version if name == "hmz-sdk" else installed(name)

    monkeypatch.setattr(importlib.metadata, "version", said_of)
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    target = tmp_path / "target"
    monkeypatch.setattr("hmz.cli._internal.coganchor._target", lambda: target)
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

    # What a checkout built, its release before what it debugs; and a release's before either.
    for profile in ("debug", "release"):
        at = target / profile / "coganchor"
        at.parent.mkdir(parents=True)
        at.touch()
        said = _checks(capsys)["coganchor"]
        assert (said["status"], said["summary"]) == ("ok", f"found at {at}")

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
    held = {"hmz": "1.0.0", "hmz-web": "0.9.0", "hmz-of-somebody": "7"}
    monkeypatch.setattr("hmz.cli.doctor.installed_packages", lambda: held)
    packages = _checks(capsys, status=1)["packages"]
    assert packages["status"] == "fail"
    assert "hmz-web 0.9.0" in packages["summary"]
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
        f"hmz-sdk {importlib.metadata.version('hmz-sdk')}"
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


@pytest.fixture
def unusable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """What stands where this machine's directory is to be, and is not one of this user's."""
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    (run / "hmz").write_text("")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    return run / "hmz"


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


def _program(home: Any) -> Any:
    """Where the home whose clients are a checkout's has their `hmz-daemon`: a directory made."""
    at = home / ".local" / "share" / "hmz" / "programs" / "0.0.0" / "hmz-daemon"
    at.parent.mkdir(parents=True)
    return at


@pytest.mark.parametrize("without", ["", "hmz-flowrt", "hmz-drivers"])
@pytest.mark.parametrize("named", ["", "/opt/python3"])
def test_the_daemon_hmz_starts_runs_drivers_on_the_python_hmz_runs_on(
    tmp_path: Any, named: str, without: str
) -> None:
    """There is no `python3` beside `hmz-daemon` in its programs directory."""
    python = tmp_path / "bin" / "python3"
    python.parent.mkdir()
    python.symlink_to(sys.executable)
    daemon = _program(tmp_path)
    daemon.write_text(
        '#!/bin/sh\nprintf %s "$HMZ_PYTHON|$HMZ_PYTHON_FOUND" >"$HOME/told"\nexit 1\n'
    )
    daemon.chmod(0o755)
    (tmp_path / "run").mkdir(mode=0o700)
    paths = [one for one in sys.path if not without or without not in Path(one).parts]
    ran = subprocess.run(
        [
            python,
            "-c",
            "import sys; from hmz.cli import main; sys.exit(main())",
            "workspace",
            "list",
        ],
        env={
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": os.pathsep.join(paths),
            "HMZ_PYTHON": named,
            "XDG_RUNTIME_DIR": str(tmp_path / "run"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 3, ran.stderr
    told = (tmp_path / "told").read_text()
    assert told == f"{named}|{'' if named or without else python}"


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


@pytest.mark.usefixtures("controller")
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="of systemd")
def test_a_masked_login_service_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The mask a user put in its place is no service."""
    at = tmp_path / "hmz-daemon.service"
    at.symlink_to("/dev/null")
    monkeypatch.setattr("hmz.cli._internal.where.unit_path", mock.Mock(return_value=at))
    assert _checks(capsys)["service"]["summary"] == "not installed"


def test_no_other_package_adds_a_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz(1)."""
    asked = mock.Mock(return_value=[mock.Mock(name="hello-plugin")])
    monkeypatch.setattr(importlib.metadata, "entry_points", asked)
    with pytest.raises(SystemExit) as ended:
        main(["hello-plugin"])
    assert ended.value.code == 2
    assert "hello-plugin" in capsys.readouterr().err
    asked.assert_not_called()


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
