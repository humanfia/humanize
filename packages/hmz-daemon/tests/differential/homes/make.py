"""Makes a home that somebody used for a while under an earlier hmz, by that hmz's own code.

    python3 packages/hmz-daemon/tests/differential/homes/make.py 0.4.5 <checkout of v0.4.5>

`<checkout>` is a worktree of that version after `uv sync --frozen --all-extras` and
`cargo build -p coganchor`; `uv` is on PATH, and `bwrap`, which Ai-chan's agent is held by. What it
leaves is `homes/<version>.tar.xz`: every directory of the home, as the daemon and its hosts left
it when they were killed.

It is to hold nothing of who made it, and git says the path and the machine in what it names by
a digest. So it is made at :data:`homes.AT`, on a machine called :data:`homes.HOST` whose id is
:data:`homes.MACHINE`: a machine to throw away. Made elsewhere it is left beside this file under
another name, to try the cases with.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).parents[1]))

from cases.chat import AGENT, codex, listens, talker
from cases.epic import MANIFEST, WORKS, attached, saves
from cases.flowverses import commit, flow, git, put, ref, verse
from sides import Side

from homes import AT, ECHO, HERE, HOST, MACHINE, SOCKETS, flat, machine, moves, things

if TYPE_CHECKING:
    from sides import Session

SETTINGS = """\
# What I set, by hand mostly.
enable_sentry = false     # not from here
prices = "{root}/srv/prices.json"
releases = false
scan_harnesses = false
language = "en"
name = "somebody"
of_a_later_day = "keep me"   # no hmz knows this one

[chat]
titles = false

[clis]
mine = ["mine", "--acp"]     # one of my own

[runtimes.ssh.lab]  # the lab, under the old name
host = "lab.example"
fallback = ["ssh:gpu"]

[runtimes.docker.box]
endpoint = "ssh://box"

[nous.smart]   # tried in turn
graph = ["claude/claude-haiku-4-5", "codex/gpt-5"]
tries = 2

[[fallbacks]]
spec = "codex/gpt-5"
tries = 1
to = ["claude/claude-haiku-4-5"]

[backup]
defaults = ["own"]
[[backup.targets]]
name = "own"
url = "file://{root}/srv/own.git"   # on this machine
policies = ["end"]

[tui]
theme = "nord"
of_nobody = 1

