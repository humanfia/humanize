"""The coding task done by a stand-in `claude` on a real container, swarm task and ssh host.

The stand-in runs here and what it runs lands on the machine, as a signed-in CLI's commands do
in `tests/e2e/test_machines_*.py`: it writes the functions the sample project wants, and the
name of the machine it wrote them on. The host is a container that sshd runs in: `localhost`
is no other machine, and its files are this one's. Each skips, saying why, where the machine is
not here: no docker daemon holding `python:3.12-slim`, or no swarm this machine manages.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from hmz.envdrivers import sharing
from hmz.envdrivers.builtin.docker.docker_driver import IMAGE
from tests.e2e.doubles_machines import (
    contained,
    docker,
    done,
    held,
    hmz,
    holds_image,
    managed,
    run,
)
from tests.support.doubles_core import AGENT, install, priced
from tests.support.doubles_daemon import until

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.e2e.doubles_machines import Seen

pytestmark = pytest.mark.timeout(600)

#: What the stand-in runs, as one script: the task, and where it was.
_DOES = """
sed -i '/^def median/,$d' stats.py
cat >> stats.py <<'PY'
def median(values: list[float]) -> float:
    if not values:
        raise ValueError("median of nothing")
    kept, half = sorted(values), len(values) // 2
    return kept[half] if len(values) % 2 else (kept[half - 1] + kept[half]) / 2


def mode(values: list[float]) -> float:
    if not values:
        raise ValueError("mode of nothing")
    return min(set(values), key=lambda one: (-values.count(one), one))
PY
echo "$(hostname) ssh=${SSH_CONNECTION:+yes}" > where.txt
"""


@pytest.fixture
def codes(tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in, the only agent on `PATH`."""
    install(tmp_path, monkeypatch)
    priced()


def _coded(tmp_path: Path, workspace: Path, env: str) -> Seen:
    """Has the stand-in do the task in `env`."""
    task = f"run: {json.dumps([['sh', '-c', _DOES]])}"
    return run(tmp_path, workspace, env, agent=AGENT, task=task)


def _done_there(workspace: Path, seen: Seen) -> None:
    """Fails unless the task was done in `workspace`, by the machine that is `seen`."""
    contained(seen)
    done(workspace)
    ssh = "yes" if seen.ssh else ""
    assert (workspace / "where.txt").read_text() == f"{seen.hostname} ssh={ssh}\n"


#: A machine that is reached over ssh alone.
_HOST = f"""\
FROM {IMAGE}
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends openssh-server
RUN mkdir -p /run/sshd && install -d -m 700 /root/.ssh
CMD ["/usr/sbin/sshd", "-D", "-e"]
"""

#: The machine's own `ssh`, told of the host by a file of the test's rather than its user's.
_SSH = """\
#!/bin/sh
exec {ssh} -F {config} "$@"
"""

_CONFIG = """\
IdentityFile {at}/key
IdentitiesOnly yes
UserKnownHostsFile {at}/known_hosts
StrictHostKeyChecking yes
"""


@pytest.fixture
def host(codes: None, tmp_path: Path) -> Iterator[tuple[str, str]]:
    """A host only ssh reaches: its container, and `user@name:port`."""
    del codes
    holds_image()
    at = tmp_path / "ssh"
    at.mkdir()
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(at / "key")],
        check=True,
    )
    (at / "config").write_text(_CONFIG.format(at=at))
    wrapped = tmp_path / "bin" / "ssh"
    wrapped.write_text(_SSH.format(ssh=shutil.which("ssh"), config=at / "config"))
    wrapped.chmod(0o755)
    image = subprocess.run(
        ["docker", "build", "--quiet", "-"],
        input=_HOST,
        capture_output=True,
        text=True,
        timeout=400,
        check=True,
    ).stdout.strip()
    container = docker("run", "--detach", "--publish", "127.0.0.1::22", image).strip()
    try:
        trusted = "/root/.ssh/authorized_keys"
        docker("cp", str(at / "key.pub"), f"{container}:{trusted}")
        docker("exec", container, "chown", "root:root", trusted)
        port = docker("port", container, "22/tcp").strip().rpartition(":")[2]

        def known() -> bool:
            scans = ["ssh-keyscan", "-p", port, "127.0.0.1"]
            said = subprocess.run(scans, capture_output=True, text=True, check=False)
            (at / "known_hosts").write_text(said.stdout)
            return "ssh-ed25519" in said.stdout

        assert until(known), docker("logs", container)
        yield container, f"root@127.0.0.1:{port}"
    finally:
        docker("rm", "--force", container)


