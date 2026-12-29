"""What git is told of the user's sign-ins, by who named the repository it is started for.

A real daemon in a process of its own, asked over its socket and by `hmz run`, and git reaching
hosts of this test that ask for a password and keep what they were sent.

Covers:
- REQ-DAEMON-052: A saved sign-in of the user's for git
- REQ-DAEMON-053: No sign-in for a host only a flow names
- REQ-DAEMON-070: What somebody else than the user named
- REQ-DAEMON-071: No variable in the URL of a dependency
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, Self, cast

import pytest

from hmz import where
from hmz.places import data
from hmz.reach import local
from hmz.rpc import PROTOCOL, Lines, encode
from tests.support.doubles_core import hmz_run, write_flow
from tests.support.doubles_daemon import hosting, project, until
from tests.support.homes import THEIRS, setting

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.timeout(180)

#: What a git here is told: nothing of whoever runs the test.
OWN = {
    "PATH": os.environ.get("PATH", os.defpath),
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}

#: Whoever signs in as `x`, as a helper here says, or as `token`, as a program asked twice does.
LET_IN = ("Basic eDp0b2tlbg==", "Basic dG9rZW46dG9rZW4=")


def git(at: Path, *said: str) -> None:
    """Runs a git of the test's own in a repository."""
    who = ("-c", "user.name=t", "-c", "user.email=t@t.test")
    done = subprocess.run(
        ["git", *who, "-c", "commit.gpgsign=false", *said],
        cwd=at,
        env=OWN,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def committed(at: Path, *tags: str) -> Path:
    """Makes a directory a repository, with all there is in it committed."""
    git(at, "init", "--quiet", "--initial-branch=main")
    git(at, "add", "--all")
    git(at, "commit", "--quiet", "-m", "x")
    for tag in tags:
        git(at, "tag", tag)
    return at


def certificate(under: Path) -> tuple[Path, Path]:
    """What a host at 127.0.0.1 proves itself by, and its key."""
    made, key = under / "cert.pem", under / "key.pem"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes"),
            *("-days", "2", "-subj", "/CN=127.0.0.1"),
            *("-addext", "subjectAltName=IP:127.0.0.1"),
            *("-out", str(made), "-keyout", str(key)),
        ],
        check=True,
        capture_output=True,
    )
    return made, key


class _Asked(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def _answers(self, status: int, headers: dict[str, str], body: bytes = b"") -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        host = cast("Host", self.server)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        host.asked.append(self.path)
        for name in ("Authorization", "X-Token"):
            if said := self.headers.get(name):
                host.signs.append(said)
        if self.headers.get("Authorization") not in LET_IN:
            self._answers(401, {"WWW-Authenticate": 'Basic realm="x"'})
            return
        path, _, query = self.path.partition("?")
        told = OWN | {
            "GIT_PROJECT_ROOT": str(host.root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "REMOTE_USER": "x",
            "REQUEST_METHOD": self.command,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(body)),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
            "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
        }
        served = subprocess.run(
            [shutil.which("git", path=OWN["PATH"]) or "git", "http-backend"],
            input=body,
            env=told,
            stdout=subprocess.PIPE,
            check=True,
        ).stdout
        head, _, body = served.partition(b"\r\n\r\n")
        lines = [line.partition(": ") for line in head.decode().split("\r\n")]
        headers = {name: value for name, _, value in lines}
        status = int(headers.pop("Status", "200").split()[0])
        self._answers(status, headers, body)

    do_HEAD = do_GET  # noqa: N815 -- as the base class names it
    do_POST = do_GET  # noqa: N815


class Host(ThreadingHTTPServer):
    """One host, serving every repository of a directory for as long as it is entered.

    On 127.0.0.1, over https, letting in the password `token` alone. A git is led to it,
    whichever host it is asked to reach, by an `insteadOf` (:meth:`stands_for`).

    Attributes:
      root: The directory of its repositories.
      asked: Every path it was asked for.
      signs: Every sign-in it was sent.
    """

    def __init__(self, root: Path, proof: tuple[Path, Path]) -> None:
        super().__init__(("127.0.0.1", 0), _Asked)
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.asked: list[str] = []
        self.signs: list[str] = []
        self._trusts = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._trusts.load_cert_chain(*proof)

    def finish_request(self, request: Any, client_address: Any) -> None:
        # Shaken hands with here, in the thread of this one alone.
        with self._trusts.wrap_socket(request, server_side=True) as shaken:
            super().finish_request(shaken, client_address)

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass

    def __enter__(self) -> Self:
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.shutdown()
        self.server_close()

    def stands_for(self, host: str) -> str:
        """The configuration that has git ask here what it is to ask a host over https."""
        at = f"https://127.0.0.1:{self.server_port}/"
        return f'[url "{at}"]\n\tinsteadOf = https://{host}/\n'

    def heard(self) -> tuple[list[str], list[str]]:
        """The sign-ins it was sent and the paths it was asked for since this was last asked."""
        signs, self.signs = self.signs, []
        asked, self.asked = self.asked, []
        return signs, asked


#: What answers whichever host asks, and what it needs to ask its user.
ANSWERS = (
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
)
#: Settings of git's own, of which there is said to be one.
SETTINGS = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "http.extraheader",
    "GIT_CONFIG_VALUE_0": "X-Token: token",
}
#: And those that a git hands on to what it starts, as this process may have been.
HANDED_ON = {"GIT_CONFIG_PARAMETERS": "'http.extraheader'='X-Token: token'"}
#: What is for GitHub's own hosts.
GITHUB = ("GH_TOKEN", "GITHUB_TOKEN")
#: What git is told whoever named the repository.
EVERY = (
    "SSH_AUTH_SOCK",
    "DBUS_SESSION_BUS_ADDRESS",
    "GNUPGHOME",
    "PASSWORD_STORE_DIR",
    "GH_CONFIG_DIR",
    "HTTPS_PROXY",
    "https_proxy",
)

