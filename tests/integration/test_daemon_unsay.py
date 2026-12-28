"""Daemon RPC `epic.unsay` round-trip, and what the epic's record says of it: nothing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from jsonschema import Draft202012Validator

from hmz.sdk._internal.model import Refused
from hmz.sdk._internal.reach import local
from tests.support.doubles_daemon import (
    WAITS,
    Heard,
    hosting,
    project,
    until,
    written,
)
from tests.support.records import JOURNAL, epics, lines

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [
    pytest.mark.timeout(90),
]

RECORD_SCHEMA = (
    Path(__file__).resolve().parents[2]
    / "protocol"
    / "daemon"
    / "schemas"
    / "epic-record.schema.json"
)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    with hosting():
        yield at


def test_epic_unsay_over_daemon_rpc_withdraws_queued_line_and_refuses_unknown(
    workspace: Path,
) -> None:
    written(workspace, "waits", WAITS)
    held = local.host()
    heard = Heard()
    with held.link(name="one") as link:
        link.heard(heard)

        # Refused while idle.
        with pytest.raises(Refused) as idle_err:
            link.asked({"do": "unsay", "id": "l1"})
        assert idle_err.value.code == 409
        assert "no flow is running" in str(idle_err.value)

        link.start("./waits", "forever", budget={"cost": 1})
        assert until(
            lambda: any(
                one.get("type") == "run" and one.get("state") == "running"
                for one in heard.messages
            )
        )

        # Say two lines while no turn is open so both stay queued.
        link.say("first queued", to="worker")
        link.say("second queued", to="worker")

        def _two_queued() -> list[dict[str, Any]]:
            for msg in reversed(heard.messages):
                if msg.get("type") == "waiting" and len(msg.get("queued") or ()) == 2:
                    return list(msg["queued"])
            return []

        assert until(lambda: len(_two_queued()) == 2)
        queued = _two_queued()
        first_id, second_id = queued[0]["id"], queued[1]["id"]
        assert first_id != second_id

        withdrawn = link.asked({"do": "unsay", "id": first_id})
        assert withdrawn == {
            "ok": True,
            "id": first_id,
            "text": "first queued",
            "to": "worker",
        }

        assert until(
            lambda: any(
                one.get("type") == "unsaid" and one.get("id") == first_id
                for one in heard.messages
            )
        )
        assert until(
            lambda: any(
                one.get("type") == "waiting"
                and [each["id"] for each in one.get("queued") or ()] == [second_id]
                for one in reversed(heard.messages)
            )
        )

        # Refused once already withdrawn.
        with pytest.raises(Refused) as gone_err:
            link.asked({"do": "unsay", "id": first_id})
        assert gone_err.value.code == 409
        assert "no waiting line matches" in str(gone_err.value)

        # Said to be running before its record is there: one stopped by then may leave none.
        assert until(lambda: epics(workspace))
        link.asked({"do": "stop"})
        (epic,) = epics(workspace)
        assert until(lambda: "ended" in {one["event"] for one in lines(epic / JOURNAL)})

    # Told to those attached, and in no line of the record: its schema has no such event.
    schema: Any = Draft202012Validator(json.loads(RECORD_SCHEMA.read_text("utf-8")))
    kept = lines(epic / JOURNAL)
    for one in kept:
        schema.validate(one)
    assert "unsaid" not in {one["event"] for one in kept}
