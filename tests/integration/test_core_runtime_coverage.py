"""Every variable the code names, and every host it connects to, the effect manifests name too.

Each unit's `protocol/<unit>/effects.yaml` lists the environment variables that unit reads and sets,
and the destinations it connects to. Read here against the sources of each program hmz ships --
`hmz` (the daemon, the command line, the terminal interface, `hmz-web`, the flow API, the
SDK and the env driver API), `coganchor` and the desktop application: a `HUMANIZE_*`, `HMZ_*`
or `COGANCHOR_*` name a program's code spells is one its units' `env` lists, and one an `env`
lists is one some code spells; a host an `http://` or `https://` literal of the code names is
one its units' `network` lists, but for the few written down here, each with why nothing
connects to it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

PROT = ROOT / "protocol"

#: The sources of every program hmz ships, as source files of each language they are in, each
#: with the units of `protocol/` that program is.
PROGRAMS = {
    ROOT / "packages" / "hmz-flowrt" / "src" / "hmz": ("flow",),
    ROOT / "packages" / "hmz-daemon" / "src": (
        "daemon",
        "connector",
        "envdriver",
        "harnessdriver",
        "sdk",
    ),
    # What drivers run on, ahead of the package it is in.
    ROOT / "packages" / "hmz-drivers" / "_kit" / "hmz" / "coganchor": (
        "coganchor",
        "daemon",
        "harnessdriver",
    ),
    # The library and the driver host still hold code that only the daemon ran, such as
    # fetching the price list, which its manifest states.
    ROOT / "packages" / "hmz-drivers" / "_kit": (
        "daemon",
        "envdriver",
        "harnessdriver",
        "coganchor",
    ),
    **{
        at.parent: ("daemon", "envdriver", "harnessdriver", "coganchor")
        for at in sorted((ROOT / "packages" / "hmz-drivers").glob("*/hmz.toml"))
    },
    ROOT / "packages" / "hmz-connector" / "src": ("connector",),
    ROOT / "packages" / "hmz" / "src" / "hmz" / "cli": ("cli", "daemon", "connector"),
    ROOT / "packages" / "hmz" / "src" / "hmz" / "tui": (
        "tui",
        "web",
        "daemon",
        "connector",
    ),
    ROOT / "packages" / "hmz-sdk-python" / "src" / "hmz": (
        "sdk",
        "daemon",
        "connector",
    ),
    ROOT / "packages" / "hmz-web" / "src" / "hmz": ("web", "daemon", "connector"),
    ROOT / "packages" / "coganchor" / "src": ("coganchor",),
    ROOT / "packages" / "hmz-desktop" / "src-tauri" / "src": ("desktop",),
}
SOURCES = tuple(PROGRAMS)
SUFFIXES = {".py", ".rs", ".cjs", ".js"}

#: What is not a program's code: libraries vendored as they are.
SKIPPED = (ROOT / "packages" / "hmz-web" / "src" / "hmz" / "web" / "static" / "vendor",)

#: The six surfaces every manifest states, each with the keys it holds.
SURFACES = {
    "filesystem": {"read", "write", "create", "delete", "tmpdir"},
    "network": {"outbound", "listen"},
    "env": {"read", "write"},
    "subprocess": {"exec", "ipc"},
    "system": {"clock", "random", "hardware"},
    "observability": {"stdout", "stderr", "endpoints"},
}

#: A variable's name, whole: not part of a longer word, and not ending in `_`, which a
#: JavaScript global or a marker written between two `__` is (`__HMZ_ENV__`).
VARIABLE = re.compile(
    r"(?<![A-Za-z0-9_])(?:HUMANIZE|HMZ|COGANCHOR)_[A-Z0-9_]*[A-Z0-9](?![A-Za-z0-9_])"
)

#: The names only a test module inside a source file spells, and why none is a variable hmz reads.
TESTS_ONLY = {
    "HMZ_COMPOSED": "which driver a comparison is of, as a test of the daemon runs itself again",
    "HMZ_DAEMON": "a name no worker of a flow elsewhere may be started with, as its test sees",
    "HMZ_TEST_CRAMPED": "where a test is at work that is run again with little room for a file",
    "HUMANIZE_X": "a variable a `coganchor` test hands a session, to see it passed through",
}

#: The names a program spells that it neither reads nor sets for itself, and why it does.
OF_OTHERS = {
    "HMZ_FLOW_CALLBACK": (
        ROOT / "packages" / "hmz-daemon" / "src",
        "what coganchor tells a flow worker, by which one that a runner left is known",
    ),
}

#: The sources whose URL literals are held to their manifests: hmz's, its page's and
#: `coganchor`'s. The desktop application's destinations are stated in its manifest by hand.
CONNECTING = SOURCES[:-1]

#: The host of a URL literal: after any user information, a name of at least two labels.
HOST = re.compile(r"https?://(?:[^@/\s\"'`]+@)?([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")

#: The hosts the code spells that no hmz process connects to, and why.
NOT_CONNECTED = {
    "www.w3.org": "the SVG namespace of the page's drawings, an identifier and not a destination",
    "www.apple.com": "the name of the document type of a property list, and not fetched",
    "json-schema.org": "the name of the dialect a tool's schema in a test is of, and not fetched",
    "example.com": "an example in the text the interfaces show",
    "llm.example.org": "an example in the help of `hmz account add`",
    "llm2.example.org": "an example in the help of `hmz account add`",
    "api.example.com": "an example in a docstring",
    "gw.example": "an example in a docstring",
    # The base URL a way in fills into an account's variable: the harness connects to it, on
    # its own account, and hmz does not.
    "api.kimi.com": "a base URL a way in names for the `kimi` harness",
    "api.moonshot.ai": "a base URL a way in names for the `kimi` harness",
    "coding.dashscope.aliyuncs.com": "a base URL a way in names for a harness",
    "dashscope.aliyuncs.com": "a base URL a way in names for a harness",
    "token-plan.cn-beijing.maas.aliyuncs.com": "a base URL a way in names for a harness",
    # The command an error tells the user to run to install a harness, which hmz never runs.
    "omp.sh": "the install command of `omp`, shown to the user",
    "cursor.com": "the install command of `cursor-agent`, shown to the user",
    "cli.devin.ai": "the install command of `devin`, shown to the user",
    # A link to the docs shown to the user or copied with diagnostics, which hmz never fetches.
    "humanfia.ai": "the documentation link shown to the user in daemon failure diagnostics",
    # What pydantic ends its words with, which a refused budget is answered in.
    "errors.pydantic.dev": "the help an error of validation names, shown to the user",
}

#: The hosts an item of a manifest lists by what they are rather than by name: the providers a
#: litellm account may be of, each connected to only for a turn under an account of it.
LISTED_AS: dict[str, str] = dict.fromkeys(
    (
        "aiplatform.googleapis.com",
        "api.anthropic.com",
        "api.deepseek.com",
        "api.groq.com",
        "api.mistral.ai",
        "api.openai.com",
        "api.x.ai",
        "generativelanguage.googleapis.com",
        "openrouter.ai",
    ),
    "https://{account:provider}:443",
)


def _manifest(unit: str) -> dict[str, Any]:
    """A unit's effect manifest."""
    return yaml.safe_load((PROT / unit / "effects.yaml").read_text())


