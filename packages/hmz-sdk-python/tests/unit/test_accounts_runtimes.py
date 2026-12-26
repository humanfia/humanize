"""`Hmz().accounts`, `Hmz().runtimes` and the backend queries, through a mocked client."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.sdk import Accounts, Hmz, Runtimes
from hmz.sdk._internal.model import Refused
from hmz.sdk.client import Client
from hmz.sdk.families.accounts import Accounts as AccountCalls
from hmz.sdk.families.flows import Flows as FlowCalls
from hmz.sdk.families.flows import Model
from hmz.sdk.families.machines import Machines as MachineCalls
from hmz.sdk.families.runtimes import Runtime
from hmz.sdk.families.runtimes import Runtimes as RuntimeCalls

if TYPE_CHECKING:
    from collections.abc import Iterator

KEY = {"env": "ANTHROPIC_API_KEY", "about": "key", "secret": True, "fixed": ""}

#: What `accounts.list` answers: one account made, and the machine's own sign-in.
ACCOUNTS: dict[str, Any] = {
    "accounts": [
        {
            "cli": "claude",
            "name": "work",
            "way": "key",
            "sets": ["ANTHROPIC_API_KEY"],
            "made": "2026-12-01T00:00:00Z",
            "models": ["opus"],
            "asked": "2026-12-01T00:00:00Z",
            "serves": ["pi"],
        },
        {
            "cli": "claude",
            "name": "",
            "way": "",
            "sets": [],
            "made": "",
            "models": [],
            "asked": "",
            "serves": [],
        },
    ],
    "backends": [
        {
            "cli": "claude",
            "ways": [
                {
                    "name": "key",
                    "about": "an API key",
                    "terminal": False,
                    "asks": [KEY, {**KEY, "env": "BASE", "fixed": "https://x"}],
                }
            ],
        },
        {"cli": "codex", "ways": []},
    ],
}

#: What `flows.backends` answers.
BACKENDS: dict[str, Any] = {
    "clis": {
        "claude": {
            "accounts": [
                {
                    "name": "",
                    "models": [{"name": "haiku", "efforts": ["high", "low"]}],
                    "asked": "2026-12-06T00:00:00Z",
                },
                {
                    "name": "work",
                    "models": [{"name": "opus", "efforts": []}],
                    "asked": "2000-01-01T00:00:00Z",
                },
            ],
            "ready": True,
        },
        "litellm": {
            "accounts": [{"name": "", "models": [], "asked": ""}],
            "ready": False,
        },
    },
    "installable": {"kimi": [{"name": "k2", "efforts": []}]},
    "adding": {"claude": "install claude", "kimi": "uv pip install websockets"},
    "envs": ["local", "ssh", "docker"],
    "swarms": ["kimi"],
}

#: What `runtimes.list` answers.
RUNTIMES: dict[str, Any] = {
    "local": {"host": "here"},
    "runtimes": [
        {
            "driver": "ssh",
            "name": "box",
            "config": {"host": "h", "port": 22},
            "workdir": "/srv",
            "fallback": [],
        },
        {
            "driver": "docker",
            "name": "d",
            "config": {"endpoint": "local"},
            "workdir": "",
            "fallback": ["ssh:box"],
        },
    ],
}

#: What `runtimes.drivers` answers.
DESCRIBED: dict[str, Any] = {
    "env_drivers": [
        {
            "id": one,
            "name": one,
            "description": "",
            "source": "builtin",
            "env_mixins": [],
            "pool": "none",
            "here_default": False,
            "schema": {
                "properties": {
                    "name": {"type": "string"},
                    "host": {"type": "string"},
                    "port": {"type": "integer"},
                }
            },
            "discovers": one == "ssh",
            "addresses": False,
            "error": "",
        }
        for one in ("ssh", "docker")
    ]
}


@pytest.fixture
def said() -> dict[str, Any]:
    """What each method answers, by method; a `BaseException` is raised instead."""
    return {
        "accounts.list": ACCOUNTS,
        "accounts.create": ACCOUNTS,
        "accounts.correct": ACCOUNTS,
        "accounts.copy": ACCOUNTS,
        "accounts.remove": ACCOUNTS,
        "accounts.models": ACCOUNTS,
        "flows.backends": BACKENDS,
        "machines.list": RUNTIMES,
        "machines.drivers": DESCRIBED,
        "machines.set": RUNTIMES,
        "machines.remove": RUNTIMES,
        "machines.discover": {
            "found": [{"name": "box", "config": {"alias": "box"}, "saved": True}]
        },
        "machines.check": {
            "reached": True,
            "said": "",
            "cpus": 4,
            "memory": 8,
            "gpus": [],
            "short": [],
            "usable": None,
        },
        "runtimes.list": RUNTIMES,
        "runtimes.drivers": DESCRIBED,
        "runtimes.set": RUNTIMES,
        "runtimes.remove": RUNTIMES,
        "runtimes.discover": {
            "found": [{"name": "box", "config": {"alias": "box"}, "saved": True}]
        },
        "runtimes.check": {
            "reached": True,
            "said": "",
            "cpus": 4,
            "memory": 8,
            "gpus": [],
            "short": [],
            "usable": None,
        },
    }


@pytest.fixture
def calls(said: dict[str, Any]) -> Iterator[mock.Mock]:
    """The session every member asks through, standing in for this machine's daemon."""
    session = mock.Mock(spec=["call", "heard"])

    def call(method: str, params: dict[str, Any], **_: Any) -> Any:
        answer = said[method]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    session.call.side_effect = call
    client = mock.MagicMock(spec=Client)
    client.__enter__.return_value = client
    client.accounts = AccountCalls(session)
    client.flows = FlowCalls(session)
    client.machines = MachineCalls(session)
    client.runtimes = RuntimeCalls(session)
    with mock.patch.object(Client, "local", return_value=client):
        yield session


