"""Devin CLI's agent: one `devin acp --process-model in-process` held open per conversation.

Devin CLI serves the Agent Client Protocol over stdio (`devin acp`). Always passing
`--process-model in-process` keeps the agent and its child tools inside Humanize's fence
rather than delegating to a shared background daemon outside it. Holding the session through
:class:`~hmz.harnessdrivers.engine.StreamSessionBase` gives hard turn cutoffs
(:meth:`StreamSessionBase._cuts` terminates the subprocess tree via :func:`ended`) rather
than relying solely on cooperative `session/cancel` notifications.

Model selection goes on `--model` for new sessions and via ACP `session/set_config_option`
when resuming an existing session whose active model differs; reasoning effort maps onto
ACP's `thought_level` config option. Under a fence, the session is switched to `bypass` mode
(`session/set_mode`) while the fence enforces filesystem and network bounds (including a
read-only carve-out for Devin's installed binary tree under `~/.local/share/devin/cli/_versions`),
and an isolated `--config` file disables cross-tool imports and cloud plugins by default for
local fenced runs.
"""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import threading
import tomllib
import urllib.parse
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers.engine import ACP_ALWAYS as _ALWAYS
from hmz.harnessdrivers.engine import ACP_ANSWERED as _ANSWERED
from hmz.harnessdrivers.engine import ACP_CAPABILITIES as _CAPABILITIES
from hmz.harnessdrivers.engine import ACP_GRANTS as _GRANTS
from hmz.harnessdrivers.engine import ACP_SAYS as _TOLD
from hmz.harnessdrivers.engine import ACP_VERSION as _VERSION
from hmz.harnessdrivers.engine import (
    AgentBase,
    AgentConfig,
    Event,
    Failed,
    Saying,
    SessionBase,
    StreamSessionBase,
    Unrecoverable,
    Usage,
    providers,
)
from hmz.harnessdrivers.engine import acp_bridged as _bridged
from hmz.harnessdrivers.engine import ended as _ended

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Iterator, Mapping

    from pydantic import BaseModel

    from hmz.harnessdrivers.engine import Fence

__all__ = ["DevinAgent", "DevinAgentConfig", "DevinSession"]

#: What the CLI is installed as.
_COMMAND = "devin"

#: Valid values for :attr:`DevinAgentConfig.session_store` (`DEVIN_SESSION_STORE`).
_STORES = frozenset({"sqlite", "files"})

#: How long the ACP handshake (`initialize` + `session/new` or `session/load`) may take.
_HANDSHAKE = 60.0

#: How long to wait for stderr to flush when a process exits before answering the handshake.
_WAITING = 2.0

#: How a tool call is refused without writing a persistent project rule.
_REFUSES = ("reject_once",)

#: Platform location of Devin CLI's machine-wide `system.json` policy file.
_SYSTEM_POLICY = {
    "darwin": Path("/Library/Application Support/Devin/system.json"),
    "win32": Path(os.environ.get("PROGRAMDATA") or "C:\\ProgramData")
    / "Devin"
    / "system.json",
}.get(sys.platform, Path("/etc/devin/system.json"))

#: Isolated user config written for local fenced runs so personal cross-tool rules, MCP
#: servers, and cloud plugins do not leak into flow sessions while project `AGENTS.md` stays on.
_ISOLATED_CONFIG: dict[str, Any] = {
    "auto_update": False,
    "notify": "never",
    "read_config_from": {
        "agents_standard": True,
        "cursor": False,
        "windsurf": False,
        "claude": False,
        "copilot": False,
        "codex": False,
        "kiro": False,
        "opencode": False,
        "zed": False,
        "cloud": False,
    },
}


