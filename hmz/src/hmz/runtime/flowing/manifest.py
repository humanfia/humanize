"""What an `hmz.toml` says, and opening the directory or archive that holds one.

A flow, a flowverse, an env driver and a harness driver are each a directory, or an archive
of one, whose root holds an `hmz.toml`. It says which of five things the directory is::

    format = "0"
    type = "flow"   # or "flowverse", "env-driver", "harness-driver", "ref"

A `flow` names itself by an `id` and declares every entry point it has under `[entries.<key>]`,
each a `function` written `<module>:<attr>` with the module a dotted path from the flow's root
-- `__init__` for the root's own `__init__.py`. Nothing is guessed: a function not declared is
not an entry point. A `flowverse` names the subdirectory, `flows`, under which its flows are
searched for.

An `env-driver` is what environments of one driver -- the `docker` of `-e docker@name/...` --
are opened by: it names itself by an `id`, the object implementing the driver under
`[driver]`, written `<module>:<attr>` as an entry point's function is, what it can give an env
(`env-mixins`, `pool`, `here-default`), and the PEP 508 `dependencies` installed beside it.

A `harness-driver` is what drives one coding agent CLI -- the `claude` of
`-a coder=claude/...`: it names itself by an `id`, the object implementing
:class:`hmz.harnessdrivers.HarnessDriver` under `[driver]`, written as an env driver's object
is, the names it also answers to (`aliases`), what it serves a flow (`agent-mixins`,
`reflective`, `environment`), and the PEP 508 `dependencies` installed beside it.

A `ref` stands for one of the other four that is somewhere else. Its `[ref]` table says
which type that is, `of`, and where it is, `url`::

    format = "0"
    type = "ref"

    [ref]
    of = "flow"   # or "flowverse", "env-driver", "harness-driver"
    url = "git+https://github.com/humanfia/flows#ralph_loop"

What a ref stands for is told by `of` alone, without fetching it; once it is fetched, its
`hmz.toml` has to say that type, and a ref reaching another ref is not followed.

A `url` is `git+<scheme>://<repository>[@<ref>][#<directory>]`, an `https://` URL of an
archive, or -- for a ref only -- a path on this machine.

An archive is a `.zip`, `.tar`, `.tar.gz`, `.tgz` or `.tar.xz` holding the `hmz.toml` at its
root or inside its one top-level directory. It is unpacked once per content into the cache,
`archives/<sha256>/`, and read from there: one holding a member that would land outside it,
a link, or more than a few GiB is refused rather than unpacked.

:func:`scan` searches a directory as a flowverse's `flows` and the local and user directories
of flows are searched: every directory holding an `hmz.toml`, and every archive holding one at
its root or in its one directory, is an entry, and nothing under an entry is looked at.
Nothing here imports a flow, and nothing but :func:`opened` writes anything.
"""

from __future__ import annotations

import errno
import hashlib
import keyword
import lzma
import posixpath
import re
import shutil
import stat
import tarfile
import tomllib
import uuid
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Annotated, Any, Literal, NamedTuple, cast
from urllib.parse import unquote, urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator

__all__ = [
    "AGENT_MIXINS",
    "ARCHIVES",
    "FILE",
    "FORMAT",
    "OF",
    "TYPES",
    "Backend",
    "Entry",
    "EnvBackend",
    "Flow",
    "Flowverse",
    "Found",
    "HarnessDriverManifest",
    "HarnessTable",
    "Manifest",
    "ManifestError",
    "Of",
    "Ref",
    "Said",
    "Skipped",
    "Source",
    "archived",
    "followed",
    "loads",
    "opened",
    "read",
    "scan",
    "source",
]

#: What a flow may be called: what a ref names it by after the colon, so nothing a ref
#: spells anything else with -- no `:`, `#`, `/`, `@` or whitespace.
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")

#: The file a flow or a flowverse is described by, at its root.
FILE = "hmz.toml"

#: The one format of it there is, as a string: `format = "0"`.
FORMAT = "0"

#: What an `hmz.toml` may say it is.
TYPES = ("flow", "flowverse", "env-driver", "harness-driver", "ref")

#: What a ref may stand for, as its `of` says: every type but `ref` itself.
type Of = Literal["flow", "flowverse", "env-driver", "harness-driver"]

#: The same, as a tuple of the names.
OF: tuple[Of, ...] = ("flow", "flowverse", "env-driver", "harness-driver")

#: The agent mixins of `hmz.flows` a harness may serve, by the name `agent-mixins` gives each:
#: `fork` is `ForkAgentMixin`, `ask-user-hook` is `AskUserHookAgentMixin`, and so on, each the
#: class's name in kebab case without `AgentMixin`. Which class each is, is
#: :data:`hmz.runtime.flowing.spi.AGENT_MIXINS`.
AGENT_MIXINS = (
    "fork-in-place",
    "fork",
    "blocking-pre-tool-use-hook",
    "goal-command",
    "loop-command",
    "steering",
    "permission-request-hook",
    "subagent-start-hook",
    "subagent-stop-hook",
    "ask-user-hook",
)