[somebody.elses]  # a whole table no hmz knows
list = [1, 2.5, "three", {{ a = true }}]
"""

#: The list of prices, as its source writes it.
PRICES = {
    "currency": "USD",
    "unit": "1M tokens",
    "versions": [
        {
            "date": "2026-01-01",
            "models": [
                {
                    "id": "claude-haiku-4-5",
                    "name": "Haiku",
                    "provider": "anthropic",
                    "pricingItems": [
                        {"category": "input_tokens", "price": 1},
                        {"category": "output_tokens", "price": 5},
                    ],
                }
            ],
        }
    ],
}


class Earlier(Side):
    """A home whose daemon is an earlier hmz, out of a checkout of it."""

    def __init__(self, version: str, checkout: Path) -> None:
        super().__init__("python")
        self.version, self.checkout = version, checkout
        self.env["USER"] = self.env["LOGNAME"] = "somebody"
        self.env["TZ"] = "UTC"
        # What a driver needs is taken from here, and nothing is asked for elsewhere.
        self.env |= {"UV_FIND_LINKS": str(self.root / "srv"), "UV_OFFLINE": "1"}
        self._confined = False

    @staticmethod
    def _made(above: Path) -> Path:
        at = Path(AT)
        if above != at.parent:
            return Side._made(above)  # noqa: SLF001 -- it is one
        at.mkdir(mode=0o700)
        return at

    def runs(self) -> tuple[list[str], dict[str, str]]:
        does = ["daemon", "serve"] if self.version == "0.4.5" else ["ctl", "run"]
        return [str(self.checkout / ".venv/bin/hmz"), *does], self.env

    def speaks(self) -> str:
        for at in ("prot", "protocol"):
            said = self.checkout / at / "daemon/openrpc.json"
            if said.exists():
                return str(json.loads(said.read_text())["info"]["version"])
        raise AssertionError(f"{self.checkout} is no checkout of hmz")

    def hmz(self, *words: str) -> str:
        ran = subprocess.run(
            [str(self.checkout / ".venv/bin/hmz"), *words],
            env=self.env, cwd=self.project, capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert ran.returncode == 0, (words, ran.stdout, ran.stderr)
        return ran.stdout

    def killed(self) -> None:
        """The daemon, its hosts and all they started, gone at once, as when power fails."""
        for one in self._sessions:
            one.close()
        self._sessions.clear()
        assert self._daemon is not None
        for one in self._leaders():
            os.killpg(one, signal.SIGKILL)
        self._daemon.wait()
        self._daemon = None


def must(client: Session, method: str, /, **params: Any) -> Any:
    said = client.call(method, **params)
    assert not (isinstance(said, dict) and "error" in said), (method, params, said)
    return said


def wheel(at: Path, module: Path) -> None:
    """What the drivers depend on: a package of one module, which needs no index."""
    name = module.stem
    of = f"{name}-1.0.dist-info"
    held = {
        module.name: module.read_text(),
        f"{of}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n",
        f"{of}/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: hand\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        ),
    }
    held[f"{of}/RECORD"] = "".join(f"{one},,\n" for one in held)
    with zipfile.ZipFile(at / f"{name}-1.0-py3-none-any.whl", "w") as archive:
        for one, said in held.items():
            archive.writestr(zipfile.ZipInfo(one, (2026, 1, 1, 0, 0, 0)), said)


def drivers(srv: Path, checkout: Path) -> None:
    """Drivers of somebody else's: those that version's own guides have one write.

    What they need besides is not in them but depended on, as the guide says of a real one's.
    """
    (guides,) = [at for at in (checkout / "tests/e2e", checkout / "e2e") if at.is_dir()]
    for kind, name in (("envdrivers", "skybox"), ("harnessdrivers", "echo-cli")):
        shutil.copytree(
            guides / kind / name, srv / name, ignore=shutil.ignore_patterns("*.pyc")
        )
        at = srv / name / "hmz.toml"
        needs = 'dependencies = ["skysdk==1.0"]\n\n[driver]\n'
        at.write_text(at.read_text().replace("\n[driver]\n", needs, 1))
    wheel(srv, srv / "skybox/skysdk.py")
    (srv / "skybox/skysdk.py").unlink()
    (srv / "platform").mkdir()


def over(one: dict[str, Any]) -> bool:
    return one["type"] == "ended"


def places(on: Earlier) -> None:
    """What was there before the daemon: repositories, a list of prices, and the settings."""
    srv = on.root / "srv"
    put(srv / "prices.json", json.dumps(PRICES))
    git(srv, "init", "-q", "--bare", "--initial-branch=main", "own.git")
    theirs = verse(srv / "theirs")
    flow(theirs / "inner", "inner", "one", "two")
    flow(theirs / "other", "other")
    commit(srv / "theirs", "v1.0.0")
    more = verse(srv / "more")
    flow(more / "extra", "extra")
    ref(more / "far", f"git+file://{srv}/theirs#flows/other")
    commit(srv / "more")
    drivers(srv, on.checkout)
    (on.config / "hmz/settings.toml").write_text(SETTINGS.format(root=on.root))
    for name in ("one", "two", "gone"):
        (on.root / name).mkdir()
    git(on.project, "init", "-q", "--initial-branch=main")
    put(on.project / "read.me", "a project\n")
    works = on.project / ".hmz/flows/works"
    put(works / "__init__.py", WORKS)
    put(works / "hmz.toml", MANIFEST)
    git(on.project, "add", ".")
    git(on.project, "commit", "-q", "-m", "first")
    flow(on.data / "hmz/flows/mine", "mine")
    put(on.home / ".claude/skills/own/SKILL.md", "---\nname: own\n---\nMine.\n")
    on.program("claude", talker())
    on.program("codex", codex())
    on.program("echo-cli", ECHO)
    uv = shutil.which("uv")
    assert uv is not None
    (on.bin / "uv").symlink_to(uv)


def kept(on: Earlier, client: Session) -> None:
    """Accounts, machines, settings, workspaces and secrets."""
    key = {"ANTHROPIC_API_KEY": "sk-of-nobody"}
    must(client, "accounts.create", cli="claude", name="work", way="key", answers=key)
    must(
        client,
        "accounts.create",
        cli="codex",
        name="own",
        way="env",
        answers={"A": "b"},
    )
    must(
        client,
        "accounts.create",
        cli="claude",
        name="old",
        way="env",
        answers={"C": "d"},
    )
    must(client, "accounts.copy", cli="claude", name="work", into="opencode")
    must(client, "accounts.remove", cli="claude", name="old")
    must(
        client, "runtimes.set", driver="ssh", name="gpu", config={"host": "gpu.example"}
    )
    must(client, "nous.set", name="cheap", graph=["claude/claude-haiku-4-5"], tries=1)
    must(client, "settings.set", look={"appearance": "dark"}, details=True)
    must(client, "settings.set", notifications={"kinds": {"asked": False}})
    must(client, "settings.set", ai_chan=AGENT, workspace=str(on.project), chat=AGENT)
    for name in ("one", "two", "gone"):
        must(client, "workspaces.add", workspace=str(on.root / name))
    must(client, "workspaces.forget", workspace=str(on.root / "two"))
    for name in ("phone", "laptop", "lost"):
        must(client, "secrets.generate", name=name)
    must(client, "secrets.rotate", name="laptop")
    must(client, "secrets.revoke", name="lost")
    must(client, "nous.scan")


def fetched_ones(on: Earlier, client: Session) -> None:
    """Flowverses, one of them edited by hand, their flows, and drivers of somebody else's."""
    srv = f"git+file://{on.root}/srv"
    must(client, "flowverses.add", url=f"{srv}/theirs")
    must(client, "flowverses.add", url=f"{srv}/more")
    must(client, "flowverses.install", flow="@theirs/inner")
    must(client, "flowverses.install", flow="@more/other")
    (clone,) = (on.data / "hmz/flowverses/theirs/clones").iterdir()
    with (clone / "flows/inner/__init__.py").open("a") as own:
        own.write("# mine, by hand\n")
    must(client, "envdrivers.install", source=str(on.root / "srv/skybox"))
    must(client, "harnessdrivers.install", source=str(on.root / "srv/echo-cli"))
    sky = {"endpoint": str(on.root / "srv/platform"), "api_key": "key-of-nobody"}
    must(client, "runtimes.set", driver="skybox", name="sky", config=sky)


