"""Every method of `env.*` and `hosts.env.*`, asked in the environment of a chat."""

from __future__ import annotations

import base64
import shutil
import subprocess
import time
from typing import TYPE_CHECKING, Any

from sides import Elsewhere, Session, protocol

from . import case
from .chat import AGENT, listens, standin
from .env import b64

if TYPE_CHECKING:
    from sides import Side


def git(on: Side, *args: str) -> None:
    subprocess.run(["git", *args], cwd=on.project, env=on.env, check=True)


def repository(on: Side) -> None:
    git(on, "init", "-q", "-b", "main")
    git(on, "config", "user.name", "Ada")
    git(on, "config", "user.email", "ada@example.com")


def put(on: Side, name: str, data: str | bytes) -> None:
    at = on.project / name
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_bytes(data if isinstance(data, bytes) else data.encode())
    at.chmod(0o644)


def held(on: Side) -> tuple[Session, dict[str, Any], str]:
    """A session attached to a waiting chat, what names its environment, and its slot.

    What this session is told is compared where a case keeps it, and no more.
    """
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    slot = client.call("chat.start", workspace=where, agent=AGENT, task="one")["slot"]
    mine = apart(on, "mine")
    envs: list[dict[str, Any]] = []

    def has_both(one: dict[str, Any]) -> bool:
        nonlocal is_listening
        envs.extend(one.get("envs", ()) if one["type"] == "envs" else ())
        is_listening |= bool(listens(one))
        return is_listening and bool(envs)

    is_listening = False
    sub = mine.call("epic.attach", workspace=where, slot=slot)["sub"]
    mine.until(has_both)
    # What the machine has is another on each.
    on.says("envs", [{**one, "facts": sorted(one["facts"])} for one in envs[-1:]])
    return mine, {"sub": sub, "env": envs[-1]["id"]}, slot


def apart(on: Side, name: str) -> Session:
    """A session whose messages are not compared as they come."""
    made = Session(on.runtime / "hmz/daemon.sock", name, [])
    made.call(
        "session.hello", protocol=protocol(), client={"name": name, "kind": "cli"}
    )
    return made


def ends(client: Session, on: Side, slot: str) -> None:
    """Ends the chat, and drops what was written of it, which its own cases compare.

    How its agent was held to its permission is there, and is another on each machine.
    """
    client.call("chat.say", workspace=str(on.project), slot=slot, text="")
    client.until(lambda one: one["type"] == "ended")
    # The end is told before the environments of the run are closed.
    client.until(
        lambda one: (
            one["type"] == "envs" and not any(env["open"] for env in one["envs"])
        )
    )
    shutil.rmtree(on.data / "hmz/chats")


class Asks:
    """Calls the methods of one environment, and keeps what each answers."""

    def __init__(self, on: Side, client: Session, named: dict[str, Any]) -> None:
        self._on, self._client, self._named = on, client, named
        self._times = 0

    def __call__(self, method: str, **said: Any) -> Any:
        answer = self._client.call(method, **{**self._named, **said})
        # How much room a directory takes is its file system's to say.
        for one in [answer, *answer.get("entries", ())]:
            if one.get("kind") == "dir" and "size" in one:
                one["size"] = type(one["size"]).__name__
        self._times += 1
        self._on.says(f"{self._times} {method} {sorted(said.items())}", answer)
        return answer