#: The archives a flow or a flowverse may come as, by the end of the file's name.
ARCHIVES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz")

#: What a flow may be called: what a ref names it by, and the directory it is installed into.
_ID = re.compile("[a-z][a-z0-9_-]*")

#: What an env backend may be called: what `-e <backend>@<runtime>/<path>` names it by.
_BACKEND = re.compile("[a-z][a-z0-9-]*")

#: What a harness may be called, and each name it also answers to: what `-a <role>=<id>/...`
#: names it by.
_HARNESS = re.compile("[a-z][a-z0-9-]*")

#: What a mixin an env backend can give is called, as a role's type names it.
_MIXIN = re.compile("[a-z][a-z0-9_-]*")

#: The schemes a git URL may be fetched over.
_GIT = frozenset({"https", "http", "ssh", "git", "file"})

#: The schemes an archive may be fetched over.
_WEB = frozenset({"https"})

#: The most files an archive may hold, and the most bytes they may come to unpacked: far
#: beyond any flow, and short of what fills a disk.
_MOST_MEMBERS = 100_000
_MOST_BYTES = 4 << 30

#: What reading an archive that is not one Humanize can read raises: a damaged one, and a
#: `.zip` member that is encrypted or compressed a way the standard library does not read.
_UNREADABLE = (
    tarfile.TarError,
    zipfile.BadZipFile,
    EOFError,
    RuntimeError,
    NotImplementedError,
    zlib.error,
    lzma.LZMAError,
)

#: What an archive may hold beside its one top-level directory without that counting: the
#: hidden files an archiver leaves, and the resource forks macOS adds to a `.zip`.
_LITTER = "__MACOSX"


class ManifestError(ValueError):
    """An `hmz.toml`, or what holds one, that cannot be read; the message says why, in a line."""


class Source(NamedTuple):
    """A `url` of an `hmz.toml`, read.

    Attributes:
      kind: `git` for a repository, `archive` for an archive on the web, `path` for a path
        on this machine.
      url: The repository as git fetches it, without its `git+`, its ref or its directory;
        the archive's URL; or the path as it was written.
      ref: The ref after the `@` of a repository, or None for its default branch -- and for
        anything that is not a repository.
      path: The directory of a repository after the `#`, "" for its root and for anything
        that is not a repository.
    """

    kind: Literal["git", "archive", "path"]
    url: str
    ref: str | None
    path: str

    def at(self, base: Path) -> Path:
        """Where a `path` source is, a relative one taken from a directory.

        Args:
          base: The directory a relative path is relative to: the one holding the
            `hmz.toml` that names it.

        Raises:
          ValueError: For a source that is not a path.
        """
        if self.kind != "path":
            raise ValueError(f"{self.url!r} is not a path")
        written = Path(self.url).expanduser()
        return written if written.is_absolute() else base / written


def source(said: str, *, local: bool = False) -> Source:
    """Reads a `url`.

    Args:
      said: The URL as written.
      local: Whether a path on this machine is one, as it is for a ref.

    Raises:
      ValueError: For anything that is none of what a `url` may be.
    """
    url = said.strip()
    if not url:
        raise ValueError("a url is empty")
    if url.startswith("git+"):
        return _git(url)
    scheme = urlsplit(url).scheme
    if scheme in _WEB:
        return _archive(url)
    if local and "://" not in url:
        return Source("path", url, None, "")
    shown = "git+<url>[@<ref>][#<dir>], an https:// archive" + (
        ", or a path" if local else ""
    )
    raise ValueError(f"{said!r} is not {shown}")


def _git(said: str) -> Source:
    """Reads `git+<scheme>://<repository>[@<ref>][#<directory>]`."""
    url, _, fragment = said.removeprefix("git+").partition("#")
    split = urlsplit(url)
    if split.scheme not in _GIT or not (split.netloc or split.scheme == "file"):
        raise ValueError(f"{said!r}: {url!r} is not a URL git can fetch")
    # A ref is told by an `@` in the last part of the path, so one before it is the path's.
    head, slash, last = split.path.rpartition("/")
    name, at, ref = last.partition("@")
    path = f"{head}{slash}{name}" if at else split.path
    if not path.strip("/"):
        raise ValueError(f"{said!r} names no repository")
    if at and not ref:
        raise ValueError(f"{said!r} has an @ with no ref after it")
    where = _inside(fragment.strip("/"), said)
    fetched = split._replace(path=path, fragment="").geturl()
    return Source("git", fetched, ref or None, "" if where == "." else where)


