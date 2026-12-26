"""`runs.*`: epics read, carried away and brought in."""

from __future__ import annotations

import base64
import contextlib
import datetime
import gzip
import hashlib
import io
import json
import platform
import random
import shutil
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from records import Record, began, journal, odd
from sides import Side

from . import Meant, case, puts

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Session

ONE = "20260102T000000.000Z-aaaaaa"
TWO = "20260103T000000.000Z-bbbbbb"
THREE = "20260104T000000.000Z-cccccc"
FOUR = "20260105T000000.000Z-dddddd"
DONE = {"event": "ended", "at": "2026-01-02T00:00:09.000Z", "how": "done"}
SPENT = {
    "event": "usage",
    "at": DONE["at"],
    "cost": 0.25,
    "output_tokens": 1200,
    "seconds": 61.0,
}


def written(on: Side) -> list[str]:
    """Epics of every kind a reader tells apart, by name."""
    names = [f"20260101T0000{n:02}.000Z-aaaaaa" for n in range(12)]
    where = str(on.project)
    Record(on, names[0], began(on), SPENT, DONE)
    one = Record(on, names[1], began(on, resumable=True, ref="ralph"), SPENT)
    one.holds("resume.jsonl", journal(None, 1, [2]))
    one.says(DONE | {"how": "stopped"})
    two = Record(
        on, names[2], began(on, resumable=True, picked_up=names[1], spent_before=0.25)
    )
    two.holds("resume.jsonl", journal(None, 2))
    one.holds(".taken", f"{names[2]}\n")
    three = Record(on, names[3], began(on, task="Straße", flow="loop", backup=["own"]))
    three.says(
        {"event": "opened", "at": "2026-01-02T00:00:01.000Z", "agent": "builder",
         "backend": "claude", "provider": "work", "session": "s1", "name": "builder-claude@work-s1",
         "where": "sessions/builder-claude@work-s1"},
        {"event": "called", "at": "2026-01-02T00:00:02.000Z", "flow": "inner", "task": "t",
         "epic": "epic.inner.1.jsonl"},
        {"event": "returned", "at": "2026-01-02T00:00:03.000Z", "epic": "epic.inner.1.jsonl",
         "how": "done"},
        {"event": "backed", "at": "2026-01-02T00:00:04.000Z", "to": "own", "ok": False,
         "error": "no", "why": "end"},
        DONE | {"how": "failed", "error": "it broke"},
    )  # fmt: skip
    three.says(
        began(on, flow="inner"),
        {"event": "opened", "at": "2026-01-02T00:00:02.500Z", "agent": "", "backend": "codex",
         "provider": "", "session": "s2", "name": "agent-codex@local-s2", "harness": "self"},
        DONE,
        record="epic.inner.1.jsonl",
    )  # fmt: skip
    Record(on, names[4], began(on), "not a line\n")
    Record(on, names[5], began(on), '{"event": "usage", "cost": 1')
    Record(on, names[6])
    Record(on, names[7], began(on, ai=True))
    folderless = on.root / "state/hmz/nofolder/tmpabcdefgh"
    Record(
        on, names[8], began(on, workspace=str(folderless)), DONE, where=str(folderless)
    )
    Record(on, names[9], began(on), {"event": "migrated"}, DONE)
    three = Record(on, "20260101T000012.000Z-aaaaaa", began(on, resumable=True), DONE)
    three.holds("resume.jsonl", journal(None, {"a": 1}))
    names.append(three.at.name)
    imported = {"event": "imported", "from": f"{names[10]}.hmzepic", "head": "abc"}
    Record(on, names[10], began(on, resumable=True), DONE, imported)
    Record(on, names[11], began(on, kind="chat", flow=""), DONE)
    Record(
        on,
        "20260101T000099.000Z-cccccc",
        began(on, kind="chat", flow=""),
        SPENT,
        chat=True,
    )
    assert where
    return names


@case()
def listed(on: Side) -> None:
    written(on)
    client = on.start()
    client.call("runs.list")
    client.call("runs.list", workspace=str(on.project))
    client.call("runs.list", workspace=str(on.root / "nowhere"))
    client.call("runs.list", workspace="here")
    client.call("runs.list", offset=1, limit=2)
    client.call("runs.list", offset=99)
    for status in ("done", "failed", "stopped", "running", "unfinished", "what"):
        client.call("runs.list", status=status, limit=1)
    client.call("runs.list", flow="loop")
    client.call("runs.list", flow="chat")
    client.call("runs.list", q="STRASSE")
    client.call("runs.list", q="000001")
    for limit in (0, 201):
        client.call("runs.list", limit=limit)
    client.call("runs.list", offset=-1)


