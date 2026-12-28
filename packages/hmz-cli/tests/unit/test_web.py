"""CLI parsing and forwarding for `hmz web`."""

from __future__ import annotations

import errno
import sys
import types
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli.web import web

if TYPE_CHECKING:
    from collections.abc import Callable


class _FakePage(types.ModuleType):
    is_host: Callable[[str], bool]
    is_origin: Callable[[str], bool]
    is_allowed_host: Callable[[str], bool]
    serve: Callable[..., None]


def _fake_page(
    *,
    is_host: Callable[[str], bool] = lambda s: (
        s in ("127.0.0.1", "0.0.0.0", "::1", "localhost")  # noqa: S104
    ),
    is_origin: Callable[[str], bool] = lambda s: s.startswith(("http://", "https://")),
    is_allowed_host: Callable[[str], bool] = lambda s: "://" not in s and bool(s),
) -> tuple[_FakePage, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []
    module = _FakePage("hmz.web")
    module.is_host = is_host
    module.is_origin = is_origin
    module.is_allowed_host = is_allowed_host

    def serve(**kwargs: Any) -> None:
        calls.append(kwargs)

    module.serve = serve
    return module, calls


def test_web_forwards_host_and_repeatable_allow_host_to_serve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake, calls = _fake_page()
    monkeypatch.setitem(sys.modules, "hmz.web", fake)

    code = web(
        [
            "--host",
            "0.0.0.0",  # noqa: S104
            "--port",
            "8080",
            "--allow-host",
            "hmz.example.com",
            "--allow-host",
            "hmz.example.com:8443",
            "--origin",
            "https://hmz.example.com",
            "--no-open",
        ]
    )

    assert code == 0
    assert len(calls) == 1
    assert calls[0]["host"] == "0.0.0.0"  # noqa: S104
    assert calls[0]["port"] == 8080
    assert calls[0]["allow_hosts"] == ("hmz.example.com", "hmz.example.com:8443")
    assert calls[0]["origin"] == "https://hmz.example.com"


@pytest.mark.parametrize("bad_host", ["", "not-an-ip", "http://127.0.0.1"])
def test_web_rejects_invalid_host_as_usage_error(
    bad_host: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake, calls = _fake_page()
    monkeypatch.setitem(sys.modules, "hmz.web", fake)

    with pytest.raises(SystemExit) as exited:
        web(["--host", bad_host])

    assert exited.value.code == 2
    assert "argument --host" in capsys.readouterr().err
    assert not calls


@pytest.mark.parametrize(
    "argv",
    [
        ["--allow-host", "https://hmz.example.com"],
        ["--allow-host", "hmz.example.com", "--allow-host", "https://bad.example"],
    ],
)
def test_web_rejects_invalid_allow_host_as_usage_error(
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake, calls = _fake_page()
    monkeypatch.setitem(sys.modules, "hmz.web", fake)

    with pytest.raises(SystemExit) as exited:
        web(argv)

    assert exited.value.code == 2
    assert "argument --allow-host" in capsys.readouterr().err
    assert not calls


_OLDER = ConnectionError("held by an older Humanize")
_OLDER.errno = errno.EADDRINUSE


@pytest.mark.parametrize(
    ("why", "status", "said"),
    [
        (
            ConnectionError("no socket"),
            3,
            "the controller cannot be reached: no socket",
        ),
        (_OLDER, 1, "held by an older Humanize"),
        (OSError("in use"), 1, "the web interface cannot be served: in use"),
    ],
)
def test_web_tells_a_controller_not_reached_from_a_page_not_served(
    why: Exception,
    status: int,
    said: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake, _ = _fake_page()

    def serve(**_: Any) -> None:
        raise why

    fake.serve = serve
    monkeypatch.setitem(sys.modules, "hmz.web", fake)

    assert web(["--no-open"]) == status
    assert capsys.readouterr().err == f"hmz web: {said}\n"
