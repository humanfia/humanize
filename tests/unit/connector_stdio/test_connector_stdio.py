"""`hmz.connector_stdio`: standalone stdio connector CLI and splicing."""

from __future__ import annotations

import errno
from unittest import mock

import pytest

import hmz.reach
import hmz.reach.daemons
import hmz.reach.local
from hmz.connector_stdio import main


@pytest.fixture(autouse=True)
def signals(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    held = mock.Mock()
    monkeypatch.setattr("signal.signal", held)
    return held


def test_help_exits_0(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    assert "hmz connector stdio" in capsys.readouterr().out


def test_invalid_route_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--route", "not-a-route"]) == 2
    assert "is not a route" in capsys.readouterr().err


def test_default_route_dials_local_daemon_sends_sync_and_splices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipe = mock.Mock()
    here = mock.Mock()
    dial = mock.Mock(return_value=pipe)
    splice = mock.Mock()
    monkeypatch.setattr(hmz.reach, "dial", dial)
    monkeypatch.setattr(hmz.reach, "stdio", mock.Mock(return_value=here))
    monkeypatch.setattr(hmz.reach, "splice", splice)

    assert main([]) == 0
    dial.assert_called_once_with(hmz.reach.Route("unix"), start=hmz.reach.local.start)
    here.sendall.assert_called_once_with(hmz.reach.SYNC)
    splice.assert_called_once_with(here, pipe)


def test_trusted_route_uses_secured_without_reading_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipe = mock.Mock()
    here = mock.Mock()
    secured = mock.Mock(return_value=pipe)
    splice = mock.Mock()
    monkeypatch.setattr(hmz.reach.daemons, "secured", secured)
    monkeypatch.setattr(hmz.reach, "stdio", mock.Mock(return_value=here))
    monkeypatch.setattr(hmz.reach, "splice", splice)

    assert main(["--route", "unix:/tmp/other.sock"]) == 0
    secured.assert_called_once_with(hmz.reach.Route("unix", path="/tmp/other.sock"), "")
    here.sendall.assert_called_once_with(hmz.reach.SYNC)
    splice.assert_called_once_with(here, pipe)


def test_untrusted_route_reads_secret_from_stdin_and_dials_tls_psk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = iter([bytes([b]) for b in b'{"secret":"abcd-efgh"}\n'])

    def _read(_fd: int, _n: int) -> bytes:
        return next(raw, b"")

    monkeypatch.setattr("os.read", _read)
    pipe = mock.Mock()
    here = mock.Mock()
    secured = mock.Mock(return_value=pipe)
    splice = mock.Mock()
    monkeypatch.setattr(hmz.reach.daemons, "secured", secured)
    monkeypatch.setattr(hmz.reach, "stdio", mock.Mock(return_value=here))
    monkeypatch.setattr(hmz.reach, "splice", splice)

    assert main(["--route", "tcp://box:7443"]) == 0
    secured.assert_called_once_with(
        hmz.reach.Route("tcp", host="box", port=7443), "abcd-efgh"
    )
    here.sendall.assert_called_once_with(hmz.reach.SYNC)
    splice.assert_called_once_with(here, pipe)


def test_untrusted_route_rejects_malformed_secret_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = iter([bytes([b]) for b in b"not-json\n"])

    def _read(_fd: int, _n: int) -> bytes:
        return next(raw, b"")

    monkeypatch.setattr("os.read", _read)

    assert main(["--route", "tcp://box:7443"]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "hmz: the daemon cannot be reached:" in out.err


def test_eaddrinuse_reports_protocol_mismatch_directly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        hmz.reach,
        "dial",
        mock.Mock(side_effect=OSError(errno.EADDRINUSE, "held by an older Humanize")),
    )

    assert main([]) == 1
    assert capsys.readouterr().err == "hmz: held by an older Humanize\n"
