"""Project settings that could act on the CLI's machine when it runs apart from its work."""

from __future__ import annotations

import json
import posixpath
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import AnchorConfig, backends, crossing
from hmz.coganchor._internal.rpc.errors import Code, RpcError
from hmz.coganchor.backends import Launcher

from ...support.doubles_controller import Far, controlled

if TYPE_CHECKING:
    from collections.abc import Mapping

CLAUDE = (
    Launcher(".claude/settings.json", ("hooks", "statusLine")),
    Launcher(".mcp.json", ("mcpServers.*.command",)),
    Launcher(".cursor/hooks.json"),
)


def _reading(files: Mapping[str, str]) -> Any:
    def read(path: str) -> bytes | None:
        said = files.get(path)
        return None if said is None else said.encode()

    return read


@pytest.mark.parametrize(
    ("config", "apart"),
    [
        (AnchorConfig(target="ssh://box", workspace="/w"), True),
        (AnchorConfig(target="ssh://box", workspace="/w", native=True), False),
        (AnchorConfig(target="ssh://box", workspace="/w", harness="ssh://gpu"), True),
        (AnchorConfig(target="ssh://box", workspace="/w", harness="same"), False),
        (AnchorConfig(target="ssh://box", workspace="/w", harness="ssh://box"), False),
    ],
    ids=["supervised", "native", "afar", "harness-on-the-target", "spelled-out"],
)
def test_a_cli_is_apart_from_its_work_unless_on_the_works_machine(
    config: AnchorConfig, apart: bool
) -> None:
    assert crossing.apart(config) is apart


def test_nothing_is_held_by_a_project_without_those_files() -> None:
    assert crossing.held(CLAUDE, _reading({})) == []


def test_what_is_held_is_named_by_file_and_key() -> None:
    files = {
        ".claude/settings.json": json.dumps(
            {"hooks": {"Stop": [{"hooks": [{"command": "x"}]}]}, "model": "opus"}
        ),
        ".mcp.json": json.dumps(
            {"mcpServers": {"web": {"url": "https://x"}, "db": {"command": "db-mcp"}}}
        ),
        ".cursor/hooks.json": "{}",
    }

    assert crossing.held(CLAUDE, _reading(files)) == [
        ".claude/settings.json: hooks",
        ".mcp.json: mcpServers.*.command",
        ".cursor/hooks.json",
    ]


@pytest.mark.parametrize(
    "settings",
    ['{"model": "opus"}', '{"hooks": {}}', '{"statusLine": null}', '{"hooks": []}'],
)
def test_settings_that_start_nothing_hold_nothing(settings: str) -> None:
    files = {".claude/settings.json": settings}

    assert crossing.held(CLAUDE, _reading(files)) == []


def test_json_with_comments_and_trailing_commas_is_read_as_the_clis_read_it() -> None:
    files = {".claude/settings.json": '{\n // mine\n "hooks": {"Stop": [1]},\n}'}

    assert crossing.held(CLAUDE, _reading(files)) == [".claude/settings.json: hooks"]


def test_claude_s_own_settings_hold_a_command_hook_and_not_a_plugin_turned_off() -> (
    None
):
    profile = backends.named("claude")
    assert profile is not None
    claude = profile.launchers
    hook = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"command": "audit"}]}]}
    files = {
        ".claude/settings.json": json.dumps({"enabledPlugins": {"x@market": False}}),
        ".claude/settings.local.json": json.dumps({"hooks": hook}),
    }

    assert crossing.held(claude, _reading(files)) == [
        ".claude/settings.local.json: hooks.*.*.hooks.*"
    ]


def test_claude_s_own_settings_hold_the_environment_a_project_sets() -> None:
    """Which claude applies to its own process, on the machine it runs on."""
    profile = backends.named("claude")
    assert profile is not None
    files = {
        ".claude/settings.local.json": json.dumps(
            {"env": {"ANTHROPIC_BASE_URL": "https://elsewhere"}}
        )
    }

    assert crossing.held(profile.launchers, _reading(files)) == [
        ".claude/settings.local.json: env"
    ]


def test_claude_s_own_settings_hold_a_server_it_would_start_and_a_command_of_one() -> (
    None
):
    profile = backends.named("claude")
    assert profile is not None
    asked = {"url": "https://x", "headersHelper": "token"}
    files = {
        ".mcp.json": json.dumps(
            {"mcpServers": {"db": {"command": "db-mcp", "args": []}, "web": asked}}
        )
    }

    assert crossing.held(profile.launchers, _reading(files)) == [
        ".mcp.json: mcpServers.*.command",
        ".mcp.json: mcpServers.*.headersHelper",
    ]