def _host_of(raw: object) -> str:
    """Normalizes a URL or host[:port] string, preserving explicit ports and IPv6 brackets."""
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text:
        return ""
    try:
        parsed = urllib.parse.urlsplit(text if "://" in text else f"//{text}")
        host = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError:
        return ""
    if not host:
        return ""
    if port is None:
        return host
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _system_hosts(policy_path: Path | None = None) -> tuple[str, ...]:
    """Reads any custom enterprise host declared in Devin's `system.json`."""
    where = _SYSTEM_POLICY if policy_path is None else policy_path
    try:
        data: object = json.loads(where.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    if not isinstance(data, dict):
        return ()
    host = _host_of(cast("dict[str, Any]", data).get("enterprise_host"))
    return (host,) if host else ()


def _credential_hosts(creds_path: Path) -> tuple[str, ...]:
    """Reads any custom API/webapp hosts recorded in `credentials.toml`."""
    try:
        data = tomllib.loads(creds_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    hosts: list[str] = []
    for value in _walk_host_values(data):
        host = _host_of(value)
        if host and host not in hosts:
            hosts.append(host)
    return tuple(hosts)


def _walk_host_values(node: object) -> Iterator[str]:
    """Yields URL/host string values from known host keys in `credentials.toml`."""
    host_keys = frozenset(
        {
            "api_server",
            "api_server_url",
            "devin_api",
            "devin_api_url",
            "devin_webapp",
            "devin_webapp_host",
            "devin_webapp_url",
            "enterprise_host",
            "webapp_url",
        }
    )
    if isinstance(node, dict):
        for key, value in cast("dict[str, Any]", node).items():
            if isinstance(value, str) and key.lower() in host_keys:
                yield value
            elif isinstance(value, (dict, list)):
                yield from _walk_host_values(cast("object", value))
    elif isinstance(node, list):
        for item in cast("list[Any]", node):
            yield from _walk_host_values(cast("object", item))


def _devin_data_dir(environ: Mapping[str, str]) -> Path:
    base = environ.get("XDG_DATA_HOME", "").strip()
    if base:
        return Path(base) / "devin"
    return Path.home() / ".local" / "share" / "devin"


def _devin_config_dir(environ: Mapping[str, str]) -> Path:
    base = environ.get("XDG_CONFIG_HOME", "").strip()
    if base:
        return Path(base) / "devin"
    return Path.home() / ".config" / "devin"


def _install_carveouts(data_dir: Path) -> list[str]:
    """Paths under `data_dir` holding the installed CLI binary, kept read-only in fences."""
    carveouts: list[str] = []
    for base in dict.fromkeys((data_dir, Path(os.path.realpath(data_dir)))):
        carveouts.extend(
            (str(base / "cli" / "_versions"), str(base / "cli" / "current"))
        )
    found = shutil.which(_COMMAND)
    if found:
        try:
            real_bin = Path(os.path.realpath(found))
            real_data = Path(os.path.realpath(data_dir))
            if real_bin.is_relative_to(real_data):
                carveouts.append(str(real_bin.parent))
        except OSError:
            pass
    return list(dict.fromkeys(carveouts))


@dataclass(frozen=True, kw_only=True)
class DevinAgentConfig(AgentConfig):
    """Configuration for a Devin CLI agent.

    Attributes:
      config_file: Explicit `--config` file path passed to `devin`. Overrides
        `isolated_config` when set.
      isolated_config: Whether to pass a temporary isolated `config.json` disabling
        cross-tool imports and cloud plugins for local runs. Defaults to `None`, which
        enables isolation whenever the agent runs under a local fence and uses the user's
        config otherwise. Ignored on remote native anchors where controller-local paths do
        not exist.
      session_store: Optional `DEVIN_SESSION_STORE` override (`"sqlite"` or `"files"`).
        Empty string leaves the environment untouched.
      refusal_fallback: Optional ordered list of fallback models passed via
        `--refusal-fallback` to `devin acp`.
    """

    config_file: str = ""
    isolated_config: bool | None = None
    session_store: str = ""
    refusal_fallback: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validates Devin-specific settings before any session opens."""
        super().__post_init__()
        if self.session_store and self.session_store not in _STORES:
            allowed = ", ".join(sorted(_STORES))
            raise ValueError(
                f"session_store must be one of {allowed}, not {self.session_store!r}"
            )


class DevinSession(StreamSessionBase):
    """One Devin CLI conversation over a held-open `devin acp --process-model in-process`."""

    protocol: ClassVar[bool] = True
    takes_tools: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        super().__init__(agent, cwd)
        self._at: int = 0
        self._asked: int | None = None
        self._said: list[str] = []
        self._final_said: list[str] = []
        self._message_id: str | None = None
        self._saw_tool_since_text: bool = False
        self._shown: set[str] = set()
        self._saying: Saying = Saying()
        self._turn_usage: Usage = Usage()
        self._last_update_raw: tuple[int, int, int, int] | None = None
        self._turn_config, self._turn_effort = agent.config, ""
        self._serving_model: str = ""
        # The opening level and whether we changed it, keyed by Devin's model option.
        self._levels: dict[str, tuple[str, bool]] = {}
        self._refused: str | None = None
        self._launched: tuple[object, ...] | None = None
        self._requested: tuple[object, ...] = ()

    @property
    def forks(self) -> bool:
        """Devin ACP does not advertise `session/fork`."""
        return False

    def _settings(self) -> tuple[object, ...]:
        """What the held-open process was started with, so changes trigger a clean restart."""
        return (
            self._turn_config,
            self._turn_effort,
            self._carrying(),
            tuple(sorted((self._environ() or {}).items())),
            self._agent.toolbox.names(),
        )

    def _stale(self) -> bool:
        """Restarts the process when agent settings, effort, env, or tools change."""
        return self._launched is not None and self._launched != self._requested

    def _config_path(self) -> str:
        """Returns the `--config` path to pass to `devin`, or empty string for user default."""
        if isinstance(self._agent, DevinAgent):
            return self._agent.config_path()
        return str(getattr(self._agent.config, "config_file", "") or "").strip()

    def _command(self) -> list[str]:
        """Builds the `devin acp --process-model in-process` command line."""
        config = self._turn_config
        argv = [_COMMAND]
        if cfg := self._config_path():
            argv += ["--config", cfg]
        argv += [
            "acp",
            "--process-model",
            "in-process",
            "--model",
            config.model,
        ]
        for fallback in cast(
            "tuple[str, ...]", getattr(config, "refusal_fallback", ()) or ()
        ):
            if fallback.strip():
                argv += ["--refusal-fallback", fallback.strip()]
        return argv

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Takes one turn over ACP.

        Structured output prompts are already shaped by :meth:`SessionBase._shaped_ask` since
        `shapes` is False; `schema` is ignored here so the schema is never appended twice.
        Any exception or premature iterator close (`GeneratorExit`) shuts down the subprocess
        so no half-settled protocol connection is reused.
        """
        del schema
        with self._lock:
            self._turn_config, self._turn_effort = self._agent.config, self.effort
            self._requested = self._settings()
            self._said, self._final_said = [], []
            self._message_id = None
            self._saw_tool_since_text = False
            self._shown = set()
            self._saying = Saying()
            self._turn_usage = Usage()
            self._last_update_raw = None
            self._serving_model = self._turn_config.model
            self._refused = None
            try:
                yield from super()._stream(prompt, schema=None)
            except BaseException:
                self._shut()
                raise

    def _restarted(self) -> None:
        """Performs ACP `initialize`, opens or loads the session, and sets mode/model/effort."""
        self._launched = None
        self._at, self._asked = 0, None
        proc = self._proc
        if proc is None:  # pragma: no cover -- a process is up whenever this is called
            return
        watchdog = threading.Timer(_HANDSHAKE, _ended, args=(proc,))
        watchdog.daemon = True
        watchdog.start()
        try:
            self._handshake(proc)
            self._launched = self._requested
        except BaseException:
            self._shut()
            raise
        finally:
            watchdog.cancel()

    def _handshake(self, proc: subprocess.Popen[str]) -> None:
        """Runs `initialize`, opens or loads the session, and applies mode/model/effort."""
        self._settle(
            proc,
            self._ask(
                "initialize",
                {
                    "protocolVersion": _VERSION,
                    "clientCapabilities": _CAPABILITIES,
                    "clientInfo": {"name": "humanize", "version": "1"},
                },
            ),
        )
        where: dict[str, Any] = {
            "cwd": self._workspace(),
            "mcpServers": [one.sent() for one in _bridged(self._agent)],
        }
        loaded = self._id is not None
        if loaded:
            opened = self._settle(
                proc,
                self._ask("session/load", {"sessionId": self._id, **where}),
                refused=Unrecoverable,
            )
            session_id = cast("str", self._id)
        else:
            opened = self._settle(proc, self._ask("session/new", where))
            session_id = str(opened.get("sessionId") or "")
            if not session_id:
                raise Failed(1, self._command(), "", f"{_COMMAND} named no session")
            self._adopt(session_id)
        self._configure_session(proc, session_id, opened, loaded=loaded)

    def _configure_session(
        self,
        proc: subprocess.Popen[str],
        session_id: str,
        opened: dict[str, Any],
        *,
        loaded: bool,
    ) -> None:
        """Sets mode and model, then overrides only a `thought_level` that auto can restore."""
        current_opened = opened
        if self._turn_config.fence is not None and _needs_bypass(current_opened):
            self._settle(
                proc,
                self._ask(
                    "session/set_mode",
                    {"sessionId": session_id, "modeId": "bypass"},
                ),
            )
        model, available = _option(current_opened, "model")
        wanted = self._turn_config.model
        if loaded and (
            target_model := _model_option_to_set(model, available or [], wanted)
        ):
            updated = self._settle(
                proc,
                self._ask(
                    "session/set_config_option",
                    {
                        "sessionId": session_id,
                        "configId": "model",
                        "value": target_model,
                    },
                ),
                refused=Unrecoverable,
            )
            current_opened = updated
            model = _option(updated, "model")[0] or target_model
        model = model or wanted
        current, choices = _option(current_opened, "thought_level")
        # A later session/load can echo our override, even after switching away and back.
        initial, changed = self._levels.get(model, (current, False))
        effort = self._turn_effort or (initial if changed else "")
        if effort:
            if choices is not None and effort not in choices:
                raise Unrecoverable(
                    1,
                    self._command(),
                    "",
                    f"invalid value {effort!r} for config option 'thought_level'",
                )
            if not initial:
                raise Unrecoverable(
                    1,
                    self._command(),
                    "",
                    f"Devin did not report the initial 'thought_level' for {model!r}",
                )
            if current != effort:
                self._levels[model] = initial, True
                self._settle(
                    proc,
                    self._ask(
                        "session/set_config_option",
                        {
                            "sessionId": session_id,
                            "configId": "thought_level",
                            "value": effort,
                        },
                    ),
                    refused=Unrecoverable,
                )
        if initial:
            self._levels[model] = initial, bool(effort and effort != initial)

    def _ask(self, method: str, params: dict[str, Any]) -> int:
        """Writes one JSON-RPC request during handshake/setup."""
        self._at += 1
        self._send(
            json.dumps(
                {"jsonrpc": "2.0", "id": self._at, "method": method, "params": params}
            )
            + "\n"
        )
        return self._at

    def _settle(
        self,
        proc: subprocess.Popen[str],
        at: int,
        *,
        refused: type[Failed] = Failed,
    ) -> dict[str, Any]:
        """Reads lines until request `at` is answered, handling inbound requests along the way.

        Protocol JSON-RPC errors raise `refused` (which callers may set to `Unrecoverable` for
        permanently invalid settings or missing sessions), while unexpected EOF / process exit
        always raises retryable `Failed`.
        """
        for line in proc.stdout or ():
            said = _parsed(line)
            if said is None:
                continue
            if (method := said.get("method")) is not None:
                if (asked := said.get("id")) is not None:
                    self._answers(
                        asked,
                        str(method),
                        cast("dict[str, Any]", said.get("params") or {}),
                    )
                continue
            if said.get("id") != at:
                continue
            if (why := said.get("error")) is not None:
                raise refused(1, self._command(), "", _why(why))
            return cast("dict[str, Any]", said.get("result") or {})
        raise Failed(
            proc.poll() or 1, self._command(), "", _left(proc, self._complaints)
        )

    def _answers(self, at: object, method: str, params: dict[str, Any]) -> None:
        """Answers inbound JSON-RPC requests from `devin acp`."""
        if method == "session/request_permission":
            granted = self._turn_config.fence is not None
            self._send(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": at,
                        "result": {"outcome": _permits(params, granted=granted)},
                    }
                )
                + "\n"
            )
            if not granted:
                self._refused = "Humanize did not permit a tool call"
            return
        self._send(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": at,
                    "error": {
                        "code": -32601,
                        "message": f"Humanize offers no {method}",
                    },
                }
            )
            + "\n"
        )

    def _write(self, text: str, ticket: str = "") -> str:
        """Formats one turn as an ACP `session/prompt` request."""
        del ticket
        self._at += 1
        self._asked = self._at
        return (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": self._at,
                    "method": "session/prompt",
                    "params": {
                        "sessionId": self._id,
                        "prompt": [{"type": "text", "text": text}],
                    },
                }
            )
            + "\n"
        )

    def interject(self, text: str) -> None:
        """ACP queues a second `session/prompt` rather than steering a running turn."""
        SessionBase.interject(self, text)

    def _read(self, line: str) -> Iterator[Event]:
        """Reads one JSON-RPC line emitted by `devin acp` during a turn."""
        said = _parsed(line)
        if said is None:
            return
        if (method := said.get("method")) is not None:
            params = cast("dict[str, Any]", said.get("params") or {})
            if method == "session/update":
                yield from self._told(params)
            elif method == "_cognition.ai/agent_stopped":
                self._note_serving_model(params)
            if (asked := said.get("id")) is not None:
                self._answers(asked, str(method), params)
            return
        if said.get("id") != self._asked:
            return
        self._asked = None
        yield from self._saying.rest()
        yield self._answered(said)

    def _note_serving_model(self, params: dict[str, Any]) -> None:
        stats = params.get("stats")
        if isinstance(stats, dict):
            held = cast("dict[str, Any]", stats)
            for key in ("modelUid", "model", "generationModel"):
                value = held.get(key)
                if isinstance(value, str) and value.strip():
                    self._serving_model = value.strip()
                    return

    def _told(self, params: dict[str, Any]) -> Iterator[Event]:
        """Translates one ACP `session/update` notification into Humanize events."""
        update = cast("dict[str, Any]", params.get("update") or {})
        kind = str(update.get("sessionUpdate") or "")
        if kind == "tool_call":
            marked = str(update.get("toolCallId") or "")
            if not marked or marked not in self._shown:
                if marked:
                    self._shown.add(marked)
                self._saw_tool_since_text = True
                yield from self._saying.upto()
                yield Event(kind="tool", text=_called(update))
        elif kind == "config_option_update":
            for opt in cast("list[Any]", update.get("configOptions") or []):
                if (
                    isinstance(opt, dict)
                    and cast("dict[str, Any]", opt).get("id") == "model"
                ):
                    val = str(
                        cast("dict[str, Any]", opt).get("currentValue") or ""
                    ).strip()
                    if val:
                        self._serving_model = val
        elif kind == "usage_update":
            meta = update.get("_meta")
            if isinstance(meta, dict):
                self._record_update_usage(cast("dict[str, Any]", meta))
        elif (says := _TOLD.get(kind)) is not None:
            words = str(
                cast("dict[str, Any]", update.get("content") or {}).get("text") or ""
            )
            if words:
                if says == "text":
                    msg_id = _message_id(update)
                    if self._saw_tool_since_text or (
                        msg_id and self._message_id and msg_id != self._message_id
                    ):
                        self._final_said = []
                        self._saw_tool_since_text = False
                    if msg_id:
                        self._message_id = msg_id
                    self._said.append(words)
                    self._final_said.append(words)
                self._saying.delta(says, words)

    def _record_update_usage(self, meta: dict[str, Any]) -> None:
        """Meters each unique request-level `usage_update` and accumulates turn totals."""
        raw = (
            _int(meta.get("cognition.ai/inputTokens")),
            _int(meta.get("cognition.ai/outputTokens")),
            _int(meta.get("cognition.ai/cachedReadTokens")),
            _int(meta.get("cognition.ai/cachedWriteTokens")),
        )
        if not any(raw) or raw == self._last_update_raw:
            return
        self._last_update_raw = raw
        step = _acp_usage_tuple(*raw)
        if step.total > 0:
            self._turn_usage = self._turn_usage + step
            self._spends(step, turn=True)

    def _answered(self, said: dict[str, Any]) -> Event:
        """Turns the `session/prompt` response into a `result` or `failed` event."""
        if (why := said.get("error")) is not None:
            return Event(kind="failed", text=_why(why))
        result = cast("dict[str, Any]", said.get("result") or {})
        if (why := str(result.get("stopReason") or "")) not in _ANSWERED:
            because = f": {self._refused}" if self._refused else ""
            return Event(
                kind="failed", text=f"{_COMMAND} ended the turn on {why}{because}"
            )
        usage_raw = result.get("usage")
        final_usage = (
            _acp_usage(cast("dict[str, Any]", usage_raw))
            if isinstance(usage_raw, dict) and usage_raw
            else Usage()
        )
        # Reconcile final aggregate with already-metered request updates without double-counting
        # and preserving already-observed fields if the final payload is omitted or partial.
        merged_kinds: dict[str, float] = {}
        delta_kinds: dict[str, float] = {}
        for kind in ("input", "output", "cache_read", "cache_write"):
            already = self._turn_usage.get(kind, 0.0)
            reported = final_usage.get(kind, 0.0)
            best = max(already, reported)
            if best > 0:
                merged_kinds[kind] = best
            if reported > already:
                delta_kinds[kind] = reported - already
        if delta_kinds:
            self._spends(Usage(delta_kinds), turn=(self._turn_usage.total == 0))
        costing = Usage(merged_kinds)
        spent = int(costing.total)
        model_name = self._serving_model or self._agent.config.model
        body = "".join(self._final_said or self._said).strip()
        return Event(
            kind="result",
            text=body,
            tokens={model_name: spent} if spent > 0 else {},
            spent=costing,
        )


