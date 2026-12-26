"""``hmz doctor`` -- diagnose local installation, sockets, connectors, and controller health."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from .parsing import Parser
from .tree import DONE, REFUSED, UNREACHED
from .version import installed_packages

__all__ = ["doctor"]


def _check_packages() -> dict[str, Any]:
    from hmz.cli._internal.reach import daemon as daemon_bin

    pkgs = installed_packages()
    optional = {
        "daemon": daemon_bin.found() is not None,
        "tui": importlib.util.find_spec("hmz.tui") is not None,
        "web": importlib.util.find_spec("hmz.web") is not None,
    }
    present = [name for name, ok in optional.items() if ok]
    return {
        "name": "packages",
        "status": "ok",
        "summary": f"installed: {', '.join(present) or 'core only'}",
        "packages": pkgs,
        "components": optional,
    }


def _check_connectors() -> dict[str, Any]:
    from hmz.cli._internal.reach import connector as connector_bin

    binary = connector_bin.found()
    if binary is not None:
        return {
            "name": "connectors",
            "status": "ok",
            "summary": f"hmz-connector found at {binary} (stdio, tcp, p2p)",
            "path": str(binary),
            "connectors": ["p2p", "stdio", "tcp"],
        }
    return {
        "name": "connectors",
        "status": "warn",
        "summary": "hmz-connector binary not found on PATH",
        "connectors": [],
    }


def _check_sockets() -> dict[str, Any]:
    from hmz.cli._internal import places, where

    try:
        runtime_dir = places.machine()
        daemon_sock = where.at() / where.SOCKET
    except OSError as why:
        return {"name": "sockets", "status": "fail", "summary": str(why)}
    ingress_sock = runtime_dir / "ingress.sock"
    coganchor_sock = runtime_dir / "coganchor.sock"
    sockets = {
        "daemon.sock": {"path": str(daemon_sock), "exists": daemon_sock.exists()},
        "ingress.sock": {"path": str(ingress_sock), "exists": ingress_sock.exists()},
        "coganchor.sock": {
            "path": str(coganchor_sock),
            "exists": coganchor_sock.exists(),
        },
    }
    present = [name for name, info in sockets.items() if info["exists"]]
    return {
        "name": "sockets",
        "status": "ok" if present else "warn",
        "summary": (
            f"present: {', '.join(present)}"
            if present
            else f"no sockets found in {runtime_dir}"
        ),
        "sockets": sockets,
    }


def _check_coganchor() -> dict[str, Any]:
    binary = shutil.which("coganchor")
    if binary:
        return {
            "name": "coganchor",
            "status": "ok",
            "summary": f"found at {binary}",
            "path": binary,
        }
    return {
        "name": "coganchor",
        "status": "warn",
        "summary": "coganchor binary not found on PATH",
    }


def _check_service() -> dict[str, Any]:
    if sys.platform == "darwin":
        at = Path.home() / "Library" / "LaunchAgents" / "ai.humanfia.hmz.daemon.plist"
    elif sys.platform.startswith("linux"):
        from hmz.cli._internal.where import configured, unit_path

        at = unit_path(configured())
    else:
        return {
            "name": "service",
            "status": "warn",
            "summary": f"login service not supported on {sys.platform}",
        }
    installed = at.exists()
    return {
        "name": "service",
        "status": "ok" if installed else "warn",
        "summary": f"installed at {at}" if installed else "not installed",
        "path": str(at),
        "installed": installed,
    }


def _check_controller(target: str) -> tuple[dict[str, Any], bool]:
    """Checks reachability of the local or named controller.

    Returns:
      A tuple of (check dict, reachable bool).
    """
    from hmz.sdk.client import Client

    label = target or "local"
    try:
        client = (
            Client.local(kind="cli")
            if label == "local"
            else Client.named(label, kind="cli")
        )
        with client:
            return (
                {
                    "name": "controller",
                    "status": "ok",
                    "summary": f"reachable ({label})",
                    "target": label,
                },
                True,
            )
    except LookupError:
        return (
            {
                "name": "controller",
                "status": "fail",
                "summary": f"unknown target {label}",
                "target": label,
            },
            False,
        )
    except OSError as why:
        return (
            {
                "name": "controller",
                "status": "fail",
                "summary": f"unreachable ({label}): {why}",
                "target": label,
            },
            False,
        )


def doctor(argv: list[str]) -> int:
    """Runs ``hmz doctor``."""
    parser = Parser(
        prog="hmz doctor",
        allow_abbrev=False,
        description="Inspect installed hmz packages, sockets, connectors, and controller health.",
    )
    parser.add_argument(
        "-t",
        "--target",
        default="",
        metavar="NAME",
        help="controller target to inspect (`local` by default)",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument(
        "--no-color", action="store_true", help="print without terminal colours"
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="suppress non-essential diagnostic messages",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="write additional diagnostic messages",
    )
    args = parser.parse_args(argv)

    checks: list[dict[str, Any]] = [
        _check_packages(),
        _check_connectors(),
        _check_sockets(),
        _check_coganchor(),
        _check_service(),
    ]
    ctl_check, reachable = _check_controller(args.target)
    checks.append(ctl_check)

    failed = [c for c in checks if c["status"] == "fail"]
    ok = not failed

    if args.json:
        print(json.dumps({"ok": ok, "checks": checks}, ensure_ascii=False))
    else:
        for check in checks:
            tag = check["status"].upper()
            print(f"[{tag:4s}] {check['name']}: {check['summary']}")

    if args.target and not reachable:
        return UNREACHED
    return DONE if ok else REFUSED
