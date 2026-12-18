"""What a flow reports of its progress, as a browser reads it off the calls rows over `/rpc`."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.integration.doubles_daemon import PROGRESS, WAITS, written
from tests.integration.doubles_web import Browser, served

if TYPE_CHECKING:
    from pathlib import Path

#: Every epic here is held by a daemon of the test's own, in this process.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project `hmz web` is started in: one flow reporting its progress, one saying nothing."""
    at = tmp_path / "project"
    at.mkdir()
    written(at, "measures", PROGRESS)
    written(at, "waits", WAITS)
    monkeypatch.chdir(at)
    return at


def test_the_progress_a_flow_says_is_on_the_calls_rows_a_browser_is_sent(
    project: Path,
) -> None:
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as page:
            sub = page.call("epic.attach", workspace=str(project))["sub"]
            page.until(
                lambda method, said: (
                    method == "epic.event"
                    and said["sub"] == sub
                    and said["message"]["type"] == "live"
                ),
                "live",
            )
            started = page.call(
                "epic.start",
                sub=sub,
                flow="./measures",
                task="measuring",
                budget={"cost": 1},
                idem="a",
            )
            assert started["run"] == 1

            said = page.until(
                lambda method, said: (
                    method == "epic.event"
                    and said["sub"] == sub
                    and said["message"]["type"] == "calls"
                    and any(
                        one.get("done") is not None for one in said["message"]["calls"]
                    )
                ),
                "the calls to carry how far along it is",
            )

            rows = [
                one for one in said["message"]["calls"] if one["name"] == "measures"
            ]
            assert [(one["done"], one["total"]) for one in rows] == [(7, 10)]

            page.call("epic.stop", sub=sub, idem="b")
            page.until(
                lambda method, said: (
                    method == "epic.event" and said["message"]["type"] == "ended"
                ),
                "the epic ended",
            )
            page.call("hosts.stop", workspace=str(project))


def test_a_call_that_says_nothing_of_its_progress_has_none_on_its_row(
    project: Path,
) -> None:
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as page:
            sub = page.call("epic.attach", workspace=str(project))["sub"]
            page.until(
                lambda method, said: (
                    method == "epic.event"
                    and said["sub"] == sub
                    and said["message"]["type"] == "live"
                ),
                "live",
            )
            started = page.call(
                "epic.start",
                sub=sub,
                flow="./waits",
                task="forever",
                budget={"cost": 1},
                idem="a",
            )
            assert started["run"] == 1

            said = page.until(
                lambda method, said: (
                    method == "epic.event"
                    and said["sub"] == sub
                    and said["message"]["type"] == "calls"
                    and any(one["name"] == "waits" for one in said["message"]["calls"])
                ),
                "the calls to carry the running flow",
            )

            rows = [one for one in said["message"]["calls"] if one["name"] == "waits"]
            assert [(one["done"], one["total"]) for one in rows] == [(None, None)]

            page.call("epic.stop", sub=sub, idem="b")
            page.until(
                lambda method, said: (
                    method == "epic.event" and said["message"]["type"] == "ended"
                ),
                "the epic ended",
            )
            page.call("hosts.stop", workspace=str(project))
