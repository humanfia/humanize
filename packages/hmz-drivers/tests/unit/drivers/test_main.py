"""The process a driver runs in, up to the driver: its hello, its pipes and its end.

REQ-HRNDRV-008, REQ-HRNDRV-009, REQ-HRNDRV-022, REQ-ENVDRV-007 and REQ-ENVDRV-008.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import tomllib
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from hmz.drivers.harnessdriving import params

from ...support.harness_owner import SCRIPTED
from ...support.harness_talk import agent, allowed

KINDS = ("harness-driver", "env-driver")

#: Every harness driver Humanize ships with.
BUILTIN = sorted(
    Path(str(one))
    for one in files("hmz.harnessdrivers").joinpath("builtin").iterdir()
    if one.joinpath("hmz.toml").is_file()
)


def hello(root: Path, **changed: Any) -> dict[str, Any]:
    plugin = {"id": "one", "root": str(root), "format": "0", "object": "one:One"}
    owner = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"}
    return {"protocol": "1", "owner": owner, "plugin": plugin, **changed}


def package(root: Path, kind: str) -> Path:
    (root / "hmz.toml").write_text(f'format = "0"\ntype = "{kind}"\nid = "one"\n')
    return root


def told(*calls: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """What a process answers to calls sent at once, whose input ends after them."""
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        for n, (method, params) in enumerate(calls)
    ]
    ran = subprocess.run(
        [sys.executable, "-Pm", "hmz.drivers"],
        input="".join(f"{line}\n" for line in lines),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return sorted(map(json.loads, ran.stdout.splitlines()), key=lambda one: one["id"])


def held(root: Path, *calls: tuple[str, dict[str, Any]]) -> tuple[Any, list[str]]:
    """What the driver at `root` answers the last of some calls, and all its process imported.

    Read off the process itself: a log of its imports leaves out what `import_module` brings in.
    """
    manifest = tomllib.loads((root / "hmz.toml").read_text())
    plugin = {
        "id": manifest["id"],
        "root": str(root),
        "format": manifest["format"],
        "object": manifest["driver"]["object"],
    }
    serves = (
        "import sys; from hmz.drivers.__main__ import main; main(); "
        "print(*sys.modules, sep='\\n', file=sys.stderr, flush=True)"
    )
    said: dict[str, Any] = {}
    with subprocess.Popen(
        [sys.executable, "-Pc", serves],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as host:
        assert host.stdin is not None
        assert host.stdout is not None
        # Read while it runs: it may be more than a pipe holds.
        assert host.stderr is not None
        log = host.stderr
        heard: list[str] = []
        reading = threading.Thread(target=lambda: heard.extend(log))
        reading.start()
        for method, asked in (("driver.hello", hello(root, plugin=plugin)), *calls):
            line = {"jsonrpc": "2.0", "id": 1, "method": method, "params": asked}
            host.stdin.write(f"{json.dumps(line)}\n")
            host.stdin.flush()
            said = json.loads(host.stdout.readline())
        host.stdin.close()
        reading.join()
    return said["result"], "".join(heard).split()


def kind(answer: dict[str, Any]) -> str:
    return answer["error"]["data"]["kind"]


@pytest.mark.parametrize("of", KINDS)
def test_nothing_is_served_before_the_hello(tmp_path: Path, of: str) -> None:
    said = hello(package(tmp_path, of))

    first, opened, second, unknown = told(
        ("driver.info", {}),
        ("driver.hello", said),
        ("driver.hello", said),
        ("no.such", {}),
    )

    assert kind(first) == "InvalidRequest"
    assert opened["result"] == {"protocol": "1"}
    assert kind(second) == "InvalidRequest"
    assert unknown["error"]["code"] == -32601
    assert kind(unknown) == "MethodNotFound"


def test_a_hello_that_is_refused_may_be_said_again(tmp_path: Path) -> None:
    root = package(tmp_path, "env-driver")
    plugin = hello(root)["plugin"]

    *refused, opened = told(
        ("driver.hello", hello(root, protocol="2")),
        ("driver.hello", hello(root, more=1)),
        (
            "driver.hello",
            hello(root, owner={"pid": 0, "started": "2026-01-01T00:00:00Z"}),
        ),
        ("driver.hello", hello(root, plugin={**plugin, "format": "2"})),
        ("driver.hello", hello(root, plugin={**plugin, "root": "there"})),
        ("driver.hello", hello(root, plugin={**plugin, "root": str(root / "none")})),
        ("driver.hello", hello(root)),
    )

    assert refused[0]["error"]["code"] == 426
    assert [kind(one) for one in refused] == [
        "ProtocolMismatch",
        *["InvalidParams"] * 5,
    ]
    assert opened["result"] == {"protocol": "1"}


@pytest.mark.parametrize(
    "changed",
    [
        {"owner": None},
        {"owner": {"pid": 1}},
        {"owner": {"pid": True, "started": "2026-01-01T00:00:00Z"}},
        {"owner": {"pid": "1", "started": "2026-01-01T00:00:00Z"}},
        {"owner": {"pid": 1, "started": "2026-01-01T00:00:00"}},
        {"owner": {"pid": 1, "started": "2026-13-01T00:00:00Z"}},
        {"owner": {"pid": 1, "started": "2026-01-01T00:00:00Z", "run": 1}},
        {"owner": {"pid": 1, "started": "2026-01-01T00:00:00Z", "more": 1}},
        {"plugin": {"id": "one", "root": "/", "format": "0"}},
        {"plugin": {"id": "One", "root": "/", "format": "0", "object": "one:One"}},
        {"plugin": {"id": "one\n", "root": "/", "format": "0", "object": "one:One"}},
        {"plugin": {"id": "one", "root": 1, "format": "0", "object": "one:One"}},
        {"plugin": {"id": "one", "root": "/", "format": "0", "object": 1}},
        {"plugin": {"id": "one", "root": "/", "format": 0, "object": "one:One"}},
    ],
    ids=lambda changed: json.dumps(next(iter(changed.values()))),
)
def test_a_hello_the_document_does_not_allow_is_refused(
    tmp_path: Path, changed: dict[str, Any]
) -> None:
    """REQ-HRNDRV-008. A plugin is served where only what is changed of it is wrong."""
    root = package(tmp_path, "harness-driver")
    if (plugin := changed.get("plugin")) is not None and plugin["root"] == "/":
        changed = {"plugin": {**plugin, "root": str(root)}}

    refused, opened = told(
        ("driver.hello", hello(root, **changed)), ("driver.hello", hello(root))
    )

    assert refused["error"]["code"] == -32602
    assert kind(refused) == "InvalidParams"
    assert opened["result"] == {"protocol": "1"}


def test_a_call_of_no_parameters_that_has_some_is_refused(tmp_path: Path) -> None:
    """REQ-HRNDRV-008."""
    _, refused = told(
        ("driver.hello", hello(package(tmp_path, "harness-driver"))),
        ("driver.info", {"more": 1}),
    )

    assert kind(refused) == "InvalidParams"
    assert refused["error"]["message"] == "more: Extra inputs are not permitted"


def test_an_end_with_nothing_said_is_no_failure() -> None:
    assert told() == []


@pytest.mark.parametrize("root", BUILTIN, ids=lambda root: root.name)
def test_a_driver_only_asked_what_it_is_imports_nothing_it_drives_with(
    root: Path,
) -> None:
    """A daemon starts every driver to list what it has: each costs what it imports."""
    info, imported = held(root, ("driver.info", {}))

    assert info["profile"]["name"]
    assert "hmz.drivers.harnessdriving.serving" in imported
    heavy = re.compile(
        r"pydantic|asyncio|ssl|psutil|http\.client|urllib\.request|tomlkit|multiprocessing"
        r"|hmz\.coganchor\.(anchor|fence|homes|launch|machines|models|prices)"
        r"|hmz\.coganchor\.providers\.store"
        r"|hmz\.coganchor\.agents\.(?!event$)"
        r"|hmz\.drivers\.harnessdriving\.(opening|session|turn|accounts|adopting)"
        r"|hmz\.harnessdrivers\.builtin\.\w+\.(\w+_)?agent$"
        # What only another call reads, and what only an install runs.
        r"|hmz\.drivers\.harnessdriving\.params$|ctypes"
        r"|importlib\.resources\.readers$"
    )
    assert [one for one in imported if heavy.match(one)] == []


def test_a_manifest_is_read_without_what_checks_the_parameters_of_calls() -> None:
    """Whoever asks a driver what it is, or lists the drivers there are, reads one."""
    says = (
        "import sys; from pathlib import Path; from hmz.drivers import manifest; "
        "print(manifest.read(Path(sys.argv[1])).id); "
        "print(*(one for one in sys.modules if one.startswith('pydantic')))"
    )

    said = subprocess.run(
        [sys.executable, "-Pc", says, str(BUILTIN[0])],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    assert said == [BUILTIN[0].name, ""]


@pytest.mark.parametrize(
    ("changed", "refused"),
    [
        ({}, None),
        ({"more": 1}, "InvalidParams"),
        ({"protocol": "2"}, "ProtocolMismatch"),
        ({"plugin": {"id": "one", "root": "/none", "format": "1"}}, "InvalidParams"),
    ],
    ids=["served", "misread", "of-another-protocol", "of-no-driver"],
)
def test_what_is_let_go_of_is_collected_again_once_a_hello_is_answered(
    tmp_path: Path, changed: dict[str, Any], refused: str | None
) -> None:
    """Loading makes much and lets go of none, and is the one time nothing is looked for."""
    said = hello(package(tmp_path, "harness-driver"), **changed)
    says = (
        "import gc, sys; from hmz.drivers import __main__ as host; answers = host.Peer.reading; "
        "host.Peer.reading = lambda peer: "
        "(print(gc.isenabled(), file=sys.stderr), answers(peer)); "
        "host.main(); print(gc.isenabled(), file=sys.stderr)"
    )
    line = {"jsonrpc": "2.0", "id": 1, "method": "driver.hello", "params": said}

    ran = subprocess.run(
        [sys.executable, "-Pc", says],
        input=f"{json.dumps(line)}\n",
        capture_output=True,
        text=True,
        check=True,
    )

    answer = json.loads(ran.stdout)
    assert (kind(answer) if refused else answer["result"]) == (
        refused or {"protocol": "1"}
    )
    assert ran.stderr.split() == ["False", "True"]


def test_a_driver_asked_of_an_agent_holds_what_it_drives_it_with() -> None:
    """An update may put another release in this one's place before a session is opened."""
    no: dict[str, Any] = {"elsewhere": False, "fenceless": False, "probe": False}
    asked: dict[str, Any] = {
        "agent": agent(),
        "permission": allowed(),
        "dirs": [],
        **no,
    }
    said, imported = held(SCRIPTED, ("agent.check", asked))

    assert said["counting"] == "exact"
    drives = {"asking", "configuring", "opening", "placing", "session", "turn"}
    assert {f"hmz.drivers.harnessdriving.{one}" for one in drives} <= set(imported)


