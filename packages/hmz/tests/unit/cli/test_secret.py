"""`hmz secret`: the named secrets made, rotated, revoked and listed, client mocked."""

from __future__ import annotations

import json
from unittest import mock

import pytest

import hmz.sdk
from hmz.cli import main, tree
from hmz.cli._internal.words import t
from hmz.sdk.families.secrets import Secret

SECRET = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"
HINT = "Type this secret into the client now; it is not shown again.\n"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """This machine's daemon, stood in, reached as every declared command reaches it."""
    held = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=held))
    return held


def test_a_secret_is_created_and_said_once_with_how_to_use_it(
    client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    client.secrets.generate.return_value = SECRET

    assert main(["secret", "create", "laptop"]) == 0

    said = capsys.readouterr()
    assert said.out == f"{SECRET}\n"
    assert said.err == HINT
    client.secrets.generate.assert_called_once_with("laptop")
    tree.reach.assert_called_once_with("")  # pyright: ignore[reportFunctionMemberAccess]

    assert main(["secret", "create", "phone", "--json"]) == 0
    said = capsys.readouterr()
    assert json.loads(said.out) == {"name": "phone", "secret": SECRET}
    assert said.err == ""


def test_a_secret_is_rotated_and_the_new_one_said(
    client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    client.secrets.rotate.return_value = SECRET

    assert main(["secret", "rotate", "laptop"]) == 0

    said = capsys.readouterr()
    assert (said.out, said.err) == (f"{SECRET}\n", HINT)
    client.secrets.rotate.assert_called_once_with("laptop")


def test_a_secret_is_revoked(
    client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["secret", "revoke", "laptop"]) == 0
    assert capsys.readouterr().out == "Revoked.\n"
    client.secrets.revoke.assert_called_once_with("laptop")

    assert main(["secret", "revoke", "laptop", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"name": "laptop"}


def test_the_secrets_are_listed_without_their_values(
    client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    client.secrets.list.return_value = [
        Secret("laptop", "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"),
        Secret("phone", "2026-12-03T00:00:00Z", None),
    ]

    assert main(["secret", "list"]) == 0
    assert capsys.readouterr().out == (
        "laptop  2026-12-01T00:00:00Z  2026-12-02T00:00:00Z\n"
        "phone   2026-12-03T00:00:00Z  -\n"
    )

    assert main(["secret", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "secrets": [
            {
                "name": "laptop",
                "created": "2026-12-01T00:00:00Z",
                "used": "2026-12-02T00:00:00Z",
            },
            {"name": "phone", "created": "2026-12-03T00:00:00Z", "used": None},
        ]
    }


def test_a_refusal_is_said_in_the_daemons_words(
    client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    client.secrets.generate.side_effect = hmz.sdk.Refused(
        "There is already a secret laptop; rotate it instead.", code=409
    )

    assert main(["secret", "create", "laptop"]) == tree.REFUSED
    assert capsys.readouterr().err == (
        "hmz secret create: There is already a secret laptop; rotate it instead.\n"
    )

    client.secrets.revoke.side_effect = hmz.sdk.Refused(
        "There is no secret nobody.", code=404
    )
    assert main(["secret", "revoke", "nobody", "--json"]) == tree.REFUSED
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 404, "message": "There is no secret nobody."}
    }


def test_a_line_it_does_not_take_is_a_usage_error(
    client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    for line in (["secret", "create"], ["secret", "bogus"]):
        with pytest.raises(SystemExit) as ended:
            main(line)
        assert ended.value.code == tree.UNREAD
    capsys.readouterr()

    # Named with nothing under it, it says what there is.
    assert main(["secret"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Usage: hmz secret COMMAND ...\n")
    assert [line.split()[0] for line in out.splitlines() if line.startswith("  ")][
        :4
    ] == ["list", "create", "rotate", "revoke"]
    tree.reach.assert_not_called()  # pyright: ignore[reportFunctionMemberAccess]


def test_no_text_of_its_help_is_longer_than_thirty_words() -> None:
    """A declared command's help is short enough to read."""
    for text in tree.commands()["secret"].texts():
        assert len(t(text).split()) <= 30, text


def test_its_help_is_read_through_hmz_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["help", "secret", "revoke"]) == 0
    assert capsys.readouterr().out.startswith("Usage: hmz secret revoke NAME\n")


@pytest.mark.parametrize("makes", ["create", "rotate"])
def test_the_help_of_what_makes_a_secret_says_what_it_gives(
    makes: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-001: the help, on standard output, says what whoever holds the secret can do."""
    with pytest.raises(SystemExit) as ended:
        main(["secret", makes, "--help"])
    assert ended.value.code == 0
    said = capsys.readouterr()
    assert "Whoever holds a secret can do on this machine what you can." in " ".join(
        said.out.split()
    )
    assert said.err == ""
