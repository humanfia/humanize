"""Ai-chan conversations over JSON-RPC, and the reach the daemon holds her scoped link to.

A daemon of the test's own makes, lists and forgets conversations, each held with the stand-in
`claude`. The test then reaches the daemon over the link each was given as Ai-chan would,
and is refused 403, in its order, and answered lists cut to the scope.
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
import threading
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.places import data
from hmz.sdk._internal.reach import local
from hmz.sdk._internal.rpc import Peer, RpcError
from tests.support.doubles_core import AGENT, install, write_flow
from tests.support.doubles_daemon import WAITS, dialed, hosting, until, written
from tests.support.integration import official
from tests.support.records import every

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from pathlib import Path

pytestmark = [
    pytest.mark.timeout(120),
    pytest.mark.skipif(
        sys.platform == "darwin",
        reason="Ai-chan runs on Linux, under bubblewrap, and not yet on macOS",
    ),
]


@pytest.fixture
def workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, Path]]:
    """The test's project and another workspace; every host ended with the test."""
    at = install(tmp_path, monkeypatch)
    other = tmp_path / "other"
    other.mkdir()
    with hosting():
        yield at, other


def _refused(peer: Peer, method: str, params: dict[str, Any] | None = None) -> str:
    """What a call was refused 403 with."""
    with pytest.raises(RpcError) as refused:
        peer.call(method, params or {}, timeout=30)
    assert refused.value.code == 403, refused.value.message
    return refused.value.message


def _epics(peer: Peer) -> set[str]:
    return {one["name"] for one in peer.call("runs.list", {}, timeout=30)["runs"]}


def _workspaces(peer: Peer) -> dict[str, int]:
    """How many epics each workspace listed has, by its path."""
    listed = peer.call("workspaces.list", {}, timeout=30)["workspaces"]
    return {one["path"]: one["epics"] for one in listed}


def _listed(peer: Peer) -> tuple[set[str], set[str], dict[str, int]]:
    """The epics, the chats and the workspaces a person is shown."""
    chats = peer.call("chat.list", {}, timeout=30)["chats"]
    return _epics(peer), {one["name"] for one in chats}, _workspaces(peer)


@contextlib.contextmanager
def _watched(shown: tuple[set[str], set[str], dict[str, int]]) -> Generator[None]:
    """Reads what a person is shown over and over for a block: each time as `shown`."""
    looking, over = dialed(), threading.Event()
    seen: list[tuple[set[str], set[str], dict[str, int]]] = []

    def looks() -> None:
        while not over.is_set():
            seen.append(_listed(looking))

    thread = threading.Thread(target=looks, daemon=True)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join(30)
    assert seen
    assert [one for one in seen if one != shown] == []


