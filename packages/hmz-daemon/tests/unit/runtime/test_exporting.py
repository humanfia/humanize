"""One run packaged up whole, with every credential struck out of it."""

from __future__ import annotations

import hashlib
import io
import json
import platform
import shutil
import stat
import subprocess
import tarfile
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NoReturn

import pytest

from hmz.coganchor import backends, providers
from hmz.daemon._internal.model.epics import Drove
from hmz.runtime import artifacts, exporting
from hmz.runtime.epic import (
    JOURNAL,
    RESUME,
    SESSIONS,
    TRACES,
    Epic,
    foreign,
    logs,
    note,
    picks_up,
    read,
    sessions,
    under,
)
from hmz.runtime.exporting import (
    MANIFEST,
    REDACTED,
    TRANSCRIPT,
    bundle,
    placed,
    plain,
    unbundle,
    unpacked,
)

if TYPE_CHECKING:
    from pathlib import Path


# ------------------------------------------------------------------ plain


@pytest.mark.parametrize(
    ("said", "plainly"),
    [
        ("https://me:pw@host/x", f"https://{REDACTED}@host/x"),
        ("see //nobody here", "see //nobody here"),
        ("https://h/x?sig=abc&b=2", f"https://h/x?sig={REDACTED}&b=2"),
        ("https://h/x?token=abc", f"https://h/x?token={REDACTED}"),
        ("https://h/x?X-Amz-Signature=abc", f"https://h/x?X-Amz-Signature={REDACTED}"),
        ("?max_tokens=5&monkey=3", "?max_tokens=5&monkey=3"),
        ("key sk-ant-abcdefghijklmnop end", f"key {REDACTED} end"),
        ("ghp_abcdefghijklmnopqr", REDACTED),
        ("AIzaabcdefghijklmnopqr", REDACTED),
        ("eyJhbGciOiJI.eyJzdWIiOiIx.abcdefghij", REDACTED),
        (
            "Authorization: Bearer abcdefghijklmnopqrstu",
            f"Authorization: Bearer {REDACTED}",
        ),
        ('{"api_key": "abcdef"}', f'{{"api_key": "{REDACTED}"}}'),
        ("MY_TOKEN=abcdef rest", f"MY_TOKEN={REDACTED} rest"),
        ('{"input_tokens": 1234}', '{"input_tokens": 1234}'),
        ("input_tokens=1234", "input_tokens=1234"),
        ("sk-short", "sk-short"),
        ("nothing to see", "nothing to see"),
    ],
)
def test_credentials_are_struck_out_by_shape(said: str, plainly: str) -> None:
    assert plain(said) == plainly


def test_values_handed_in_are_struck_out_literally_longest_first() -> None:
    assert plain(
        "gateway.example and gateway.example/v1",
        ["gateway.example/v1", "gateway.example"],
    ) == (f"{REDACTED} and {REDACTED}")


def test_what_is_struck_is_said_in_words() -> None:
    assert all(isinstance(one, str) and one for one in exporting.STRUCK)


# ------------------------------------------------------------------ a bundle


@dataclass
class Profile:
    name: str
    logs: tuple[str, ...] = ()

    def logged(self, ident: str) -> tuple[str, ...]:
        return tuple(one.format(ident=ident) for one in self.logs)


@dataclass
class Account:
    env: dict[str, str] = field(default_factory=dict[str, str])


@dataclass
class World:
    """What a bundle asks of other packages and of the machine, answered here."""

    accounts: list[Account] = field(default_factory=list[Account])
    programs: dict[str, str] = field(default_factory=dict[str, str])
    ran: list[list[str]] = field(default_factory=list[list[str]])
    head: str = "abc123"
    version: str = "claude 1.2.3\nmore"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    made = World()
    profiles = {
        "claude": Profile("claude", ("projects/*/{ident}.jsonl",)),
        "opencode": Profile("opencode"),
    }
    monkeypatch.setattr(backends, "named", profiles.get)
    monkeypatch.setattr(backends, "program", made.programs.get)
    monkeypatch.setattr(providers, "providers", lambda cli="": made.accounts)

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        made.ran.append(argv)
        if argv[0] == "git":
            return subprocess.CompletedProcess(
                argv, 0 if made.head else 128, made.head + "\n", ""
            )
        return subprocess.CompletedProcess(argv, 0, made.version, "")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(platform, "platform", lambda: "TestOS-1.0")
    return made


