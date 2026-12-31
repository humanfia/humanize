"""DeepSeek Harness's skills: the stock provider as its user configured it, and what it lists.

:func:`configuration` reads the stock DSH skill provider's static user configuration, without
loading plugins; :func:`listed` is what the driver answers for
:class:`~hmz.harnessdrivers.CanListSkills`, the skills the harness would load in a directory,
found where and as its runtime finds them.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, cast

import yaml

from hmz.harnessdrivers._shared.yamlcore import CoreLoader
from hmz.harnessdrivers.engine import SKILLS, Skill, shortened_skill

__all__ = ["configuration", "listed"]

_ID = "skill-filesystem"
_PACKAGE = "@deepseek-ai/dsh-skill-filesystem"
_STRINGS = {"providerName", "dshHome", "agentsHome", "bundledSkillDir"}
_BOOLEANS = {
    "includeDefaultRoots",
    "watch",
    "watchUsePolling",
    "watchFollowSymlinks",
}
_NUMBERS = {"watchStabilityThresholdMs", "watchPollIntervalMs", "watchMaxProjects"}


class _Expression:
    """A runtime expression, deliberately never evaluated by a configuration reader."""


class _PatchLoader(CoreLoader):
    """Keep unrelated plugin expressions opaque while reading the skill row."""


_PatchLoader.add_constructor(
    "tag:yaml.org,2002:js", lambda _loader, _node: _Expression()
)


def configuration(home: Path) -> dict[str, Any] | None:
    """Read the stock provider after the SDK-profile and home user patch layers.

    Cordis overrides replace a row's entire config, and a patch's optional name is an
    assertion, not a rename. No other plugin or credential configuration is returned or
    executed. Relative paths remain relative to the runtime's working directory.

    Args:
      home: The user's original DSH home, before session storage redirects it.

    Returns:
      The static provider configuration, empty for the package defaults, or None where
      the user disabled the provider.

    Raises:
      ValueError: A patch is unreadable or invalid, or the skill row uses dynamic expressions,
        insertion, context overrides or other configuration this reader cannot preserve.
        Such a row must never silently become a provider with default roots enabled.
    """
    row: dict[str, Any] = {}
    for path in (
        home / "profiles" / "sdk" / "cordis.patch.yml",
        home / "cordis.patch.yml",
    ):
        for patch in _patches(path):
            if "insert" in patch:
                if patch.get("id") == _ID or _contains_provider(patch["insert"]):
                    raise ValueError(
                        f"unsupported dsh skill provider insertion in {path}"
                    )
                continue
            if isinstance(patch.get("id"), (dict, list, _Expression)):
                raise ValueError(  # noqa: TRY004 -- all configuration failures share one API
                    f"dynamic dsh patch id cannot be inspected in {path}"
                )
            if patch.get("id") != _ID:
                continue
            name = patch.get("name")
            if name and name != _PACKAGE:
                if isinstance(name, str):
                    continue
                raise ValueError(f"dynamic dsh skill provider name in {path}")
            row.update(
                {
                    key: value
                    for key, value in patch.items()
                    if key not in {"id", "name"}
                }
            )
    if set(row) - {"config", "disabled", "group"}:
        raise ValueError("unsupported dsh skill provider row options")
    for key in ("disabled", "group"):
        if row.get(key) is not None and not isinstance(row[key], bool):
            raise ValueError(f"dsh skill provider {key} must be a static boolean")
    if row.get("group"):
        raise ValueError("unsupported dsh skill provider group override")
    if row.get("disabled"):
        return None
    value = row.get("config", {})
    if not isinstance(value, dict) or "__jsExpr" in value:
        raise ValueError("dsh skill provider config must be a static mapping")
    config = cast("dict[str, Any]", value)
    for key, value in config.items():
        valid = (
            (key in _STRINGS and isinstance(value, str))
            or (key in _BOOLEANS and isinstance(value, bool))
            or (
                key in _NUMBERS
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
            )
            or (
                key == "customSkillDirs"
                and isinstance(value, list)
                and all(isinstance(item, str) for item in cast("list[Any]", value))
            )
        )
        if not valid:
            raise ValueError(
                f"unsupported or dynamic dsh skill provider setting {key!r}"
            )
    return config


def _patches(path: Path) -> list[dict[str, Any]]:
    """Read one native patch list; absent layers are empty, broken layers are errors."""
    try:
        source = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError) as why:
        raise ValueError(f"cannot read dsh skill configuration in {path}") from why
    try:
        parsed: Any = yaml.load(source, Loader=_PatchLoader)  # noqa: S506 -- SafeLoader subclass
    except (yaml.YAMLError, ValueError):
        raise ValueError(f"invalid dsh skill configuration in {path}") from None
    if not isinstance(parsed, list) or any(
        not isinstance(item, dict) for item in cast("list[Any]", parsed)
    ):
        raise ValueError(f"dsh patch must be a list of mappings in {path}")
    return cast("list[dict[str, Any]]", parsed)


def _contains_provider(value: Any) -> bool:
    """Whether an insertion contains a skill provider or overrides its stock identity."""
    if isinstance(value, list):
        return any(_contains_provider(item) for item in cast("list[Any]", value))
    if isinstance(value, dict):
        row = cast("dict[str, Any]", value)
        return (
            row.get("id") == _ID
            or row.get("name") == _PACKAGE
            or (bool(row.get("group")) and _contains_provider(row.get("config")))
        )
    return False


#: What DeepSeek Harness takes a skill's name to be: kebab case, as `@deepseek-ai/dsh-skill`
#: checks it. A file naming anything else, or nothing, is one it passes over.
_KEBAB = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

#: The front matter that says who may invoke a DeepSeek Harness skill, and the older
#: spellings of it that it refuses, passing the file over: each must be a boolean, `0` or `1`,
#: or `true`, `yes`, `on`, `false`, `no` or `off` in any case.
_INVOKED = ("disable-model-invocation", "user-invocable")
_OLDER = frozenset({"disableModelInvocation", "modelInvocable", "userInvocable"})
_FLAGS = frozenset({"1", "0", "true", "yes", "on", "false", "no", "off"})

#: What DSH calls the file a skill directory holds.
_CARD = "SKILL.md"

#: What front matter is fenced with.
_FENCE = "---"


def listed(where: Path) -> list[Skill]:
    """The skills DeepSeek Harness would load here, as its runtime finds them.

    Read off `@deepseek-ai/dsh-skill-filesystem` as the SDK's runtime bundles it, rather than
    off a profile's globs, since it finds them its own way: from the project's root -- the
    nearest directory up from here holding a `.git`, or here where none does -- and in the
    order it prefers them, the project's `.dsh` and `.agents` before the home's and then
    `$DSH_AGENTS_HOME`'s. Each root holds a skill as `<name>/SKILL.md` or as `<name>.md`, and
    a file it cannot read a kebab-case name and a description out of is one it passes over.

    Args:
      where: The directory a session would work in.

    Returns:
      One entry per name, the project's first, as the harness would list them.
    """
    project = next(
        (one for one in (where, *where.parents) if (one / ".git").exists()), where
    )
    home = _home(None, "DSH_HOME", "~/.dsh", Path.cwd())
    try:
        configured = configuration(home)
    except ValueError:
        # A catalog cannot evaluate runtime expressions. Report no inferred skills rather
        # than enabling default roots the user may have disabled or breaking the picker.
        return []
    if configured is None:
        return []
    defaults = configured.get("includeDefaultRoots", True)
    roots: list[tuple[Path, str, bool]] = []
    if defaults:
        roots.extend(
            (project / one / SKILLS, "this project", False)
            for one in (".dsh", ".agents")
        )
    roots.extend(
        (where / one, "yours", False) for one in configured.get("customSkillDirs", [])
    )
    if defaults:
        roots.extend(
            (
                (
                    _home(configured.get("dshHome"), "DSH_HOME", str(home), where)
                    / SKILLS,
                    "yours",
                    True,
                ),
                (
                    _home(
                        configured.get("agentsHome"),
                        "DSH_AGENTS_HOME",
                        "~/.agents",
                        where,
                    )
                    / SKILLS,
                    "yours",
                    False,
                ),
            )
        )
    bundled = configured.get("bundledSkillDir")
    if bundled is None and defaults:
        bundled = os.environ.get("DSH_BUNDLED_SKILL_DIR")
    if bundled is not None:
        roots.append((where / bundled, "bundled", False))
    found: dict[str, Skill] = {}
    # Each with whether it passes over `.system`, where the harness keeps skills of its own --
    # which its home's root does, and no other, wherever else that root happens to be.
    for root, whose, system in roots:
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        local: dict[str, Skill] = {}
        for entry in entries:
            if system and entry.name == ".system":
                continue
            card = entry / _CARD if entry.is_dir() else entry
            if card.suffix != ".md" or not card.is_file():
                continue
            skill = _native(card, whose)
            if skill is not None:
                if skill.name in local:
                    # DSH breaks this tie with Node's locale-dependent collation. Do not
                    # attribute one definition's description to a different winning body.
                    skill = Skill(
                        name=skill.name,
                        about="Multiple definitions in this directory; DSH selects one.",
                        whose=whose,
                    )
                local[skill.name] = skill
        for name, skill in local.items():
            found.setdefault(name, skill)
    return list(found.values())


def _home(value: str | None, key: str, default: str, where: Path) -> Path:
    """Resolve a DSH home override without expanding another user's tilde name."""
    given = value
    if given is None:
        given = os.environ.get(key)
        if given is None or not given.strip():
            given = default
    if given == "~":
        return Path.home()
    if given.startswith(("~/", "~\\")):
        return Path.home() / given[2:]
    return where / given