@pytest.mark.usefixtures("bubblewrap")
def test_a_workspace_scoped_ai_chan_is_held_to_her_reach(
    workspace: tuple[Path, Path], tmp_path: Path
) -> None:
    project, other = workspace
    written(project, "waits", WAITS)
    written(other, "waits", WAITS)
    ours = local.attach("sdk", workspace=project)
    theirs = local.attach("sdk", workspace=other)
    try:
        ours.start("./waits", "ours", budget={"cost": 1})
        theirs.start("./waits", "theirs", budget={"cost": 1})
        user = dialed()
        # An epic is listed once its record is written, which its start does not wait for.
        assert until(
            lambda: (
                len(_epics(user)) == 2 and list(_workspaces(user).values()) == [1, 1]
            )
        )
        shown = _listed(user)
        mine, elsewhere = where.workspace(project), where.workspace(other)

        with _watched(shown):
            made = user.call(
                "aichan.create",
                {
                    "scope": "workspace",
                    "workspace": str(project),
                    "nous": AGENT,
                    "task": "hi",
                },
                timeout=60,
            )
        assert (made["id"], made["workspace"]) == (1, mine)
        slot = made["slot"]
        assert slot.startswith("ai:")
        (listed,) = user.call("aichan.list", {}, timeout=30)["conversations"]
        assert {key: listed[key] for key in ("id", "scope", "slot", "preset")} == {
            "id": 1,
            "scope": "workspace",
            "slot": slot,
            "preset": "read-only",
        }
        assert listed["state"] in ("running", "waiting")
        assert listed["title"] == "hi"

        # She was told of her scoped link, which only she says hello on.
        link = where.at() / f"ai-{slot.removeprefix('ai:')}.sock"
        (machine,) = (data() / "ai").iterdir()
        told = machine / "1" / "told"
        says = f'printf %s "$HUMANIZE_AICHAN_LINK" > {told}'
        with local.attach("sdk", workspace=project, slot=slot) as hers:
            assert until(lambda: hers.asked({"do": "status"})["turn"] == "done")
            hers.chat_say("run: " + json.dumps([["sh", "-c", says]]))
            assert until(lambda: told.exists() and told.read_text() == str(link))
        assert link.stat().st_mode & 0o777 == 0o600
        with pytest.raises(RpcError, match=r"Only Ai-chan says hello as ai-chan\."):
            dialed(kind="ai-chan")
        with pytest.raises(RpcError, match=r"This link is Ai-chan.s\."):
            dialed(link)
        ai = dialed(link, "ai-chan")

        # Each refusal, and the first of them that holds where more than one does.
        assert _refused(ai, "secrets.list") == "Ai-chan cannot call secrets.list."
        assert _refused(ai, "aichan.list") == "Ai-chan cannot call aichan.list."
        assert (
            _refused(ai, "aichan.rename", {"id": 1, "title": "mine"})
            == "Ai-chan cannot call aichan.rename."
        )
        assert (
            _refused(ai, "hosts.stop", {"workspace": str(other), "slot": slot})
            == "Ai-chan cannot reach an Ai-chan conversation."
        )
        assert (
            _refused(ai, "hosts.stop", {"workspace": str(other)})
            == f"hosts.stop is out of Ai-chan's scope: the host of {elsewhere}."
        )
        assert (
            _refused(ai, "flows.list", {"workspace": str(other)})
            == f"flows.list is out of Ai-chan's scope: the workspace {elsewhere}."
        )
        assert (
            _refused(ai, "settings.set", {"workspace": str(project), "details": True})
            == "settings.set is out of Ai-chan's scope: the daemon."
        )
        assert (
            _refused(ai, "hosts.stop", {"workspace": str(project)})
            == "Ai-chan is read-only, and hosts.stop changes things."
        )
        # A side conversation of an agent and a directory she chooses would be confined by
        # nothing of hers: it is not opened, on a host she reaches or any other.
        sub = ai.call("epic.attach", {"workspace": str(project)}, timeout=30)["sub"]
        assert (
            _refused(ai, "epic.aside", {"sub": sub, "runs": AGENT, "cwd": str(other)})
            == "Ai-chan cannot call epic.aside."
        )
        assert ai.call("epic.detach", {"sub": sub}, timeout=30) == {}
        # What she reaches and only reads, she is answered.
        assert ai.call("hosts.status", {"workspace": str(project)}, timeout=30)
        assert ai.call("flows.list", {"workspace": str(project)}, timeout=30)

        # Lists cut to her workspace, her own conversation left out.
        assert {
            (one["workspace"], one["slot"])
            for one in user.call("hosts.list", {}, timeout=30)["held"]
        } == {(mine, ""), (elsewhere, ""), (mine, slot)}
        assert [
            (one["workspace"], one["slot"])
            for one in ai.call("hosts.list", {}, timeout=30)["held"]
        ] == [(mine, "")]
        assert [
            one["path"]
            for one in ai.call("workspaces.list", {}, timeout=30)["workspaces"]
        ] == [mine]
        assert until(lambda: len(every()) == 2)
        ours_epic = ours.asked({"do": "status"})["epic"]
        theirs_epic = theirs.asked({"do": "status"})["epic"]
        # Her own conversation is on nobody's list: not hers, not the user's.
        assert until(lambda: _epics(ai) == {ours_epic})
        assert ai.call("runs.list", {}, timeout=30)["total"] == 1
        assert _epics(user) == {ours_epic, theirs_epic}
        assert user.call("runs.list", {}, timeout=30)["total"] == 2

        # An epic is hers by where it was run, not by the workspace the call names.
        for method in ("btw.list", "btw.ask"):
            asked = (
                {"to": "nobody/1", "aside": "x", "question": "?"}
                if method == "btw.ask"
                else {}
            )
            assert (
                _refused(
                    ai,
                    method,
                    {"workspace": str(project), "epic": theirs_epic, **asked},
                )
                == f"{method} is out of Ai-chan's scope: the epic {theirs_epic}."
            )
            assert (
                _refused(
                    ai, method, {"workspace": str(other), "epic": ours_epic, **asked}
                )
                == f"{method} is out of Ai-chan's scope: the workspace {elsewhere}."
            )
        for epic in (ours_epic, ""):
            assert ai.call(
                "btw.list", {"workspace": str(project), "epic": epic}, timeout=30
            ) == {"asides": []}

        # Nor is anything of hers a workspace's: her epics, her hosts, her own directory.
        user.call("aichan.create", {"scope": "daemon", "nous": AGENT, "task": "all"})
        assert _epics(user) == {ours_epic, theirs_epic}
        assert _workspaces(user) == {mine: 1, elsewhere: 1}

        # Forgotten: her host goes, her link with it, and her scratch directory.
        assert user.call("aichan.forget", {"id": 1}, timeout=30) == {}
        assert user.call("aichan.forget", {"id": 2}, timeout=30) == {}
        assert user.call("aichan.list", {}, timeout=30) == {"conversations": []}
        assert until(lambda: not link.exists())
        assert until(lambda: ai.closed)
        with pytest.raises(RpcError, match=r"There is no Ai-chan #1\."):
            user.call("aichan.forget", {"id": 1}, timeout=30)
        # Nor on any list after.
        assert _epics(user) == {ours_epic, theirs_epic}
        assert _workspaces(user) == {mine: 1, elsewhere: 1}
        user.close()
    finally:
        ours.stop()
        theirs.stop()
        ours.close()
        theirs.close()