def _asked(calls: mock.Mock, method: str) -> dict[str, Any]:
    return next(
        one.args[1] for one in calls.call.call_args_list if one.args[0] == method
    )


def test_hmz_holds_one_of_each(calls: mock.Mock) -> None:
    hmz = Hmz()
    assert isinstance(hmz.accounts, Accounts)
    assert hmz.accounts is hmz.accounts
    assert isinstance(hmz.runtimes, Runtimes)
    assert hmz.runtimes is hmz.runtimes
    calls.call.assert_not_called()


def test_accounts_are_listed_by_their_names_alone(calls: mock.Mock) -> None:
    accounts = Accounts()

    (work,) = accounts.all()
    assert (work.cli, work.name, work.sets) == (
        "claude",
        "work",
        ("ANTHROPIC_API_KEY",),
    )
    assert accounts.all("codex") == []
    assert accounts.find("claude", "work") == work
    assert accounts.find("claude", "home") is None
    assert accounts.serves(work) == ("pi",)
    assert accounts.ways("gone") == ()
    assert accounts.way("gone", "key") is None


def test_the_machines_own_sign_in_is_found_for_a_backend_without_accounts(
    calls: mock.Mock,
) -> None:
    mine = Accounts().find("codex", "")

    assert mine is not None
    assert (mine.cli, mine.name, mine.sets) == ("codex", "", ())
    assert Accounts().find("gone", "") is None


def test_an_account_is_made_from_a_way_or_its_name(calls: mock.Mock) -> None:
    accounts = Accounts()
    key = accounts.way("claude", "key")
    assert key is not None
    assert accounts.asks(key, {}) == ["ANTHROPIC_API_KEY"]
    assert accounts.asks(key, {"ANTHROPIC_API_KEY": "k"}) == []

    made = accounts.make("claude", "work", key, {"ANTHROPIC_API_KEY": "k"})

    assert made.name == "work"
    assert _asked(calls, "accounts.create") == {
        "cli": "claude",
        "name": "work",
        "way": "key",
        "answers": {"ANTHROPIC_API_KEY": "k"},
    }
    calls.call.reset_mock()
    accounts.make("claude", "work", "key")
    assert _asked(calls, "accounts.create")["way"] == "key"


def test_an_account_is_corrected_and_copied(calls: mock.Mock) -> None:
    accounts = Accounts()

    assert (
        accounts.correct("claude", "work", {"ANTHROPIC_API_KEY": "new"}).name == "work"
    )
    work = accounts.find("claude", "work")
    assert work is not None
    assert accounts.copies(work, "claude").cli == "claude"
    assert _asked(calls, "accounts.copy") == {
        "cli": "claude",
        "name": "work",
        "into": "claude",
    }