@pytest.fixture
def ran(tmp_path: Path) -> Path:
    workspace = tmp_path / "project"
    workspace.mkdir()
    with Epic(
        "ralph",
        "fix it with sk-ant-abcdefghijklmnopq",
        workspace,
        agents=[
            Drove(
                "builder",
                "claude",
                "fixture/fixture-model",
                "high",
                "work",
                "NeiKos496",
            )
        ],
        envs=["box=local/x"],
        resumable=True,
    ) as one:
        one.session("NeiKos496", "claude", "work", "s1")
        one.session("other", "opencode", "", "s2")
        one.session("ghost", "nobody", "", "s3")
        inner = one.called("inner", "a part")
        inner.ended()
        (one.resume).write_text(
            '{"t": "journal", "v": 1}\n'
            '{"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0}\n'
        )
        logs = one.keeps / "claude" / "projects" / "p"
        logs.mkdir(parents=True)
        (logs / "s1.jsonl").write_text(
            '{"secret": "SECRETVALUE-123", "input_tokens": 9}\n'
        )
        (one.path / TRACES).mkdir()
        (one.path / TRACES / "t.trace.json").write_text("{}")
    return one.path


def _members(at: Path) -> dict[str, bytes]:
    with tarfile.open(at) as reading:
        held: dict[str, bytes] = {}
        for one in reading.getmembers():
            assert one.uname == ""
            assert one.uid == 0
            extracted = reading.extractfile(one)
            assert extracted is not None
            held[one.name] = extracted.read()
        return held


def test_a_whole_run_goes_in_one_archive(
    world: World, ran: Path, tmp_path: Path
) -> None:
    world.accounts = [
        Account({"KEY": "SECRETVALUE-123", "SHORT": "1", "MODEL": "fixture-model"})
    ]
    world.programs["claude"] = str(tmp_path / "claude-bin")
    (tmp_path / "claude-bin").write_bytes(b"#!binary")

    landed, manifest = bundle(ran, tmp_path / "out.hmzepic")

    assert landed == tmp_path / "out.hmzepic"
    assert stat.S_IMODE(landed.stat().st_mode) == 0o600
    members = _members(landed)
    name = ran.name
    inner = next(one for one in members if one.startswith(f"{name}/epic.inner_"))
    assert set(members) == {
        f"{name}/epic.jsonl",
        inner,
        f"{name}/{RESUME}",
        f"{name}/{TRACES}/t.trace.json",
        f"{name}/{SESSIONS}/NeiKos496-claude@work-s1/projects/p/s1.jsonl",
        f"{name}/{MANIFEST}",
    }
    log = members[
        f"{name}/{SESSIONS}/NeiKos496-claude@work-s1/projects/p/s1.jsonl"
    ].decode()
    assert "SECRETVALUE-123" not in log
    assert '"input_tokens": 9' in log
    assert "sk-ant-" not in members[f"{name}/epic.jsonl"].decode()
    assert json.loads(members[f"{name}/{MANIFEST}"]) == manifest

    assert manifest["epic"] == name
    assert manifest["run"]["flow"] == "ralph"
    assert manifest["run"]["how"] == "done"
    assert manifest["run"]["task"] == f"fix it with {REDACTED}"
    assert manifest["workspace"]["head"] == "abc123"
    # The role, and the agent that filled it under its own name, which its sessions are under.
    assert (manifest["agents"][0]["agent"], manifest["agents"][0]["name"]) == (
        "builder",
        "NeiKos496",
    )
    assert manifest["sessions"][0]["agent"] == "NeiKos496"
    # What the run says it ran is never struck, though an account holds it.
    assert manifest["agents"][0]["model"] == "fixture/fixture-model"
    assert manifest["agents"][0]["runs"] == "claude@work/fixture/fixture-model:high"
    assert manifest["envs"] == ["box=local/x"]
    assert [one["flow"] for one in manifest["called"]] == ["inner"]
    assert manifest["called"][0]["how"] == "done"
    sessions = {one["session"]: one for one in manifest["sessions"]}
    assert sessions["s1"]["logs"] == ["projects/p/s1.jsonl"]
    assert "because" not in sessions["s1"]
    assert "keeps its sessions to itself" in sessions["s2"]["because"]
    assert "knows no backend called 'nobody'" in sessions["s3"]["because"]
    claude = manifest["backends"]["claude"]
    assert claude["version"] == "claude 1.2.3"
    assert len(claude["sha256"]) == 64
    assert claude["logs"] is True
    assert manifest["backends"]["opencode"]["executable"] == ""
    assert manifest["backends"]["nobody"] == {
        "command": "nobody",
        "executable": "",
        "version": "",
        "sha256": "",
    }
    assert manifest["held"][-1] == MANIFEST
    assert manifest["redacted"] == list(exporting.STRUCK)


