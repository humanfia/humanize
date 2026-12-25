"""The settings family of daemon methods, served by a `Dispatcher` over a real socket pair.

Every method of `settings.*`, `accounts.*`, `nous.*` and `runtimes.*` called
once from a client `Peer`, in a temporary home, with what each writes read back out
of the settings file and what each refuses refused with the protocol's code.
"""

from __future__ import annotations

import contextlib
import json
import socket
import tomllib
from typing import TYPE_CHECKING, Any, Protocol, cast

import pytest
from jsonschema import Draft7Validator, ValidationError

import hmz.coganchor.models
from hmz.daemon._internal.places import config
from hmz.daemon._internal.rpc import (
    PROTOCOL,
    Call,
    Dispatcher,
    Peer,
    RpcError,
    admit,
    document,
    hello,
)
from hmz.daemon.api import accounts, nous, runtimes, settings
from hmz.runtime import Hmz

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: Every family this suite serves.
_FAMILIES = (settings, accounts, nous, runtimes)

#: Secrets of the kind that must never come back out.
_KEY = "sk-never-shown-0123"
_TURN = "turn-credential-hunter2"


class _Shut(socket.socket):
    """A stream socket shut down before it is closed, so that closing it wakes its reader."""

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.shutdown(socket.SHUT_RDWR)
        super().close()


def _hello(call: Call) -> dict[str, Any]:
    admit(call.params["protocol"])
    return {"protocol": PROTOCOL, "device": "local"}


@pytest.fixture
def client() -> Iterator[Peer]:
    """A client's end of a session whose daemon end serves the settings family."""
    serving = Dispatcher()
    serving.register("session.hello", _hello)
    for family in _FAMILIES:
        for name, handler in family.METHODS.items():
            serving.register(name, handler)
    daemon_end, client_end = socket.socketpair()
    daemon = Peer(_Shut(fileno=daemon_end.detach()), serving, name="daemon")
    there = Peer(client_end, Dispatcher(), name="client")
    hello(there, "test", "cli", timeout=5)
    yield there
    there.close()
    daemon.close()


def _call(client: Peer, method: str, **params: Any) -> Any:
    return client.call(method, params, timeout=30)


def _refused(client: Peer, code: int, method: str, **params: Any) -> str:
    with pytest.raises(RpcError) as refused:
        _call(client, method, **params)
    assert refused.value.code == code, refused.value.message
    return refused.value.message


class Checks(Protocol):
    """What of a jsonschema validator this uses, typed."""

    def iter_errors(self, instance: object) -> Iterator[ValidationError]: ...


