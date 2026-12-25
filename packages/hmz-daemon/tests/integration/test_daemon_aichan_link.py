"""The scoped link of an Ai-chan conversation under a machine directory too long for an address.

The daemon listens on `<mdir>/ai-<hex>.sock` and her host connects
to the path `HUMANIZE_AICHAN_LINK` names, wherever the temporary directory is: one nested deep
enough that the socket's whole path is longer than a Unix socket address holds is still one the
link is made and reached under. A connection from another user is closed unanswered.
"""

from __future__ import annotations

import os
import socket
import tempfile
import threading
from typing import TYPE_CHECKING
from unittest import mock

import pytest

from hmz.daemon._internal import where
from hmz.daemon._internal.reach import unix
from hmz.daemon.reach import Links
from tests.support.homes import rehome

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [
    pytest.mark.timeout(60),
]


def test_a_scoped_link_is_made_and_reached_under_a_long_machine_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rehome(monkeypatch, tmp_path / "home")
    deep = tmp_path / ("x" * 60) / ("y" * 60)
    deep.mkdir(parents=True)
    monkeypatch.setenv("TMPDIR", str(deep))
    # The machine directory in it, there being no runtime directory.
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(deep))
    admitted = threading.Event()

    def admit(*_: object) -> None:
        admitted.set()

    links = Links(admit, mock.Mock())
    links.kept.made(
        {
            "slot": "ai:0ba5471f4630",
            "title": "hi",
            "scope": "daemon",
            "workspace": "/w",
            "epic": "",
            "nous": "claude/opus",
            "preset": "read-only",
        }
    )
    try:
        told = links.before("/w", "ai:0ba5471f4630")

        # The variable names the socket where the protocol puts it, whole.
        path = Links.path("ai:0ba5471f4630")
        assert told == {unix.LINK: str(path)}
        assert len(str(path).encode()) > 108
        assert path.is_socket()
        assert path.stat().st_mode & 0o777 == 0o600

        monkeypatch.setenv(unix.LINK, told[unix.LINK])
        unix.linked().close()
        assert admitted.wait(10)
    finally:
        links.close()


def test_neither_end_of_a_scoped_link_takes_another_user_for_this_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rehome(monkeypatch, tmp_path / "home")
    admitted = threading.Event()

    def admit(*_: object) -> None:
        admitted.set()

    links = Links(admit, mock.Mock())
    links.kept.made(
        {
            "slot": "ai:0ba5471f4630",
            "title": "hi",
            "scope": "daemon",
            "workspace": "/w",
            "epic": "",
            "nous": "claude/opus",
            "preset": "read-only",
        }
    )

    def another(_: socket.socket) -> int:
        return os.getuid() + 1

    # Whoever is at the other end is told to be another user, as the system would say of
    # one: the link closes the connection unanswered, and her end refuses the listener.
    monkeypatch.setattr(where, "peer", another)
    try:
        told = links.before("/w", "ai:0ba5471f4630")
        with (
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as one,
            unix.reached(told[unix.LINK]) as reaching,
        ):
            one.settimeout(10)
            one.connect(reaching)
            assert one.recv(1) == b""
        monkeypatch.setenv(unix.LINK, told[unix.LINK])
        with pytest.raises(where.NotOurs, match="is another user's"):
            unix.linked()
        assert not admitted.is_set()
    finally:
        links.close()