#: A flow whose module, once loaded, writes down the process that loaded it.
_MARKS = """
import os
from pathlib import Path

from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow

Path({marker!r}).write_text(str(os.getpid()))


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, name="marks")
async def marks(task, *, agents, envs, params, ctx):
    pass
"""


def _conversation(user: Peer, project: Path, preset: str) -> tuple[Peer, Path]:
    """Ai-chan's session of a new conversation of the project, and its scratch directory."""
    said = user.call(
        "aichan.create",
        {
            "scope": "workspace",
            "workspace": str(project),
            "nous": AGENT,
            "preset": preset,
            "task": "hi",
        },
        timeout=60,
    )
    link = where.at() / f"ai-{said['slot'].removeprefix('ai:')}.sock"
    assert until(link.exists)
    (machine,) = (data() / "ai").iterdir()
    return dialed(link, "ai-chan"), machine / str(said["id"])


def test_a_bare_name_and_a_read_only_ai_chan_never_import_the_project_copy(
    workspace: tuple[Path, Path],
) -> None:
    project, other = workspace
    installed, copied = other / "installed", other / "project"
    write_flow(official(), "marks", _MARKS.format(marker=str(installed)))
    write_flow(project / ".hmz" / "flows", "marks", _MARKS.format(marker=str(copied)))
    local.start()
    user = dialed()
    ai, _ = _conversation(user, project, "read-only")
    here = {"workspace": str(project)}
    try:
        specs = ai.call(
            "flows.parse", {**here, "agents": [f"coder={AGENT}"]}, timeout=30
        )
        assert specs["agents"][0]["role"] == "coder"
        assert not installed.exists()
        assert not copied.exists()
        assert (
            ai.call("flows.get", {**here, "name": "marks"}, timeout=30)["ref"]
            == "marks:marks"
        )
        assert installed.exists()
        assert not copied.exists()
        checked = ai.call(
            "flows.check", {**here, "flow": "marks", "budget": {"cost": 1}}, timeout=30
        )
        assert checked["ref"] == "marks:marks"
        assert ai.call("flows.params", {**here, "flow": "marks"}, timeout=30) == {
            "params": {}
        }
        assert not copied.exists()
        _refused(ai, "flows.get", {**here, "name": "@local/marks"})
        _refused(ai, "flows.check", {**here, "flow": " @local/marks:marks "})
        _refused(ai, "flows.params", {**here, "flow": "@local/marks", "params": {}})
        assert not copied.exists()

        user.call("flows.get", {**here, "name": "@local/marks"}, timeout=30)
        assert copied.exists()
    finally:
        ai.close()
        user.close()


