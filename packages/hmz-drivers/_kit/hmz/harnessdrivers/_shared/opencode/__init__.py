"""opencode, as its own driver and its fork mimocode's both drive it.

The agent running a turn (:mod:`.opencode_agent`), the readers of the database both keep their
sessions in (:mod:`.opencode_rows`, :mod:`.opencode_listed`), how either is asked which models
it runs (:mod:`.opencode_models`), and the efforts and the project files the two have alike.
"""

from __future__ import annotations

from hmz.harnessdrivers import Launcher

__all__ = ["DATABASE", "KEYS", "VARIANTS", "opencoded"]

#: What the database is called under opencode's share directory: the one name every turn is
#: told to keep its session in (`OpencodeSession.database`), whatever channel the build is of.
DATABASE = "opencode.db"

#: What opencode and mimocode call a reasoning effort: a variant of the model, given as
#: `--variant`, and model-specific -- each model's own are in its catalogue entry, from
#: models.dev or the config, and `models --verbose` lists them (`read_models` in
#: :mod:`.opencode_models`, which narrows a model to these). This is every one the models
#: they front take, hardest first: `max` on the Anthropic-shaped ones, `none` on the OpenAI-
#: shaped ones that can be told not to think (opencode 1.19.6, mimocode 0.1.18). A model with
#: no variant of that name takes the flag and ignores it.
VARIANTS = ("max", "xhigh", "high", "medium", "low", "minimal", "none")

#: What an opencode project starts or loads, under either of its names for its config: the MCP
#: servers it spawns, the npm plugins and the providers' packages it installs and imports, the
#: commands that print a token, and the shell it runs commands with. Its formatters and its
#: language servers whole: naming any turns on every one the CLI knows, which it installs beside
#: its own state, where they stay on its machine, and which load the project's code there. Said
#: as opencode 1 says them (1.19.6) and as opencode 2 does (2.6.6), either of which reads some
#: of the other's. A provider's package counts even where it is one the CLI bundles, a key
#: saying nothing of its value. mimocode is a fork of it, and reads opencode 1's under its own
#: name (0.1.18).
KEYS = (
    "mcp.*.command",
    "mcp.servers.*.command",
    "plugin",
    "plugins",
    "provider.*.npm",
    "provider.*.models.*.provider.npm",
    "providers.*.package",
    "providers.*.models.*.package",
    "identities.*.command",
    "formatter",
    "lsp",
    "shell",
)


def opencoded(name: str) -> tuple[Launcher, ...]:
    """What an opencode, or a fork of it calling itself `name`, reads that runs code.

    Its config, and the directories whose modules it imports into its own process: plugins, and
    tools, which mimocode read until 0.1.15. And the settings of the npm that opencode installs
    that directory's packages with (1.19.6), which can name the programs an install runs;
    mimocode's is held as its fork's, though 0.1.18 installs without reading it. For trust
    alone, its commands, in its config and in directories of their own, whose templates run
    the shell they quote where the work is.
    """
    configs = tuple(
        f"{where}{name}.{kind}"
        for where in ("", f".{name}/")
        for kind in ("json", "jsonc")
    )
    return (
        *(Launcher(config, KEYS) for config in configs),
        *(Launcher(config, ("command",), trust_only=True) for config in configs),
        Launcher(f".{name}/plugins/"),
        Launcher(f".{name}/plugin/"),
        Launcher(f".{name}/tools/"),
        Launcher(f".{name}/tool/"),
        Launcher(f".{name}/commands/", trust_only=True),
        Launcher(f".{name}/command/", trust_only=True),
        Launcher(f".{name}/.npmrc"),
    )
