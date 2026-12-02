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
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import backends, providers
from hmz.runtime import artifacts, exporting
from hmz.runtime.epic import (
    RESUME,
    SESSIONS,
    TRACES,
    Drove,
    Epic,
    foreign,
    logs,
    note,
    picks_up,
    read,
    sessions,
)
from hmz.runtime.exporting import (
    MANIFEST,
    REDACTED,
    TRANSCRIPT,
    bundle,
    placed,
    plain,
    sized,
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


@pytest.mark.parametrize(
    ("count", "said"),
    [
        (0, "0 B"),
        (999, "999 B"),
        (1000, "1.0 kB"),
        (1400, "1.4 kB"),
        (912_000, "912 kB"),
        (1_400_000, "1.4 MB"),
        (12_000_000, "12 MB"),
        (5 * 10**12, "5.0 TB"),
        (5 * 10**15, "5000 TB"),
    ],
)
def test_a_size_is_three_digits_and_a_unit(count: int, said: str) -> None:
    assert sized(count) == said


def test_what_is_struck_is_said_in_words() -> None:
    assert all(isinstance(one, str) and one for one in exporting.STRUCK)
    assert exporting.BUNDLE.format(epic="x") == "x.hmzepic"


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
        (one.resume).write_text('{"t": "call"}\n')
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
    assert [one.name for one in back.parent.iterdir()] == [ran.name]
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
    assert session.where == f"{SESSIONS}/claude"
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


# ------------------------------------------------------------------ artifacts


def _png(width: int, height: int) -> bytes:
    """A PNG header, which is all it takes to know how big one is."""
    import struct

    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x06\x00\x00\x00"
        + b"\x00" * 8
    )


def _pictured(ran: Path, tmp_path: Path) -> bytes:
    """Writes one picture in the run's workspace and records it as an artifact of it."""
    workspace = tmp_path / "project"
    (workspace / "out").mkdir(parents=True, exist_ok=True)
    picture = _png(6, 4)
    (workspace / "out" / "pic.png").write_bytes(picture)
    note(
        ran,
        "artifact",
        flow="ralph",
        **artifacts.describe(workspace, "out/pic.png").said(),
    )
    return picture


def test_artifacts_ride_along_in_the_bundle_the_manifest_lists(
    world: World, ran: Path, tmp_path: Path
) -> None:
    picture = _pictured(ran, tmp_path)

    landed, manifest = bundle(ran, tmp_path)
    members = _members(landed)
    name = ran.name
    under = f"{name}/artifacts/out/pic.png"

    assert members[under] == picture
    assert "artifacts/out/pic.png" in manifest["held"]
    assert manifest["held"][-1] == MANIFEST
    (one,) = manifest["artifacts"]
    assert (one["path"], one["kind"], one["media"]) == (
        "out/pic.png",
        "image",
        "image/png",
    )
    assert one["size"] == len(picture)
    assert one["sha256"] == hashlib.sha256(picture).hexdigest()
    assert one["preview"] == {"width": 6, "height": 4}
    assert one["flow"] == "ralph"


def test_a_text_artifact_is_scrubbed_as_the_records_are(
    world: World, ran: Path, tmp_path: Path
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir(exist_ok=True)
    (workspace / "a.svg").write_text(
        '<svg width="2" height="3"><desc>ghp_abcdefghijklmnopqr</desc></svg>'
    )
    note(
        ran,
        "artifact",
        flow="ralph",
        **artifacts.describe(workspace, "a.svg").said(),
    )

    landed, _ = bundle(ran, tmp_path)
    held = _members(landed)[f"{ran.name}/artifacts/a.svg"].decode()

    assert "ghp_" not in held
    assert REDACTED in held


def test_unpacked_lays_out_the_artifacts_as_bytes(
    world: World, ran: Path, tmp_path: Path
) -> None:
    picture = _pictured(ran, tmp_path)

    unpacked(ran, tmp_path / "out")

    assert (tmp_path / "out" / "artifacts" / "out" / "pic.png").read_bytes() == picture


def test_a_bundle_carries_its_artifacts_back_in(
    world: World, ran: Path, tmp_path: Path
) -> None:
    picture = _pictured(ran, tmp_path)

    back = unbundle(_away(ran, tmp_path))

    assert back == ran
    assert (back / "artifacts" / "out" / "pic.png").read_bytes() == picture
    (one,) = artifacts.kept(back).values()
    assert (one["path"], one["sha256"]) == (
        "out/pic.png",
        hashlib.sha256(picture).hexdigest(),
    )
