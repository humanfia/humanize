"""`hmz.daemon.hosts`: the hosts a daemon holds, and the epic subscriptions attached to them."""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from unittest import mock

import pytest

from hmz.daemon.hosts import Hosted, Hosts, Subscription, swept
from hmz.places import machine_path
from hmz.rpc import Closed, RpcError, Unsent

if TYPE_CHECKING:
    from hmz.rpc import Peer


class _Session:
    """A session as a subscription sees one: what it was told."""

    def __init__(self, reach: Any = None) -> None:
        self.name, self.kind = "ana", "tui"
        self.reach = reach
        self.lock = threading.Lock()
        self.subs: dict[str, Any] = {}
        self.told: list[dict[str, Any]] = []

    def tell(self, method: str, params: dict[str, Any]) -> None:
        assert method == "epic.event"
        self.told.append(params)


def _subscribed(hosted: Hosted | None = None) -> tuple[Subscription, _Session]:
    session = _Session()
    sub = Subscription(session, "s1", hosted or mock.Mock(), figures=False)  # pyright: ignore[reportArgumentType]
    session.subs["s1"] = sub
    return sub, session


def test_what_the_host_tells_waits_until_the_sub_is_answered() -> None:
    sub, session = _subscribed()
    sub.told({"type": "welcome"})
    assert session.told == []

    sub.opened()
    sub.told({"type": "live"})

    assert session.told == [
        {"sub": "s1", "message": {"type": "welcome"}},
        {"sub": "s1", "message": {"type": "live"}},
    ]


def test_gone_ends_the_subscription_and_nothing_follows_it() -> None:
    sub, session = _subscribed()
    sub.opened()
    sub.told({"type": "gone", "why": "let go"})
    sub.told({"type": "printed"})

    assert sub.gone
    assert session.subs == {}
    assert [one["message"]["type"] for one in session.told] == ["gone"]


def test_ending_a_subscription_says_why_and_lets_its_frontend_go() -> None:
    hosted = mock.Mock()
    sub, session = _subscribed(hosted)
    sub.client = "c4"
    sub.opened()

    sub.end("too far behind; attach again")
    sub.end("again")

    assert session.told == [
        {
            "sub": "s1",
            "message": {"type": "gone", "why": "too far behind; attach again"},
        }
    ]
    hosted.detach.assert_called_once_with("c4")


def test_a_subscription_whose_session_went_is_let_go_quietly() -> None:
    hosted = mock.Mock()
    sub, session = _subscribed(hosted)
    sub.client = "c4"

    sub.dropped()

    assert session.told == []
    hosted.detach.assert_called_once_with("c4")


def _hosted(peer: Any) -> Hosted:
    hosted = Hosted("/w", "")
    hosted.peer = peer
    hosted.said = {"pid": 3, "workspace": "/w", "started": "t", "slot": ""}
    hosted.said |= {"kind": "host", "protocol": "3.0.0"}
    return hosted


def test_a_hosts_message_goes_to_the_subscription_it_names() -> None:
    hosted = _hosted(mock.Mock(call=mock.Mock(return_value={"client": "c1"})))
    sub, session = _subscribed(hosted)

    assert hosted.attach(sub, replay=True, since=None) == "c1"
    sub.opened()
    hosted.told(
        mock.Mock(method="told", params={"tag": sub.tag, "message": {"type": "x"}})
    )
    hosted.told(
        mock.Mock(method="told", params={"tag": "else", "message": {"type": "y"}})
    )

    assert session.told == [{"sub": "s1", "message": {"type": "x"}}]


@pytest.mark.parametrize(
    ("failure", "code", "data"),
    [
        # Carried, and its link went before the answer: lost, and maybe done.
        (Closed("gone"), 409, {"lost": True}),
        # Closed before it was sent: refused, never carried out.
        (Unsent("gone"), 409, None),
        (
            RpcError(-32603, "Something went wrong here: this host has closed"),
            409,
            None,
        ),
    ],
)
def test_a_host_that_cannot_attach_is_refused_409_or_its_answer_lost(
    failure: Exception, code: int, data: dict[str, Any] | None
) -> None:
    hosted = _hosted(mock.Mock(call=mock.Mock(side_effect=failure)))
    sub, _ = _subscribed(hosted)

    with pytest.raises(RpcError) as refused:
        hosted.attach(sub, replay=True, since=None)

    said = refused.value
    assert (said.code, said.message, said.data) == (code, "this host has closed", data)


