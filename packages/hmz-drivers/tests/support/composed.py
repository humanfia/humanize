"""What the engine has coganchor start a harness's CLI with, recorded for the daemon's to match.

For every driver of Humanize's own that starts a program, and each permission, placement, account
and choice of its own sandbox in :data:`PERMISSIONS`, :data:`PLACEMENTS`, :data:`ACCOUNTS` and
:data:`HOLDERS`, and for what else :data:`VARIANTS` names: the parameters of the controller's
`turns.start` that :meth:`AgentBase.spawned` comes to in a world made for it, or what the session
is refused with. The daemon, which composes the same itself and starts every CLI of a driver, is
held to these files by `packages/hmz-daemon/src/harness/composing/tests`: it may hold a CLI to
less, and never to more. No driver process has an agent as these are, which start their CLI
themselves: each is made here, with the machine and the fence that its session came to.

A world is a home, a directory to work in and an install of the CLI, none of which is this
machine's. What differs from one machine or run to the next is written as a name in braces.
No controller is reached: what this machine or another could hold is answered as if all.

Written by `python -m tests.support.composed` in `packages/hmz-drivers`, which says what changed;
`tests/unit/harnessdrivers/test_composed.py` requires them to be what it writes.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

__all__ = ["DRIVERS", "FIXTURES", "recorded", "spelled"]

_REPOSITORY: Final = Path(__file__).resolve().parents[4]
#: Where they are kept: a file a driver, beside the test of the daemon's that reads them.
FIXTURES: Final = _REPOSITORY / "packages/hmz-daemon/tests/composed"

#: Every driver of Humanize's own that starts a program, with how its CLI is installed: `npm`, a
#: package of a prefix of the user's own, as the script or the binary it runs; or `versions`, a
#: directory for each version, the one that runs linked to.
DRIVERS: Final[Mapping[str, tuple[str, str]]] = {
    "acp": ("npm", "acp-agent/bin/acp-agent.js"),
    "agy": ("versions", ".local/share/agy/versions/1.0.0/agy"),
    "claude": ("versions", ".local/share/claude/versions/2.1.0"),
    "codex": ("npm", "@openai/codex/bin/codex.js"),
    "cursor-agent": (
        "versions",
        ".local/share/cursor-agent/versions/2026.01.01/cursor-agent",
    ),
    "devin": ("versions", ".local/share/devin/cli/1.0.0/bin/devin"),
    "dsh": ("npm", "dsh/bin/dsh.js"),
    "grok": ("versions", ".grok/bin/grok"),
    "kimi": ("npm", "@moonshot-ai/kimi-code/dist/main.mjs"),
    "mcode": ("npm", "@minimax-ai/code/bin/mcode.js"),
    "mimo": ("npm", "@mimo-ai/cli/bin/mimo"),
    "omp": ("versions", ".local/share/omp/omp"),
    "opencode": ("npm", "opencode-ai/bin/opencode"),
    "pi": ("npm", "@earendil-works/pi-coding-agent/dist/cli.js"),
    "qwen": ("npm", "@qwen-code/qwen-code/cli.js"),
}

#: What an npm package has beside the program it is started by.
_BESIDE: Final[Mapping[str, tuple[str, ...]]] = {
    "codex": tuple(
        "@openai/codex/node_modules/@openai/codex-linux-x64/vendor/"
        f"x86_64-unknown-linux-musl/bin/{one}"
        for one in ("codex", "codex-code-mode-host")
    ),
    "mimo": ("@mimo-ai/cli/vendor/mimo",),
}

PERMISSIONS: Final[Mapping[str, dict[str, Any]]] = {
    "read-only": {"preset": "read-only", "network": True},
    "read-only offline": {"preset": "read-only", "network": False},
    "workspace-write": {"preset": "workspace-write", "network": True},
    "workspace-write offline": {"preset": "workspace-write", "network": False},
    "workspace-write carved": {
        "preset": "workspace-write",
        "network": True,
        "granular": [
            {"path": "~/.ssh", "access": "none"},
            {"path": "./.env", "access": "none"},
            {"path": "./vendor", "access": "read"},
            {"path": "~/notes", "access": "write"},
        ],
    },
    "nothing else": {
        "preset": "read-only",
        "network": False,
        "granular": [
            {"path": "/", "access": "none"},
            {"path": ".", "access": "write"},
        ],
    },
    "home": {
        "preset": "read-only",
        "network": True,
        "granular": [{"path": "~", "access": "write"}],
    },
    "danger-full-access": {"preset": "danger-full-access", "network": True},
    "danger-full-access offline": {"preset": "danger-full-access", "network": False},
}

#: Where the work is, and where the CLI is: both on this machine; the CLI here in a mirror of
#: work on another; both there; and the CLI on a third.
PLACEMENTS: Final = ("here", "mirror", "there", "apart")

#: On none; on one of a key, of an endpoint, and of files the CLI signed in with.
ACCOUNTS: Final = ("none", "key", "gateway", "signed")

#: Whether the settings have the CLI's own sandbox hold it.
HOLDERS: Final = ("fence", "native")

#: What else a session is opened with, each under so many permissions, placements and accounts
#: alone, and none by its CLI's own sandbox. The last is recorded after all the others, as what it
#: is of is made in the CLI's own home.
VARIANTS: Final[
    Mapping[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]]
] = {
    # A skill that is a link: to another directory of its flow, and to one of no flow.
    "linked skill": (("workspace-write",), ("here", "mirror"), ("none",)),
    "skill led out": (("workspace-write",), ("here", "mirror"), ("none",)),
    # An account that adds words to its CLI's.
    "arguments": (
        ("workspace-write", "danger-full-access"),
        ("here", "mirror", "there"),
        ("key",),
    ),
    # An account on a cloud, whose hosts only its driver knows: of those of :data:`_CLOUDS`.
    "cloud": (
        ("read-only offline", "workspace-write offline", "workspace-write"),
        ("here", "mirror", "there", "apart"),
        ("key",),
    ),
    # Humanize as root.
    "root": (
        ("read-only", "workspace-write", "danger-full-access offline"),
        ("here", "mirror", "there"),
        ("none", "signed"),
    ),
    "in the home": (("read-only", "workspace-write", "home"), ("here",), ("none",)),
    # No conversation of it kept by its run.
    "not kept": (
        ("workspace-write", "danger-full-access"),
        ("here", "mirror", "there"),
        ("none",),
    ),
    # The directory of its role's memory, for a driver that takes one.
    "memory": (("workspace-write",), ("here",), ("none",)),
    # A CLI that a person added, with its program in the state that they declared for it; and the
    # same where what it may write comes to all of this machine.
    "declared state": (
        ("workspace-write offline",),
        ("here", "mirror", "there"),
        ("none",),
    ),
    "declared state, home written": (
        ("workspace-write offline",),
        ("here", "mirror", "there"),
        ("none",),
    ),
    "state denied": (("workspace-write",), ("here", "mirror", "there"), ("none",)),
}

#: What is added for those two, in neither the home nor the work, and the state declared for it.
_ADDED: Final = "data/my-agent/bin/my-agent"
_STATE: Final = "data/my-agent"

#: The drivers whose CLI a variable switches onto a cloud, and what an account of one says.
_CLOUDS: Final[Mapping[str, Mapping[str, str]]] = {
    "claude": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1"},
    "omp": {
        "CLAUDE_CODE_USE_FOUNDRY": "1",
        "ANTHROPIC_FOUNDRY_RESOURCE": "a-resource",
    },
}

#: The port a CLI serves itself on, for one that does.
_LISTENS: Final = 40123

#: The machine of work that is not here, and the directory of it; and a third one.
_BOX: Final = "ssh://box"
_WORK: Final = "/srv/project"
_THIRD: Final = "ssh://third"


def _machine(root: Path, where: str) -> Any:
    """What the engine reaches the work by, with its CLI where a placement has it, or None."""
    from hmz.coganchor import AnchorConfig
    from hmz.coganchor.machines import AnchoredConfig

    if where == "here":
        return None
    runs: dict[str, Any] = {
        "mirror": {"shadow": str(root / "mirror")},
        "there": {"native": True},
        "apart": {"harness": _THIRD},
    }[where]
    return AnchoredConfig(anchor=AnchorConfig(target=_BOX, workspace=_WORK, **runs))


def _writes(at: Path, said: str = "", *, runs: bool = False) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(said, encoding="utf-8")
    if runs:
        at.chmod(0o755)


def _links(at: Path, to: Path) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.symlink_to(to)


def _world(root: Path, id_: str, command: str) -> dict[str, str]:
    """Makes what a driver's CLI is started in, and answers the environment it is asked in."""
    home = root / "home"
    prefix = home / ".npm-global"
    how, program = DRIVERS[id_]
    if how == "npm":
        at = prefix / "lib/node_modules" / program
        _writes(at, "#!/usr/bin/env node\n", runs=True)
        _links(prefix / "bin" / command, at)
        for one in _BESIDE.get(id_, ()):
            _writes(prefix / "lib/node_modules" / one, "\x7fELF", runs=True)
    else:
        _writes(home / program, "\x7fELF", runs=True)
        _links(home / ".local/bin" / command, home / program)
    _writes(root / "node/bin/node", "\x7fELF", runs=True)
    (root / "node/lib").mkdir()
    _links(root / "bin/node", root / "node/bin/node")
    _writes(root / "bin/coganchor", "\x7fELF", runs=True)
    if id_ == "acp":
        _writes(root / _ADDED, "\x7fELF", runs=True)
    if id_ in ("claude", "codex"):
        # Kept on another disk, as some are.
        (root / "disk" / id_).mkdir(parents=True)
        _links(home / f".{id_}", root / "disk" / id_)
    for one in (
        "work/vendor",
        "mirror",
        "epic/sessions",
        "run",
        "tmp",
        "skills/note",
        "flow/more",
        "outside",
        "memory",
        "home/.ssh",
        "home/notes",
        "home/project",
    ):
        (root / one).mkdir(parents=True, mode=0o700)
    for one in ("skills/note", "flow/more", "outside"):
        _writes(root / one / "SKILL.md", "---\nname: note\n---\n")
    _links(root / "flow/skills/linked", Path("../more"))
    _links(root / "flow/skills/out", root / "outside")
    _writes(root / "work/.env", "KEY=1\n")
    paths = (prefix / "bin", home / ".local/bin", root / "bin")
    return {
        "HOME": str(home),
        "PATH": os.pathsep.join(map(str, paths)),
        "TMPDIR": str(root / "tmp"),
        "XDG_RUNTIME_DIR": str(root / "run"),
        "LANG": "C.UTF-8",
    }


