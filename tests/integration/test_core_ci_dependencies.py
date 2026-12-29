"""CI holds what the locks name to `deny.toml`, and to what is known of it.

`.github/scripts/dependencies.sh` is asked here with programs that stand in for the ones it runs, so
that no test needs the network: what each is told, and what the script makes of its answer.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github/scripts/dependencies.sh"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="CI runs it on Linux alone"
)

#: The events that run `static` and are no pull request, and all that do.
FATAL = ("schedule", "push", "workflow_dispatch")
EVENTS = (*FATAL, "pull_request")

#: A program that says what it was told, and fails where that holds one of `$FAILS`.
_TOLD = """
echo "$(basename "$0") $*" >>"$SAID/told"
case " $* " in *" ${FAILS:-nothing} "*) echo "found something"; exit 1 ;; esac
"""


def _programs(at: Path, **scripts: str) -> Path:
    """A directory for the front of `PATH`, of shell scripts by name."""
    at.mkdir(parents=True)
    for name, script in scripts.items():
        (at / name).write_text(f"#!/bin/sh\n{script}\n")
        (at / name).chmod(0o755)
    return at


def _version() -> str:
    """The cargo-deny that the script wants."""
    (version,) = re.findall(r"^version=([\d.]+)$", SCRIPT.read_text(), re.MULTILINE)
    return version


def _asked(
    tmp_path: Path, *, event: str = "", fails: str = "", **programs: str
) -> tuple[int, str, list[str]]:
    """How the script ended, what it printed, and what the programs were told."""
    beside = _programs(tmp_path / "bin", **{"uv": _TOLD, **programs})
    (tmp_path / "temp").mkdir()
    ran = subprocess.run(
        ["bash", str(SCRIPT)],
        env={
            **os.environ,
            "PATH": f"{beside}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path / "temp"),
            "GITHUB_EVENT_NAME": event,
            "SAID": str(tmp_path),
            "FAILS": fails,
        },
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    told = tmp_path / "told"
    # Whatever it fetched is gone with it.
    assert not list((tmp_path / "temp").iterdir())
    return (
        ran.returncode,
        ran.stdout + ran.stderr,
        told.read_text().splitlines() if told.exists() else [],
    )


def _deny(version: str) -> str:
    """A cargo-deny of `version` that is there already."""
    return (
        f'if [ "$1" = --version ]; then echo "cargo-deny {version}"; exit; fi\n{_TOLD}'
    )


def test_a_download_that_is_not_the_one_named_is_never_run(tmp_path: Path) -> None:
    """Nor is a cargo-deny of another version, which may read `deny.toml` otherwise."""
    made = _programs(tmp_path / "made", **{"cargo-deny": 'touch "$SAID/ran"'})
    with tarfile.open(tmp_path / "archive", "w:gz") as archive:
        within = f"cargo-deny-{_version()}-x86_64-unknown-linux-musl/cargo-deny"
        archive.add(made / "cargo-deny", within)
    curl = """
    while [ $# -gt 0 ]; do [ "$1" != --output ] || cp "$SAID/archive" "$2"; shift; done
    touch "$SAID/fetched"
    """

    status, said, told = _asked(
        tmp_path,
        curl=curl,
        uname="echo Linux x86_64",
        **{"cargo-deny": _deny("0.0.1")},
    )

    assert (tmp_path / "fetched").exists()
    assert status != 0
    assert "checksum" in said
    assert not told
    assert not (tmp_path / "ran").exists()


@pytest.mark.parametrize("event", EVENTS)
def test_what_a_change_alone_decides_fails_it_whatever_asks(
    tmp_path: Path, event: str
) -> None:
    status, said, told = _asked(
        tmp_path,
        event=event,
        fails="licenses",
        **{"cargo-deny": _deny(_version())},
    )

    assert status != 0, said
    (one,) = (line for line in told if " licenses" in line)
    assert {"--locked", "check", "bans", "licenses", "sources"} <= {*one.split()}
    assert "advisories" not in one


@pytest.mark.parametrize("fails", ["advisories", "audit"])
@pytest.mark.parametrize("event", EVENTS)
def test_an_advisory_holds_up_a_release_and_no_pull_request(
    tmp_path: Path, event: str, fails: str
) -> None:
    """One published overnight is no fault of a pull request that was open."""
    status, said, told = _asked(
        tmp_path, event=event, fails=fails, **{"cargo-deny": _deny(_version())}
    )

    assert (status != 0) == (event in FATAL), said
    assert ("::warning::" in said) == (event == "pull_request")
    assert ("::error::" in said) == (event in FATAL)
    # What was found is there to read, and one that finds something hides nothing of the other.
    assert "found something" in said
    assert any("advisories" in one for one in told)
    audits = [one for one in told if one.startswith("uv audit --frozen")]
    assert ["build-dmg.py" in one for one in audits] == [False, True]


@pytest.mark.parametrize("event", ["", *EVENTS])
def test_locks_of_which_nothing_is_known_pass(tmp_path: Path, event: str) -> None:
    status, said, _ = _asked(tmp_path, event=event, **{"cargo-deny": _deny(_version())})

    assert status == 0, said
    assert "::" not in said


def test_static_asks_for_them_last(tmp_path: Path) -> None:
    """And fails with them, once all else has been checked: an advisory hides nothing."""
    shutil.copytree(ROOT / ".github", tmp_path / ".github")
    script = tmp_path / ".github/scripts/dependencies.sh"
    script.write_text('#!/bin/sh\ntouch "$SAID/asked"\nexit 3\n')
    script.chmod(0o755)
    # What the wheels are looked through for, in whichever of them it is.
    wheel = """
    printf 'hmz/web/static/%s\\n' index.html vendor/codemirror.js i18n/en.json
    echo hmz/harnessdrivers/builtin/claude/hmz.toml
    """
    beside = _programs(
        tmp_path / "bin",
        **dict.fromkeys(("npx", "python3", "scdoc", "sudo", "uv"), ":"),
        unzip=wheel,
        uvx='[ -e "$SAID/asked" ] || echo "$@" >"$SAID/told"',
    )
    (tmp_path / "protocol/a-unit").mkdir(parents=True)
    for page in ("a-unit.1.scd", "asyncapi.yaml"):
        (tmp_path / "protocol/a-unit" / page).write_text("")

    ran = subprocess.run(
        ["bash", str(tmp_path / ".github/scripts/ci-run-task.sh"), "run", "static"],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{beside}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "SAID": str(tmp_path),
        },
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert (tmp_path / "asked").exists(), ran.stdout + ran.stderr
    assert ran.returncode == 3
    assert "twine" in (tmp_path / "told").read_text()


def test_every_exception_says_what_it_is_of_and_why() -> None:
    advisories = tomllib.loads((ROOT / "deny.toml").read_text())["advisories"]
    named = [one.get("id") or one.get("crate") for one in advisories["ignore"]]
    for name, one in zip(named, advisories["ignore"], strict=True):
        assert re.fullmatch(r"RUSTSEC-\d{4}-\d{4}|[\w-]+@\d[\w.+-]*", name or ""), one
        assert one.get("reason", "").strip(), name
    assert len({*named}) == len(named)