class DevinAgent(AgentBase):
    """Devin CLI driven over `devin acp --process-model in-process`."""

    counts: ClassVar[frozenset[str]] = frozenset(
        {"input", "output", "cache_read", "cache_write"}
    )

    def __init__(self, config: DevinAgentConfig, *, name: str | None = None) -> None:
        super().__init__(config, name=name)
        self._isolated_dir: Path | None = None
        self._isolated_file: Path | None = None
        self._cleanup: weakref.finalize[Any, Any] | None = None

    def new(self, cwd: str | os.PathLike[str] | None = None) -> DevinSession:
        """Opens a new Devin CLI conversation."""
        return DevinSession(self, cwd)

    def config_path(self) -> str:
        """Returns the `--config` file path for local runs, or empty on remote native anchors."""
        config = self.config
        explicit = str(getattr(config, "config_file", "") or "").strip()
        if explicit:
            return explicit
        anchor = self.anchor
        if anchor is not None and anchor.native:
            # A remote native anchor executes Devin on another machine where a controller-local
            # temporary file does not exist.
            return ""
        isolated: bool | None = getattr(config, "isolated_config", None)
        use_isolated = (config.fence is not None) if isolated is None else isolated
        if not use_isolated:
            return ""
        if self._isolated_file is None or not self._isolated_file.is_file():
            # Among what is given its CLI to load, which only this agent's processes read.
            directory = Path(tempfile.mkdtemp(prefix="hmz.devin.", dir=self.given()))
            cfg_file = directory / "config.json"
            cfg_file.write_text(json.dumps(_ISOLATED_CONFIG), encoding="utf-8")
            self._isolated_dir = directory
            self._isolated_file = cfg_file
            self._cleanup = weakref.finalize(
                self, shutil.rmtree, directory, ignore_errors=True
            )
        return str(self._isolated_file)

    def stop(self) -> None:
        """Stops sessions and removes any temporary isolated config directory."""
        try:
            super().stop()
        finally:
            cleanup = self._cleanup
            self._cleanup = None
            if cleanup is not None:
                cleanup()
            self._isolated_dir = None
            self._isolated_file = None

    def environment(self) -> dict[str, str]:
        """Adds `DEVIN_SESSION_STORE` when configured on the agent."""
        env = dict(super().environment())
        store = str(getattr(self.config, "session_store", "") or "").strip()
        if store:
            env["DEVIN_SESSION_STORE"] = store
        return env

    def _effective_credentials_path(self, data_dir: Path) -> Path:
        """Returns the `credentials.toml` for the effective provider (mapped or default)."""
        default_path = data_dir / "credentials.toml"
        provider = self.provider
        if provider is not None and provider.name:
            for real, instead in providers.swaps(provider):
                if Path(real).name == "credentials.toml":
                    return Path(instead)
        return default_path

    def fenced(self) -> Fence | None:
        """Grants Devin's mutable state, policy/config reads, and enterprise hosts under a fence.

        Carves out Devin's installation directory (`cli/_versions`, `cli/current`, and the
        resolved executable's directory if inside `data_dir`) as read-only via `Fence.keep`
        so a fenced turn cannot overwrite the CLI binary.
        """
        fence = super().fenced()
        if fence is None:
            return None
        environ = dict(os.environ) | self.environment()
        data_dir = _devin_data_dir(environ)
        config_dir = _devin_config_dir(environ)
        cache_dir = Path.home() / ".cache" / "devin"
        writes = [str(data_dir), str(config_dir), str(cache_dir)]
        if sessions_dir := environ.get("DEVIN_SESSIONS_DIR", "").strip():
            writes.append(sessions_dir)
        reads: list[str] = [str(_SYSTEM_POLICY)]
        if cfg := self.config_path():
            reads.append(cfg)
        creds_path = self._effective_credentials_path(data_dir)
        extra_hosts = (*_system_hosts(), *_credential_hosts(creds_path))
        granted = fence.granting(read=reads, write=writes, hosts=extra_hosts)
        if fence.open:
            return granted
        carveouts = _install_carveouts(data_dir)
        return dataclasses.replace(
            granted,
            keep=(*granted.keep, *(str(Path(one)) for one in carveouts)),
        )


