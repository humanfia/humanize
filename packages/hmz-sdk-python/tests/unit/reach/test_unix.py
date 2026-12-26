from __future__ import annotations

import os
import socket
import tempfile
from pathlib import Path

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.reach.unix import (
    LINK,
    LONGEST,
    admits,
    linked,
    reached,
    sockets,
)


def test_a_socket_that_fits_goes_under_the_temporary_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", "/t")
    assert sockets(LONGEST - 2) == Path("/t")


def test_a_socket_that_does_not_fit_goes_under_tmp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A Mac's: 49 bytes, which leaves no room for ssh's 40-digit `%C` and what follows it.
    mac = "/var/folders/02/x1xchdkn75v3kwjq981zdghc0000gn/T/"
    monkeypatch.setattr(tempfile, "tempdir", mac)
    assert sockets(len("/hmz-ssh-501/") + 66) == Path("/tmp")


def test_a_directory_preferred_is_kept_where_it_fits() -> None:
    assert sockets(20, "/run/user/1000") == Path("/run/user/1000")
    assert sockets(LONGEST, "/run/user/1000") == Path("/tmp")


def test_a_socket_whose_path_fits_is_reached_by_it() -> None:
    with reached("/run/user/1000/ai-1.sock") as reaching:
        assert reaching == "/run/user/1000/ai-1.sock"


def test_a_socket_whose_path_does_not_fit_is_reached_by_a_shorter_way(
    tmp_path: Path,
) -> None:
    deep = tmp_path / ("x" * LONGEST)
    deep.mkdir()
    (deep / "ai-1.sock").write_text("here")

    with reached(deep / "ai-1.sock") as reaching:
        assert len(reaching.encode()) <= LONGEST
        assert Path(reaching).read_text() == "here"
        made = Path(reaching).parent.parent

    assert not made.exists()
    assert (deep / "ai-1.sock").exists()


def test_with_no_link_named_no_daemon_is_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(LINK, raising=False)
    with pytest.raises(OSError, match="HUMANIZE_AICHAN_LINK is unset"):
        linked()


@pytest.mark.parametrize("who", [None, os.getuid() + 1], ids=["nobody", "another"])
def test_a_socket_of_another_user_or_of_none_known_is_closed_and_refused(
    monkeypatch: pytest.MonkeyPatch, who: int | None
) -> None:
    def peer(_: object) -> int | None:
        return who

    monkeypatch.setattr(where, "peer", peer)
    ours, theirs = socket.socketpair()
    with theirs:
        with pytest.raises(where.NotOurs, match="is another user's"):
            where.mine(ours, "/run/hmz/daemon.sock")
        assert ours.fileno() == -1
        # Closed with nothing written to it.
        assert theirs.recv(1) == b""
    ours, theirs = socket.socketpair()
    with theirs:
        assert not admits(ours)
        assert ours.fileno() == -1
        assert theirs.recv(1) == b""


def test_a_socket_of_this_user_is_taken() -> None:
    ours, theirs = socket.socketpair()
    with ours, theirs:
        assert where.mine(ours, "it") is ours
        assert admits(ours)
        assert ours.fileno() != -1