#: What says it that a driver takes for one of its own words, and refuses any other.
_SAYS = {"GROK_GATEWAY_API_BACKEND": ""}


def _account(
    root: Path, profile: dict[str, Any], kind: str
) -> tuple[dict[str, Any] | None, str]:
    """An account of a kind, as the owner sends it, or why the harness has none of it."""
    if kind == "none":
        return None, ""
    at = root / "accounts" / kind
    env: dict[str, str] = {}
    way = ""
    if kind == "signed":
        if not profile["creds"]:
            return None, "it keeps no file to sign in with"
        for one in profile["creds"]:
            head, _, rest = one.partition("/")
            under = {"~": f"user/{rest}", "config": one}.get(head, f"home/{one}")
            # What some of it is a directory of is a directory where its name has no suffix.
            whole = Path(one).suffix != "" or one.endswith("token")
            file = at / under if whole else at / under / "token.json"
            _writes(file, '{"one": {"type": "oauth", "refresh": "r"}}')
    else:
        asked: list[tuple[str, list[str], dict[str, str]]] = [
            (way["name"], [ask["env"] for ask in way["asks"]], dict(way["sets"]))
            for way in profile["ways"]
        ]
        points = [one for one in asked if any(name.endswith("URL") for name in one[1])]
        keyed = [one for one in asked if one[1] and one not in points]
        found = points if kind == "gateway" else keyed
        if not found:
            return None, f"it has no way in by a {kind}"
        way, names, sets = found[0]
        env = {
            name: "https://gateway.example:8443/v1"
            if name.endswith("URL")
            else _SAYS.get(name, "one")
            for name in names
        }
        env.update(sets)
        at.mkdir(parents=True)
    said = {
        "cli": profile["name"],
        "name": kind,
        "env": env,
        "directory": str(at),
    }
    if way:
        said["way"] = way
    return said, ""