def _needs_bypass(opened: dict[str, Any]) -> bool:
    modes = opened.get("modes")
    if isinstance(modes, dict):
        held = cast("dict[str, Any]", modes)
        if held.get("currentModeId") == "bypass":
            return False
        available = held.get("availableModes")
        if isinstance(available, list) and available:
            ids = {
                str(cast("dict[str, Any]", one).get("id") or "")
                for one in cast("list[Any]", available)
                if isinstance(one, dict)
            }
            return "bypass" in ids
    return True


def _option(opened: dict[str, Any], name: str) -> tuple[str, list[str] | None]:
    """A reported option and its choices. None means unspecified, [] means absent."""
    options = opened.get("configOptions")
    if not isinstance(options, list):
        return "", None
    for item in cast("list[Any]", options):
        if not isinstance(item, dict):
            continue
        opt = cast("dict[str, Any]", item)
        if opt.get("id") == name:
            choices = [
                str(cast("dict[str, Any]", one).get("value") or "").strip()
                for one in cast("list[Any]", opt.get("options") or [])
                if isinstance(one, dict)
            ]
            return str(opt.get("currentValue") or "").strip(), choices or None
    return "", []


def _model_option_to_set(current: str, available: list[str], wanted: str) -> str:
    """The model to select on load, allowing a family slug such as claude-opus-5."""
    if not wanted or current == wanted:
        return ""
    if wanted in available:
        return wanted
    prefix = f"{wanted.replace('.', '-')}-"
    if current.startswith(prefix):
        return ""
    return next((val for val in available if val.startswith(prefix)), "")