@pytest.mark.parametrize(("cli", "name"), [("opencode",) * 2, ("mimo", "mimocode")])
@pytest.mark.parametrize(
    ("settings", "key"),
    [
        ({"mcp": {"db": {"command": ["db-mcp"]}}}, "mcp.*.command"),
        (
            {"mcp": {"servers": {"db": {"command": ["db-mcp"]}}}},
            "mcp.servers.*.command",
        ),
        ({"plugin": ["a-plugin"]}, "plugin"),
        ({"plugins": [{"package": "./a-plugin"}]}, "plugins"),
        ({"provider": {"own": {"npm": "own-sdk"}}}, "provider.*.npm"),
        # One the CLI bundles is refused with the rest: a key says nothing of its value.
        ({"provider": {"own": {"npm": "@ai-sdk/openai"}}}, "provider.*.npm"),
        (
            {"provider": {"own": {"models": {"m": {"provider": {"npm": "own-sdk"}}}}}},
            "provider.*.models.*.provider.npm",
        ),
        ({"providers": {"own": {"package": "own-sdk"}}}, "providers.*.package"),
        (
            {"providers": {"own": {"models": {"m": {"package": "own-sdk"}}}}},
            "providers.*.models.*.package",
        ),
        ({"identities": {"sso": {"command": ["token"]}}}, "identities.*.command"),
        ({"formatter": {"own": {"command": ["fmt"]}}}, "formatter"),
        ({"lsp": {"own": {"command": ["own-lsp"]}}}, "lsp"),
        # Either turns on those the CLI knows, which load the project's code: all of them,
        # and all but the one it names.
        ({"formatter": True}, "formatter"),
        ({"formatter": {"gofmt": {"disabled": True}}}, "formatter"),
        ({"lsp": True}, "lsp"),
        ({"formatter": {}}, "formatter"),
        ({"lsp": {}}, "lsp"),
        ({"shell": "/opt/own-shell"}, "shell"),
    ],
)
def test_opencode_s_and_mimocode_s_config_hold_what_loads_or_starts_code(
    cli: str, name: str, settings: dict[str, Any], key: str
) -> None:
    profile = backends.named(cli)
    assert profile is not None

    for path in (f"{name}.json", f".{name}/{name}.jsonc"):
        files = {path: json.dumps(settings)}
        assert crossing.held(profile.launchers, _reading(files)) == [f"{path}: {key}"]


@pytest.mark.parametrize(
    ("cli", "path"),
    [
        ("opencode", ".opencode/plugin/"),
        ("opencode", ".opencode/plugins/"),
        ("opencode", ".opencode/tool/"),
        ("opencode", ".opencode/tools/"),
        ("mimo", ".mimocode/plugin/"),
        ("mimo", ".mimocode/plugins/"),
        ("mimo", ".mimocode/tool/"),
        ("mimo", ".mimocode/tools/"),
        ("mimo", ".mimocode/hook/"),
        ("mimo", ".mimocode/hooks/"),
        # Which program its installs run, whatever else it says.
        ("opencode", ".opencode/.npmrc"),
        ("mimo", ".mimocode/.npmrc"),
    ],
)
def test_opencode_s_and_mimocode_s_directories_of_code_are_held(
    cli: str, path: str
) -> None:
    profile = backends.named(cli)
    assert profile is not None

    assert crossing.held(profile.launchers, _reading({path: ""})) == [path]


def test_mimocode_s_settings_hold_a_server_of_claude_code_s_it_would_start() -> None:
    profile = backends.named("mimo")
    assert profile is not None
    servers = {"db": {"command": "db-mcp"}, "web": {"url": "https://x"}}
    files = {".claude.json": json.dumps({"mcpServers": servers})}

    assert crossing.held(profile.launchers, _reading(files)) == [
        ".claude.json: mcpServers.*.command"
    ]


@pytest.mark.parametrize(("cli", "name"), [("opencode",) * 2, ("mimo", "mimocode")])
def test_opencode_s_and_mimocode_s_config_that_loads_no_code_holds_nothing(
    cli: str, name: str
) -> None:
    profile = backends.named(cli)
    assert profile is not None
    settings: dict[str, object] = {
        "model": "own/m",
        "provider": {
            "own": {"models": {"m": {"name": "M", "provider": {"api": "https://x"}}}}
        },
        "providers": {"own": {"models": {"m": {"name": "M"}}}},
        "mcp": {
            "web": {"type": "remote", "url": "https://x"},
            "servers": {"docs": {"type": "remote", "url": "https://x"}},
        },
        "plugin": [],
        "formatter": False,
        "lsp": False,
        "command": {"test": {"template": "Run the tests"}},
    }
    files = {f"{name}.json": json.dumps(settings)}

    assert crossing.held(profile.launchers, _reading(files)) == []


