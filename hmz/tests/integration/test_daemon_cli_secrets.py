"""`hmz daemon secrets`, asked of a real daemon over its socket, and the same through the SDK."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest

from hmz import cli
from hmz.sdk import Refused
from hmz.sdk.client import Client
from tests.integration.doubles_daemon import hosting, project

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = [pytest.mark.timeout(90)]

#: A secret as it is written: 8 groups of 4 lower-case base32 characters.
WRITTEN = re.compile(r"[a-z2-7]{4}(?:-[a-z2-7]{4}){7}")


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    with hosting():
        yield at


def test_a_secret_is_generated_listed_rotated_and_revoked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["daemon", "secrets", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"secrets": []}

    assert cli.main(["daemon", "secrets", "generate", "laptop"]) == 0
    said = capsys.readouterr()
    shown = said.out.removesuffix("\n")
    assert WRITTEN.fullmatch(shown)
    assert said.err == "Type this secret into the client now; it is not shown again.\n"

    assert cli.main(["daemon", "secrets", "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)["secrets"]
    assert [one["name"] for one in listed] == ["laptop"]
    assert listed[0]["used"] is None
    assert cli.main(["daemon", "secrets", "list"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("laptop ")
    assert shown not in out

    assert cli.main(["daemon", "secrets", "rotate", "laptop", "--json"]) == 0
    rotated = json.loads(capsys.readouterr().out)
    assert rotated["name"] == "laptop"
    assert WRITTEN.fullmatch(rotated["secret"])
    assert rotated["secret"] != shown

    assert cli.main(["daemon", "secrets", "revoke", "laptop"]) == 0
    assert capsys.readouterr().out == "Revoked.\n"
    assert cli.main(["daemon", "secrets", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"secrets": []}


def test_what_cannot_be_done_is_refused_in_the_daemons_words(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["daemon", "secrets", "generate", "laptop", "--json"]) == 0
    capsys.readouterr()

    assert cli.main(["daemon", "secrets", "generate", "laptop"]) == 1
    assert capsys.readouterr().err == (
        "hmz daemon secrets generate: There is already a secret laptop; "
        "rotate it instead.\n"
    )
    assert cli.main(["daemon", "secrets", "revoke", "nobody", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 404, "message": "There is no secret nobody."}
    }
    assert cli.main(["daemon", "secrets", "rotate", "Not_A_Name", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 400, "message": "Not_A_Name is not a secret name."}
    }


def test_the_same_is_asked_through_the_sdk() -> None:
    with Client.local() as client:
        assert client.secrets.list() == []
        made = client.secrets.generate("phone")
        assert WRITTEN.fullmatch(made)
        assert [one.name for one in client.secrets.list()] == ["phone"]
        assert client.secrets.rotate("phone") != made
        client.secrets.revoke("phone")
        with pytest.raises(Refused, match="There is no secret phone") as refused:
            client.secrets.revoke("phone")
        assert refused.value.code == 404
