"""`hmz daemons`: the daemons of other machines listed, added, shown and removed."""

from __future__ import annotations

import io
import json
import sys
import types
from typing import Any
from unittest import mock

import pytest

import hmz.reach
import hmz.runtime.doing.daemons
from hmz.cli import main, tree
from hmz.words import t

SECRET = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"
GPU: dict[str, Any] = {"name": "gpu", "routes": ["ssh://gpu-box"], "secret": True}
LOCAL: dict[str, Any] = {"name": "local", "routes": ["unix:"], "secret": False}
KEPT: dict[str, Any] = {"name": "gpu", "routes": ["ssh://gpu-box"], "secret": SECRET}


@pytest.fixture(autouse=True)
def routes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Routes and secrets, stood in: a tcp or p2p route is untrusted, `bad` is none.

    A secret is any text of 32 characters once its `-` are taken out.
    """

    def parse(text: str) -> mock.Mock:
        if text == "bad":
            raise ValueError("bad is not a route.")
        return mock.Mock(trusted=not text.startswith(("tcp:", "p2p")))

    monkeypatch.setattr(hmz.reach, "Route", mock.Mock(parse=parse))

    def read(text: str) -> mock.Mock:
        if len(text.replace("-", "")) != 32:
            raise ValueError("A secret is 32 letters and digits 2-7, in groups of 4.")
        return mock.Mock(text=text.lower())

    secrets = types.ModuleType("hmz.trust.secrets")
    secrets.Secret = mock.Mock(read=read)  # pyright: ignore[reportAttributeAccessIssue]
    monkeypatch.setitem(sys.modules, "hmz.trust.secrets", secrets)


class _Stdin(io.StringIO):
    def __init__(self, text: str, *, tty: bool = False) -> None:
        super().__init__(text)
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The registry of other machines' daemons, stood in: `gpu` is kept in it."""
    held = mock.Mock()
    # Kept with a secret, which nothing here ever says.
    held.all.return_value = [KEPT]

    def find(name: str) -> dict[str, Any] | None:
        return dict(KEPT) if name == "gpu" else None

    def write(
        name: str, fields: dict[str, Any], *, replace: bool = False
    ) -> dict[str, Any]:
        if find(name) is not None and not replace:
            raise FileExistsError(name)
        return {"name": name, **fields}

    held.find.side_effect = find
    held.write.side_effect = write
    monkeypatch.setattr(
        hmz.runtime.doing.daemons, "Daemons", mock.Mock(return_value=held)
    )
    return held