def test_an_env_call_is_asked_down_the_link_as_it_was_said() -> None:
    peer = mock.Mock(
        call=mock.Mock(return_value={"ok": False, "why": "no", "code": 404})
    )

    assert _hosted(peer).env({"do": "hosts.env.read"}) == {
        "ok": False,
        "why": "no",
        "code": 404,
    }
    peer.call.assert_called_once_with(
        "env", {"said": {"do": "hosts.env.read"}}, timeout=None
    )


def test_a_host_that_will_not_say_is_answered_for() -> None:
    hosted = _hosted(mock.Mock(call=mock.Mock(side_effect=TimeoutError)))

    assert hosted.status() == {
        "pid": 3,
        "workspace": "/w",
        "started": "t",
        "kind": "host",
        "protocol": "3.0.0",
        "slot": "",
        "attached": 0,
        "flows": [],
        "calls": [],
    }


def test_a_host_going_ends_every_subscription_on_it() -> None:
    hosted = _hosted(mock.Mock(call=mock.Mock(return_value={"client": "c1"})))
    sub, session = _subscribed(hosted)
    hosted.attach(sub, replay=True, since=None)
    sub.opened()

    hosted.went()

    assert session.told == [
        {"sub": "s1", "message": {"type": "gone", "why": "the host went away"}}
    ]


def test_no_host_is_held_before_one_is_opened() -> None:
    hosts = Hosts(mock.Mock())

    assert len(hosts) == 0
    assert hosts.listed() == []
    assert hosts.get("/w", "") is None


def test_an_ai_slot_of_no_conversation_is_refused_404() -> None:
    with pytest.raises(RpcError) as refused:
        Hosts(mock.Mock()).opened("/w", "ai:ab")
    assert (refused.value.code, refused.value.message) == (
        404,
        "There is no Ai-chan conversation ai:ab.",
    )


def test_an_epic_scoped_ai_chan_is_let_go_once_another_epic_starts() -> None:
    from hmz.daemon.reach import Reach

    session = _Session(Reach(1, "epic", "/w", "mine", "read-only"))
    sub = Subscription(session, "s1", mock.Mock(), figures=False)  # pyright: ignore[reportArgumentType]
    session.subs["s1"] = sub
    # Replayed before the sub is answered: the host's history is no epic starting.
    sub.told({"type": "run", "epic": "older"})
    sub.opened()
    sub.told({"type": "run", "epic": "mine"})
    assert not sub.gone
    sub.told({"type": "run", "epic": "theirs"})
    assert sub.gone
    assert session.told[-1]["message"] == {
        "type": "gone",
        "why": "out of Ai-chan's scope",
    }


def test_a_folderless_workspace_is_removed_once_nothing_is_left_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hmz.runtime.epic
    from hmz import where

    recorded: dict[str, list[str]] = {"epics": [], "chats": []}

    def epics(workspace: str) -> list[str]:
        del workspace
        return recorded["epics"]

    def chats(workspace: str) -> list[str]:
        del workspace
        return recorded["chats"]

    monkeypatch.setattr(hmz.runtime.epic, "epics", epics)
    monkeypatch.setattr(hmz.runtime.epic, "chats", chats)

    def made_for_none(at: str | Path) -> bool:
        return Path(at).parent.name == "nofolder"

    monkeypatch.setattr(where, "owned_folderless", made_for_none)
    mine, made = tmp_path / "mine", tmp_path / "nofolder" / "tmp1"
    mine.mkdir()
    made.mkdir(parents=True)
    (made / "notes.md").write_text("kept")

    # Somebody's folder is never touched.
    swept(str(mine), set())
    assert mine.is_dir()
    # Kept while a host stands in it, and while an epic or a chat of it is recorded.
    swept(str(made), {str(made)})
    recorded["epics"] = ["e1"]
    swept(str(made), set())
    recorded["epics"], recorded["chats"] = [], ["c1"]
    swept(str(made), set())
    assert (made / "notes.md").is_file()

    recorded["chats"] = []
    swept(str(made), set())
    assert not made.exists()
    # And one gone already is nothing to remove.
    swept(str(made), set())


def _hello(**said: Any) -> dict[str, Any]:
    return {
        "workspace": "/w",
        "slot": "",
        "pid": 7,
        "started": "t",
        "protocol": "4.0.0",
        **said,
    }


