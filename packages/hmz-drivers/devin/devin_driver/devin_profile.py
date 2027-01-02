"""What Devin CLI is, as everything outside its driver needs to know it: its profile.

Facts rather than code, read by whoever drives it, reads its session store, lists its models
or builds a fence around one of its turns.
"""

from __future__ import annotations

from hmz.harnessdrivers import Launcher, Profile, Sign
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.hooks import CLAUDE_HOOK_HANDLER
from hmz.harnessdrivers._shared.ways import Asked, Way

__all__ = ["EFFORTS", "PROFILE"]

#: What Devin CLI calls its reasoning / thinking levels, hardest first: the `thought_level`
#: config option advertised over ACP and the effort suffixes in `devin models list --format json`.
EFFORTS = ("max", "xhigh", "high", "medium", "low", "minimal", "none")

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (
    Launcher(".devin/mcp_config.json", ("mcpServers.*.command",)),
    Launcher(".devin/mcp_config.local.json", ("mcpServers.*.command",)),
    Launcher(".devin/hooks.v1.json"),
    Launcher(".devin/config.json", ("hooks", "mcpServers.*.command")),
    Launcher(".devin/config.local.json", ("hooks", "mcpServers.*.command")),
    Launcher(".cursor/mcp.json", ("mcpServers.*.command",)),
    Launcher(".mcp.json", ("mcpServers.*.command",)),
    # Devin reads both command and prompt hooks from Claude settings.
    Launcher(
        ".claude/settings.json",
        (CLAUDE_HOOK_HANDLER, "mcpServers.*.command"),
    ),
    Launcher(
        ".claude/settings.local.json",
        (CLAUDE_HOOK_HANDLER, "mcpServers.*.command"),
    ),
    Launcher("opencode.json", ("mcp.*.command",)),
    Launcher("opencode.jsonc", ("mcp.*.command",)),
    Launcher(".zed/settings.json", ("context_servers.*.command",)),
)

#: Devin CLI, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="devin",
    aliases=("devin", "devin-cli"),
    # Project-level executable-bearing files Devin reads natively and via `read_config_from`
    # (Cursor, Claude Code, OpenCode, Zed): project configs can re-enable imports even when
    # the user config disables them, so the cross-machine crossing check must inspect all.
    launchers=beside(
        _APART,
        (
            # A server it starts, or one it reaches by address.
            *(
                Launcher(f".devin/{name}", ("mcpServers.*.command", "mcpServers.*.url"))
                for name in ("mcp_config.json", "mcp_config.local.json")
            ),
            Launcher(".devin/hooks.json"),
            Launcher(".devin/hooks.v1.json"),
            # `read_config_from` names which other files it reads too.
            *(
                Launcher(
                    f".devin/{name}",
                    (
                        "hooks",
                        "mcpServers.*.command",
                        "mcpServers.*.url",
                        "read_config_from",
                    ),
                )
                for name in ("config.json", "config.local.json")
            ),
            Launcher(".cursor/mcp.json", ("mcpServers.*.command",)),
            Launcher(".mcp.json", ("mcpServers.*.command",)),
            # Devin reads both command and prompt hooks from Claude settings.
            Launcher(
                ".claude/settings.json",
                (CLAUDE_HOOK_HANDLER, "mcpServers.*.command"),
            ),
            Launcher(
                ".claude/settings.local.json",
                (CLAUDE_HOOK_HANDLER, "mcpServers.*.command"),
            ),
            Launcher("opencode.json", ("mcp.*.command",)),
            Launcher("opencode.jsonc", ("mcp.*.command",)),
            Launcher(".zed/settings.json", ("context_servers.*.command",)),
        ),
    ),
    # Cognition / Windsurf endpoints used for auth, models, and inference; enterprise
    # deployments use `<org>.devinenterprise.com` and `api.devinenterprise.com`, and any
    # custom host in `system.json` or `credentials.toml` is said by `DevinSession._starts()`.
    hosts=("api.devin.ai", "server.codeium.com", "*.devinenterprise.com"),
    installs="curl -fsSL https://cli.devin.ai/install.sh | bash",
    # Devin CLI exposes no CLI flag to switch web search independently of user config.
    searches=False,
    # Devin ACP advertises `loadSession` (`session/load`) for resuming, but no `session/fork`.
    forks=False,
    resumes=True,
    # Data (credentials, SQLite/file session store, logs) lives under `XDG_DATA_HOME/devin`.
    home_var="XDG_DATA_HOME",
    home_in="devin",
    home_dir=".local/share/devin",
    # File-backed sessions (`DEVIN_SESSION_STORE=files`) write per-id metadata and logs;
    # SQLite sessions (`cli/sessions.db`) are collected via `CanReadTraces`.
    logs=("cli/sessions/{ident}/meta.json", "cli/sessions/{ident}/log.jsonl"),
    sessions=(
        "cli/sessions.db*",
        "cli/sessions",
        "cli/session_locks",
        "cli/summaries",
        "cli/transcripts",
    ),
    efforts=EFFORTS,
    # User-level skills live under `XDG_CONFIG_HOME/devin/skills/`; shared and project skills
    # include `.agents`, `.devin`, and the enabled-by-default imports (Windsurf, Claude Code,
    # Copilot, Codex, Kiro).
    config=("devin/skills/*/SKILL.md",),
    shared=(
        ".agents/skills/*/SKILL.md",
        ".codeium/*/skills/*/SKILL.md",
        ".claude/skills/*/SKILL.md",
        ".copilot/skills/*/SKILL.md",
        ".codex/skills/*/SKILL.md",
        ".kiro/skills/*/SKILL.md",
    ),
    works=(
        ".devin/skills/*/SKILL.md",
        ".agents/skills/*/SKILL.md",
        ".windsurf/skills/*/SKILL.md",
        ".codeium/skills/*/SKILL.md",
        ".claude/skills/*/SKILL.md",
        ".github/skills/*/SKILL.md",
        ".codex/skills/*/SKILL.md",
        ".kiro/skills/*/SKILL.md",
    ),
    creds=("credentials.toml",),
    ambient=(
        "DEVIN_API_URL",
        "DEVIN_MODEL",
        "DEVIN_PERMISSION_MODE",
        "DEVIN_WEBAPP_URL",
        "WINDSURF_API_KEY",
        "WINDSURF_API_SERVER_URL",
    ),
    signs=(
        Sign(
            "unlisted",
            r"invalid value .* for config option 'thought_level'"
            r"|unknown model|model .* is not allowed",
        ),
    ),
    ways=(
        Way(
            name="login",
            about="sign in to a Devin or Windsurf account, in a browser",
            argv=("devin", "auth", "login"),
        ),
        Way(
            name="token",
            about="sign in by pasting a token, on a machine with no browser",
            argv=("devin", "auth", "login", "--force-manual-token-flow"),
        ),
        Way(
            name="key",
            about="a Devin or Windsurf API key, read directly by devin acp",
            asks=(Asked(env="WINDSURF_API_KEY", about="the API key", secret=True),),
        ),
    ),
)