#: The name of a directory of a driver's own, but for what `mkdtemp` ends it with.
_MADE: Final = re.compile(r"(/hmz\.[a-z]+\.)[a-z0-9_]{8}(?=/|$)")


def _named(said: Any, names: list[tuple[str, str]]) -> Any:
    if isinstance(said, str):
        for path, name in names:
            said = said.replace(path, name)
        return _MADE.sub(r"\g<1>{random}", said)
    if isinstance(said, dict):
        return {
            _named(key, names): _named(one, names)
            for key, one in cast("dict[str, Any]", said).items()
        }
    if isinstance(said, (list, tuple)):
        return [_named(one, names) for one in cast("list[Any]", said)]
    return said


def _fence(said: dict[str, Any]) -> dict[str, Any]:
    """A fence, less what is this machine's: its Python, and the devices of its GPUs."""
    from hmz.coganchor import fence

    said = dict(said)
    ours = set(fence._ours())  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    said["read"] = [one for one in said["read"] if one not in ours]
    said["write"] = [one for one in said["write"] if not one.startswith("/dev/nvidia")]
    return said


def _tree(root: Path) -> dict[str, dict[str, Any]]:
    """What a world is made of, for another to be made alike."""
    held: dict[str, dict[str, Any]] = {}
    for at in sorted(root.rglob("*")):
        name = str(at.relative_to(root))
        if at.is_symlink():
            held[name] = {"link": str(at.readlink())}
        elif at.is_dir():
            held[name] = {"directory": True}
        else:
            runs = os.access(at, os.X_OK)
            held[name] = {"text": at.read_text(encoding="utf-8"), "runs": runs}
    return held