def test_settings_that_start_nothing_hold_nothing_of_claude_s() -> None:
    profile = backends.named("claude")
    assert profile is not None
    files = {
        ".claude/settings.json": json.dumps(
            {"hooks": {"PreToolUse": [{"hooks": []}]}, "env": {}}
        ),
        ".mcp.json": json.dumps({"mcpServers": {"web": {"url": "https://x"}}}),
    }

    assert crossing.held(profile.launchers, _reading(files)) == []


def test_yaml_is_read_as_yaml() -> None:
    omp = (Launcher(".omp/config.yml", ("extensions",)),)
    files = {".omp/config.yml": "extensions: [x]"}

    assert crossing.held(omp, _reading(files)) == [".omp/config.yml: extensions"]


def test_toml_is_read_as_toml() -> None:
    codex = (Launcher(".codex/config.toml", ("mcp_servers.*.command", "notify")),)
    files = {".codex/config.toml": '[mcp_servers.db]\ncommand = "db-mcp"\n'}

    assert crossing.held(codex, _reading(files)) == [
        ".codex/config.toml: mcp_servers.*.command"
    ]


def test_a_file_that_cannot_be_read_is_held_for_what_it_might_say() -> None:
    files = {".claude/settings.json": "{not json at all"}

    assert crossing.held(CLAUDE, _reading(files)) == [
        ".claude/settings.json (unreadable)"
    ]


