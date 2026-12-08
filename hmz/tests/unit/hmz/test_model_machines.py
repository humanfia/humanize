"""What a runtime is, field by field: `hmz.model.machines`."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from hmz.model import machines
from hmz.model.machines import (
    APPLE_CONTAINER,
    BACKENDS,
    DOCKER,
    IMPORTED,
    SLURM,
    SSH,
    SWARM,
    AppleContainerRuntime,
    DockerRuntime,
    SlurmRuntime,
    SSHHost,
    SSHRuntime,
    SwarmRuntime,
    docker_endpoint,
    imported_as,
    new,
)

# ------------------------------------------------------------------------- SSHRuntime


def test_an_ssh_runtime_is_reached_with_everything_it_says() -> None:
    runtime = SSHRuntime(
        name="gpu",
        host="10.0.0.1",
        user="me",
        port=2222,
        identity_file="/keys/id",
        proxy_jump="jump@bastion:22",
        options={"ServerAliveInterval": "30"},
        alias="gpu-alias",
        config="/etc/ssh/other",
    )

    assert runtime.destination() == "gpu-alias"
    assert runtime.login() == "me@gpu-alias"
    assert runtime.settings() == (
        ("F", "/etc/ssh/other"),
        ("HostName", "10.0.0.1"),
        ("IdentityFile", "/keys/id"),
        ("ProxyJump", "jump@bastion:22"),
        ("ServerAliveInterval", "30"),
    )


def test_a_bare_ssh_runtime_is_its_host() -> None:
    runtime = SSHRuntime(name="box", host="box.example")

    assert runtime.login() == "box.example"
    assert runtime.settings() == ()


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"name": "-x", "host": "h"}, "invalid runtime name"),
        ({"name": "x"}, "requires a hostname or an alias"),
        ({"name": "x", "host": "-oProxyCommand=evil"}, "invalid ssh host"),
        ({"name": "x", "host": "h", "user": "a b"}, "invalid ssh user"),
        ({"name": "x", "host": "h", "port": 70000}, "invalid port"),
        ({"name": "x", "host": "h", "proxy_jump": "a b"}, "invalid jump host"),
        ({"name": "x", "host": "h", "identity_file": 'a"b'}, "newlines or quotes"),
        ({"name": "x", "host": "h", "config": "a\nb"}, "newlines or quotes"),
        (
            {"name": "x", "host": "h", "workdir": "relative"},
            "must be absolute or under",
        ),
        ({"name": "x", "host": "h", "made": "guessed"}, "made must be"),
        ({"name": "x", "host": "h", "options": {"F": "/x"}}, "invalid ssh option"),
        ({"name": "x", "host": "h", "options": {"1bad": "v"}}, "invalid ssh option"),
        (
            {"name": "x", "host": "h", "options": {"Port": "22"}},
            "must be set with port",
        ),
        ({"name": "x", "host": "h", "options": {"Compression": ""}}, "cannot be empty"),
        (
            {"name": "x", "host": "h", "fallback": ("ssh:x",)},
            "cannot fall back to itself",
        ),
        ({"name": "x", "host": "h", "fallback": ("ssh:y", "ssh:y")}, "is named twice"),
        (
            {"name": "x", "host": "h", "fallback": ("nowhere",)},
            "must be <backend>:<name>",
        ),
    ],
)
def test_what_ssh_could_not_be_told_is_refused(said: dict[str, Any], why: str) -> None:
    with pytest.raises(ValueError, match=re.escape(why)):
        SSHRuntime(**said)


@pytest.mark.parametrize("workdir", ["", "~", "~/w", "/abs"])
def test_a_workdir_is_absolute_or_under_home(workdir: str) -> None:
    assert SSHRuntime(name="x", host="h", workdir=workdir).workdir == workdir


# --------------------------------------------------------------- Docker and the rest


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"endpoint": "nowhere"}, "is not a docker endpoint"),
        ({"endpoint": "tcp://h:99999"}, "is not a docker endpoint"),
        ({"endpoint": "ssh://h?x=1"}, "is not a docker endpoint"),
        ({"endpoint": "unix:///s?x=1"}, "is not a docker endpoint"),
        ({"endpoint": "context:-bad"}, "is not a docker endpoint"),
        ({"tls_dir": "/certs"}, "require a tcp:// endpoint"),
        ({"image": "two words"}, "invalid image"),
        ({"runtime": "-x"}, "invalid OCI runtime"),
        ({"run_args": ("a\nb",)}, "cannot contain newlines"),
        ({"gpus": ("bad id",)}, "invalid GPU id"),
        ({"gpus": ("0", "0")}, "duplicate GPU"),
        ({"cpus": -1.0}, "cannot be negative"),
        ({"memory": -1}, "cannot be negative"),
        ({"gpu_memory": -1}, "cannot be negative"),
        ({"max_containers": -1}, "cannot be negative"),
        ({"name_prefix": "-team"}, "invalid name prefix"),
        ({"name_prefix": "team-"}, "invalid name prefix"),
        ({"name_prefix": "team.a"}, "invalid name prefix"),
        ({"name_prefix": "team a"}, "invalid name prefix"),
        ({"name_prefix": "t" * 55}, "longer than 54 characters"),
        ({"made": IMPORTED}, "made must be typed"),
        ({"container": "-c"}, "invalid container '-c'"),
        ({"container": "a b"}, "invalid container"),
        ({"exec_user": "me"}, "exec user 'me' is not UID[:GID]"),
        ({"exec_user": "1:"}, "is not UID[:GID]"),
        ({"exec_env": ("A",)}, "exec variable 'A' is not NAME=VALUE"),
        ({"exec_env": ("1A=x",)}, "is not NAME=VALUE"),
        ({"exec_env": ("A=a\nb",)}, "is not NAME=VALUE"),
        ({"exec_wrapper": ("",)}, "exec wrapper word '' is empty or two lines"),
        ({"exec_wrapper": ("a\nb",)}, "is empty or two lines"),
        (
            {"container": "box", "image": "debian:13", "cpus": 2.0},
            (
                "running container box starts none, so it cannot say an image or "
                "what it may hand out"
            ),
        ),
        ({"container": "box", "run_args": ("--x",)}, "cannot say run arguments"),
        ({"container": "box", "runtime": "nvidia"}, "cannot say an OCI runtime"),
        ({"container": "box", "name_prefix": "team-a"}, "cannot say a name prefix"),
        ({"container": "box", "gpu_memory": 1}, "cannot say what it may hand out"),
        ({"container": "box", "max_containers": 2}, "cannot say a container limit"),
    ],
)
def test_what_a_docker_daemon_could_not_be_told_is_refused(
    said: dict[str, Any], why: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(why)):
        DockerRuntime(name="box", **said)


@pytest.mark.parametrize(
    "endpoint",
    [
        "local",
        "unix:///var/run/docker.sock",
        "tcp://h:2376",
        "ssh://me@h:22",
        "ssh:gpu",
        "context:prod",
    ],
)
def test_every_spelling_of_a_daemon_is_taken(endpoint: str) -> None:
    assert DockerRuntime(name="box", endpoint=endpoint).endpoint == endpoint


def test_a_daemon_says_what_every_exec_into_its_containers_is_told() -> None:
    runtime = new(
        DOCKER,
        "box",
        container="build-box",
        exec_user="1000:100",
        exec_env=["A=1", "B="],
        exec_wrapper=["/w", "64"],
        workdir="/srv",
    )

    assert isinstance(runtime, DockerRuntime)
    assert runtime.exec_options() == (
        ("user", "1000:100"),
        ("env", "A=1"),
        ("env", "B="),
        ("exec", "/w"),
        ("exec", "64"),
    )
    assert DockerRuntime(name="bare").exec_options() == ()
    held = runtime.held()
    assert (held["container"], held["exec_env"]) == ("build-box", ["A=1", "B="])
    assert (
        new(
            DOCKER,
            "box",
            **{k: v for k, v in held.items() if k not in ("backend", "name")},
        )
        == runtime
    )


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"endpoint": "nowhere"}, "is not a docker endpoint"),
        ({"tls_dir": "/certs"}, "require a tcp:// endpoint"),
        ({"image": "a b"}, "invalid image"),
        ({"run_args": ("\0",)}, "cannot contain newlines"),
        ({"cpus": -1.0}, "cannot be negative"),
        ({"max_tasks": -1}, "cannot be negative"),
        ({"gpu_resource": "1bad"}, "invalid generic resource"),
        ({"constraints": ("node.role",)}, "invalid constraint"),
        ({"constraints": ("node.role==x\ny",)}, "invalid constraint"),
        ({"nodes": {"-n": "gpu"}}, "invalid node host name"),
        ({"nodes": {"n": "not a destination"}}, "is neither a saved ssh host"),
        ({"name_prefix": "_team"}, "invalid name prefix"),
        ({"name_prefix": "team/a"}, "invalid name prefix"),
        ({"name_prefix": "t" * 55}, "longer than 54 characters"),
        ({"made": IMPORTED}, "made must be typed"),
    ],
)
def test_what_a_swarm_could_not_be_told_is_refused(
    said: dict[str, Any], why: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(why)):
        SwarmRuntime(name="sw", **said)


@pytest.mark.parametrize("prefix", ["t", "team-a", "Team_2", "t" * 54])
@pytest.mark.parametrize("backend", [DOCKER, SWARM])
def test_a_name_prefix_is_kept_as_it_was_written(backend: str, prefix: str) -> None:
    runtime = new(backend, "box", name_prefix=prefix)

    assert runtime.held()["name_prefix"] == prefix
    assert new(backend, "box", name_prefix="").held()["name_prefix"] == ""


def test_a_swarm_takes_constraints_and_nodes_it_can_reach() -> None:
    runtime = SwarmRuntime(
        name="sw",
        constraints=("node.labels.gpu == true", "node.role!=manager"),
        nodes={"n1": "gpu", "n2": "me@10.0.0.2:22"},
        gpu_resource="NVIDIA-GPU",
    )

    assert runtime.held()["nodes"] == {"n1": "gpu", "n2": "me@10.0.0.2:22"}


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"image": "a b"}, "invalid image"),
        ({"run_args": ("\n",)}, "cannot contain newlines"),
        ({"cpus": -1.0}, "cannot be negative"),
        ({"memory": -1}, "cannot be negative"),
        ({"max_containers": -1}, "cannot be negative"),
        ({"workdir": "rel"}, "must be absolute or under"),
        ({"made": IMPORTED}, "made must be typed"),
    ],
)
def test_what_apple_containers_could_not_be_told_is_refused(
    said: dict[str, Any], why: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(why)):
        AppleContainerRuntime(name="mac", **said)


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"partition": "a b"}, "invalid partition"),
        ({"account": "-x"}, "invalid account"),
        ({"qos": "a,b"}, "invalid quality of service"),
        ({"time": "soon"}, "invalid time"),
        ({"time": "1:2:3:4"}, "invalid time"),
        ({"constraint": "-x"}, "invalid constraint"),
        ({"constraint": "a b"}, "invalid constraint"),
        ({"python": "python3"}, "must be absolute or under ~/"),
        ({"python": "/a\nb"}, "cannot contain newlines"),
        ({"via": "ssh"}, "via must be srun or tcp"),
        ({"run_args": ("\n",)}, "cannot contain newlines"),
        ({"cpus": -1.0}, "cannot be negative"),
        ({"memory": -1}, "cannot be negative"),
        ({"max_jobs": -1}, "cannot be negative"),
        ({"max_wait": -1}, "cannot be negative"),
        ({"workdir": "rel"}, "must be absolute or under"),
        ({"fallback": ("slurm:sl",)}, "cannot fall back to itself"),
        ({"made": IMPORTED}, "made must be typed"),
    ],
)
def test_what_a_slurm_cluster_could_not_be_told_is_refused(
    said: dict[str, Any], why: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(why)):
        SlurmRuntime(name="sl", **said)


@pytest.mark.parametrize(
    "time", ["30", "30:00", "4:00:00", "1-0", "1-12", "1-12:30", "2-0:0:0", "UNLIMITED"]
)
def test_a_slurm_time_is_any_time_sbatch_takes(time: str) -> None:
    assert SlurmRuntime(name="sl", time=time).time == time


def test_a_slurm_cluster_takes_what_its_jobs_are_submitted_under() -> None:
    runtime = SlurmRuntime(
        name="sl",
        partition="cpu_short",
        account="team.a",
        qos="normal",
        time="4:00:00",
        constraint="gpu&(a100|h100)",
        python="~/.local/bin/python3.12",
        via="tcp",
        run_args=("--exclusive",),
        max_jobs=8,
        max_wait=600,
    )

    assert (
        new(
            SLURM,
            "sl",
            **{
                key: value
                for key, value in runtime.held().items()
                if key not in ("backend", "name")
            },
        )
        == runtime
    )
    assert runtime.held()["backend"] == SLURM


def test_a_runtime_is_written_down_with_its_backend_and_every_field() -> None:
    held = DockerRuntime(name="box", gpus=("0",), fallback=("ssh:gpu",)).held()

    assert held["backend"] == DOCKER
    assert held["gpus"] == ["0"]
    assert held["fallback"] == ["ssh:gpu"]
    assert held["name"] == "box"


# -------------------------------------------------------------------------------- new


@pytest.mark.parametrize(
    ("backend", "kind"),
    [
        (SSH, SSHRuntime),
        (DOCKER, DockerRuntime),
        (SWARM, SwarmRuntime),
        (APPLE_CONTAINER, AppleContainerRuntime),
        (SLURM, SlurmRuntime),
    ],
)
def test_a_runtime_is_made_of_whichever_backend(backend: str, kind: type) -> None:
    fields = {"host": "h"} if backend == SSH else {}

    assert isinstance(new(backend, "r", **fields), kind)


def test_fields_are_taken_as_json_holds_them() -> None:
    runtime = new(DOCKER, "box", cpus=2, memory=4.0, gpus=["0", 1], run_args=("--x",))

    assert isinstance(runtime, DockerRuntime)
    assert runtime.cpus == 2.0
    assert runtime.memory == 4
    assert runtime.gpus == ("0", "1")
    assert new(SSH, "s", host="h", options={"A": 1}).held()["options"] == {"A": "1"}


@pytest.mark.parametrize(
    ("backend", "fields"),
    [
        ("ftp", {}),
        (DOCKER, {"nope": 1}),
        (DOCKER, {"cpus": "two"}),
        (DOCKER, {"cpus": True}),
        (DOCKER, {"memory": 1.5}),
        (DOCKER, {"memory": "1"}),
        (DOCKER, {"gpus": "0"}),
        (DOCKER, {"image": 3}),
        (SWARM, {"nodes": ["n"]}),
    ],
)
def test_a_field_of_another_type_is_refused(
    backend: str, fields: dict[str, Any]
) -> None:
    with pytest.raises(ValueError, match=r"runtime backend|unknown|cannot be"):
        new(backend, "r", **fields)


def test_a_backends_list_is_what_an_environment_may_name() -> None:
    assert BACKENDS == (SSH, DOCKER, SWARM, APPLE_CONTAINER, SLURM)


@pytest.mark.parametrize(
    "endpoint", ["nowhere", "tcp://h:0", "tcp://h", "tcp://h:1?x=y"]
)
def test_an_endpoint_that_does_not_read_is_refused(endpoint: str) -> None:
    with pytest.raises(ValueError, match="is not a docker endpoint"):
        docker_endpoint(endpoint)


@pytest.mark.parametrize(
    ("alias", "name"), [("gpu", "gpu"), ("a+b", "a-b"), ("._x", "x"), ("+", "")]
)
def test_a_host_is_imported_under_its_alias_made_a_name(alias: str, name: str) -> None:
    assert imported_as(alias) == name


def test_a_runtime_says_the_file_it_is_kept_in_once_something_keeps_them() -> None:
    was = machines.keeps(None)
    try:
        with pytest.raises(LookupError):
            _ = SSHRuntime(name="box", host="h").at

        assert machines.keeps(lambda: Path("/kept/settings.toml")) is None

        assert SSHRuntime(name="box", host="h").at == Path("/kept/settings.toml")
    finally:
        machines.keeps(was)


def test_an_ssh_host_is_what_ssh_resolves_it_to() -> None:
    one = SSHHost("box", "10.0.0.1", "me", 22)

    assert (one.identity_files, one.proxy_jump) == ((), "")


# ------------------------------------------------------------------- any other backend


def test_a_runtime_may_fall_back_to_any_backends_runtime() -> None:
    made = SSHRuntime(name="x", host="h", fallback=("e2b:sandbox", "docker:box"))
    assert made.fallback == ("e2b:sandbox", "docker:box")
    with pytest.raises(ValueError, match="must be <backend>:<name>"):
        SSHRuntime(name="x", host="h", fallback=("No_Id:box",))


def test_a_runtime_of_another_backend_keeps_its_fields_as_written() -> None:
    made = machines.backend_runtime(
        "e2b", "sb", template="base", workdir="/w", fallback=["docker:box"]
    )
    assert made == machines.BackendRuntime(
        backend="e2b",
        name="sb",
        config={"template": "base", "workdir": "/w"},
        fallback=("docker:box",),
    )
    assert made.workdir == "/w"
    assert made.held() == {
        "backend": "e2b",
        "name": "sb",
        "template": "base",
        "workdir": "/w",
        "fallback": ["docker:box"],
    }


@pytest.mark.parametrize(
    ("backend", "name", "fields", "why"),
    [
        ("E2B", "sb", {}, "not an env backend id"),
        ("local", "sb", {}, "local has no runtimes"),
        ("e2b", "sb", {"fallback": ["local:x"]}, "names local, which has no runtimes"),
        (SSH, "sb", {}, "is a SSHRuntime"),
        ("e2b", "-sb", {}, "invalid runtime name"),
        ("e2b", "sb", {"fallback": "docker:box"}, "fallback cannot be"),
        ("e2b", "sb", {"fallback": ["e2b:sb"]}, "cannot fall back to itself"),
    ],
)
def test_what_no_runtime_of_another_backend_is_is_refused(
    backend: str, name: str, fields: dict[str, Any], why: str
) -> None:
    with pytest.raises(ValueError, match=why):
        machines.backend_runtime(backend, name, **fields)
