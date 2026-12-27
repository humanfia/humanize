"""The git panel under two frontends, held against what plain git makes of the same requests.

The repository is there twice: as the daemon is asked to change it, and beside it as git itself is.
Whoever tests edits files, commits, branches and stashes in both alike, as somebody at a shell does.
Whatever the daemon does not refuse leaves the first as git leaves the second; whatever it refuses,
git does too, but where two asked at once and one found the other at work. Neither changes a file
that nobody named.
"""

from __future__ import annotations

import base64
import itertools
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import random
    from collections.abc import Callable, Iterator

    from frontend import Frontend

#: Where files are, among them names git would take for options, patterns or its own magic, and
#: some that are beneath others.
NAMES = (
    "a", "b", "a/x", "d/x", "d/y", "d/e/z", "d", "sp ace", "\xe9", "-f", "*", "?", ":(top)q",
    "new\nline", "two\nlines/x", "a.log", "d/i.log", 'tab\t"q"', "sub/s", "sub/a",
)  # fmt: skip
KEEPS = "sub/.keep"
NESTED = (("a", "a/x"), ("d", "d/x", "d/e/z"), ("sub/s", "sub/a", "d/i.log"))
TEXTS = (
    b"",
    b"one\n",
    b"one\ntwo\nthree\nfour\n",
    b"\0\1\2",
    b"no end",
    b"\xff\n",
    b"crlf\r\n",
)

#: How a stash's subject names the commit it was made on.
HASH = re.compile(rb"(?<=: )[0-9a-f]{7,}")

#: Times long gone, of which no two files have the same.
TIMES = itertools.count(1_000_000_000)

type Tree = dict[str, tuple[str, bytes]]
type Names = tuple[str, ...] | list[str]
type Part = Callable[[Repository], bool]


class UnreadError(Exception):
    """Git itself does not say what stands there, as of a link where a submodule was."""