def chats(on: Earlier, client: Session) -> None:
    """Chats: two turns, renamed; put away; in a worktree that is lost; still open at the end."""
    where = str(on.project)

    def had(task: str, *more: str, **given: Any) -> str:
        given = {"workspace": where, "agent": AGENT, "task": task, **given}
        slot = must(client, "chat.start", **given)["slot"]
        client.call("epic.attach", workspace=where, slot=slot)
        client.until(listens)
        for one in more:
            must(client, "chat.say", workspace=where, slot=slot, text=one)
            client.until(listens)
        return slot

    def ends(slot: str) -> str:
        must(client, "chat.say", workspace=where, slot=slot, text="")
        client.until(over)
        return must(client, "chat.list", workspace=where)["chats"][0]["id"]

    first = ends(had("one", "two"))
    must(client, "chat.rename", chat=first, title="The first of all")
    away = ends(had("put away"))
    must(client, "chat.archive", chat=away)
    ends(had("in a worktree", worktree=True))
    ends(had("in a worktree that is lost", worktree=True))
    ends(had("another agent", agent="codex@own/gpt-5"))
    ends(had("somebody else's", agent="echo-cli/echo-small"))
    ends(had("in one", workspace=where, permission="read-only"))
    # Open still: its host is killed between two turns.
    had("still open")


