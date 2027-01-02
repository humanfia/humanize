"""Humanize as a release installs it: `hmz` from its wheels, and its programs from their archive.

No wheel carries a program. `hmz-daemon` is in the archive of a GitHub release, with the
`hmz-connector` of its platform beside it and the `coganchor` of every platform under its `bin/`,
and the archive is unpacked into the directory the programs of that version are in,
`${XDG_DATA_HOME}/hmz/programs/<version>/`. The archive here is the one
`.github/scripts/release-build.sh` packs, of this checkout's own builds.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import site
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

#: Found before a test's own `PATH` is set, which has none of what the suite is run with.
UV = shutil.which("uv")
pytestmark = pytest.mark.skipif(
    UV is None, reason="uv, which builds wheels, is not on PATH"
)

ROOT = Path(__file__).resolve().parents[2]
BUILT = ROOT / "target/debug"

#: The version a checkout's packages and programs say.
VERSION = "0.0.0"

PLATFORMS = ("linux-x86_64", "linux-aarch64", "darwin-x86_64", "darwin-aarch64")
HERE = (
    f"{platform.system().lower()}-"
    f"{ {'arm64': 'aarch64', 'amd64': 'x86_64'}.get(platform.machine(), platform.machine()) }"
)


def _built(name: str) -> Path:
    """A program this checkout has built, or a skip; CI builds them, so there it is a fault."""
    path = BUILT / name
    if not path.is_file():
        assert os.environ.get("GITHUB_ACTIONS") != "true", f"{path} is not built"
        pytest.skip(f"{path} is not built")
    return path


@pytest.fixture(scope="module")
def archive(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The archive of `hmz-daemon` for this machine, as the release packs what is built."""
    at = tmp_path_factory.mktemp("packed")
    daemon, coganchor = _built("hmz-daemon"), _built("coganchor")
    connectors = at / "connectors"
    connectors.mkdir()
    with tarfile.open(
        connectors / f"hmz-connector-{VERSION}-{HERE}.tar.gz", "w:gz", compresslevel=1
    ) as packs:
        packs.add(_built("hmz-connector"), "hmz-connector")
    for one in (Path("Cargo.lock"), Path("packages/hmz-daemon/Cargo.toml")):
        (at / one).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / one, at / one)
    for one in PLATFORMS:
        build = at / "coganchors" / one / "coganchor"
        build.parent.mkdir(parents=True)
        if one == HERE:
            build.symlink_to(coganchor)
        else:
            build.write_text(f"the coganchor of {one}\n")
    # A `cargo` that has built it already.
    cargo = at / "tools/cargo"
    cargo.parent.mkdir()
    cargo.write_text(
        "#!/bin/sh\n"
        'mkdir -p "target/$TARGET/release"\n'
        f"cp '{daemon}' \"target/$TARGET/release/hmz-daemon\"\n"
    )
    cargo.chmod(0o755)
    subprocess.run(
        [str(ROOT / ".github/scripts/release-build.sh"), "program", "hmz-daemon"],
        cwd=at,
        env={
            **os.environ,
            "PATH": f"{cargo.parent}:{os.environ['PATH']}",
            # Not Linux's, which holds the program to what only a release's build is.
            "RUNNER_OS": "macOS",
            "RUNNER_TEMP": str(at / "temp"),
            "VERSION": VERSION,
            "TARGET": "here",
            "PLATFORM": HERE,
        },
        check=True,
        capture_output=True,
        timeout=120,
    )
    # A debug build is hundreds of megabytes, and is in the archive now.
    shutil.rmtree(at / "target")
    shutil.rmtree(connectors)
    return at / f"temp/daemon-dist/hmz-daemon-{VERSION}-{HERE}.tar.gz"