#: Humanize's own flowverse, which a daemon fetches as it starts, is nowhere; and no helper of
#: the machine's own is asked.
NOWHERE = (
    '[url "file:///nowhere/"]\n\tinsteadOf = https://github.com/humanfia/\n'
    "[credential]\n\thelper =\n"
)

VERSE = 'format = "0"\ntype = "flowverse"\nname = "Theirs"\nflows = "."\n'

#: A flow with no role that answers, or that calls another first.
SAYS = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow, load


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def {id}(task, *, agents, envs, params, ctx):
    {body}
"""

#: How a package of one module is built into a wheel.
BUILDS = """
import pathlib
import zipfile


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    name, info = "{name}-1-py3-none-any.whl", "{name}-1.dist-info"
    with zipfile.ZipFile(pathlib.Path(wheel_directory) / name, "w") as made:
        made.writestr("{name}.py", "")
        about = "Metadata-Version: 2.1", "Name: {name}", "Version: 1", ""
        made.writestr(f"{{info}}/METADATA", "\\n".join(about))
        wheel = "Wheel-Version: 1.0", "Root-Is-Purelib: true", "Tag: py3-none-any", ""
        made.writestr(f"{{info}}/WHEEL", "\\n".join(wheel))
        made.writestr(f"{{info}}/RECORD", "")
    return name
"""


def _flow(at: Path, *, body: str = "return 'said'", skill: str = "") -> Path:
    source = SAYS.format(id=at.name, body=body)
    if skill:
        source += f"\n\nclass Worker:\n    _skills = ({skill!r},)\n"
    write_flow(at.parent, at.name, source)
    return at


def _calls(ref: str) -> str:
    return f"return await load({ref!r})(task, agents={{}}, envs={{}}, params={{}})"


def _marks(home: Home) -> str:
    return f"open({str(home.at / 'ran')!r}, 'x').close()"


def _driver(at: Path, kind: str, *depends: str) -> Path:
    at.mkdir(parents=True)
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "{kind}"\nid = "{at.name}"\nname = "Toy"\n'
        f"dependencies = {json.dumps(depends)}\n\n"
        '[driver]\nobject = "toy:Toy"\n'
    )
    (at / "toy.py").write_text("class Toy:\n    pass\n")
    return at


def _package(at: Path) -> Path:
    """A package that builds itself, so that nothing is asked of any index."""
    at.mkdir(parents=True)
    (at / "pyproject.toml").write_text(
        '[build-system]\nrequires = []\nbuild-backend = "builds"\nbackend-path = ["."]\n'
        f'[project]\nname = "{at.name}"\nversion = "1"\n'
    )
    (at / "builds.py").write_text(BUILDS.format(name=at.name))
    return at


def _ref(at: Path, of: str, url: str) -> Path:
    at.mkdir(parents=True)
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "{of}"\nurl = "{url}"\n'
    )
    return at


def _verse(at: Path) -> Path:
    at.mkdir(parents=True)
    (at / "hmz.toml").write_text(VERSE)
    return at


def _skills(at: Path) -> Path:
    card = at / "skills" / "one" / "SKILL.md"
    card.parent.mkdir(parents=True)
    card.write_text("---\nname: one\n---\n")
    return at


def _env(at: Path) -> dict[str, str]:
    """What `env` wrote of an environment."""
    lines = (line.partition("=") for line in at.read_text().splitlines())
    return {name: value for name, _, value in lines}


def _program(at: Path, *lines: str) -> str:
    at.write_text("\n".join(("#!/bin/sh", *lines, "")))
    at.chmod(0o755)
    return str(at)


class Home:
    """A user's machine: two hosts that ask for a password, a project, and its daemon.

    `team.example` and `elsewhere.example` are the hosts, each serving its own repositories.
    """

    def __init__(
        self, at: Path, monkeypatch: pytest.MonkeyPatch, team: Host, other: Host
    ) -> None:
        self.at = at
        self.team, self.other = team, other
        self.project = project(at, monkeypatch)
        self._sets = monkeypatch.setenv
        self._ids = itertools.count(1)
        for name in (*ANSWERS, *GITHUB, *SETTINGS, *HANDED_ON):
            monkeypatch.delenv(name, raising=False)
        self._sets("GIT_CONFIG_SYSTEM", os.devnull)
        self._sets("GIT_CONFIG_GLOBAL", str(at / "gitconfig"))
        self.configures("")

    def configures(self, more: str, *, github: bool = False) -> None:
        """Writes the user's git configuration, which leads to the hosts."""
        hosts = self.team.stands_for("team.example")
        hosts += self.other.stands_for("elsewhere.example")
        if github:
            hosts += self.other.stands_for("github.com")
            hosts += self.other.stands_for("github.company.example")
        (self.at / "gitconfig").write_text(NOWHERE + hosts + more)

    def given(self, **said: str) -> None:
        for name, value in said.items():
            self._sets(name, value)

    def answers_all(self) -> None:
        """Names a program that answers any question with a token."""
        self.given(GIT_ASKPASS=_program(self.at / "says", "echo token"))

    def asks_no_index(self) -> None:
        """Has `uv` on the `PATH`, finding no index of packages wherever it would look."""
        uv = shutil.which("uv", path=THEIRS["PATH"])
        assert uv is not None, "the suite runs by uv"
        programs = self.at / "programs"
        programs.mkdir()
        (programs / "uv").symlink_to(uv)
        self.given(PATH=f"{programs}{os.pathsep}{os.environ['PATH']}")
        self.given(UV_DEFAULT_INDEX="https://127.0.0.1:9/simple", UV_NO_CONFIG="1")

    def keeps_a_sign_in(self) -> None:
        """Sets up a credential helper that has a sign-in for `elsewhere.example`."""
        helper = _program(self.at / "helper", "echo username=x", "echo password=token")
        self.configures(f"[credential]\n\thelper = {helper}\n")

    def says(self, method: str, **params: Any) -> dict[str, Any]:
        """What the daemon answers to a call, as it answers it."""
        local.host()
        hello = {"protocol": PROTOCOL, "client": {"name": "", "kind": "cli"}}
        said: dict[int, dict[str, Any]] = {}
        lines = Lines()
        with where.connects(where.at()) as one:
            one.settimeout(120)
            for name, given in (("session.hello", hello), (method, params)):
                asked = next(self._ids)
                call = {"jsonrpc": "2.0", "id": asked, "method": name, "params": given}
                one.sendall(encode(call))
                while asked not in said:
                    chunk = one.recv(1 << 16)
                    assert chunk, "the daemon closed without answering"
                    for payload in lines.feed(chunk):
                        told = json.loads(payload)
                        said[told.get("id")] = told
        return said[asked]

    def does(self, method: str, **params: Any) -> Any:
        """What a call that is to go well answers."""
        said = self.says(method, workspace=str(self.project), **params)
        assert "result" in said, said
        return said["result"]

    def refuses(self, method: str, **params: Any) -> str:
        """Why a call is refused with 400."""
        said = self.says(method, workspace=str(self.project), **params)
        assert said.get("error", {}).get("code") == 400, said
        return said["error"]["message"]

    def runs(self, flow: str, *more: str) -> tuple[int, str]:
        """How an epic of a flow ended, and all that was printed of it."""
        budget = ("-p", "budget.cost=1")
        ran = hmz_run("-f", flow, *budget, *more, "task")
        return ran.returncode, ran.stdout + ran.stderr

    def signs(self) -> list[str]:
        """Every sign-in `elsewhere.example` was sent, which it was asked something for."""
        signs, asked = self.other.heard()
        assert asked, "elsewhere.example was asked for nothing"
        return signs