def _refusal(why: BaseException) -> dict[str, Any]:
    """A refusal, and whose it is: a driver's own, for what it knows of its CLI, or the engine's."""
    own = bool(_REFUSED)
    _REFUSED.clear()
    kind = getattr(why, "kind", type(why).__name__)
    at: BaseException | None = why
    while at is not None and not own:
        raised = traceback.extract_tb(at.__traceback__)[-1].filename
        own = "/harnessdrivers/" in raised or "_driver/" in raised
        at = at.__cause__
    return {"refused": {"kind": kind, "by": "driver" if own else "engine"}}


#: What a driver has said it refuses since this was looked at last.
_REFUSED: list[str] = []


def _needs(engine: Any) -> dict[str, Any]:
    """What a driver lets its CLI past the fence that the engine alone would not have."""
    from hmz.coganchor.agents.base import AgentBase

    whole, plain = engine.fenced(), AgentBase.fenced(engine)
    if whole is None or plain is None or engine.config.fence.open:
        return {}
    left = engine.natively(whole)
    if left.open:
        return {"native": True}
    said = {
        name: [one for one in getattr(left, name) if one not in getattr(plain, name)]
        for name in ("read", "write", "hosts", "listen")
    }
    return {name: one for name, one in said.items() if one}


#: What a driver whose sessions do not say it themselves says that a CLI is started with besides.
_STARTS: Final[Mapping[str, Callable[[Any], dict[str, Any]]]] = {
    "kimi": lambda session: session._agent._starts_at(_LISTENS),  # noqa: SLF001
    "mcode": lambda session: session._starts_in("{home}"),  # noqa: SLF001
}