def test_what_an_agent_runs_lands_in_a_docker_container(
    codes: None, workspace: Path, tmp_path: Path
) -> None:
    holds_image()
    before = held("ps", "--all")
    runtimes = hmz(tmp_path / "here").runtimes
    runtimes.add(runtimes.new("docker", "box"))

    _done_there(workspace, _coded(tmp_path, workspace, f"docker@box{workspace}"))

    assert held("ps", "--all") == before, "the container was left behind"


def test_containers_a_dead_run_left_go_with_the_next_run(
    codes: None, workspace: Path, tmp_path: Path
) -> None:
    """REQ-ENVDRV-015: whether they run still or, as after a restart of their host, do not."""
    holds_image()
    before = held("ps", "--all")
    runtimes = hmz(tmp_path / "here").runtimes
    runtimes.add(runtimes.new("docker", "box"))
    # A process that is gone, and one that is not.
    with subprocess.Popen([sys.executable, "-c", ""]) as dead:
        pass
    made: dict[str, str] = {}
    try:
        for name, pid in (
            ("runs", dead.pid),
            ("stopped", dead.pid),
            ("ours", os.getpid()),
        ):
            marks = {
                sharing.OWNER: os.getuid(),
                sharing.PROVIDER: "box",
                sharing.HOST: socket.gethostname(),
                sharing.PID: pid,
            }
            labels = [f"--label={key}={value}" for key, value in marks.items()]
            sleeps = ("--init", *labels, IMAGE, "sleep", "600")
            made[name] = docker("run", "--detach", *sleeps).strip()
        docker("stop", "--time", "0", made["stopped"], made["ours"])

        _done_there(workspace, _coded(tmp_path, workspace, f"docker@box{workspace}"))

        there = docker("ps", "--all", "--quiet", "--no-trunc").split()
        assert {name for name, one in made.items() if one in there} == {"ours"}
    finally:
        docker("rm", "--force", *made.values())
    assert held("ps", "--all") == before


def test_what_an_agent_runs_lands_in_a_swarm_task(
    codes: None, workspace: Path, tmp_path: Path
) -> None:
    holds_image()
    node = managed()
    before = held("service", "ls")
    runtimes = hmz(tmp_path / "here").runtimes
    runtimes.add(runtimes.new("swarm", "hive", {"constraints": [f"node.id=={node}"]}))

    _done_there(workspace, _coded(tmp_path, workspace, f"swarm@hive{workspace}"))

    assert held("service", "ls") == before, "the service was left behind"


def test_what_an_agent_runs_lands_on_a_host_over_ssh(
    host: tuple[str, str], workspace: Path, tmp_path: Path
) -> None:
    container, address = host
    # The host's alone: here, the agent is given a mirror of it at the same path.
    there = tmp_path / "there" / "stats"
    docker("exec", container, "mkdir", "-p", str(there.parent))
    docker("cp", str(workspace), f"{container}:{there}")

    seen = _coded(tmp_path, workspace, f"ssh@[{address}]{there}")

    assert seen.ssh, "the machine was not reached over ssh"
    assert not (workspace / "where.txt").exists()
    shutil.rmtree(workspace)
    docker("cp", f"{container}:{there}", str(workspace))
    _done_there(workspace, seen)