def test_a_runner_nobody_waits_for_is_held_as_it_says_hello(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz import where

    monkeypatch.setattr(where, "at", lambda: tmp_path)
    changed = mock.Mock()
    hosts = Hosts(changed)
    peer = mock.Mock(closed=False)

    hosted = hosts.hello(peer, _hello())

    assert hosts.get("/w", "") is hosted
    assert hosted.peer is peer
    assert hosted.listed == {"pid": 7, "workspace": "/w", "started": "t", "slot": ""}
    assert hosted.keys["kind"] == "host"
    assert hosted.record == where.hosted(tmp_path, "/w", "")
    assert hosts.ever
    changed.assert_called()


def test_a_runner_that_found_the_record_held_is_started_again_once_it_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz import where
    from hmz.daemon import hosts as hosting

    monkeypatch.setattr(where, "at", lambda: tmp_path)
    record = where.hosted(tmp_path, "/w", "")
    hosts = Hosts(mock.Mock())
    came = mock.sentinel.host
    holding = [False]
    started: list[bool] = []

    def detaches(*_: object) -> bool:
        started.append(True)
        if len(started) == 1:
            # Another holds the record as this one comes up, and lets it go straight after.
            return False
        holding[0] = True
        hosts._waiting[record].set_result(came)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        return True

    monkeypatch.setattr(hosting, "_detaches", detaches)

    def running(_record: Path) -> bool:
        return holding[0]

    monkeypatch.setattr(where, "running", running)

    assert hosts._starts("/w", "") is came  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    assert len(started) == 2


def test_a_second_runner_of_one_slot_is_refused_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz import where

    monkeypatch.setattr(where, "at", lambda: tmp_path)
    hosts = Hosts(mock.Mock())
    first = hosts.hello(mock.Mock(closed=False), _hello())

    with pytest.raises(RpcError) as refused:
        hosts.hello(mock.Mock(closed=False), _hello(pid=8))

    assert refused.value.code == 409
    assert hosts.get("/w", "") is first


HERE = {"driver": "local", "provider": "", "target": ""}


class _Runner:
    """The daemon's end of a runner's link: what it was told, and what it answers."""

    closed = False

    def __init__(
        self,
        *working: str,
        hold: Exception | None = None,
        status: dict[str, Any] | None = None,
    ) -> None:
        self.told: list[tuple[str, Any]] = []
        self.asked: list[str] = []
        self._working = [{"role": one, "workdir": "/w"} for one in working]
        self._hold = hold
        self._status = status

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self.told.append((method, params["hold"]))

    def call(
        self, method: str, params: dict[str, Any], *, timeout: float | None = None
    ) -> Any:
        del params, timeout
        self.asked.append(method)
        if method == "status":
            if self._status is None:
                raise TimeoutError
            return self._status
        if self._hold is not None:
            raise self._hold
        return {
            "env_on": {"ok": True, "on": HERE},
            "hold": {"working": self._working},
        }[method]


@pytest.fixture
def running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> set[Path]:
    """The records of the runners still running, none until a test says so."""
    from hmz import where
    from hmz.daemon import hosts as hosting

    said: set[Path] = set()
    for asked in ("at", "found"):
        monkeypatch.setattr(where, asked, lambda: tmp_path)
    monkeypatch.setattr(where, "running", said.__contains__)
    monkeypatch.setattr(hosting, "_ANSWERING", 0.3)
    return said


def _dials(hosts: Hosts, runner: _Runner, slot: str = "") -> Hosted:
    return hosts.hello(cast("Peer", runner), _hello(slot=slot))


def _recorded(at: Path, slot: str) -> Path:
    from hmz import where

    where.hosts(at)
    record = where.hosted(at, "/w", slot)
    record.write_text(json.dumps({"pid": 42, "workspace": "/w", "slot": slot}))
    return record


UNKNOWN = (
    "The host of /w (pid {}) does not answer, so whether a turn of its is open here is not "
    "known, and nothing is rewound."
)


@pytest.mark.usefixtures("running")
def test_every_other_host_holds_its_turns_while_one_rewinds() -> None:
    hosts = Hosts(mock.Mock())
    own, other, late = _Runner("own"), _Runner("coder"), _Runner()
    by = _dials(hosts, own)
    _dials(hosts, other, "chat:1")

    with hosts.rewinding(by, "1:x") as working:
        assert working == [{"role": "coder", "workdir": "/w"}]
        # One that dials meanwhile is told before anything can be asked of it.
        _dials(hosts, late, "exec:1")
        ((method, hold),) = late.told
        assert method == "hold"
        assert other.told == []

    assert (own.asked, other.asked, late.asked) == (["env_on"], ["hold"], [])
    assert other.told == [("unhold", hold)]
    assert late.told == [("hold", hold), ("unhold", hold)]
    # One whose link closed before it was told so is let go on as it dials again.
    after = _Runner()
    _dials(hosts, after, "exec:2")
    assert after.told == [("unhold", hold)]


@pytest.mark.parametrize("failure", [TimeoutError(), Closed("gone")])
def test_nothing_is_rewound_while_a_host_does_not_say_what_it_has_open(
    failure: Exception, tmp_path: Path, running: set[Path]
) -> None:
    hosts = Hosts(mock.Mock())
    by = _dials(hosts, _Runner())
    silent = _Runner(hold=failure)
    _dials(hosts, silent, "chat:1")
    # Its link may have closed, its runner still running.
    record = _recorded(tmp_path, "chat:1")
    running.add(record)

    with pytest.raises(RpcError) as refused, hosts.rewinding(by, "1:x"):
        pass

    pid = 7 if isinstance(failure, TimeoutError) else 42
    assert (refused.value.code, refused.value.message) == (409, UNKNOWN.format(pid))
    assert [method for method, _ in silent.told] == ["unhold"]
    # Once it has ended, it has nothing open.
    if isinstance(failure, Closed):
        running.clear()
        with hosts.rewinding(by, "1:x") as working:
            assert working == []


def test_a_runner_that_runs_and_has_not_dialled_is_waited_for(
    tmp_path: Path, running: set[Path]
) -> None:
    hosts = Hosts(mock.Mock())
    by = _dials(hosts, _Runner())
    running.add(_recorded(tmp_path, "chat:1"))

    with pytest.raises(RpcError) as refused, hosts.rewinding(by, "1:x"):
        pass
    assert refused.value.message == UNKNOWN.format(42)

    dialling = threading.Timer(0.1, _dials, args=(hosts, _Runner("coder"), "chat:1"))
    dialling.start()
    with hosts.rewinding(by, "1:x") as working:
        assert working == [{"role": "coder", "workdir": "/w"}]
    dialling.join()


def test_a_rewind_makes_no_directory_where_the_daemons_is_gone() -> None:
    hosts = Hosts(mock.Mock())
    by = _dials(hosts, _Runner("own"))
    shutil.rmtree(machine_path())

    with hosts.rewinding(by, "1:x") as working:
        assert working == []

    assert not machine_path().exists()


def test_a_host_that_said_it_went_is_not_waited_for_while_it_ends(
    tmp_path: Path, running: set[Path]
) -> None:
    hosts = Hosts(mock.Mock())
    by = _dials(hosts, _Runner())
    gone = _dials(hosts, _Runner("coder"), "chat:1")
    # As it backs its chat up, its link closed.
    running.add(_recorded(tmp_path, "chat:1"))
    gone.told(mock.Mock(method="went", params={"state": "idle"}))
    hosts.went(gone)

    with hosts.rewinding(by, "1:x") as working:
        assert working == []


@pytest.mark.parametrize(
    ("status", "why"),
    [
        ({"state": "idle"}, ""),
        ({"state": "running", "turn": "done"}, ""),
        ({"state": "running", "turn": "running"}, "runs an earlier release of hmz"),
        ({"state": "running"}, "runs an earlier release of hmz"),
        ({"state": "stopping"}, "runs an earlier release of hmz"),
        (None, "does not answer"),
    ],
)
@pytest.mark.usefixtures("running")
def test_a_host_of_an_earlier_release_may_have_a_turn_open_while_it_runs_something(
    status: dict[str, Any] | None, why: str
) -> None:
    hosts = Hosts(mock.Mock())
    by = _dials(hosts, _Runner())
    _dials(hosts, _Runner(hold=RpcError(-32603, "no such call"), status=status), "ai:1")

    if not why:
        with hosts.rewinding(by, "1:x") as working:
            assert working == []
        return
    with pytest.raises(RpcError, match=why), hosts.rewinding(by, "1:x"):
        pass


@pytest.mark.usefixtures("running")
def test_a_host_of_an_earlier_release_rewinds_only_while_nobody_else_works() -> None:
    hosts = Hosts(mock.Mock())
    by = _dials(hosts, _Runner(hold=RpcError(-32603, "no such call")))
    other = _Runner()
    _dials(hosts, other, "chat:1")
    with hosts.rewinding(by, "1:x") as working:
        assert working == []

    _dials(hosts, _Runner("coder"), "chat:2")
    with (
        pytest.raises(RpcError, match="cannot tell whether coder of another host"),
        hosts.rewinding(by, "1:x"),
    ):
        pass


@pytest.mark.usefixtures("running")
def test_an_environment_that_is_not_there_is_refused_before_any_turn_is_held() -> None:
    hosts = Hosts(mock.Mock())
    own = mock.Mock(closed=False)
    own.call.return_value = {"ok": False, "why": "There is no environment 9:x."}
    other = _Runner()
    by = hosts.hello(own, _hello())
    _dials(hosts, other, "chat:1")

    with pytest.raises(RpcError) as refused, hosts.rewinding(by, "9:x"):
        pass

    assert (refused.value.code, refused.value.message) == (
        409,
        "There is no environment 9:x.",
    )
    assert (other.asked, other.told) == ([], [])