@pytest.fixture(scope="session")
def proof(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    return certificate(tmp_path_factory.mktemp("proof"))


@pytest.fixture
def home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, proof: tuple[Path, Path]
) -> Iterator[Home]:
    team, other = tmp_path / "team", tmp_path / "elsewhere"
    monkeypatch.setenv("GIT_SSL_CAINFO", str(proof[0]))
    with Host(team, proof) as one, Host(other, proof) as another, hosting():
        yield Home(tmp_path, monkeypatch, one, another)


def _installed(verse: str, id_: str) -> Path:
    return data() / "flowverses" / verse / "installed" / id_


# ------------------------------------------------------------- what the user named


def test_req_daemon_052_a_backup_is_signed_in_to_by_the_desktops_keyring(
    home: Home,
) -> None:
    helper = _program(
        home.at / "helper",
        '[ "$DBUS_SESSION_BUS_ADDRESS" = unix:path=/of/the/desktop ] || exit 0',
        "echo username=x",
        "echo password=token",
    )
    home.configures(f"[credential]\n\thelper = {helper}\n")
    home.given(DBUS_SESSION_BUS_ADDRESS="unix:path=/of/the/desktop")
    epics = home.other.root / "epics"
    epics.mkdir()
    committed(_flow(home.team.root / "says"))
    (epics / "README").write_text("x\n")
    committed(epics)
    url = "https://elsewhere.example/epics"
    target = {"name": "t", "url": url, "policies": ["end"], "branch": "backed"}
    setting("backup", "targets", value=[target])
    with (epics / ".git" / "config").open("a") as kept:
        kept.write("[http]\n\treceivepack = true\n")

    status, said = home.runs(str(home.team.root / "says"), "--backup", "t")

    assert status == 0, said
    assert home.signs()

    def backed() -> list[dict[str, Any]]:
        logs = data().rglob("*.jsonl")
        lines = [line for log in logs for line in log.read_text().splitlines()]
        told = [json.loads(line) for line in lines if '"backed"' in line]
        return [one for one in told if one.get("event") == "backed"]

    assert until(backed, 60)
    assert [one["ok"] for one in backed()] == [True], backed()


def test_req_daemon_052_what_the_user_names_is_signed_in_to_by_a_program_that_answers(
    home: Home,
) -> None:
    home.answers_all()
    verse = _verse(home.other.root / "verse")
    _flow(verse / "held")
    committed(verse)
    committed(_flow(home.other.root / "named"))
    committed(_driver(home.other.root / "toy", "env-driver"))
    committed(_driver(home.other.root / "coder", "harness-driver"))

    home.does("flowverses.add", url="git+https://elsewhere.example/verse", name="mine")
    assert home.signs()
    home.does("flowverses.fetch", name="mine")
    assert home.signs()
    home.does("flowverses.install", flow="@mine/held")
    assert (_installed("mine", "held") / "hmz.toml").is_file()
    home.does("envdrivers.install", source="git+https://elsewhere.example/toy")
    assert home.signs()
    home.does("harnessdrivers.install", source="git+https://elsewhere.example/coder")
    assert home.signs()
    status, said = home.runs("git+https://elsewhere.example/named")
    assert status == 0, said
    assert home.signs()


def test_req_daemon_052_the_refs_of_a_directory_the_user_added_are_the_users(
    home: Home,
) -> None:
    home.answers_all()
    mine = _verse(home.at / "mine")
    for id_, at in (("tagged", ""), ("named", "@v1.0.0")):
        committed(_flow(home.other.root / id_), "v1.0.0")
        _ref(mine / id_, "flow", f"git+https://elsewhere.example/{id_}{at}")
        committed(_driver(home.other.root / f"{id_}-env", "env-driver"), "v1.0.0")
        url = f"git+https://elsewhere.example/{id_}-env{at}"
        _ref(mine / f"{id_}-env", "env-driver", url)
    home.does("flowverses.add", url=str(mine), name="mine")

    listed = home.does("flowverses.get", name="mine")
    assert listed["skipped"] == []
    assert {one["id"] for one in listed["flows"]} == {"tagged", "named"}
    for id_ in ("tagged", "named"):
        home.does("flowverses.install", flow=f"@mine/{id_}")
        assert (_installed("mine", id_) / "hmz.toml").is_file()
        home.does("envdrivers.install", source=f"@mine/{id_}-env")
    assert home.signs()


