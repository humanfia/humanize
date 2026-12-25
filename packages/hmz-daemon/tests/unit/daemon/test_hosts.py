"""`hmz.daemon.hosts`: the hosts a daemon holds, and the epic subscriptions attached to them."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from hmz.daemon._internal.rpc import Closed, RpcError, Unsent
from hmz.daemon.hosts import Hosted, Hosts, Subscription, swept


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
    from hmz.daemon._internal import where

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
    from hmz.daemon._internal import where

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
    from hmz.daemon import hosts as hosting
    from hmz.daemon._internal import where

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
    from hmz.daemon._internal import where

    monkeypatch.setattr(where, "at", lambda: tmp_path)
    hosts = Hosts(mock.Mock())
    first = hosts.hello(mock.Mock(closed=False), _hello())

    with pytest.raises(RpcError) as refused:
        hosts.hello(mock.Mock(closed=False), _hello(pid=8))

    assert refused.value.code == 409
    assert hosts.get("/w", "") is first