def _units() -> list[str]:
    """Every unit of every program hmz ships."""
    # Once each, though the page's program and the package's are both the `web` unit.
    return list(dict.fromkeys(unit for units in PROGRAMS.values() for unit in units))


def _listed(top: Path, surface: str, keys: tuple[str, ...]) -> list[str]:
    """What the manifests of a program's units list under `surface`, in `keys`."""
    items: list[object] = [
        item
        for unit in PROGRAMS[top]
        for key in keys
        for item in _manifest(unit)[surface][key]
    ]
    return [str(item) for item in items]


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


@pytest.mark.parametrize("unit", _units())
def test_every_manifest_states_every_surface(unit: str) -> None:
    manifest = _manifest(unit)

    assert manifest["version"] == 1
    assert manifest["unit"] == unit
    assert set(manifest) == {"version", "unit", *SURFACES}
    for surface, keys in SURFACES.items():
        assert set(manifest[surface]) == keys, f"{unit}: {surface}"
        for key in keys:
            value: object = manifest[surface][key]
            assert isinstance(value, (bool, list)), f"{unit}: {surface}.{key}"


def test_every_variable_the_code_spells_is_listed() -> None:
    listed = {
        top: set(VARIABLE.findall("\n".join(_listed(top, "env", ("read", "write")))))
        for top in SOURCES
    }

    missing = {
        name: str(path.relative_to(ROOT))
        for path in _sources()
        for name in VARIABLE.findall(path.read_text(errors="replace"))
        if name not in listed[_program(path)]
        and name not in TESTS_ONLY
        and OF_OTHERS.get(name, (None,))[0] != _program(path)
    }

    assert not missing, (
        f"the manifests of the program that spells each do not list {missing}"
    )


def test_every_variable_listed_is_one_the_code_spells() -> None:
    spelled = _spelled()
    every = "\n".join(
        item for top in SOURCES for item in _listed(top, "env", ("read", "write"))
    )

    unspelled = sorted(set(VARIABLE.findall(every)) - set(spelled))

    assert not unspelled, f"no program spells {unspelled}"


@pytest.mark.parametrize("name", sorted(TESTS_ONLY))
def test_a_name_only_tests_spell_is_still_spelled(name: str) -> None:
    assert name in _spelled(), f"{name} is spelled nowhere: drop it from TESTS_ONLY"


def test_every_host_the_code_connects_to_is_listed() -> None:
    # A host a program binds (`127.0.0.1`) is as much a destination of its own as one it dials.
    listed = {
        top: "\n".join(_listed(top, "network", ("outbound", "listen"))).lower()
        for top in CONNECTING
    }

    missing = {
        host: str(path.relative_to(ROOT))
        for path in _sources()
        if _program(path) in CONNECTING
        for host in {
            found.lower().rstrip(".")
            for found in HOST.findall(path.read_text(errors="replace"))
        }
        # No name under `.test` leads anywhere (RFC 2606): the tests within a source file use them.
        if not host.endswith(".test")
        and host not in NOT_CONNECTED
        and host not in listed[_program(path)]
        and str(LISTED_AS.get(host, host)) not in listed[_program(path)]
    }

    assert not missing, (
        f"the manifests of the program that connects do not list {missing}"
    )


@pytest.mark.parametrize("host", sorted(NOT_CONNECTED))
def test_a_host_not_connected_to_is_still_spelled(host: str) -> None:
    assert host in _hosts(), f"{host} is spelled nowhere: drop it from NOT_CONNECTED"


def test_every_host_listed_by_what_it_is_is_one_the_code_spells() -> None:
    spelled = {
        found.lower().rstrip(".")
        for path in _sources()
        if _program(path) in CONNECTING
        for found in HOST.findall(path.read_text(errors="replace"))
    }

    unspelled = sorted(set(LISTED_AS) - spelled)

    assert not unspelled, f"no program spells {unspelled}: drop them from LISTED_AS"