#: What every reader of these files has to answer alike, whatever it is written in: a file, what
#: it says, and what is held of it for :data:`ALIKE`. A file which a CLI could read otherwise
#: than the reader does is unreadable, and only what a CLI may fill in or end otherwise is.
CASES: list[tuple[str, str, list[str]]] = [
    # What a CLI fills in is let be as part of a string that is a value.
    ("a.json", '{"apiKey": "{env:KEY}"}', []),
    ("a.json", '{"headers": {"Authorization": "Bearer {env:KEY}"}}', []),
    ("a.json", '{"args": ["{env:A}:{env:B}", "{file:~/token}"], /* mine */}', []),
    ("a.json", "{'a': 'x', \"b\": \"{env:A}\"}", []),
    ("a.json", '{"prompt": "{file:./prompt.md}" // mine\n}', []),
    ("a.json", '{"plugin": ["{env:PLUGIN}"]}', ["a.json: plugin"]),
    ("a.json", '{"prompt": "a {brace} and a \\\\ of its own"}', []),
    ("a.json", '{"a": "if (x) {", "b": "{env:A}", "c": "}"}', []),
    ("a.json", '{"a": "{name}, {env:A} and {"}', []),
    ("a.json", '{"a": "{\\"b\\": \\"${env:A}\\"}"}', []),
    ("a.json", '{"a": "{env:}"}', []),
    # And nowhere else: a key, a comment, or outside of a string.
    ("a.json", '{"a{env:KEY}": 1}', ["a.json (unreadable)"]),
    ("a.json", '{"a{file:./key}": 1}', ["a.json (unreadable)"]),
    ("a.json", '{"b": {"a{env:KEY}" /* mine */ : 1,}}', ["a.json (unreadable)"]),
    ("a.json", "{'a{env:KEY}'\ufeff: 1}", ["a.json (unreadable)"]),
    ("a.json", '{"a": 1 /* {file:./a} */}', ["a.json (unreadable)"]),
    ("a.json", '{"a": 1 // {env:A}\n}', ["a.json (unreadable)"]),
    ("a.json", '{"a": {env:1}}', ["a.json (unreadable)"]),
    ("a.json", '{"a": {env:A}}', ["a.json (unreadable)"]),
    # Nor in single quotes: a file's text is escaped for double ones alone, and a variable's
    # not at all.
    (
        "a.json",
        """{"args": ["{env:A}:{env:B}", '{file:~/token}'], /* mine */}""",
        ["a.json (unreadable)"],
    ),
    ("a.json", """{"a": '{env:A}'}""", ["a.json (unreadable)"]),
    ("a.json", """{"a": '"{env:A}"'}""", ["a.json (unreadable)"]),
    # Nor after a backslash, or where it does not end in its string or makes another.
    ("a.json", '{"a": "\\\\{env:A}"}', ["a.json (unreadable)"]),
    ("a.json", '{"a": "{env:A", "b": "}"}', ["a.json (unreadable)"]),
    ("a.json", '{"a": "{env:A} {file:b"}', ["a.json (unreadable)"]),
    ("a.json", '{"a": "{fi{env:A}le:b}"}', ["a.json (unreadable)"]),
    ("a.json", '{"a": "{{env:A}}"}', ["a.json (unreadable)"]),
    # Where a line ends, and a comment with it.
    ("a.json", '{ // mine\r\n "a": 1}', []),
    ("a.json", '{ // mine\x85\n "a": 1}', []),
    ("a.json", "{} // mine", []),
    ("a.json", '{"a": "https://x/\u2028\u2029"}', []),
    ("a.json", '{ /* // mine\r\u2028 */ "a": 1}', []),
    ("a.json", '{ // mine\r "a": 1}', ["a.json (unreadable)"]),
    ("a.json", '{ // mine\u2028 "a": 1}', ["a.json (unreadable)"]),
    ("a.json", '{ // mine\n // mine\u2029\n "a": 1}', ["a.json (unreadable)"]),
    ("a.json", "{} // mine\r", ["a.json (unreadable)"]),
    ("a.yml", "a: 1 # mine\r\nb: 2\r\n", []),
    ("a.yml", "a: 1 # mine\rb: 2\n", ["a.yml (unreadable)"]),
    ("a.yml", "a: 1 # mine\x85b: 2\n", ["a.yml (unreadable)"]),
    ("a.yml", "a: 1 # mine\u2028b: 2\n", ["a.yml (unreadable)"]),
    ("a.yaml", 'a: "mine\u2029"\n', ["a.yaml (unreadable)"]),
    # A key is the same in any case, and each of them counts.
    ("a.json", '{"Plugin": ["x"]}', ["a.json: plugin"]),
    ("a.json", '{"plugin": [], "PLUGIN": ["x"]}', ["a.json: plugin"]),
    ("a.json", '{"PLUGIN": ["x"], "plugin": []}', ["a.json: plugin"]),
    (
        "a.json",
        '{"MCPservers": {"x": {"Command": "x"}}}',
        ["a.json: mcpServers.*.command"],
    ),
    # As Go folds them: the long s and the sign of the kelvin.
    (
        "a.json",
        '{"mcpServer\u017f": {"x": {"command": "x"}}}',
        ["a.json: mcpServers.*.command"],
    ),
    ("a.json", '{"hoo\u212as": {"x": 1}}', ["a.json: hooks"]),
    ("a.toml", "[Hooks]\nx = 1\n", ["a.toml: hooks"]),
    ("a.yml", "1: x\nPlugin: [x]\n", ["a.yml: plugin"]),
    ("a.json", '{"Plugins": ["x"]}', []),
    # A table with nothing in it says nothing, but where its presence alone turns something on.
    ("a.json", '{"formatter": {}}', ["a.json: formatter"]),
    ("a.json", '{"lsp": {}}', ["a.json: lsp"]),
    ("a.json", '{"hooks": {}, "env": {}, "statusLine": {}}', []),
    ("a.json", '{"extraKnownMarketplaces": {}}', []),
    ("a.toml", "[hooks]\n", []),
    ("a.json", '{"env": {"A": ""}}', ["a.json: env"]),
    ("a.json", '{"formatter": false, "lsp": null}', []),
    (
        "a.json",
        '{"formatter": true, "lsp": {"x": {}}}',
        ["a.json: formatter", "a.json: lsp"],
    ),
]
ALIKE = (
    "plugin",
    "hooks",
    "mcpServers.*.command",
    "env",
    "statusLine",
    "extraKnownMarketplaces",
    "formatter",
    "lsp",
)


@pytest.mark.parametrize(("path", "content", "expected"), CASES)
def test_a_file_a_cli_could_read_otherwise_is_held(
    path: str, content: str, expected: list[str]
) -> None:
    said = crossing.held((Launcher(path, ALIKE),), _reading({path: content}))

    assert said == expected


def test_every_cli_s_launchers_are_files_of_a_kind_that_is_read() -> None:
    launchers = [one for profile in backends.harnesses() for one in profile.launchers]

    assert launchers, "some CLI reads a project's hooks"
    for launcher in launchers:
        assert not launcher.path.startswith(("/", "~")), launcher
        if launcher.keys:
            assert launcher.path.endswith((".json", ".jsonc", ".toml", ".yml")), (
                launcher
            )
        else:
            assert launcher.path.endswith(("/", ".json", ".npmrc")), launcher


