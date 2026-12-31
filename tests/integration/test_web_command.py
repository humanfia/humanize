"""`hmz-web` as its man page has it: the options it takes, how it ends, and what it stands on.

Each line is given to the program itself, a process of its own, and `protocol/web/hmz-web.1.scd`
says what is to come of it.
"""

from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import sysconfig
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

import pytest

import hmz.sdk
import hmz.sdk.frontend
from hmz.sdk import Client
from tests.support.core.machine import answering
from tests.support.doubles_web import PATIENCE, Browser

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from hmz.web.site import Site

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "protocol" / "web" / "hmz-web.1.scd").read_text("utf-8")
SOURCES = ROOT / "packages" / "hmz-web" / "src" / "hmz" / "web"

#: The program, as `python -m` runs it.
WEB = [sys.executable, "-m", "hmz.web"]

#: An option that nothing takes.
NOTHING = "--taken-by-nothing"

#: What is typed for each value the synopsis names.
GIVEN = {
    "ADDR": "127.0.0.1",
    "PORT": "0",
    "ORIGIN": "https://hmz.example.com",
    "HOST": "hmz.example.com",
    "DIR": ".",
}

#: An installation of `hmz-web` and `hmz-sdk` with no other package of Humanize, by module or by
#: distribution, whose program is then run on `argv[2:]`; it says last what it asked of others.
ALONE = """
import importlib.abc
import importlib.metadata
import json
import sys

absent = tuple(json.loads(sys.argv[1]))
asked = []


class Absent(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if any(name == one or name.startswith(one + ".") for one in absent):
            asked.append(name)
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


sys.meta_path.insert(0, Absent())
found = importlib.metadata.Distribution.from_name.__func__


def alone(cls, name):
    if name.startswith("hmz") and name not in ("hmz-sdk", "hmz-web"):
        asked.append(name)
        raise importlib.metadata.PackageNotFoundError(name)
    return found(cls, name)


importlib.metadata.Distribution.from_name = classmethod(alone)

from hmz.web.__main__ import main

sys.argv = ["hmz-web", *sys.argv[2:]]
status = main()
print(json.dumps(asked), flush=True)
sys.exit(status)
"""

#: Each of the lines `argv[1]` holds, read where there is no daemon and none to start: what each
#: ended with.
DRAWN = """
import contextlib
import importlib
import io
import json
import sys

importlib.import_module("hmz.sdk._internal.reach.daemon").found = lambda: None
from hmz.web.__main__ import main

ended = []
for line in json.loads(sys.argv[1]):
    sys.argv = ["hmz-web", *line]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            ended.append(main())
        except SystemExit as said:
            ended.append(said.code)
print(json.dumps(ended))
"""


def _section(title: str) -> str:
    """What stands under one title of the page."""
    found = re.search(rf"^# {title}\n(.*?)(?=^# )", PAGE, re.MULTILINE | re.DOTALL)
    assert found is not None, title
    return found[1]


def _synopsis() -> dict[str, str]:
    """Each option of the synopsis, with what is typed after it: "" where it takes nothing."""
    said = " ".join(_section("SYNOPSIS").replace("\\[", "[").split())
    assert said.startswith("*hmz-web* "), said
    found: dict[str, str] = {}
    for option, name, word in re.findall(
        r"\*(-[^*]+)\*(?: _([A-Z]+)_| \*(\w+)\*)?", said
    ):
        found[option] = GIVEN[name] if name else word
    return found


def _named() -> set[str]:
    """Every option that OPTIONS of the page names."""
    terms = re.findall(r"^\*-.*$", _section("OPTIONS"), re.MULTILINE)
    return {one for term in terms for one in re.findall(r"\*(-[\w-]+)\*", term)}


def _documented() -> set[int]:
    """The statuses the page says it ends with."""
    return {
        int(one)
        for one in re.findall(r"^\*(\d+)\*$", _section("EXIT STATUS"), re.MULTILINE)
    }


def _ran(*line: str) -> subprocess.CompletedProcess[str]:
    """The program run on a line it does not serve on."""
    return subprocess.run(
        [*WEB, *line],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=PATIENCE,
        check=False,
    )


