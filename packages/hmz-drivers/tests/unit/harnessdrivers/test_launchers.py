"""The project settings each driver names as ones that start a program on its CLI's machine.

Whoever starts a CLI apart from its work looks for them in the project, and refuses a project that
has one: its author would otherwise choose what runs beside the CLI.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hmz.drivers.harnessdriving import info
from hmz.harnessdrivers._engine import backends

_CLAUDE = (".claude/settings.json", ".claude/settings.local.json")


def _named(cli: str) -> dict[str, tuple[str, ...]]:
    """Each file or directory named, with every setting of it named; none where it is whole."""
    profile = backends.named(cli)
    assert profile is not None
    named: dict[str, tuple[str, ...]] = {}
    for one in profile.launchers:
        if not one.keys or named.get(one.path) == ():
            named[one.path] = ()
            continue
        held = named.get(one.path, ())
        named[one.path] = (*held, *(key for key in one.keys if key not in held))
    return named


def _for_trust_alone(cli: str) -> set[tuple[str, tuple[str, ...]]]:
    profile = backends.named(cli)
    assert profile is not None
    return {(one.path, one.keys) for one in profile.launchers if one.trust_only}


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


def test_claude_names_a_server_it_would_start_or_reach_by_address() -> None:
    assert _named("claude")[".mcp.json"] == (
        "mcpServers.*.command",
        "mcpServers.*.headersHelper",
        "mcpServers.*.url",
    )


@pytest.mark.parametrize(("cli", "name"), [("opencode",) * 2, ("mimo", "mimocode")])
def test_opencode_and_mimo_name_every_setting_that_loads_or_starts_code(
    cli: str, name: str
) -> None:
    """And no wider one: a remote server or a model is none."""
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
            # A command's template runs the shell it quotes.
            "command",
        }


@pytest.mark.parametrize(
    ("cli", "name", "kinds"),
    [
        (
            "opencode",
            "opencode",
            ("plugin", "plugins", "tool", "tools", "command", "commands"),
        ),
        (
            "mimo",
            "mimocode",
            (
                "plugin",
                "plugins",
                "tool",
                "tools",
                "command",
                "commands",
                "hook",
                "hooks",
            ),
        ),
    ],
)
def test_opencode_and_mimo_name_their_directories_of_code_by_being_there(
    cli: str, name: str, kinds: tuple[str, ...]
) -> None:
    held = _named(cli)

    assert {one: held[f".{name}/{one}/"] for one in kinds} == dict.fromkeys(kinds, ())
    # Which program its installs run, whatever else it says.
    assert held[f".{name}/.npmrc"] == ()


def test_claude_names_the_directories_whose_hooks_servers_and_shell_it_runs() -> None:
    held = _named("claude")

    for kind in ("skills", "agents", "commands", "hooks"):
        assert held[f".claude/{kind}/"] == ()
    # Nor anything it writes of its own, which would be asked about again and again.
    assert not any(
        one in held for one in (".claude/", ".claude/projects/", "CLAUDE.md")
    )


def test_qwen_names_its_commands_whose_prompts_run_shell() -> None:
    assert _named("qwen")[".qwen/commands/"] == ()


def test_what_runs_where_the_work_is_is_named_for_trust_alone() -> None:
    """What runs its shell where the work is counts for trust, not apart from the work.

    A directory of prompts or of scripts a hook names, and a prompt's command: they count for
    whether a project is trusted, and not before a CLI is run apart from its work.
    """
    assert {
        (f".claude/{kind}/", ()) for kind in ("skills", "agents", "commands", "hooks")
    } <= _for_trust_alone("claude")
    assert (".qwen/commands/", ()) in _for_trust_alone("qwen")
    for cli, name in (("opencode", "opencode"), ("mimo", "mimocode")):
        configs = (f"{name}.json", f"{name}.jsonc", f".{name}/{name}.json")
        assert _for_trust_alone(cli) == {
            (f".{name}/command/", ()),
            (f".{name}/commands/", ()),
            *((config, ("command",)) for config in (*configs, f".{name}/{name}.jsonc")),
        }


def test_a_cli_apart_from_its_work_is_refused_on_what_it_was_before() -> None:
    """Of each harness, what is not for trust alone is what `apart.json` holds.

    That is what a CLI run apart from its work was refused on before a project's settings
    were trusted; what was named since counts for trust alone.
    """
    held = json.loads(
        (Path(__file__).parent / "apart.json").read_text(encoding="utf-8")
    )
    for profile in backends.harnesses():
        apart = sorted(
            [one.path, list(one.keys)]
            for one in profile.launchers
            if not one.trust_only
        )
        assert apart == held[profile.name], profile.name


def test_a_launcher_named_for_trust_alone_says_so() -> None:
    profile = backends.named("claude")
    assert profile is not None
    said = {one["path"]: one for one in info.profiled(profile)["launchers"]}
    assert said[".claude/commands/"]["trust_only"] is True
    assert said[".claude/settings.json"]["trust_only"] is False


def test_mimo_names_a_server_of_claude_code_s_that_it_would_start() -> None:
    assert _named("mimo")[".claude.json"] == ("mcpServers.*.command",)


def test_devin_names_its_hook_files_servers_and_the_settings_it_reads_more_from() -> (
    None
):
    held = _named("devin")

    assert held[".devin/hooks.json"] == ()
    assert held[".devin/hooks.v1.json"] == ()
    for path in (".devin/config.json", ".devin/config.local.json"):
        assert {"hooks", "read_config_from"} <= set(held[path])
    for path in (".devin/mcp_config.json", ".devin/mcp_config.local.json"):
        assert {"mcpServers.*.command", "mcpServers.*.url"} <= set(held[path])


_AGY = (".agents", ".agent", "_agents", "_agent")


@pytest.mark.parametrize("root", _AGY)
def test_agy_names_the_hooks_servers_and_plugins_of_each_directory_it_reads(
    root: str,
) -> None:
    held = _named("agy")

    assert held[f"{root}/hooks.json"] == ()
    assert held[f"{root}/plugins.json"] == ()
    assert held[f"{root}/plugins/"] == ()
    assert set(held[f"{root}/mcp_config.json"]) == {
        "mcpServers.*.command",
        "mcpServers.*.serverUrl",
    }


@pytest.mark.parametrize("root", _AGY)
def test_agy_notices_a_change_in_each_directory_it_reads(
    root: str, tmp_path: Path
) -> None:
    from agy_driver.agy_agent import _native  # pyright: ignore[reportPrivateUsage]

    work = tmp_path / "work"
    work.mkdir()
    environment = {"HOME": str(tmp_path / "home")}
    before = _native(work, environment)
    (work / root).mkdir()
    (work / root / "mcp_config.json").write_text("{}")

    assert _native(work, environment) != before


def test_grok_names_its_own_settings_and_those_it_reads_of_other_clis() -> None:
    held = _named("grok")

    assert set(held[".grok/config.toml"]) == {
        "mcp_servers.*.command",
        "mcp_servers.*.url",
        "mcp_servers.*.headers",
        "mcp_servers.*.bearer_token_file",
        # Its whole table, `paths` among it.
        "plugins",
    }
    for path in (".mcp.json", ".cursor/mcp.json"):
        assert set(held[path]) == {"mcpServers.*.command", "mcpServers.*.url"}
    for path in _CLAUDE:
        assert set(held[path]) == {"hooks.*.*.hooks.*", "env"}
    for path in (".grok/hooks/", ".grok/plugins/"):
        assert held[path] == ()
    for path in (".cursor/hooks.json", ".envrc", ".grok/lsp.json"):
        assert held[path] == ()


def test_codex_names_what_an_mcp_server_of_its_is_sent_from_this_machine() -> None:
    assert {
        "mcp_servers.*.command",
        "mcp_servers.*.http_headers_helper",
        "mcp_servers.*.bearer_token_env_var",
        "mcp_servers.*.env_http_headers",
        "hooks",
    } <= set(_named("codex")[".codex/config.toml"])


def test_omp_names_the_servers_it_reads_of_other_clis_and_its_environment() -> None:
    held = _named("omp")

    for path in (".claude/.mcp.json", ".claude/mcp.json"):
        assert held[path] == ("mcpServers.*.command",)
    assert held[".codex/config.toml"] == ("mcp_servers.*.command",)
    for path in ("opencode.json", "opencode.jsonc"):
        assert held[path] == ("mcp.*.command",)
    # Read from the directory it starts in, which is its work.
    assert held[".env"] == ()


def test_kimi_names_a_project_s_mcp_json() -> None:
    assert _named("kimi")[".mcp.json"] == ("mcpServers.*.command",)


def test_cursor_agent_names_its_hook_file_whole_and_its_plugins() -> None:
    held = _named("cursor-agent")

    assert held[".cursor/hooks.json"] == ()
    assert "plugins" in held[".cursor/settings.json"]


def test_qwen_names_its_providers_servers_hooks_and_environment() -> None:
    held = _named("qwen")

    assert {
        "modelProviders",
        "fastModel",
        "mcpServers",
        "hooks",
        "env",
        "tools.discoveryCommand",
        "tools.callCommand",
        "ui.statusLine.command",
    } <= set(held[".qwen/settings.json"])
    assert held[".mcp.json"] == ("mcpServers.*.command",)