@case()
def shown(on: Side) -> None:
    names = written(on)
    client = on.start()
    for one in [*names, "none", "", "..", "../x", "20260101T000099.000Z-cccccc"]:
        client.call("runs.get", name=one)


@case(unrecorded="it is counted back from today")
def used(on: Side) -> None:
    written(on)
    client = on.start()
    for days in (0, 366):
        client.call("runs.usage", days=days)
    client.call("runs.usage", workspace="here")
    ended = client.call("runs.usage", days=365)["ended"]
    on.says("counted", sum(ended.values()) > 0)


def random_records(seed: int) -> Callable[[Side], None]:
    """Epics of random lines, each read every way there is."""

    def does(on: Side) -> None:
        chance = random.Random(seed)  # noqa: S311 -- records to compare, not keys
        names: list[str] = []
        for n in range(40):
            name = f"20260101T00{n:02}00.000Z-aaaaaa"
            odd(on, chance, name, names)
            names.append(name)
        client = on.start()
        client.call("runs.list", limit=200)
        client.call("runs.list", workspace=str(on.project), limit=200)
        for one in names:
            client.call("runs.get", name=one)
            client.call("runs.artifacts", name=one)

    does.__module__, does.__name__ = __name__, f"random_{seed}"
    return does


for _seed in range(3):
    case()(random_records(_seed))


@case()
def artifacts(on: Side) -> None:
    epic = Record(on, ONE, began(on))
    whole = epic.registers("report.html", b"<p>")
    epic.registers("a\u202eb\n.txt", b"odd")
    epic.registers("again.html", b"<p>")
    longer = epic.registers("longer.bin", b"12345")
    epic.holds(f"artifacts/{longer}", b"123456")
    other = epic.registers("other.json", b"{}")
    epic.holds(f"artifacts/{other}", b"[]")
    gone = epic.registers("gone.png", b"png")
    (epic.at / "artifacts" / gone).unlink()
    link = epic.registers("link", b"linked")
    (epic.at / "artifacts" / link).unlink()
    (epic.at / "artifacts" / link).symlink_to(on.root / "home")
    epic.registers("inner.csv", b"1,2", record="epic.inner.1.jsonl")
    client = on.start()
    client.call("runs.artifacts", name=ONE)
    client.call("runs.artifacts", name="none")
    for digest in (
        whole,
        longer,
        other,
        gone,
        link,
        "0" * 64,
        "no",
        whole.upper(),
        "../x",
    ):
        client.call("runs.artifact", name=ONE, digest=digest)
    client.call("runs.artifact", name="none", digest=whole)


def fetched(client: Session, handle: str) -> bytes:
    said, offset = b"", 0
    while True:
        read = client.call("files.read", handle=handle, offset=offset, length=1 << 20)
        # The bytes of an archive are nobody's twice: what is in it is compared.
        client._kept.pop()  # noqa: SLF001
        said += base64.b64decode(read["data"])
        offset = len(said)
        if read["eof"]:
            return said


def held(archive: bytes) -> dict[str, Any]:
    """What an archive holds, its manifest read."""
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        found = {}
        for one in tar.getmembers():
            said = tar.extractfile(one)
            assert said is not None
            text = said.read().decode()
            found[one.name] = {
                "mode": one.mode,
                "owner": [one.uid, one.gid, one.uname, one.gname],
            }
            found[one.name]["said"] = (
                json.loads(text) if one.name.endswith("manifest.json") else text
            )
        return found


SECRET = "correct horse battery"