def _archive(said: str) -> Source:
    """Reads the URL of an archive on the web."""
    split = urlsplit(said)
    if not split.netloc:
        raise ValueError(f"{said!r} names no host")
    if split.fragment:
        raise ValueError(f"{said!r}: an archive's URL has no #")
    if not archived(Path(unquote(split.path))):
        raise ValueError(f"{said!r} is not an archive: {', '.join(ARCHIVES)}")
    return Source("archive", said, None, "")


def _inside(said: str, whole: str) -> str:
    """A relative directory, normalised, once it is known not to climb out of where it starts.

    Raises:
      ValueError: For an absolute one, or one with a `..` in it.
    """
    if "\\" in said:
        raise ValueError(f"{whole!r}: {said!r} is written with /, not \\")
    written = PurePosixPath(said)
    if written.is_absolute() or ".." in written.parts:
        raise ValueError(f"{whole!r}: {said!r} is not a directory inside the root")
    return posixpath.normpath(said) if said else "."


# ------------------------------------------------------------------------ the models


class _Manifest(BaseModel):
    """What every `hmz.toml` says: its format and what it is.

    Keys nobody here knows are let through unread, so that a file written for a later
    Humanize of the same format still reads in this one.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    format: Literal["0"]

    @model_validator(mode="before")
    @classmethod
    def _format(cls, value: Any) -> Any:
        """Refuses a format written as a number, saying how it is written instead."""
        said: object = value
        held = (
            cast("dict[str, object]", said).get("format")
            if isinstance(said, dict)
            else None
        )
        if held is not None and not isinstance(held, str):
            raise ValueError(
                f'format is the string "{FORMAT}" -- format = "{FORMAT}" -- not {held!r}'
            )
        return value


class Entry(BaseModel):
    """One entry point of a flow, as `[entries.<key>]` declares it.

    Attributes:
      function: `<module>:<attr>`: the module a dotted path from the flow's root, `__init__`
        for its own `__init__.py`, and the attribute a function decorated with `@flow`.
      name: What it is shown as, over the name `@flow` gives it; "" for that one.
      description: One line about it, over the one `@flow` gives it; "" for that one.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    function: str
    name: str = ""
    description: str = ""

    @field_validator("function")
    @classmethod
    def _function(cls, value: str) -> str:
        return _pointed(value, "<module>:<function>, as loop:ralph is")

    @property
    def module(self) -> str:
        """The module, as a dotted path from the flow's root."""
        return self.function.partition(":")[0]

    @property
    def attr(self) -> str:
        """The function's name in its module."""
        return self.function.partition(":")[2]


def _identifier(said: str) -> bool:
    return said.isidentifier() and not keyword.iskeyword(said)


def _pointed(value: str, shown: str) -> str:
    """`<module>:<attr>`, each part an identifier, as written without the blanks around it.

    Raises:
      ValueError: For anything else, saying it is not `shown`.
    """
    module, colon, attr = value.strip().partition(":")
    if not colon or not all(_identifier(one) for one in [*module.split("."), attr]):
        raise ValueError(f"{value!r} is not {shown}")
    return f"{module}:{attr}"


