"""Authenticated artifact download and preview endpoint on `hmz web`."""

from __future__ import annotations

import hashlib
import http.client
import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz import reach
from hmz.runtime import artifacts
from hmz.runtime.epic import Epic
from tests.support.doubles_web import Browser, served

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.rpc import Pipe

pytestmark = pytest.mark.usefixtures("daemon")

_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake-png"
_TXT = b"line one\nline two\n"
_HTML = b"<script>alert(1)</script>"


def _epic_with_artifacts(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    ws = tmp_path / "ws"
    ws.mkdir()
    epic = Epic("focus", "web artifact test", ws)
    digests: dict[str, str] = {}
    for name, data in (
        ("plots/chart.png", _PNG),
        ("notes/summary.txt", _TXT),
        ("unsafe/page.html", _HTML),
    ):
        kept = artifacts.stored(epic.path, name, data)
        epic.write("artifact", name=kept.name, size=kept.size, digest=kept.digest)
        digests[name] = kept.digest
    epic.write("ended", how="done")
    return epic.path, digests


def test_web_artifact_endpoint_enforces_admission_origin_and_method(
    tmp_path: Path,
) -> None:
    epic, digests = _epic_with_artifacts(tmp_path)
    url = f"/artifacts/{epic.name}/{digests['plots/chart.png']}"

    with served() as site:
        stranger = Browser(site)
        assert stranger.get(url).status == 401

        browser = Browser(site)
        browser.signs_in()
        # Cross-origin / cross-site requests refused with 403
        assert browser.get(url, Origin="https://evil.example").status == 403
        assert browser.get(url, **{"Sec-Fetch-Site": "cross-site"}).status == 403
        # Non-GET refused with 405
        assert browser.asks("POST", url).status == 405


def test_web_artifact_endpoint_streams_inline_safe_and_forces_attachment_for_unsafe(
    tmp_path: Path,
) -> None:
    epic, digests = _epic_with_artifacts(tmp_path)

    with served() as site:
        browser = Browser(site)
        browser.signs_in()

        # Safe PNG inline preview
        png = browser.get(f"/artifacts/{epic.name}/{digests['plots/chart.png']}")
        assert png.status == 200
        assert png.body == _PNG
        assert png.headers["content-type"] == "image/png"
        assert png.headers["x-content-type-options"] == "nosniff"
        assert png.headers["cache-control"] == "no-store"
        assert png.headers["content-security-policy"] == "default-src 'none'; sandbox"
        assert png.headers["content-disposition"].startswith(
            'inline; filename="chart.png"'
        )

        # download=1 forces attachment
        dl = browser.get(
            f"/artifacts/{epic.name}/{digests['plots/chart.png']}?download=1"
        )
        assert dl.status == 200
        assert dl.headers["content-disposition"].startswith(
            'attachment; filename="chart.png"'
        )

        # Safe text inline preview
        txt = browser.get(f"/artifacts/{epic.name}/{digests['notes/summary.txt']}")
        assert txt.status == 200
        assert txt.body == _TXT
        assert txt.headers["content-type"] == "text/plain; charset=utf-8"
        assert txt.headers["content-disposition"].startswith(
            'inline; filename="summary.txt"'
        )

        # Unsafe active HTML forced to application/octet-stream + attachment
        html = browser.get(f"/artifacts/{epic.name}/{digests['unsafe/page.html']}")
        assert html.status == 200
        assert html.body == _HTML
        assert html.headers["content-type"] == "application/octet-stream"
        assert html.headers["content-disposition"].startswith(
            'attachment; filename="page.html"'
        )
        assert html.headers["x-content-type-options"] == "nosniff"


def test_web_artifact_endpoint_handles_bad_digest_missing_and_damaged(
    tmp_path: Path,
) -> None:
    epic, digests = _epic_with_artifacts(tmp_path)
    png_digest = digests["plots/chart.png"]

    with served() as site:
        browser = Browser(site)
        browser.signs_in()

        assert browser.get(f"/artifacts/{epic.name}/bad-digest").status == 400
        assert browser.get(f"/artifacts/{epic.name}/{'0' * 64}").status == 404

        # Tampered blob -> 409
        (epic / "artifacts" / png_digest).write_bytes(b"tampered")
        assert browser.get(f"/artifacts/{epic.name}/{png_digest}").status == 409

        # Omitted blob -> 404
        (epic / "artifacts" / png_digest).unlink()
        (epic / "manifest.json").write_text(
            json.dumps(
                {
                    "artifacts": {
                        "records": [
                            {
                                "name": "plots/chart.png",
                                "size": len(_PNG),
                                "digest": hashlib.sha256(_PNG).hexdigest(),
                            }
                        ],
                        "carried": [],
                        "omitted": [],
                    }
                }
            )
        )
        assert browser.get(f"/artifacts/{epic.name}/{png_digest}").status == 404


class _Cut:
    """A way to the daemon that is cut as the bytes of a file are asked for."""

    def __init__(self, pipe: Pipe) -> None:
        self._pipe = pipe

    def __getattr__(self, name: str) -> Any:
        return getattr(self._pipe, name)

    def sendall(self, data: bytes, /) -> None:
        if b'"files.read"' in data:
            self._pipe.close()
        else:
            self._pipe.sendall(data)


@pytest.mark.parametrize("size", [40, 300_000])
def test_a_download_cut_as_it_streams_ends_short_and_never_whole(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    size: int,
) -> None:
    """What went wrong is not what the artifact holds, however few bytes are still owed."""
    epic = Epic("focus", "cut", tmp_path)
    kept = artifacts.stored(epic.path, "notes.txt", b"x" * size)
    epic.write("artifact", name=kept.name, size=kept.size, digest=kept.digest)
    epic.write("ended", how="done")
    dial = reach.dial

    def cuts(route: str, *, start: Callable[[], object]) -> _Cut:
        return _Cut(dial(route, start=start))

    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        monkeypatch.setattr(reach, "dial", cuts)
        with pytest.raises(http.client.IncompleteRead) as cut:
            browser.get(f"/artifacts/{epic.path.name}/{kept.digest}")
        assert cut.value.partial == b""
        monkeypatch.setattr(reach, "dial", dial)
        assert (
            browser.get(f"/artifacts/{epic.path.name}/{kept.digest}").body
            == b"x" * size
        )
    assert "Traceback" in capfd.readouterr().err