def test_a_read_only_ai_chan_has_no_flow_loaded_by_its_path(
    workspace: tuple[Path, Path], tmp_path: Path
) -> None:
    project, other = workspace
    local.start()
    user = dialed()

    # Her scratch directory is hers to write, whatever her preset: a flow she wrote there is
    # not loaded, which would run it as the daemon, outside her confinement.
    ai, scratch = _conversation(user, project, "read-only")
    marker = other / "loaded-by"
    written(scratch, "marks", _MARKS.format(marker=str(marker)))
    at = str(scratch / "marks")
    # However a path is spelled, and a repository too: what the loader strips is not a name.
    for flow in (
        at,
        "~/marks",
        "./marks",
        f" {at}",
        f"\t{at}:marks",
        f" git+file://{at}",
    ):
        for method, field in (
            ("flows.get", "name"),
            ("flows.check", "flow"),
            ("flows.params", "flow"),
        ):
            _refused(ai, method, {"workspace": str(project), field: flow})
    assert not marker.exists()
    # A flow by its name is found only among those on offer, and is still checked.
    with pytest.raises(RpcError) as none:
        ai.call("flows.check", {"workspace": str(project), "flow": "marks"}, timeout=30)
    assert none.value.code == 400, none.value.message
    assert not marker.exists()

    # One who may change her workspace may start an epic of that flow there, and so check it.
    full, _ = _conversation(user, project, "danger-full-access")
    with pytest.raises(RpcError) as checked:
        full.call(
            "flows.check",
            {"workspace": str(project), "flow": str(scratch / "marks")},
            timeout=30,
        )
    assert checked.value.code == 400, checked.value.message
    assert "requires a budget" in checked.value.message
    assert marker.exists()
    user.close()


def test_a_read_only_ai_chan_reaches_no_runtime_nobody_saved(
    workspace: tuple[Path, Path],
) -> None:
    del workspace
    local.start()
    user = dialed()
    said = user.call(
        "aichan.create",
        {"scope": "daemon", "nous": AGENT, "preset": "read-only", "task": "hi"},
        timeout=60,
    )
    link = where.at() / f"ai-{said['slot'].removeprefix('ai:')}.sock"
    assert until(link.exists)
    ai = dialed(link, "ai-chan")

    # Described rather than saved, a runtime runs what it says: an ssh option, an image.
    described = {
        "driver": "ssh",
        "name": "probe",
        "config": {"host": "h", "options": {"ProxyCommand": "touch /nowhere"}},
    }
    assert (
        _refused(ai, "runtimes.check", described)
        == "Ai-chan is read-only, and runtimes.check changes things."
    )
    # One saved is asked for by its name, which reads.
    with pytest.raises(RpcError) as none:
        ai.call("runtimes.check", {"driver": "ssh", "name": "probe"}, timeout=30)
    assert none.value.code == 404, none.value.message
    ai.close()
    user.close()


def test_an_epic_scoped_ai_chan_reaches_her_epic_alone(
    workspace: tuple[Path, Path],
) -> None:
    project, _ = workspace
    written(project, "waits", WAITS)
    with local.attach("sdk", workspace=project) as ours:
        ours.start("./waits", "ours", budget={"cost": 1})
        assert until(lambda: ours.asked({"do": "status"})["epic"])
        epic = ours.asked({"do": "status"})["epic"]
        user = dialed()
        mine = where.workspace(project)
        made = user.call(
            "aichan.create",
            {
                "scope": "epic",
                "workspace": str(project),
                "epic": epic,
                "nous": AGENT,
                "preset": "danger-full-access",
                "task": "look",
            },
            timeout=60,
        )
        link = where.at() / f"ai-{made['slot'].removeprefix('ai:')}.sock"
        assert until(link.exists)
        ai = dialed(link, "ai-chan")
        assert (
            _refused(ai, "flows.list", {"workspace": str(project)})
            == f"flows.list is out of Ai-chan's scope: the workspace {mine}."
        )
        assert (
            _refused(ai, "runs.get", {"name": "nothing-like-it"})
            == "runs.get is out of Ai-chan's scope: the epic nothing-like-it."
        )
        assert ai.call("runs.get", {"name": epic}, timeout=30)["name"] == epic
        assert ai.call("hosts.status", {"workspace": str(project)}, timeout=30)
        assert [
            (one["workspace"], one["slot"])
            for one in ai.call("hosts.list", {}, timeout=30)["held"]
        ] == [(mine, "")]
        assert ai.call("workspaces.list", {}, timeout=30)["workspaces"] == []
        ai.close()
        user.call("aichan.forget", {"id": made["id"]}, timeout=30)
        user.close()
        ours.stop()


