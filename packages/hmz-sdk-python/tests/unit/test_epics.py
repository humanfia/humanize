"""`hmz.sdk.Epics` and `Hmz.backups`: an epic asked for by name, the daemon mocked."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, cast
from unittest import mock

import pytest

from hmz.sdk import Epics, Hmz, Refused
from hmz.sdk._internal.model.epics import Called, Drove, Ran, Session
from hmz.sdk.client import Client
from hmz.sdk.epics import Backups, Standing
from hmz.sdk.families.backups import Backups as BackupsFamily
from hmz.sdk.families.files import Files
from hmz.sdk.families.flows import Flows
from hmz.sdk.families.runs import Runs

if TYPE_CHECKING:
    from collections.abc import Iterator


class Daemon:
    """What a daemon answers each method, as a session with it asks."""

    def __init__(self, **answers: Any) -> None:
        self.answers = {
            name.replace("_", ".", 1): said for name, said in answers.items()
        }
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.reading: dict[str, bytes] = {}
        self.closed: list[str] = []
        self.sessions = 0

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        del idem, seconds
        self.calls.append((method, params))
        if method == "files.read":
            data = self.reading[params["handle"]]
            some = data[params["offset"] : params["offset"] + params["length"]]
            return {
                "data": base64.b64encode(some).decode(),
                "eof": params["offset"] + len(some) >= len(data),
            }
        if method == "files.close":
            self.closed.append(params["handle"])
            return {}
        said: Any = self.answers[method]
        if callable(said):
            return said(params)
        if isinstance(said, Exception):
            raise said
        if isinstance(said, list):
            return cast("list[Any]", said).pop(0)
        return said

    def asked(self, method: str) -> list[dict[str, Any]]:
        return [params for name, params in self.calls if name == method]


class Session_:  # noqa: N801 -- a session with the daemon, not an epic's `Session`
    def __init__(self, daemon: Daemon) -> None:
        daemon.sessions += 1
        self.daemon = "0123456789ab"
        self.call = daemon.call
        self.runs = Runs(cast("Any", self))
        self.backups = BackupsFamily(cast("Any", self))
        self.files = Files(cast("Any", self))
        self.flows = Flows(cast("Any", self))

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        pass


@pytest.fixture
def daemon() -> Iterator[Daemon]:
    held = Daemon()

    def opens(**_: object) -> Session_:
        return Session_(held)

    with mock.patch.object(Client, "local", side_effect=opens) as local:
        yield held
    assert all(call.kwargs == {"kind": "sdk"} for call in local.call_args_list)


def _row(name: str, **said: Any) -> dict[str, Any]:
    return {"name": name, "resumable": False, **said}


def _listed(
    *rows: dict[str, Any], total: int | None = None, unreadable: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "runs": list(rows),
        "total": len(rows) if total is None else total,
        "offset": 0,
        "limit": 200,
        "counts": {},
        "flows": [],
        "unreadable": list(unreadable),
    }


#: An epic, whole, as `runs.get` answers it.
GOT: dict[str, Any] = {
    "name": "e2",
    "at": "/data/hmz/epics/w/e2",
    "workspace": "/w",
    "flow": "./goal",
    "ref": "/w/goal:main",
    "task": "win\nfor real",
    "began": "2026-12-07T00:00:00Z",
    "ended": "",
    "how": "running",
    "agents": [
        {
            "name": "NeiKos",
            "role": "worker",
            "runs": "claude@work/opus:high",
            "backend": "claude",
            "model": "opus",
            "effort": "high",
            "provider": "work",
        }
    ],
    "sessions": [
        {
            "agent": "NeiKos",
            "backend": "claude",
            "provider": "work",
            "ident": "s1",
            "name": "n1",
            "at": "2026-12-07T00:00:01Z",
            "flow": "goal",
            "parent": "",
            "record": "epic.jsonl",
            "where": "sessions/claude",
            "harness": "",
        },
        {
            "agent": "NeiKos",
            "backend": "claude",
            "provider": "work",
            "ident": "s2",
            "name": "n2",
        },
    ],
    "calls": [
        {
            "flow": "sub",
            "task": "t",
            "record": "epic.sub_1.jsonl",
            "began": "b",
            "ended": "e",
            "how": "done",
            "calls": [{"flow": "leaf", "task": "", "record": "r", "calls": []}],
        }
    ],
    "resumable": True,
    "envs": ["docker"],
    "params": {"rounds": 2},
    "budget": {"cost": 1},
    "picked_up": "e1",
    "spent_before": 1.25,
    "profile_flow": True,
    "profile_environment": False,
    "spent": {"cost": 0.5, "money": "$0.50"},
    "backup": ["t"],
    "backed": {"t": {"at": "x", "ok": True, "error": "", "why": "end"}},
    "error": "",
    "picks_up": False,
    "foreign": "",
    "barred": "e2 cannot be resumed: it is still going",
    "liveness": "running",
    "line": ["e1", "e2"],
    "state": {"turn": 3},
}


def test_epics_that_change_while_listed_are_listed_again_from_the_start(
    daemon: Daemon, tmp_path: Path
) -> None:
    def rows(*numbers: int) -> list[dict[str, Any]]:
        return [_row(f"e{n:03}") for n in numbers]

    daemon.answers["runs.list"] = [
        _listed(*rows(*range(201, 1, -1)), total=201),
        # The newest became unreadable before the next page: every row moved up one, so the
        # page meant to begin at the last row listed begins past it.
        _listed(*rows(1), total=200, unreadable=("e201",)),
        _listed(*rows(*range(200, 0, -1)), total=200, unreadable=("e201",)),
    ]

    names = Epics(tmp_path).all()

    assert names == [f"e{n:03}" for n in range(1, 202)]
    assert [one["offset"] for one in daemon.asked("runs.list")] == [0, 199, 0]


def test_the_epics_of_a_workspace_are_named_oldest_first_a_page_at_a_time(
    daemon: Daemon, tmp_path: Path
) -> None:
    daemon.answers["runs.list"] = [
        _listed(*(_row(f"e{n}") for n in range(200, 0, -1)), total=201),
        # Each page after the first begins at the last row of the one before it.
        _listed(_row("e1"), _row("e0"), total=201),
    ]

    names = Epics(tmp_path).all()

    assert names == [f"e{n}" for n in range(201)]
    asked = daemon.asked("runs.list")
    assert [one["offset"] for one in asked] == [0, 199]
    assert {one["workspace"] for one in asked} == {str(tmp_path.resolve())}
    assert daemon.sessions == 1


def test_every_epic_is_asked_of_no_workspace(daemon: Daemon) -> None:
    daemon.answers["runs.list"] = _listed(_row("b"), _row("a"))

    assert Epics().every() == ["a", "b"]
    assert "workspace" not in daemon.asked("runs.list")[0]


def test_an_epic_is_read_back_as_its_record(daemon: Daemon) -> None:
    daemon.answers["runs.get"] = GOT
    epics = Epics()

    ran = epics.read("e2")

    assert ran is not None
    assert ran.name == "e2"
    assert ran.at == Path("/data/hmz/epics/w/e2")
    assert (ran.how, ran.ended, ran.task) == ("", "", "win\nfor real")
    assert ran.agents == (Drove("worker", "claude", "opus", "high", "work", "NeiKos"),)
    assert ran.agents[0].spec == "claude@work/opus:high"
    assert ran.sessions[0] == Session(
        "NeiKos",
        "claude",
        "work",
        "s1",
        "n1",
        "2026-12-07T00:00:01Z",
        "goal",
        "",
        "epic.jsonl",
        "sessions/claude",
        "",
    )
    assert ran.called == (
        Called(
            "sub", "t", "epic.sub_1.jsonl", "b", "e", "done", (Called("leaf", "", "r"),)
        ),
    )
    assert (ran.ref, ran.envs, ran.params, ran.budget) == (
        "/w/goal:main",
        ("docker",),
        {"rounds": 2},
        {"cost": 1},
    )
    assert (ran.picked_up, ran.profile_flow, ran.profile_environment) == (
        "e1",
        True,
        False,
    )
    # The figures alone: the words for them are the daemon's.
    assert ran.spent == {"cost": 0.5}
    assert (ran.backup, ran.backed) == (("t",), GOT["backed"])
    assert isinstance(ran, Ran)
    assert epics.tree("e2") == ran.called
    assert epics.sessions("e2") == list(ran.sessions)
    assert epics.opened("e2") == {"NeiKos": ["s1", "s2"]}
    assert (epics.ending("e2"), epics.going("e2")) == ("running", True)
    assert ran.spent_before == 1.25
    assert epics.standing("e2") == Standing(
        picks_up=False,
        barred="e2 cannot be resumed: it is still going",
        line=("e1", "e2"),
        liveness="running",
    )
    assert (epics.picks_up("e2"), epics.foreign("e2")) == (False, "")
    assert epics.state("e2") == {"turn": 3}
    assert {one["name"] for one in daemon.asked("runs.get")} == {"e2"}


def test_whether_an_epic_can_be_picked_up_is_told_from_one_reading(
    daemon: Daemon,
) -> None:
    daemon.answers["runs.get"] = GOT

    Epics().standing("e2")

    # Every part of it from the same moment: one runs.get, never one per part.
    assert len(daemon.asked("runs.get")) == 1


def test_an_epic_not_read_now_may_be_going_and_a_daemon_not_reached_is_raised(
    daemon: Daemon,
) -> None:
    daemon.answers["runs.get"] = Refused(
        "The record of epic e2 cannot be read.", code=503, data={"unreadable": True}
    )
    assert Epics().going("e2")
    with pytest.raises(OSError, match="cannot be read"):
        Epics().standing("e2")

    daemon.answers["runs.get"] = OSError("no daemon answers here")
    with pytest.raises(OSError, match="no daemon"):
        Epics().going("e2")


def test_an_epic_that_ended_says_how(daemon: Daemon) -> None:
    daemon.answers["runs.get"] = GOT | {
        "how": "failed",
        "ended": "z",
        "liveness": "stopped",
    }

    ran = Epics().read("e2")

    assert ran is not None
    assert (ran.how, ran.ended) == ("failed", "z")
    assert not Epics().going("e2")


def test_a_name_no_epic_has_reads_as_none_and_is_refused_elsewhere(
    daemon: Daemon,
) -> None:
    daemon.answers["runs.get"] = Refused("There is no epic x.", code=404)

    assert Epics().read("x") is None
    with pytest.raises(Refused, match="no epic x"):
        Epics().state("x")


def test_another_refusal_of_a_read_is_raised(daemon: Daemon) -> None:
    daemon.answers["runs.get"] = Refused("no", code=403)

    with pytest.raises(Refused):
        Epics().read("x")


def test_the_epic_resumed_is_the_one_the_daemon_chooses_for_the_flow(
    daemon: Daemon,
) -> None:
    chosen = {"./goal": "e1", "./other": ""}

    def gets(params: dict[str, Any]) -> dict[str, Any]:
        name = params["flow"]
        assert params["load"] is True
        if name not in chosen:
            raise Refused(f"{name}: there is no package there.", code=404)
        return {
            "name": name,
            "ref": f"/w/{name[2:]}:main",
            "description": "",
            "entries": [{"key": "main", "name": "", "description": ""}],
            "resumable": True,
            "resumes": bool(chosen[name]),
            "resumed": chosen[name],
            "agents": [],
            "envs": [],
            "params": {},
            "remembered": {},
        }

    daemon.answers["flows.get"] = gets

    # As a run of it with `resume=True` would choose: asked of the daemon, once.
    assert Epics().resumed("./goal") == "e1"
    assert Epics().resumed("./other") is None
    with pytest.raises(Refused, match="no package there"):
        Epics().resumed("./none")
    assert not daemon.asked("runs.get")


def test_a_trace_is_kept_in_the_epic_and_read_back(daemon: Daemon) -> None:
    trace: dict[str, Any] = {"traceEvents": [], "otherData": {"slices": 0}}
    daemon.answers["runs.traced"] = {
        "at": "/data/e2/traces/x.trace.json",
        "handle": "r1",
        "filename": "x.trace.json",
        "size": 1,
    }
    daemon.reading["r1"] = json.dumps(trace).encode()

    where, said = Epics().traced("e2", start="yesterday")

    assert (where, said) == (Path("/data/e2/traces/x.trace.json"), trace)
    assert daemon.asked("runs.traced") == [
        {"name": "e2", "start": "yesterday", "keep": True}
    ]
    assert daemon.closed == ["r1"]


def test_a_trace_to_an_output_is_written_there_alone(
    daemon: Daemon, tmp_path: Path
) -> None:
    trace = {"traceEvents": [{"ph": "M"}]}
    daemon.answers["runs.traced"] = {
        "at": "",
        "handle": "r1",
        "filename": "e2.trace.json",
        "size": 1,
    }
    daemon.reading["r1"] = json.dumps(trace).encode()
    out = tmp_path / "t.json"

    assert Epics().traced("e2", output=out) == (out, trace)
    assert json.loads(out.read_text()) == trace
    assert daemon.asked("runs.traced")[0]["keep"] is False


def test_transcripts_and_a_timeline_are_the_daemons(daemon: Daemon) -> None:
    daemon.answers["runs.trace"] = {"sessions": [{"key": "claude:s1"}]}
    daemon.answers["runs.timeline"] = {"layout": "L1", "processes": []}
    daemon.answers["runs.span"] = {"id": 3}

    assert Epics().transcripts("e2") == [{"key": "claude:s1"}]
    laid = Epics().timeline("e2")
    assert laid.document == {"layout": "L1", "processes": []}
    assert laid.span(3) == {"id": 3}
    assert daemon.asked("runs.span") == [{"name": "e2", "id": 3, "layout": "L1"}]


def test_a_bundle_is_written_into_a_directory_under_its_own_name(
    daemon: Daemon, tmp_path: Path
) -> None:
    daemon.answers["runs.bundle"] = {
        "handle": "r1",
        "filename": "e2.hmzepic",
        "size": 3,
        "type": "application/vnd.hmz.epic+gzip",
        "manifest": {"run": {"flow": "goal"}},
    }
    daemon.reading["r1"] = b"abc"

    at, manifest = Epics().bundled("e2", output=tmp_path)

    assert at == tmp_path / "e2.hmzepic"
    assert at.read_bytes() == b"abc"
    assert manifest == {"run": {"flow": "goal"}}


def test_an_archive_is_sent_and_imported_by_name(
    daemon: Daemon, tmp_path: Path
) -> None:
    archive = tmp_path / "e2.hmzepic"
    archive.write_bytes(b"abc")
    daemon.answers["files.create"] = {"handle": "w1"}
    daemon.answers["files.write"] = {"size": 3}
    daemon.answers["runs.import"] = {
        "name": "e2",
        "workspace": "/w",
        "resumable": True,
        "why": "",
    }

    assert Epics().imported(archive) == "e2"
    assert daemon.asked("runs.import") == [{"handle": "w1"}]


def test_the_targets_and_defaults_are_the_settings(daemon: Daemon) -> None:
    daemon.answers["settings.get"] = {
        "backup": {
            "targets": [
                {
                    "name": "t",
                    "url": "git@x:y.git",
                    "branch": "main",
                    "policies": ["end"],
                    "every": 30,
                }
            ],
            "defaults": ["t"],
        }
    }

    (target,) = Backups().targets()
    assert (target.name, target.policies, target.default) == ("t", ("end",), True)
    assert Backups().defaults() == ("t",)


def test_a_push_is_queued_and_waited_for_until_the_epic_says_it_was_made(
    daemon: Daemon,
) -> None:
    done = {"at": "2", "ok": True, "error": "", "why": "manual"}
    daemon.answers["runs.get"] = [
        {"backed": {"t": {"at": "1", "ok": True, "error": "", "why": "end"}}},
        {"backed": {"t": {"at": "1", "ok": True, "error": "", "why": "end"}}},
        {"backed": {"t": done}},
        {"backed": {"t": done}},
    ]
    daemon.answers["runs.backup"] = {"queued": ["t"]}
    backups = Backups()

    with mock.patch("hmz.sdk.epics.time.sleep"):
        assert backups.push("e2", ["t"]) == ("t",)
        assert backups.wait(None)
        assert backups.state("e2") == {"t": done}
    assert daemon.asked("runs.backup") == [{"name": "e2", "to": ["t"]}]
    # Nothing is left to wait on.
    assert backups.wait(0)


def test_a_push_not_done_in_time_is_still_waited_on(daemon: Daemon) -> None:
    daemon.answers["runs.get"] = {"backed": {}}
    daemon.answers["runs.backup"] = {"queued": ["t"]}
    backups = Backups()

    backups.push("e2")

    assert not backups.wait(0)
    assert daemon.asked("runs.backup") == [{"name": "e2"}]


def test_a_push_with_no_target_at_all_queues_nothing(daemon: Daemon) -> None:
    daemon.answers["runs.get"] = {"backed": {}}
    daemon.answers["runs.backup"] = Refused("There is no backup target.", code=409)

    assert Backups().push("e2") == ()


def test_a_push_to_a_target_there_is_not_is_refused(daemon: Daemon) -> None:
    daemon.answers["runs.get"] = {"backed": {}}
    daemon.answers["runs.backup"] = Refused("No target x.", code=400)

    with pytest.raises(Refused, match="No target x"):
        Backups().push("e2", ["x"])


def _stored(key: str) -> dict[str, Any]:
    machine, workspace, epic = key.split("/")
    return {
        "key": key,
        "machine": machine,
        "workspace": workspace,
        "epic": epic,
        "flow": "goal",
        "task": "",
        "began": "",
        "ended": "",
        "how": "done",
        "head": "abc",
        "chat": False,
        "here": False,
    }


def test_what_a_target_holds_is_listed_oldest_first_and_pulled_by_name(
    daemon: Daemon,
) -> None:
    daemon.answers["backups.epics"] = {"epics": [_stored("m/w/e2"), _stored("m/w/e1")]}
    daemon.answers["backups.pull"] = {"name": "e1"}

    assert [one.epic for one in Backups().listed("t")] == ["e1", "e2"]
    assert Backups().pulled("t", "m/w/e1") == "e1"


def test_a_target_that_cannot_be_reached_is_an_os_error(daemon: Daemon) -> None:
    daemon.answers["backups.epics"] = Refused("t: no route.", code=502)
    daemon.answers["backups.pull"] = Refused("No target t.", code=400)

    with pytest.raises(OSError, match="no route"):
        Backups().listed("t")
    with pytest.raises(Refused):
        Backups().pulled("t", "k")


def test_a_workspace_holds_one_of_each(tmp_path: Path) -> None:
    hmz = Hmz(tmp_path)

    assert hmz.epics is hmz.epics
    assert hmz.backups is hmz.backups
    assert isinstance(hmz.epics, Epics)


def test_an_epic_is_resumed_by_its_name_from_where_it_is_kept(
    daemon: Daemon, tmp_path: Path
) -> None:
    daemon.answers["runs.get"] = {"at": "/data/hmz/epics/w/e2"}
    daemon.answers["flows.check"] = {"ref": "/w/goal:main"}

    Hmz(tmp_path).runner("goal", budget={"cost": 1}, resume="e2")

    assert daemon.asked("runs.get") == [{"name": "e2"}]
    (checked,) = daemon.asked("flows.check")
    assert checked["resume"] == "/data/hmz/epics/w/e2"


def test_an_epic_by_its_directory_is_resumed_as_it_is(
    daemon: Daemon, tmp_path: Path
) -> None:
    daemon.answers["flows.check"] = {"ref": "/w/goal:main"}

    Hmz(tmp_path).runner("goal", budget={"cost": 1}, resume=str(tmp_path / "e2"))

    assert daemon.asked("runs.get") == []
    assert daemon.asked("flows.check")[0]["resume"] == str(tmp_path / "e2")


def test_a_push_policy_made_meanwhile_counts_as_done(daemon: Daemon) -> None:
    daemon.answers["runs.get"] = [
        {"backed": {}},
        {"backed": {"t": {"at": "2", "ok": True, "error": "", "why": "session"}}},
    ]
    daemon.answers["runs.backup"] = {"queued": ["t"]}
    backups = Backups()

    backups.push("e2")

    assert backups.wait(0)