def bundling(on: Side) -> str:
    """An epic with a secret in all it holds, and one that goes on from it."""
    account = on.data / "hmz/providers/claude/work"
    account.mkdir(parents=True)
    (account / "provider.json").write_text(
        json.dumps(
            {"cli": "claude", "name": "work", "env": {"ANTHROPIC_API_KEY": SECRET}}
        )
    )
    epic = Record(
        on,
        ONE,
        began(on, task=f"use {SECRET} at https://me:pass@host/x", resumable=True),
    )
    session = "builder-claude@work-s1"
    epic.says(
        {"event": "opened", "at": "2026-01-02T00:00:01.000Z", "agent": "builder",
         "backend": "claude", "provider": "work", "session": "s1", "name": session,
         "where": f"sessions/{session}"},
    )  # fmt: skip
    log = json.dumps(
        {
            "text": f"Bearer {'k' * 24} and sk-{'a' * 20}",
            "api_key": "abc",
            "said": SECRET,
        }
    )
    epic.holds(f"sessions/{session}/projects/p/s1.jsonl", log + "\n")
    epic.holds(f"sessions/{session}/settings.json", json.dumps({"token": SECRET}))
    epic.holds("resume.jsonl", journal(None, SECRET))
    epic.holds("profile.jsonl", json.dumps({"argv": ["x", f"--token={SECRET}"]}) + "\n")
    epic.holds("traces/t.trace.json", json.dumps({"traceEvents": [], "of": SECRET}))
    epic.registers("out.txt", b"made")
    gone = epic.registers("gone.txt", b"gone")
    (epic.at / "artifacts" / gone).unlink()
    epic.holds("notes.txt", "never carried")
    epic.says(SPENT, DONE)
    return ONE


NO_PYTHON = (
    "who made it, which is no Python and has none of its C library's version to say"
)


#: What Python says of the machine besides.
LIBC = f"-with-{''.join(platform.libc_ver())}"


def by_the_other(said: str) -> object:
    """What one of the two says made it, where the other did."""
    turned = {"<version>": "", f"<machine>{LIBC}": "<machine>"}
    return {**turned, **{to: of for of, to in turned.items()}}.get(said)


def made_by(at: str) -> dict[str, Meant]:
    """What a manifest told at a place says of what made it."""
    return {f"{at}/python": (NO_PYTHON, ""), f"{at}/machine": (NO_PYTHON, "<machine>")}


BUNDLED = made_by(r"/calls/\d+/found/(files/)?<stamp \d+>/manifest\.json/said")
#: The same, as it is kept.
KEPT: dict[str, Meant] = {
    r"/files/data/hmz/(epics|chats)/<root>-project/<stamp \d+>/manifest\.json/text": (
        NO_PYTHON,
        puts(
            (r'"python": "<version>"', '"python": ""'),
            (r'"machine": "<machine>-with-glibc[\d.]+"', '"machine": "<machine>"'),
        ),
    )
}


@case(drives=True, differs=BUNDLED)
def bundled(on: Side) -> None:
    name = bundling(on)
    client = on.start()
    for artifacts in (False, True):
        said = client.call("runs.bundle", name=name, artifacts=artifacts)
        client._kept.pop()  # noqa: SLF001
        archive = fetched(client, said["handle"])
        found = held(archive)
        on.says(
            "bundle", {"files": found, "named": said["filename"], "type": said["type"]}
        )
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            members = [[one.name, one.type.decode()] for one in tar]
        on.says("in order", members)
        on.says(
            "told as written", said["manifest"] == found[f"{ONE}/manifest.json"]["said"]
        )
        on.says("sized", said["size"] == len(archive))
        on.says("struck", SECRET not in json.dumps(found))
    client.call("runs.bundle", name="none")


@case(
    drives=True,
    unrecorded="needs both daemons",
    differs={
        r"/files/data/hmz/epics/<root>-project/<stamp \d+>/manifest\.json/text": (
            "each is brought what the other made, and keeps who made it",
            puts(
                (r'"python": ""', '"python": "<version>"'),
                (
                    r'"machine": "<machine>"',
                    f'"machine": "<machine>{LIBC}"',
                ),
            ),
        )
    },
)
def crossed(on: Side) -> None:
    """A bundle the other daemon made is brought in here."""
    with Side("rust" if on.side == "python" else "python") as other:
        bundling(other)
        client = other.start()
        said = client.call("runs.bundle", name=ONE, artifacts=True)
        archive = fetched(client, said["handle"])
        workspace = str(other.project)
    # Where it ran is a directory of the other's home, put as this one's.
    at = on.root / f"{ONE}.hmzepic"
    at.write_bytes(moved(archive, workspace, on))
    client = on.start()
    client.call("runs.import", path=str(at))
    client.call("runs.get", name=ONE)
    client.call("runs.artifacts", name=ONE)
    client.call("runs.import", path=str(at))