def _said(id_: str, session: Any) -> dict[str, Any]:
    """What a driver whose owner starts its CLI says that each process of a session needs.

    Asked of it as of one with an owner, which the engine here has none of.

    Returns:
      Its `needs`, and the paths it has `answered`.
    """
    from hmz.coganchor.owned import Needs, Owned, Owner, Permit, Runs
    from hmz.harnessdrivers.engine import named

    def asks(*_: object, **__: object) -> dict[str, Any]:
        return {}

    engine = session._agent  # noqa: SLF001
    profile, kept = named(engine.backend), engine.keeps
    home = "" if profile is None else str(profile.directory(engine._environ()))  # noqa: SLF001
    where: dict[str, Any] = dict.fromkeys(Runs.__slots__, "") | {
        "where": "here",
        "home": home,
        "kept": home if kept is None else str(kept / engine.backend),
        "answers": True,
    }
    fence = engine.config.fence
    held = Permit(rules=(), cwd="/", online=fence.online, fenced=not fence.open)
    runs = Runs(**where)
    engine.owned = Owned(owner=Owner(asks), session="", runs=runs, permit=held)
    try:
        starts = _STARTS.get(id_)
        said: dict[str, Any] = (
            session._starts() if starts is None else starts(session)  # noqa: SLF001
        )
    finally:
        engine.owned = None
    return {
        "needs": Needs.of(said.get("needs", {})).said(),
        "answered": [list(one) for one in said.get("answered", ())],
    }


def _varied(root: Path, variant: str, profile: Any) -> dict[str, Any]:
    """What a session of a variant is opened with in the place of what any is."""
    skill = {"linked skill": "linked", "skill led out": "out"}.get(variant)
    if skill is not None:
        return {"skill": str(root / "flow/skills" / skill)}
    if variant == "in the home":
        return {"workdir": str(root / "home/project")}
    if variant == "not kept":
        return {"sessions": None}
    if variant == "memory":
        return {"memory_dir": str(root / "memory")}
    if variant == "state denied":
        own = Path(profile.home_dir)
        _writes(root / "home" / own / "held/one", "one")
        kept = [f"~/{own / one}" for one in ("held", *profile.rewrites[:1])]
        granular = [{"path": one, "access": "none"} for one in kept]
        whole = {"preset": "workspace-write", "network": True, "granular": granular}
        return {"permission": whole}
    if variant.startswith("declared state"):
        command = [str(root / _ADDED), "--acp"]
        settings = root / "home/.config/hmz/settings.toml"
        said = {"command": command, "hosts": ["api.example.com"]}
        said["state"] = [str(root / _STATE)]
        entry = "".join(f"{key} = {json.dumps(one)}\n" for key, one in said.items())
        _writes(settings, f"[sandbox]\nnative = []\n[clis.acp]\n{entry}")
        whole = PERMISSIONS["workspace-write offline"]
        if variant != "declared state":
            whole = {**whole, "granular": [{"path": "~", "access": "write"}]}
        return {"permission": whole, "command": command}
    return {}