@case(drives=True)
def files(on: Side) -> None:
    put(on, "a.txt", "one\ntwo\n")
    put(on, "d/e/f", "deep")
    put(on, "bin", bytes(range(256)) * 3)
    put(on, "é ü\nx", "odd")
    put(on, "empty", "")
    (on.project / "in").symlink_to("d/e/f")
    (on.project / "out").symlink_to(on.home)
    (on.project / "gone").symlink_to("nowhere")
    (on.home / "kept").write_text("home")
    client, named, slot = held(on)
    asks = Asks(on, client, named)
    for path in (
        ".",
        "",
        "d",
        "d/",
        "d/e/..",
        "out",
        "a.txt",
        "nope",
        "/",
        "~",
        None,
        3,
    ):
        if path != "/":
            asks("env.list", path=path)
        asks("env.stat", path=path)
    for path in (
        "a.txt",
        "in",
        "gone",
        "out/kept",
        "~/kept",
        str(on.home / "kept"),
        "bin",
    ):
        asks("env.stat", path=path)
        asks("env.read", path=path)
    for said in (
        {"offset": 2}, {"length": 3}, {"offset": 4, "length": 2}, {"offset": 99},
        {"offset": -1}, {"length": 0}, {"length": -1}, {"offset": "a"}, {"length": 1 << 40},
    ):  # fmt: skip
        asks("env.read", path="a.txt", **said)
    for path in ("d", "nope", "a.txt/b", "empty", "é ü\nx"):
        asks("env.read", path=path)
    # What is said of a name no system takes is the interpreter's.
    answer = client.call("env.read", **named, path="a\0b")
    on.says("no name", answer["error"]["code"])
    tag = asks("env.read", path="a.txt")["etag"]
    asks("env.write", path="a.txt", data=b64("three"), if_match=tag)
    asks("env.write", path="a.txt", data=b64("four"), if_match=tag)
    asks("env.write", path="a.txt", data=b64("five"), if_match="")
    asks("env.write", path="a.txt", data=b64("six"))
    asks("env.write", path="new/er/file", data=b64("seven"), if_match="")
    asks("env.write", path="gone2", data=b64("x"), if_match="an etag")
    asks("env.write", path="d", data=b64("x"))
    asks("env.write", path="a.txt/b", data=b64("x"))
    asks("env.write", path="b", data="not base64!")
    asks("env.write", path="in", data=b64("through"))
    asks("env.write", path="", data=b64("x"))
    asks("env.write", path="idem", data=b64("1"), idem="k", if_match="")
    asks("env.write", path="idem", data=b64("1"), idem="k", if_match="")
    for path in ("made", "made", "x/y/z", "a.txt", "a.txt/b", ""):
        asks("env.mkdir", path=path)
    asks("env.rename", path="a.txt", to="moved")
    asks("env.rename", path="a.txt", to="again")
    asks("env.rename", path="moved", to="bin")
    asks("env.rename", path="moved", to="q/r/s")
    asks("env.rename", path="made", to="x/y")
    asks("env.rename", path="d", to="d/inside")
    asks("env.rename", path="gone", to="gone3")
    for path in ("d", "x", "x/y/z", "gone3", "out", "nope", "q/r/s", "", "."):
        asks("env.remove", path=path)
    asks("env.stat", path="d/e/f")
    asks("env.list", path=".", env="1:nope")
    # Outside a repository files are listed as their directory has them.
    on.says("found", sorted(client.call("env.find", **named)["paths"]))
    for limit in (0, 2):
        answer = client.call("env.find", **named, limit=limit)
        on.says(f"found of {limit}", [len(answer["paths"]), answer["truncated"]])
    asks("env.git.status")
    asks("env.git.log")
    ends(client, on, slot)
    asks("env.list", path=".")
    left = {
        str(at.relative_to(on.project)): on._read(at)  # noqa: SLF001
        for at in sorted(on.project.rglob("*"))
        if at.is_symlink() or at.is_file()
    }
    on.says("left", left)


#: What is asked of the files of a tree.
SEARCHES: tuple[dict[str, Any], ...] = (
    {"query": "needle"}, {"query": "needle", "case": True}, {"query": "Need.e", "regex": True},
    {"query": "Need.e"}, {"query": "needle", "glob": "*.py"}, {"query": "needle", "glob": "*.py\n"},
    {"query": "needle", "glob": "src/*.py"}, {"query": "needle", "glob": "*.none"},
    {"query": "(", "regex": True}, {"query": "("}, {"query": ""}, {"query": "-e"},
    {"query": "a\nb"}, {"query": "ünï"}, {"query": "ÜNÏ"}, {"query": "$HOME `id`"},
    {"query": "needle", "glob": 3}, {"query": 3},
    {"query": "^", "regex": True, "glob": "many"}, {"query": "x{2,3}y+", "regex": True},
)  # fmt: skip