def test_unpacked_lays_out_what_a_bundle_holds_as_files(
    world: World, ran: Path, tmp_path: Path
) -> None:
    world.accounts = [Account({"KEY": "SECRETVALUE-123"})]

    manifest = unpacked(ran, tmp_path / "out")

    held = {
        str(one.relative_to(tmp_path / "out"))
        for one in (tmp_path / "out").rglob("*")
        if one.is_file()
    }
    _, bundled = bundle(ran, tmp_path / "b.tar.gz")
    assert held == set(bundled["held"])
    assert manifest["held"] == bundled["held"]
    log = tmp_path / "out" / SESSIONS / "NeiKos496-claude@work-s1/projects/p/s1.jsonl"
    assert "SECRETVALUE-123" not in log.read_text()
    assert '"input_tokens": 9' in log.read_text()
    assert "sk-ant-" not in (tmp_path / "out" / "epic.jsonl").read_text()


def test_unpacking_a_directory_holding_no_run_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is not a run"):
        unpacked(tmp_path, tmp_path / "out")


def test_a_transcript_handed_in_goes_in_scrubbed(
    world: World, ran: Path, tmp_path: Path
) -> None:
    landed, manifest = bundle(ran, tmp_path, transcript="said ghp_abcdefghijklmnopqr")

    assert landed == tmp_path / f"{ran.name}.hmzepic"
    members = _members(landed)
    assert members[f"{ran.name}/{TRANSCRIPT}"].decode() == f"said {REDACTED}"
    assert TRANSCRIPT in manifest["held"]


def test_a_directory_not_made_yet_is_one_to_write_into(
    world: World, ran: Path, tmp_path: Path
) -> None:
    landed, _ = bundle(ran, f"{tmp_path}/out/")

    assert landed == tmp_path / "out" / f"{ran.name}.hmzepic"
    assert landed.is_file()


def _past_a_megabyte(ran: Path) -> bytes:
    """Makes the run's one log longer than an archive member is held in memory, and says it."""
    said = ('{"said": "' + "word " * 200 + '"}\n') * 2048
    (ran / SESSIONS / "claude" / "projects" / "p" / "s1.jsonl").write_text(said)
    return said.encode()


def test_a_log_past_a_megabyte_goes_in_whole_spilling_only_beside_the_archive(
    world: World, ran: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tempfile

    said = _past_a_megabyte(ran)
    # No temporary directory to spill into.
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "nowhere"))

    landed, _ = bundle(ran, tmp_path / "out.hmzepic")

    name = f"{ran.name}/{SESSIONS}/NeiKos496-claude@work-s1/projects/p/s1.jsonl"
    assert _members(landed)[name] == said