@pytest.fixture(scope="module")
def environment(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An environment `hmz` is installed in from its wheels, offline."""
    at = tmp_path_factory.mktemp("installed")
    dist = at / "dist"

    def runs(*argv: str) -> None:
        assert UV is not None
        subprocess.run([UV, *argv], check=True, capture_output=True, timeout=300)

    runs(
        *("build", "--all-packages", "--wheel", "--no-sources"),
        *("--out-dir", str(dist), str(ROOT)),
    )
    env = at / "env"
    runs("venv", "--python", sys.executable, str(env))
    runs(
        *("pip", "install", "--python", str(env), "--no-index"),
        *("--find-links", str(dist), "--no-deps"),
        *("hmz", "hmz-sdk", "hmz-flowrt"),
    )
    # What they need of others is this interpreter's: only Humanize's own is under test.
    (packages,) = env.glob("lib/python*/site-packages")
    theirs = "\n".join(site.getsitepackages())
    (packages / "theirs.pth").write_text(f"{theirs}\n")
    return env


class Installed(NamedTuple):
    """`hmz` in an environment of its own, and where the programs of its version are."""

    env: Path
    programs: Path

    def ran(self, *argv: str) -> subprocess.CompletedProcess[str]:
        """What `hmz` says of a line."""
        return self._runs(self.env / "bin/hmz", *argv)

    def daemon(self, *argv: str) -> subprocess.CompletedProcess[str]:
        """What the `hmz-daemon` of the archive says of one."""
        return self._runs(self.programs / "hmz-daemon", *argv)

    def _runs(self, program: Path, *argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(program), *argv],
            # As a login shell of a uv tool has it: nothing of the environment on `PATH`.
            env={**os.environ, "PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def status(self) -> dict[str, Any]:
        return json.loads(self.daemon("status", "--json").stdout)


@pytest.fixture
def installed(environment: Path, archive: Path) -> Iterator[Installed]:
    """Both, the archive unpacked as `tar -xzf` does; its daemon is stopped after the test."""
    programs = Path(os.environ["XDG_DATA_HOME"], "hmz/programs", VERSION)
    programs.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["tar", "-xzf", str(archive), "-C", str(programs)], check=True, timeout=60
    )
    there = Installed(environment, programs)
    try:
        yield there
    finally:
        there.daemon("stop")


def test_the_archive_holds_the_daemon_the_connector_and_every_coganchor(
    archive: Path,
) -> None:
    with tarfile.open(archive) as read:
        held = {one.name: one.mode for one in read}
    assert held == dict.fromkeys(
        (
            *("hmz-daemon", "hmz-connector"),
            *(f"bin/{one}/coganchor" for one in PLATFORMS),
        ),
        0o755,
    )


def test_the_wheels_bring_no_program(environment: Path) -> None:
    programs = {"hmz-daemon", "hmz-connector", "coganchor"}
    found = [
        one for one in environment.rglob("*") if one.name in programs and one.is_file()
    ]
    assert found == []
    # Nor the drivers, which the daemon fetches.
    (packages,) = environment.glob("lib/python*/site-packages")
    assert (packages / "hmz/flows").is_dir()
    for one in ("drivers", "envdrivers", "harnessdrivers"):
        assert not (packages / "hmz" / one).exists()
    # And without one `hmz` says what it takes.
    asked = subprocess.run(
        [str(environment / "bin/hmz"), "--help"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert (asked.returncode, asked.stderr) == (0, "")
    assert "remote" in asked.stdout


def test_hmz_starts_the_daemon_of_the_archive_unpacked(installed: Installed) -> None:
    held = json.loads(installed.ran("version", "--json").stdout)["packages"]
    assert {"hmz-sdk", "hmz-flowrt"} <= set(held)
    assert "hmz-daemon" not in held
    assert not installed.status()["running"]

    # A client that needs the daemon starts it, detached.
    doctor = json.loads(installed.ran("doctor", "--json").stdout)
    (controller,) = (one for one in doctor["checks"] if one["name"] == "controller")
    assert controller["status"] == "ok", controller
    status = installed.status()
    assert status["running"]
    if sys.platform == "linux":
        running = Path(f"/proc/{status['pid']}/exe").resolve()
        assert running == (installed.programs / "hmz-daemon").resolve()

    assert installed.daemon("stop").returncode == 0
    until = time.monotonic() + 10
    while installed.status()["running"] and time.monotonic() < until:
        time.sleep(0.05)
    assert installed.daemon("status").returncode == 3


def test_each_program_of_the_archive_finds_the_other(installed: Installed) -> None:
    # With no Python and no `hmz` of this version on `PATH`
    connector = installed.programs / "hmz-connector"
    doctor = json.loads(installed.ran("doctor", "--json").stdout)
    (found,) = (one for one in doctor["checks"] if one["name"] == "connectors")
    assert (found["status"], str(connector) in found["summary"]) == ("ok", True), found
    # Which asked a daemon it started how it is.
    installed.daemon("stop")

    assert not installed.status()["running"]
    with subprocess.Popen(
        [connector, "stdio"],
        env={**os.environ, "PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as carries:
        assert carries.stdout is not None
        assert json.loads(carries.stdout.readline()) == {"hmz": "stdio/1"}
        status = installed.status()
        assert status["running"]
        if sys.platform == "linux":
            running = Path(f"/proc/{status['pid']}/exe").resolve()
            assert running == (installed.programs / "hmz-daemon").resolve()
        carries.communicate(timeout=20)


def test_the_drivers_have_a_lock_file_of_what_uv_lock_has() -> None:
    """REQ-DAEMON-106: with the hash of every archive, and nothing of a checkout."""
    at = ROOT / "packages/hmz-drivers/_kit/requirements.lock"
    lines = at.read_text().splitlines()
    (command,) = [one[1:].strip() for one in lines[:2] if "uv export" in one]
    words = command.split()
    assert UV is not None
    assert (words[0], words[-2]) == ("uv", "-o")
    assert ROOT / words[-1] == at
    exported = subprocess.run(
        [UV, "--color", "never", *words[1:-2]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    def said(text: list[str]) -> list[str]:
        return [one for one in text if not one.lstrip().startswith("#")]

    assert said(lines) == said(exported.splitlines()), f"write it again: {command}"
    named = [one for one in said(lines) if not one.startswith(" ")]
    assert named
    assert all("==" in one and one.endswith("\\") for one in named)