def tree(on: Side) -> None:
    put(on, "src/a.py", "print('Needle')\n\tthe needle, a needle\r\n-e (x\n")
    put(on, "src/deep/b.py", "ünï needle xxyy $HOME `id`\n")
    put(on, "b:1:c.txt", "a needle")
    put(on, ".hidden", "needle\n")
    put(on, "-dash", "needle\n")
    put(on, "bin.py", b"\0needle\n")
    put(on, "latin", b"needle \xe9\n")
    put(on, "node_modules/x.py", "needle\n")
    put(on, "long", "x" * 3000 + " needle\n")
    put(on, "many", "a line\n" * 50)


def searched(on: Side, *, by_rg: bool) -> None:
    """Searches with `rg`, or without it.

    The environment is asked whether it has one: a daemon adds the directories of the system, and
    of whoever is signed in, to the `PATH` it is started with, so none can be kept from it.
    """
    client, named, slot = held(on)
    where = {"workspace": str(on.project), "slot": slot, "env": "workspace"}
    looks = apart(on, "looks").call(
        "hosts.env.exec", **where, argv=["sh", "-c", "command -v rg || :"]
    )
    if bool(looks["stdout"]) is not by_rg:
        raise Elsewhere("no rg on this machine" if by_rg else "rg is on this machine")
    answer = client.call("env.find", **named)
    on.says("find", {**answer, "paths": sorted(answer["paths"])})
    for said in SEARCHES:
        answer = client.call("env.search", **named, **said)
        # Several search at once, and which file is said first is chance.
        if "matches" in answer:
            matches = answer["matches"]
            matches.sort(key=lambda one: (one["path"], one["line"], one["column"]))
        on.says(f"search {said}", answer)
    # Of so many lines which are answered is chance, how many is not.
    for limit in (0, 1, 7):
        answer = client.call("env.search", **named, query="line", limit=limit)
        on.says(f"some of {limit}", [len(answer["matches"]), answer["truncated"]])
    ends(client, on, slot)


@case(drives=True)
def searched_in_a_repository(on: Side) -> None:
    repository(on)
    tree(on)
    put(on, ".gitignore", "node_modules/\n*.log\n")
    put(on, "x.log", "needle\n")
    git(on, "add", "src", "many")
    git(on, "commit", "-qm", "one")
    searched(on, by_rg=False)


@case(drives=True)
def searched_in_no_repository(on: Side) -> None:
    tree(on)
    searched(on, by_rg=False)


@case(drives=True, unrecorded="what rg says is its version's")
def searched_with_rg(on: Side) -> None:
    if (rg := shutil.which("rg")) is not None:
        (on.bin / "rg").symlink_to(rg)
    repository(on)
    tree(on)
    put(on, ".gitignore", "node_modules/\n")
    git(on, "add", "src", "many")
    git(on, "commit", "-qm", "one")
    searched(on, by_rg=True)