def test_a_write_the_daemon_does_not_list_afterwards_is_refused(
    calls: mock.Mock,
) -> None:
    with pytest.raises(Refused, match="no account called home"):
        Accounts().make("claude", "home", "key")


def test_removing_says_whether_there_was_one(
    calls: mock.Mock, said: dict[str, Any]
) -> None:
    accounts = Accounts()
    assert accounts.remove("claude", "work") is True

    said["accounts.remove"] = Refused("none", code=404)
    assert accounts.remove("claude", "gone") is False

    said["accounts.remove"] = Refused("not that one", code=400)
    with pytest.raises(Refused):
        accounts.remove("claude", "")


def test_an_account_is_signed_in_by_running_what_the_daemon_says_here(
    calls: mock.Mock, said: dict[str, Any]
) -> None:
    said["accounts.login"] = {
        "argv": ["claude", "login"],
        "env": {"K": "v"},
        "cwd": "/accounts/claude/sub",
    }
    accounts = Accounts()
    work = accounts.find("claude", "work")
    assert work is not None
    key = accounts.way("claude", "key")
    assert key is not None
    started = mock.MagicMock()
    started.wait.return_value = 3

    with mock.patch("subprocess.Popen", return_value=started) as popen:
        status = accounts.sign_in(work, "login", {"A": "b"})
        # A way that runs nothing of the harness's own has nothing to sign in.
        assert accounts.sign_in(work, key) == 0

    assert status == 3
    assert _asked(calls, "accounts.login") == {
        "cli": "claude",
        "name": "work",
        "way": "login",
        "answers": {"A": "b"},
    }
    (argv,), kwargs = popen.call_args
    assert argv == ["claude", "login"]
    assert kwargs["env"]["K"] == "v"
    assert kwargs["cwd"] == "/accounts/claude/sub"
    assert popen.call_count == 1


def test_lines_are_read_as_variables() -> None:
    assert Accounts().env("A=1\n\n# no\n B = 2 \n") == {"A": "1", "B": "2"}
    # What is after the first `=` is the value, whatever it is.
    assert Accounts().env("A=two=three\nB=\n") == {"A": "two=three", "B": ""}
    for said in ("nothing", "=value", "  = x"):
        with pytest.raises(ValueError, match="NAME=VALUE"):
            Accounts().env(said)


def test_models_and_when_they_were_asked(calls: mock.Mock) -> None:
    accounts = Accounts()

    assert accounts.models("claude") == (Model("haiku", ("high", "low")),)
    assert accounts.models("claude", "work") == (Model("opus", ()),)
    assert accounts.models("kimi") == (Model("k2", ()),)
    assert accounts.models("gone") == ()
    assert accounts.asked("claude", "work") == "2000-01-01T00:00:00Z"
    assert accounts.asked("gone") == ""
    assert accounts.stale("claude", "work")
    assert accounts.stale("gone")


def test_asking_for_models_is_nothing_where_the_harness_will_not_say(
    calls: mock.Mock, said: dict[str, Any]
) -> None:
    accounts = Accounts()
    assert accounts.ask("claude", "work", seconds=5) == (Model("opus", ()),)
    calls.call.assert_any_call(
        "accounts.models", {"cli": "claude", "name": "work"}, idem=None, seconds=5
    )

    said["accounts.models"] = TimeoutError()
    assert accounts.ask("claude") == ()
    said["accounts.models"] = Refused("silent", code=502)
    assert accounts.ask("claude") == ()
    said["accounts.models"] = Refused("none", code=404)
    with pytest.raises(Refused):
        accounts.ask("claude", "gone")


BOX = Runtime("ssh", "box", {"host": "h", "port": 22}, "/srv", ())


