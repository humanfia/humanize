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

#: What an opencode project starts, under either of its names for its config: the MCP
#: servers it spawns, the npm plugins it installs and loads, its formatters and its language
#: servers. Its own plugin directories are loaded too, in process. mimocode is a fork of it,
#: and reads the same under its own name.
KEYS = ("mcp.*.command", "plugin", "formatter.*.command", "lsp.*.command")


def opencoded(name: str) -> tuple[Launcher, ...]:
    """What an opencode, or a fork of it calling itself `name`, reads that starts a program."""
    return (
        *(
            Launcher(f"{where}{name}.{kind}", KEYS)
            for where in ("", f".{name}/")
            for kind in ("json", "jsonc")
        ),
        Launcher(f".{name}/plugins/"),
        Launcher(f".{name}/plugin/"),
    )