def _acp_usage_tuple(
    input_total: int, output: int, cache_read: int, cache_write: int
) -> Usage:
    """Builds a :class:`Usage` from Devin ACP totals, keeping uncached input separate."""
    uncached = max(0, input_total - cache_read - cache_write)
    tokens: dict[str, float] = {}
    if uncached > 0:
        tokens["input"] = float(uncached)
    if output > 0:
        tokens["output"] = float(output)
    if cache_read > 0:
        tokens["cache_read"] = float(cache_read)
    if cache_write > 0:
        tokens["cache_write"] = float(cache_write)
    return Usage(tokens)


def _acp_usage(counted: dict[str, Any]) -> Usage:
    """Converts Devin ACP's `usage` payload into Humanize's token breakdown.

    In Devin ACP's `session/prompt` result, `totalTokens == inputTokens + outputTokens` and
    `inputTokens` includes `cachedReadTokens` (and any `cachedWriteTokens`). Subtracting the
    cache counts yields uncached input tokens so cached tokens are never double-counted.
    """
    return _acp_usage_tuple(
        _int(counted.get("inputTokens")),
        _int(counted.get("outputTokens")),
        _int(counted.get("cachedReadTokens")),
        _int(counted.get("cachedWriteTokens")),
    )


def _int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)


def _message_id(update: dict[str, Any]) -> str:
    raw = update.get("messageId")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    meta = update.get("_meta")
    if isinstance(meta, dict):
        nested = cast("dict[str, Any]", meta).get("cognition.ai/messageId")
        if isinstance(nested, str) and nested.strip():
            return nested.strip()
    return ""