def _native(path: Path, whose: str) -> Skill | None:
    """One skill file, read as DeepSeek Harness reads it, or None where it passes it over.

    Its front matter is everything between a first line of `---` and the next line that is
    `---` and nothing else, and must be a mapping whose `name` is a kebab-case string and
    whose `description` is a string with anything in it -- the whole of what the harness
    asks of one, of any length. Read whole, as the harness reads it, rather than its head.

    Args:
      path: The file.
      whose: Where it came from.

    Returns:
      The skill, or None for a file the harness would not list.
    """
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeError):
        return None
    fenced = [one.removesuffix("\r") == _FENCE for one in lines]
    if not fenced[0] or True not in fenced[1:]:
        return None
    try:
        front: Any = yaml.load(
            "\n".join(lines[1 : fenced.index(True, 1)]),
            Loader=CoreLoader,  # noqa: S506 -- SafeLoader with different scalar rules
        )
    except (yaml.YAMLError, ValueError):
        return None
    said = cast("dict[str, Any]", front) if isinstance(front, dict) else {}
    name, about = said.get("name"), said.get("description")
    if not isinstance(name, str) or _KEBAB.fullmatch(name) is None:
        return None
    if not isinstance(about, str) or not about:
        return None
    # And who may invoke it, said in the words it reads and in no others.
    if _OLDER & said.keys() or any(
        not _flag(said[key]) for key in _INVOKED if key in said
    ):
        return None
    return Skill(name=name, about=shortened_skill(about), whose=whose)


def _flag(value: object) -> bool:
    """Whether DeepSeek Harness reads a value of its front matter as a boolean."""
    if isinstance(value, (bool, int, float)):
        return value in (0, 1)
    return isinstance(value, str) and value.lower() in _FLAGS
