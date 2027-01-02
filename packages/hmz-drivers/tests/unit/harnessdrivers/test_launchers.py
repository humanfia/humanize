"""The project settings each driver names as ones that start a program on its CLI's machine.

Whoever starts a CLI apart from its work looks for them in the project, and refuses a project that
has one: its author would otherwise choose what runs beside the CLI.
"""

from __future__ import annotations

import pytest

from hmz.harnessdrivers._engine import backends

_CLAUDE = (".claude/settings.json", ".claude/settings.local.json")


def _named(cli: str) -> dict[str, tuple[str, ...]]:
    profile = backends.named(cli)
    assert profile is not None
    return {one.path: one.keys for one in profile.launchers}


@pytest.mark.parametrize("path", _CLAUDE)
def test_claude_names_the_hooks_helpers_plugins_and_environment_of_a_project(
    path: str,
) -> None:
    assert set(_named("claude")[path]) == {
        # A hook alone, and not the table it would be in.
        "hooks.*.*.hooks.*",
        "statusLine",
        "subagentStatusLine",
        "fileSuggestion",
        "apiKeyHelper",
        "awsAuthRefresh",
        "awsCredentialExport",
        "gcpAuthRefresh",
        "otelHeadersHelper",
        # Each by its own switch: one that is turned off starts nothing.
        "enabledPlugins.*",
        "extraKnownMarketplaces",
        # Claude applies it to its own process.
        "env",
    }


def test_claude_names_a_server_it_would_start_and_not_one_it_would_call() -> None:
    assert _named("claude")[".mcp.json"] == (
        "mcpServers.*.command",
        "mcpServers.*.headersHelper",
    )


@pytest.mark.parametrize(("cli", "name"), [("opencode",) * 2, ("mimo", "mimocode")])
def test_opencode_and_mimo_name_every_setting_that_loads_or_starts_code(
    cli: str, name: str
) -> None:
    """And no wider one: a remote server, a model or a command of a prompt is none."""
    for path in (f"{name}.json", f"{name}.jsonc", f".{name}/{name}.jsonc"):
        assert set(_named(cli)[path]) == {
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
        }


@pytest.mark.parametrize(
    ("cli", "name", "kinds"),
    [
        ("opencode", "opencode", ("plugin", "plugins", "tool", "tools")),
        ("mimo", "mimocode", ("plugin", "plugins", "tool", "tools", "hook", "hooks")),
    ],
)
def test_opencode_and_mimo_name_their_directories_of_code_by_being_there(
    cli: str, name: str, kinds: tuple[str, ...]
) -> None:
    held = _named(cli)

    assert {one: held[f".{name}/{one}/"] for one in kinds} == dict.fromkeys(kinds, ())
    # Which program its installs run, whatever else it says.
    assert held[f".{name}/.npmrc"] == ()


def test_mimo_names_a_server_of_claude_code_s_that_it_would_start() -> None:
    assert _named("mimo")[".claude.json"] == ("mcpServers.*.command",)