class Repository:
    """One of the two, and all there is of it."""

    def __init__(self, at: Path, env: dict[str, str]) -> None:
        self.at, self._env = at, env
        #: What each discard found new as it looked, or None where it was refused.
        self._looked: dict[int, set[str] | None] = {}

    def git(
        self, *args: str, check: bool = True, **env: str
    ) -> subprocess.CompletedProcess[bytes]:
        done = subprocess.run(
            ["git", "--literal-pathspecs", *args],
            cwd=self.at, env=self._env | env, check=False, capture_output=True,
        )  # fmt: skip
        assert not check or done.returncode == 0, (args, done.stderr)
        return done

    def begins(self) -> None:
        for one in self.at.iterdir():
            if one.name != "sub":
                shutil.rmtree(
                    one
                ) if one.is_dir() and not one.is_symlink() else one.unlink()
        shutil.rmtree(self.at / "sub", ignore_errors=True)
        (self.at / "sub").mkdir()
        self.git("init", "-q", "-b", "main")
        # Some work in this directory, which git removes once nothing is in it.
        (self.at / ".git/info/exclude").write_text(f"/{KEEPS}\n")
        (self.at / KEEPS).touch()
        self.git("config", "user.name", "Ada")
        self.git("config", "user.email", "ada@example.com")

    def nested(self) -> Path:
        """Another repository, to be moved to where it is wanted: the same one in both."""
        at = self.at / ".git/nested"
        shutil.rmtree(at, ignore_errors=True)
        who = {
            f"GIT_{one}_{of}": is_it
            for one in ("AUTHOR", "COMMITTER")
            for of, is_it in (
                ("NAME", "Ada"), ("EMAIL", "ada@example.com"), ("DATE", "2020-01-01T00:00:00Z"),
            )
        }  # fmt: skip
        self.git("init", "-q", str(at))
        self.git("-C", str(at), "commit", "-q", "--allow-empty", "-m", "theirs", **who)
        (at / "x").write_text("theirs\n")
        return at

    def copied(self, to: Path) -> Repository:
        shutil.rmtree(to, ignore_errors=True)
        shutil.copytree(self.at, to, symlinks=True)
        copy = Repository(to, self._env)
        copy.refreshes()
        return copy

    def refreshes(self) -> None:
        """Has git compare what each file holds, and know its times from there on.

        It takes one for unchanged by its times and its size, which are other ones in a copy, and
        may be the same for two contents of one second. So it is chance whether it writes a file
        anew that it shows as unchanged, whose ends of lines are not those it is to have.
        """
        for base, names, files in os.walk(self.at):
            if ".git" in names:
                names.remove(".git")
            for name in files:
                then = next(TIMES)
                os.utime(Path(base) / name, (then, then), follow_symlinks=False)
        self.git("update-index", "-q", "--refresh", check=False)

    def files(self) -> Tree:
        """Every file there, by its path: its kind and what it holds; and the repositories."""
        found: Tree = {}
        for base, names, files in os.walk(self.at):
            if ".git" in names:
                names.remove(".git")
                if Path(base) != self.at:
                    at = Path(base).relative_to(self.at)
                    head = self.git("-C", str(at), "rev-parse", "HEAD", check=False)
                    found[f"{at}/.git"] = "repository", head.stdout
            for at in (Path(base) / name for name in [*files, *names]):
                if at.is_symlink():
                    held = "link", str(at.readlink()).encode()
                elif at.is_dir():
                    continue
                else:
                    is_program = at.stat().st_mode & 0o100
                    held = "program" if is_program else "file", at.read_bytes()
                found[str(at.relative_to(self.at))] = held
        return found

    def index(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for one in self.git("ls-files", "-s", "-z").stdout.decode().split("\0")[:-1]:
            said, _, path = one.partition("\t")
            found.setdefault(path, []).append(said)
        return found

    def stands(self) -> dict[str, Any]:
        """All of it that is compared. A commit's name tells when it was made."""

        def says(*args: str) -> bytes:
            return self.git(*args, check=False).stdout

        return {
            "files": self.files(),
            "index": self.index(),
            "tree": says("rev-parse", "-q", "--verify", "HEAD^{tree}"),
            "log": says("log", "--format=%s"),
            # Of its stashes too, whose subjects name a commit.
            "all": sorted(
                HASH.sub(b"", says("log", "--all", "--format=%s%d")).splitlines()
            ),
            "branch": says("symbolic-ref", "-q", "HEAD"),
            "merges": (self.at / ".git/MERGE_HEAD").exists(),
        }

    def does(self, request: dict[str, Any]) -> bool:
        """What git is asked for a request of the panel, and whether it did it."""
        does, paths = request["does"], request.get("paths", ())
        if does == "stage":
            return self.git("add", "-A", "--", *paths, check=False).returncode == 0
        if does == "unstage":
            # `git reset` passes over what it does not know, which nobody can have unstaged.
            if self.git("rev-parse", "-q", "--verify", "HEAD", check=False).stdout:
                for path in paths:
                    known = self.git("ls-files", "--", path).stdout
                    if (
                        not known
                        and not self.git("ls-tree", "-r", "HEAD", "--", path).stdout
                    ):
                        return False
            return self.git("reset", "-q", "--", *paths, check=False).returncode == 0
        if does == "commit":
            amends = ["--amend"] * request["amend"]
            done = self.git(
                "commit", "-q", *amends, "-m", request["message"], check=False
            )
            return done.returncode == 0
        return self.discards(request)

    def discards(self, request: dict[str, Any]) -> bool:
        """What is changed is put back, and then what is new goes: all of it, or a part."""
        paths, part = request["paths"], request.get("part")
        if part in (None, "looks"):
            new = None if self.is_refused(request) else self.new(paths)
            self._looked[request.get("key", 0)] = new
            if part:
                return new is not None
        new = self._looked[request.get("key", 0)]
        if new is None:
            return False
        if part in (None, "back"):
            back = self.back(paths)
            # All at once: what a file's ends of lines are to be may be put back with it.
            some = [path for path in paths if any(beneath(one, [path]) for one in back)]
            if some:
                done = self.git("checkout", "-q", "--", *some, check=False)
                if done.returncode:
                    return False
            if part:
                return True
        # What git ignores by the rules there were, or by those put back, stays.
        now = self.new(paths)
        these = [one for one in now & new if not one.endswith("/")]
        if now <= new:
            these = topmost(paths)
        if these and self.git("clean", "-fdq", "--", *these, check=False).returncode:
            return False
        # It says so of a repository that it lets be: a new one, a tracked one that is shown as
        # changed, and one that something is named in.
        return not (
            any(one.endswith("/") for one in now & new)
            or any(self.tracks(one) for one in self.shown(paths, new="normal"))
            or any(self.is_within(one, paths) for one in paths)
        )

    def tracks(self, path: str) -> bool:
        """Whether this is tracked as a repository of its own."""
        said = self.git("ls-files", "-s", "-z", "--", path).stdout.decode()
        return any(
            one.startswith("160000") and one.endswith(f"\t{path}")
            for one in said.split("\0")
        )

    def is_within(self, path: str, named: Names) -> bool:
        """Whether a path is in another repository, which is in nothing that is named."""
        for above in map(str, list(Path(path).parents)[:-1]):
            if beneath(above, named):
                continue
            new = self.git("ls-files", "-o", "-z", "--", above).stdout.decode()
            if self.tracks(above) or f"{above}/" in new.split("\0"):
                return True
        return False

    def new(self, paths: Names) -> set[str]:
        """What is new there, and of the repositories the directories, with a slash."""
        # Told of a directory and of what is in it, git says nothing of a repository.
        said = self.git(
            "ls-files", "-o", "--exclude-standard", "-z", "--", *topmost(paths)
        )
        return set(said.stdout.decode().split("\0")[:-1])

    def is_refused(self, request: dict[str, Any]) -> bool:
        paths = request["paths"]
        unmerged = self.git("ls-files", "-u", "-z").stdout.decode().split("\0")[:-1]
        if any(beneath(one.partition("\t")[2], paths) for one in unmerged):
            return True
        return not request.get("late") and self.is_lost(paths)

    def is_lost(self, paths: Names) -> bool:
        """Whether git, putting these back, takes what nobody named out of its way."""
        ways = filter(None, map(self.in_the_way, paths))
        if any(not beneath(one, paths) for one in ways):
            return True
        back = self.back(paths)
        # What is new may be ignored by the rules that are put back.
        rules_change = any(Path(one).name == ".gitignore" for one in back)
        for way in filter(None, map(self.in_the_way, back)):
            if (rules_change or self.ignores(way)) and way not in bare(paths):
                return True
        there = self.replaces(paths)
        return any(
            beneath(one, there)
            and not self.may_go(one, paths, rules_change=rules_change)
            for one in self.files()
        )

    def back(self, paths: Names) -> set[str]:
        """What is put back.

        That is what git shows as changed, be it only the ends of its lines, and what it is told to
        take for unchanged.
        """
        entries = self.git("ls-files", "-v", "-z", "--", *paths).stdout.decode()
        assumed = {one[2:] for one in entries.split("\0") if one[:2] == "h "}
        return self.shown(paths) | assumed

    def shown(self, paths: Names, new: str = "no") -> set[str]:
        """What git shows as other than the index has it, with what is new, here or in others."""
        said = self.git(
            "status", "--porcelain", "-z", "--no-renames", f"-u{new}", "--", *paths
        )
        lines = said.stdout.decode().split("\0")[:-1]
        return {one[3:] for one in lines if one[1] != " "}

    def ignores(self, path: str) -> bool:
        # It knows no literal pathspecs, but takes a name for no pattern: just for magic, but for
        # the directory before it.
        said = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", "--", f"./{path}"],
            cwd=self.at, env=self._env, check=False, capture_output=True,
        )  # fmt: skip
        beyond = (
            b"beyond a symbolic link" in said.stderr or b"in submodule" in said.stderr
        )
        assert said.returncode in (0, 1) or beyond, (path, said.stderr)
        return said.returncode == 0

    def replaces(self, paths: Names) -> list[str]:
        """The files of the index beneath these paths where a directory is now."""
        said = self.git("ls-files", "-s", "-z", "--", *paths, check=False).stdout
        entries = (one.partition("\t") for one in said.decode().split("\0")[:-1])
        return [
            path
            for entry, _, path in entries
            if not entry.startswith("160000")
            and (self.at / path).is_dir()
            and not (self.at / path).is_symlink()
        ]

    def may_go(self, path: str, named: Names, *, rules_change: bool = False) -> bool:
        """Whether a discard of what is named may take a file there is, or change it.

        What is tracked it puts back. What is new goes where it is named, or a directory it is in
        is, which the name of a file that was there before is not; what is ignored goes only from
        where such a file was, where it is named in there, or from where a directory was, named
        itself; and a repository never goes.
        """
        index = self.index()
        if path in index:
            return beneath(path, named)
        # A directory that something tracked is in is none to git, whatever else is there.
        within = [
            one
            for one in map(str, list(Path(path).parents)[:-1])
            if (self.at / one / ".git").exists()
            and not any(to != one and beneath(to, [one]) for to in index)
        ]
        if path.endswith("/.git") or within:
            return False
        covers = [
            one.rstrip("/")
            for one in named
            if beneath(path, [one]) and (one == path or one.rstrip("/") not in index)
        ]
        if rules_change or self.ignores(path):
            if path in bare(named) and any(beneath(one, [path]) for one in index):
                return True
            return any(
                one != to and beneath(one, [to]) for one in covers for to in index
            )
        return bool(covers)

    def in_the_way(self, path: str) -> str | None:
        """What is where a directory above a path is to be."""
        for above in reversed(list(Path(path).parents)[:-1]):
            at = self.at / above
            if at.is_symlink() or at.is_file():
                return str(above)
        return None