def talks(client: Session) -> None:
    """A conversation with Ai-chan, which is over; where nothing holds her agent, its end alone."""
    made = must(client, "aichan.create", scope="daemon", task="hello")
    at = {"workspace": made["workspace"], "slot": made["slot"]}
    client.call("epic.attach", **at)
    said = client.until(lambda one: listens(one) or over(one))
    if listens(said):
        must(client, "chat.say", **at, text="")
        client.until(over)
    else:
        print("Ai-chan could not talk here:", said["why"], file=sys.stderr)


def epics(on: Earlier, client: Session) -> None:
    """Epics: done, failed, stopped and picked up, and one that is killed midway."""
    where = str(on.project)
    sub = attached(client, where)
    good: dict[str, Any] = {
        "flow": "@local/works:works", "agents": {"worker": AGENT},
        "budget": {"duration": 60}, "sub": sub,
    }  # fmt: skip
    for how in ("returns", "raises"):
        must(client, "epic.start", task=how, params={"how": how}, **good)
        client.until(over)
    carries = {**good, "flow": "@local/works:carries", "remember": True}
    must(client, "epic.start", task="one", **carries)
    client.until(lambda one: one["type"] == "run" and one["epic"])
    saves(on)
    must(client, "epic.stop", sub=sub)
    client.until(over)
    (on.project / "go").touch()
    must(client, "epic.start", task="two", resume=True, **carries)
    client.until(over)
    (on.project / "go").unlink()
    must(client, "epic.start", task="to be resumed", **carries)
    client.until(lambda one: one["type"] == "run" and one["epic"])
    time.sleep(1)
    must(client, "epic.stop", sub=sub)
    client.until(over)
    # Never ended: all of it is killed as it goes.
    must(client, "epic.start", task="killed midway", **carries)
    client.until(lambda one: one["type"] == "run" and one["epic"])
    time.sleep(1.5)


def lived(on: Earlier) -> None:
    """What somebody did with it for a while, a family of methods after another."""
    places(on)
    client = on.start()
    kept(on, client)
    fetched_ones(on, client)
    chats(on, client)
    talks(client)
    epics(on, client)
    must(client, "notices.list")
    on.hmz("skills" if on.version == "0.4.5" else "skill", "add", "--for", "claude")
    on.killed()
    # The worktree a chat worked in is gone, and so is a directory it had been told of.
    trees = on.root.glob("state/hmz/envs/*/worktrees/*")
    shutil.rmtree(max(trees, key=lambda at: at.stat().st_mtime))
    shutil.rmtree(on.root / "gone")


def packs(on: Earlier, to: Path) -> None:
    """Keeps all of it but what is put there anew, or is nobody's to keep."""
    left = [at for at in things(on.root) if at.is_socket()]
    names = "".join(f"{at.relative_to(on.root)}\n" for at in left)
    (on.root / SOCKETS).write_text(names)
    for one in (
        "bin",
        "tmp",
        "cache/uv",
        "daemon.out",
        "claude/standin.log",
        "claude/heard.log",
    ):
        shutil.rmtree(on.root / one, ignore_errors=True)
        (on.root / one).unlink(missing_ok=True)
    root = str(on.root)
    moves(on.root, (root, AT), (flat(root), flat(AT)), (machine(), MACHINE))

    def nobodys(one: tarfile.TarInfo) -> tarfile.TarInfo | None:
        one.uid = one.gid = 0
        one.uname = one.gname = ""
        return None if "__pycache__" in one.name else one

    with tarfile.open(to, "w:xz", preset=9) as archive:
        archive.add(on.root, ".", filter=nobodys)


def main() -> None:
    version, checkout = sys.argv[1], Path(sys.argv[2]).resolve()
    os.umask(0o022)
    with Earlier(version, checkout) as on:
        lived(on)
        nobodys = (str(on.root), socket.gethostname(), machine()) == (AT, HOST, MACHINE)
        packs(on, HERE / f"{'' if nobodys else 'tried-'}{version}.tar.xz")


if __name__ == "__main__":
    main()