def moved(archive: bytes, workspace: str, on: Side) -> bytes:
    """A bundle of an epic of another workspace, as if that had been the case's project."""
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        members = {one.name: tar.extractfile(one).read() for one in tar.getmembers()}  # type: ignore[union-attr]
    here = str(on.project).encode()
    return packed({k: v.replace(workspace.encode(), here) for k, v in members.items()})


def packed(members: dict[str, bytes], *also: tuple[tarfile.TarInfo, bytes]) -> bytes:
    said = io.BytesIO()
    with tarfile.open(fileobj=said, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, 1_700_000_000
            tar.addfile(info, io.BytesIO(data))
        for info, data in also:
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return said.getvalue()


def lines(*said: Any) -> bytes:
    return "".join(json.dumps(one) + "\n" for one in said).encode()


def whole(on: Side, name: str, **also: Any) -> dict[str, bytes]:
    manifest = {"run": {}, "workspace": {"at": str(on.project), "head": "abc"}}
    return {
        f"{name}/epic.jsonl": lines(began(on, **also), DONE),
        f"{name}/manifest.json": json.dumps(manifest).encode(),
    }


@case()
def imported(on: Side) -> None:
    client = on.start()

    def brings(archive: bytes, name: str = "x.hmzepic") -> None:
        at = on.root / "tmp" / name
        at.write_bytes(archive)
        client.call("runs.import", path=str(at))

    brings(packed(whole(on, ONE)))
    brings(packed(whole(on, ONE)))
    client.call("runs.get", name=ONE)
    # One that goes on from it, over a handle.
    archive = packed(
        whole(on, TWO, resumable=True, picked_up=ONE)
        | {f"{TWO}/resume.jsonl": journal(None, 1).encode()}
    )
    made = client.call("files.create", name="two.hmzepic", size=len(archive))["handle"]
    # Of how long this home's path is.
    client._kept[-1]["params"]["size"] = "<size>"  # noqa: SLF001
    client.call(
        "files.write", handle=made, offset=0, data=base64.b64encode(archive).decode()
    )
    client._kept.pop()  # noqa: SLF001
    client.call("runs.import", handle=made)
    client.call("runs.import", handle=made)
    client.call("runs.get", name=TWO)
    # A session kept elsewhere, and a chat an earlier version recorded as an epic.
    session = {"event": "opened", "agent": "a", "backend": "claude", "session": "s", "name": "a-s",
               "provider": "", "where": "/home/x/.claude"}  # fmt: skip
    members = whole(on, THREE)
    members[f"{THREE}/epic.jsonl"] = lines(began(on), session, DONE)
    members[f"{THREE}/sessions/a-s/projects/p/s.jsonl"] = b"{}\n"
    brings(packed(members))
    client.call("runs.get", name=THREE)
    brings(packed(whole(on, FOUR, kind="chat", flow="")))
    client.call("runs.get", name=FOUR)


#: What the manifest of a bundle may be instead, as one that was cut short or written over is.
NO_JSON = (
    b"",
    b'{"run": {},\n "workspace": ',
    b'{"run": {},}',
    b'{"run": "\xc3\xa9" "x"}',
    b'{"run": "\xe2\x82"}',
    b"\0" * 64,
    b"[]",
)


@case(
    differs={
        "/calls/[2-5]/error/message": (
            "said in the words of what read the archive",
            r"x\.hmzepic is not a bundle Humanize can read: [a-z ]+\.",
        ),
    }
)
def refused(on: Side) -> None:
    """Everything that is no bundle leaves nothing behind."""
    client = on.start()
    codes: list[Any] = []

    def brings(what: str, archive: bytes, name: str = "x.hmzepic") -> None:
        at = on.root / "tmp" / name
        at.write_bytes(archive)
        said = client.call("runs.import", path=str(at))
        codes.append([what, said.get("error", {}).get("code"), "error" in said])

    def member(
        name: str, kind: bytes = tarfile.REGTYPE, link: str = ""
    ) -> tarfile.TarInfo:
        info = tarfile.TarInfo(name)
        info.type, info.linkname = kind, link
        return info

    good = whole(on, ONE)
    brings("another suffix", packed(good), "x.tar.gz")
    brings("no archive", b"nothing")
    brings("no tar", gzip.compress(b"nothing"))
    brings("empty", b"")
    brings("cut short", packed(good)[:-40])
    brings(
        "a link",
        packed(good, (member(f"{ONE}/l", tarfile.SYMTYPE, "/etc/passwd"), b"")),
    )
    brings("a hard link", packed(good, (member(f"{ONE}/l", tarfile.LNKTYPE, "x"), b"")))
    brings("a device", packed(good, (member(f"{ONE}/d", tarfile.CHRTYPE), b"")))
    brings("a pipe", packed(good, (member(f"{ONE}/d", tarfile.FIFOTYPE), b"")))
    brings("up", packed(good, (member(f"{ONE}/../x"), b"x")))
    brings("beside", packed(good, (member("other/x"), b"x")))
    brings("absolute", packed(good, (member("/etc/x"), b"x")))
    brings("two epics", packed(good | whole(on, TWO)))
    brings("hidden", packed(whole(on, ".x")))
    brings("up alone", packed(whole(on, "..")))
    for missing in ("epic.jsonl", "manifest.json"):
        brings(
            f"no {missing}",
            packed({k: v for k, v in good.items() if not k.endswith(missing)}),
        )
    brings("no workspace", packed(whole(on, ONE, workspace="")))
    brings("a relative workspace", packed(whole(on, ONE, workspace="x")))
    broken = good | {f"{ONE}/epic.jsonl": b"no\n"}
    brings("a record that is none", packed(broken))
    for where in ("../x", "sessions/../../x"):
        session = {"event": "opened", "agent": "a", "backend": "claude", "session": "s",
                   "name": "a-s", "where": where}  # fmt: skip
        brings(where, packed(good | {f"{ONE}/epic.jsonl": lines(began(on), session)}))
    for name in ("../x", "a/b", "", "..", ".x"):
        session = {"event": "opened", "agent": "a", "backend": "claude", "session": "s",
                   "name": name}  # fmt: skip
        brings(
            f"named {name}",
            packed(good | {f"{ONE}/epic.jsonl": lines(began(on), session)}),
        )
    for field, value in (
        ("name", "/x"),
        ("where", "epic.jsonl"),
        ("where", "."),
        ("session", "s[12]"),
        ("backend", "cli/subdir"),
        ("epic", "../x"),
    ):
        inner = {"agent": "a", "backend": "claude", "session": "s", "name": "a-s"} | {
            "event": "called" if field == "epic" else "opened", field: value,
        }  # fmt: skip
        child = {f"{ONE}/epic.inner.jsonl": lines(began(on), inner)}
        brings(f"a flow it called, whose {field} is {value}", packed(good | child))
    blob = b"made"
    digest = hashlib.sha256(blob).hexdigest()
    record = {"name": "out", "size": 4, "digest": digest}
    carried = {"digest": digest, "size": 4, "names": ["out"]}

    def carrying(what: str, held: Any, *blobs: tuple[str, bytes]) -> None:
        manifest = json.loads(good[f"{ONE}/manifest.json"]) | {"artifacts": held}
        members = good | {f"{ONE}/manifest.json": json.dumps(manifest).encode()}
        also = [(member(f"{ONE}/{name}"), data) for name, data in blobs]
        brings(what, packed(members, *also))

    own = (f"artifacts/{digest}", blob)
    carrying("unlisted", {"records": [record], "carried": [], "omitted": []}, own)
    carrying("missing", {"records": [record], "carried": [carried], "omitted": []})
    carrying(
        "twice", {"records": [record], "carried": [carried], "omitted": []}, own, own
    )
    carrying("other bytes", {"records": [record], "carried": [carried], "omitted": []},
             (own[0], b"edam"))  # fmt: skip
    carrying(
        "other size",
        {"records": [record], "carried": [carried | {"size": 5}], "omitted": []},
        own,
    )
    carrying(
        "listed twice",
        {"records": [record], "carried": [carried] * 2, "omitted": []},
        own,
    )
    carrying("both", {"records": [record], "carried": [carried],
                      "omitted": [{"digest": digest, "reason": "missing"}]}, own)  # fmt: skip
    carrying(
        "no reason",
        {"records": [record], "carried": [], "omitted": [{"digest": digest}]},
    )
    carrying("deeper", {"records": [record], "carried": [carried], "omitted": []},
             (f"{own[0]}/x", blob))  # fmt: skip
    carrying("another case", {"records": [record], "carried": [carried], "omitted": []},
             (f"Artifacts/{digest}", blob))  # fmt: skip
    carrying("too many", {"records": [record] * 257, "carried": [], "omitted": []})
    carrying(
        "too large",
        {"records": [record | {"size": 1 << 40}], "carried": [], "omitted": []},
    )
    carrying(
        "two sizes",
        {"records": [record, record | {"size": 5}], "carried": [], "omitted": []},
    )
    for held in (
        [],
        "x",
        {"records": {}},
        {"records": [1]},
        {"records": [{"name": 1}]},
    ):
        carrying(f"not {held}", held)
    for broken in NO_JSON:
        brings(
            "a manifest that is none", packed(good | {f"{ONE}/manifest.json": broken})
        )
    client.call("runs.import", path="x.hmzepic")
    client.call("runs.import", path=str(on.root / "none.hmzepic"))
    client.call("runs.import")
    client.call("runs.import", path="/x", handle="x")
    client.call("runs.import", handle="x")
    on.says("went", codes)
    client.call("runs.list")
    with contextlib.suppress(FileNotFoundError):
        kept = sorted(str(one) for one in (on.data / "hmz/epics").rglob("*"))
        on.says("kept", kept)


@case()
def attempts(on: Side) -> None:
    where = str(on.project)
    Record(on, ONE, began(on, attempt="attempt-one"), DONE)
    Record(on, TWO, began(on, attempt="attempt-two"), DONE)
    Record(on, THREE, began(on, attempt="attempt-two"), DONE)
    Record(on, FOUR, began(on, attempt="attempt-three", picked_up=ONE), DONE)
    client = on.start()
    for named in ("one", "two", "three", "four"):
        client.call("runs.attempt", workspace=where, attempt=f"attempt-{named}")
    client.call("runs.attempt", workspace=where, attempt=f"{'0' * 12}_x")
    for bad in ("short", "a" * 129, "attempt.one", "attempt-one\n"):
        client.call("runs.attempt", workspace=where, attempt=bad)
    client.call("runs.attempt", workspace="here", attempt="attempt-one")
    client.call("epic.attach", workspace=where, attempt="attempt-five")
    client.call("runs.attempt", workspace=where, attempt="attempt-five")
    client.call("runs.attempt", workspace=where, attempt="attempt-one")
    assert Path(where).is_dir()


@case()
def used_lately(on: Side) -> None:
    """What was used of late, each day said by how many days ago it was."""
    today = datetime.datetime.now(datetime.UTC)
    for days, flow, cost, how in (
        (0, "ralph", 0.25, "done"), (0, "ralph", None, "failed"), (1, "loop", 1.5, "stopped"),
        (6, "@local/x:y", 0.0, "done"), (40, "ralph", 7.0, "done"),
    ):  # fmt: skip
        when = today - datetime.timedelta(days=days)
        stamp, at = (
            when.strftime("%Y%m%dT0000"),
            when.strftime("%Y-%m-%dT00:00:09.000Z"),
        )
        name = f"{stamp}0{int(cost or 9)}.000Z-aaaaaa"
        spent = {
            "event": "usage",
            "at": at,
            "cost": cost,
            "output_tokens": 10,
            "seconds": 2.0,
        }
        first = {**began(on, flow=flow), "at": at}
        Record(on, name, first, spent, {"event": "ended", "at": at, "how": how})
    client = on.start()
    ago = {
        (today - datetime.timedelta(days=n)).strftime("%Y-%m-%d"): f"{n} days ago"
        for n in range(-1, 366)
    }
    for said in (
        {}, {"days": 1}, {"days": 7}, {"days": 90}, {"workspace": str(on.project)},
        {"workspace": str(on.home)},
    ):  # fmt: skip
        answer = json.dumps(client.call("runs.usage", **said))
        on.kept.pop()
        for day, name in ago.items():
            answer = answer.replace(day, name)
        on.says(f"usage {said}", json.loads(answer))
    on.stop()
    # Named and dated by the day the case is run.
    shutil.rmtree(on.data / "hmz/epics")