def test_the_daemons_are_listed_under_this_machines(
    registry: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["daemons", "list"]) == 0
    said = capsys.readouterr()
    assert said.out == "local  -       unix:\ngpu    secret  ssh://gpu-box\n"
    assert SECRET not in said.out

    assert main(["daemons", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"daemons": [LOCAL, GPU]}
    del registry


def test_a_daemon_reached_over_trusted_routes_is_added_without_a_secret(
    registry: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stdin = _Stdin("never read\n")
    monkeypatch.setattr("sys.stdin", stdin)

    assert main(["daemons", "add", "far", "ssh://far", "wsl", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "name": "far",
        "routes": ["ssh://far", "wsl"],
        "secret": False,
    }
    registry.write.assert_called_once_with(
        "far", {"routes": ["ssh://far", "wsl"]}, replace=False
    )
    assert stdin.read() == "never read\n"


def test_the_secret_of_an_untrusted_route_is_read_from_one_line_of_stdin(
    registry: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", _Stdin(f"  {SECRET}  \nmore\n"))

    assert main(["daemons", "add", "lab", "ssh://lab", "tcp://h:1", "p2p"]) == 0
    said = capsys.readouterr()
    assert said.out == "Added\n"
    assert SECRET not in said.out + said.err
    registry.write.assert_called_once_with(
        "lab",
        {"routes": ["ssh://lab", "tcp://h:1", "p2p"], "secret": SECRET},
        replace=False,
    )


def test_at_a_terminal_the_secret_is_asked_for_without_echo(
    registry: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", _Stdin("", tty=True))
    asked = mock.Mock(return_value=SECRET)
    monkeypatch.setattr("getpass.getpass", asked)

    assert main(["daemons", "add", "lab", "p2p", "--json"]) == 0

    asked.assert_called_once_with("Secret of lab: ")
    assert json.loads(capsys.readouterr().out) == {
        "name": "lab",
        "routes": ["p2p"],
        "secret": True,
    }
    registry.write.assert_called_once_with(
        "lab", {"routes": ["p2p"], "secret": SECRET}, replace=False
    )


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ("", "tcp://h:1 needs the secret of the daemon it reaches."),
        ("  \n", "tcp://h:1 needs the secret of the daemon it reaches."),
        ("hmz-pair:abc\n", "That is not a secret."),
    ],
)
def test_no_secret_or_one_that_is_not_is_refused_and_nothing_written(
    registry: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    given: str,
    message: str,
) -> None:
    monkeypatch.setattr("sys.stdin", _Stdin(given))

    assert main(["daemons", "add", "lab", "ssh://lab", "tcp://h:1", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 400, "message": message}
    }
    registry.write.assert_not_called()


def test_a_name_taken_is_refused_unless_it_is_to_be_replaced(
    registry: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", _Stdin(f"{SECRET}\n"))

    # Refused before its secret is asked for.
    assert main(["daemons", "add", "gpu", "tcp://h:1"]) == 1
    assert (
        capsys.readouterr().err == "hmz daemons add: There is already a daemon gpu.\n"
    )
    registry.write.assert_not_called()

    assert main(["daemons", "add", "gpu", "tcp://h:1", "--replace"]) == 0
    assert capsys.readouterr().out == "Saved\n"
    registry.write.assert_called_once_with(
        "gpu", {"routes": ["tcp://h:1"], "secret": SECRET}, replace=True
    )


def test_a_daemon_that_cannot_be_one_is_refused(
    registry: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["daemons", "add", "lab"]) == 1
    assert capsys.readouterr().err == (
        "hmz daemons add: A daemon needs at least one route.\n"
    )

    assert main(["daemons", "add", "lab", "bad", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 400, "message": "bad is not a route."}
    }
    registry.write.assert_not_called()


def test_a_daemon_is_removed(
    registry: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["daemons", "remove", "gpu"]) == 0
    assert capsys.readouterr().out == "Removed\n"
    registry.remove.assert_called_once_with("gpu")

    assert main(["daemons", "remove", "far"]) == 1
    assert capsys.readouterr().err == "hmz daemons remove: There is no daemon far.\n"

    registry.remove.side_effect = ValueError("Local is always there.")
    assert main(["daemons", "remove", "local", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 400, "message": "Local is always there."}
    }


def test_a_daemon_is_shown_as_it_is_kept(
    registry: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["daemons", "show", "gpu"]) == 0
    assert capsys.readouterr().out == (
        "name    gpu\nroutes  ssh://gpu-box\nsecret  true\n"
    )

    assert main(["daemons", "show", "gpu", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == GPU | {"state": None, "version": None}

    assert main(["daemons", "show", "far"]) == 1
    assert capsys.readouterr().err == "hmz daemons show: There is no daemon far.\n"
    del registry


def test_a_daemon_shown_connected_is_reached_as_the_daemon_option_reaches_it(
    registry: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = mock.MagicMock(version="1.2.3")
    client.__enter__.return_value = client
    reach = mock.Mock(return_value=client)
    monkeypatch.setattr(tree, "reach", reach)

    assert main(["daemons", "show", "gpu", "--connect", "--json"]) == 0

    reach.assert_called_once_with("gpu")
    assert json.loads(capsys.readouterr().out) == {
        "name": "gpu",
        "routes": ["ssh://gpu-box"],
        "secret": True,
        "state": "up",
        "version": "1.2.3",
    }

    reach.side_effect = ConnectionError("gpu is not reached yet.")
    assert main(["daemons", "show", "gpu", "--connect"]) == tree.UNREACHED
    assert capsys.readouterr().err == (
        "hmz daemons show: the daemon cannot be reached: gpu is not reached yet.\n"
    )
    del registry


def test_no_text_of_its_help_is_longer_than_thirty_words() -> None:
    """Section 3.4.2 of [HMZ], which Section 3.4.4 holds a declared command to."""
    for text in tree.commands()["daemons"].texts():
        assert len(t(text).split()) <= 30, text