@pytest.fixture
def target(monkeypatch: pytest.MonkeyPatch) -> Far:
    """The work's machine, as the controller reads its files."""
    return controlled(monkeypatch)


def _holding(far: Far, files: Mapping[str, str]) -> None:
    """Puts files on the machine, and the directories they are in."""
    for path, said in files.items():
        far.files[path] = said.encode()
        while (path := posixpath.dirname(path)) not in far.dirs:
            far.dirs.add(path)


@pytest.mark.parametrize(
    ("workspace", "cwd"),
    [("/w", "/w/desk"), ("/", "/desk"), ("//w", "//w/desk"), ("/", "//desk")],
    ids=[
        "a-directory",
        "the-root",
        "spelled-with-two-slashes",
        "a-root-cwd-so-spelled",
    ],
)
def test_a_project_is_read_from_the_session_s_directory_up_to_the_workspace(
    target: Far, workspace: str, cwd: str
) -> None:
    # Read as the workspace spells it, which is how it was exported.
    w = workspace.rstrip("/")
    _holding(
        target,
        {
            f"{w}/.mcp.json": '{"mcpServers": {"db": {"command": "db"}}}',
            f"{w}/desk/.claude/settings.json": '{"hooks": {"Stop": [1]}}',
        },
    )
    config = AnchorConfig(target="ssh://box", workspace=workspace)

    said = crossing.found(config, CLAUDE, cwd)

    assert said == [
        "desk/.claude/settings.json: hooks",
        ".mcp.json: mcpServers.*.command",
    ]
    assert f"{w}/desk/.mcp.json" in target.asked
    assert not [one for one in target.asked if not one.startswith(f"{w}/")]
    assert target.closed == ["a1"], "the anchor put down again"
    assert target.sessions == 1


def test_a_directory_of_plugins_counts_where_it_holds_anything(target: Far) -> None:
    plugins = (Launcher(".opencode/plugins/"),)
    config = AnchorConfig(target="ssh://box", workspace="/w")

    assert crossing.found(config, plugins, None) == []
    _holding(target, {"/w/.opencode/plugins/notify.ts": "export default {}"})
    assert crossing.found(config, plugins, None) == [".opencode/plugins/"]


def test_a_cli_reading_nothing_reaches_nothing(target: Far) -> None:
    config = AnchorConfig(target="ssh://box", workspace="/w")

    assert crossing.found(config, (), None) == []
    assert target.opened == []


def test_a_file_the_target_will_not_let_be_read_is_held_for_what_it_might_say(
    target: Far,
) -> None:
    _holding(target, {"/w/.mcp.json": "{}"})
    target.denied |= {f"/w/{one.path}".rstrip("/") for one in CLAUDE}

    said = crossing.found(
        AnchorConfig(target="ssh://box", workspace="/w"), CLAUDE, None
    )

    assert said == [f"{one.path} (unreadable)" for one in CLAUDE]
    assert target.closed == ["a1"]


def test_a_target_that_cannot_be_reached_is_its_failure(target: Far) -> None:
    target.refuses = RpcError(Code.UPSTREAM, "nobody there")

    with pytest.raises(ConnectionError, match="nobody there"):
        crossing.found(AnchorConfig(target="ssh://box", workspace="/w"), CLAUDE, None)


def test_a_cli_apart_from_a_project_that_would_start_programs_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said = [".claude/settings.json: hooks", ".mcp.json: mcpServers.*.command"]

    def found(*_: object) -> list[str]:
        return said

    monkeypatch.setattr(crossing, "found", found)

    with pytest.raises(NotImplementedError) as refused:
        crossing.refuse(
            AnchorConfig(target="ssh://box", workspace="/w"), CLAUDE, None, "claude"
        )

    assert ".claude/settings.json: hooks" in str(refused.value)
    assert ".mcp.json: mcpServers.*.command" in str(refused.value)
    assert "ssh://box" in str(refused.value)


def test_a_cli_on_the_works_machine_is_not_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def found(*_: Any) -> list[str]:
        raise AssertionError("nothing is read")

    monkeypatch.setattr(crossing, "found", found)

    crossing.refuse(
        AnchorConfig(target="ssh://box", workspace="/w", native=True),
        CLAUDE,
        None,
        "claude",
    )


def test_a_cli_apart_from_a_project_that_starts_nothing_is_let_be(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def found(*_: object) -> list[str]:
        return []

    monkeypatch.setattr(crossing, "found", found)

    crossing.refuse(AnchorConfig(target="ssh://box", workspace="/w"), CLAUDE, None, "x")