def _case(
    host: Any,
    root: Path,
    asked: tuple[str, str, Any, str],
    base: Mapping[str, str],
    variant: str = "",
) -> dict[str, Any]:
    """What one session is started with, or what refuses it."""
    from hmz.coganchor import homes
    from hmz.drivers._internal.wire import Fault

    permission, where, account, holder = asked
    if variant == "arguments":
        account = {**account, "args": ["--extra", "of the account"]}
    if variant == "cloud":
        account = {**account, "env": dict(_CLOUDS[host.served.id])}
    os.geteuid = (lambda: 0) if variant == "root" else (lambda: 1000)
    settings = root / "home/.config/hmz/settings.toml"
    native = json.dumps([host.served.id] if holder == "native" else [])
    _writes(settings, f"[sandbox]\nnative = {native}\n")
    try:
        opening: dict[str, Any] = {
            "workdir": str(root / "work") if where == "here" else _WORK,
            "machine": _machine(root, where),
            "permission": PERMISSIONS[permission],
            "account": account,
            "skill": str(root / "skills/note"),
            "sessions": str(root / "epic/sessions"),
        }
        varied = _varied(root, variant, host.served.driver().profile)
        session = host.opens(**{**opening, **varied})
    except Fault as why:
        return _refusal(why)
    engine = session.engine
    if hasattr(engine, "_listening"):
        engine._listening = _LISTENS  # noqa: SLF001
    try:
        conversation = session.conversation
        asks = _said(host.served.id, conversation)
        for one, to in asks["answered"]:
            if one.endswith(".lock"):
                # Where an agent with no owner has its CLI lock is not where an owner lets it.
                engine._locks = lambda at=Path(to).parent: at  # noqa: SLF001
        starts = conversation._starts()  # noqa: SLF001
        # As a session of an agent that starts its CLI itself has it.
        edits = None if conversation._merges() else conversation._edits()  # noqa: SLF001
        home = engine.homed(edits=edits)
        spec = homes.asked(engine.virtual(), edits)
        command = [session.agent.program, "--said"]
        launch = engine.spawned(command, conversation.cwd, home, spec, **starts)
        said = launch.spec()
        environ = engine._environ()  # noqa: SLF001
        if environ is None:
            environ = dict(os.environ)
        if home is not None:
            environ = dict(home.environ(environ))
        names = [
            (str(at), name)
            for at, name in (
                (None if home is None else home.at, "{home}"),
                (engine._homes, "{homes}"),  # noqa: SLF001
                (engine._scratch, "{scratch}"),  # noqa: SLF001
                (engine._told, "{told}"),  # noqa: SLF001
                (root, "{root}"),
            )
            if at
        ]
        made: dict[str, Any] = {
            "argv": said["argv"],
            "set": {
                name: value
                for name, value in sorted(environ.items())
                if base.get(name) != value
            },
            "unset": sorted(set(base) - set(environ)),
            "cred": said["cred"],
            "fence": said["fence"],
            "cog": said["cog"],
            "home": None if home is None else _home(spec),
            "holder": str(launch.holding.kind) if launch.holding else None,
            "needs": asks["needs"]
            if host.served.id in _STARTS
            else _needs(engine) | asks["needs"],
        }
        # What it has answered in a home of this machine, and beside it.
        if asks["answered"] and where in ("here", "mirror"):
            made["answered"] = asks["answered"]
        if (fence := made["fence"]) is not None:
            made["fence"] = {**fence, "policy": _fence(fence["policy"])}
        if (cog := made["cog"]) is not None:
            if "fence" in cog:
                cog["fence"] = _fence(json.loads(cog["fence"]))
            if "home" in cog:
                cog["home"] = _home(cog["home"])
        return _named(made, names)
    except (OSError, ValueError, RuntimeError) as why:
        return _refusal(why)
    finally:
        with contextlib.suppress(Exception):
            session.closes()


def _home(spec: Any) -> dict[str, Any]:
    """A home, less what the driver writes into it itself."""
    said = json.loads(spec if isinstance(spec, str) else spec.dumps())
    del said["merges"]
    return said


@dataclass(frozen=True)
class _Session:
    """A conversation of an agent that starts its CLI itself."""

    agent: Any
    engine: Any
    conversation: Any

    def closes(self) -> None:
        self.conversation.close()
        self.engine.stop()


class _Host:
    """One driver's package, served here, whose engine is given agents with no owner."""

    def __init__(self, id_: str) -> None:
        from hmz.drivers._internal.hello import Plugin
        from hmz.drivers.harnessdriving.served import Served

        root = _REPOSITORY / "packages/hmz-drivers" / id_.replace("-", "_")
        self.served = Served(Plugin(id=id_, root=root, format="0", object="x:y"))
        self.served.registers()

    def call(self, *_: Any, **__: Any) -> dict[str, Any]:
        """Takes what the session has recorded, which nobody reads."""
        return {}

    def opens(
        self,
        *,
        workdir: str,
        machine: Any,
        permission: Mapping[str, Any],
        account: dict[str, Any] | None,
        skill: str,
        sessions: str | None,
        memory_dir: str | None = None,
        command: list[str] | None = None,
    ) -> _Session:
        """A session held by the engine's own fence, its turns landing on that machine.

        Raises:
          Fault: What refuses it.
        """
        from hmz.coganchor.agents.skills import Loaded
        from hmz.drivers._internal.peer import Cancelled
        from hmz.drivers.harnessdriving import configuring, fencing, params
        from hmz.drivers.harnessdriving.faults import unrecoverable
        from hmz.drivers.harnessdriving.recorded import Record

        id_ = self.served.id
        said: dict[str, Any] = {
            "name": "worker",
            "harness": id_,
            "model": "model",
            "effort": "",
            "account": account,
            "strictness": "off",
            "memory": True,
            "memory_dir": memory_dir,
        }
        if id_ == "acp":
            said["command"] = command or ["acp"]
        agent = configuring.configured(
            self.served, params.Agent.model_validate(said), Cancelled()
        )
        held = fencing.permitted(params.Permission.model_validate(permission))
        # A CLI here has the work in its mirror, where there is one.
        mirror = None if machine is None else machine.anchor.shadow
        try:
            fence = fencing.fenced(
                held,
                workdir=mirror or workdir,
                home=os.environ["HOME"],
                profile=agent.profile,
                environ=agent._environ({}),  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
            )
            config = replace(
                agent.configures(held, frozenset()), machine=machine, fence=fence
            )
        except ValueError as why:
            raise unrecoverable(str(why)) from why
        engine = _built(agent, config)
        engine.loads([Loaded(name="note", at=Path(skill))])
        engine.epic = Record(
            cast("Any", self), "one", None if sessions is None else Path(sessions)
        )
        return _Session(agent, engine, engine.new(workdir))