def _conforms(method: str, said: Any) -> Any:
    """What a method answered, checked against what the document says it answers."""
    held = document()
    schema = next(one for one in held["methods"] if one["name"] == method)["result"]
    schema = schema["schema"]
    if "$ref" in schema:
        schema = held["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    checking = cast("Checks", Draft7Validator(schema))
    assert [one.message for one in checking.iter_errors(said)] == [], method
    return said


def _file() -> dict[str, Any]:
    return tomllib.loads((config() / "settings.toml").read_text())


def test_each_family_names_every_method_of_its_namespace() -> None:
    listed = {one["name"] for one in document()["methods"]}
    for family in _FAMILIES:
        prefix = f"{family.__name__.rsplit('.', 1)[1]}."
        assert set(family.METHODS) == {n for n in listed if n.startswith(prefix)}


def test_settings_are_read_and_forgotten_where_no_directory_is_left(
    client: Peer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace, started = tmp_path / "workspace", tmp_path / "started"
    for one in (workspace, started):
        one.mkdir()
    chat = _call(client, "settings.set", workspace=str(workspace), chat="claude/opus")[
        "chat"
    ]
    assert chat
    assert str(workspace.resolve()) in _file()["workspaces"]
    # The daemon outlives the directory it was started in, and a workspace its directory.
    monkeypatch.chdir(started)
    for one in (workspace, started):
        one.rmdir()

    assert _call(client, "settings.get")["chat"] == ""
    assert _call(client, "settings.get", workspace=str(workspace))["chat"] == chat
    for method in ("accounts.list", "nous.list", "runtimes.list"):
        assert _call(client, method)
    forgot = _call(client, "settings.forget", workspace=str(workspace))
    assert (forgot["forgot"], forgot["chat"]) == (True, "")
    assert str(workspace.resolve()) not in (_file().get("workspaces") or {})
    assert _refused(client, 404, "settings.set", workspace=str(workspace)) == (
        f"There is no directory {workspace}."
    )


def test_what_changes_nothing_reads_a_file_fixed_and_leaves_it_as_it_is(
    client: Peer, tmp_path: Path
) -> None:
    workspace = str(tmp_path.resolve())
    at = config() / "settings.toml"
    at.write_text(
        at.read_text(encoding="utf-8")
        + '\n[clis.my-agent]\ncommand = ["my-agent", "--acp"]\nhost = "api.mine"\n'
        f'\n[workspaces."{workspace}".flows.ralph.envs]\nbox = "docker@local/srv"\n',
        encoding="utf-8",
    )
    written = at.read_text(encoding="utf-8")

    listed = _call(client, "accounts.list")["backends"]
    assert "my-agent" in {one["cli"] for one in listed}
    _call(client, "settings.get", workspace=workspace)
    _call(client, "nous.list")
    _call(client, "runtimes.list")
    assert at.read_text(encoding="utf-8") == written

    # What may change something writes the file fixed.
    _call(client, "settings.set", workspace=workspace, details=True)
    fixed = _file()
    assert fixed["clis"]["my-agent"]["hosts"] == ["api.mine"]
    assert fixed["workspaces"][workspace]["flows"]["ralph"]["envs"] == {
        "box": "docker/srv"
    }


def test_settings_are_written_read_back_and_never_echo_a_secret(
    client: Peer, tmp_path: Path
) -> None:
    workspace = str(tmp_path)
    turn = {"urls": ["turn:t.lab:3478"], "username": "me", "credential": _TURN}

    said = _call(
        client,
        "settings.set",
        workspace=workspace,
        details=True,
        reports=False,
        backup={"targets": [{"name": "t", "url": "https://me:pw@x.lab/e.git"}]},
        listen=["tcp://127.0.0.1:0", "p2p"],
        ice_servers=[turn],
        idem="once",
    )

    file = _file()
    assert (file["details"], file["enable_sentry"]) == (True, False)
    assert file["listen"] == ["tcp://127.0.0.1:0", "p2p"]
    assert file["ice_servers"] == [turn]
    assert file["backup"]["targets"][0]["url"] == "https://me:pw@x.lab/e.git"
    assert said["ice_servers"] == [turn | {"credential": True}]
    assert said["backup"]["targets"][0]["url"] == "https://***@x.lab/e.git"
    assert _call(client, "settings.get", workspace=workspace) == said
    shown = json.dumps(said)
    assert [one for one in (_TURN, "pw@") if one in shown] == []

    # Sent back as it was shown, a credential is the one written.
    _call(client, "settings.set", workspace=workspace, ice_servers=said["ice_servers"])
    assert _file()["ice_servers"] == [turn]
    assert _refused(client, 400, "settings.set", listen=["unix:/x"]) == (
        "unix:/x is not a listener."
    )
    assert _refused(client, 400, "settings.set", workspace="here") == (
        "Say the workspace as a whole path, not here."
    )
    _refused(client, -32602, "settings.set", details="yes")
    assert _call(client, "settings.forget", workspace=workspace)["forgot"] is False
    _call(client, "settings.set", workspace=workspace, listen=[])
    assert _file()["listen"] == []


def test_a_flow_given_by_where_it_is_is_set_up_by_its_key_and_never_loaded(
    client: Peer, tmp_path: Path
) -> None:
    workspace = str(tmp_path)
    # Nothing at either: what is kept is found by the key, and no flow is found or loaded.
    mine, theirs = "./flows/review.py:main", "git+https://example.org/flows#review"
    empty: dict[str, Any] = {
        "agents": {},
        "envs": {},
        "params": {},
        "budget": {},
        "profile_flow": False,
        "profile_environment": False,
        "backup": None,
    }
    read = _call(client, "settings.get", workspace=workspace, flow=mine)
    assert read["remembered"] == empty

    said = _call(
        client,
        "settings.set",
        workspace=workspace,
        flow=mine,
        remembered={
            # A word no harness answers to is a virtual nous by name, written down or not.
            "agents": {"coder": "claude/opus", "reviewer": "smart"},
            "budget": {"duration": "PT1H"},
            "profile_flow": True,
            "backup": ["lab", "lab"],
        },
    )
    assert said["flow"] == mine
    assert said["remembered"] == empty | {
        "agents": {"coder": "claude/opus:auto", "reviewer": "smart"},
        "budget": {"duration": "PT1H", "graceful": True},
        "profile_flow": True,
        "backup": ["lab"],
    }
    # Left out, a field keeps what is written; empty or false, it is cleared.
    _call(
        client,
        "settings.set",
        workspace=workspace,
        flow=mine,
        remembered={"agents": {"coder": "codex/gpt-5:high"}, "budget": {}},
    )
    kept = _call(client, "settings.get", workspace=workspace, flow=mine)["remembered"]
    assert kept == empty | {
        "agents": {"coder": "codex/gpt-5:high"},
        "profile_flow": True,
        "backup": ["lab"],
    }
    _call(
        client,
        "settings.set",
        workspace=workspace,
        flow=theirs,
        remembered={"agents": {}},
    )
    assert _call(client, "settings.get", workspace=workspace)["flows"] == sorted(
        (mine, theirs)
    )

    # A flow offered by its name is set up with `flows.setup`, which knows what it
    # declares; and a request refused writes nothing of anything it carries, not even the
    # mending a CLI added by hand the way an older release wrote one has coming.
    from hmz.daemon._internal import settings as kept

    kept.changes(
        lambda held: held.update(
            clis={"other": {"command": ["x"], "host": "example.org"}}
        )
    )
    before = _file()
    wrongs: list[dict[str, Any]] = [
        {"flow": "goal", "remembered": {"agents": {}}},
        {"flow": " ", "remembered": {"agents": {}}},
        {"flow": mine},
        {"flow": mine, "remembered": {"agents": {"coder": "claude"}}},
        {"flow": mine, "remembered": {"agents": {"coder": "bad cli/opus"}}},
        {"flow": mine, "remembered": {"agents": {"coder": "claude@a b/opus"}}},
        {"flow": mine, "remembered": {"agents": {}, "budget": {"cost": False}}},
        {
            "flow": mine,
            "remembered": {"agents": {}, "budget": {"duration": "01:00:00"}},
        },
        {"flow": mine, "remembered": {"agents": {}, "budget": {"cost": -1}}},
        {"flow": mine, "remembered": {"agents": {}, "backup": ["two words"]}},
        {"flow": mine, "remembered": {"envs": {}}},
    ]
    for wrong in wrongs:
        _refused(
            client, 400, "settings.set", workspace=workspace, details=True, **wrong
        )
    assert _file() == before
    _refused(client, 400, "settings.get", flow=mine)


def test_a_harness_named_alone_is_no_agent_of_a_flows_setup(
    client: Peer, tmp_path: Path
) -> None:
    from hmz.runtime.kept import Runs
    from hmz.runtime.settings import Settings

    workspace = str(tmp_path)
    # Written by hand: a word that is a harness's name, so no virtual nous.
    Settings(tmp_path).remember("./review.py", {"coder": Runs("claude")})

    # Read back as no agent, and refused as one before anything is written.
    read = _call(client, "settings.get", workspace=workspace, flow="./review.py")
    assert read["remembered"]["agents"] == {}
    before = _file()
    _refused(
        client,
        400,
        "settings.set",
        workspace=workspace,
        flow="./review.py",
        remembered={"agents": {"coder": "claude"}},
    )
    assert _file() == before


def test_accounts_are_made_corrected_and_removed_without_their_values(
    client: Peer,
) -> None:
    backends = _conforms("accounts.list", _call(client, "accounts.list"))["backends"]
    claude = next(one for one in backends if one["cli"] == "claude")
    way = next(one for one in claude["ways"] if not one["terminal"] and one["asks"])
    asks = {one["env"]: _KEY for one in way["asks"] if not one["fixed"]}
    drafted = _conforms(
        "accounts.preview",
        _call(client, "accounts.preview", cli="claude", way=way["name"]),
    )

    made = _call(
        client,
        "accounts.create",
        cli="claude",
        name="work",
        way=way["name"],
        answers=asks,
    )

    assert _KEY not in json.dumps(_conforms("accounts.create", made))
    work = next(one for one in made["accounts"] if one["name"] == "work")
    # Where a draft could be copied is where the account made from it can.
    assert drafted["serves"] == work["serves"]
    assert drafted["serves"]
    by_hand = _call(
        client, "accounts.preview", cli="claude", way="env", names=sorted(work["sets"])
    )
    assert by_hand == drafted
    assert _call(client, "accounts.preview", cli="claude", way="env") == {"serves": []}
    _refused(client, 400, "accounts.preview", cli="claude", way="nothing")
    for name in [42, {"A": "1"}]:
        _refused(client, 400, "accounts.preview", cli="claude", way="env", names=[name])
    _refused(
        client,
        409,
        "accounts.create",
        cli="claude",
        name="work",
        way=way["name"],
        answers=asks,
    )
    corrected = _call(client, "accounts.correct", cli="claude", name="work", answers={})
    assert _KEY not in json.dumps(corrected)
    _refused(
        client,
        400,
        "accounts.correct",
        cli="claude",
        name="work",
        answers={"NOT_ASKED": "x"},
    )
    _refused(client, 404, "accounts.correct", cli="claude", name="nobody")
    _refused(client, 404, "accounts.models", cli="claude", name="nobody")
    _refused(client, 404, "accounts.copy", cli="claude", name="nobody", into="codex")
    copied = _call(client, "accounts.copy", cli="claude", name="work", into="claude")
    assert _KEY not in json.dumps(copied)
    removed = _call(client, "accounts.remove", cli="claude", name="work")
    assert ("claude", "work") not in {
        (o["cli"], o["name"]) for o in removed["accounts"]
    }
    _refused(client, 404, "accounts.remove", cli="claude", name="work")


def test_an_account_signed_in_at_a_terminal_is_made_and_its_command_handed_back(
    client: Peer,
) -> None:
    backends = _call(client, "accounts.list")["backends"]
    claude = next(one for one in backends if one["cli"] == "claude")
    login = next(one for one in claude["ways"] if one["terminal"] and not one["asks"])
    key = next(one for one in claude["ways"] if not one["terminal"] and one["asks"])

    said = _call(client, "accounts.login", cli="claude", name="sub", way=login["name"])

    assert set(said) == {"argv", "env", "cwd"}
    assert said["argv"]
    assert all(isinstance(one, str) for one in said["argv"])
    assert isinstance(said["env"], dict)
    assert "sub" in said["cwd"]
    listed = _call(client, "accounts.list")["accounts"]
    assert ("claude", "sub", login["name"]) in {
        (one["cli"], one["name"], one["way"]) for one in listed
    }
    # Signed in again: the same account, and the same command.
    again = _call(client, "accounts.login", cli="claude", name="sub", way=login["name"])
    assert again["argv"][:-1] == said["argv"][:-1]
    _refused(client, 400, "accounts.login", cli="claude", name="k", way=key["name"])
    _refused(client, 400, "accounts.login", cli="claude", name="", way=login["name"])
    _refused(client, 400, "accounts.login", cli="claude", name="x", way="nope")
    _refused(client, 400, "accounts.login", cli="claude", name="a b", way=login["name"])
    _call(
        client,
        "accounts.create",
        cli="claude",
        name="work",
        way=key["name"],
        answers={one["env"]: _KEY for one in key["asks"] if not one["fixed"]},
    )
    _refused(
        client, 409, "accounts.login", cli="claude", name="work", way=login["name"]
    )


def test_a_key_a_login_reads_off_stdin_is_never_on_its_command_line(
    client: Peer,
) -> None:
    backends = _call(client, "accounts.list")["backends"]
    codex = next(one for one in backends if one["cli"] == "codex")
    way = next(
        one
        for one in codex["ways"]
        if one["terminal"] and [ask["env"] for ask in one["asks"]] == ["OPENAI_API_KEY"]
    )

    said = _call(
        client,
        "accounts.login",
        cli="codex",
        name="keyed",
        way=way["name"],
        answers={"OPENAI_API_KEY": _KEY},
    )

    assert _KEY not in json.dumps(said["argv"])
    assert said["env"]["OPENAI_API_KEY"] == _KEY
    _refused(client, 400, "accounts.login", cli="codex", name="other", way=way["name"])


def test_nous_and_runtimes_are_written_into_the_settings_file(
    client: Peer, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = _call(client, "nous.list")
    assert listed["default"] in {one["name"] for one in listed["policies"]}
    assert "shuffle" in {one["name"] for one in listed["strategies"]}
    assert "*" in listed["faults"]
    # A scan asks every harness installed, and answers as the list does with who would not say.
    asked: list[tuple[str, str]] = []

    def asks(cli: str, provider: str = "", seconds: float = 0.0) -> tuple[()]:
        asked.append((cli, provider))
        if cli == "claude":
            raise OSError("claude is not signed in")
        return ()

    def installed(_: Hmz) -> dict[str, tuple[()]]:
        return {"claude": (), "codex": ()}

    with monkeypatch.context() as patched:
        patched.setattr(hmz.coganchor.models, "ask", asks)
        patched.setattr(Hmz, "installed", installed)
        scanned = _call(client, "nous.scan")
    assert sorted(asked) == [("claude", ""), ("codex", "")]
    assert scanned["failed"] == [
        {"cli": "claude", "account": "", "why": "claude is not signed in"}
    ]
    assert scanned["scanning"] is False
    written = _call(
        client, "nous.set", name="claude/opus", then=["codex/gpt"], tries=2, timeout=5
    )
    assert written["nous"][0]["then"]["nodes"][0]["use"] == "codex/gpt"
    assert "nous" in _file()
    graph = {
        "start": "p",
        "nodes": [
            {
                "id": "p",
                "balance": "round-robin",
                "among": [{"nous": "claude/opus", "weight": 2}, {"nous": "codex/gpt"}],
                "on": {"throttled": "q"},
            },
            {"id": "q", "use": "grok/g"},
        ],
    }
    made = _call(client, "nous.set", name="smart", graph=graph)
    assert [one["name"] for one in made["nous"]] == ["claude/opus", "smart"]
    _refused(client, 400, "nous.set", name="opus")
    _refused(client, 400, "nous.set", name="smart", graph={"start": "x", "nodes": []})
    _refused(client, 400, "nous.set", name="claude/opus", then=["smart", "claude/opus"])
    renamed = _call(client, "nous.rename", name="smart", to="clever")
    assert [one["name"] for one in renamed["nous"]] == ["claude/opus", "clever"]
    _refused(client, 400, "nous.rename", name="ghost", to="other")
    assert [
        one["name"] for one in _call(client, "nous.clear", name="clever")["nous"]
    ] == ["claude/opus"]
    assert _call(client, "nous.clear", name="claude/opus")["nous"] == []
    _refused(client, 404, "nous.clear", name="claude/opus")

    assert _call(client, "runtimes.list")["runtimes"] == []
    made = _call(
        client, "runtimes.set", driver="ssh", name="gpu", config={"host": "gpu.lab"}
    )
    assert made["runtimes"][0]["config"]["host"] == "gpu.lab"
    # Written as it was given, which the ssh driver's Config read.
    assert made["runtimes"][0]["config"] == {"host": "gpu.lab"}
    assert _file()["machines"]["ssh"]["gpu"]["host"] == "gpu.lab"
    _refused(
        client, 400, "runtimes.set", driver="ssh", name="gpu", config={"name": "x"}
    )
    _refused(
        client, 409, "runtimes.set", driver="ssh", name="gpu", config={"host": "h"}
    )
    # What the driver's Config does not take is refused in its own words.
    _refused(
        client, 400, "runtimes.set", driver="ssh", name="bad", config={"port": "x"}
    )
    _refused(client, 400, "runtimes.set", driver="nope", name="x", config={})
    described = {
        one["id"]: one for one in _call(client, "runtimes.drivers")["env_drivers"]
    }
    assert {"ssh", "docker", "swarm", "apple-container", "slurm"} <= set(described)
    assert "local" not in described
    assert described["ssh"]["discovers"] is True
    assert described["ssh"]["source"] == "builtin"
    assert "host" in described["ssh"]["schema"]["properties"]
    # Section 7.5.7 of daemon/daemon.md: a fallback is `<driver>:<name>`, of any driver, and a
    # bare name is refused.
    _refused(
        client,
        400,
        "runtimes.set",
        driver="ssh",
        name="spare",
        config={"host": "spare.lab"},
        fallback=["gpu"],
    )
    fell = _call(
        client,
        "runtimes.set",
        driver="ssh",
        name="spare",
        config={"host": "spare.lab"},
        workdir="/srv/x",
        fallback=["ssh:gpu", "docker:box"],
    )
    spare = next(one for one in fell["runtimes"] if one["name"] == "spare")
    assert spare["fallback"] == ["ssh:gpu", "docker:box"]
    assert spare["workdir"] == "/srv/x"
    assert _file()["machines"]["ssh"]["spare"]["workdir"] == "/srv/x"
    _call(client, "runtimes.remove", driver="ssh", name="spare")
    _refused(client, 404, "runtimes.check", driver="ssh", name="nowhere")
    assert _call(client, "runtimes.remove", driver="ssh", name="gpu")["runtimes"] == []
    _refused(client, 404, "runtimes.remove", driver="ssh", name="gpu")


def test_whether_epics_are_listed_machine_wide_is_the_machines_to_remember(
    client: Peer, tmp_path: Path
) -> None:
    here, there = tmp_path / "here", tmp_path / "there"
    for one in (here, there):
        one.mkdir()

    assert _call(client, "settings.get", workspace=str(here))["every_epic"] is False
    said = _call(client, "settings.set", workspace=str(here), every_epic=True)

    assert said["every_epic"] is True
    assert _file()["every_epic"] is True
    # The machine's rather than a workspace's: read the same from anywhere.
    assert _call(client, "settings.get", workspace=str(there))["every_epic"] is True
    assert _call(client, "settings.get")["every_epic"] is True
    _refused(client, -32602, "settings.set", workspace=str(here), every_epic="yes")
    assert _file()["every_epic"] is True
    _call(client, "settings.set", workspace=str(there), every_epic=False)
    assert _call(client, "settings.get", workspace=str(here))["every_epic"] is False


def test_a_runtime_described_and_not_saved_is_checked_and_left_unsaved(
    client: Peer, tmp_path: Path
) -> None:
    said = _call(
        client,
        "runtimes.check",
        driver="docker",
        name="probe",
        config={"endpoint": f"unix://{tmp_path / 'nobody.sock'}"},
    )

    assert said["reached"] is False
    assert said["said"]
    assert _call(client, "runtimes.list")["runtimes"] == []
    for described in ({"name": "other"}, {"endpoint": "nowhere"}):
        _refused(
            client,
            400,
            "runtimes.check",
            driver="docker",
            name="probe",
            config=described,
        )


def test_the_hosts_of_an_ssh_config_named_are_discovered_and_saved(
    client: Peer, tmp_path: Path
) -> None:
    config = tmp_path / "ssh_config"
    config.write_text("Host alpha\n  HostName alpha.lab\n  Port 2200\nHost beta\n")

    found = _call(client, "runtimes.discover", driver="ssh", source=str(config))

    assert [(one["name"], one["saved"]) for one in found["found"]] == [
        ("alpha", False),
        ("beta", False),
    ]
    alpha = found["found"][0]
    made = _call(
        client, "runtimes.set", driver="ssh", name="alpha", config=alpha["config"]
    )
    assert [
        (one["name"], one["config"]["alias"], one["config"]["config"])
        for one in made["runtimes"]
    ] == [("alpha", "alpha", str(config.resolve()))]
    found = _call(client, "runtimes.discover", driver="ssh", source=str(config))
    assert [one["saved"] for one in found["found"]] == [True, False]
    for gone in ("runtimes.hosts", "runtimes.import"):
        _refused(client, -32601, gone)


def test_a_nous_is_checked_as_it_would_be_written_and_nothing_is_written(
    client: Peer,
) -> None:
    _call(client, "nous.set", name="claude/opus", tries=1)
    written = _file()

    checked = _call(
        client,
        "nous.check",
        name="smart",
        graph=["claude-code/sonnet:auto", "codex/gpt"],
        then="claude/opus",
    )

    assert [one["name"] for one in checked["nous"]] == ["claude/opus", "smart"]
    smart = checked["nous"][1]
    assert smart["virtual"] is True
    assert [one["use"] for one in smart["graph"]["nodes"]] == [
        "claude/sonnet",
        "codex/gpt",
    ]
    assert smart["then"]["nodes"][0]["use"] == "claude/opus"
    assert set(checked) == set(_call(client, "nous.list"))
    assert _file() == written
    assert [one["name"] for one in _call(client, "nous.list")["nous"]] == [
        "claude/opus"
    ]
    # One that says nothing is answered gone, as writing it would take it away.
    assert _call(client, "nous.check", name="claude/opus")["nous"] == []


@pytest.mark.parametrize(
    "said",
    [
        {"name": "opus"},
        {"name": "claude/opus", "tries": -1},
        {"name": "claude/opus", "policy": "never"},
        {"name": "smart", "graph": {"start": "x", "nodes": []}},
        {"name": "claude/opus", "then": ["ghost"]},
        {"name": "claude/opus", "then": ["claude/opus"]},
        {"name": "smart", "graph": 7},
    ],
)
def test_a_nous_is_refused_by_the_check_as_the_write_refuses_it(
    client: Peer, said: dict[str, Any]
) -> None:
    why = _refused(client, 400, "nous.check", **said)

    assert _refused(client, 400, "nous.set", **said) == why
    assert _call(client, "nous.list")["nous"] == []