@contextlib.contextmanager
def _serving(line: Sequence[str]) -> Generator[tuple[subprocess.Popen[str], Browser]]:
    """The program serving, and a browser let in by the address it wrote."""
    serving = subprocess.Popen(
        line, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    assert serving.stdout is not None
    assert serving.stderr is not None
    try:
        said = serving.stdout.readline()
        assert said, serving.communicate(timeout=PATIENCE)[1]
        found = re.fullmatch(r"hmz-web: (http://127\.0\.0\.1:\d+/\?key=\S+)\n", said)
        assert found is not None, said
        site = SimpleNamespace(address=found[1], port=urlsplit(found[1]).port)
        browser = Browser(cast("Site", site))
        browser.signs_in()
        yield serving, browser
    finally:
        if serving.poll() is None:
            serving.kill()
        serving.wait()
        serving.stdout.close()
        serving.stderr.close()


@pytest.mark.parametrize(("option", "value"), _synopsis().items())
def test_an_option_of_the_synopsis_is_taken(option: str, value: str) -> None:
    """REQ-WEB-009."""
    said = _ran(option, *([value] if value else []), NOTHING)
    assert (said.returncode, said.stdout) == (2, ""), said
    assert said.stderr.endswith(f"unrecognized arguments: {NOTHING}\n"), said


def test_no_option_is_taken_that_the_page_does_not_name() -> None:
    """REQ-WEB-009."""
    said = _ran("--help")
    assert (said.returncode, said.stderr) == (0, ""), said
    assert said.stdout.startswith("usage: hmz-web "), said
    terms = re.findall(r"^ {2}(-.*?)(?: {2,}.*)?$", said.stdout, re.MULTILINE)
    taken = {
        one for term in terms for one in re.findall(r"(?<!\S)(-{1,2}[a-z][\w-]*)", term)
    }
    assert taken == _named()
    assert _named() >= {*_synopsis(), "-h", "--help"}
    assert _ran("-h").stdout == said.stdout

    said = _ran("--unknown-flag")
    assert (said.returncode, said.stdout) == (2, ""), said
    assert "--unknown-flag" in said.stderr


@pytest.mark.parametrize(
    "line",
    [
        ["--port", "65536"],
        ["--host", "nowhere"],
        ["--origin", "hmz.example.com"],
        ["--allow-host", "https://hmz.example.com"],
        ["--no-ope"],
        ["--port"],
    ],
    ids=" ".join,
)
def test_a_line_that_cannot_be_read_ends_with_2(line: list[str]) -> None:
    """hmz-web(1), EXIT STATUS."""
    said = _ran(*line)
    assert (said.returncode, said.stdout) == (2, ""), said
    assert "hmz-web: error: " in said.stderr


def test_another_controller_named_is_refused() -> None:
    """REQ-WEB-008."""
    said = _ran("--no-open", "-t", "nosuch")
    assert (said.returncode, said.stdout) == (1, ""), said
    assert said.stderr.startswith("hmz-web: "), said
    assert "nosuch" in said.stderr


def test_a_workspace_that_is_not_there_is_refused(tmp_path: Path) -> None:
    """hmz-web(1), `-w`."""
    said = _ran("--no-open", "-w", str(tmp_path / "nosuch"))
    assert (said.returncode, said.stdout) == (1, ""), said
    assert "nosuch" in said.stderr


def test_every_line_ends_with_a_status_its_page_documents() -> None:
    """INV-WEB-005: 120 lines, of its options and of values each may and may not take."""
    import random

    draw = random.Random(20261231)  # noqa: S311 -- the same lines each time
    values = ["", "0", "-1", "x", ".", "local", "nosuch", "::1", "https://a.b", "a.b:1"]
    options = [*sorted(_named()), NOTHING, "--", "word"]
    lines: list[list[str]] = [[], ["--no-open"], ["--help"], ["-t", "nosuch"]]
    while len(lines) < 120:
        line: list[str] = []
        for _ in range(draw.randint(1, 4)):
            line.append(draw.choice(options))
            if draw.random() < 0.6:
                line.append(draw.choice(values))
        lines.append(line)
    said = subprocess.run(
        [sys.executable, "-c", DRAWN, json.dumps(lines)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=PATIENCE * 2,
        check=False,
    )
    assert said.returncode == 0, said.stderr
    ended = json.loads(said.stdout)
    assert _documented() == {0, 1, 2, 3, 130}
    assert set(ended) <= _documented(), [
        (line, status)
        for line, status in zip(lines, ended, strict=True)
        if status not in _documented()
    ]
    # With no daemon to start, that is what it says of a line that could be read.
    assert ended[:4] == [3, 3, 0, 1]


def test_an_interrupt_before_it_serves_ends_it_with_130() -> None:
    """INV-WEB-005."""
    interrupted = """
import sys
import hmz.web
from hmz.web.__main__ import main

def interrupts(_):
    raise KeyboardInterrupt

hmz.web.is_host = interrupts
sys.argv = ["hmz-web", "--host", "127.0.0.1"]
sys.exit(main())
"""
    said = subprocess.run(
        [sys.executable, "-c", interrupted],
        capture_output=True,
        text=True,
        timeout=PATIENCE,
        check=False,
    )
    assert (said.returncode, said.stdout, said.stderr) == (130, "", "")


@pytest.mark.usefixtures("daemon")
def test_it_serves_with_the_sdk_and_no_other_package() -> None:
    """REQ-WEB-011."""
    Client.local().close()
    absent = [
        f"hmz.{one.name}"
        for within in ("packages/*/src", "packages/hmz-drivers/_kit")
        for one in sorted(ROOT.glob(f"{within}/hmz/*/"))
        if one.name not in ("sdk", "web")
    ]
    assert {"hmz.cli", "hmz.drivers"} <= {*absent}
    line = [sys.executable, "-c", ALONE, json.dumps(absent), "--no-open", "--port", "0"]
    with _serving(line) as (serving, browser):
        with browser.session("/rpc") as session:
            assert session.call("hosts.list") == {"held": []}
        serving.send_signal(signal.SIGTERM)
        out, err = serving.communicate(timeout=PATIENCE)
    assert (serving.returncode, err) == (0, "")
    assert json.loads(out) == []


def _imported(source: Path) -> dict[str, set[str]]:
    """The modules of the SDK that a source imports, each with the names taken out of it."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(source.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            for one in node.names:
                found.setdefault(one.name, set())
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.setdefault(node.module, set()).update(one.name for one in node.names)
    return {name: names for name, names in found.items() if name.startswith("hmz.sdk")}


def test_it_takes_of_the_sdk_what_is_public_and_has_none_of_its_own() -> None:
    """REQ-WEB-011."""
    public: dict[str, set[str]] = {
        "hmz.sdk": {*hmz.sdk.__all__},
        # `Pipe` is there for a type checker alone.
        "hmz.sdk.frontend": {*hmz.sdk.frontend.__all__, "Pipe"},
    }
    taken: dict[str, set[str]] = {}
    for source in SOURCES.rglob("*.py"):
        for module, names in _imported(source).items():
            taken.setdefault(module, set()).update(names)
    assert taken
    assert set(taken) <= set(public)
    for module, names in taken.items():
        assert names <= public[module]
    assert not (SOURCES / "_internal").exists()


@pytest.mark.usefixtures("daemon")
def test_it_is_a_command_that_leaves_no_core_file() -> None:
    """hmz-web(1): "Before anything else, it sets its core size limit as *hmz*(1) does"."""
    resource: Any = pytest.importorskip("resource")
    _, given = resource.getrlimit(resource.RLIMIT_CORE)
    byte = 0 if given == 0 else 1
    program = Path(sysconfig.get_path("scripts"), "hmz-web")
    with _serving([str(program), "--no-open", "--port", "0"]) as (serving, browser):
        assert browser.get("/").status == 200
        if sys.platform == "linux":
            assert resource.prlimit(serving.pid, resource.RLIMIT_CORE) == (byte, byte)
        serving.send_signal(signal.SIGTERM)
        assert serving.wait(PATIENCE) == 0


def test_a_controller_of_another_protocol_ends_it_with_1() -> None:
    """hmz-web(1), EXIT STATUS: 1 for an incompatible controller protocol version."""
    message = "This daemon speaks protocol 9.9.9."
    at = Path(os.environ["XDG_RUNTIME_DIR"], "hmz")
    at.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = at / "daemon.json"
    record.write_text(json.dumps({"pid": os.getpid()}))
    answers = {"error": {"code": 426, "message": message}}
    with answering(at / "daemon.sock", lambda _: answers):
        said = _ran("--no-open", "--port", "0")
    record.unlink()
    assert (said.returncode, said.stdout) == (1, ""), said
    assert said.stderr.startswith("hmz-web: "), said
    assert said.stderr.count("\n") == 1, said