def bare(names: Names) -> list[str]:
    return [one.rstrip("/") for one in names]


def beneath(path: str, names: Names) -> bool:
    return any(one in (".", path) or path.startswith(one + "/") for one in bare(names))


def topmost(names: Names) -> list[str]:
    """Those that are in no other of them."""
    some = sorted(set(bare(names)))
    return [one for one in some if not beneath(one, [to for to in some if to != one])]


def merged(one: list[Part], other: list[Part]) -> Iterator[list[Part]]:
    """Every order of two lists in which each keeps its own."""
    if not one or not other:
        yield [*one, *other]
        return
    for rest in merged(one[1:], other):
        yield [one[0], *rest]
    for rest in merged(one, other[1:]):
        yield [other[0], *rest]


class Panel:
    """One sequence: the two repositories, and the two who ask."""

    def __init__(
        self, asks: tuple[tuple[Frontend, str], ...], env: str, ours: Repository,
        plain: Repository, chance: random.Random,
    ) -> None:  # fmt: skip
        self.asks, self.env, self.ours, self.plain = asks, env, ours, plain
        self.chance = chance
        self.did: list[str] = []
        # Few enough that they get in each other's way.
        self._names = [*chance.choice(NESTED), *chance.sample(NAMES, 3)]
        self._numbers = itertools.count(1)
        self._branches = ["main"]

    # -- what somebody does at a shell, in both alike

    def both(self, what: str, does: Callable[[Repository], object]) -> None:
        self.did.append(what)
        said = [does(one) for one in (self.ours, self.plain)]
        assert said[0] == said[1], (what, said)

    def edits(self) -> Callable[[Repository], object]:
        """Something done to a file, wherever it may be done."""
        chance, name = self.chance, self.chance.choice(self._names)
        # What makes a repository is let be: one that is broken git asks nothing of.
        there = [
            one
            for one in self.ours.files()
            if one != KEEPS and not one.endswith("/.git")
        ]
        if there and chance.random() < 0.6:
            name = chance.choice(there)
        text, how = chance.choice(TEXTS), chance.random()
        to = chance.choice(self._names)
        self.did.append(f"  edits {name!r} {how:.2f} {text!r} {to!r}")

        def does(one: Repository) -> object:
            at = one.at / name
            try:
                if how < 0.2:
                    shutil.rmtree(
                        at
                    ) if at.is_dir() and not at.is_symlink() else at.unlink()
                elif how < 0.3:
                    (one.at / to).parent.mkdir(parents=True, exist_ok=True)
                    at.rename(one.at / to)
                elif how < 0.36:
                    mode = at.lstat().st_mode
                    if stat.S_ISREG(mode):
                        at.chmod(0o644 if mode & 0o100 else 0o755)
                elif how < 0.42:
                    at.unlink(missing_ok=True)
                    at.symlink_to("d")
                elif how < 0.5 and not at.is_dir():
                    with at.open("ab") as more:
                        more.write(b"more\n")
                else:
                    nested = one.nested() if how < 0.55 else None
                    # A file in the way of a directory, or the other way round, goes.
                    for above in list(at.relative_to(one.at).parents)[:-1]:
                        if (one.at / above).is_symlink() or (one.at / above).is_file():
                            (one.at / above).unlink()
                    if at.is_dir() and not at.is_symlink():
                        shutil.rmtree(at)
                    at.unlink(missing_ok=True)
                    at.parent.mkdir(parents=True, exist_ok=True)
                    if nested:
                        nested.rename(at)
                    else:
                        at.write_bytes(text)
            except OSError as why:
                return why.errno
            return None

        return does

    def rules(self) -> Callable[[Repository], object]:
        """Other rules of what is ignored, or none."""
        chance = self.chance
        name = chance.choice(("", "", "d/", "sub/")) + ".gitignore"
        lines = ["*.log", "!i.log", "/d", "e/", ".gitignore", "sub/*", *self._names]
        lines += self.ours.new(["."])
        some = [*chance.sample(lines, chance.choice((0, 1, 2))), ""]
        text = None if chance.random() < 0.3 else "\n".join(some)
        self.did.append(f"  rules {name!r} {text!r}")

        def does(one: Repository) -> object:
            try:
                if text is None:
                    (one.at / name).unlink()
                else:
                    (one.at / name).parent.mkdir(exist_ok=True)
                    (one.at / name).write_bytes(text.encode())
            except OSError as why:
                return why.errno
            return None

        return does

    def shells(self) -> None:
        chance = self.chance
        for one in (self.ours, self.plain):
            one.refreshes()
        branch = chance.choice(self._branches)
        new = f"b{next(self._numbers)}"
        ran = chance.choice((
            ["switch", "-q", "-c", new], ["switch", "-q", branch], ["stash", "push", "-q", "-u"],
            ["stash", "pop", "-q"], ["merge", "-q", "-m", "merged", branch],
            ["merge", "--abort"], ["add", "-A"], ["commit", "-q", "-a", "-m", "at a shell"],
            ["switch", "-q", "--detach"],
        ))  # fmt: skip
        self.both(
            f"git {' '.join(ran)}",
            lambda one: one.git(*ran, check=False).returncode,
        )
        if "-c" in ran:
            self._branches.append(new)
        if ran[0] == "merge" and self.ours.git("ls-files", "-u").stdout:
            self.did.append("  conflicts")

    # -- what is asked of the panel

    def requests(self) -> dict[str, Any]:
        chance = self.chance
        does = chance.choice(
            ("stage", "stage", "stage", "unstage", "discard", "discard", "commit")
        )
        if does == "commit":
            message = chance.choice(("one", "two\n\nbody", "-m", "\xe9"))
            return {"does": does, "message": message, "amend": chance.random() < 0.2}
        said = self._status(self.ours)
        paths = [one["path"] for one in said["files"]]
        paths += [one["orig"] for one in said["files"] if "orig" in one]
        paths += [path.rpartition("/")[0] for path in paths if "/" in path]
        some = chance.sample(paths, min(len(paths), chance.choice((1, 1, 1, 2, 4))))
        # What is ignored is lost, if ever, by a discard of all there is and its rules.
        rules = [path for path in paths if Path(path).name == ".gitignore"]
        if rules and chance.random() < 0.6:
            return {"does": "discard", "paths": chance.choice((["."], [*rules, *some]))}
        if not some or chance.random() < 0.1:
            some.append(chance.choice((".", *self._names)))
        return {"does": does, "paths": some}

    def _sends(self, who: int, request: dict[str, Any]) -> Callable[[], str | None]:
        """Asks for it; what answers it answers why it was refused, or None."""
        if request.get("amend"):
            # Amended within its second, a commit may be the very one it was.
            for one in (self.ours, self.plain):
                made = one.git("log", "-1", "--format=%ct", check=False).stdout
                while made and time.time() < int(made) + 1:
                    time.sleep(0.05)
        frontend, sub = self.asks[who]
        said = {name: one for name, one in request.items() if name != "does"}
        self.did.append(f"f{who} {request['does']} {said}")
        number = frontend.asks(
            f"env.git.{request['does']}", sub=sub, env=self.env, **said
        )

        def answers() -> str | None:
            answer = frontend.answer(number)
            why = answer["error"]["message"] if "error" in answer else None
            if why is not None:
                self.did.append(f"  refused f{who}: {why[:300]}")
            return why

        return answers

    def assumes(self) -> None:
        """Git is told to take a file for unchanged, which is changed then, and discarded."""
        tracked = [one for one in self.ours.index() if (self.ours.at / one).is_file()]
        if not tracked:
            return
        name = self.chance.choice(tracked)
        told = ("update-index", "--assume-unchanged", "--", name)
        self.both(
            f"assumes {name!r}", lambda one: one.git(*told, check=False).returncode
        )
        self.both(
            "changes it",
            lambda one: (one.at / name).write_bytes(b"changed otherwise\n"),
        )
        some = {name, name.rpartition("/")[0] or name, "."}
        by = self.chance.choice(sorted(some))
        self.one({"does": "discard", "paths": [by]})

    def hides(self) -> None:
        """A new file, ignored by the rules there are now or by those a discard puts back."""
        chance = self.chance
        name = chance.choice(("", "d/", "new/")) + chance.choice(("mine", "mine.log"))
        rules = None if name.endswith(".log") and chance.random() < 0.5 else "mine\n"

        def does(one: Repository) -> object:
            try:
                (one.at / name).parent.mkdir(exist_ok=True)
                (one.at / name).write_bytes(b"mine\n")
                (one.at / ".gitignore").unlink(missing_ok=True)
                if rules:
                    (one.at / ".gitignore").write_text(rules)
            except OSError as why:
                return why.errno
            return None

        self.both(f"hides {name!r} by {rules!r}", does)
        above = name.rpartition("/")[0] or "."
        by = chance.choice((["."], [".gitignore", above], [".gitignore", name]))
        self.one({"does": "discard", "paths": by})

    def ends_lines(self) -> None:
        """A file has other ends of lines than it is to have, and else is as it was."""
        chance = self.chance
        tracked = [
            one for one in self.ours.index()
            if (self.ours.at / one).is_file() and not (self.ours.at / one).is_symlink()
        ]  # fmt: skip
        if not tracked or (self.ours.at / ".gitattributes").is_dir():
            return
        name, end = chance.choice(tracked), chance.choice((b"\n", b"\r\n"))
        rule = chance.choice(("* text eol=crlf\n", "* text eol=lf\n", None))
        setting = ("core.autocrlf", chance.choice(("true", "input", "false")))

        def does(one: Repository) -> None:
            if rule:
                (one.at / ".gitattributes").write_text(rule)
            else:
                one.git("config", *setting)
            one.git("checkout", "-q", "--", name, check=False)
            at = one.at / name
            if at.is_symlink() or not at.is_file():
                return
            lines = at.read_bytes().replace(b"\r\n", b"\n")
            at.write_bytes(lines.replace(b"\n", end))

        # What was asked of git last may have had it know the times of the files in one alone.
        for one in (self.ours, self.plain):
            one.refreshes()
        self.both(f"ends the lines of {name!r} by {end!r}, {rule or setting}", does)
        self.one({"does": "discard", "paths": [chance.choice((name, "."))]})

    def bars(self) -> None:
        """An ignored file or a link stands where a tracked directory was."""
        chance = self.chance
        tops = {one.partition("/")[0] for one in self.ours.index() if "/" in one}
        tops = sorted(tops - {"sub"})
        if not tops or (self.ours.at / ".gitignore").is_dir():
            return
        top, is_link = chance.choice(tops), chance.random() < 0.3

        def does(one: Repository) -> None:
            at = one.at / top
            if at.is_dir() and not at.is_symlink():
                shutil.rmtree(at)
            at.unlink(missing_ok=True)
            if is_link:
                at.symlink_to("b")
            else:
                at.write_bytes(b"mine\n")
            (one.at / ".gitignore").write_text(f"/{top}\n")

        self.both(f"bars {top!r} by a {'link' if is_link else 'file'}", does)
        if chance.random() < 0.6:
            staged = ("add", "--", ".gitignore")
            self.both(
                "stages the rules",
                lambda one: one.git(*staged, check=False).returncode,
            )
        by = chance.choice((["."], [".", "b"], [".", top], [top]))
        self.one({"does": "discard", "paths": by})

    def one(self, request: dict[str, Any] | None = None) -> None:
        """One request, by itself."""
        request = request or self.requests()
        files, index = self.ours.files(), self.ours.index()
        named = request["paths"] if request["does"] == "discard" else []
        for one in (self.ours, self.plain):
            one.refreshes()
        kept = [one for one in files if not named or not self.ours.may_go(one, named)]
        why = self._sends(self.chance.randrange(2), request)()
        did = self.plain.does(request)
        assert did == (why is None), (
            f"git {'does' if did else 'refuses'} it, and we said {why!r}"
        )
        self._same("as git leaves it", self.plain)
        now, paths = self.ours.files(), request.get("paths", [])
        lost = [one for one in kept if now.get(one) != files[one]]
        assert not lost, f"nobody named {lost}"
        # Nor is anything lost that is ignored now, but for what rules that were new, and went, let
        # be new.
        gone = [one for one in files if one not in now and one not in index]
        if named and not any(Path(one).name == ".gitignore" for one in gone):
            lost = [
                one for one in gone
                if one not in bare(named) and self.ours.ignores(one)
                and not any(
                    beneath(one, [by]) and by != to and beneath(by, [to])
                    for by in bare(named) for to in index
                )
            ]  # fmt: skip
            assert not lost, f"ignored, and nobody named {lost}"
        if request["does"] != "commit":
            staged = self.ours.index()
            lost = [
                one for one in index
                if staged.get(one) != index[one]
                and not beneath(one, paths) and not any(beneath(to, [one]) for to in paths)
            ]  # fmt: skip
            assert not lost, f"nobody named {lost} in the index"

    def two(self, beside: Path) -> None:
        """Two at once, two requests or one and an edit: each thing is as one order leaves it.

        Git is not one step, nor is it when two at a shell are at it: a commit takes the index as
        it is and moves `HEAD` later, and what is unstaged between is as the last commit had it. So
        no order need leave all of it so, but one leaves each file, each entry of the index and
        `HEAD` as they are, or none of the two touched it.
        """
        edit = self.chance.choices((None, self.edits, self.rules), (60, 30, 10))[0]
        edit = edit and edit()
        requests = [self.requests() for _ in range(1 if edit else 2)]
        for one in requests:
            if "paths" in one:
                del one["paths"][2:]
        for one in (self.ours, self.plain):
            one.refreshes()
        answers = [self._sends(who, one) for who, one in enumerate(requests)]
        if edit:
            edit(self.ours)
        whys = [answer() for answer in answers]
        each = [self._parts(one, why) for one, why in zip(requests, whys, strict=True)]
        if edit:
            each.append([[lambda one: bool(edit(one)) or True]])
            # What comes after a discard has looked git takes out of its way, as at a shell.
            if requests[0]["does"] == "discard":
                each[0] += self._parts({**requests[0], "late": True}, whys[0])
        stands = self.ours.stands()
        orders = [
            order
            for one, other in itertools.product(*each)
            for order in merged(one, other)
        ]
        left = [self.plain.stands()]
        for order in orders:
            if not unheld(stands, left):
                break
            tried = self.plain.copied(beside)
            for part in order:
                part(tried)
            left.append(tried.stands())
        assert not unheld(stands, left), unheld(stands, left)
        self.plain = self.ours.copied(self.plain.at)

    @staticmethod
    def _parts(request: dict[str, Any], why: str | None) -> list[list[Part]]:
        """What is done of a request, as far as it may have come.

        A discard looks, puts back what is changed and then removes what is new, and git does each
        path by itself, so another may come between. One that finds another at work is refused, and
        has changed nothing from there on; but `git add` says so too of a path it passes over, and
        adds the rest.
        """
        some, whole = [request], []
        if request["does"] == "discard":
            request, named = {**request, "key": id(request)}, request["paths"]
            whole = [{**request, "part": one} for one in ("looks", "back", "clean")]
            some = [
                {**request, "part": "looks"},
                *({**request, "part": "back", "paths": [one]} for one in named),
                *(
                    {**request, "part": "clean", "paths": [one]}
                    for one in topmost(named)
                ),
            ]
        ways = [
            [lambda one, part=part: one.does(part) for part in every]
            for every in (some, whole)
            if every
        ]
        if why is None:
            return ways
        return [way[:many] for way in ways for many in range(len(way) + 1)]

    def _same(self, what: str, other: Repository) -> None:
        ours, plain = self.ours.stands(), other.stands()
        for name in ours:
            assert ours[name] == plain[name], (
                f"{name} not {what}:\n{ours[name]}\n{plain[name]}"
            )

    # -- what the panel is told

    def _status(self, one: Repository) -> dict[str, Any]:
        """What git says stands there, as the panel is to be told it."""
        said: dict[str, Any] = {"branch": None, "head": None, "files": []}
        printed = one.git(
            "status",
            "--porcelain=v2",
            "-z",
            "--branch",
            "-uall",
            check=False,
        )
        if printed.returncode:
            raise UnreadError(printed.stderr)
        records = iter(printed.stdout.decode().split("\0")[:-1])
        for record in records:
            kind, _, rest = record.partition(" ")
            if kind == "#":
                name, _, value = rest.partition(" ")
                if name == "branch.oid" and value != "(initial)":
                    said["head"] = value
                if name == "branch.head" and value != "(detached)":
                    said["branch"] = value
                continue
            if kind == "?":
                file = {
                    "path": rest,
                    "index": "?",
                    "worktree": "?",
                    "state": "untracked",
                }
                said["files"].append(file)
                continue
            before = {"1": 7, "2": 8, "u": 9}[kind]
            *fields, path = rest.split(" ", before)
            file = {"path": path, "index": fields[0][0], "worktree": fields[0][1]}
            file["state"] = "conflict" if kind == "u" else "changed"
            if kind == "2":
                file["orig"] = next(records)
            said["files"].append(file)
        return said

    def is_refused(self) -> None:
        """What git does not say the panel says neither."""
        frontend, sub = self.asks[0]
        number = frontend.asks("env.git.status", sub=sub, env=self.env)
        assert "error" in frontend.answer(number)

    def told(self) -> None:
        """What both frontends are told is what git says is there."""
        frontend, sub = self.asks[self.chance.randrange(2)]
        at = {"sub": sub, "env": self.env}
        expected = self._status(self.ours)
        said = frontend.does("env.git.status", **at)
        assert {name: said[name] for name in expected} == expected, (said, expected)
        log = frontend.does("env.git.log", **at)["commits"]
        hashes = (
            self.ours.git("log", "--format=%H", check=False).stdout.decode().split()
        )
        assert [one["hash"] for one in log] == hashes, (log, hashes)
        for file in self.chance.sample(
            expected["files"], min(2, len(expected["files"]))
        ):
            if file["state"] == "conflict":
                continue
            path, there = file["path"], self.ours.files()
            tracked = self.ours.git("ls-files", "-s", "--", path).stdout
            before = self.ours.git("ls-tree", "HEAD", "--", path, check=False).stdout
            if path.endswith("/") or b"160000" in tracked + before:
                continue  # a repository, which has no lines
            blobs = [
                self.ours.git("cat-file", "blob", f"{of}{name}", check=False)
                for of, name in (("HEAD:", file.get("orig", path)), (":", path))
            ]
            head, index = [one.stdout if one.returncode == 0 else None for one in blobs]
            work = there[path][1] if path in there else None
            if "orig" in file and file["index"] not in "RC":
                continue
            for staged, sides in ((True, (head, index)), (False, (index, work))):
                said = frontend.does("env.git.diff", **at, path=path, staged=staged)
                sent = [
                    said[side] and base64.b64decode(said[side])
                    for side in ("old", "new")
                ]
                assert [one or b"" for one in sent] == [one or b"" for one in sides], (
                    path, staged, said, sides,
                )  # fmt: skip