@case(
    drives=True,
    differs={
        "/calls/66/found/error/message": (
            "a discard refuses a path before it runs git, which said so of each time it ran",
            r"fatal: \.\./x: '\.\./x' is outside repository at '<root>/project'",
        )
    },
)
def git_work(on: Side) -> None:
    repository(on)
    client, named, slot = held(on)
    asks = Asks(on, client, named)

    def looks() -> None:
        asks("env.git.status")
        asks("env.git.log")

    looks()
    asks("env.git.commit", message="nothing")
    put(on, "a", "1\n2\n3\n4\n5\n6\n7\n8\n9\n")
    put(on, "sp ace", "s\n")
    put(on, "é", "e\n")
    put(on, "d/x", "x\n")
    put(on, "bin", b"\0\1")
    looks()
    asks("env.git.diff", path="a")
    asks("env.git.stage", paths=["a", "sp ace", "é", "d", "bin"])
    looks()
    asks("env.git.diff", path="a", staged=True)
    asks("env.git.diff", path="bin", staged=True)
    asks("env.git.unstage", paths=["é"])
    looks()
    for message in ("", "  ", None, "first\n\nwith a body"):
        asks("env.git.commit", message=message)
    looks()
    put(on, "a", "1\n2\nthree\n4\n5\n6\n7\n8\nnine")
    git(on, "mv", "sp ace", "moved")
    (on.project / "d/x").unlink()
    put(on, "bin", b"\0\2")
    looks()
    for path in ("a", "bin", "d/x", "moved", "sp ace", "é", "nope", "", None):
        asks("env.git.diff", path=path)
        asks("env.git.diff", path=path, staged=True)
    asks("env.git.diff")
    asks("env.git.stage", paths=["a"])
    put(on, "a", "changed again\n")
    looks()
    asks("env.git.discard", paths=["a", "d/x"])
    looks()
    asks("env.git.discard", paths=["é"])
    asks("env.git.discard", paths=["nope"])
    for paths in ([], "a", None, [3], ["../x"], ["-f"]):
        for method in ("stage", "unstage", "discard"):
            asks(f"env.git.{method}", paths=paths)
    asks("env.git.commit", message="second")
    asks("env.git.commit", message="second, better", amend=True)
    looks()
    asks("env.git.log", limit=1)
    asks("env.git.log", limit=0)
    git(on, "checkout", "-qb", "side")
    put(on, "a", "ours\n")
    git(on, "commit", "-qam", "ours")
    git(on, "checkout", "-q", "main")
    put(on, "a", "theirs\n")
    git(on, "commit", "-qam", "theirs")
    subprocess.run(
        ["git", "merge", "side"],
        cwd=on.project,
        env=on.env,
        check=False,
        capture_output=True,
    )
    looks()
    asks("env.git.diff", path="a")
    asks("env.git.commit", message="in conflict")
    asks("env.git.stage", paths=["a"])
    asks("env.git.commit", message="merged")
    looks()
    git(on, "checkout", "-q", "--detach")
    looks()
    snapshots = asks("env.git.snapshots")
    asks("env.git.rewind", ref="nope")
    asks("env.git.rewind", ref="")
    asks("env.git.rewind", ref="HEAD~1")
    for one in snapshots.get("snapshots", ())[:1]:
        asks("env.git.rewind", ref=one["ref"])
    looks()
    ends(client, on, slot)


@case(drives=True)
def terminals(on: Side) -> None:
    client, named, slot = held(on)
    asks = Asks(on, client, named)
    for said in (
        {"cols": 0, "rows": 24}, {"cols": 80}, {"cols": "a", "rows": 2},
        {"cols": 80, "rows": 24, "term": "t9"},
    ):  # fmt: skip
        asks("env.term.open", **said)
    term = asks("env.term.open", cols=81, rows=25)["term"]
    asks("env.term.list")
    sub = {"sub": named["sub"]}
    asks_it = Asks(on, client, sub)

    def types(text: str, to: Session = client, subbed: dict[str, Any] = sub) -> None:
        said = to.call("env.term.input", **subbed, term=term, data=b64(text))
        assert "error" not in said, said

    def reads(until: str, on_: Session = client) -> str:
        """What is printed up to a mark, acknowledged."""
        printed = b""
        subbed = sub if on_ is client else others

        def is_it(one: dict[str, Any]) -> bool:
            nonlocal printed
            if one["type"] != "term" or one["term"] != term:
                return False
            data = base64.b64decode(one["data"])
            printed += data
            on_.call("env.term.ack", **subbed, term=term, bytes=len(data))
            return until.encode() in printed

        on_.until(is_it)
        return printed.decode(errors="replace")

    def runs(command: str) -> str:
        """What a command prints, between marks that are not what is typed."""
        types(f"printf '<%s\\n' a; {command}; printf '%s>\\n' b\n")
        return reads("b>").split("<a", 1)[1].split("b>")[0]

    others: dict[str, Any] = {}
    types("exec sh\n")
    # Until it reads them, lines are echoed by the terminal as they are typed.
    runs("true")
    types("stty -echo; PS1=; PS2=\n")
    on.says("size", runs("stty size"))
    on.says("tty", runs("test -t 0 && test -t 1 && echo yes; pwd; echo $TERM"))
    asks_it("env.term.resize", term=term, cols=132, rows=50)
    on.says("resized", runs("stty size"))
    on.says("much", len(runs("yes 0123456789 | head -n 200000")))
    on.says("bytes", runs("printf '\\303\\251 \\377\\033[1m'"))
    # Another comes to the same terminal, and is told what it prints.
    other = apart(on, "other")
    others["sub"] = other.call("epic.attach", workspace=str(on.project), slot=slot)[
        "sub"
    ]
    asks("env.term.list")
    joined = other.call(
        "env.term.open", **{**named, **others}, cols=90, rows=30, term=term
    )
    replayed = base64.b64decode(joined.pop("replay"))
    on.says(
        "joined",
        {
            **joined,
            "replayed": [
                len(replayed),
                replayed[-40:].decode(errors="backslashreplace"),
            ],
        },
    )
    types("echo from-other\n", other, others)
    on.says(
        "both",
        [
            "from-other" in reads("from-other"),
            "from-other" in reads("from-other", other),
        ],
    )
    asks_it("env.term.input", term=term, data="not base64!")
    for method, said in (
        ("input", {"data": b64("x")}), ("resize", {"cols": 1, "rows": 1}),
        ("ack", {"bytes": 1}), ("close", {}),
    ):  # fmt: skip
        asks_it(f"env.term.{method}", term="t99", **said)
    asks_it("env.term.resize", term=term, cols=0, rows=0)
    asks_it("env.term.ack", term=term, bytes=-1)
    other.close()
    types("exit 7\n")
    ended = client.until(lambda one: one["type"] == "term_exit")
    on.says("ended", ended)
    asks("env.term.list")
    asks_it("env.term.input", term=term, data=b64("x"))
    second = asks("env.term.open", cols=80, rows=24)["term"]
    asks_it("env.term.close", term=second)
    on.says("closed", client.until(lambda one: one["type"] == "term_exit"))
    time.sleep(0.2)
    asks("env.term.list")
    # One left open ends with the run.
    asks("env.term.open", cols=80, rows=24)
    ends(client, on, slot)
    asks("env.term.list")


