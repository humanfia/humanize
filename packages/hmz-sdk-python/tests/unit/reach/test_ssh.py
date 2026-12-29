"""The ssh line a host is reached by: no process is started and no socket opened."""

from __future__ import annotations

import os
import shlex
import subprocess
from unittest.mock import Mock

import pytest

from hmz.sdk._internal.reach import ssh
from tests.support.homes import setting

# ------------------------------------------------------------------------- ssh flags


@pytest.mark.parametrize(
    ("options", "flags"),
    [
        ((), ()),
        ((("F", "/cfg"),), ("-F", "/cfg")),
        ((("Port", "2"), ("User", "me")), ("-o", "Port=2", "-o", "User=me")),
        (
            (("ProxyCommand", "nc %h %p"), ("IdentityFile", "/a/id two")),
            ("-o", "ProxyCommand=nc %h %p", "-o", 'IdentityFile="/a/id two"'),
        ),
        ((("identityfile", "/a/id two"),), ("-o", 'identityfile="/a/id two"')),
    ],
)
def test_ssh_options_become_flags_in_order(
    options: tuple[tuple[str, str], ...], flags: tuple[str, ...]
) -> None:
    assert ssh.flags(options) == flags


def test_the_hosts_own_options_come_first_and_the_host_last() -> None:
    prefix = ssh.prefix("me@box", 2201, (("IdentityFile", "/k"),))
    assert prefix[0] == "ssh"
    assert prefix[-3:] == ("-p", "2201", "me@box")
    # The host's own options come before Humanize's, so that ssh keeps them.
    assert prefix.index("IdentityFile=/k") < prefix.index("-T")


def test_a_command_is_one_quoted_line_for_the_far_shell() -> None:
    assert shlex.split(ssh.remote(["ls", "a b", "$HOME"])) == [
        "exec",
        "ls",
        "a b",
        "$HOME",
    ]


# ---------------------------------------------------------------------- shared sockets


def _option(said: str) -> tuple[str, str]:
    """One `KEYWORD=VALUE`, as a pair."""
    key, _, value = said.partition("=")
    return key, value


@pytest.fixture
def ssh_dump(monkeypatch: pytest.MonkeyPatch) -> Mock:
    probe = Mock(return_value=b"hostname box\ncontrolmaster false\n")
    monkeypatch.setattr(ssh, "check_output", probe)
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
    prefix = ssh.prefix("guest@box", 2222, (("F", "/config"), ("ControlPersist", "7")))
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
    prefix = ssh.prefix("box", 0, (_option(option), ("ControlPersist", "7")))
    given = [word for word in prefix if word.lower().startswith("control")]
    assert given == [option, "ControlPersist=7"]
    ssh_dump.assert_not_called()


@pytest.mark.parametrize("option", ["Compression=yes", "ControlPath=/custom"])
def test_disabled_reuse_overrides_the_host_without_a_probe(
    ssh_dump: Mock, option: str
) -> None:
    setting("ssh_reuse", value=False)
    prefix = ssh.prefix("box", 0, (_option(option),))
    assert prefix[:5] == ("ssh", "-o", "ControlPath=none", "-o", option)
    ssh_dump.assert_not_called()


@pytest.mark.parametrize("master", ["auto", "yes", "ask", "autoask"])
def test_a_master_gets_a_private_socket_without_a_configured_path(
    ssh_dump: Mock, master: str
) -> None:
    option = f"ControlMaster={master}"
    ssh_dump.return_value = f"hostname box\ncontrolmaster {master}\n".encode()
    prefix = ssh.prefix("box", 0, (_option(option),))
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
    assert "ControlMaster=auto" in ssh.prefix("box")
    assert "ControlMaster=auto" not in ssh.prefix("box")


def test_ssh_config_cache_tracks_the_invocation_and_expires(
    monkeypatch: pytest.MonkeyPatch,
    ssh_dump: Mock,
) -> None:
    monkeypatch.setattr(ssh, "monotonic", lambda: 120)
    told = (("F", "/a"), ("Compression", "yes"))
    for _ in range(2):
        ssh.prefix("box", 22, told)
    assert ssh_dump.call_count == 1
    for host, port, options in (
        ("guest@box", 22, told),
        ("box", 23, told),
        ("box", 22, (("F", "/b"), ("Compression", "yes"))),
        ("box", 22, (("Compression", "yes"), ("F", "/a"))),
    ):
        ssh.prefix(host, port, options)
    assert ssh_dump.call_count == 5
    for var in ("PATH", "HOME"):
        monkeypatch.setenv(var, os.environ[var] + "-other")
        ssh.prefix("box", 22, told)
    assert ssh_dump.call_count == 7
    monkeypatch.setattr(ssh, "monotonic", lambda: 181)
    ssh.prefix("box", 22, told)
    assert ssh_dump.call_count == 8
