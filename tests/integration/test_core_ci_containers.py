"""CogAnchor's tests run on clean machines: containers of `packages/hmz-coganchor/ci/`.

What starts one is asked here with a `docker` that stands in and keeps what it was given, so that no
test needs Docker, and what a container runs is run on this machine.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from hmz.envdrivers.builtin.docker.docker_driver import IMAGE

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / "packages/hmz-coganchor/ci"
RUN_TASK = ROOT / ".github/scripts/ci-run-task.sh"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="its containers are Linux's"
)


def _programs(at: Path, **scripts: str) -> Path:
    """A directory for the front of `PATH`, of shell scripts by name."""
    at.mkdir(parents=True)
    for name, script in scripts.items():
        (at / name).write_text(f"#!/bin/sh\n{script}\n")
        (at / name).chmod(0o755)
    return at


def _until(what: Any, why: str) -> None:
    until = time.monotonic() + 30
    while not what():
        assert time.monotonic() < until, why
        time.sleep(0.05)


#: A docker that has every image, and keeps what it is to run, an argument a line.
DOCKER = 'if [ "$1" = run ]; then printf "%s\\n" "$@" "" >>"$SAID/docker"; fi'


#: A uv whose Pythons the one of this checkout's virtualenv is among.
UV = f"echo '{Path(sys.executable).resolve().parents[2]}'"


def _containers(said: Path) -> list[list[str]]:
    return [run.split("\n") for run in said.read_text().strip("\n").split("\n\n")]


def _after(run: list[str], option: str) -> list[str]:
    """What an option is given in `run`, each time it is there."""
    return [run[at + 1] for at, one in enumerate(run) if one == option]


def test_every_test_of_coganchor_runs_in_a_container(tmp_path: Path) -> None:
    """Whichever program it is started by: nothing but its lint and its build is the runner's."""
    workspace, said = tmp_path / "workspace", tmp_path / "said"
    said.mkdir()
    (workspace / "target/debug").mkdir(parents=True)
    for program in ("coganchor", "hmz-connector", "hmz-daemon"):
        (workspace / "target/debug" / program).write_text("")
        (workspace / "target/debug" / program).chmod(0o755)
    for one in (".github", "packages/hmz-coganchor/ci"):
        shutil.copytree(ROOT / one, workspace / one)
    # A cargo that has each test executable run by what it was told to.
    cargo = """
    echo "$@" >>"$SAID/cargo"
    [ "$1" = test ] || exit 0
    runner=$(printf '%s\\n' "$@" | sed -n 's/^target."cfg(unix)".runner = "\\(.*\\)"$/\\1/p')
    exec $runner /bin/a-test-executable
    """
    (workspace / ".venv/bin").mkdir(parents=True)
    (workspace / ".venv/bin/python").symlink_to(sys.executable)
    uv = f'if [ "$1" = python ]; then {UV}; else echo "$@" >>"$SAID/uv"; fi'
    beside = _programs(
        tmp_path / "bin", cargo=cargo, docker=DOCKER, uv=uv, sudo=":", sysctl=":"
    )
    ran = subprocess.run(
        ["bash", str(RUN_TASK), "run", "hmz-coganchor"],
        cwd=workspace,
        env={
            **os.environ,
            "PATH": f"{beside}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "SAID": str(said),
            "RUNNER_TEMP": str(tmp_path),
            "CI_SHARED_DIRECTORY": str(tmp_path / "shared"),
            "GITHUB_ACTIONS": "",
            # Not what the run that this test is part of was told, which would build a release too.
            **dict.fromkeys(("RUN_RUST", "RUN_UNIT", "RUN_INT"), "true"),
            "RUN_MUSL_RELEASE": "false",
        },
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    # Nothing by the runner's own uv.
    assert not (said / "uv").exists(), (said / "uv").read_text()
    tested = [
        one
        for one in (said / "cargo").read_text().splitlines()
        if one.startswith("test ")
    ]
    containers = _containers(said / "docker")
    rust = [run for run in containers if run[-1] == "/bin/a-test-executable"]
    assert len(tested) == len(rust) >= 5
    # Those of root are, and no other.
    assert ["of_root --" in one for one in tested] == [
        _after(run, "--user") == ["0"] for run in rust
    ]
    python = [
        next(one for one in run if one.startswith("packages/hmz-coganchor/tests/"))
        for run in containers
        if "pytest" in run
    ]
    assert len(python) == len(containers) - len(rust)
    for suite in ("unit", "integration"):
        assert f"packages/hmz-coganchor/tests/{suite}" in python


def test_a_container_has_what_the_fences_are_made_of(tmp_path: Path) -> None:
    beside = _programs(tmp_path / "bin", docker=DOCKER, uv=UV)
    env = {
        **os.environ,
        "PATH": f"{beside}:{os.environ['PATH']}",
        "SAID": str(tmp_path),
    }

    for options in ([], ["--root"]):
        subprocess.run(
            [str(CI / "in-container.sh"), *options, "a-test", "an argument"],
            cwd=ROOT / "packages",
            env=env,
            check=True,
            timeout=60,
        )

    for run, root in zip(_containers(tmp_path / "docker"), (False, True), strict=True):
        assert run[-3:] == ["--", "a-test", "an argument"]
        assert {"--rm", "--init", "--interactive"} <= {*run}
        # Docker's own fences refuse the namespaces and the mounts that ours are made of.
        assert {*_after(run, "--security-opt")} == {
            "seccomp=unconfined",
            "apparmor=unconfined",
            "systempaths=unconfined",
        }
        # Where it is outside, as its path is compiled into what runs there.
        assert f"{ROOT}:{ROOT}" in _after(run, "--volume")
        assert _after(run, "--workdir") == [str(ROOT / "packages")]
        assert "/tmp" in _after(run, "--volume")
        assert _after(run, "--user") == (["0"] if root else [])
        assert _after(run, "--cap-add") == (["ALL"] if root else [])


def test_a_python_that_a_container_has_not_is_refused(tmp_path: Path) -> None:
    """One of the system, say, which a virtualenv is as well of."""
    beside = _programs(
        tmp_path / "bin", docker=DOCKER, uv=f"echo {tmp_path / 'pythons'}"
    )

    ran = subprocess.run(
        [str(CI / "in-container.sh"), "a-test"],
        env={
            **os.environ,
            "PATH": f"{beside}:{os.environ['PATH']}",
            "SAID": str(tmp_path),
        },
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert ran.returncode == 1
    assert "uv sync --managed-python" in ran.stderr
    assert not (tmp_path / "docker").exists()
    # Where a mount names what is not there, docker makes it, and it is root's.
    assert not (tmp_path / "pythons").exists()


def test_the_executable_of_the_doc_tests_is_in_its_container(tmp_path: Path) -> None:
    """Which rustdoc makes in the temporary directory, and cargo has run as any other."""
    beside = _programs(tmp_path / "bin", docker=DOCKER, uv=UV)
    made = _programs(tmp_path / "rustdoctestAbC123", rust_out=":")

    subprocess.run(
        [str(CI / "in-container.sh"), str(made / "rust_out")],
        env={
            **os.environ,
            "PATH": f"{beside}:{os.environ['PATH']}",
            "SAID": str(tmp_path),
        },
        check=True,
        timeout=60,
    )

    (run,) = _containers(tmp_path / "docker")
    assert f"{made}:{made}:ro" in _after(run, "--volume")
    # By which each of them has a process of its own.
    assert "RUSTDOC_DOCTEST_BIN_PATH" in _after(run, "--env")


def test_a_container_ends_with_whoever_waits_for_it(tmp_path: Path) -> None:
    """However that ends: `limited.py` kills a docker client, which leaves its container."""
    # What is in the container, run here by a docker that hands it its input, as the real one does.
    machine = tmp_path / "ci"
    machine.mkdir()
    shutil.copy2(CI / "clean-machine.sh", machine)
    (machine / "preflight.py").write_text("")
    pid = tmp_path / "pid"
    docker = f"""
    [ "$1" = run ] || exit 0
    cat | HOME={tmp_path} setsid {machine}/clean-machine.sh -- \
      sh -c 'read -r of </proc/$$/task/$$/children; echo $$ "[$of]" >{pid}; exec sleep 100'
    """
    beside = _programs(tmp_path / "bin", docker=docker, uv=UV)
    waiting = subprocess.Popen(
        [str(CI / "in-container.sh"), "a-test"],
        env={**os.environ, "PATH": f"{beside}:{os.environ['PATH']}"},
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        _until(lambda: pid.exists() and pid.read_text().strip(), "it never began")
        runs, children = pid.read_text().split()
        runs = Path("/proc") / runs
        # An input that is at its end is not what it was given, or it would end at once.
        time.sleep(1)
        assert runs.exists()
        assert waiting.poll() is None
        # A test that looks at its children finds none that it did not start.
        assert children == "[]"
    finally:
        os.killpg(waiting.pid, signal.SIGKILL)
        waiting.wait()
    _until(lambda: not runs.exists(), "it was left running")


@pytest.mark.parametrize("cannot", ["", "landlock", "bwrap"])
def test_a_machine_whose_tests_would_be_skipped_is_refused(
    tmp_path: Path, cannot: str
) -> None:
    """A test says so to nobody, and passes."""
    at = tmp_path / "packages/hmz-coganchor/ci"
    at.mkdir(parents=True)
    shutil.copy2(CI / "preflight.py", at)
    able = f"""
    case "$*" in
    *--sandbox={cannot or "none"}) echo '{{"fs": true, "net": false}}' ;;
    *) echo '{{"fs": true, "net": true}}' ;;
    esac
    """
    _programs(tmp_path / "target/debug", coganchor=able)
    names = ("bwrap", "node", "sqlite3", "ssh", "tcsh", "unshare", "uv")
    beside = _programs(tmp_path / "bin", **dict.fromkeys(names, ":"))

    def said(*options: str, path: Path = beside) -> tuple[int, str]:
        ran = subprocess.run(
            [sys.executable, str(at / "preflight.py"), *options],
            env={**os.environ, "PATH": f"{path}:/nowhere"},
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return ran.returncode, ran.stdout

    status, printed = said()
    assert ("cannot hold paths and the network" in printed) == bool(cannot)
    if cannot:
        assert status == 1
        assert f"{cannot} cannot hold" in printed
    # What needs no fence asks for none.
    assert "cannot hold" not in said("--unfenced")[1]
    for name in names:
        (beside / name).rename(tmp_path / name)
        status, printed = said("--unfenced")
        assert status == 1
        assert f"no {name} on PATH" in printed
        (tmp_path / name).rename(beside / name)


def test_the_image_of_the_end_to_end_tests_is_pulled_by_digest(
    tmp_path: Path,
) -> None:
    """And given the name that the tests know it by: a tag is whatever its registry says today."""
    workspace = tmp_path / "workspace"
    shutil.copytree(ROOT / ".github", workspace / ".github")
    at = "tests/e2e/machines"
    shutil.copytree(ROOT / at, workspace / at)
    _programs(
        workspace / "target/debug",
        **{"coganchor": ":", "hmz-connector": ":", "hmz-daemon": ":"},
    )
    docker = 'echo "$@" >>"$SAID"; if [ "$1" = info ]; then echo active; fi'
    beside = _programs(tmp_path / "bin", docker=docker, uv=":")

    subprocess.run(
        ["bash", str(RUN_TASK), "run", "e2e/machines"],
        cwd=workspace,
        env={
            **os.environ,
            "PATH": f"{beside}:{os.environ['PATH']}",
            "SAID": str(tmp_path / "docker"),
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_ACTIONS": "true",
        },
        check=True,
        timeout=60,
    )

    told = [one.split() for one in (tmp_path / "docker").read_text().splitlines()]
    (pulled,) = (one[-1] for one in told if one[0] == "pull")
    assert re.fullmatch(rf"{re.escape(IMAGE)}@sha256:[0-9a-f]{{64}}", pulled)
    assert [one[1:] for one in told if one[0] == "tag"] == [[pulled, IMAGE]]


def test_what_an_image_is_made_from_is_kept_fresh() -> None:
    """By Dependabot, which looks nowhere that it is not told of."""
    listed = subprocess.run(
        ["git", "ls-files", "*Dockerfile"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert "packages/hmz-coganchor/ci/Dockerfile" in listed
    updates = cast(
        "list[dict[str, Any]]",
        yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())["updates"],
    )
    looked_at = {
        directory
        for update in updates
        if update["package-ecosystem"] == "docker"
        for directory in update.get("directories") or [update["directory"]]
    }
    assert {f"/{Path(one).parent.as_posix()}" for one in listed} == looked_at
