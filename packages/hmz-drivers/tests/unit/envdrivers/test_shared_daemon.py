"""Where the docker drivers find a daemon, and what they run `docker` with to reach it."""

from __future__ import annotations

import os
import shlex
from pathlib import Path
from typing import Any

import pytest

from hmz.envdrivers._shared.daemon import Endpoint, daemon_of, node_of
from tests.support.homes import setting


def _saved(**hosts: dict[str, Any]) -> None:
    """Saves ssh machines, by name, as the ssh driver keeps them."""
    setting("machines", "ssh", value=hosts)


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
        "ssh://-oProxyCommand=id",
        "ssh://me@-oProxyCommand=id",
        "ssh://h -v",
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


def _shim(line: list[str]) -> Path:
    """The `ssh` that a line has `docker` find first."""
    (path,) = (word for word in line if word.startswith("PATH="))
    return Path(path.removeprefix("PATH=").split(os.pathsep)[0]) / "ssh"


def test_an_ssh_daemon_with_options_is_dialled_through_an_ssh_told_them() -> None:
    spec = "ssh://me@h:2222?F=/etc/a%20b&IdentityFile=/k&ProxyJump=j"
    line = Endpoint.parse(spec).docker("ps")

    shim = _shim(line)
    script = shim.read_text()
    assert script.startswith("#!/bin/sh\n")
    # Off its own PATH before it looks for the real one, which it would find itself for.
    own = shlex.quote(f"{shim.parent}{os.pathsep}")
    assert f"\nPATH=${{PATH#{own}}}\n" in script
    told = "-F '/etc/a b' -o IdentityFile=/k -o ProxyJump=j"
    assert script.endswith(f'\nexec ssh {told} "$@"\n')
    assert shim.stat().st_mode & 0o777 == 0o700
    assert shim.parent.stat().st_mode & 0o777 == 0o700
    assert line[line.index("docker") :] == [
        "docker",
        "--host",
        "ssh://me@h:2222",
        "ps",
    ]
    assert Endpoint.parse(spec).docker("ps") == line
    # Each set of options has one of its own, and one that is gone is written again.
    other = _shim(Endpoint.parse("ssh://me@h:2222?IdentityFile=/k").docker("ps"))
    assert other != shim
    shim.unlink()
    assert Endpoint.parse(spec).docker("ps") == line
    assert shim.read_text() == script


def test_an_ssh_daemon_told_nothing_more_is_dialled_by_the_ssh_there_is() -> None:
    line = Endpoint.parse("ssh://me@h").docker("ps")
    assert not [word for word in line if word.startswith("PATH=")]


# ----------------------------------------------------------------- daemon_of / node_of


@pytest.mark.parametrize(
    ("endpoint", "said"),
    [
        ("local", Endpoint()),
        ("context:prod", Endpoint(context="prod")),
        ("ssh://me@h", Endpoint(host="ssh://me@h")),
        (
            "unix:///var/run/docker.sock",
            Endpoint(host="unix:///var/run/docker.sock"),
        ),
    ],
)
def test_a_daemon_is_the_endpoint_it_spells(endpoint: str, said: Endpoint) -> None:
    assert daemon_of(endpoint) == said


def test_a_daemons_certificates_are_said_beside_it(tmp_path: Path) -> None:
    said = daemon_of("tcp://h:2376", str(tmp_path))

    assert said == Endpoint(host="tcp://h:2376", certs=str(tmp_path))


def test_a_daemon_on_a_saved_ssh_host_is_dialled_as_that_host_is() -> None:
    _saved(gpu={"host": "10.0.0.1", "user": "me", "port": 2222, "proxy_jump": "j"})

    assert daemon_of("ssh:gpu") == Endpoint(
        host="ssh://me@10.0.0.1:2222", options=(("ProxyJump", "j"),)
    )


def test_a_daemon_on_an_imported_ssh_host_is_dialled_through_its_config() -> None:
    _saved(
        lab={
            "alias": "lab",
            "host": "10.0.0.2",
            "config": "/etc/cfg",
            "identity_file": "/k",
            "options": {"Compression": "yes"},
            "made": "imported",
        }
    )

    assert daemon_of("ssh:lab") == Endpoint(
        host="ssh://lab",
        options=(
            ("F", "/etc/cfg"),
            ("HostName", "10.0.0.2"),
            ("IdentityFile", "/k"),
            ("Compression", "yes"),
        ),
    )


def test_a_daemon_on_an_ssh_host_that_is_not_saved_is_refused() -> None:
    with pytest.raises(ValueError, match="not found"):
        daemon_of("ssh:gpu")


@pytest.mark.parametrize(
    "endpoint", ["nowhere", "tcp://h:0", "tcp://h", "tcp://h:1?x=y"]
)
def test_a_daemon_that_does_not_read_is_refused(endpoint: str) -> None:
    with pytest.raises(ValueError, match="is not a docker endpoint"):
        daemon_of(endpoint)


def test_a_node_is_reached_as_the_ssh_host_saved_under_its_name() -> None:
    _saved(gpu={"host": "h"})

    assert node_of("gpu") == "ssh:gpu"
    assert node_of("me@other:22") == "ssh://me@other:22"
    assert node_of("unsaved") == "ssh://unsaved"


def test_a_node_that_is_neither_is_refused() -> None:
    with pytest.raises(ValueError, match="neither a saved ssh host"):
        node_of("a b")


@pytest.mark.parametrize(
    "said",
    [
        {"host": "-oProxyCommand=x"},
        {"alias": "-oProxyCommand=x", "host": "h"},
        {"host": "h", "user": "-oProxyCommand=x"},
        {"host": "h x"},
        {"host": ""},
        {},
    ],
)
def test_a_saved_ssh_host_that_ssh_would_read_as_another_word_is_refused(
    said: dict[str, Any],
) -> None:
    _saved(bad=said)
    with pytest.raises(ValueError, match="is not a docker endpoint"):
        daemon_of("ssh:bad")


@pytest.mark.parametrize(
    "options", [{"-o": "x"}, {"": "x"}, {"Port": "1\nProxyCommand x"}, {"A": "a\0"}]
)
def test_a_saved_ssh_host_with_an_option_that_is_none_is_refused(
    options: dict[str, str],
) -> None:
    _saved(opt={"host": "h", "options": options})
    with pytest.raises(ValueError, match="invalid option"):
        daemon_of("ssh:opt")


def test_a_daemon_on_a_saved_ssh_host_has_docker_dial_it_with_all_it_says() -> None:
    _saved(gpu={"host": "h", "identity_file": "/k", "proxy_jump": "me@j:22"})

    script = _shim(daemon_of("ssh:gpu").docker("ps")).read_text()

    assert "exec ssh -o IdentityFile=/k -o ProxyJump=me@j:22 " in script
