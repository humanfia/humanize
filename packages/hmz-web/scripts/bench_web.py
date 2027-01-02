"""Synthetic responsiveness benchmark for the Humanize web UI (#219).

Serves `packages/hmz-web/src/hmz/web/static/` over local HTTP and intercepts
WebSocket `/rpc` in Playwright with deterministic synthetic data:
  - 1,000 epics across 10 workspaces
  - 1 featured epic (`epic-0000`) with 50 agents, 100 sessions, 400 turns, and 75 handovers

Runs under Chromium CDP CPU throttling (default: 4x) to measure first-render
budget, 1,000-epic sidebar expansion/redraw/scroll smoothness, and 50-agent live
epic graph first render, incremental updates, drag/pan, and zoom.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

from playwright.sync_api import sync_playwright

if TYPE_CHECKING:
    from playwright.sync_api import Page, WebSocketRoute

_MIME: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".json": "application/json",
}

_POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; frame-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)

_CHUNK_BYTES = 1 << 16
_ROOT_FLOW_AGENTS = 35
_FRAME_33_MS = 33.3
_FRAME_50_MS = 50.0
_ZOOM_IN_STEPS = 8
_ZOOM_TOTAL_STEPS = 15
_DEFAULT_STATIC = Path(__file__).resolve().parents[1] / "src" / "hmz" / "web" / "static"


def make_static_server(
    static_dir: Path, here: str = "/w/proj-0"
) -> tuple[ThreadingHTTPServer, str]:
    """Starts a local HTTP server for static web assets and `/here`."""
    resolved = static_dir.resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            _ = (format, args)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/here":
                body = json.dumps({"here": here}).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            rel = "index.html" if path in {"", "/"} else path.lstrip("/")
            target = (resolved / rel).resolve()
            if not target.is_relative_to(resolved) or not target.is_file():
                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()
                return

            body = target.read_bytes()
            ctype = _MIME.get(target.suffix.lower(), "application/octet-stream")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if rel == "index.html":
                self.send_header("Content-Security-Policy", _POLICY)
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    raw_host = server.server_address[0]
    port = int(server.server_address[1])
    host_str = (
        raw_host.decode("ascii") if isinstance(raw_host, bytes) else str(raw_host)
    )
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    ).start()
    return server, f"http://{host_str}:{port}"


def build_fixture(
    epic_count: int = 1000, agent_count: int = 50, workspace_count: int = 10
) -> dict[str, Any]:
    """Generates deterministic synthetic RPC payloads."""
    base_ts = 1765000000
    workspaces = [
        {
            "path": f"/w/proj-{i}",
            "there": True,
            "epics": epic_count // workspace_count,
            "chats": 0,
            "running": i == 0,
        }
        for i in range(workspace_count)
    ]
    big_agents = [
        {
            "name": f"agent-{i:02d}",
            "role": f"role-{i % 10}",
            "runs": "claude/claude-sonnet-4-5",
        }
        for i in range(agent_count)
    ]

    big_sessions: list[dict[str, Any]] = []
    big_trace: list[dict[str, Any]] = []
    t_cursor = float(base_ts)
    for i in range(agent_count):
        agent_name = f"agent-{i:02d}"
        flow_name = "ralph" if i < _ROOT_FLOW_AGENTS else "review"
        for s_idx in range(1, 3):
            ident = f"sess-{i:02d}-{s_idx}"
            big_sessions.append(
                {
                    "agent": agent_name,
                    "backend": "claude",
                    "provider": "anthropic",
                    "ident": ident,
                    "flow": flow_name,
                    "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t_cursor)),
                }
            )
            actions: list[dict[str, Any]] = []
            for turn_i in range(4):
                actions.append(
                    {
                        "category": "turn",
                        "start": t_cursor,
                        "seconds": 12.0 + (turn_i * 3.0),
                        "text": f"{agent_name} turn {turn_i + 1}",
                    }
                )
                t_cursor += 15.0
            big_trace.append(
                {"key": f"claude:{ident}", "agent": agent_name, "actions": actions}
            )

    handovers: list[dict[str, Any]] = [
        {"from": f"agent-{i:02d}", "to": f"agent-{i + 1:02d}", "count": (i % 5) + 1}
        for i in range(agent_count - 1)
    ]
    handovers.extend(
        {"from": f"agent-{i + 5:02d}", "to": f"agent-{i:02d}", "count": 2}
        for i in range(min(26, max(0, agent_count - 5)))
    )

    states = ["done", "done", "done", "stopped", "failed", "budget"]
    runs: list[dict[str, Any]] = []
    for idx in range(epic_count):
        ws = f"/w/proj-{idx % workspace_count}"
        began_ts = base_ts - idx * 120
        ended_ts = began_ts + 90
        is_big = idx == 0
        runs.append(
            {
                "name": f"epic-{idx:04d}",
                "workspace": ws,
                "task": (
                    f"Optimize pipeline stage #{idx:04d} across distributed workers"
                    " and verify latency"
                ),
                "kind": "flow",
                "flow": "ralph" if idx % 3 else "goal",
                "how": "running" if is_big else states[idx % len(states)],
                "held": is_big,
                "slot": "main" if is_big else "",
                "began": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(began_ts)),
                "ended": (
                    None
                    if is_big
                    else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ended_ts))
                ),
                "asking": [],
                "resumable": not is_big,
                "agents": (
                    big_agents
                    if is_big
                    else [{"name": "coder", "role": "coder", "runs": "claude/sonnet"}]
                ),
            }
        )

    big_detail = {
        **runs[0],
        "sessions": big_sessions,
        "spent": {"money": "$1.42", "tokens": 125000},
        "picks_up": False,
        "used": [],
        "calls": [],
        "params": {},
        "budget": {},
        "backed": {},
    }
    return {
        "base_ts": base_ts,
        "workspaces": workspaces,
        "runs": runs,
        "big_detail": big_detail,
        "big_trace": big_trace,
        "big_agents": big_agents,
        "handovers": handovers,
    }


class MockRpcBridge:
    """Intercepts `/rpc` WebSocket binary JSON-RPC frames with synthetic payloads."""

    def __init__(
        self,
        fixture: dict[str, Any],
        *,
        honor_limit: bool = True,
        live_big_epic: bool = False,
    ) -> None:
        self.fixture = fixture
        self.honor_limit = honor_limit
        self.live_big_epic = live_big_epic
        self.ws: WebSocketRoute | None = None
        self.epic_sub = ""
        self.tick = 0

    def attach_to(self, page: Page) -> None:
        """Routes `/rpc` on the given page through this synthetic bridge."""
        page.route_web_socket("**/rpc", self._on_ws)

    def _send(self, payload: dict[str, Any]) -> None:
        if self.ws is None:
            return
        self.ws.send(
            (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        )

    def _send_batch(
        self, payloads: list[dict[str, Any]], chunk_bytes: int = _CHUNK_BYTES
    ) -> None:
        if self.ws is None:
            return
        buf = bytearray()
        for payload in payloads:
            line = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
            if buf and len(buf) + len(line) > chunk_bytes:
                self.ws.send(bytes(buf))
                buf.clear()
            buf.extend(line)
        if buf:
            self.ws.send(bytes(buf))

    def push_live_figures(self, active_idx: int) -> None:
        """Pushes a live `figures` update toggling working status and token counts."""
        if not self.epic_sub:
            return
        self.tick += 1
        big_agents: list[dict[str, Any]] = self.fixture["big_agents"]
        count = len(big_agents)
        agents_fig: list[dict[str, Any]] = []
        sessions_fig: list[dict[str, Any]] = []
        for i, agent in enumerate(big_agents):
            working = i == (active_idx % count)
            agents_fig.append(
                {
                    "name": agent["name"],
                    "working": working,
                    "lasting": f"{10 + self.tick}s",
                    "turns": 8 + (self.tick if working else 0),
                    "tokens": f"{(i + 1) * 1200 + self.tick * 37}",
                    "under": [],
                }
            )
            sessions_fig.append({"name": f"{agent['name']}/1", "working": working})
            sessions_fig.append({"name": f"{agent['name']}/2", "working": False})
        latest_from = f"agent-{active_idx % count:02d}"
        latest_to = f"agent-{(active_idx + 1) % count:02d}"
        self._send(
            {
                "jsonrpc": "2.0",
                "method": "epic.event",
                "params": {
                    "sub": self.epic_sub,
                    "message": {
                        "type": "figures",
                        "agents": agents_fig,
                        "sessions": sessions_fig,
                        "handovers": self.fixture["handovers"],
                        "latest": [latest_from, latest_to],
                        "tally": ["50 agents", f"${1.42 + self.tick * 0.01:.2f}"],
                    },
                },
            }
        )

    def _on_ws(self, ws: WebSocketRoute) -> None:
        self.ws = ws
        buf = bytearray()

        def on_message(msg: str | bytes) -> None:
            buf.extend(msg.encode("utf-8") if isinstance(msg, str) else msg)
            while (nl := buf.find(b"\n")) >= 0:
                raw = bytes(buf[:nl])
                del buf[: nl + 1]
                if raw.strip():
                    self._handle(json.loads(raw))

        ws.on_message(on_message)

    def _handle(self, req: dict[str, Any]) -> None:
        method = str(req.get("method", ""))
        params: dict[str, Any] = req.get("params") or {}
        req_id = req.get("id")
        if req_id is None:
            return

        def ok(result: Any) -> None:
            self._send({"jsonrpc": "2.0", "id": req_id, "result": result})

        if method == "session.hello":
            ok(
                {
                    "protocol": "4.16.0",
                    "machine": "bench-host",
                    "version": "0.0.0",
                    "newer": "",
                }
            )
        elif method == "workspaces.list":
            ok({"workspaces": self.fixture["workspaces"]})
        elif method == "chat.list":
            ok(
                {
                    "chats": [],
                    "total": 0,
                    "offset": 0,
                    "limit": int(params.get("limit", 60)),
                }
            )
        elif method == "runs.list":
            limit = int(params.get("limit", 60))
            runs: list[dict[str, Any]] = self.fixture["runs"]
            sliced = runs[:limit] if self.honor_limit else runs
            ok(
                {
                    "runs": sliced,
                    "total": len(runs),
                    "offset": 0,
                    "limit": limit if self.honor_limit else len(runs),
                    "counts": {},
                    "flows": ["ralph", "goal"],
                }
            )
        elif method == "runs.get":
            name = str(params.get("name", ""))
            if name == "epic-0000":
                detail = dict(self.fixture["big_detail"])
                detail["held"] = self.live_big_epic
                detail["how"] = "running" if self.live_big_epic else "done"
                ok(detail)
            else:
                ok(
                    {
                        **self.fixture["runs"][0],
                        "name": name,
                        "sessions": [],
                        "used": [],
                        "calls": [],
                        "params": {},
                        "budget": {},
                        "backed": {},
                    }
                )
        elif method == "runs.trace":
            ok({"sessions": self.fixture["big_trace"]})
        elif method == "runs.artifacts":
            ok({"artifacts": []})
        elif method == "btw.list":
            ok({"asides": []})
        elif method == "notices.list":
            ok({"notices": []})
        elif method == "hosts.running":
            running = (
                [
                    {
                        "state": "running",
                        "run": 1,
                        "kind": "flow",
                        "flow": "ralph",
                        "workspace": "/w/proj-0",
                        "slot": "main",
                        "epic": "epic-0000",
                    }
                ]
                if self.live_big_epic
                else []
            )
            ok({"running": running})
        elif method == "hosts.list":
            ok({"hosts": []})
        elif method == "settings.get":
            ok({"harness_sessions": False})
        elif method == "flowverses.list":
            ok({"updates": [], "verses": []})
        elif method == "harnessdrivers.list":
            ok({"drivers": [{"id": "claude", "name": "Claude Code"}]})
        elif method == "notices.subscribe":
            ok({"sub": "notice-1", "last": 0})
        elif method == "epic.attach":
            self._handle_attach(ok)
        else:
            ok({})

    def _handle_attach(self, ok: Any) -> None:
        self.epic_sub = "epic-sub-1"
        ok({"sub": self.epic_sub})
        base_ts = float(self.fixture["base_ts"])
        big_agents: list[dict[str, Any]] = self.fixture["big_agents"]
        roles = [a["name"] for a in big_agents]
        msgs: list[dict[str, Any]] = [
            {"type": "welcome", "epoch": "ep-1", "client": "web-1"},
            {
                "type": "run",
                "run": 1,
                "state": "running",
                "epic": "epic-0000",
                "flow": "ralph",
            },
            {
                "type": "started",
                "run": 1,
                "seq": 1,
                "flow": "ralph",
                "task": self.fixture["big_detail"]["task"],
                "at": base_ts,
                "began": 0.0,
                "roles": roles,
                "names": {r: r for r in roles},
                "agents": dict.fromkeys(roles, "claude/claude-sonnet-4-5"),
                "outworlders": [],
            },
        ]
        seq = 2
        t_cur = base_ts
        for agent in big_agents:
            for s_idx in range(1, 3):
                s_key = f"{agent['name']}/{s_idx}"
                msgs.append(
                    {
                        "type": "opened",
                        "run": 1,
                        "seq": seq,
                        "key": s_key,
                        "agent": agent["name"],
                        "role": agent["role"],
                        "cli": "claude",
                        "model": "claude-sonnet-4-5",
                        "person": False,
                    }
                )
                seq += 1
                for _ in range(4):
                    msgs.append(
                        {
                            "type": "event",
                            "run": 1,
                            "seq": seq,
                            "session": s_key,
                            "kind": "begins",
                            "at": t_cur,
                            "cli": "claude",
                            "model": "claude-sonnet-4-5",
                        }
                    )
                    seq += 1
                    msgs.append(
                        {
                            "type": "event",
                            "run": 1,
                            "seq": seq,
                            "session": s_key,
                            "kind": "ends",
                            "at": t_cur + 12.0,
                            "cli": "claude",
                            "model": "claude-sonnet-4-5",
                        }
                    )
                    seq += 1
                    t_cur += 15.0
        batch = [
            {
                "jsonrpc": "2.0",
                "method": "epic.event",
                "params": {"sub": self.epic_sub, "message": m},
            }
            for m in msgs
        ]
        self._send_batch(batch)
        self.push_live_figures(0)
        self._send(
            {
                "jsonrpc": "2.0",
                "method": "epic.event",
                "params": {"sub": self.epic_sub, "message": {"type": "live"}},
            }
        )


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _summarize_frames(deltas: list[float]) -> dict[str, Any]:
    if not deltas:
        return {
            "frames": 0,
            "fps": 0.0,
            "p50_ms": 0.0,
            "p95_ms": 0.0,
            "max_ms": 0.0,
            "over_33ms": 0,
            "over_50ms": 0,
        }
    total_ms = sum(deltas)
    fps = round((len(deltas) / total_ms) * 1000.0, 1) if total_ms > 0 else 0.0
    return {
        "frames": len(deltas),
        "fps": fps,
        "p50_ms": round(statistics.median(deltas), 2),
        "p95_ms": _percentile(deltas, 95),
        "max_ms": round(max(deltas), 2),
        "over_33ms": sum(1 for d in deltas if d > _FRAME_33_MS),
        "over_50ms": sum(1 for d in deltas if d > _FRAME_50_MS),
    }


def _start_raf_probe(page: Page) -> None:
    page.evaluate(
        """() => {
          window.__benchFrames = [];
          window.__benchRafActive = true;
          let last = performance.now();
          const step = (now) => {
            if (!window.__benchRafActive) return;
            window.__benchFrames.push(now - last);
            last = now;
            requestAnimationFrame(step);
          };
          requestAnimationFrame(step);
        }"""
    )


def _stop_raf_probe(page: Page) -> list[float]:
    frames: list[float] = page.evaluate(
        """() => {
          window.__benchRafActive = false;
          return window.__benchFrames.slice(1);
        }"""
    )
    return frames


def _throttle_cpu(page: Page, rate: int) -> None:
    cdp: Any = page.context.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})


def _wait_two_frames(page: Page) -> None:
    page.evaluate(
        "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
    )


def run_once(
    static_dir: Path,
    *,
    cpu_rate: int = 4,
    epics: int = 1000,
    agents: int = 50,
    channel: str | None = "chrome",
) -> dict[str, Any]:
    """Runs one full 3-scenario pass against `static_dir` and returns metrics."""
    fixture = build_fixture(epic_count=epics, agent_count=agents)
    server, base_url = make_static_server(static_dir)
    errors: list[str] = []
    results: dict[str, Any] = {
        "config": {
            "epics": epics,
            "agents": agents,
            "cpu_throttle": cpu_rate,
            "viewport": "1280x860",
        },
        "scenarios": {},
        "errors": errors,
    }

    def monitor(page: Page) -> None:
        page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
        page.on(
            "console",
            lambda msg: (
                errors.append(f"console.{msg.type}: {msg.text}")
                if msg.type == "error"
                else None
            ),
        )

    try:
        with sync_playwright() as pw:
            launch_kwargs: dict[str, Any] = {
                "headless": True,
                "args": ["--disable-lcd-text"],
            }
            if channel:
                launch_kwargs["channel"] = channel
            browser = pw.chromium.launch(**launch_kwargs)
            results["config"]["browser"] = browser.version
            try:
                # Scenario 1: Default pagination + 50-agent written epic
                ctx1 = browser.new_context(
                    viewport={"width": 1280, "height": 860}, locale="en-US"
                )
                page1 = ctx1.new_page()
                monitor(page1)
                _throttle_cpu(page1, cpu_rate)
                MockRpcBridge(fixture, honor_limit=True, live_big_epic=False).attach_to(
                    page1
                )

                t0 = time.perf_counter()
                page1.goto(f"{base_url}/#/epics/epic-0000")
                page1.wait_for_function(
                    f"() => document.querySelectorAll('[data-hmz=graph-agent]').length === {agents}"
                    " && document.querySelectorAll('[data-hmz=epic]').length > 0"
                    " && document.querySelectorAll('svg.edges g.edge').length > 0",
                    timeout=30000,
                )
                _wait_two_frames(page1)
                first_paged_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                dom1: dict[str, Any] = page1.evaluate(
                    """() => {
                      const q = (s) => document.querySelectorAll(s).length;
                      const nav = document.querySelector('[data-hmz=epics]');
                      const gr = document.querySelector('[data-hmz=graph]');
                      return {
                        totalDomNodes: q('*'),
                        sidebarDomNodes: nav ? nav.querySelectorAll('*').length : 0,
                        sidebarRows: q('[data-hmz=epics] .side-item'),
                        graphDomNodes: gr ? gr.querySelectorAll('*').length : 0,
                        graphAgents: q('[data-hmz=graph-agent]'),
                        graphEdges: q('svg.edges g.edge'),
                        graphCapsules: q('[data-hmz=graph] .capsule'),
                      };
                    }"""
                )
                results["scenarios"]["first_load_default_pagination"] = {
                    "first_render_ms": first_paged_ms,
                    **dom1,
                }
                ctx1.close()

                # Scenario 2: 1,000 epics expanded in sidebar
                ctx2 = browser.new_context(
                    viewport={"width": 1280, "height": 860}, locale="en-US"
                )
                ctx2.add_init_script(
                    "localStorage.setItem('hmz-list', JSON.stringify("
                    "{group:'none',sort:'updated',chats:true,epics:true}));"
                )
                page2 = ctx2.new_page()
                monitor(page2)
                _throttle_cpu(page2, cpu_rate)
                MockRpcBridge(
                    fixture, honor_limit=False, live_big_epic=False
                ).attach_to(page2)

                t0 = time.perf_counter()
                page2.goto(f"{base_url}/#/epics/epic-0000")
                page2.locator("[data-hmz=graph-agent]").nth(agents - 1).wait_for(
                    state="attached"
                )
                page2.locator("[data-hmz=group-more]").wait_for(state="attached")
                _wait_two_frames(page2)
                first_1000_ms = round((time.perf_counter() - t0) * 1000.0, 1)

                t_expand = time.perf_counter()
                page2.locator("[data-hmz=group-more]").click()
                page2.locator("[data-hmz=group-more]").wait_for(state="detached")
                _wait_two_frames(page2)
                expand_ms = round((time.perf_counter() - t_expand) * 1000.0, 1)

                dom2: dict[str, Any] = page2.evaluate(
                    """() => {
                      const q = (s) => document.querySelectorAll(s).length;
                      const nav = document.querySelector('[data-hmz=epics]');
                      return {
                        totalDomNodes: q('*'),
                        sidebarDomNodes: nav ? nav.querySelectorAll('*').length : 0,
                        sidebarEpicRows: q('[data-hmz=epics] .side-item[data-epic]'),
                        sidebarTotalItems: q('[data-hmz=epics] .side-item'),
                      };
                    }"""
                )
                redraw_times: list[float] = page2.evaluate(
                    """async () => {
                      const samples = [];
                      for (let i = 0; i < 5; i++) {
                        const t0 = performance.now();
                        window.dispatchEvent(new CustomEvent('hmz:list'));
                        await new Promise(r => requestAnimationFrame(r));
                        samples.push(performance.now() - t0);
                      }
                      return samples;
                    }"""
                )
                redraw_mut_times: list[float] = page2.evaluate(
                    """async () => {
                      const samples = [];
                      for (let i = 0; i < 5; i++) {
                        if (i % 2 === 0) {
                          localStorage.setItem('hmz-unread', JSON.stringify(['local epic-0001']));
                        } else {
                          localStorage.removeItem('hmz-unread');
                        }
                        const t0 = performance.now();
                        window.dispatchEvent(new CustomEvent('hmz:list'));
                        await new Promise(r => requestAnimationFrame(r));
                        samples.push(performance.now() - t0);
                      }
                      localStorage.removeItem('hmz-unread');
                      window.dispatchEvent(new CustomEvent('hmz:list'));
                      return samples;
                    }"""
                )
                side_box = page2.locator(".side-scroll").bounding_box()
                if side_box is None:
                    raise RuntimeError("sidebar scroller missing")
                page2.mouse.move(
                    side_box["x"] + side_box["width"] / 2,
                    side_box["y"] + side_box["height"] / 2,
                )
                _start_raf_probe(page2)
                for _ in range(35):
                    page2.mouse.wheel(0, 320)
                    page2.wait_for_timeout(16)
                page2.wait_for_timeout(100)
                scroll_frames = _stop_raf_probe(page2)
                scroll_top: float = page2.evaluate(
                    "() => document.querySelector('.side-scroll').scrollTop"
                )
                page2.locator(".side-scroll").evaluate(
                    "el => el.scrollTop = el.scrollHeight"
                )
                last_item = page2.locator(f".side-item[data-epic=epic-{epics - 1:04d}]")
                last_item.scroll_into_view_if_needed()
                reached_ok: bool = last_item.evaluate(
                    "el => el.getBoundingClientRect().top"
                    " < el.closest('.side-scroll').getBoundingClientRect().bottom"
                )
                if not reached_ok:
                    errors.append("last epic row was not reachable after scroll")
                results["scenarios"]["sidebar_1000_epics"] = {
                    "first_load_before_expand_ms": first_1000_ms,
                    "expand_to_1000_ms": expand_ms,
                    "redraw_p50_ms": round(statistics.median(redraw_times), 2),
                    "redraw_max_ms": round(max(redraw_times), 2),
                    "redraw_mutating_p50_ms": round(
                        statistics.median(redraw_mut_times), 2
                    ),
                    "redraw_mutating_max_ms": round(max(redraw_mut_times), 2),
                    "scroll_top_px": round(scroll_top, 1),
                    "scroll": _summarize_frames(scroll_frames),
                    "lastEpicReached": epics - 1 if reached_ok else -1,
                    **dom2,
                }
                ctx2.close()

                # Scenario 3: 50-agent LIVE epic graph
                ctx3 = browser.new_context(
                    viewport={"width": 1280, "height": 860}, locale="en-US"
                )
                page3 = ctx3.new_page()
                monitor(page3)
                _throttle_cpu(page3, cpu_rate)
                bridge3 = MockRpcBridge(fixture, honor_limit=True, live_big_epic=True)
                bridge3.attach_to(page3)

                t0 = time.perf_counter()
                page3.goto(f"{base_url}/#/epics/epic-0000")
                page3.wait_for_function(
                    f"() => document.querySelectorAll('[data-hmz=graph-agent]').length === {agents}"
                    " && document.querySelectorAll('svg.edges g.edge').length > 0",
                    timeout=30000,
                )
                _wait_two_frames(page3)
                live_first_ms = round((time.perf_counter() - t0) * 1000.0, 1)

                page3.evaluate(
                    """() => {
                      const sel = '[data-hmz=graph-agent]';
                      window.__initialAgents = [...document.querySelectorAll(sel)];
                      window.__graphAdded = 0;
                      window.__graphRemoved = 0;
                      window.__mo = new MutationObserver((muts) => {
                        for (const m of muts) {
                          window.__graphAdded += m.addedNodes.length;
                          window.__graphRemoved += m.removedNodes.length;
                        }
                      });
                      const stage = document.querySelector('[data-hmz=graph] .stage');
                      window.__mo.observe(stage, { childList: true, subtree: true });
                    }"""
                )
                update_durations: list[float] = []
                for step in range(1, 11):
                    t_u = time.perf_counter()
                    bridge3.push_live_figures(step)
                    target_agent = f"agent-{step % agents:02d}"
                    page3.wait_for_function(
                        f"() => document.querySelector('[data-agent=\"{target_agent}\"]')"
                        "?.classList.contains('working') === true",
                        timeout=10000,
                    )
                    page3.evaluate("() => new Promise(r => requestAnimationFrame(r))")
                    update_durations.append((time.perf_counter() - t_u) * 1000.0)

                mut_stats: dict[str, Any] = page3.evaluate(
                    """() => {
                      window.__mo.disconnect();
                      const reused = window.__initialAgents.filter((el) => el.isConnected).length;
                      return {
                        agentNodesCount: document.querySelectorAll('[data-hmz=graph-agent]').length,
                        agentNodesReusedAfter10Updates: reused,
                        stageAddedNodesAcross10Updates: window.__graphAdded,
                        stageRemovedNodesAcross10Updates: window.__graphRemoved,
                      };
                    }"""
                )
                g_box = page3.locator("[data-hmz=graph]").bounding_box()
                if g_box is None:
                    raise RuntimeError("graph canvas missing")
                cx = g_box["x"] + g_box["width"] / 2
                cy = g_box["y"] + g_box["height"] / 2
                page3.mouse.move(cx, cy)
                page3.mouse.down()
                _start_raf_probe(page3)
                for step in range(1, 31):
                    page3.mouse.move(cx + step * 8, cy + step * 5)
                    page3.wait_for_timeout(16)
                page3.mouse.up()
                page3.wait_for_timeout(80)
                drag_frames = _stop_raf_probe(page3)

                page3.mouse.move(cx, cy)
                _start_raf_probe(page3)
                for step in range(_ZOOM_TOTAL_STEPS):
                    page3.mouse.wheel(0, -120 if step < _ZOOM_IN_STEPS else 120)
                    page3.wait_for_timeout(20)
                page3.wait_for_timeout(80)
                zoom_frames = _stop_raf_probe(page3)

                results["scenarios"]["graph_50_agents_live"] = {
                    "first_render_ms": live_first_ms,
                    "live_update_p50_ms": round(statistics.median(update_durations), 2),
                    "live_update_p95_ms": _percentile(update_durations, 95),
                    "live_update_max_ms": round(max(update_durations), 2),
                    "drag": _summarize_frames(drag_frames),
                    "zoom": _summarize_frames(zoom_frames),
                    **mut_stats,
                }
                ctx3.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()

    return results


def _aggregate(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Computes median and [min, max] range across multiple benchmark runs."""

    def stat(values: list[float]) -> dict[str, float]:
        return {
            "median": round(statistics.median(values), 2),
            "min": round(min(values), 2),
            "max": round(max(values), 2),
        }

    s1 = [r["scenarios"]["first_load_default_pagination"] for r in samples]
    s2 = [r["scenarios"]["sidebar_1000_epics"] for r in samples]
    s3 = [r["scenarios"]["graph_50_agents_live"] for r in samples]
    return {
        "runs": len(samples),
        "config": samples[-1]["config"],
        "errors": [err for r in samples for err in r["errors"]],
        "summary": {
            "first_load_default_pagination": {
                "first_render_ms": stat([x["first_render_ms"] for x in s1]),
                "sidebarDomNodes": s1[-1]["sidebarDomNodes"],
                "graphDomNodes": s1[-1]["graphDomNodes"],
            },
            "sidebar_1000_epics": {
                "first_load_before_expand_ms": stat(
                    [x["first_load_before_expand_ms"] for x in s2]
                ),
                "expand_to_1000_ms": stat([x["expand_to_1000_ms"] for x in s2]),
                "redraw_p50_ms": stat([x["redraw_p50_ms"] for x in s2]),
                "redraw_mutating_p50_ms": stat(
                    [x["redraw_mutating_p50_ms"] for x in s2]
                ),
                "scroll_fps": stat([x["scroll"]["fps"] for x in s2]),
                "scroll_p95_ms": stat([x["scroll"]["p95_ms"] for x in s2]),
                "sidebarDomNodes": s2[-1]["sidebarDomNodes"],
                "sidebarEpicRows": s2[-1]["sidebarEpicRows"],
                "lastEpicReached": s2[-1]["lastEpicReached"],
            },
            "graph_50_agents_live": {
                "first_render_ms": stat([x["first_render_ms"] for x in s3]),
                "live_update_p50_ms": stat([x["live_update_p50_ms"] for x in s3]),
                "drag_fps": stat([x["drag"]["fps"] for x in s3]),
                "drag_p95_ms": stat([x["drag"]["p95_ms"] for x in s3]),
                "zoom_fps": stat([x["zoom"]["fps"] for x in s3]),
                "zoom_p95_ms": stat([x["zoom"]["p95_ms"] for x in s3]),
                "agentNodesReusedAfter10Updates": s3[-1][
                    "agentNodesReusedAfter10Updates"
                ],
                "stageAddedNodesAcross10Updates": s3[-1][
                    "stageAddedNodesAcross10Updates"
                ],
                "stageRemovedNodesAcross10Updates": s3[-1][
                    "stageRemovedNodesAcross10Updates"
                ],
            },
        },
        "samples": samples,
    }


