"""Reading a target, and the commands that reach one: no process is started and no socket opened."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from hmz.coganchor import transport
from hmz.coganchor.transport import (
    APPLE,
    EXEC,
    SLURM,
    Endpoint,
    Road,
    Target,
    idling,
    ssh_flags,
)
from tests.homes import setting

# --------------------------------------------------------------------------- targets


@pytest.mark.parametrize(
    ("spec", "target"),
    [
        ("local", Target("local")),
        ("local:/srv/w", Target("local", path="/srv/w")),
        ("ssh://box", Target("ssh", host="box")),
        ("ssh://me@box:2222", Target("ssh", host="me@box", port=2222)),
        ("ssh://[::1]:22", Target("ssh", host="[::1]", port=22)),
        (
            "ssh://box?IdentityFile=/k&F=/cfg",
            Target("ssh", host="box", options=(("IdentityFile", "/k"), ("F", "/cfg"))),
        ),
        (
            "ssh://box?ProxyJump=a%20b",
            Target("ssh", host="box", options=(("ProxyJump", "a b"),)),
        ),
        ("docker://c", Target("docker", host="c")),
        ("docker://c@local", Target("docker", host="c")),
        ("docker://c@context:far", Target("docker", host="c", path="context:far")),
        ("docker://c@tcp://h:2376", Target("docker", host="c", path="tcp://h:2376")),
        (
            "docker://c?user=1000",
            Target("docker", host="c", options=(("user", "1000"),)),
        ),
        (
            "docker://c?user=1000:100&env=A=b%20c&exec=/w&exec=64@context:far",
            Target(
                "docker",
                host="c",
                path="context:far",
                options=(
                    ("user", "1000:100"),
                    ("env", "A=b c"),
                    ("exec", "/w"),
                    ("exec", "64"),
                ),
            ),
        ),
        (
            "docker://c?env=MAIL=a%40b&env=EMPTY=@local",
            Target(
                "docker", host="c", options=(("env", "MAIL=a@b"), ("env", "EMPTY="))
            ),
        ),
        (f"{APPLE}://box", Target(APPLE, host="box")),
        (f"{SLURM}://42", Target(SLURM, host="42")),
        (
            f"{SLURM}://42?python=/opt/py%20b",
            Target(SLURM, host="42", path="/opt/py b"),
        ),
        (f"{SLURM}://42?python=~/py", Target(SLURM, host="42", path="~/py")),
        ("tcp://h:9", Target("tcp", host="h", port=9)),
        ("tcp://::1:9", Target("tcp", host="::1", port=9)),
    ],
)
def test_a_target_reads_as_what_it_names(spec: str, target: Target) -> None:
    assert Target.parse(spec) == target


@pytest.mark.parametrize(
    "spec",
    [
        "local",
        "local:/srv/w",
        "ssh://box",
        "ssh://me@box:2222",
        "ssh://box?IdentityFile=/k/id&F=/cfg",
        "ssh://box?ProxyJump=a%20b",
        "docker://c",
        "docker://c@context:far",
        "docker://c@unix:///var/run/d.sock",
        "docker://c@tcp://h:2376?tls=/certs",
        "docker://c?user=1000:100&env=A=b%20c&exec=/w&exec=64@context:far",
        "docker://c?env=MAIL=a%40b&exec=a%2Bb%26c@ssh://me@h?IdentityFile=/k",
        f"{APPLE}://box",
        f"{SLURM}://42",
        f"{SLURM}://42?python=/opt/py%20b",
        f"{SLURM}://42?python=~/py",
        "tcp://h:9",
        f"{EXEC}://t",
        f"{EXEC}://t?argv=/bin/run&argv=a%20b&argv=x@y",
        f"{EXEC}://t?argv=/bin/run&quote=1&cache=/c&mirrors=/m&owned=1",
    ],
)
def test_a_target_describes_itself_as_it_was_spelled(spec: str) -> None:
    assert Target.parse(spec).describe() == spec
    assert Target.parse(Target.parse(spec).describe()) == Target.parse(spec)


@pytest.mark.parametrize(
    "spec",
    [
        "",
        "box",
        "http://box",
        "tcp://h",
        "tcp://:9",
        "tcp://h:port",
        "docker://",
        "docker://@local",
        "docker://c@",
        "docker://c@nowhere",
        "docker://c?novalue",
        "docker://c?shell=/bin/sh",
        "docker://c?user=me",
        "docker://c?user=",
        "docker://c?user=1:x",
        "docker://c?user=1&user=2",
        "docker://c?env=A",
        "docker://c?env=1A=x",
        "docker://c?env=A=a%0Ab",
        "docker://c?exec=",
        "docker://c?exec=a%00b",
        f"{APPLE}://",
        f"{APPLE}://a@b",
        f"{APPLE}://a/b",
        f"{SLURM}://",
        f"{SLURM}://job",
        f"{SLURM}://42@n1",
        f"{SLURM}://42?python=py",
        f"{SLURM}://42?other=/x",
        f"{SLURM}://42?python=/a&python=/b",
        "peer://t@b:7",
        "ssh://box?novalue",
        "ssh://box?Key=",
        "ssh://box?1bad=x",
        'ssh://box?Key=a"b',
        "ssh://box?Key=a%0Ab",
        f"{EXEC}://",
        f"{EXEC}://?argv=x",
        f"{EXEC}://a/b",
        f"{EXEC}://a@b",
        f"{EXEC}://t?argv=",
        f"{EXEC}://t?argv=a%0Ab",
        f"{EXEC}://t?argv=a%00b",
        f"{EXEC}://t?cache=rel",
        f"{EXEC}://t?mirrors=~/m",
        f"{EXEC}://t?cache=/a&cache=/b",
        f"{EXEC}://t?quote=yes",
        f"{EXEC}://t?quote=1",
        f"{EXEC}://t?quote=1&argv=/x",
        f"{EXEC}://t?argv=/x&cache=/a%24b",
        f"{EXEC}://t?argv=/x&mirrors=/a%22b",
        f"{EXEC}://t?owned=1&owned=1",
        f"{EXEC}://t?shell=sh",
        f"{EXEC}://t?argv",
    ],
)
def test_a_misspelled_target_is_refused(spec: str) -> None:
    with pytest.raises(ValueError, match=r"target|endpoint"):
        Target.parse(spec)


def test_a_docker_target_names_its_daemon() -> None:
    assert Target.parse("docker://c@context:far").endpoint == Endpoint(context="far")
    assert Target.parse("docker://c").endpoint == Endpoint()
    assert Target.parse("docker://c?user=1@context:far").endpoint == Endpoint(
        context="far"
    )


def test_a_docker_option_that_is_not_one_is_named() -> None:
    with pytest.raises(ValueError, match="user='me' is not a docker exec option"):
        Target.parse("docker://c?user=me")


@pytest.mark.parametrize(("spec", "asked"), [("tcp://h:1", "endpoint")])
def test_a_target_has_only_its_own_kind_of_detail(spec: str, asked: str) -> None:
    with pytest.raises(ValueError, match="is not a"):
        getattr(Target.parse(spec), asked)


# ------------------------------------------------------------------------- endpoints


@pytest.mark.parametrize(
    ("spec", "endpoint"),
    [
        ("", Endpoint()),
        ("local", Endpoint()),
        ("context:far", Endpoint(context="far")),
        ("unix:///var/run/d.sock", Endpoint(host="unix:///var/run/d.sock")),
        ("tcp://h:2375", Endpoint(host="tcp://h:2375")),
        ("tcp://h:2376?tls=/certs", Endpoint(host="tcp://h:2376", certs="/certs")),
        ("ssh://me@h:22", Endpoint(host="ssh://me@h:22")),
        (
            "ssh://h?IdentityFile=/k",
            Endpoint(host="ssh://h", options=(("IdentityFile", "/k"),)),
        ),
    ],
)
def test_an_endpoint_reads_as_the_daemon_it_names(
    spec: str, endpoint: Endpoint
) -> None:
    assert Endpoint.parse(spec) == endpoint


@pytest.mark.parametrize(
    "spec",
    [
        "context:",
        "unix://relative",
        "tcp://h",
        "tcp://h:2376?tls=relative",
        "ssh://",
        "ssh://h/path",
        "ssh://h?bad",
        "npipe:////./pipe/docker",
    ],
)
def test_a_misspelled_endpoint_is_refused(spec: str) -> None:
    with pytest.raises(ValueError, match="unsupported docker endpoint"):
        Endpoint.parse(spec)


@pytest.mark.parametrize(
    "spec",
    [
        "local",
        "context:far",
        "unix:///s",
        "tcp://h:1",
        "tcp://h:1?tls=/c",
        "ssh://h?Port=2",
    ],
)
def test_an_endpoint_spells_itself_back(spec: str) -> None:
    assert str(Endpoint.parse(spec)) == spec


@pytest.mark.parametrize(
    ("spec", "environ", "here"),
    [
        ("local", None, True),
        ("local", "unix:///other.sock", True),
        ("local", "tcp://far:2375", False),
        ("unix:///s", "tcp://far:2375", True),
        ("tcp://h:1", None, False),
        ("ssh://h", None, False),
        ("context:x", None, False),
    ],
)
def test_an_endpoint_is_here_only_when_it_sees_these_files(
    spec: str, environ: str | None, here: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    if environ is None:
        monkeypatch.delenv("DOCKER_HOST", raising=False)
    else:
        monkeypatch.setenv("DOCKER_HOST", environ)
    assert Endpoint.parse(spec).here is here


def test_the_default_daemon_is_left_to_find_itself() -> None:
    assert Endpoint().docker("ps") == ["docker", "ps"]


def test_another_daemon_is_named_with_the_ambient_settings_taken_off() -> None:
    line = Endpoint.parse("tcp://h:2376?tls=/c").docker("ps", "-a")
    assert line[0] == "env"
    taken = {line[at + 1] for at, word in enumerate(line) if word == "-u"}
    assert {"DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY"} <= taken
    assert line[line.index("docker") :] == [
        "docker",
        "--host",
        "tcp://h:2376",
        "--tlsverify",
        "--tlscacert",
        "/c/ca.pem",
        "--tlscert",
        "/c/cert.pem",
        "--tlskey",
        "/c/key.pem",
        "ps",
        "-a",
    ]


def test_a_context_is_named_as_a_context() -> None:
    line = Endpoint(context="far").docker("ps")
    assert line[line.index("docker") :] == ["docker", "--context", "far", "ps"]


def test_an_ssh_daemon_with_options_is_dialled_through_an_ssh_told_them() -> None:
    line = Endpoint.parse("ssh://h?IdentityFile=/k").docker("ps")
    path = next(word for word in line if word.startswith("PATH="))
    shim = Path(path.removeprefix("PATH=").split(os.pathsep)[0])
    script = (shim / "ssh").read_text()
    assert script.startswith("#!/bin/sh")
    assert "exec ssh -o IdentityFile=/k" in script
    assert os.access(shim / "ssh", os.X_OK)
    assert Endpoint.parse("ssh://h?IdentityFile=/k").docker("ps") == line


# ------------------------------------------------------------------------- ssh flags


@pytest.mark.parametrize(
    ("options", "flags"),
    [
        ((), ()),
        ((("F", "/cfg"),), ("-F", "/cfg")),
        ((("Port", "2"), ("User", "me")), ("-o", "Port=2", "-o", "User=me")),
        ((("ProxyCommand", "nc %h %p"),), ("-o", 'ProxyCommand="nc %h %p"')),
    ],
)
def test_ssh_options_become_flags_in_order(
    options: tuple[tuple[str, str], ...], flags: tuple[str, ...]
) -> None:
    assert ssh_flags(options) == flags


# ----------------------------------------------------------------------------- roads


def test_a_local_road_runs_a_command_as_it_is() -> None:
    road = Road.to(Target.parse("local"))
    assert road.line(["ls", "a b"]) == ["ls", "a b"]


def test_an_ssh_road_quotes_one_line_for_the_far_shell() -> None:
    road = Road.to(Target.parse("ssh://me@box:2201?IdentityFile=/k"))
    prefix = list(road.prefix)
    assert prefix[0] == "ssh"
    assert prefix[-3:] == ["-p", "2201", "me@box"]
    # The target's own options come before Humanize's, so that ssh keeps them.
    assert prefix.index("IdentityFile=/k") < prefix.index("-T")
    line = road.line(["ls", "a b", "$HOME"])
    assert line[: len(prefix)] == prefix
    assert shlex.split(line[-1]) == ["exec", "ls", "a b", "$HOME"]


@pytest.fixture
def ssh_dump(monkeypatch: pytest.MonkeyPatch) -> Mock:
    probe = Mock(return_value=b"hostname box\ncontrolmaster false\n")
    monkeypatch.setattr(transport, "check_output", probe)
    return probe


@pytest.mark.parametrize(
    ("master", "path", "configured"),
    [
        ("false", "controlpath /sockets/a b", True),
        ("auto", "controlpath /sockets/master", True),
        ("auto", "", False),
        ("yes", "", False),
        ("ask", "controlpath none", False),
        ("autoask", "", False),
        ("false", "", False),
        ("no", "controlpath NONE", False),
        ("FALSE", "controlpath   ", False),
    ],
)
def test_ssh_config_selects_reuse(
    ssh_dump: Mock, master: str, path: str, configured: bool
) -> None:
    ssh_dump.return_value = f"hostname box\ncontrolmaster {master}\n{path}\n".encode()
    target = Target.parse("ssh://guest@box:2222?F=/config&ControlPersist=7")
    prefix = Road.to(target).prefix
    assert "ControlPersist=7" in prefix
    assert ("ControlMaster=auto" in prefix) is not configured
    assert ("ControlPersist=120" in prefix) is not configured
    assert any(w.startswith("ControlPath=") for w in prefix) is not configured
    assert ssh_dump.call_args.args[0] == [
        "ssh",
        "-G",
        "-F",
        "/config",
        "-o",
        "ControlPersist=7",
        "-T",
        "-o",
        "BatchMode=no",
        "-o",
        "ServerAliveInterval=30",
        "-p",
        "2222",
        "--",
        "guest@box",
    ]


@pytest.mark.parametrize(
    "option",
    [
        "controlPATH=none",
        "CONTROLMASTER=no",
        "ControlMaster=FALSE",
        "ControlPath=/custom",
    ],
)
def test_explicit_path_or_disabled_master_skips_the_probe(
    ssh_dump: Mock, option: str
) -> None:
    target = Target.parse(f"ssh://box?{option}&ControlPersist=7")
    prefix = Road.to(target).prefix
    given = [word for word in prefix if word.lower().startswith("control")]
    assert given == [option, "ControlPersist=7"]
    ssh_dump.assert_not_called()


@pytest.mark.parametrize("option", ["Compression=yes", "ControlPath=/custom"])
def test_disabled_reuse_overrides_the_target_without_a_probe(
    ssh_dump: Mock, option: str
) -> None:
    setting("ssh_reuse", value=False)
    prefix = Road.to(Target.parse(f"ssh://box?{option}")).prefix
    assert prefix[:5] == ("ssh", "-o", "ControlPath=none", "-o", option)
    ssh_dump.assert_not_called()


@pytest.mark.parametrize("master", ["auto", "yes", "ask", "autoask"])
def test_target_master_gets_a_private_socket_without_a_configured_path(
    ssh_dump: Mock, master: str
) -> None:
    option = f"ControlMaster={master}"
    ssh_dump.return_value = f"hostname box\ncontrolmaster {master}\n".encode()
    prefix = Road.to(Target.parse(f"ssh://box?{option}")).prefix
    assert prefix[:3] == ("ssh", "-o", option)
    assert "ControlPersist=120" in prefix
    assert any(f"/hmz-ssh-{os.getuid()}/%C-" in word for word in prefix)
    ssh_dump.assert_called_once()


@pytest.mark.parametrize(
    "first",
    [
        b"",
        b"unexpected output",
        b"controlpath /sock",
        b"controlmaster yes",
        b"hostname box",
        FileNotFoundError(),
        subprocess.CalledProcessError(1, "ssh"),
        subprocess.TimeoutExpired("ssh", 5),
    ],
)
def test_unsuccessful_or_incomplete_ssh_config_is_retried(
    ssh_dump: Mock, first: bytes | Exception
) -> None:
    ssh_dump.side_effect = [
        first,
        b"hostname box\ncontrolmaster ask\ncontrolpath /custom\n",
    ]
    target = Target.parse("ssh://box")
    assert "ControlMaster=auto" in Road.to(target).prefix
    assert "ControlMaster=auto" not in Road.to(target).prefix


def test_ssh_config_cache_tracks_the_invocation_and_expires(
    monkeypatch: pytest.MonkeyPatch,
    ssh_dump: Mock,
) -> None:
    monkeypatch.setattr(transport, "monotonic", lambda: 120)
    target = Target.parse("ssh://box:22?F=/a&Compression=yes")
    for _ in range(2):
        Road.to(target)
    assert ssh_dump.call_count == 1
    for spec in (
        "ssh://guest@box:22?F=/a&Compression=yes",
        "ssh://box:23?F=/a&Compression=yes",
        "ssh://box:22?F=/b&Compression=yes",
        "ssh://box:22?Compression=yes&F=/a",
    ):
        Road.to(Target.parse(spec))
    assert ssh_dump.call_count == 5
    for var in ("PATH", "HOME"):
        monkeypatch.setenv(var, os.environ[var] + "-other")
        Road.to(target)
    assert ssh_dump.call_count == 7
    monkeypatch.setattr(transport, "monotonic", lambda: 181)
    Road.to(target)
    assert ssh_dump.call_count == 8


@pytest.mark.parametrize(
    ("spec", "prefix"),
    [
        ("docker://c", ["docker", "exec", "-i", "c"]),
        (f"{APPLE}://c", ["container", "exec", "-i", "c"]),
    ],
)
def test_a_container_road_carries_argv_straight_through(
    spec: str, prefix: list[str]
) -> None:
    road = Road.to(Target.parse(spec))
    assert road.line(["ls", "a b"]) == [*prefix, "ls", "a b"]


def test_a_container_road_runs_as_its_user_with_its_variables_under_its_wrapper() -> (
    None
):
    road = Road.to(
        Target.parse("docker://c?user=1000:100&env=A=b%20c&exec=/w&exec=64@context:far")
    )
    assert road.line(["ls", "a b"])[-14:] == [
        "docker",
        "--context",
        "far",
        "exec",
        "-i",
        "-u",
        "1000:100",
        "-e",
        "A=b c",
        "c",
        "/w",
        "64",
        "ls",
        "a b",
    ]


def test_a_container_road_naming_no_user_runs_as_the_containers_own() -> None:
    road = Road.to(Target.parse("docker://c?env=A=1&exec=/w"))
    assert road.line(["ls"]) == ["docker", "exec", "-i", "-e", "A=1", "c", "/w", "ls"]


def test_a_slurm_road_is_a_step_of_the_job_carrying_argv_straight_through() -> None:
    road = Road.to(Target.parse(f"{SLURM}://42?python=/opt/py"))
    line = road.line(["ls", "a b"])
    assert line[:3] == ["srun", "--jobid=42", "--overlap"]
    assert "--export=HOME,USER" in line
    assert "--chdir=/" in line
    assert line[-2:] == ["ls", "a b"]
    assert "/opt/py" not in line


def test_an_exec_target_reads_as_its_name_and_its_options() -> None:
    target = Target.parse(f"{EXEC}://t?argv=/bin/run&argv=a+b&cache=/c")
    assert target == Target(
        EXEC, host="t", options=(("argv", "/bin/run"), ("argv", "a b"), ("cache", "/c"))
    )


def test_an_exec_road_puts_its_argv_in_front_carrying_argv_straight_through() -> None:
    road = Road.to(Target.parse(f"{EXEC}://t?argv=/bin/run&argv=--in&cache=/c"))
    assert road.prefix == ("/bin/run", "--in")
    assert not road.quotes
    assert road.line(["ls", "a b"]) == ["/bin/run", "--in", "ls", "a b"]


def test_an_exec_road_saying_quote_hands_one_quoted_line_on() -> None:
    road = Road.to(Target.parse(f"{EXEC}://t?argv=/bin/run&quote=1"))
    assert road.quotes
    line = road.line(["ls", "it's"])
    assert line[0] == "/bin/run"
    assert shlex.split(line[1]) == ["exec", "ls", "it's"]


def test_an_exec_target_with_no_argv_is_this_machine() -> None:
    road = Road.to(Target.parse(f"{EXEC}://t"))
    assert road.prefix == ()
    assert road.line(["ls"]) == ["ls"]


def test_a_container_on_another_daemon_is_reached_through_it() -> None:
    road = Road.to(Target.parse("docker://c@context:far"))
    assert road.line(["ls"])[-6:] == ["--context", "far", "exec", "-i", "c", "ls"]


def test_nothing_is_started_on_the_far_side_of_a_listener() -> None:
    with pytest.raises(ValueError, match="nothing is started"):
        Road.to(Target.parse("tcp://h:1"))


class Ran:
    """What `subprocess.run` was asked, answering with a status of its own."""

    def __init__(self, code: int = 0, err: bytes = b"") -> None:
        self.code, self.err = code, err
        self.asked: list[tuple[list[str], bytes]] = []

    def __call__(
        self, argv: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[bytes]:
        self.asked.append((argv, kwargs.get("input") or b""))
        return subprocess.CompletedProcess(argv, self.code, b"", self.err)


def test_a_road_runs_a_short_command_with_its_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran = Ran(3)
    monkeypatch.setattr(subprocess, "run", ran)
    done = Road.to(Target.parse("docker://c")).run(["cat"], b"in")
    assert done.returncode == 3
    assert ran.asked == [(["docker", "exec", "-i", "c", "cat"], b"in")]


def test_a_container_idles_without_python() -> None:
    assert idling() == ["/bin/sh", "-c", "exec sleep 2147483647"]