def test_an_export_that_cannot_spill_fails_and_leaves_the_last_archive_as_it_was(
    world: World, ran: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import errno
    import tempfile

    landed, _ = bundle(ran, tmp_path / "out.hmzepic")
    before = landed.read_bytes()
    _past_a_megabyte(ran)

    def full(*args: object, **kwargs: object) -> NoReturn:
        del args, kwargs
        raise OSError(errno.ENOSPC, "No space left on device")

    # Room for the archive, and none for a member spilled to disk on its way in.
    monkeypatch.setattr(tempfile, "TemporaryFile", full)
    with pytest.raises(OSError, match="No space left on device"):
        bundle(ran, tmp_path / "out.hmzepic")

    assert landed.read_bytes() == before
    assert [
        one.name for one in tmp_path.iterdir() if one.name.startswith(".out.")
    ] == []


def test_exporting_twice_replaces_the_first(
    world: World, ran: Path, tmp_path: Path
) -> None:
    first, _ = bundle(ran, tmp_path)
    second, _ = bundle(ran, tmp_path)

    assert first == second
    assert [one.name for one in tmp_path.iterdir() if one.name.endswith(".new")] == []


def test_a_workspace_that_is_no_repository_has_no_head(
    world: World, ran: Path, tmp_path: Path
) -> None:
    world.head = ""

    _, manifest = bundle(ran, tmp_path)

    assert manifest["workspace"]["head"] == ""


def test_a_directory_holding_no_run_is_nothing_to_export(
    world: World, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="is not a run"):
        bundle(tmp_path, tmp_path / "out.hmzepic")


def test_a_home_nobody_has_is_nowhere_to_write(world: World, ran: Path) -> None:
    with pytest.raises(ValueError, match="no home directory"):
        bundle(ran, "~u12-nobody-at-all/out.hmzepic")


def test_what_each_session_was_logged_to_is_found(world: World, ran: Path) -> None:
    found = exporting.logged(ran)

    assert found == {
        "NeiKos496-claude@work-s1": {
            "projects/p/s1.jsonl": ran
            / SESSIONS
            / "claude"
            / "projects"
            / "p"
            / "s1.jsonl"
        }
    }


def test_a_bundle_holds_nothing_a_link_left_among_a_sessions_logs_leads_to(
    world: World, ran: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where an agent's fence writes, a link it left is no log of the session's.

    Neither one at a log's name nor one on the way to it, nor one put in place of a log
    after the logs were listed.
    """
    (tmp_path / "secret").write_text("not for the agent\n")
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "s1.jsonl").write_text("not for the agent either\n")
    projects = ran / SESSIONS / "claude" / "projects"
    (projects / "q").mkdir()
    (projects / "q" / "s1.jsonl").symlink_to(tmp_path / "secret")
    (projects / "r").symlink_to(tmp_path / "elsewhere")

    assert list(exporting.logged(ran)["NeiKos496-claude@work-s1"]) == [
        "projects/p/s1.jsonl"
    ]

    def listed(_epic: Path) -> dict[str, dict[str, Path]]:
        return {
            "NeiKos496-claude@work-s1": {
                "projects/q/s1.jsonl": projects / "q" / "s1.jsonl"
            }
        }

    landed, _ = bundle(ran, tmp_path / "out.hmzepic")
    monkeypatch.setattr(exporting, "logged", listed)
    swapped, manifest = bundle(ran, tmp_path / "swapped.hmzepic")

    for archive in (landed, swapped):
        assert not [
            one for one, said in _members(archive).items() if b"not for" in said
        ]
    assert manifest["sessions"][0]["logs"] == []


# ------------------------------------------------------------------ read back in


def _away(ran: Path, tmp_path: Path) -> Path:
    """Exports one run and takes the run itself away, as another machine would not have it."""
    landed, _ = bundle(ran, tmp_path)
    shutil.rmtree(ran)
    return landed


def test_a_bundle_reads_back_in_as_the_epic_it_was(
    world: World, ran: Path, tmp_path: Path
) -> None:
    before = read(ran)
    assert before is not None

    back = unbundle(_away(ran, tmp_path))

    assert back == ran
    # As it was, less the credentials struck out of it on the way.
    after = read(back)
    assert after is not None
    # And says when it was read in, which is the last its record was written.
    assert after == before._replace(
        task=f"fix it with {REDACTED}",
        title=f"fix it with {REDACTED}",
        updated=after.updated,
    )
    assert after.updated >= before.updated
    log = back / SESSIONS / "claude" / "projects" / "p" / "s1.jsonl"
    assert '"input_tokens": 9' in log.read_text()
    assert logs(back, sessions(back)[0]) == {"projects/p/s1.jsonl": log}
    last = json.loads((back / "epic.jsonl").read_text().splitlines()[-1])
    assert (last["event"], last["from"], last["head"]) == (
        "imported",
        f"{ran.name}.hmzepic",
        "abc123",
    )
    assert (back / MANIFEST).is_file()
    # Beside the lock the epics there were held still by as it was put among them.
    assert [one.name for one in back.parent.iterdir() if one.name[0] != "."] == [
        ran.name
    ]
    assert foreign(back) == ""
    assert picks_up(back)


def test_an_epic_already_here_is_not_imported_again(
    world: World, ran: Path, tmp_path: Path
) -> None:
    landed, _ = bundle(ran, tmp_path)

    with pytest.raises(ValueError, match="already here"):
        unbundle(landed)


def test_a_session_kept_in_another_machines_home_is_kept_in_the_epic(
    world: World, tmp_path: Path
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    home = tmp_path / "claude-home"
    with Epic("chat", "hi", workspace) as one:
        one.session("a", "claude", "", "s9", where=home)
    (home / "projects" / "p").mkdir(parents=True)
    (home / "projects" / "p" / "s9.jsonl").write_text("{}\n")

    back = unbundle(_away(one.path, tmp_path))

    (session,) = sessions(back)
    events = map(json.loads, (back / session.record).read_bytes().splitlines())
    (written_home,) = (row["where"] for row in events if row["event"] == "opened")
    assert written_home == session.where == f"{SESSIONS}/claude"
    assert (back / SESSIONS / "claude" / "projects" / "p" / "s9.jsonl").is_file()


def test_a_chat_an_earlier_humanize_kept_as_an_epic_reads_back_in_as_a_chat(
    world: World, tmp_path: Path
) -> None:
    from hmz.runtime.epic import CHATTED, JOURNAL, chats, every

    workspace = tmp_path / "project"
    workspace.mkdir()
    # As an earlier Humanize began one, when a chat was an epic: of kind `chat`.
    with Epic("ralph", "hi", workspace) as one:
        pass
    written = (
        (one.path / JOURNAL).read_text().replace('"kind": "flow"', '"kind": "chat"')
    )
    assert '"kind": "chat"' in written
    (one.path / JOURNAL).write_text(written)
    landed = _away(one.path, tmp_path)

    back = unbundle(landed)

    # Among the chats of its workspace, by its name, its record as it was under a chat's.
    assert back == one.path.parents[2] / "chats" / one.path.parent.name / one.path.name
    assert (chats(), every()) == ([back], [])
    assert not (back / JOURNAL).exists()
    assert (back / CHATTED).read_text().startswith(written)
    ran = read(back)
    assert ran is not None
    assert (ran.kind, ran.flow, ran.task) == ("chat", "", "hi")
    # And is here already, read in a second time.
    with pytest.raises(ValueError, match=f"{back.name} is already here, at {back}"):
        unbundle(landed)
    assert not one.path.parent.exists()


def test_a_run_whose_workspace_is_not_here_cannot_be_picked_up(
    world: World, ran: Path, tmp_path: Path
) -> None:
    back = unbundle(_away(ran, tmp_path))
    (tmp_path / "project").rename(tmp_path / "elsewhere")

    assert "is not on this machine" in foreign(back)
    assert not picks_up(back)


def test_a_run_whose_commit_the_repository_has_not_got_cannot_be_picked_up(
    world: World, ran: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    back = unbundle(_away(ran, tmp_path))

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 128 if "cat-file" in argv else 0)

    monkeypatch.setattr(subprocess, "run", run)

    assert "has no commit abc123" in foreign(back)
    assert not picks_up(back)


def test_an_imported_run_exported_again_says_the_commit_it_was_on(
    world: World, ran: Path, tmp_path: Path
) -> None:
    back = unbundle(_away(ran, tmp_path))
    world.head = "def456"

    _, manifest = bundle(back, tmp_path / "again.hmzepic")

    assert manifest["workspace"]["head"] == "abc123"


def test_a_run_not_imported_is_foreign_to_nothing(world: World, ran: Path) -> None:
    assert foreign(ran) == ""
    assert world.ran == []


def test_a_resumed_import_exports_its_kept_logs_and_the_new_local_session(
    world: World, tmp_path: Path
) -> None:
    home = tmp_path / "cli-home"
    with Epic("", "before", tmp_path, kind="chat") as chat:
        chat.session("a", "claude", "", "kept")

    kept = chat.keeps / "claude" / "projects" / "p" / "kept.jsonl"
    kept.parent.mkdir(parents=True)
    kept.write_text("kept")
    project = home / "projects" / "other"
    project.mkdir(parents=True)
    (project / "new.jsonl").write_text("opened here")
    linked = kept.parent.parent / "linked"
    linked.mkdir()
    (linked / "kept.jsonl").symlink_to(project / "new.jsonl")
    assert list(exporting.logged(chat.path)["a-claude@local-kept"]) == [
        "projects/p/kept.jsonl"
    ]

    (chat.path / MANIFEST).write_text("{}")
    note(chat.path, "imported")
    with Epic("", "again", tmp_path, kind="chat", reopens=chat.path) as resumed:
        resumed.session("a", "claude", "", "new", where=home)

    archive, _ = bundle(chat.path, tmp_path)
    prefix = f"{chat.path.name}/{SESSIONS}/"
    assert {
        path: data
        for path, data in _members(archive).items()
        if path.startswith(prefix)
    } == {
        f"{prefix}a-claude@local-kept/projects/p/kept.jsonl": b"kept",
        f"{prefix}a-claude@local-new/projects/other/new.jsonl": b"opened here",
    }


def _archive(at: Path, *members: tuple[str, bytes | None]) -> Path:
    """A gzipped tar holding each of `members`, a file or -- for None -- a link."""
    with tarfile.open(at, "w:gz") as writing:
        for name, said in members:
            held = tarfile.TarInfo(name)
            if said is None:
                held.type, held.linkname = tarfile.SYMTYPE, "/etc/passwd"
                writing.addfile(held)
            else:
                held.size = len(said)
                writing.addfile(held, io.BytesIO(said))
    return at


_BEGAN = b'{"event": "began", "workspace": "/somewhere"}\n'
_MANIFEST = ("e/manifest.json", b"{}")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", None),  # The absolute path of the test's outside directory.
        ("name", "../outside"),
        ("where", "../outside"),
        ("where", JOURNAL),
        ("where", "."),
        ("session", "s[12]"),
        ("backend", "cli/subdir"),
        ("epic", "../child"),
    ],
)
def test_an_invalid_path_in_a_child_record_refuses_the_whole_import(
    tmp_path: Path, field: str, value: str | None
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "keep"
    marker.write_bytes(b"unchanged")
    record = "epic.child_1.jsonl"
    event = (
        {"event": "called"}
        if field == "epic"
        else {"event": "opened", "name": "local", "backend": "claude", "session": "s1"}
    )
    event[field] = str(outside) if value is None else value
    archive = _archive(
        tmp_path / "run.hmzepic",
        (
            f"e/{JOURNAL}",
            json.dumps({"event": "began", "workspace": str(tmp_path)}).encode() + b"\n",
        ),
        _MANIFEST,
        (f"e/{record}", json.dumps(event).encode() + b"\n"),
    )

    with pytest.raises(ValueError, match=rf"\b{event['event']}\.{field}\b") as refused:
        unbundle(archive)

    assert record in str(refused.value)
    assert not under(tmp_path).exists()
    assert list(outside.iterdir()) == [marker]
    assert marker.read_bytes() == b"unchanged"


@pytest.mark.parametrize(
    ("members", "why"),
    [
        ((("e/epic.jsonl", _BEGAN), ("f/manifest.json", b"{}")), "exactly one epic"),
        ((("e/epic.jsonl", _BEGAN),), "no manifest.json"),
        ((_MANIFEST,), "no epic.jsonl"),
        ((("e/epic.jsonl", _BEGAN), _MANIFEST, ("e/x", None)), "not a file"),
        ((("e/epic.jsonl", _BEGAN), _MANIFEST, ("e/../x", b"x")), "not a file in it"),
        ((("../epic.jsonl", _BEGAN), ("../manifest.json", b"{}")), "named '..'"),
        ((("/epic.jsonl", _BEGAN), ("/manifest.json", b"{}")), "named ''"),
        ((("e/epic.jsonl", b'{"event": "began"}\n'), _MANIFEST), "no workspace"),
        # A record is read whole, as anything here reads one, or the epic is not imported.
        ((("e/epic.jsonl", _BEGAN[:-1]), _MANIFEST), "cannot be read"),
        ((("e/epic.jsonl", _BEGAN + b"{half\n"), _MANIFEST), "cannot be read"),
    ],
)
def test_anything_but_one_plain_epic_is_refused(
    tmp_path: Path, members: tuple[tuple[str, bytes | None], ...], why: str
) -> None:
    with pytest.raises(ValueError, match=why):
        unbundle(_archive(tmp_path / "x.hmzepic", *members))
    assert not (tmp_path / "x").exists()
    assert not (tmp_path.parent / "x").exists()


def test_what_is_not_a_bundle_is_refused(tmp_path: Path) -> None:
    (tmp_path / "x.hmzepic").write_text("not gzip")
    with pytest.raises(ValueError, match="not a bundle"):
        unbundle(tmp_path / "x.hmzepic")
    whole = _archive(
        tmp_path / "y.hmzepic", ("e/epic.jsonl", _BEGAN * 999), _MANIFEST
    ).read_bytes()
    (tmp_path / "y.hmzepic").write_bytes(whole[:40] + b"\xff" * 40 + whole[80:])
    with pytest.raises(ValueError, match="not a bundle"):
        unbundle(tmp_path / "y.hmzepic")
    with pytest.raises(ValueError, match="could not be imported"):
        unbundle(tmp_path / "gone.hmzepic")
    with pytest.raises(ValueError, match=r"not a \.hmzepic"):
        unbundle(tmp_path / "x.epic.tar.gz")


def test_an_epic_laid_out_as_files_reads_back_in_as_a_bundle_does(
    world: World, ran: Path, tmp_path: Path
) -> None:
    before = read(ran)
    assert before is not None
    unpacked(ran, tmp_path / "held" / ran.name)
    shutil.rmtree(ran)

    back = placed(tmp_path / "held" / ran.name, "there")

    assert back == ran
    after = read(back)
    assert after is not None
    # And says when it was read in, which is the last its record was written.
    assert after == before._replace(
        task=f"fix it with {REDACTED}",
        title=f"fix it with {REDACTED}",
        updated=after.updated,
    )
    assert after.updated >= before.updated
    last = json.loads((back / "epic.jsonl").read_text().splitlines()[-1])
    assert (last["event"], last["from"], last["head"]) == (
        "imported",
        "there",
        "abc123",
    )
    assert (tmp_path / "held" / ran.name / MANIFEST).is_file()
    with pytest.raises(ValueError, match="already here"):
        placed(tmp_path / "held" / ran.name, "there")


def test_an_epic_laid_out_with_a_link_in_it_is_refused(tmp_path: Path) -> None:
    held = tmp_path / "e"
    held.mkdir()
    (held / "epic.jsonl").write_bytes(_BEGAN)
    (held / MANIFEST).write_text("{}")
    (held / "x").symlink_to("/etc/passwd")

    with pytest.raises(ValueError, match="not a file"):
        placed(held, "there")
    (held / "x").unlink()
    (held / MANIFEST).unlink()
    with pytest.raises(ValueError, match=r"no manifest\.json"):
        placed(held, "there")


def test_a_plain_bundle_lists_the_files_a_run_registered(
    ran: Path, tmp_path: Path
) -> None:
    kept = artifacts.stored(ran, "a.bin", b"the bytes")
    note(ran, "artifact", name=kept.name, size=kept.size, digest=kept.digest)

    landed, manifest = bundle(ran, tmp_path / "without.hmzepic")

    assert manifest["artifacts"]["records"] == [
        {"name": "a.bin", "size": len(b"the bytes"), "digest": kept.digest}
    ]
    assert manifest["artifacts"]["carried"] == []
    assert manifest["artifacts"]["omitted"] == []
    with tarfile.open(landed, "r:gz") as reading:
        assert all(not one.name.endswith(kept.digest) for one in reading.getmembers())


def test_artifact_bytes_are_carried_only_when_asked(ran: Path, tmp_path: Path) -> None:
    kept = artifacts.stored(ran, "a.bin", b"the bytes")
    note(ran, "artifact", name=kept.name, size=kept.size, digest=kept.digest)

    landed, manifest = bundle(ran, tmp_path / "with.hmzepic", artifacts=True)

    assert manifest["artifacts"]["carried"] == [
        {"digest": kept.digest, "size": len(b"the bytes"), "names": ["a.bin"]}
    ]
    assert manifest["artifacts"]["omitted"] == []
    held = _members(landed)
    assert held[f"{ran.name}/artifacts/{kept.digest}"] == b"the bytes"


def test_bytes_registered_twice_are_carried_once(ran: Path, tmp_path: Path) -> None:
    one = artifacts.stored(ran, "chart.png", b"same bytes")
    two = artifacts.stored(ran, "chart-copy.png", b"same bytes")
    for kept in (one, two):
        note(ran, "artifact", name=kept.name, size=kept.size, digest=kept.digest)

    landed, manifest = bundle(ran, tmp_path / "twice.hmzepic", artifacts=True)

    assert one.digest == two.digest
    assert manifest["artifacts"]["carried"] == [
        {
            "digest": one.digest,
            "size": len(b"same bytes"),
            "names": ["chart.png", "chart-copy.png"],
        }
    ]
    held = _members(landed)
    assert [name for name in held if name.endswith(one.digest)] == [
        f"{ran.name}/artifacts/{one.digest}"
    ]


def test_a_file_registered_inside_a_called_flow_is_carried(
    ran: Path, tmp_path: Path
) -> None:
    kept = artifacts.stored(ran, "inner.bin", b"the call's bytes")
    child = ran / "epic.inner_ab12.jsonl"
    child.write_text(
        json.dumps({"event": "began", "at": "2026-01-01T00:00:00Z", "flow": "inner"})
        + "\n"
        + json.dumps(
            {
                "event": "artifact",
                "at": "2026-01-01T00:00:01Z",
                "name": kept.name,
                "size": kept.size,
                "digest": kept.digest,
            }
        )
        + "\n"
    )

    landed, manifest = bundle(ran, tmp_path / "inner.hmzepic", artifacts=True)

    assert {"name": "inner.bin", "size": kept.size, "digest": kept.digest} in (
        manifest["artifacts"]["records"]
    )
    assert manifest["artifacts"]["carried"] == [
        {"digest": kept.digest, "size": kept.size, "names": ["inner.bin"]}
    ]
    assert (
        _members(landed)[f"{ran.name}/artifacts/{kept.digest}"] == b"the call's bytes"
    )


def test_a_damaged_blob_is_reported_and_left_out(ran: Path, tmp_path: Path) -> None:
    kept = artifacts.stored(ran, "a.bin", b"the bytes")
    note(ran, "artifact", name=kept.name, size=kept.size, digest=kept.digest)
    (ran / "artifacts" / kept.digest).write_bytes(b"not the bytes")

    landed, manifest = bundle(ran, tmp_path / "damaged.hmzepic", artifacts=True)

    assert manifest["artifacts"]["carried"] == []
    assert manifest["artifacts"]["omitted"] == [
        {"digest": kept.digest, "reason": "damaged", "names": ["a.bin"]}
    ]
    shutil.rmtree(ran)
    back = unbundle(landed)
    assert [kept.name for kept in artifacts.listed(back)] == ["a.bin"]
    assert not (back / "artifacts" / kept.digest).exists()


def test_a_missing_blob_is_reported_and_left_out(ran: Path, tmp_path: Path) -> None:
    kept = artifacts.stored(ran, "a.bin", b"the bytes")
    note(ran, "artifact", name=kept.name, size=kept.size, digest=kept.digest)
    (ran / "artifacts" / kept.digest).unlink()

    landed, manifest = bundle(ran, tmp_path / "missing.hmzepic", artifacts=True)

    assert manifest["artifacts"]["carried"] == []
    assert manifest["artifacts"]["omitted"] == [
        {"digest": kept.digest, "reason": "missing", "names": ["a.bin"]}
    ]
    shutil.rmtree(ran)
    assert unbundle(landed).is_dir()


def test_a_bundle_with_bytes_reads_back_in_with_them(ran: Path, tmp_path: Path) -> None:
    one = artifacts.stored(ran, "chart.png", b"same bytes")
    two = artifacts.stored(ran, "chart-copy.png", b"same bytes")
    for kept in (one, two):
        note(ran, "artifact", name=kept.name, size=kept.size, digest=kept.digest)

    landed, _ = bundle(ran, tmp_path / "carried.hmzepic", artifacts=True)
    shutil.rmtree(ran)
    back = unbundle(landed)

    assert [kept.name for kept in artifacts.listed(back)] == [
        "chart.png",
        "chart-copy.png",
    ]
    assert (back / "artifacts" / one.digest).read_bytes() == b"same bytes"


def _bad_bundle(
    tmp_path: Path,
    *,
    members: list[tuple[str, bytes]],
    records: list[dict[str, Any]] | None = None,
    carried: list[dict[str, Any]] | None = None,
    omitted: list[dict[str, Any]] | None = None,
    artifacts_field: object = "dict",
) -> Path:
    manifest: dict[str, Any] = {
        "workspace": {"path": str(tmp_path / "ws"), "head": ""},
    }
    if artifacts_field == "list":
        manifest["artifacts"] = []
    else:
        manifest["artifacts"] = {
            "records": records or [],
            "carried": carried or [],
            "omitted": omitted or [],
        }
    at = tmp_path / "e.hmzepic"
    with tarfile.open(at, "w:gz") as writing:

        def put(name: str, data: bytes) -> None:
            held = tarfile.TarInfo(name)
            held.size = len(data)
            writing.addfile(held, io.BytesIO(data))

        put("e/manifest.json", json.dumps(manifest).encode())
        put("e/epic.jsonl", _BEGAN)
        for name, data in members:
            put(name, data)
    return at


def test_a_member_the_manifest_does_not_list_is_refused(tmp_path: Path) -> None:
    other = hashlib.sha256(b"other bytes").hexdigest()
    at = _bad_bundle(tmp_path, members=[(f"e/artifacts/{other}", b"other bytes")])
    with pytest.raises(ValueError, match="does not list"):
        unbundle(at)


def test_a_member_is_judged_by_where_it_lands_not_by_its_spelling(
    tmp_path: Path,
) -> None:
    other = hashlib.sha256(b"other bytes").hexdigest()
    at = _bad_bundle(tmp_path, members=[(f"e/./artifacts/{other}", b"other bytes")])
    with pytest.raises(ValueError, match="does not list"):
        unbundle(at)


def test_the_same_blob_twice_is_refused(tmp_path: Path) -> None:
    blob = b"same bytes"
    digest = hashlib.sha256(blob).hexdigest()
    at = _bad_bundle(
        tmp_path,
        members=[
            (f"e/artifacts/{digest}", blob),
            (f"e/./artifacts/{digest}", blob),
        ],
        records=[{"name": "a.bin", "size": len(blob), "digest": digest}],
        carried=[{"digest": digest, "size": len(blob), "names": ["a.bin"]}],
    )
    with pytest.raises(ValueError, match="twice"):
        unbundle(at)


def test_a_bundle_that_says_it_carries_bytes_it_has_not_is_refused(
    tmp_path: Path,
) -> None:
    blob = b"same bytes"
    digest = hashlib.sha256(blob).hexdigest()
    at = _bad_bundle(
        tmp_path,
        members=[],
        records=[{"name": "a.bin", "size": len(blob), "digest": digest}],
        carried=[{"digest": digest, "size": len(blob), "names": ["a.bin"]}],
    )
    with pytest.raises(ValueError, match="says it carries"):
        unbundle(at)


def test_bytes_that_are_not_what_was_recorded_are_refused(tmp_path: Path) -> None:
    blob = b"same bytes"
    digest = hashlib.sha256(blob).hexdigest()
    at = _bad_bundle(
        tmp_path,
        members=[(f"e/artifacts/{digest}", b"same bytez")],
        records=[{"name": "a.bin", "size": len(blob), "digest": digest}],
        carried=[{"digest": digest, "size": len(blob), "names": ["a.bin"]}],
    )
    with pytest.raises(ValueError, match="not the bytes"):
        unbundle(at)


def test_a_malformed_manifest_is_a_bad_bundle_not_a_crash(tmp_path: Path) -> None:
    at = _bad_bundle(tmp_path, members=[], artifacts_field="list")
    with pytest.raises(ValueError, match="artifacts"):
        unbundle(at)


def test_a_backup_holding_artifact_bytes_is_refused(tmp_path: Path) -> None:
    blob = b"same bytes"
    digest = hashlib.sha256(blob).hexdigest()
    epic = tmp_path / "epic-1"
    (epic / "artifacts").mkdir(parents=True)
    (epic / "epic.jsonl").write_text(_BEGAN.decode())
    (epic / "manifest.json").write_text("{}")
    (epic / "artifacts" / digest).write_bytes(blob)

    with pytest.raises(ValueError, match="backup never carries"):
        placed(epic, "somewhere")