def main() -> int:
    """CLI entrypoint for the web responsiveness benchmark."""
    parser = argparse.ArgumentParser(description="Benchmark Humanize web UI (#219)")
    parser.add_argument("--static-dir", type=Path, default=_DEFAULT_STATIC)
    parser.add_argument("--cpu-rate", type=int, default=4)
    parser.add_argument("--epics", type=int, default=1000)
    parser.add_argument("--agents", type=int, default=50)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--channel", type=str, default="chrome")
    parser.add_argument("--budget-ms", type=float, default=0.0)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    channel = args.channel or None
    samples = [
        run_once(
            args.static_dir,
            cpu_rate=args.cpu_rate,
            epics=args.epics,
            agents=args.agents,
            channel=channel,
        )
        for _ in range(args.runs)
    ]
    payload: dict[str, Any] = samples[0] if args.runs == 1 else _aggregate(samples)
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")

    errors = payload["errors"]
    if errors:
        print(f"Benchmark recorded {len(errors)} error(s): {errors}", file=sys.stderr)
        return 1

    if args.budget_ms > 0:
        live_ms = (
            payload["summary"]["graph_50_agents_live"]["first_render_ms"]["median"]
            if args.runs > 1
            else payload["scenarios"]["graph_50_agents_live"]["first_render_ms"]
        )
        if live_ms > args.budget_ms:
            print(
                f"First-render budget exceeded: {live_ms} ms > {args.budget_ms} ms",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