def unheld(stands: dict[str, Any], left: list[dict[str, Any]]) -> str:
    """What there is that none of these left as it is, or nothing."""
    for name, now in stands.items():
        if isinstance(now, dict):
            for path in {path for one in [stands, *left] for path in one[name]}:
                held = [one[name].get(path) for one in left]
                if now.get(path) not in held:
                    return (
                        f"{path} of {name} is {now.get(path)}, and never is of {held}"
                    )
        else:
            held = [one[name] for one in left]
            if now not in held:
                return f"{name} is {now}, and never is of {held}"
    return ""


def steps(panel: Panel, beside: Path) -> None:
    """Does a sequence at random, as far as git goes along with it."""
    try:
        _steps(panel, beside)
    except UnreadError:
        panel.is_refused()


def _steps(panel: Panel, beside: Path) -> None:
    chance = panel.chance
    panel.both("begins", lambda one: one.begins())
    panel.both("ignores", lambda one: (one.at / ".gitignore").write_text("*.log\n"))
    for _ in range(3):
        panel.both("edits", panel.edits())
    if chance.random() < 0.8:
        panel.both("stages all", lambda one: one.git("add", "-A").returncode)
        first = ("commit", "-q", "-m", "first")
        panel.both("commits", lambda one: one.git(*first, check=False).returncode)
    for _ in range(chance.randint(5, 20)):
        does = chance.choices(
            (
                "edits",
                "rules",
                "one",
                "two",
                "shells",
                "told",
                "hides",
                "assumes",
                "bars",
                "ends_lines",
            ),
            (30, 10, 40, 10, 12, 8, 5, 4, 4, 5),
        )[0]
        if does in ("edits", "rules"):
            panel.both(does, getattr(panel, does)())
            if does == "rules" and chance.random() < 0.5:
                panel.one()
        elif does == "two":
            panel.two(beside)
        else:
            getattr(panel, does)()
    panel.told()
