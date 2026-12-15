"""The spellings of the release before this one, taken for one release as their new ones are."""

from __future__ import annotations

import contextlib
from unittest import mock

import pytest

from hmz.cli import main, spellings, tree
from hmz.sdk import Refused


@pytest.fixture
def hosts(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The hosts family of the client the command reaches."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    client.hosts.list.return_value = []
    client.hosts.running.return_value = []
    return client.hosts


def test_an_old_spelling_does_what_its_new_one_does_once_it_said_so(
    hosts: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["host", "stop", "-w", "/w", "--slot", "exec:1"]) == 0
    new = capsys.readouterr()

    assert main(["hosts", "stop", "-w", "/w", "--slot", "exec:1"]) == 0
    old = capsys.readouterr()

    assert old.out == new.out
    assert old.err == (
        "hmz: `hmz hosts stop` is now `hmz host stop`; "
        "the old spelling goes in the next release.\n"
    )
    assert hosts.stop.call_args_list == [mock.call("/w", "exec:1")] * 2

    hosts.stop.side_effect = Refused("no host there", code=404)
    assert (
        main(["hosts", "stop", "-w", "/w"]) == main(["host", "stop", "-w", "/w"]) == 1
    )


def test_an_old_spelling_says_nothing_where_a_program_reads_the_line(
    hosts: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    told = "`hmz hosts list` is now `hmz host list`"

    assert main(["hosts", "list", "--json"]) == 0
    assert capsys.readouterr().err == ""
    for given in ("--json", "--events"):
        # `host list` takes neither after `--`, nor `--events`: what matters is the notice.
        with contextlib.suppress(SystemExit):
            main(["hosts", "list", given])
        assert told not in capsys.readouterr().err
        with contextlib.suppress(SystemExit):
            main(["hosts", "list", "--", given])
        assert told in capsys.readouterr().err

    assert main(["help", "hosts", "list"]) == 0
    assert told in capsys.readouterr().err
    for given in ("--json", "--events"):
        # After `--` either is a word of the command named, which names nothing there is.
        assert main(["help", "hosts", "list", "--", given]) == 2
        assert told in capsys.readouterr().err
    assert main(["help", "--json", "hosts", "list"]) == 0
    assert capsys.readouterr().err == ""


def test_an_old_group_takes_only_the_commands_it_had(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        spellings, "OLD", {("hosts",): ("host",), ("hosts", "list"): ("host", "list")}
    )

    assert main(["hosts", "stop"]) == 2
    refused = capsys.readouterr().err
    assert "no command named stop" in refused
    assert "`hmz host --help`" in refused

    assert main(["hosts"]) == 0
    said = capsys.readouterr()
    assert said.out.startswith("Usage: hmz host COMMAND")
    assert "`hmz hosts` is now `hmz host`" in said.err