def _built(agent: Any, config: Any) -> Any:
    """The engine's agent, refused as a session is."""
    from hmz.coganchor.agents import Unfenced
    from hmz.drivers.harnessdriving.faults import told, unrecoverable

    try:
        return agent.kind(config, name=agent.said.name)
    except Unfenced as why:
        raise told("HarnessSandboxed", str(why)) from why
    except ValueError as why:
        raise unrecoverable(str(why)) from why


def _stands_in(root: Path, agent: type[Any]) -> None:
    """Has every machine hold any fence and have every CLI, none being asked."""
    from hmz.coganchor import binary, fence
    from hmz.coganchor.agents import base
    from hmz.coganchor.providers import redirect
    from hmz.drivers.harnessdriving.served import Served

    def answers(said: Any) -> Any:
        def answered(*_: Any, **__: Any) -> Any:
            return said

        return answered

    def foretold(held: Any, **_: Any) -> Any:
        # What the controller is told of the stores there are, with which it answers.
        stores = tuple(fence._private_paths())  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        return replace(held, private=(*held.private, *stores)), {}, False, {}

    replaced: list[tuple[Any, str, Any]] = [
        (binary, "found", answers(root / "bin/coganchor")),
        (fence, "able", answers(fence.Able(fs=True, net=True))),
        (fence, "landlocked", answers(said=True)),
        (fence, "unheld", answers(None)),
        (fence, "forecast", foretold),
        (redirect, "supervises", answers(said=True)),
        (base.AgentBase, "_reached", answers(({}, False))),
        (Served, "prepares", answers(None)),
    ]
    for owner, name, instead in replaced:
        setattr(owner, name, instead)
    if hasattr(module := sys.modules[agent.__module__], "_starts"):
        # Whether Codex's own sandbox starts here, which is asked of Codex.
        cast("Any", module)._starts = answers(said=True)  # noqa: SLF001

    refuses = agent.refuses

    def refused(self: Any, fence: Any) -> str:
        why = refuses(self, fence)
        if why:
            _REFUSED.append(why)
        return why

    agent.refuses = refused


