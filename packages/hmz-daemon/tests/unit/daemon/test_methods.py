"""`hmz.daemon.methods`: calls, envs, hello and secrets."""

from __future__ import annotations

import contextlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast
from unittest import mock

import pytest

from hmz import where
from hmz.daemon.methods import ENV, EPIC, families, methods, slot, workspace
from hmz.rpc import RpcError

if TYPE_CHECKING:
    from collections.abc import Generator

    from hmz.daemon.routing import Router
    from hmz.rpc import Call, Handler

ROOT = Path(__file__).resolve().parents[5]


def test_a_workspace_is_a_whole_path_with_every_link_followed(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")

    assert workspace(str(tmp_path / "link")) == where.workspace(tmp_path / "real")


def test_a_workspace_that_is_not_a_whole_path_is_refused_400() -> None:
    with pytest.raises(RpcError) as refused:
        workspace("here")
    assert (refused.value.code, refused.value.message) == (
        400,
        "Say the workspace as a whole path, not here.",
    )


def test_a_workspace_naming_no_directory_is_refused_404(tmp_path: Path) -> None:
    with pytest.raises(RpcError) as refused:
        workspace(str(tmp_path / "nowhere"))
    assert refused.value.code == 404
    assert refused.value.message == f"There is no directory {tmp_path / 'nowhere'}."


def test_a_workspace_looked_up_need_not_be_there_any_more(tmp_path: Path) -> None:
    # A host already held is found by its workspace after the directory was removed.
    gone = tmp_path / "nowhere"

    assert workspace(str(gone), made=True) == where.workspace(gone)
    with pytest.raises(RpcError) as refused:
        workspace("here", made=True)
    assert refused.value.code == 400


@pytest.mark.parametrize("said", [None, "", "chat:0a", "exec:1"])
def test_a_slot_is_one_of_the_workspaces_hosts(said: str | None) -> None:
    assert slot(said) == (said or "")


def test_a_new_slot_is_named_by_its_kind_alone_where_one_may_be() -> None:
    assert slot("chat:", new=True) == "chat:"
    with pytest.raises(RpcError, match=r"chat: is not a slot\."):
        slot("chat:")


@pytest.mark.parametrize("said", ["flow", "chat:XY", 3])
def test_anything_else_is_refused_400(said: object) -> None:
    with pytest.raises(RpcError) as refused:
        slot(said)
    assert (refused.value.code, refused.value.message) == (
        400,
        f"{said} is not a slot.",
    )


def test_every_call_to_an_epic_is_served() -> None:
    assert set(EPIC) == {
        "start",
        "say",
        "unsay",
        "answer",
        "face",
        "stop",
        "force",
        "afk",
        "claim",
        "release",
        "board",
        "aside",
        "unaside",
        "status",
        "detach",
        "quit",
    }


def test_each_family_names_its_methods(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hmz.daemon.api

    (tmp_path / "families_u.py").write_text('METHODS = {"settings.get": dict}\n')
    (tmp_path / "broken.py").write_text("raise ImportError('nothing here')\n")
    monkeypatch.setattr(hmz.daemon.api, "__path__", [str(tmp_path)])

    assert families() == {"settings.get": dict}


class _Hosted:
    """A host that answers every call as told, and keeps what it was asked."""

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.asked: list[tuple[str, dict[str, Any]]] = []

    def ask(self, client: str, said: dict[str, Any]) -> dict[str, Any]:
        self.asked.append((client, said))
        return self.answer


class _Sub:
    def __init__(self, hosted: _Hosted) -> None:
        self.hosted = hosted
        self.client = "c1"
        self.gone = False
        self.session: _Session | None = None


class _Session:
    def __init__(self, sub: _Sub, *, trusted: bool) -> None:
        self.trusted = trusted
        self.lock = threading.Lock()
        self.subs = {"s1": sub}
        sub.session = self


class _Router:
    #: The turns the other hosts have open, and every rewind they were held for.
    open: tuple[dict[str, str], ...] = ()

    def __init__(self, session: _Session) -> None:
        self._session = session
        self.rewinds: list[tuple[object, str]] = []

    @property
    def hosts(self) -> _Router:
        return self

    @contextlib.contextmanager
    def rewinding(self, by: object, env: str) -> Generator[list[dict[str, str]]]:
        self.rewinds.append((by, env))
        yield list(self.open)

    def session(self, call: object) -> _Session:
        del call
        return self._session


def _served(
    *, trusted: bool = True, answer: dict[str, Any] | None = None
) -> tuple[dict[str, Handler], _Hosted]:
    hosted = _Hosted({"ok": True} if answer is None else answer)
    router = _Router(_Session(_Sub(hosted), trusted=trusted))
    return methods(cast("Router", router), {}), hosted


def _call(method: str, sub: str = "s1", **params: object) -> Call:
    return cast("Call", SimpleNamespace(method=method, params={"sub": sub, **params}))


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """The settings file, as the daemon reads it: empty until a test fills it."""
    from hmz import settings

    file: dict[str, object] = {}
    monkeypatch.setattr(settings, "read", lambda: file)
    return file


def test_every_call_to_an_environment_of_the_document_is_served() -> None:
    document = json.loads(
        (ROOT / "protocol" / "daemon" / "openrpc.json").read_text("utf-8")
    )
    listed = {
        str(m["name"]) for m in document["methods"] if m["name"].startswith("env.")
    }
    served, _ = _served()

    assert {f"env.{one}" for one in ENV} == listed
    assert listed <= set(served)


@pytest.mark.parametrize("one", ENV)
def test_a_call_to_an_environment_asks_the_host_by_its_whole_name(one: str) -> None:
    served, hosted = _served(answer={"ok": True, "etag": "e"})

    answered = served[f"env.{one}"](
        _call(f"env.{one}", env="1:work", idem="k", path="a")
    )

    assert answered == {"etag": "e"}
    # A rewind says beside it what the other hosts have open.
    beside: dict[str, Any] = {"working": []} if one == "git.rewind" else {}
    assert hosted.asked == [
        ("c1", {"do": f"env.{one}", "env": "1:work", "path": "a", **beside})
    ]


def test_a_rewind_says_what_other_hosts_have_open_and_never_what_its_client_says() -> (
    None
):
    hosted = _Hosted({"ok": True})
    router = _Router(_Session(_Sub(hosted), trusted=True))
    router.open = ({"role": "coder", "workdir": "/w"},)
    served = methods(cast("Router", router), {})

    served["env.git.rewind"](_call("env.git.rewind", env="1:work", ref="a", working=[]))

    assert router.rewinds == [(hosted, "1:work")]
    ((_, said),) = hosted.asked
    assert said["working"] == [{"role": "coder", "workdir": "/w"}]


def test_a_refusal_of_the_host_is_answered_409_with_its_why() -> None:
    served, _ = _served(answer={"ok": False, "why": "There is no environment 9:x."})

    with pytest.raises(RpcError) as refused:
        served["env.read"](_call("env.read", env="9:x", path="a"))
    assert (refused.value.code, refused.value.message) == (
        409,
        "There is no environment 9:x.",
    )


def test_a_refusal_of_the_host_naming_its_code_is_answered_with_it_and_its_data() -> (
    None
):
    errors = [{"path": ["verdict"], "message": "pick one"}]
    served, hosted = _served(
        answer={
            "ok": False,
            "why": "the answer does not fit: pick one",
            "code": 400,
            "data": {"errors": errors},
        }
    )

    with pytest.raises(RpcError) as refused:
        served["epic.answer"](_call("epic.answer", question="q1", value={}, idem="k"))
    assert (refused.value.code, refused.value.message, refused.value.data) == (
        400,
        "the answer does not fit: pick one",
        {"errors": errors},
    )
    assert hosted.asked == [("c1", {"do": "answer", "question": "q1", "value": {}})]


def test_a_face_is_read_from_the_host() -> None:
    served, hosted = _served(answer={"ok": True, "html": "<p>hi</p>", "title": "Hi"})

    assert served["epic.face"](_call("epic.face", hash="ab")) == {
        "html": "<p>hi</p>",
        "title": "Hi",
    }
    assert hosted.asked == [("c1", {"do": "face", "hash": "ab"})]


def test_a_call_naming_no_subscription_is_refused_410() -> None:
    served, hosted = _served()

    with pytest.raises(RpcError) as refused:
        served["env.list"](_call("env.list", sub="s9", env="1:w", path="."))
    assert refused.value.code == 410
    assert hosted.asked == []


@pytest.mark.parametrize("one", ["env.term.open", "env.term.input"])
@pytest.mark.parametrize(
    "envs", [None, "on", {}, {"paired_terminals": "yes"}, {"paired_terminals": False}]
)
def test_a_paired_device_opens_no_terminal_unless_the_setting_lets_it(
    one: str, envs: object, held: dict[str, object]
) -> None:
    if envs is not None:
        held["envs"] = envs
    served, hosted = _served(trusted=False)

    with pytest.raises(RpcError) as refused:
        served[one](_call(one, env="1:w", term="t1", cols=80, rows=24, data=""))
    assert (refused.value.code, refused.value.message) == (
        409,
        "Terminals are off for sessions authenticated by a secret; turn on envs.paired_terminals.",
    )
    assert hosted.asked == []


def test_a_paired_device_naming_no_subscription_is_told_so_first(
    held: dict[str, object],
) -> None:
    del held
    served, _ = _served(trusted=False)

    with pytest.raises(RpcError) as refused:
        served["env.term.input"](_call("env.term.input", sub="s9", term="t1", data=""))
    assert refused.value.code == 410


def test_the_setting_lets_a_paired_device_open_a_terminal(
    held: dict[str, object],
) -> None:
    held["envs"] = {"paired_terminals": True}
    served, hosted = _served(trusted=False, answer={"ok": True, "term": "t1"})

    opened = served["env.term.open"](
        _call("env.term.open", env="1:w", cols=80, rows=24)
    )

    assert opened == {"term": "t1"}
    assert [said["do"] for _, said in hosted.asked] == ["env.term.open"]


def test_a_trusted_session_opens_terminals_without_the_setting(
    held: dict[str, object],
) -> None:
    del held
    served, hosted = _served(trusted=True)

    served["env.term.input"](_call("env.term.input", term="t1", data="bHM="))

    assert hosted.asked == [
        ("c1", {"do": "env.term.input", "term": "t1", "data": "bHM="})
    ]


@pytest.mark.parametrize(
    "one", [one for one in ENV if one not in ("term.open", "term.input")]
)
def test_a_paired_device_still_reaches_everything_else(
    one: str, held: dict[str, object]
) -> None:
    del held
    served, hosted = _served(trusted=False)

    served[f"env.{one}"](_call(f"env.{one}", env="1:w"))

    beside: dict[str, Any] = {"working": []} if one == "git.rewind" else {}
    assert hosted.asked == [("c1", {"do": f"env.{one}", "env": "1:w", **beside})]


class _Attaching:
    """A host whose session falls behind while it attaches: the sub ends before its client."""

    def __init__(self) -> None:
        self.workspace, self.slot = "/w", ""
        self.detached: list[str] = []

    def attach(self, sub: Any, **_: object) -> str:
        sub.end("too far behind; attach again")
        return "c9"

    def detach(self, client: str) -> None:
        self.detached.append(client)

    def forget(self, sub: object) -> None:
        del sub


class _Attacher:
    """A session an `epic.attach` is made on: what it is told."""

    def __init__(self) -> None:
        self.name, self.kind, self.reach = "ana", "web", None
        self.lock = threading.Lock()
        self.subs: dict[str, Any] = {}
        self.closed = False
        self.told: list[dict[str, Any]] = []

    def named(self) -> str:
        return "s1"

    def tell(self, method: str, params: dict[str, Any]) -> None:
        del method
        self.told.append(params)


def test_a_subscription_ended_as_it_attaches_lets_the_hosts_frontend_go(
    tmp_path: Path,
) -> None:
    hosted, session = _Attaching(), _Attacher()

    class _Hosts:
        def get(self, named: str, slotted: str) -> _Attaching:
            del named, slotted
            return hosted

        opened = get

    class _Routes:
        hosts = _Hosts()

        def session(self, call: object) -> _Attacher:
            del call
            return session

    served = methods(cast("Router", _Routes()), {})
    call = SimpleNamespace(
        method="epic.attach",
        params={"workspace": str(tmp_path)},
        answer=mock.Mock(),
    )

    served["epic.attach"](cast("Call", call))

    assert hosted.detached == ["c9"]
    assert session.told == [
        {
            "sub": "s1",
            "message": {"type": "gone", "why": "too far behind; attach again"},
        }
    ]


class _Store:
    """The daemon's secrets, as `hmz.trust.secrets.Secrets` keeps them, in memory."""

    def __init__(self, *names: str) -> None:
        self.made = dict.fromkeys(names, "aaaa-bbbb")
        self.done: list[tuple[str, str]] = []

    def list(self) -> list[dict[str, Any]]:
        return [
            {"name": one, "created": "2026-12-05T00:00:00Z", "used": None}
            for one in sorted(self.made)
        ]

    def _named(self, name: str, *, known: bool) -> None:
        from hmz.trust.secrets import NAME, BadNameError, TakenError, UnknownError

        if not NAME.fullmatch(name):
            raise BadNameError(name)
        if known and name not in self.made:
            raise UnknownError(name)
        if not known and name in self.made:
            raise TakenError(name)

    def generate(self, name: str) -> str:
        self._named(name, known=False)
        self.done.append(("generate", name))
        self.made[name] = "cccc-dddd"
        return self.made[name]

    def rotate(self, name: str) -> str:
        self._named(name, known=True)
        self.done.append(("rotate", name))
        self.made[name] = "eeee-ffff"
        return self.made[name]

    def revoke(self, name: str) -> None:
        self._named(name, known=True)
        self.done.append(("revoke", name))
        del self.made[name]


class _Saying:
    """A session that says hello, over a trusted carrier or under a secret's name."""

    def __init__(self, *, trusted: bool, device: str) -> None:
        self.trusted, self.device, self.reach = trusted, device, None
        self.name = self.kind = ""


def _secrets(
    store: _Store, *, trusted: bool = True
) -> tuple[dict[str, Handler], _Saying]:
    session = _Saying(trusted=trusted, device="local" if trusted else "laptop")

    def held(call: object) -> _Saying:
        del call
        return session

    router = SimpleNamespace(secrets=store, session=held)
    return methods(cast("Router", router), {}), session


def _named(method: str, **params: object) -> Call:
    return cast("Call", SimpleNamespace(method=method, params=params))


@pytest.mark.parametrize(("trusted", "device"), [(True, "local"), (False, "laptop")])
def test_hello_says_who_the_daemon_is_and_the_device_of_the_session(
    trusted: bool, device: str
) -> None:
    from hmz.rpc import PROTOCOL

    served, session = _secrets(_Store(), trusted=trusted)

    said = served["session.hello"](
        _named("session.hello", protocol=PROTOCOL, client={"name": "t", "kind": "cli"})
    )

    assert set(said) == {
        "version",
        "protocol",
        "machine",
        "wsl",
        "newer",
        "device",
        "daemon",
    }
    assert (said["protocol"], said["device"]) == (PROTOCOL, device)
    assert said["daemon"] == where.daemon_id()
    assert (session.name, session.kind) == ("t", "cli")


def test_secrets_are_listed_without_the_secrets_themselves() -> None:
    served, _ = _secrets(_Store("laptop"))

    assert served["secrets.list"](_named("secrets.list")) == [
        {"name": "laptop", "created": "2026-12-05T00:00:00Z", "used": None}
    ]


def test_a_secret_is_generated_rotated_and_revoked_by_name() -> None:
    store = _Store()
    served, _ = _secrets(store)

    assert served["secrets.generate"](_named("secrets.generate", name="phone")) == {
        "name": "phone",
        "secret": "cccc-dddd",
    }
    assert served["secrets.rotate"](_named("secrets.rotate", name="phone")) == {
        "name": "phone",
        "secret": "eeee-ffff",
    }
    assert served["secrets.revoke"](_named("secrets.revoke", name="phone")) == {}
    assert store.done == [
        ("generate", "phone"),
        ("rotate", "phone"),
        ("revoke", "phone"),
    ]


@pytest.mark.parametrize(
    ("method", "name", "code", "message"),
    [
        (
            "secrets.generate",
            "laptop",
            409,
            "There is already a secret laptop; rotate it instead.",
        ),
        ("secrets.rotate", "phone", 404, "There is no secret phone."),
        ("secrets.revoke", "phone", 404, "There is no secret phone."),
        ("secrets.generate", "Not one", 400, "Not one is not a secret name."),
        ("secrets.revoke", "-x", 400, "-x is not a secret name."),
        ("secrets.rotate", "x" * 33, 400, f"{'x' * 33} is not a secret name."),
    ],
)
def test_a_secret_call_is_refused_with_why(
    method: str, name: str, code: int, message: str
) -> None:
    store = _Store("laptop")
    served, _ = _secrets(store)

    with pytest.raises(RpcError) as refused:
        served[method](_named(method, name=name))
    assert (refused.value.code, refused.value.message) == (code, message)
    assert store.done == []


@pytest.mark.parametrize(
    "method",
    ["secrets.list", "secrets.generate", "secrets.rotate", "secrets.revoke"],
)
def test_secrets_are_managed_over_a_trusted_route_alone(method: str) -> None:
    store = _Store("laptop")
    served, _ = _secrets(store, trusted=False)

    with pytest.raises(RpcError) as refused:
        served[method](_named(method, name="laptop"))
    assert (refused.value.code, refused.value.message) == (
        403,
        "Secrets are managed over a trusted route.",
    )
    assert store.done == []


def test_a_named_start_is_refused_by_a_host_writing_its_epics_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hmz.places

    monkeypatch.setattr(hmz.places, "data", lambda: tmp_path / "ours")
    record = tmp_path / "host.json"
    record.write_text(json.dumps({"data": str(tmp_path / "theirs")}))
    reserved: list[str] = []

    class _Kept:
        """A runner adopted from a daemon of another store: its record says that store."""

        def __init__(self) -> None:
            self.workspace, self.slot, self.record = str(tmp_path), "", record
            self.detached: list[str] = []

        def attach(self, sub: Any, **_: object) -> str:
            del sub
            return "c9"

        def detach(self, client: str) -> None:
            self.detached.append(client)

        def forget(self, sub: object) -> None:
            del sub

    hosted, session = _Kept(), _Attacher()

    class _Hosts:
        def get(self, named: str, slotted: str) -> _Kept:
            del named, slotted
            return hosted

        opened = get

        def reserve(self, workspace: str, attempt: str, sub: object) -> None:
            del workspace, sub
            reserved.append(attempt)

    class _Routes:
        hosts = _Hosts()

        def session(self, call: object) -> _Attacher:
            del call
            return session

    call = SimpleNamespace(
        method="epic.attach",
        params={"workspace": str(tmp_path), "attempt": "abcdefgh"},
        answer=mock.Mock(),
    )

    with pytest.raises(RpcError) as refused:
        methods(cast("Router", _Routes()), {})["epic.attach"](cast("Call", call))

    # Its epic would be written where this daemon never reads: nothing reserved.
    assert (refused.value.code, reserved) == (409, [])
    assert "another store" in refused.value.message