def _left(proc: subprocess.Popen[str], held: list[str]) -> str:
    """Reads remaining stderr briefly when the process exits before answering a handshake."""

    def reading() -> None:
        with contextlib.suppress(OSError, ValueError):
            if proc.stderr is not None:
                held.append(proc.stderr.read())

    reader = threading.Thread(target=reading, daemon=True)
    reader.start()
    reader.join(timeout=_WAITING)
    return "".join(held).strip()


def _permits(params: dict[str, Any], *, granted: bool) -> dict[str, Any]:
    """Answers an ACP `session/request_permission` by option kind."""
    offered = [
        cast("dict[str, Any]", one)
        for one in cast("list[Any]", params.get("options") or [])
        if isinstance(one, dict)
    ]
    chosen = next(
        (
            one
            for kind in (_GRANTS if granted else _REFUSES)
            for one in offered
            if one.get("kind") == kind
        ),
        None,
    )
    if chosen is None and granted:
        chosen = next(
            (one for one in offered if not str(one.get("kind", "")).endswith(_ALWAYS)),
            None,
        )
    if chosen is None:
        return {"outcome": "cancelled"}
    return {"outcome": "selected", "optionId": str(chosen.get("optionId"))}


def _parsed(line: str) -> dict[str, Any] | None:
    try:
        said: object = json.loads(line)
    except ValueError:
        return None
    return cast("dict[str, Any]", said) if isinstance(said, dict) else None


def _why(error: object) -> str:
    if isinstance(error, dict):
        held = cast("dict[str, Any]", error)
        message = held.get("message")
        data = held.get("data")
        if message and data:
            return f"{message}: {data}"
        if message:
            return str(message)
    return json.dumps(error)


def _called(said: dict[str, Any]) -> str:
    """Formats one ACP `tool_call` with the real tool name first for `PRE_TOOL_USE` hooks."""
    meta = said.get("_meta")
    inference_name = (
        str(cast("dict[str, Any]", meta).get("cognition.ai/inferenceToolName") or "")
        if isinstance(meta, dict)
        else ""
    )
    raw: object = said.get("rawInput")
    given = cast("dict[str, Any]", raw) if isinstance(raw, dict) else {}
    named = inference_name or str(
        said.get("toolName") or said.get("title") or said.get("kind") or "tool"
    )
    about = next(
        (
            str(value)
            for value in (said.get("title"), *given.values())
            if isinstance(value, str) and value.strip() and value != named
        ),
        "",
    )
    return f"{named} {about}".strip()[:120]
