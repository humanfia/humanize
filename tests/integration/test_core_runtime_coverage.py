"""Every variable the code names, and every host it connects to, the protocol names too.

Each component's directory of `protocol/` states the environment variables that component reads
and sets, and the destinations it connects to. Read here against the sources of each program hmz
ships -- `hmz` (the daemon, the command line, the terminal interface, `hmz web`, the flow API
and the SDK), `coganchor` and the desktop application: a `HUMANIZE_*` or `HMZ_*` name a program's
code spells is one its components' documents state, and one the documents state is one some code
spells; a host an `http://` or `https://` literal of the code names is one its components'
documents name, but for the few written down here, each with why nothing connects to it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

PROTOCOL = ROOT / "protocol"

#: The sources of every program hmz ships, as source files of each language they are in, each
#: with the components of the protocol that program is.
PROGRAMS = {
    ROOT / "src" / "hmz": ("daemon", "cli", "tui", "web", "flow", "sdk", "relay"),
    ROOT / "crates" / "coganchor" / "src": ("coganchor",),
    ROOT / "desktop" / "src-tauri" / "src": ("desktop",),
}
SOURCES = tuple(PROGRAMS)
SUFFIXES = {".py", ".rs", ".cjs", ".js"}

#: What is not a program's code: libraries vendored as they are, and the page's text translated.
SKIPPED = (
    ROOT / "src" / "hmz" / "web" / "static" / "vendor",
    ROOT / "src" / "hmz" / "web" / "static" / "i18n",
)

#: A variable's name, whole: not part of a longer word, and not ending in `_`, which a
#: JavaScript global or a marker written between two `__` is (`__HMZ_ENV__`).
VARIABLE = re.compile(
    r"(?<![A-Za-z0-9_])(?:HUMANIZE|HMZ|COGANCHOR)_[A-Z0-9_]*[A-Z0-9](?![A-Za-z0-9_])"
)

#: The names only a test module inside a source file spells, and why none is a variable hmz reads.
TESTS_ONLY = {
    "HUMANIZE_X": "a variable a `coganchor` test hands a session, to see it passed through",
    "HUMANIZE_QUIT_TEST": "marks the desktop application's test process that a test runs apart",
}

#: The sources whose URL literals are held to their documents: hmz's and `coganchor`'s. The
#: desktop application's destinations are stated in [DESKTOP-RUNTIME] by hand.
CONNECTING = SOURCES[:2]

#: The host of a URL literal: after any user information, a name of at least two labels.
HOST = re.compile(r"https?://(?:[^@/\s\"'`]+@)?([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")

#: The hosts the code spells that no hmz process connects to, and why.
NOT_CONNECTED = {
    "www.w3.org": "the SVG namespace of the page's drawings, an identifier and not a destination",
    "www.apple.com": "the public identifier of the plist DTD in the launchd agent hmz writes",
    "example.com": "an example in the text the interfaces show",
    "git.example.com": "an example in the help of `hmz flowverses add`",
    "llm.example.org": "an example in the help of `hmz accounts add`",
    "llm2.example.org": "an example in the help of `hmz accounts add`",
    "api.example.com": "an example in a docstring",
    "gw.example": "an example in a docstring",
    # The base URL a way in fills into an account's variable: the harness connects to it, on
    # its own account ([DAEMON-NETWORK]), and hmz does not.
    "api.kimi.com": "a base URL a way in names for the `kimi` harness",
    "api.moonshot.ai": "a base URL a way in names for the `kimi` harness",
    "coding.dashscope.aliyuncs.com": "a base URL a way in names for a harness",
    "dashscope.aliyuncs.com": "a base URL a way in names for a harness",
    "token-plan.cn-beijing.maas.aliyuncs.com": "a base URL a way in names for a harness",
    # The command an error tells the user to run to install a harness, which hmz never runs.
    "omp.sh": "the install command of `omp`, shown to the user",
    "cursor.com": "the install command of `cursor-agent`, shown to the user",
}


def _stated(top: Path) -> str:
    """What the documents of a program's components say, as one text."""
    return "\n".join(
        path.read_text()
        for component in PROGRAMS[top]
        for path in sorted((PROTOCOL / component).rglob("*.md"))
    )


def _program(path: Path) -> Path:
    """The source tree of the program a source file is of."""
    return next(top for top in SOURCES if path.is_relative_to(top))


def _sources() -> list[Path]:
    """Every source file of every program hmz ships."""
    return sorted(
        path
        for top in SOURCES
        for path in top.rglob("*")
        if path.suffix in SUFFIXES
        and path.is_file()
        and not any(path.is_relative_to(skipped) for skipped in SKIPPED)
    )


def _spelled() -> dict[str, Path]:
    """Every variable name the sources spell, with a file that spells it."""
    return {
        name: path
        for path in _sources()
        for name in VARIABLE.findall(path.read_text(errors="replace"))
    }


def _hosts() -> dict[str, Path]:
    """Every host a URL literal of the sources names, with a file that names it."""
    return {
        host.lower().rstrip("."): path
        for path in _sources()
        if _program(path) in CONNECTING
        for host in HOST.findall(path.read_text(errors="replace"))
    }


def test_every_variable_the_code_spells_is_stated() -> None:
    stated = {top: set(VARIABLE.findall(_stated(top))) for top in SOURCES}

    missing = {
        name: str(path.relative_to(ROOT))
        for path in _sources()
        for name in VARIABLE.findall(path.read_text(errors="replace"))
        if name not in stated[_program(path)] and name not in TESTS_ONLY
    }

    assert not missing, (
        f"the documents of the program that spells each do not state {missing}"
    )


def test_every_variable_stated_is_one_the_code_spells() -> None:
    spelled = _spelled()
    every = "\n".join(path.read_text() for path in sorted(PROTOCOL.rglob("*.md")))

    unspelled = sorted(set(VARIABLE.findall(every)) - set(spelled))

    assert not unspelled, f"no program spells {unspelled}"


@pytest.mark.parametrize("name", sorted(TESTS_ONLY))
def test_a_name_only_tests_spell_is_still_spelled(name: str) -> None:
    assert name in _spelled(), f"{name} is spelled nowhere: drop it from TESTS_ONLY"


def test_every_host_the_code_connects_to_is_named() -> None:
    named = {top: _stated(top).lower() for top in CONNECTING}

    missing = {
        host: str(path.relative_to(ROOT))
        for path in _sources()
        if _program(path) in CONNECTING
        for host in {
            found.lower().rstrip(".")
            for found in HOST.findall(path.read_text(errors="replace"))
        }
        if host not in NOT_CONNECTED and host not in named[_program(path)]
    }

    assert not missing, (
        f"the documents of the program that connects do not name {missing}"
    )


@pytest.mark.parametrize("host", sorted(NOT_CONNECTED))
def test_a_host_not_connected_to_is_still_spelled(host: str) -> None:
    assert host in _hosts(), f"{host} is spelled nowhere: drop it from NOT_CONNECTED"