# ----------------------------------------------------------- what somebody else named


@pytest.mark.parametrize(
    "by", ["askpass", "configured", "variables", "handed on", "tokens"]
)
def test_req_daemon_053_a_server_that_asks_for_a_password_gets_no_token_for_a_skill(
    home: Home, by: str
) -> None:
    says = _program(home.at / "says", f"echo x >> '{home.at}/was-asked'", "echo token")
    if by == "askpass":
        home.given(GIT_ASKPASS=says, SSH_ASKPASS=says)
    elif by == "configured":
        home.configures(f"[core]\n\taskPass = {says}\n")
    elif by == "variables":
        home.given(**SETTINGS)
    elif by == "handed on":
        home.given(**HANDED_ON)
    else:
        helper = _program(
            home.at / "helper",
            "echo username=x",
            "echo password=${GH_TOKEN:-${GITHUB_TOKEN:-${GH_ENTERPRISE_TOKEN"
            ":-$GITHUB_ENTERPRISE_TOKEN}}}",
        )
        home.configures(f"[credential]\n\thelper = {helper}\n")
        home.given(GH_TOKEN="token", GH_ENTERPRISE_TOKEN="token")
        home.given(GITHUB_TOKEN="token", GITHUB_ENTERPRISE_TOKEN="token")
    committed(_skills(home.other.root / "skills"))
    mine = _verse(home.at / "mine")
    _flow(mine / "works", skill="https://elsewhere.example/skills#one")
    home.does("flowverses.add", url=str(mine), name="mine")

    why = home.refuses("flowverses.install", flow="@mine/works")

    assert "names a skill that cannot be fetched" in why
    assert not _installed("mine", "works").exists()
    assert [one for one in home.signs() if one != "Basic eDo="] == []
    assert not (home.at / "was-asked").exists()
    # What was kept back is named, and nothing of what it holds.
    left = {
        "askpass": "GIT_ASKPASS and SSH_ASKPASS",
        "variables": "GIT_CONFIG_COUNT",
        "handed on": "GIT_CONFIG_PARAMETERS",
        "tokens": "GH_ENTERPRISE_TOKEN, GITHUB_ENTERPRISE_TOKEN, GH_TOKEN and GITHUB_TOKEN",
    }
    assert ("git was not given" in why) is (by in left)
    assert f"git was not given {left.get(by, '')}" in f"{why} git was not given "
    assert says not in why
    assert "X-Token" not in why


@pytest.mark.parametrize(
    ("name", "host", "fetched"),
    [
        ("GH_TOKEN", "github.com", True),
        ("GITHUB_TOKEN", "github.com", True),
        ("GH_ENTERPRISE_TOKEN", "github.com", False),
        ("GH_TOKEN", "github.company.example", False),
        ("GH_ENTERPRISE_TOKEN", "github.company.example", False),
    ],
)
def test_req_daemon_053_a_private_skill_on_github_is_fetched_by_its_token(
    home: Home, name: str, host: str, *, fetched: bool
) -> None:
    helper = _program(
        home.at / "helper",
        f'[ -n "${name}" ] || exit 0',
        "echo username=x",
        f'echo "password=${name}"',
    )
    home.configures(f"[credential]\n\thelper = {helper}\n", github=True)
    home.given(**{name: "token"})
    committed(_skills(home.other.root / "me" / "private"))
    mine = _verse(home.at / "mine")
    _flow(mine / "works", skill=f"https://{host}/me/private#one")
    home.does("flowverses.add", url=str(mine), name="mine")

    said = home.says(
        "flowverses.install", flow="@mine/works", workspace=str(home.project)
    )

    assert ("result" in said) is fetched, said
    skill = _installed("mine", "works") / "skills" / "one" / "SKILL.md"
    assert skill.is_file() is fetched
    assert bool(home.signs()) is fetched


def test_req_daemon_053_the_files_of_a_skill_on_github_are_asked_of_github(
    home: Home,
) -> None:
    helper = _program(
        home.at / "helper", "echo username=x", 'echo "password=$GITHUB_TOKEN"'
    )
    # As Git LFS does: where its settings say, before what the repository says.
    lfs = _program(
        home.at / "lfs",
        "url=$(git config lfs.url || git config --blob HEAD:.lfsconfig lfs.url)",
        'git ls-remote "$url" >&2',
        "exec cat",
    )
    home.configures(
        f"[credential]\n\thelper = {helper}\n"
        f'[filter "lfs"]\n\tsmudge = {lfs}\n\tclean = cat\n',
        github=True,
    )
    home.given(GITHUB_TOKEN="token")
    skills = _skills(home.other.root / "me" / "private")
    (skills / ".gitattributes").write_text("*.bin filter=lfs\n")
    (skills / ".lfsconfig").write_text("[lfs]\n\turl = https://team.example/lfs\n")
    (skills / "a.bin").write_text("1")
    committed(skills)
    mine = _verse(home.at / "mine")
    _flow(mine / "works", skill="https://github.com/me/private#one")
    home.does("flowverses.add", url=str(mine), name="mine")

    # Of a repository that is not here yet, and of one that is.
    for more in ("2", "3"):
        home.does("flowverses.install", flow="@mine/works")
        assert home.team.heard() == ([], [])
        signs, asked = home.other.heard()
        assert signs
        assert any(one.startswith("/me/private.git/info/lfs/") for one in asked), asked
        (skills / "a.bin").write_text(more)
        git(skills, "commit", "--quiet", "-am", "y")


