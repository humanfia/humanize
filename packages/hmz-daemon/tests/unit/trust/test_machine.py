"""`hmz.trust.machine`: which machine this is."""

from __future__ import annotations

import socket
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from hmz.daemon._internal.trust import machine

if TYPE_CHECKING:
    import pytest


def test_the_host_is_its_name_up_to_the_first_dot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "box.example.org")
    assert machine.host() == "box"


def test_a_mac_is_known_by_its_platform_uuid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    said = '  "IOPlatformUUID" = "0A1B2C3D-0000-1111-2222-333344445555"\n'

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        assert argv[0].endswith("ioreg")
        return subprocess.CompletedProcess(argv, 0, said, "")

    monkeypatch.setattr(subprocess, "run", run)
    assert machine.machine_id() == "0A1B2C3D-0000-1111-2222-333344445555"


def test_a_mac_that_cannot_say_is_known_by_its_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(socket, "gethostname", lambda: "box.example.org")

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(subprocess, "run", run)
    assert machine.machine_id() == "box"


def test_elsewhere_a_machine_is_known_by_its_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "freebsd14")
    monkeypatch.setattr(socket, "gethostname", lambda: "box.example.org")
    assert machine.machine_id() == "box"