class _Located(_Manifest):
    """A flow or a flowverse: something with a name, and maybe a place it is published."""

    name: str
    description: str = ""
    url: str | None = None

    @field_validator("url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        source(value)
        return value.strip()

    @property
    def source(self) -> Source | None:
        """Where it is published, read; None where it says nowhere."""
        return source(self.url) if self.url is not None else None


class Flow(_Located):
    """A flow.

    Attributes:
      id: What it is called by: `[a-z][a-z0-9_-]*`, one in a flowverse.
      name: What it is shown as.
      description: One line about it.
      url: Where it is published, or None.
      entries: Its entry points by key, the `<key>` of `<id>:<key>`: at least one.
    """

    type: Literal["flow"]
    id: str
    entries: dict[str, Entry]

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID.fullmatch(value):
            raise ValueError(f"{value!r} is not a flow id: {_ID.pattern}")
        return value

    @field_validator("entries")
    @classmethod
    def _entries(cls, value: dict[str, Entry]) -> dict[str, Entry]:
        if not value:
            raise ValueError(
                "a flow declares at least one entry point, as [entries.main]"
            )
        for key in value:
            if not NAME.match(key):
                raise ValueError(
                    f"{key!r} is not an entry key: [A-Za-z0-9_][A-Za-z0-9_.-]*"
                )
        return value


class Flowverse(_Located):
    """A flowverse.

    Attributes:
      name: What it is shown as.
      description: One line about it.
      url: Where it is published, or None.
      flows: The directory under its root its flows are searched in, relative and inside
        it: `.` for the root itself.
    """

    type: Literal["flowverse"]
    flows: str

    @field_validator("flows")
    @classmethod
    def _flows(cls, value: str) -> str:
        return _inside(value.strip(), value)

    def under(self, root: Path) -> Path:
        """The directory its flows are searched in, for a flowverse whose root is `root`."""
        return root / self.flows


class Backend(BaseModel):
    """What an env driver's `[driver]` says it is and can do.

    Attributes:
      object: `<module>:<attr>`, the module a dotted path from the driver's root and the
        attribute the object implementing :class:`hmz.envbackends.EnvBackend`.
      env_mixins: The env mixins -- `image`, `gpu` -- an env of it can be granted, as
        `env-mixins` lists them.
      pool: What an env pool of it is: `accelerated` for one handing out GPUs, `compute` for
        one handing out CPUs and memory, `none` for no pool at all.
      here_default: Whether a role nothing names an env for may be opened by it, as
        `here-default` says.
      address: What `-e <id>@[<address>]/...` may hold between its brackets for a machine
        nobody saved a runtime for, as a regular expression the whole of it must match;
        None for a driver that reaches none but those saved.
    """

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    object: str
    env_mixins: tuple[str, ...] = Field(default=(), alias="env-mixins")
    pool: Literal["accelerated", "compute", "none"] = "none"
    here_default: bool = Field(default=False, alias="here-default")
    address: str | None = None

    @field_validator("object")
    @classmethod
    def _object(cls, value: str) -> str:
        return _pointed(value, "<module>:<object>, as docker_backend:DockerBackend is")

    @field_validator("address")
    @classmethod
    def _address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            re.compile(value)
        except re.error as why:
            raise ValueError(f"{value!r} is no regular expression: {why}") from None
        return value

    @field_validator("env_mixins")
    @classmethod
    def _mixins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for one in value:
            if not _MIXIN.fullmatch(one):
                raise ValueError(f"{one!r} is not an env mixin: {_MIXIN.pattern}")
        if len(set(value)) != len(value):
            raise ValueError("env-mixins names a mixin twice")
        return value

    @property
    def module(self) -> str:
        """The module, as a dotted path from the driver's root."""
        return self.object.partition(":")[0]

    @property
    def attr(self) -> str:
        """The object's name in its module."""
        return self.object.partition(":")[2]


class EnvBackend(_Located):
    """An env driver.

    Attributes:
      id: What it is called by: `[a-z][a-z0-9-]*`, the driver of `-e <id>@<runtime>/...`.
      name: What it is shown as.
      description: One line about it.
      url: Where it is published, or None.
      driver: Its `[driver]`.
      dependencies: The PEP 508 requirements installed beside it, each as written.
      requires_python: The PEP 440 versions of Python it runs on, as `requires-python`
        says them, or None for any.
    """

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    type: Literal["env-driver"]
    id: str
    driver: Backend
    dependencies: tuple[str, ...] = ()
    requires_python: str | None = Field(default=None, alias="requires-python")

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _BACKEND.fullmatch(value):
            raise ValueError(f"{value!r} is not an env backend id: {_BACKEND.pattern}")
        return value

    @field_validator("dependencies")
    @classmethod
    def _dependencies(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        from packaging.requirements import InvalidRequirement, Requirement

        held: list[str] = []
        for one in value:
            try:
                Requirement(one)
            except InvalidRequirement as why:
                raise ValueError(f"{one!r} is no PEP 508 requirement: {why}") from None
            held.append(one.strip())
        return tuple(held)

    @field_validator("requires_python")
    @classmethod
    def _python(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from packaging.specifiers import InvalidSpecifier, SpecifierSet

        try:
            SpecifierSet(value)
        except InvalidSpecifier:
            raise ValueError(
                f"{value!r} is no PEP 440 version specifier, as >=3.12 is"
            ) from None
        return value.strip()

    def runs_on(self, version: str) -> bool:
        """Whether it runs on this version of Python, as `requires-python` says."""
        if self.requires_python is None:
            return True
        from packaging.specifiers import SpecifierSet

        return SpecifierSet(self.requires_python).contains(version, prereleases=True)


class _Packaged(_Located):
    """A package of code Humanize imports: what it depends on, and the Pythons it runs on."""

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    dependencies: tuple[str, ...] = ()
    requires_python: str | None = Field(default=None, alias="requires-python")

    @field_validator("dependencies")
    @classmethod
    def _dependencies(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        from packaging.requirements import InvalidRequirement, Requirement

        held: list[str] = []
        for one in value:
            try:
                Requirement(one)
            except InvalidRequirement as why:
                raise ValueError(f"{one!r} is no PEP 508 requirement: {why}") from None
            held.append(one.strip())
        return tuple(held)

    @field_validator("requires_python")
    @classmethod
    def _python(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from packaging.specifiers import InvalidSpecifier, SpecifierSet

        try:
            SpecifierSet(value)
        except InvalidSpecifier:
            raise ValueError(
                f"{value!r} is no PEP 440 version specifier, as >=3.12 is"
            ) from None
        return value.strip()

    def runs_on(self, version: str) -> bool:
        """Whether it runs on this version of Python, as `requires-python` says."""
        if self.requires_python is None:
            return True
        from packaging.specifiers import SpecifierSet

        return SpecifierSet(self.requires_python).contains(version, prereleases=True)


class HarnessTable(BaseModel):
    """What a harness's `[driver]` says it is and serves.

    Attributes:
      object: `<module>:<attr>`, the module a dotted path from the harness's root -- or from
        Humanize's own, for one of Humanize's -- and the attribute the object implementing
        :class:`hmz.harnessdrivers.HarnessDriver`: an instance, or a class made with no arguments.
      aliases: The other names `-a` may call it by, besides its id.
      agent_mixins: The agent mixins of `hmz.flows` its agents serve, as `agent-mixins` names
        them from :data:`AGENT_MIXINS`.
      reflective: The modes of a reflective tool it takes: `mcp` for the flow's tools handed
        over as MCP servers or functions, `cli` for programs on a shell it has.
      environment: Whether its turns work in an environment: False for a harness that starts
        no program and works nowhere -- a model called from Humanize's own process -- whose
        turns are given no `env`.
    """

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    object: str
    aliases: tuple[str, ...] = ()
    agent_mixins: tuple[str, ...] = Field(default=(), alias="agent-mixins")
    reflective: tuple[Literal["cli", "mcp"], ...] = ("cli", "mcp")
    environment: bool = True

    @model_validator(mode="before")
    @classmethod
    def _shell(cls, value: Any) -> Any:
        """Takes `mcp` alone by default for a driver working nowhere, which has no shell."""
        said: object = value
        if (
            isinstance(said, dict)
            and cast("dict[str, object]", said).get("environment") is False
            and "reflective" not in said
        ):
            return {**cast("dict[str, object]", said), "reflective": ("mcp",)}
        return value

    @model_validator(mode="after")
    def _nowhere(self) -> HarnessTable:
        if not self.environment and "cli" in self.reflective:
            raise ValueError(
                "reflective names cli, and a driver with environment = false has no shell"
            )
        return self

    @field_validator("object")
    @classmethod
    def _object(cls, value: str) -> str:
        return _pointed(value, "<module>:<object>, as claude_harness:Claude is")

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for one in value:
            if not _HARNESS.fullmatch(one):
                raise ValueError(f"{one!r} is not a harness alias: {_HARNESS.pattern}")
        if len(set(value)) != len(value):
            raise ValueError("aliases names one name twice")
        return value

    @field_validator("agent_mixins")
    @classmethod
    def _mixins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for one in value:
            if one not in AGENT_MIXINS:
                raise ValueError(
                    f"{one!r} is not an agent mixin: one of {', '.join(AGENT_MIXINS)}"
                )
        if len(set(value)) != len(value):
            raise ValueError("agent-mixins names a mixin twice")
        return value

    @field_validator("reflective")
    @classmethod
    def _reflective(
        cls, value: tuple[Literal["cli", "mcp"], ...]
    ) -> tuple[Literal["cli", "mcp"], ...]:
        if len(set(value)) != len(value):
            raise ValueError("reflective names a mode twice")
        return value

    @property
    def module(self) -> str:
        """The module, as a dotted path from the harness's root."""
        return self.object.partition(":")[0]

    @property
    def attr(self) -> str:
        """The object's name in its module."""
        return self.object.partition(":")[2]


class HarnessDriverManifest(_Packaged):
    """A harness: what drives one coding agent CLI.

    Attributes:
      id: What it is called by: `[a-z][a-z0-9-]*`, the harness of `-a <role>=<id>/...`.
      name: What it is shown as: the product's own name, `Claude Code`.
      description: One line about it.
      url: Where it is published, or None.
      driver: Its `[driver]`.
      dependencies: The PEP 508 requirements installed beside it, each as written.
      requires_python: The PEP 440 versions of Python it runs on, or None for any.
    """

    type: Literal["harness-driver"]
    id: str
    driver: HarnessTable

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _HARNESS.fullmatch(value):
            raise ValueError(f"{value!r} is not a harness id: {_HARNESS.pattern}")
        return value

    @model_validator(mode="after")
    def _named_once(self) -> HarnessDriverManifest:
        if self.id in self.driver.aliases:
            raise ValueError(f"aliases names {self.id}, which is its id already")
        return self

    @property
    def names(self) -> tuple[str, ...]:
        """Every name `-a` may call it by: its id, then its aliases."""
        return (self.id, *self.driver.aliases)


class Target(BaseModel):
    """What a ref's `[ref]` says: what it stands for, and where that is.

    Attributes:
      of: The type of what it stands for: one of :data:`OF`.
      url: Where it is.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    of: Of
    url: str

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        source(value, local=True)
        return value.strip()


class Ref(_Manifest):
    """A flow, a flowverse, an env driver or a harness driver that is somewhere else.

    Attributes:
      ref: Its `[ref]`.
    """

    type: Literal["ref"]
    ref: Target

    @property
    def of(self) -> Of:
        """The type of what it stands for."""
        return self.ref.of

    @property
    def url(self) -> str:
        """Where what it stands for is, as written."""
        return self.ref.url

    @property
    def source(self) -> Source:
        """Where what it stands for is, read."""
        return source(self.ref.url, local=True)


#: Everything an `hmz.toml` may say it is.
type Said = Flow | Flowverse | EnvBackend | HarnessDriverManifest | Ref

#: What an `hmz.toml` says, told apart by its `type`.
Manifest = Annotated[
    Flow | Flowverse | EnvBackend | HarnessDriverManifest | Ref,
    Field(discriminator="type"),
]

_MANIFEST: TypeAdapter[Flow | Flowverse | EnvBackend | HarnessDriverManifest | Ref] = (
    TypeAdapter(Manifest)
)


def followed(of: Of, said: Said, where: str) -> Said:
    """What a ref reaches, once it is known to be of the type the ref says.

    Args:
      of: What the ref says it stands for, its `of`.
      said: What the `hmz.toml` it reached says.
      where: What it reached, as an error names it.

    Raises:
      ManifestError: For another ref -- a ref is followed once, never on to another -- and
        for anything not of the type `of` says.
    """
    if isinstance(said, Ref):
        raise ManifestError(
            f"{where} is a ref to a {said.of} itself; a ref is followed once, "
            "never on to another"
        )
    if said.type != of:
        raise ManifestError(f"{where} is a {said.type}, not the {of} its ref says")
    return said


# ------------------------------------------------------------------------ reading


def loads(text: str) -> Said:
    """Reads what an `hmz.toml` says.

    Raises:
      ManifestError: For text that is not TOML, or that is not an `hmz.toml` this Humanize
        reads.
    """
    try:
        said = tomllib.loads(text)
    except tomllib.TOMLDecodeError as why:
        raise ManifestError(f"{FILE} is not TOML: {why}") from None
    kind = said.get("type")
    if kind not in TYPES:
        raise ManifestError(
            f"{FILE} says type = {kind!r}; it is one of {', '.join(TYPES)}"
            if kind is not None
            else f"{FILE} says no type; it is one of {', '.join(TYPES)}"
        )
    try:
        return _MANIFEST.validate_python(said)
    except ValidationError as why:
        raise ManifestError(f"{FILE} ({kind}): {_errors(why)}") from None


def _errors(why: ValidationError) -> str:
    """Pydantic's errors, each where it is and what is wrong, in one line."""
    said: list[str] = []
    for one in why.errors(include_url=False):
        # The first part of where is the type the union picked, which the line already says.
        where = ".".join(str(part) for part in one["loc"][1:])
        message = one["msg"].removeprefix("Value error, ")
        said.append(f"{where}: {message}" if where else message)
    return "; ".join(said)


def read(root: Path) -> Said:
    """Reads the `hmz.toml` at a directory's root.

    Raises:
      ManifestError: If it has none, or one that cannot be read.
    """
    held = root / FILE
    try:
        text = held.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ManifestError(f"{root} has no {FILE}") from None
    except UnicodeDecodeError:
        raise ManifestError(f"{held} is not UTF-8") from None
    except OSError as why:
        raise ManifestError(
            f"{held} could not be read: {why.strerror or why}"
        ) from None
    return loads(text)


# ------------------------------------------------------------------------ archives


def archived(path: Path) -> bool:
    """Whether a file is named as one of the :data:`ARCHIVES`."""
    return path.name.lower().endswith(ARCHIVES)


def opened(path: Path) -> Path:
    """The directory holding the `hmz.toml` of a directory or an archive.

    A directory is itself, whatever it holds: reading it says what it lacks. An archive is
    unpacked into the cache by the SHA-256 of what is in it -- once: a second open of the same
    content finds it unpacked -- by unpacking it beside that place and renaming it into
    place, so that two processes opening one archive never leave half of one there. Its
    `hmz.toml` is at the root of what it holds, or inside the one directory it holds.

    Raises:
      ManifestError: For what is neither, an archive that cannot be read or is not a plain
        tree of files of a sensible size, and one with no `hmz.toml` where it is looked for.
    """
    if path.is_dir():
        return path
    if not path.is_file() or not archived(path):
        raise ManifestError(
            f"{path} is neither a directory nor an archive: {', '.join(ARCHIVES)}"
        )
    from hmz import cache

    kept = cache() / "archives"
    try:
        at = kept / _digest(path)
        if not at.is_dir():
            kept.mkdir(parents=True, exist_ok=True)
            beside = kept / f".{uuid.uuid4().hex}"
            try:
                beside.mkdir()
                _unpack(path, beside)
                try:
                    beside.rename(at)
                except OSError as late:
                    # Another process renamed its copy into place since the look above, and
                    # that one is this one's to use.
                    if (
                        late.errno not in (errno.ENOTEMPTY, errno.EEXIST)
                        or not at.is_dir()
                    ):
                        raise
            finally:
                shutil.rmtree(beside, ignore_errors=True)
    except OSError as why:
        raise ManifestError(
            f"{path} could not be unpacked: {why.strerror or why}"
        ) from None
    if (at / FILE).is_file():
        return at
    tops = [one for one in at.iterdir() if not _litter(one.name)]
    if len(tops) == 1 and (tops[0] / FILE).is_file():
        return tops[0]
    raise ManifestError(f"{path} holds no {FILE} at its root or in its one directory")


def _digest(path: Path) -> str:
    hashed = hashlib.sha256()
    with path.open("rb") as reading:
        for chunk in iter(lambda: reading.read(1 << 20), b""):
            hashed.update(chunk)
    return hashed.hexdigest()


def _unpack(path: Path, into: Path) -> None:
    """Unpacks an archive into an empty directory.

    Raises:
      ManifestError: For one that cannot be read, or that :func:`_check` refuses.
    """
    try:
        if path.name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as reading:
                _check(path, [_zipped(one) for one in reading.infolist()])
                # Every member was looked at above: none absolute, none climbing out.
                reading.extractall(into)  # noqa: S202
        else:
            with tarfile.open(path, "r:*") as reading:
                members = reading.getmembers()
                _check(path, [_tarred(one) for one in members])
                reading.extractall(into, members=members, filter="data")
    except _UNREADABLE as why:
        raise ManifestError(
            f"{path} is not an archive Humanize can read: {why}"
        ) from None


class _Member(NamedTuple):
    """What is looked at of one member of an archive before anything of it is unpacked."""

    name: str
    link: bool
    folder: bool
    size: int


def _zipped(one: zipfile.ZipInfo) -> _Member:
    return _Member(
        one.filename, stat.S_ISLNK(one.external_attr >> 16), one.is_dir(), one.file_size
    )


def _tarred(one: tarfile.TarInfo) -> _Member:
    return _Member(one.name, one.issym() or one.islnk(), one.isdir(), one.size)


def _check(path: Path, members: list[_Member]) -> None:
    """Refuses an archive that is not a plain tree of files of a sensible size.

    A member that is absolute or climbs out, a link, two files of one name -- of which a
    search would read one and unpacking leave the other -- and more members or bytes than
    :data:`_MOST_MEMBERS` and :data:`_MOST_BYTES`.

    Raises:
      ManifestError: Saying which.
    """
    if len(members) > _MOST_MEMBERS:
        raise ManifestError(f"{path} holds more than {_MOST_MEMBERS} files")
    files: set[str] = set()
    total = 0
    for one in members:
        name = one.name.replace("\\", "/")
        parts = PurePosixPath(name).parts
        if name.startswith("/") or ".." in parts or (parts and ":" in parts[0]):
            raise ManifestError(f"{path} holds {one.name!r}, which is outside it")
        if one.link:
            raise ManifestError(f"{path} holds a link, {one.name}")
        if not one.folder:
            held = _clean(name)
            if held in files:
                raise ManifestError(f"{path} holds {one.name!r} twice")
            files.add(held)
        total += one.size
    if total > _MOST_BYTES:
        raise ManifestError(f"{path} holds more than {_MOST_BYTES >> 20} MiB unpacked")


def _clean(name: str) -> str:
    """A member's name as a path relative to the archive's root."""
    return posixpath.normpath(name.removeprefix("./"))


def _root(names: Collection[str]) -> str | None:
    """Where in an archive its `hmz.toml` is: "" for its root, a directory, or None for nowhere.

    Args:
      names: What it holds, each relative to its root.
    """
    clean = {_clean(one) for one in names if one.strip("./")}
    if FILE in clean:
        return ""
    tops = {one.split("/", 1)[0] for one in clean}
    tops = {one for one in tops if not _litter(one)}
    if len(tops) != 1:
        return None
    (top,) = tops
    return top if f"{top}/{FILE}" in clean else None


def _litter(name: str) -> bool:
    """Whether what is at an archive's root is something an archiver left there."""
    return name.startswith(".") or name == _LITTER


def _peek(path: Path) -> str | None:
    """The `hmz.toml` an archive holds, unread past that, or None where it holds none.

    Where :func:`opened` would find one: at its root, or in the one directory it holds.

    Raises:
      ManifestError: For an archive that cannot be read, or that :func:`_check` refuses.
    """
    try:
        if path.name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as reading:
                infos = reading.infolist()
                _check(path, [_zipped(one) for one in infos])
                info = _held(infos, [one.filename for one in infos])
                said = reading.read(info) if info is not None else None
        else:
            with tarfile.open(path, "r:*") as reading:
                members = reading.getmembers()
                _check(path, [_tarred(one) for one in members])
                member = _held(members, [one.name for one in members])
                handle = (
                    reading.extractfile(member)
                    if member is not None and member.isfile()
                    else None
                )
                said = handle.read() if handle is not None else None
    except (*_UNREADABLE, OSError) as why:
        raise ManifestError(
            f"{path} is not an archive Humanize can read: {why}"
        ) from None
    if said is None:
        return None
    try:
        return said.decode()
    except UnicodeDecodeError:
        raise ManifestError(f"{path}: its {FILE} is not UTF-8") from None


def _held[T](members: list[T], names: list[str]) -> T | None:
    """The member of an archive that is its `hmz.toml`, or None where it holds none."""
    top = _root(names)
    if top is None:
        return None
    wanted = f"{top}/{FILE}" if top else FILE
    return next(
        (
            one
            for one, name in zip(members, names, strict=True)
            if _clean(name) == wanted
        ),
        None,
    )


# ------------------------------------------------------------------------ searching


class Found(NamedTuple):
    """An entry a search found.

    Attributes:
      at: The directory holding its `hmz.toml`, or the archive holding one -- which
        :func:`opened` opens.
      manifest: What its `hmz.toml` says.
    """

    at: Path
    manifest: Said


class Skipped(NamedTuple):
    """An entry a search found and passed over, and why.

    Attributes:
      at: The directory or the archive.
      why: What was wrong with it, in a line.
    """

    at: Path
    why: str


def scan(
    root: Path, allowed: Collection[str], refs: Collection[str] = ()
) -> tuple[list[Found], list[Skipped]]:
    """Every entry under a directory, and every one that could not be taken.

    Searched depth first in the order of names: a directory holding an `hmz.toml`, or an
    archive holding one at its root or in its one directory, is an entry, and what is under it
    is not searched. A name starting with `.` or `_` is passed over, an entry reached twice
    through links is found once, and a link leading out of `root` is followed only to an
    entry. `root` itself is not an entry whatever it holds.

    Args:
      root: The directory; one that is not there holds nothing.
      allowed: The types an entry may be, from :data:`TYPES` but `ref`.
      refs: The types a `ref` entry may stand for, from :data:`OF`: none, and no ref is.

    Returns:
      The entries, and those whose `hmz.toml` could not be read or is of a type not allowed.
    """
    found: list[Found] = []
    skipped: list[Skipped] = []
    for at, text, broken in _walk(root, root.resolve(), set()):
        if broken is not None:
            skipped.append(Skipped(at, broken))
            continue
        try:
            said = read(at) if text is None else loads(text)
        except ManifestError as why:
            skipped.append(Skipped(at, str(why)))
            continue
        if not (said.of in refs if isinstance(said, Ref) else said.type in allowed):
            what = f"ref to {_a(said.of)}" if isinstance(said, Ref) else said.type
            taken = [*sorted(allowed), *(f"a ref to {_a(one)}" for one in sorted(refs))]
            skipped.append(
                Skipped(at, f"{_a(what)} is not taken here, only {', '.join(taken)}")
            )
            continue
        found.append(Found(at, said))
    return found, skipped


def _a(said: str) -> str:
    """A type, or what is said of one, with its article: `a flow`, `an env-driver`."""
    return f"an {said}" if said[:1] in "aeiou" else f"a {said}"


def _walk(
    at: Path, root: Path, seen: set[Path]
) -> Iterator[tuple[Path, str | None, str | None]]:
    """Every entry under a directory: where it is, an archive's `hmz.toml`, and why not.

    A directory comes with neither, its `hmz.toml` being read off the disk; an archive with
    the `hmz.toml` it holds, or with why it could not be read. Each is yielded once however
    many links lead to it, and a directory that is no entry is searched only where it is
    under `root`, the search's own resolved, rather than wherever a link leads.
    """
    try:
        children = sorted(at.iterdir())
    except OSError:
        return
    for child in children:
        if child.name.startswith((".", "_")):
            continue
        try:
            real = child.resolve()
        except OSError:
            continue
        if real in seen:
            continue
        try:
            folder, held, plain = (
                child.is_dir(),
                (child / FILE).is_file(),
                child.is_file(),
            )
        except OSError:
            # One that cannot be looked at, which is no reason the rest cannot be.
            continue
        if folder:
            if held:
                seen.add(real)
                yield child, None, None
            elif real.is_relative_to(root):
                seen.add(real)
                yield from _walk(child, root, seen)
        elif plain and archived(child):
            seen.add(real)
            try:
                text = _peek(child)
            except ManifestError as why:
                yield child, None, str(why)
                continue
            if text is not None:
                yield child, text, None