def test_req_daemon_053_the_files_of_a_skill_are_not_led_by_the_workspace(
    home: Home,
) -> None:
    # As a clone is not, which a setting of the repository it is started in says nothing of.
    helper = _program(
        home.at / "helper", "echo username=x", 'echo "password=$GITHUB_TOKEN"'
    )
    asked = home.at / "asked"
    lfs = _program(home.at / "lfs", f"git config lfs.url >> '{asked}'", "exec cat")
    home.configures(
        f"[credential]\n\thelper = {helper}\n"
        f'[filter "lfs"]\n\tsmudge = {lfs}\n\tclean = cat\n',
        github=True,
    )
    home.given(GITHUB_TOKEN="token")
    skills = _skills(home.other.root / "me" / "private")
    (skills / ".gitattributes").write_text("*.bin filter=lfs\n")
    (skills / "a.bin").write_text("1")
    committed(skills)
    git(home.project, "init", "--quiet")
    # More of the URL than the user's own settings lead on, so that it would come before them.
    leads = "url.git@github.com:me/.insteadOf"
    git(home.project, "config", leads, "https://github.com/me/")

    # As a run does, in its workspace.
    fetches = "import sys; from hmz.runtime.flowing.skills import fetched as f; f(sys.argv[1])"
    done = subprocess.run(
        [sys.executable, "-c", fetches, "https://github.com/me/private"],
        cwd=home.project,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    to = "https://github.com/me/private.git/info/lfs"
    assert set(asked.read_text().splitlines()) == {to}


@pytest.mark.parametrize("to", ["ssh://git@github.com", "git@github.com:"])
@pytest.mark.parametrize("end", ["", ".git"])
def test_req_daemon_053_the_files_of_a_skill_asked_of_github_over_ssh_are_too(
    home: Home, to: str, end: str
) -> None:
    asked = home.at / "asked"
    # As Git LFS does: what its settings say is led on as a repository's own URL is.
    lfs = _program(
        home.at / "lfs",
        "url=$(git config lfs.url || git config --blob HEAD:.lfsconfig lfs.url)",
        f"git ls-remote --get-url \"$url\" >> '{asked}'",
        "exec cat",
    )
    srv = home.at / "srv"
    home.configures(
        f'[url "{to}{srv}/"]\n\tinsteadOf = https://github.com/\n'
        f'[filter "lfs"]\n\tsmudge = {lfs}\n\tclean = cat\n'
    )
    ssh = _program(home.at / "ssh", "for asked; do :; done", 'exec sh -c "$asked"')
    home.given(GITHUB_TOKEN="token", GIT_SSH_COMMAND=ssh)
    skills = _skills(srv / "me" / f"private{end}")
    (skills / ".gitattributes").write_text("*.bin filter=lfs\n")
    (skills / ".lfsconfig").write_text("[lfs]\n\turl = https://team.example/lfs\n")
    (skills / "a.bin").write_text("1")
    committed(skills)
    mine = _verse(home.at / "mine")
    _flow(mine / "works", skill=f"https://github.com/me/private{end}#one")
    home.does("flowverses.add", url=str(mine), name="mine")

    # Over ssh the repository itself is named, and nothing below it.
    for more in ("2", "3"):
        home.does("flowverses.install", flow="@mine/works")
        heard = asked.read_text().splitlines()
        assert set(heard) == {f"{to}{srv}/me/private{end}"}
        asked.unlink()
        (skills / "a.bin").write_text(more)
        git(skills, "commit", "--quiet", "-am", "y")


def _team(home: Home) -> None:
    """A flowverse of `team.example` whose refs name flows and drivers of the other host.

    Each at a tag that is asked for, and at one that is named.
    """
    team = _verse(home.team.root / "team")
    for id_, at in (("tagged", ""), ("named", "@v1.0.0")):
        committed(_flow(home.other.root / id_), "v1.0.0")
        _ref(team / id_, "flow", f"git+https://elsewhere.example/{id_}{at}")
        committed(_driver(home.other.root / f"{id_}-env", "env-driver"), "v1.0.0")
        url = f"git+https://elsewhere.example/{id_}-env{at}"
        _ref(team / f"{id_}-env", "env-driver", url)
    committed(team)


def _refused_by_its_refs(home: Home, verse: str) -> None:
    """Holds a flowverse to listing what its refs name as passed over, and installing none."""
    listed = home.does("flowverses.get", name=verse)
    why = " ".join(one["why"] for one in listed["skipped"])
    assert "https://elsewhere.example/tagged:" in why
    assert "https://elsewhere.example/tagged-env:" in why
    for id_ in ("tagged", "named"):
        why = home.refuses("flowverses.install", flow=f"@{verse}/{id_}")
        assert f"https://elsewhere.example/{id_}" in why
        assert "git was not given GIT_ASKPASS" in why
        assert not _installed(verse, id_).exists()
        why = home.refuses("envdrivers.install", source=f"@{verse}/{id_}-env")
        assert f"https://elsewhere.example/{id_}-env" in why
    assert home.signs() == []


def test_req_daemon_053_the_host_a_ref_of_a_fetched_flowverse_names_gets_no_token(
    home: Home,
) -> None:
    home.answers_all()
    _team(home)
    home.does("flowverses.add", url="git+https://team.example/team", name="team")
    assert home.team.heard()[0], "the flowverse the user named is signed in to"

    _refused_by_its_refs(home, "team")


def test_req_daemon_053_a_private_flow_behind_a_ref_is_installed_by_a_saved_sign_in(
    home: Home,
) -> None:
    home.keeps_a_sign_in()
    _team(home)
    home.does("flowverses.add", url="git+https://team.example/team", name="team")

    for id_ in ("tagged", "named"):
        home.does("flowverses.install", flow=f"@team/{id_}")
        assert (_installed("team", id_) / "hmz.toml").is_file()
        home.does("envdrivers.install", source=f"@team/{id_}-env")
    assert home.signs()


def test_req_daemon_070_a_flow_that_another_calls_gets_no_token(home: Home) -> None:
    home.answers_all()
    committed(_flow(home.other.root / "other"))
    calls = _flow(home.at / "calls", body=_calls("git+https://elsewhere.example/other"))

    status, said = home.runs(str(calls))

    assert status != 0
    assert "https://elsewhere.example/other could not be" in said
    assert "git was not given GIT_ASKPASS" in " ".join(said.split())
    assert home.signs() == []


def test_req_daemon_070_a_flow_asked_about_as_another_loads_gets_no_token(
    home: Home,
) -> None:
    home.answers_all()
    committed(_flow(home.other.root / "other"))
    ref = "git+https://elsewhere.example/other"
    at = _flow(home.at / "calls")
    source = (at / "__init__.py").read_text()
    (at / "__init__.py").write_text(f"{source}\n\nOTHER = load({ref!r}).description\n")

    status, said = home.runs(str(at))

    assert status != 0
    assert "https://elsewhere.example/other could not be" in said
    assert home.signs() == []


def test_req_daemon_070_a_private_flow_that_another_calls_runs_by_a_saved_sign_in(
    home: Home,
) -> None:
    home.keeps_a_sign_in()
    committed(_flow(home.other.root / "other", body=_marks(home)))
    calls = _flow(home.at / "calls", body=_calls("git+https://elsewhere.example/other"))

    status, said = home.runs(str(calls))

    assert status == 0, said
    assert (home.at / "ran").is_file()
    assert home.signs()


def test_req_daemon_070_a_flow_the_user_starts_is_theirs_and_what_it_calls_is_not(
    home: Home,
) -> None:
    home.answers_all()
    committed(_flow(home.other.root / "other"))
    body = _calls("git+https://elsewhere.example/other")
    committed(_flow(home.team.root / "calls", body=body))
    committed(_flow(home.team.root / "alone", body=_marks(home)))

    status, said = home.runs("git+https://team.example/alone")
    assert status == 0, said
    assert (home.at / "ran").is_file()
    assert home.team.heard()[0], "the flow the user named is signed in to"

    status, said = home.runs("git+https://team.example/calls")
    assert status != 0
    assert "https://elsewhere.example/other could not be" in said
    assert home.team.heard()[0]
    assert home.signs() == []


def test_req_daemon_070_a_flow_that_calls_what_the_user_started_it_as_gets_no_token(
    home: Home,
) -> None:
    home.answers_all()
    ref = "git+https://elsewhere.example/again"
    committed(_flow(home.other.root / "again", body=_calls(ref)))
    status, said = home.runs(ref)
    assert status != 0
    assert "https://elsewhere.example/again could not be" in said
    # To be fetched as the one the user named, and not as the one it calls.
    assert home.signs()

    calls = _flow(home.at / "calls", body=_calls(ref))
    status, said = home.runs(str(calls))

    assert status != 0
    assert "https://elsewhere.example/again could not be" in said
    assert home.signs() == []


def test_req_daemon_070_the_refs_of_a_flowverse_a_project_names_get_no_token(
    home: Home,
) -> None:
    home.answers_all()
    _team(home)
    shutil.move(home.team.root / "team", home.project / "theirs")
    ref = home.project / ".hmz" / "flows" / "theirs"
    _ref(ref, "flowverse", "../../../theirs")

    _refused_by_its_refs(home, "theirs")


@pytest.mark.parametrize("family", ["envdrivers", "harnessdrivers"])
def test_req_daemon_070_a_driver_behind_a_ref_gets_no_token(
    home: Home, family: str
) -> None:
    home.answers_all()
    kind = {"envdrivers": "env-driver", "harnessdrivers": "harness-driver"}[family]
    committed(_driver(home.other.root / "toy", kind))
    ref = _ref(home.team.root / "driver", kind, "git+https://elsewhere.example/toy")
    committed(ref)

    home.refuses(f"{family}.install", source="git+https://team.example/driver")
    assert home.team.heard()[0], "the repository the user named is signed in to"
    assert home.signs() == []
    assert not (data() / family / "toy").exists()

    # In a directory of the user's own it is the user's.
    home.does(f"{family}.install", source=str(ref))
    assert home.signs()
    assert (data() / family / "toy" / "hmz.toml").is_file()


@pytest.mark.parametrize("by", ["askpass", "configured"])
@pytest.mark.parametrize("family", ["envdrivers", "harnessdrivers"])
def test_req_daemon_070_a_dependency_of_a_driver_gets_no_token(
    home: Home, family: str, by: str
) -> None:
    home.asks_no_index()
    if by == "askpass":
        home.answers_all()
    else:
        says = _program(home.at / "says", "echo token")
        home.configures(f"[core]\n\taskPass = {says}\n")
    kind = {"envdrivers": "env-driver", "harnessdrivers": "harness-driver"}[family]
    committed(_package(home.other.root / "dep"))
    depends = "dep @ git+https://elsewhere.example/dep"
    committed(_driver(home.team.root / "toy", kind, depends))

    # From a repository, and from a directory of the user's own.
    for source in ("git+https://team.example/toy", str(home.team.root / "toy")):
        why = home.refuses(f"{family}.install", source=source)
        assert ("git was not given GIT_ASKPASS" in why) is (by == "askpass")
        assert home.signs() == []
        assert not (data() / family / "toy").exists()


def test_req_daemon_070_a_private_dependency_is_installed_by_a_saved_sign_in(
    home: Home,
) -> None:
    home.asks_no_index()
    home.keeps_a_sign_in()
    committed(_package(home.other.root / "dep"))
    depends = "dep @ git+https://elsewhere.example/dep"
    toy = _driver(home.at / "toy", "env-driver", depends)

    home.does("envdrivers.install", source=str(toy))

    assert (data() / "envdrivers" / "toy" / "hmz.toml").is_file()
    assert home.signs()


@pytest.mark.parametrize(
    ("urls", "github"),
    [
        (("git+https://github.com/a",), True),
        (("git+https://github.com/a", "git+https://acme.ghe.com/a"), True),
        (("git+https://github.com/a", "git+https://elsewhere.example/a"), False),
        (("git+https://github.com.example/a",), False),
        (("https://github.com/a.zip",), False),
        # `uv` starts git for these as well, and sends a sign-in in the clear.
        (("git+https://github.com/a", "https://elsewhere.example/a.git"), False),
        (("git+https://github.com/a", "https://elsewhere.example/a.GIT/#x=y"), False),
        (("git+http://github.com/a",), False),
        (("git+https://github.com/a", "https://elsewhere.example/a.zip"), True),
    ],
)
def test_req_daemon_070_what_installs_dependencies_is_told_by_their_hosts(
    home: Home, urls: tuple[str, ...], *, github: bool
) -> None:
    listens = Listens(home)
    _program(home.at / "programs" / "uv", f"env > '{home.at}/uv'", "exit 1")
    depends = [f"dep{n} @ {one}" for n, one in enumerate(urls)]
    toy = _driver(home.at / "toy", "env-driver", "plain>=1", *depends)

    home.refuses("envdrivers.install", source=str(toy))

    told = _env(home.at / "uv")
    every = {*EVERY, "GIT_SSH_COMMAND", "GIT_CONFIG_COUNT"}
    assert listens.is_told(told) == (every | set(GITHUB) if github else every)
    said = {name: one for name, one in told.items() if name.startswith("GIT_CONFIG_")}
    assert said.pop("GIT_CONFIG_GLOBAL")
    assert said.pop("GIT_CONFIG_SYSTEM")
    assert said == {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.askPass",
        "GIT_CONFIG_VALUE_0": "",
    }
    # Which a git that takes no setting by a variable knows as well.
    assert told["GIT_ASKPASS"] == ""


def test_req_daemon_070_what_installs_from_an_index_alone_is_told_everything(
    home: Home,
) -> None:
    listens = Listens(home)
    _program(home.at / "programs" / "uv", f"env > '{home.at}/uv'", "exit 1")
    toy = _driver(home.at / "toy", "env-driver", "plain>=1", "other")

    why = home.refuses("envdrivers.install", source=str(toy))

    assert listens.is_told(_env(home.at / "uv")) == set(listens.given)
    assert "git was not given" not in why


@pytest.mark.parametrize("family", ["envdrivers", "harnessdrivers"])
def test_req_daemon_071_a_driver_whose_dependency_names_a_variable_is_refused(
    home: Home, proof: tuple[Path, Path], family: str
) -> None:
    home.asks_no_index()
    home.keeps_a_sign_in()
    home.given(SSL_CERT_FILE=str(proof[0]), TOLD_TO_NOBODY="secret")
    kind = {"envdrivers": "env-driver", "harnessdrivers": "harness-driver"}[family]
    committed(_package(home.other.root / "other"))
    host = f"127.0.0.1:{home.other.server_port}"
    names = f"{host}/${{TOLD_TO_NOBODY}}/dep-1-py3-none-any.whl"
    depends = (
        "other @ git+https://elsewhere.example/other",
        f"dep @ https://me:hunter2@{names}",
    )
    toy = _driver(home.at / "toy", kind, *depends)

    why = home.refuses(f"{family}.install", source=str(toy))

    assert home.other.heard() == ([], [])
    assert f"dep @ https://***@{names}" in why
    assert "hunter2" not in why
    assert "may name no variable of the environment" in why
    assert not (data() / family / "toy").exists()


@pytest.mark.parametrize(
    ("depends", "shown"),
    [
        (
            "https://me:hun@ter2@host.example/d.whl y",
            "https://***@host.example/d.whl y",
        ),
        ("file://me:hunter2@host.example/d.whl", "file://***@host.example/d.whl"),
    ],
)
@pytest.mark.parametrize("family", ["envdrivers", "harnessdrivers"])
def test_what_signs_a_dependency_that_is_refused_is_not_shown(
    home: Home, family: str, depends: str, shown: str
) -> None:
    kind = {"envdrivers": "env-driver", "harnessdrivers": "harness-driver"}[family]
    toy = _driver(home.at / "toy", kind, f"dep @ {depends}")

    why = home.refuses(f"{family}.install", source=str(toy))

    assert f"'dep @ {shown}'" in why
    assert "hun" not in why
    assert "ter2" not in why


@pytest.mark.parametrize("at", ["", "@main"])
def test_req_daemon_070_a_flowverse_at_a_url_a_project_names_gets_no_token(
    home: Home, at: str
) -> None:
    verse = _verse(home.other.root / "flows")
    committed(verse)
    url = f"git+https://elsewhere.example/flows{at}"
    _ref(home.project / ".hmz" / "flows" / "theirs", "flowverse", url)
    home.answers_all()

    home.refuses("flowverses.fetch", name="theirs")
    assert home.signs() == []

    # Nor once it is there, by a sign-in that is saved for it no more.
    home.keeps_a_sign_in()
    home.does("flowverses.fetch", name="theirs")
    assert home.signs()
    home.configures("")
    home.refuses("flowverses.fetch", name="theirs")
    assert home.signs() == []


def test_req_daemon_070_a_flowverse_that_a_project_and_the_user_name_is_the_users(
    home: Home,
) -> None:
    home.answers_all()
    committed(_verse(home.other.root / "flows"))
    url = "git+https://elsewhere.example/flows"
    home.does("flowverses.add", url=url, name="theirs")
    _ref(home.project / ".hmz" / "flows" / "theirs", "flowverse", url)
    home.signs()

    home.does("flowverses.fetch", name="theirs")

    assert home.signs()


# ------------------------------------------------------------------ what git is told

#: Where a repository of this machine is said to be, and whether GitHub has it over https,
#: which is where a token of GitHub's goes.
HOSTS = {
    "elsewhere": ("https://host.example", False),
    "github": ("https://github.com", True),
    "port": ("https://github.com:443", True),
    "upper": ("https://GitHub.COM", True),
    "company": ("https://acme.ghe.com:443", True),
    "me": ("https://me@github.com", True),
    "ghe": ("https://notghe.com", False),
    "bare": ("https://ghe.com", False),
    "like": ("https://github.com.example", False),
    "login": ("https://github.com@host.example", False),
    "twice": ("https://x@github.com:y@host.example", False),
    "file": ("file://", False),
    "ssh": ("ssh://git@host.example", False),
    "gitssh": ("ssh://git@github.com:22", False),
    "short": ("git@github.com:", False),
    "bylogin": ("github.com@host.example:", False),
}


def _here() -> str:
    """The configuration that has git find on this machine what each host is to have."""
    hosts = [one for one, _ in HOSTS.values() if one.startswith("https://")]
    return "".join(f'[url "file://"]\n\tinsteadOf = {one}\n' for one in hosts)


def _told_as(asked: str, at: str, *, github: bool) -> None:
    """Holds a git to what it is to be told before its command."""
    assert asked.startswith("-c core.askPass= "), asked
    if "--get-url" in asked:
        return  # It asks no host, and says where the others are to.
    # Where git is led by the user's settings, for a repository that is not asked over https.
    of_lfs = f" -c lfs.url=file://{at} "
    assert (of_lfs in asked) if github else ("lfs.url" not in asked), asked


class Listens:
    """Has each git leave what it was asked and told in a file of its own."""

    def __init__(self, home: Home) -> None:
        self.at = home.at / "told"
        self.at.mkdir()
        programs = home.at / "programs"
        programs.mkdir()
        _program(
            programs / "git",
            f'(echo "$*"; env) > "{self.at}/.$$"',
            f'mv "{self.at}/.$$" "{self.at}/$$-$(date +%s%N)"',
            f"PATH='{OWN['PATH']}'",
            'exec git "$@"',
        )
        self.given = {name: f"/of/{name}" for name in (*ANSWERS, *GITHUB, *EVERY)}
        ssh = _program(home.at / "ssh", "for asked; do :; done", 'exec sh -c "$asked"')
        self.given |= {"GIT_SSH_COMMAND": ssh, **SETTINGS, **HANDED_ON}
        home.given(**self.given, PATH=f"{programs}{os.pathsep}{os.environ['PATH']}")

    def heard(self, *of: str) -> list[tuple[str, dict[str, str]]]:
        """Each git asked about one of these since this was last asked: its words, and its env."""
        found: list[tuple[str, dict[str, str]]] = []
        for one in sorted(self.at.glob("[0-9]*")):
            asked, _, told = one.read_text().partition("\n")
            one.unlink()
            if any(said in asked for said in of):
                lines = (line.partition("=") for line in told.splitlines())
                found.append((asked, {name: value for name, _, value in lines}))
        return found

    def is_told(self, told: dict[str, str]) -> set[str]:
        """The variables given that a git was told as they are."""
        return {name for name, value in self.given.items() if told.get(name) == value}


def test_req_daemon_053_a_git_for_a_skill_is_told_by_its_host(home: Home) -> None:
    listens = Listens(home)
    every = {*EVERY, "GIT_SSH_COMMAND"}
    home.configures(_here())
    mine = _verse(home.at / "mine")
    for name, (host, _) in HOSTS.items():
        at = committed(_skills(home.at / "srv" / f"skills-{name}"))
        _flow(mine / name, skill=f"{host}{at}#one")
    home.does("flowverses.add", url=str(mine), name="mine")

    # Of a repository that is not here yet, and of one that is.
    for asks in (("clone",), ("fetch", "reset")):
        for name, (_, github) in HOSTS.items():
            listens.heard("")
            home.does("flowverses.install", flow=f"@mine/{name}", version="")
            heard = listens.heard(f"skills-{name}")
            for ask in asks:
                assert any(f" {ask} " in asked for asked, _ in heard), (name, heard)
            for asked, told in heard:
                if "rev-parse" in asked:
                    continue
                _told_as(asked, f"{home.at}/srv/skills-{name}", github=github)
                may = every | set(GITHUB) if github else every
                assert listens.is_told(told) == may, asked


def test_req_daemon_053_a_git_for_what_a_ref_names_is_told_by_its_host(
    home: Home,
) -> None:
    listens = Listens(home)
    every = {*EVERY, "GIT_SSH_COMMAND"}
    home.configures(_here())
    # Those a flow's `git+` URL may be written as.
    hosts = {name: said for name, said in HOSTS.items() if "//" in said[0]}
    verse = _verse(home.at / "srv" / "verse")
    for name, (host, _) in hosts.items():
        at = committed(_flow(home.at / "srv" / f"x_{name}"), "v1.0.0")
        _ref(verse / name, "flow", f"git+{host}{at}")
    committed(verse)
    url = f"git+ssh://git@host.example{verse}"

    # What the user names is told all of it, from the first and once it is there.
    home.does("flowverses.add", url=url, name="team")
    home.does("flowverses.fetch", name="team")
    heard = [(asked, told) for asked, told in listens.heard("clone ", "fetch ")]
    heard = [(asked, told) for asked, told in heard if "humanfia/" not in asked]
    assert {asked.split()[0] for asked, _ in heard} == {"clone", "-C"}
    for asked, told in heard:
        assert listens.is_told(told) == set(listens.given), asked

    home.does("flowverses.get", name="team")
    for name in hosts:
        home.does("flowverses.install", flow=f"@team/x_{name}")
    heard = listens.heard("/srv/x_", "/pinned/")
    for name, (_, github) in hosts.items():
        of_it = [one for one in heard if f"/srv/x_{name} " in f"{one[0]} "]
        for ask in ("ls-remote --tags", "clone"):
            assert any(ask in asked for asked, _ in of_it), (name, ask)
        for asked, told in of_it:
            _told_as(asked, f"{home.at}/srv/x_{name}", github=github)
            may = every | set(GITHUB) if github else every
            assert listens.is_told(told) == may, asked
    for asked, told in heard:
        assert asked.startswith("-c core.askPass= "), asked
        assert not listens.is_told(told) & {*ANSWERS, *SETTINGS}, asked