def test_parameters_are_read_by_many_threads_at_once() -> None:
    """The first calls of a process come together, each on a thread of its own."""
    failed: list[BaseException] = []
    was = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for _ in range(40):

            class Inner(params.Said):
                one: params.Word
                more: dict[str, list[params.Word]] = {}  # noqa: RUF012 -- pydantic copies it

            class Outer(params.Said):
                inner: Inner

            starts = threading.Barrier(8)

            def reads(
                shape: type[params.Said],
                said: dict[str, Any],
                starts: threading.Barrier = starts,
            ) -> None:
                starts.wait()
                try:
                    params.read(shape, said)
                except Exception as why:  # noqa: BLE001 -- raised by the test itself
                    failed.append(why)

            threads = [
                threading.Thread(target=reads, args=one)
                for one in [
                    (Outer, {"inner": {"one": "x"}}),
                    (Inner, {"one": "x"}),
                ]
                * 4
            ]
            for one in threads:
                one.start()
            for one in threads:
                one.join()
    finally:
        sys.setswitchinterval(was)
    assert failed == []


def test_the_conversation_is_kept_from_what_runs_in_it() -> None:
    script = """
import os, subprocess, sys
from hmz.drivers.__main__ import _pipes
reads, writes = _pipes()
print("printed", flush=True)
said = subprocess.run(["cat"], stdout=subprocess.PIPE, check=True).stdout
subprocess.run(["echo", "echoed"], check=True)
writes.write(reads.readline() + b"cat read %d" % len(said))
writes.flush()
"""
    ran = subprocess.run(
        [sys.executable, "-Pc", script],
        input="one\ntwo\n",
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    assert ran.stdout == "one\ncat read 0"
    assert ran.stderr == "printed\nechoed\n"