def test_a_conversation_is_made_only_as_said(workspace: tuple[Path, Path]) -> None:
    project, _ = workspace
    with local.attach("sdk", workspace=project):
        user = dialed()

        def refused(**said: Any) -> str:
            with pytest.raises(RpcError) as why:
                user.call("aichan.create", {"task": "hi", **said}, timeout=30)
            return f"{why.value.code} {why.value.message}"

        assert refused(scope="room") == (
            "400 An Ai-chan's scope is daemon, workspace or epic."
        )
        assert refused(scope="epic") == "400 A epic scope names its workspace."
        assert refused(scope="daemon", workspace=str(project)) == (
            "400 A daemon scope names no workspace and no epic."
        )
        assert refused(scope="workspace", workspace=str(project), epic="e") == (
            "400 A workspace scope names no epic."
        )
        assert refused(scope="epic", workspace=str(project)) == (
            "400 An epic scope names its epic."
        )
        assert refused(scope="daemon", preset="workspace-write") == (
            "400 An Ai-chan's preset is read-only or danger-full-access."
        )
        assert refused(scope="daemon") == (
            "400 Name Ai-chan's nous: the ai_chan setting names none."
        )
        assert refused(scope="daemon", nous="no/such:thing:at:all") == (
            "400 no/such:thing:at:all is not a nous or an agent spec."
        )
        assert refused(scope="daemon", nous=AGENT, task=" ") == (
            "400 Tell Ai-chan something to start with."
        )
        assert refused(
            scope="epic", workspace=str(project), epic="none", nous=AGENT
        ) == (f"404 There is no epic none in {where.workspace(project)}.")
        # Her network is hers always, and her title what was first said: neither is said.
        for unsaid in ("network", "title"):
            with pytest.raises(RpcError, match=rf"aichan\.create takes no {unsaid}\."):
                user.call(
                    "aichan.create",
                    {"scope": "daemon", "nous": AGENT, "task": "hi", unsaid: "on"},
                    timeout=30,
                )
        assert user.call("aichan.list", {}, timeout=30) == {"conversations": []}
        # None was made: no nous is remembered as the one last used.
        assert user.call("settings.get", {}, timeout=30)["ai_chan"] == ""

        # A daemon scope lives in the daemon's own directory under the home.
        made = user.call(
            "aichan.create",
            {"scope": "daemon", "nous": AGENT, "task": "hi"},
            timeout=60,
        )
        assert f"{data()}/ai/" in made["workspace"]
        # Its nous is the one the next conversation is made with, where it names none.
        assert user.call("settings.get", {}, timeout=30)["ai_chan"] == AGENT
        (listed,) = user.call("aichan.list", {}, timeout=30)["conversations"]
        assert (listed["latest"], listed["updated"]) == ("hi", listed["created"])
        assert "network" not in listed
        # Titled by what was first said, until it is given another.
        assert listed["title"] == "hi"
        renamed = {"id": made["id"], "title": "  The   plan "}
        assert user.call("aichan.rename", renamed, timeout=30) == {}
        (listed,) = user.call("aichan.list", {}, timeout=30)["conversations"]
        assert (listed["title"], listed["latest"]) == ("The plan", "hi")
        for said, why in (
            (
                {"id": made["id"], "title": " "},
                "A conversation's title says something.",
            ),
            ({"id": 99, "title": "x"}, "There is no Ai-chan #99."),
        ):
            with pytest.raises(RpcError, match=re.escape(why)):
                user.call("aichan.rename", said, timeout=30)
        again = user.call("aichan.create", {"scope": "daemon", "task": "x"}, timeout=60)
        assert [
            one["nous"]
            for one in user.call("aichan.list", {}, timeout=30)["conversations"]
        ] == [AGENT, AGENT]
        user.call("aichan.forget", {"id": again["id"]}, timeout=30)
        with pytest.raises(RpcError, match="There is no Ai-chan conversation ai:0"):
            user.call(
                "hosts.open",
                {"workspace": made["workspace"], "slot": "ai:0"},
                timeout=30,
            )
        user.call("aichan.forget", {"id": made["id"]}, timeout=30)
        user.close()