def test_runtimes_are_listed_built_and_saved(calls: mock.Mock) -> None:
    """REQ-SDK-005."""
    runtimes = Runtimes()

    assert runtimes.kinds() == ["local", "ssh", "docker"]
    assert [one.name for one in runtimes.all()] == ["d", "box"]
    assert [one.name for one in runtimes.all("ssh")] == ["box"]
    assert runtimes.find("ssh", "box") == BOX
    assert runtimes.find("ssh", "gone") is None

    made = runtimes.new("ssh", "box", {"host": "h", "port": 22}, workdir="/srv")
    assert made == BOX
    assert runtimes.add(made) == BOX
    assert _asked(calls, "machines.set") == {
        "driver": "ssh",
        "name": "box",
        "config": {"host": "h", "port": 22},
        "workdir": "/srv",
    }
    calls.call.reset_mock()
    assert runtimes.write(made) == BOX
    assert _asked(calls, "machines.set")["replace"] is True


def test_the_drivers_are_the_daemons(calls: mock.Mock) -> None:
    assert [(one.id, one.discovers) for one in Runtimes().drivers()] == [
        ("ssh", True),
        ("docker", False),
    ]


def test_a_runtime_of_no_driver_or_field_is_not_built(calls: mock.Mock) -> None:
    with pytest.raises(ValueError, match="not a runtime driver: ssh, docker"):
        Runtimes().new("vm", "box")
    with pytest.raises(ValueError, match="no colour"):
        Runtimes().new("ssh", "box", {"colour": "red"})


def test_a_driver_whose_schema_is_unknown_takes_any_field(
    calls: mock.Mock, said: dict[str, Any]
) -> None:
    said["machines.drivers"] = {
        "env_drivers": [{**DESCRIBED["env_drivers"][0], "id": "toy", "schema": None}]
    }

    made = Runtimes().new("toy", "t", {"anything": 1}, fallback=["ssh:box"])

    assert made == Runtime("toy", "t", {"anything": 1}, "", ("ssh:box",))


def test_removing_a_runtime_says_whether_there_was_one(
    calls: mock.Mock, said: dict[str, Any]
) -> None:
    assert Runtimes().remove("ssh", "box") is True
    said["machines.remove"] = Refused("none", code=404)
    assert Runtimes().remove("ssh", "gone") is False


def test_what_a_driver_finds_is_the_daemons(
    calls: mock.Mock, said: dict[str, Any]
) -> None:
    """REQ-SDK-005."""
    runtimes = Runtimes()

    (found,) = runtimes.discover("ssh", "/etc/ssh_config")
    assert (found.name, found.config, found.saved) == ("box", {"alias": "box"}, True)
    assert _asked(calls, "machines.discover") == {
        "driver": "ssh",
        "source": "/etc/ssh_config",
    }

    said["machines.discover"] = Refused("unreadable", code=503)
    with pytest.raises(OSError, match="unreadable"):
        runtimes.discover("ssh")
    said["machines.discover"] = Refused("bad", code=400)
    with pytest.raises(Refused):
        runtimes.discover("ssh")


def test_a_runtime_is_checked_as_given_and_never_raises(
    calls: mock.Mock, said: dict[str, Any]
) -> None:
    """REQ-SDK-005."""
    runtimes = Runtimes()

    checked = runtimes.check(BOX, seconds=5)
    assert (checked.reached, checked.cpus, checked.usable) == (True, 4.0, None)
    calls.call.assert_any_call(
        "machines.check",
        {
            "driver": "ssh",
            "name": "box",
            "config": {"host": "h", "port": 22},
            "workdir": "/srv",
        },
        idem=None,
        seconds=5,
    )

    said["machines.check"] = TimeoutError()
    assert runtimes.check(BOX, seconds=5).said == "it did not answer within 5s"
    said["machines.check"] = Refused("bad port", code=400)
    assert runtimes.check(BOX) == type(checked)(reached=False, said="bad port")


def test_the_backend_queries_are_the_daemons(calls: mock.Mock) -> None:
    hmz = Hmz()

    assert hmz.installed() == {
        "claude": (Model("haiku", ("high", "low")),),
        "litellm": (),
    }
    assert hmz.installable() == {"kimi": (Model("k2", ()),)}
    assert hmz.adding("kimi") == "uv pip install websockets"
    with pytest.raises(ValueError, match="not a harness"):
        hmz.adding("gone")
    assert hmz.ready_to_open("claude") is True
    assert hmz.ready_to_open("litellm") is False
    assert hmz.ready_to_open("gone") is False
