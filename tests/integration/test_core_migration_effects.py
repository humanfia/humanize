"""What `hmz migrate` does to the file system, against `protocol/cli/effects.yaml`, both ways."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml

from tests.support.core.touching import TELLS, named, undeclared
from tests.support.manifests import manifest

if TYPE_CHECKING:
    from collections.abc import Mapping

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "protocol/cli/effects.yaml"
UNIT = "hmz-daemon.service"

#: Asks for the status, copies, and cleans up, each as a command of its own does.
PROGRAM = (
    TELLS
    + """
import io, json, types

class Terminal(io.StringIO):
    def isatty(self):
        return True

from hmz.cli import main
from hmz.cli._internal import migration

if sys.argv[1] == "darwin":
    migration.sys = types.SimpleNamespace(platform="darwin")
given = sys.stdin
for answers in (None, "yes\\nno\\n", "yes\\n"):
    said = io.StringIO() if answers is None else Terminal()
    sys.stdin = io.StringIO() if answers is None else Terminal(answers)
    sys.stderr, kept = said, sys.stderr
    try:
        done = main(["migrate"])
    finally:
        sys.stderr = kept
    print(said.getvalue(), file=sys.stderr)
    assert done == 0
print(json.dumps(told))
"""
)


def _put(at: Path, text: str = "it\n") -> Path:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text, encoding="utf-8")
    return at


def _record(at: Path, kind: str, workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    began = {"event": "began", "kind": kind, "workspace": str(workspace)}
    _put(at, json.dumps(began | {"workdir": str(workspace)}) + "\n")


def _env(at: Path) -> dict[str, str]:
    """A machine whose systemd looks for its units elsewhere than an earlier release did."""
    asked = _put(at / "bin/systemctl", f"#!/bin/sh\necho XDG_CONFIG_HOME={at}/units\n")
    asked.chmod(0o755)
    env = {f"XDG_{one}_HOME": f"{at}/{one}" for one in ("CONFIG", "STATE", "CACHE")}
    for name in ("run", "tmp", "home"):
        (at / name).mkdir(mode=0o700)
    return {
        **env,
        "XDG_DATA_HOME": f"{at}/DATA",
        "HOME": f"{at}/home",
        "HUMANIZE_HOME": f"{at}/named",
        "PATH": f"{asked.parent}:/usr/bin:/bin",
        "TMPDIR": f"{at}/tmp",
        "XDG_RUNTIME_DIR": f"{at}/run",
    }


def _earlier(env: Mapping[str, str], settings: Path) -> None:
    """One of everything that an earlier release left: some to copy, and some that stays."""
    home, temporary = Path(env["HOME"]), Path(env["TMPDIR"])
    _put(settings / "settings.yaml", "a: 1\n")
    for one in ("ai", "flows", "flowverses", "identity"):
        _put(home / f".hmz/{one}/held/one")
    # What stays is not read.
    _put(home / ".hmz/envs/tree/one")
    _put(home / ".hmz/server.json")
    ended = _put(home / ".hmz/epics/place/one/epic.jsonl").parent.parent
    folderless = temporary / f"humanize-{os.getuid()}/nofolder/one"
    _record(ended / "one/epic.jsonl", "flow", folderless)
    _record(ended / "two/epic.jsonl", "flow", temporary / "hmz-abcdefgh")
    _record(ended / "old/epic.jsonl", "chat", home / "project")
    _record(home / ".hmz/chats/place/one/chat.jsonl", "chat", folderless)
    named = Path(env["HUMANIZE_HOME"])
    for one in (
        "providers/one/key",
        "history.jsonl",
        "web-port",
        ".moved",
        ".settings.yaml.lock",
    ):
        _put(named / one)
    _put(home / ".cache/humanize/litellm/sessions/one.jsonl")
    _put(home / ".cache/humanize/shadows/index")
    unit = _put(home / ".config/systemd/user" / UNIT)
    wants = unit.parent / "default.target.wants" / UNIT
    wants.parent.mkdir()
    wants.symlink_to(unit)
    for one in ("Application Support", "Logs", "WebKit", "Caches"):
        _put(home / "Library" / one / "ai.humanfia.humanize/held/one")


def _migrates(at: Path, platform: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
    at.mkdir()
    env = _env(at)
    current = Path(env["XDG_CONFIG_HOME"], "hmz")
    if platform == "linux":
        _earlier(env, current)
        kept = Path(env["XDG_DATA_HOME"], "hmz/epics/place/kept/epic.jsonl")
        _record(kept, "chat", at / "home/project")
    else:
        _earlier(env, Path(env["HUMANIZE_HOME"]))
    ran = subprocess.run(
        [sys.executable, "-B", "-P", "-c", PROGRAM, platform],
        env=env,
        cwd=at,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    assert "Cleanup finished" in ran.stderr
    python = (sys.prefix, sys.base_prefix, str(ROOT / "packages"))
    told = [
        (str(kind), str(what))
        for kind, what in json.loads(ran.stdout.splitlines()[-1])
        if not (kind in ("read", "look") and what.startswith(python))
    ]
    return env, told


def _files(
    entries: Mapping[str, list[Any]], env: Mapping[str, str]
) -> dict[str, dict[str, re.Pattern[str]]]:
    values = {
        "uid": [str(os.getuid())],
        "home:earlier": [f"{env['HOME']}/.hmz", env["HUMANIZE_HOME"]],
    }
    return {kind: named(of, env, values) for kind, of in entries.items()}


def _of_migrate() -> dict[str, list[Any]]:
    """The entries whose remark says that they are of `hmz migrate`."""
    found: dict[str, list[Any]] = {}
    kind = ""
    text = MANIFEST.read_text().partition("\nfilesystem:\n")[2].partition("\nnetwork:")
    for line in text[0].splitlines():
        if one := re.fullmatch(r"  (\w+):.*", line):
            kind = one[1]
        elif "`hmz migrate`" in line:
            found.setdefault(kind, []).extend(yaml.safe_load(line.strip()))
    return found


@pytest.mark.skipif(sys.platform != "linux", reason="its systemd is Linux's")
def test_a_migration_touches_what_the_manifest_declares_for_it_and_all_of_that(
    tmp_path: Path,
) -> None:
    allowed = manifest("cli")
    declared = {
        kind: of for kind, of in allowed["filesystem"].items() if kind != "tmpdir"
    }
    entries = _of_migrate()
    assert {*entries} == {"read", "write", "create", "delete"}
    left = {(kind, str(one)) for kind, of in entries.items() for one in of}
    does = {
        "read": ("read", "look"),
        "write": ("write", "create"),
        "create": ("write", "create"),
        "delete": ("delete", "move"),
    }
    for platform in ("linux", "darwin"):
        env, told = _migrates(tmp_path / platform, platform)

        beside = undeclared(told, _files(declared, env))
        if allowed["filesystem"]["tmpdir"]:
            # By `tempfile`, which looks whether the temporary directory can be used.
            probe = re.compile(re.escape(env["TMPDIR"]) + "/[a-z0-9_]{8}")
            beside = {one for one in beside if not probe.fullmatch(one[1])}
        assert beside == set()
        started = {what for kind, what in told if kind == "exec"}
        assert started <= {str(one) for one in allowed["subprocess"]["exec"]}
        for kind, patterns in _files(entries, env).items():
            left -= {
                (kind, entry)
                for entry, pattern in patterns.items()
                if any(
                    did in does[kind] and pattern.fullmatch(what) for did, what in told
                )
            }
    assert left == set()
