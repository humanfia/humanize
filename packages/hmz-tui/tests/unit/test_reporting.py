"""Whether the interface reports its own failures: the answer, and what follows it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import sentry_sdk

from hmz.tui._internal import settings, telemetry

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


class Sentry:
    """The SDK, as far as the interface reaches into it: nothing leaves the process."""

    def __init__(self) -> None:
        self.inits: list[dict[str, Any]] = []
        self.closed = 0
        self.clients: list[object] = []
        self.crashes: list[BaseException] = []
        self.refuses = False

    def init(self, **said: Any) -> None:
        if self.refuses:
            raise RuntimeError("no transport")
        self.inits.append(said)

    def get_client(self) -> Sentry:
        return self

    def get_global_scope(self) -> Sentry:
        return self

    def set_client(self, client: object) -> None:
        self.clients.append(client)

    def close(self, timeout: float = 0.0) -> None:
        self.closed += 1

    def capture_exception(self, why: BaseException) -> None:
        self.crashes.append(why)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Iterator[Sentry]:
    fake = Sentry()
    for name in ("init", "get_client", "get_global_scope", "capture_exception"):
        monkeypatch.setattr(sentry_sdk, name, getattr(fake, name))
    telemetry.stop()
    telemetry.again()
    yield fake
    # So that no other test finds it on, or another's answer kept.
    telemetry.stop()
    telemetry.again()


def _written(said: str) -> Path:
    """The settings of this home, as somebody wrote them."""
    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(said, encoding="utf-8")
    return at


def test_what_was_written_down_is_read_once_until_forgotten(sent: Sentry) -> None:
    at = _written("enable_sentry = true\n")
    assert telemetry.enabled() is True

    at.write_text("enable_sentry = false\n", encoding="utf-8")
    assert telemetry.enabled() is True

    telemetry.again()
    assert telemetry.enabled() is False
    assert telemetry.start() is False
    assert sent.inits == []


@pytest.mark.usefixtures("sent")
def test_what_was_written_down_is_read_in_a_directory_since_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _written("enable_sentry = true\n")
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()

    assert telemetry.enabled() is True


def test_answering_no_stops_what_was_reporting(sent: Sentry) -> None:
    _written("enable_sentry = true\n")
    assert telemetry.start() is True
    telemetry.crash(RuntimeError("before"))

    telemetry.answered(enable_sentry=False)

    assert sent.closed == 1
    assert len(sent.inits) == 1
    assert sent.clients == [None]
    telemetry.crash(RuntimeError("after"))
    assert [str(why) for why in sent.crashes] == ["before"]


def test_an_answer_kept_elsewhere_is_taken_as_given_and_written_nowhere(
    sent: Sentry,
) -> None:
    at = _written("enable_sentry = false\n")

    telemetry.answered(enable_sentry=True)
    assert telemetry.enabled() is True
    assert len(sent.inits) == 1
    assert sent.inits[0]["dsn"]

    telemetry.answered(enable_sentry=None)
    assert telemetry.enabled() is None
    assert len(sent.inits) == 1
    assert sent.clients == [None]
    assert telemetry.start() is False
    assert at.read_text(encoding="utf-8") == "enable_sentry = false\n"


def test_a_reporter_that_will_not_start_reports_nothing(sent: Sentry) -> None:
    sent.refuses = True

    telemetry.answered(enable_sentry=True)

    assert telemetry.start() is False
    telemetry.crash(RuntimeError("boom"))
    assert sent.crashes == []


def test_stopping_what_never_started_does_nothing(sent: Sentry) -> None:
    telemetry.stop()

    assert sent.closed == 0
    assert sent.inits == []
