"""`hmz.sdk._internal.reach.daemons`: daemons written down and reached over their routes."""

from __future__ import annotations

import copy
import socket
import sys
import threading
import time
import tomllib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar, cast

import pytest

import hmz.sdk
from hmz.sdk._internal.model import Refused
from hmz.sdk._internal.reach.daemons import (
    ASKING,
    FAILED,
    LOCAL,
    UP,
    Daemons,
    Dialing,
    Remotes,
    Unreached,
    carried,
    secret,
    secured,
)

if TYPE_CHECKING:
    from collections.abc import Callable

#: A secret, as a daemon's `hmz secret create` prints one.
_SECRET = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"


class _Secret:
    """`hmz.sdk._internal.trust.secrets.Secret` stood in for: any text but `bad` is one."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Secret) and other.text == self.text

    def __hash__(self) -> int:
        return hash(self.text)

    @classmethod
    def read(cls, text: str) -> _Secret:
        if text == "bad":
            raise ValueError("bad is not a secret.")
        return cls(text)


@pytest.fixture(autouse=True)
def trust(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """`trust.secrets`, `trust.psk` and `hmz.p2p` stood in for, each dial written down.

    `psk.dial` gives the pipe back secured as `("psk", pipe, secret, name)`, and `p2p.dial`
    gives `("p2p", secret, ice, timeout)` as its pipe.
    """
    import hmz
    import hmz.sdk._internal.trust as _hmz_trust

    told = SimpleNamespace(psk=[], p2p=[])
    secrets = ModuleType("hmz.sdk._internal.trust.secrets")
    vars(secrets)["Secret"] = _Secret
    psk = ModuleType("hmz.sdk._internal.trust.psk")

    def secures(pipe: object, secret: object, name: str) -> object:
        told.psk.append((pipe, secret, name))
        return SimpleNamespace(secured=(pipe, secret, name), close=lambda: None)

    vars(psk)["dial"] = secures
    p2p = ModuleType("hmz.p2p")

    def meets(secret: object, ice: object, timeout: float) -> object:
        told.p2p.append((secret, ice, timeout))
        return SimpleNamespace(met=secret, close=lambda: None)

    vars(p2p)["dial"] = meets
    for name, module in (
        ("hmz.sdk._internal.trust.secrets", secrets),
        ("hmz.sdk._internal.trust.psk", psk),
        ("hmz.p2p", p2p),
    ):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(_hmz_trust, "secrets", secrets, raising=False)
    monkeypatch.setattr(_hmz_trust, "psk", psk, raising=False)
    monkeypatch.setattr(hmz, "p2p", p2p, raising=False)
    return told


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The settings file, as a dict that `read` and `changes` read and write."""
    from hmz.sdk._internal import settings

    file: dict[str, Any] = {"other": {"kept": True}}

    def changes(change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        working = copy.deepcopy(file)
        change(working)
        file.clear()
        file.update(working)
        return file

    monkeypatch.setattr(settings, "read", lambda: copy.deepcopy(file))
    monkeypatch.setattr(settings, "changes", changes)
    return file


@pytest.fixture
def config(monkeypatch: pytest.MonkeyPatch) -> None:
    """An ssh config naming `gpu` and `box.one`."""
    from hmz.sdk._internal.reach import sshconfig

    def aliases(*_: object) -> list[str]:
        return ["gpu", "box.one", "local"]

    monkeypatch.setattr(sshconfig, "aliases", aliases)


def test_a_daemon_is_written_replaced_only_when_asked_and_removed(
    held: dict[str, Any],
) -> None:
    daemons = Daemons()

    written = daemons.write("gpu", {"routes": ["ssh://gpu"]})
    with pytest.raises(FileExistsError):
        daemons.write("gpu", {"routes": ["unix:"]})
    daemons.write(
        "gpu",
        {"routes": ["tcp://gpu:41817", "p2p", "ssh://gpu"], "secret": _SECRET},
        replace=True,
    )

    assert written == {"name": "gpu", "routes": ["ssh://gpu"]}
    assert daemons.find("gpu") == daemons.all()[0]
    assert held["daemons"] == [
        {
            "name": "gpu",
            "routes": ["tcp://gpu:41817", "p2p", "ssh://gpu"],
            "secret": _SECRET,
        }
    ]
    assert held["other"] == {"kept": True}
    with pytest.raises(ValueError, match="Local is always there"):
        daemons.remove(LOCAL)
    with pytest.raises(LookupError):
        daemons.remove("nope")
    daemons.remove("gpu")
    assert daemons.all() == []


@pytest.mark.parametrize(
    ("name", "fields", "says"),
    [
        ("Local", {"routes": ["unix:"]}, "cannot be called"),
        ("..", {"routes": ["unix:"]}, "cannot be called"),
        ("gpu", {"routes": ["unix:"], "host": "a"}, "takes no host"),
        ("gpu", {"routes": ["unix:"], "id": "a" * 52}, "takes no id"),
        ("gpu", {"routes": ["tcp://gpu:1"], "secret": 7}, "Say secret"),
        ("gpu", {"routes": ["tcp://gpu:1"], "secret": "bad"}, "is not a secret"),
        ("gpu", {"routes": []}, "Say routes"),
        ("gpu", {"routes": "unix:"}, "Say routes"),
        ("gpu", {"routes": ["unix:", "gopher://x"]}, "is not a route"),
        ("gpu", {"routes": ["stdio:local"]}, "is not a route"),
    ],
)
def test_what_cannot_be_a_daemon_is_refused(
    held: dict[str, Any], name: str, fields: dict[str, Any], says: str
) -> None:
    with pytest.raises(ValueError, match=says):
        Daemons().write(name, fields)

    assert "daemons" not in held


def test_hosts_of_the_ssh_config_are_offered_and_brought_in_once(
    held: dict[str, Any], config: None
) -> None:
    daemons = Daemons()

    assert daemons.offered() == {
        "gpu": {"name": "gpu", "routes": ["ssh://gpu"]},
        "box.one": {"name": "box.one", "routes": ["ssh://box.one"]},
    }
    assert daemons.imported(["gpu", "gpu"]) == ["gpu"]
    assert list(daemons.offered()) == ["box.one"]
    with pytest.raises(LookupError):
        daemons.imported(["elsewhere"])
    with pytest.raises(ValueError, match="Say aliases"):
        daemons.imported([])


#: Entries that are none, each with how it came to be: what 0.2 and 0.3 wrote, and by hand.
_UNREAD: tuple[Any, ...] = (
    {"name": "cfg", "alias": "gpu", "host": "", "options": []},
    {
        "name": "typed",
        "host": "box",
        "port": 2222,
        "options": [["Compression", "yes"], ["ServerAliveInterval", "30"]],
    },
    {"name": "pinned", "id": "a" * 52, "routes": ["tcp://gpu:41817"]},
    {"name": "piped", "id": "", "routes": ["stdio:ssh://me@gpu:2222?identity=k"]},
    {"name": "far", "via": "easytier", "peers": ["tcp://node.example:11010"]},
    {"name": "mixed", "routes": ["unix:"], "host": "a"},
    {"name": "none", "routes": []},
    {"name": "local", "routes": ["unix:"]},
    {"name": "odd", "routes": ["unix:"], "secret": "bad"},
    {"routes": ["unix:"]},
    {"name": 7, "nested": {"deep": [{"on": True}, 1.5]}},
    "gpu",
)


def test_an_entry_that_is_none_is_not_read_and_stays_as_it_stands(
    held: dict[str, Any], config: None
) -> None:
    del config
    first = {"name": "first", "routes": ["unix:"]}
    last = {"name": "last", "routes": ["ssh://last"]}
    held["daemons"] = [_UNREAD[0], first, *_UNREAD[1:6], last, *_UNREAD[6:]]
    daemons = Daemons()
    assert daemons.all() == [first, last]

    # One added stands after all there is; one written over, where it stood.
    new = daemons.write("new", {"routes": ["p2p"], "secret": _SECRET})
    assert daemons.all() == [first, last, new]
    last = daemons.write("last", {"routes": ["ssh://other"]}, replace=True)
    kept = [_UNREAD[0], first, *_UNREAD[1:6], last, *_UNREAD[6:], new]
    assert held["daemons"] == kept

    # One brought in, and one taken away, leave the others.
    assert daemons.imported(["gpu"]) == ["gpu"]
    gpu = {"name": "gpu", "routes": ["ssh://gpu"]}
    assert held["daemons"] == [*kept, gpu]
    daemons.remove("first")
    assert held["daemons"] == [one for one in [*kept, gpu] if one != first]


def test_an_entry_that_is_none_holds_no_name(held: dict[str, Any]) -> None:
    """What is not listed can be neither removed nor in the way of one of its name."""
    held["daemons"] = [_UNREAD[1]]
    daemons = Daemons()

    with pytest.raises(LookupError):
        daemons.remove("typed")
    assert held["daemons"] == [_UNREAD[1]]
    typed = daemons.write("typed", {"routes": ["ssh://box:2222"]})

    assert daemons.all() == [typed]
    assert held["daemons"] == [_UNREAD[1], typed]
    daemons.remove("typed")
    assert held["daemons"] == [_UNREAD[1]]


def test_one_that_repeats_a_name_is_gone_at_the_next_write(
    held: dict[str, Any],
) -> None:
    box = {"name": "box", "routes": ["unix:"]}
    held["daemons"] = [box, {"name": "box", "routes": ["ssh://box"]}]
    daemons = Daemons()

    assert daemons.all() == [box]
    new = daemons.write("new", {"routes": ["unix:"]})
    assert held["daemons"] == [box, new]


def test_the_settings_file_keeps_every_key_of_an_entry_that_is_none() -> None:
    from hmz.sdk._internal import settings

    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(
        """\
[[daemons]]
name = "old"
host = "box"
port = 2222
options = [["Compression", "yes"]]

[[daemons]]
name = "box"
routes = ["ssh://box"]

[[daemons]]
name = "far"
routes = ["easytier:far"]
since = 2026-01-02T03:04:05Z
[daemons.peers]
"node.example" = { port = 11010, on = true }
""",
        encoding="utf-8",
    )
    was = tomllib.loads(at.read_text(encoding="utf-8"))["daemons"]

    new = Daemons().write("new", {"routes": ["unix:"]})

    assert tomllib.loads(at.read_text(encoding="utf-8"))["daemons"] == [*was, new]
    assert Daemons().all() == [was[1], new]


def test_local_stands_up_and_nothing_else_is_reached_unasked() -> None:
    remotes = Remotes()
    try:
        assert remotes.state(LOCAL)["state"] == UP
        assert remotes.state("gpu") == {"state": "idle", "detail": "", "version": ""}
    finally:
        remotes.close()


def test_an_answer_to_a_daemon_nobody_asked_about_does_nothing() -> None:
    remotes = Remotes()
    try:
        idle = {"state": "idle", "detail": "", "version": ""}
        assert remotes.answer("nobody", True) == idle
        assert remotes.answer("nobody", False) == idle
        assert remotes.answer(LOCAL, True)["state"] == UP
    finally:
        remotes.close()


@pytest.mark.parametrize("install", [False, True, None])
def test_what_is_done_where_no_hmz_is_found_is_said_as_remotes_are_made(
    monkeypatch: pytest.MonkeyPatch, install: bool | None
) -> None:
    made: list[tuple[Any, ...]] = []

    class Made:
        def __init__(self, version: str | None = None, **said: Any) -> None:
            made.append((version, said))

    monkeypatch.setattr("hmz.sdk._internal.reach.daemons.Remotes", Made)
    assert ASKING == "asking"
    assert isinstance(Daemons().remotes(install=install), hmz.sdk.Remotes)
    assert isinstance(Daemons().remotes(), hmz.sdk.Remotes)
    assert isinstance(Daemons().remotes(update=False, kind="tui"), hmz.sdk.Remotes)
    assert made == [
        (None, {"install": install, "replace": True, "kind": "sdk"}),
        (None, {"install": False, "replace": True, "kind": "sdk"}),
        (None, {"install": False, "replace": False, "kind": "tui"}),
    ]


def test_a_secret_typed_is_written_as_it_is_shown_and_one_that_is_none_refused() -> (
    None
):
    assert secret(_SECRET) == _SECRET
    with pytest.raises(ValueError, match="not a secret"):
        secret("bad")


class _Peer:
    """`hmz.sdk._internal.rpc.Peer` stood in for: each call answered as `ANSWERS` says."""

    ANSWERS: ClassVar[dict[str, Any]] = {}
    made: ClassVar[list[_Peer]] = []

    def __init__(self, pipe: object, serve: Any = None, **_: object) -> None:
        self.pipe, self.serve = pipe, serve
        self.calls: list[tuple[str, Any]] = []
        self.ended = threading.Event()
        self.told: list[Callable[[], None]] = []
        _Peer.made.append(self)

    @property
    def closed(self) -> bool:
        return self.ended.is_set()

    def closing(self, told: Callable[[], None]) -> None:
        self.told.append(told)

    def wait(self, timeout: float | None = None) -> bool:
        return self.ended.wait(timeout)

    def call(self, method: str, params: Any = None, **_: object) -> Any:
        self.calls.append((method, params))
        answer = _Peer.ANSWERS.get(method, {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self) -> None:
        self.ended.set()
        for one in self.told:
            one()


@pytest.fixture
def reached(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every route dialed, a session over each saying hello as a daemon of 9.9.9."""
    import hmz.sdk._internal.reach as _hmz_reach
    import hmz.sdk._internal.rpc as _hmz_rpc

    dialed: list[str] = []

    def dial(route: object, **_: object) -> object:
        dialed.append(str(route))
        return SimpleNamespace(route=str(route), close=lambda: None)

    def hello(*_: object, **__: object) -> dict[str, str]:
        return {"version": "9.9.9", "protocol": "4.0.0", "device": "local"}

    _Peer.ANSWERS, _Peer.made = {}, []
    monkeypatch.setattr(_hmz_reach, "dial", dial)
    monkeypatch.setattr(_hmz_rpc, "Peer", _Peer)
    monkeypatch.setattr(_hmz_rpc, "hello", hello)
    monkeypatch.setattr(socket, "gethostname", lambda: "here.example")
    return dialed


def _stands(remotes: Remotes, name: str, state: str) -> dict[str, str]:
    """How a daemon stands, once it stands so."""
    ending = time.monotonic() + 5
    while remotes.state(name)["state"] != state:
        assert time.monotonic() < ending, remotes.state(name)
        time.sleep(0.01)
    return remotes.state(name)


def test_a_daemon_is_reached_and_its_client_called(
    held: dict[str, Any], reached: list[str], trust: SimpleNamespace
) -> None:
    from hmz.sdk._internal.rpc import Closed, RpcError, Unsent

    Daemons().write("box", {"routes": ["unix:/run/box.sock"]})
    _Peer.ANSWERS = {
        "settings.set": {"btw": "x"},
        "epic.stop": RpcError(404, "There is no epic e1.", {"epic": "e1"}),
        "epic.start": RpcError(409, "this host has closed", {"lost": True}),
        "runs.get": Closed("gone"),
        "hosts.list": Unsent("gone"),
    }
    remotes = Remotes()
    try:
        client = remotes.client("box")
        assert remotes.state("box") == {"state": UP, "detail": "", "version": "9.9.9"}
        assert (client.version, client.protocol, client.device) == (
            "9.9.9",
            "4.0.0",
            "local",
        )
        assert not hasattr(client, "daemon_id")
        assert held["daemons"] == [{"name": "box", "routes": ["unix:/run/box.sock"]}]
        assert client.call("settings.set", {"btw": "x"}, idem="k") == {"btw": "x"}
        assert _Peer.made[0].calls[-1] == ("settings.set", {"btw": "x", "idem": "k"})
        with pytest.raises(Refused, match=r"There is no epic e1\.") as refused:
            client.call("epic.stop", {})
        assert getattr(refused.value, "code", None) == 404
        # Carried and lost on its way back, said apart from a refusal: it may have been
        # carried out.
        with pytest.raises(Refused, match="this host has closed") as lost:
            client.call("epic.start", {})
        assert lost.value.data == {"lost": True}
        with pytest.raises(Refused, match="the daemon went away") as lost:
            client.call("runs.get", {})
        assert (lost.value.code, lost.value.data) == (503, {"lost": True})
        # Never sent: refused, nothing of it carried out.
        with pytest.raises(Refused, match="the daemon went away") as unsent:
            client.call("hosts.list", {})
        assert unsent.value.data == {}

        heard: list[tuple[str, dict[str, Any]]] = []
        client.heard(lambda method, params: heard.append((method, params)))
        with pytest.raises(RuntimeError):
            client.heard(print)
        _Peer.made[0].serve(
            SimpleNamespace(id=None, method="epic.event", params={"a": 1})
        )
        ending = time.monotonic() + 5
        while not heard:
            assert time.monotonic() < ending
            time.sleep(0.01)
        assert heard == [("epic.event", {"a": 1})]
        client.close()
        # Never sent once it had closed: nothing of it was carried out.
        with pytest.raises(Refused, match="the daemon went away") as unsent:
            client.call("settings.get")
        assert unsent.value.data == {}
        # Another client of the same session goes on.
        assert remotes.client("box").call("settings.set") == {"btw": "x"}
        assert reached == ["unix:/run/box.sock"]
        # A trusted carrier takes no TLS.
        assert trust.psk == []
    finally:
        remotes.close()
    assert remotes.state("box")["state"] == "idle"
    assert _Peer.made[0].closed


@pytest.mark.usefixtures("held", "reached")
def test_a_daemon_is_reached_as_the_kind_of_client_asked_for_and_held_as_its_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hmz.sdk._internal.rpc as _hmz_rpc
    from hmz.sdk._internal.reach.daemons import Client

    class Mine(Client):
        """A client that does more than the plain one, as the SDK's does."""

    said: list[tuple[str, str]] = []

    def hello(_peer: object, name: str, kind: str, **_: object) -> dict[str, str]:
        said.append((name, kind))
        return {"version": "9.9.9", "device": "local"}

    monkeypatch.setattr(_hmz_rpc, "hello", hello)
    Daemons().write("box", {"routes": ["unix:/run/box.sock"]})
    remotes = Remotes(kind="cli")
    try:
        client = remotes.client("box", Mine)
        assert type(client) is Mine
        assert type(remotes.client("box")) is Client
        assert said == [("here", "cli")]
    finally:
        remotes.close()


def test_an_untrusted_route_is_opened_in_tls_keyed_by_the_daemon_s_secret(
    monkeypatch: pytest.MonkeyPatch,
    held: dict[str, Any],
    reached: list[str],
    trust: SimpleNamespace,
    tmp_path: Path,
) -> None:
    import io
    import json
    import subprocess

    from hmz.sdk._internal.reach import connector as connector_bin

    said = tmp_path / "said"
    said.write_bytes(b'{"hmz":"stdio/1"}\n')
    spawned: list[list[str]] = []
    sent: list[bytes] = []

    class _RecordingWriter(io.BytesIO):
        def write(self, b: Any) -> int:
            data = bytes(b)
            sent.append(data)
            return super().write(data)

    class _FakeProc:
        def __init__(self, argv: list[str], **_kw: Any) -> None:
            spawned.append(argv)
            self.stdin = _RecordingWriter()
            self.stdout = said.open("rb")
            self.stderr = io.BytesIO(b"")

        def poll(self) -> int | None:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

    monkeypatch.setattr(
        connector_bin, "found", lambda: Path("/usr/local/bin/hmz-connector")
    )
    monkeypatch.setattr(subprocess, "Popen", _FakeProc)

    held["ice_servers"] = [{"urls": "turn:t.example", "username": "u"}, "junk"]
    Daemons().write("lab", {"routes": ["p2p"], "secret": _SECRET})
    remotes = Remotes()
    try:
        remotes.client("lab")
    finally:
        remotes.close()
    assert reached == []
    assert spawned == [["/usr/local/bin/hmz-connector", "stdio", "--route", "p2p"]]
    assert json.loads(b"".join(sent).decode("utf-8")) == {"secret": _SECRET}
    assert trust.psk == []


@pytest.mark.usefixtures("held")
def test_an_untrusted_route_without_a_secret_is_refused_before_it_opens(
    reached: list[str], trust: SimpleNamespace
) -> None:
    Daemons().write("lab", {"routes": ["tcp://lab:41817"]})
    remotes = Remotes()
    try:
        with pytest.raises(
            Unreached,
            match=r"^tcp://lab:41817 needs the secret of the daemon it reaches\.$",
        ):
            remotes.client("lab")
    finally:
        remotes.close()
    assert reached == []
    assert trust.psk == []


@pytest.mark.usefixtures("held")
def test_a_route_is_secured_for_whoever_splices_it(
    reached: list[str], trust: SimpleNamespace
) -> None:
    pipe: Any = secured("tcp://lab:41817", _SECRET)
    assert reached == ["tcp://lab:41817"]
    assert pipe.secured[1:] == (_Secret(_SECRET), "tcp://lab:41817")
    assert cast("Any", secured("unix:/run/box.sock")).route == "unix:/run/box.sock"
    with pytest.raises(ValueError, match=r"^p2p needs the secret"):
        secured("p2p")
    assert len(trust.psk) == 1


@pytest.mark.usefixtures("held")
def test_a_route_dialed_for_a_page_is_secured_and_its_states_told(
    reached: list[str], trust: SimpleNamespace
) -> None:
    from hmz.sdk._internal.reach import Route

    told: list[tuple[str, str]] = []
    dialing = Dialing(
        Route.parse("tcp://lab:41817"),
        _SECRET,
        lambda state, detail: told.append((state, detail)),
    )
    pipe: Any
    pipe, note = dialing.opens()
    dialing.close()
    assert (pipe.secured[1:], note) == ((_Secret(_SECRET), "tcp://lab:41817"), "")
    assert told == [("connecting", "")]
    assert reached == ["tcp://lab:41817"]


def test_a_daemon_not_reached_fails_saying_why_and_waits_longer_each_time(
    held: dict[str, Any], reached: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import hmz.sdk._internal.reach as _hmz_reach

    waits: list[float] = []

    class Backoff(_hmz_reach.Backoff):
        def next(self) -> float:
            waits.append(super().next())
            return 0.01

    def dial(route: object, **_: object) -> object:
        reached.append(str(route))
        raise ConnectionRefusedError(f"{route} refused")

    monkeypatch.setattr(_hmz_reach, "Backoff", Backoff)
    monkeypatch.setattr(_hmz_reach, "dial", dial)
    Daemons().write(
        "box", {"routes": ["tcp://box:1", "tcp://box:2"], "secret": _SECRET}
    )
    remotes = Remotes()
    try:
        remotes.connect("box")
        ending = time.monotonic() + 5
        while len(waits) < 3:
            assert time.monotonic() < ending
            time.sleep(0.01)
        assert remotes.state("box")["state"] in (FAILED, "connecting")
        assert waits[:3] == [1.0, 2.0, 4.0]
        with pytest.raises(Unreached, match=r"tcp://box:\d refused") as unreached:
            remotes.client("box")
        assert unreached.value.seen["state"] == FAILED
    finally:
        remotes.close()


def test_a_daemon_connected_to_and_asked_for_at_once_is_reached_once(
    held: dict[str, Any], reached: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked for again while it is reached the first time: it has not moved since."""
    from hmz.sdk._internal import settings

    reaching = threading.Event()

    def reads(*_: object, **__: object) -> dict[str, Any]:
        """The settings, which what reaches it does not get to read before it is let."""
        if threading.current_thread() is not threading.main_thread():
            reaching.wait(5)
        return copy.deepcopy(held)

    monkeypatch.setattr(settings, "read", reads)
    Daemons().write("box", {"routes": ["unix:/run/box.sock"]})
    remotes = Remotes()
    try:
        # Being reached from the first, whatever has been done of it.
        assert remotes.connect("box")["state"] == "connecting"
        assert remotes.connect("box")["state"] == "connecting"
        reaching.set()
        remotes.client("box")
        # Longer than its session is looked at for whether to be reached again.
        time.sleep(0.6)
        assert [one.closed for one in _Peer.made] == [False]
        assert reached == ["unix:/run/box.sock"]
    finally:
        reaching.set()
        remotes.close()


def test_a_daemon_that_failed_and_is_connected_to_again_is_connecting(
    held: dict[str, Any], reached: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import hmz.sdk._internal.reach as _hmz_reach

    good = _hmz_reach.dial

    def refused(*_: object, **__: object) -> object:
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(_hmz_reach, "dial", refused)
    Daemons().write("box", {"routes": ["unix:/run/box.sock"]})
    remotes = Remotes()
    try:
        remotes.connect("box")
        _stands(remotes, "box", FAILED)
        monkeypatch.setattr(_hmz_reach, "dial", good)
        assert remotes.connect("box")["state"] != FAILED
        # Not how it failed before it was asked for again.
        assert remotes.client("box").version == "9.9.9"
    finally:
        remotes.close()


def _untold(state: str, detail: str) -> None:
    """Told how a route stands, and does nothing of it."""


def test_a_route_let_go_of_before_it_opens_starts_nothing(reached: list[str]) -> None:
    from hmz.sdk._internal.reach import Route

    dialing = Dialing(Route.parse("unix:"), "", _untold)
    dialing.close()
    with pytest.raises(Exception, match=r"Closed\."):
        dialing.opens()
    assert reached == []


def test_a_dialed_route_waits_for_a_daemon_that_is_going(
    reached: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One going still holds the machine: started again until it has let go."""
    import hmz.sdk._internal.reach as _hmz_reach
    from hmz.sdk._internal.reach import Route, local

    tried: list[float] = []

    def start(seconds: float = 0) -> None:
        tried.append(seconds)
        if len(tried) < 3:
            raise OSError("another daemon holds this machine")

    def dial(route: object, *, start: Callable[[], object], **_: object) -> object:
        start()
        return SimpleNamespace(route=str(route), close=lambda: None)

    monkeypatch.setattr(local, "start", start)
    monkeypatch.setattr(_hmz_reach, "dial", dial)
    dialing = Dialing(Route.parse("unix:"), "", _untold)
    dialing.opens()
    dialing.close()
    assert len(tried) == 3


def _graph(*names: str) -> dict[str, Any]:
    """A graph as `nous.list` shows one: a node using each nous named."""
    return {
        "start": "n0",
        "nodes": [
            {"id": f"n{at}", "use": name, "among": [], "spread": 1, "on": {}}
            for at, name in enumerate(names)
        ],
    }


def test_a_batch_carries_the_pages_asked_for_as_settings_calls() -> None:
    target = {
        "name": "lab",
        "url": "https://example.com/epics.git",
        "branch": "main",
        "policies": ["manual"],
        "every": 30,
    }
    settings = {
        "details": True,
        "reports": False,
        "backup": {"targets": [target], "defaults": ["lab"]},
    }
    # Listed first, but naming `smart` in its `then`, and `pool` among a node's: after both.
    concrete = {
        "name": "claude/a",
        "virtual": False,
        "tries": 2,
        "policy": "p",
        "timeout": 5,
        "graph": None,
        "then": {
            "start": "n0",
            "nodes": [
                *_graph("smart")["nodes"],
                {"id": "n1", "use": "", "among": [{"nous": "pool", "weight": 1}]},
            ],
        },
    }
    smart = {
        "name": "smart",
        "virtual": True,
        "tries": 0,
        "policy": "q",
        "timeout": 0,
        "graph": _graph("codex/b"),
        "then": None,
    }
    pool = smart | {"name": "pool", "graph": _graph("codex/c")}
    nous = {"nous": [concrete, smart, pool], "default": "claude/a"}
    machines: dict[str, Any] = {
        "local": {},
        "machines": [
            {
                "driver": "ssh",
                "name": "gpu",
                "config": {"host": "g", "made": "typed"},
                "workdir": "/w",
                "fallback": ["docker:box"],
                "auto": True,
            }
        ],
    }

    sent = carried(
        ("general", "nous", "machines", "backup"),
        settings=settings,
        nous=nous,
        machines=machines,
    )

    def written(one: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in one.items() if key != "virtual"}

    assert sent == [
        ("settings.set", {"details": True, "reports": False}),
        ("nous.set", written(smart)),
        ("nous.set", written(pool)),
        ("nous.set", written(concrete)),
        (
            "machines.set",
            {
                "driver": "ssh",
                "name": "gpu",
                "config": {"host": "g", "made": "typed"},
                "workdir": "/w",
                "fallback": ["docker:box"],
                "auto": True,
                "replace": True,
            },
        ),
        ("settings.set", {"backup": {"targets": [target], "defaults": ["lab"]}}),
    ]
    assert (
        carried(["general"], settings=settings, nous=nous, machines=machines)
        == sent[:1]
    )


def test_a_batch_carries_no_reports_where_none_were_ever_answered() -> None:
    settings = {"details": False, "reports": None}

    assert carried(["general"], settings=settings, nous={}, machines={}) == [
        ("settings.set", {"details": False})
    ]


def test_a_daemon_that_closes_before_it_says_hello_is_a_reset_not_a_refusal() -> None:
    from hmz.sdk._internal.reach.daemons import Client
    from hmz.sdk._internal.rpc.pipe import SocketPipe

    ours, theirs = socket.socketpair()
    theirs.close()

    with pytest.raises(ConnectionResetError, match="closed before it said hello"):
        Client.over(SocketPipe(ours, trusted=True))