@case(drives=True)
def outside(on: Side) -> None:
    put(on, "a.txt", "one\nNeedle two\n")
    put(on, "d/b.txt", "needle\n")
    put(on, "bin", b"\xff\0needle")
    (on.project / "in").symlink_to("d/b.txt")
    (on.project / "out").symlink_to(on.home)
    (on.home / "kept").write_text("needle\n")
    client, _, slot = held(on)
    where = {"workspace": str(on.project), "slot": slot}
    asks = Asks(on, client, where)
    listed = asks("hosts.env.list")
    asks = Asks(on, client, {**where, "env": listed["envs"][0]["name"]})
    for path in (
        "a.txt", "./d/../a.txt", str(on.project / "a.txt"), "in", "out/kept", "../home/kept",
        str(on.home / "kept"), "~/kept", "d", "nope", "bin", "", None,
    ):  # fmt: skip
        asks("hosts.env.read", path=path)
    asks("hosts.env.read", path="a.txt", offset=1, length=1)
    asks("hosts.env.read", path="a.txt", offset=-1)
    asks("hosts.env.read", path="a.txt", env="nope")
    for path in ("new/x", "a.txt", "out/y", "../y", "d", ""):
        asks("hosts.env.write", path=path, text="é\n")
    asks("hosts.env.write", path="z")
    asks("hosts.env.write", path="z", text=3)
    for argv in (
        ["sh", "-c", "echo out; echo err >&2; exit 3"], ["pwd"], ["cat"], ["nope"], ["a b"],
        ["printf", "%s", "$HOME"], [], "ls", ["sh", "-c", "kill -9 $$"],
    ):  # fmt: skip
        asks("hosts.env.exec", argv=argv)
    asks("hosts.env.exec", argv=["sleep", "30"], seconds=1)
    asks("hosts.env.exec", argv=["true"], seconds=0)
    asks("hosts.env.exec", argv=["true"], seconds="a")
    for said in (
        {"pattern": "needle"}, {"pattern": "[Nn]eedle", "path": "."},
        {"pattern": "needle", "path": "d"},
        {"pattern": "needle", "limit": 1}, {"pattern": "needle", "path": "out"}, {"pattern": "("},
        {"pattern": "["}, {"pattern": ""}, {"pattern": "-r"}, {"pattern": "needle", "path": "nope"},
    ):  # fmt: skip
        answer = client.call(
            "hosts.env.grep", **where, env=listed["envs"][0]["name"], **said
        )
        if isinstance(answer.get("matches"), list) and said.get("limit") is None:
            answer["matches"].sort(key=str)
        on.says(f"grep {said}", answer)
    ends(client, on, slot)
    asks("hosts.env.list")
    asks("hosts.env.read", path="a.txt")