def _records(id_: str, root: Path) -> dict[str, Any]:
    """All of one driver's, in the process :func:`recorded` starts for it."""
    from hmz.coganchor import statepaths
    from hmz.coganchor.providers import lent
    from hmz.drivers.harnessdriving.info import described

    lent.lends(on=True)
    host = _Host(id_)
    driver = host.served.driver()
    _stands_in(root, cast("type[Any]", driver.agent))
    info = json.loads(json.dumps(described(driver)))
    named = [(str(root), "{root}")]
    command = info["profile"]["name"]
    for name in sorted(driver.profile.accounts()):
        url = name.endswith(("URL", "BASE", "HOST"))
        # A switch is on by a word of its own.
        said = _SAYS.get(name, "1" if "_USE_" in name else "ambient")
        os.environ[name] = "https://ambient.example/v1" if url else said
    base = dict(os.environ)
    found = statepaths.resolve([command])
    shebang = statepaths._shebang(found.program)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    programs = [
        {
            "program": program,
            "shebang": list(line),
            "programs": statepaths.runtime(command, program, line),
        }
        for program, line in ((found.program, shebang), ("", ()))
    ]
    said = {kind: _account(root, info["profile"], kind) for kind in ACCOUNTS}
    accounts = {kind: one for kind, (one, lacks) in said.items() if not lacks}
    tree = _tree(root)
    cases = {
        f"{permission} | {where} | {kind} | {holder}": _case(
            host, root, (permission, where, account, holder), base
        )
        for permission in PERMISSIONS
        for where in PLACEMENTS
        for kind, account in accounts.items()
        for holder in HOLDERS
    }
    for variant, (permissions, placements, kinds) in VARIANTS.items():
        if variant == "memory" and "memory" not in host.served.mixins:
            continue
        if variant == "cloud" and id_ not in _CLOUDS:
            continue
        if variant == "state denied" and not info["profile"]["home_dir"]:
            continue
        if variant.startswith("declared state") and id_ != "acp":
            continue
        for permission in permissions:
            for where in placements:
                for kind in (one for one in kinds if one in accounts):
                    asked = (permission, where, accounts[kind], "fence")
                    name = f"{permission} | {where} | {kind} | fence | {variant}"
                    cases[name] = _case(host, root, asked, base, variant)
    return {
        "info": {
            "profile": {
                name: said
                for name, said in info["profile"].items()
                if name not in ("signs", "bundles", "journal")
            },
            "mirror": info["mirror"],
        },
        "tree": _named(tree, named),
        "environ": _named(base, named),
        "accounts": _named(accounts, named),
        "lacks": {kind: lacks for kind, (_, lacks) in said.items() if lacks},
        "programs": _named(programs, named),
        "cases": cases,
    }


@contextlib.contextmanager
def _rooted() -> Generator[Path]:
    """A directory for a world, in none of those every fence writes."""
    under = _REPOSITORY / "target"
    under.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="composed-", dir=under)).resolve()
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def recorded(id_: str) -> dict[str, Any]:
    """What the engine has started for every case of one driver.

    Raises:
      RuntimeError: That it could not be recorded, with what was said of that.
    """
    with _rooted() as root:
        command = id_
        environ = _world(root, id_, command)
        done = subprocess.run(
            [sys.executable, "-P", __file__, id_, str(root)],
            env=environ,
            cwd=root / "work",
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode:
            raise RuntimeError(f"{id_}: {done.stderr}")
        return json.loads(done.stdout)


def spelled(said: dict[str, Any]) -> str:
    """A record as its file has it: each thing its cases share written once."""
    shared: list[Any] = []
    index: dict[str, int] = {}

    def held(one: Any) -> int:
        key = json.dumps(one, sort_keys=True)
        if key not in index:
            index[key] = len(shared)
            shared.append(one)
        return index[key]

    def parted(one: dict[str, Any], deep: int) -> dict[str, Any]:
        return {
            name: parted(cast("dict[str, Any]", value), deep - 1)
            if deep and isinstance(value, dict) and value
            else held(value)
            for name, value in one.items()
        }

    lines = [
        f"  {json.dumps(name)}: {json.dumps(parted(one, 2))}"
        for name, one in said["cases"].items()
    ]
    rest = {name: one for name, one in said.items() if name != "cases"}
    top = [
        f" {json.dumps(name)}: "
        + json.dumps(one, indent=1 if name == "tree" else None).replace("\n", "\n ")
        for name, one in rest.items()
    ]
    parts = ",\n".join(f"  {json.dumps(one)}" for one in shared)
    top.append(f' "shared": [\n{parts}\n ]')
    cases = ",\n".join(lines)
    top.append(f' "cases": {{\n{cases}\n }}')
    return "{\n" + ",\n".join(top) + "\n}\n"


def _main() -> int:
    if len(sys.argv) == 3:
        print(json.dumps(_records(sys.argv[1], Path(sys.argv[2]))))  # noqa: T201
        return 0
    FIXTURES.mkdir(exist_ok=True)
    for id_ in DRIVERS:
        at = FIXTURES / f"{id_}.json"
        said = spelled(recorded(id_))
        if not at.is_file() or at.read_text(encoding="utf-8") != said:
            at.write_text(said, encoding="utf-8")
            print(f"{at.name} changed")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
