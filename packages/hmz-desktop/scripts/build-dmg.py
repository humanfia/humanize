# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "dmgbuild==1.6.7",
# ]
# ///
"""Build, optionally sign, and optionally notarize a macOS DMG without Finder AppleEvents.

Reads layout defaults (`productName`, `bundle.macOS.dmg`) from `src-tauri/tauri.conf.json`
and invokes `dmgbuild` to create a compressed UDZO HFS+ disk image with `.DS_Store` layout
and HiDPI TIFF background directly via `ds_store` and `mac_alias`, avoiding Finder /
AppleScript timeouts on headless macOS CI runners.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parent.parent / "src-tauri" / "tauri.conf.json"
)
DEFAULT_PRODUCT_NAME = "Humanize Desktop"
DEFAULT_WINDOW_X = 100
DEFAULT_WINDOW_Y = 100
DEFAULT_WINDOW_WIDTH = 720
DEFAULT_WINDOW_HEIGHT = 612
DEFAULT_APP_X = 210
DEFAULT_APP_Y = 196
DEFAULT_APPLICATIONS_X = 510
DEFAULT_APPLICATIONS_Y = 196
DEFAULT_ICON_SIZE = 128
KEYCHAIN_LOCK_TIMEOUT_SECONDS = "21600"


@dataclass(frozen=True)
class TauriDmgDefaults:
    """Layout defaults parsed from `tauri.conf.json`."""

    product_name: str
    background: Path | None
    window_position: tuple[int, int]
    window_size: tuple[int, int]
    app_position: tuple[int, int]
    applications_position: tuple[int, int]


def _read_xy(raw: object, default: tuple[int, int]) -> tuple[int, int]:
    """Read an `{x, y}` mapping into an integer pair."""
    if not isinstance(raw, dict):
        return default
    x_val = raw.get("x", default[0])
    y_val = raw.get("y", default[1])
    if not isinstance(x_val, int) or isinstance(x_val, bool):
        raise TypeError(f"Expected integer 'x' coordinate, got {x_val!r}")
    if not isinstance(y_val, int) or isinstance(y_val, bool):
        raise TypeError(f"Expected integer 'y' coordinate, got {y_val!r}")
    return (x_val, y_val)


def _read_size(raw: object, default: tuple[int, int]) -> tuple[int, int]:
    """Read a `{width, height}` mapping into an integer pair."""
    if not isinstance(raw, dict):
        return default
    width = raw.get("width", default[0])
    height = raw.get("height", default[1])
    if not isinstance(width, int) or isinstance(width, bool):
        raise TypeError(f"Expected integer 'width', got {width!r}")
    if not isinstance(height, int) or isinstance(height, bool):
        raise TypeError(f"Expected integer 'height', got {height!r}")
    return (width, height)


def load_tauri_dmg_defaults(config_path: Path) -> TauriDmgDefaults:
    """Load `productName` and `bundle.macOS.dmg` defaults from `tauri.conf.json`."""
    resolved_config = config_path.resolve()
    data = json.loads(resolved_config.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"Expected JSON object in {resolved_config}")

    product_name = data.get("productName", DEFAULT_PRODUCT_NAME)
    if not isinstance(product_name, str) or not product_name.strip():
        raise ValueError(
            f"Invalid 'productName' in {resolved_config}: {product_name!r}"
        )

    bundle = data.get("bundle")
    macos = bundle.get("macOS") if isinstance(bundle, dict) else None
    dmg = macos.get("dmg") if isinstance(macos, dict) else None
    dmg_cfg: dict[str, Any] = dmg if isinstance(dmg, dict) else {}

    raw_bg = dmg_cfg.get("background")
    background: Path | None = None
    if isinstance(raw_bg, str) and raw_bg.strip():
        bg_path = Path(raw_bg)
        background = (
            bg_path if bg_path.is_absolute() else (resolved_config.parent / bg_path)
        )

    return TauriDmgDefaults(
        product_name=product_name,
        background=background,
        window_position=_read_xy(
            dmg_cfg.get("windowPosition"),
            (DEFAULT_WINDOW_X, DEFAULT_WINDOW_Y),
        ),
        window_size=_read_size(
            dmg_cfg.get("windowSize"),
            (DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT),
        ),
        app_position=_read_xy(
            dmg_cfg.get("appPosition"),
            (DEFAULT_APP_X, DEFAULT_APP_Y),
        ),
        applications_position=_read_xy(
            dmg_cfg.get("applicationFolderPosition"),
            (DEFAULT_APPLICATIONS_X, DEFAULT_APPLICATIONS_Y),
        ),
    )


def build_dmg_settings(
    *,
    app_path: Path,
    defaults: TauriDmgDefaults,
    background: Path | None = None,
    window_width: int | None = None,
    window_height: int | None = None,
    volume_name: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Resolve volume name and `dmgbuild` settings from defaults and CLI overrides."""
    resolved_app = app_path.resolve()
    if not resolved_app.is_dir():
        raise FileNotFoundError(
            f"App bundle not found or not a directory: {resolved_app}"
        )

    resolved_bg: Path | None = None
    if background is not None:
        resolved_bg = background.resolve()
    elif defaults.background is not None:
        resolved_bg = defaults.background.resolve()

    if resolved_bg is not None and not resolved_bg.is_file():
        raise FileNotFoundError(f"Background image not found: {resolved_bg}")

    width = defaults.window_size[0] if window_width is None else window_width
    height = defaults.window_size[1] if window_height is None else window_height
    if width <= 0 or height <= 0:
        raise ValueError(f"Window dimensions must be positive, got {width}x{height}")

    resolved_volume = (
        volume_name.strip()
        if volume_name is not None and volume_name.strip()
        else defaults.product_name
    )

    app_name = resolved_app.name
    settings: dict[str, Any] = {
        "format": "UDZO",
        "filesystem": "HFS+",
        "files": [(str(resolved_app), app_name)],
        "symlinks": {"Applications": "/Applications"},
        "window_rect": (defaults.window_position, (width, height)),
        "icon_size": DEFAULT_ICON_SIZE,
        "icon_locations": {
            app_name: defaults.app_position,
            "Applications": defaults.applications_position,
        },
        "default_view": "icon-view",
        "show_status_bar": False,
        "show_tab_view": False,
        "show_toolbar": False,
        "show_pathbar": False,
        "show_sidebar": False,
    }
    if resolved_bg is not None:
        settings["background"] = str(resolved_bg)

    return resolved_volume, settings


def _force_detach_device(device: str) -> None:
    """Best-effort force detach of a mounted hdiutil device on failure."""
    subprocess.run(
        ["/usr/bin/hdiutil", "detach", "-force", device],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _user_keychains() -> list[str]:
    """List the keychains on the user's search list, first to last."""
    listed = subprocess.run(
        ["security", "list-keychains", "-d", "user"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line.strip()[1:-1] for line in listed.splitlines() if line.strip()]


def _search_keychains(keychains: list[str]) -> None:
    """Make these the user's search list."""
    subprocess.run(
        ["security", "list-keychains", "-d", "user", "-s", *keychains], check=True
    )


def _sign_dmg(dmg_path: Path, identity: str, work_dir: Path) -> None:
    """Code-sign a DMG, importing `APPLE_CERTIFICATE` into a temp keychain if present."""
    cert_b64 = os.environ.get("APPLE_CERTIFICATE", "").strip()
    if not cert_b64:
        subprocess.run(
            ["codesign", "--force", "--sign", identity, "--timestamp", str(dmg_path)],
            check=True,
        )
        return

    cert_password = os.environ.get("APPLE_CERTIFICATE_PASSWORD", "")
    keychain_password = secrets.token_hex(24)
    p12_path = work_dir / "signing-cert.p12"
    keychain_path = work_dir / "build-dmg.keychain-db"

    p12_path.write_bytes(base64.b64decode(cert_b64))
    subprocess.run(
        ["security", "create-keychain", "-p", keychain_password, str(keychain_path)],
        check=True,
    )
    try:
        subprocess.run(
            [
                "security",
                "set-keychain-settings",
                "-lut",
                KEYCHAIN_LOCK_TIMEOUT_SECONDS,
                str(keychain_path),
            ],
            check=True,
        )
        subprocess.run(
            [
                "security",
                "unlock-keychain",
                "-p",
                keychain_password,
                str(keychain_path),
            ],
            check=True,
        )
        subprocess.run(
            [
                "security",
                "import",
                str(p12_path),
                "-P",
                cert_password,
                "-A",
                "-t",
                "cert",
                "-f",
                "pkcs12",
                "-k",
                str(keychain_path),
            ],
            check=True,
        )
        subprocess.run(
            [
                "security",
                "set-key-partition-list",
                "-S",
                "apple-tool:,apple:",
                "-k",
                keychain_password,
                str(keychain_path),
            ],
            check=True,
        )
        # `codesign` finds a certificate only in a keychain that is searched, even in the one it
        # is told of by `--keychain`.
        _search_keychains([*_user_keychains(), str(keychain_path)])
        subprocess.run(
            [
                "codesign",
                "--force",
                "--sign",
                identity,
                "--keychain",
                str(keychain_path),
                "--timestamp",
                str(dmg_path),
            ],
            check=True,
        )
    finally:
        subprocess.run(
            ["security", "delete-keychain", str(keychain_path)],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Deleted, it is off the list as well, or else is taken off: the others stay as they are.
        searched = _user_keychains()
        if str(keychain_path) in searched:
            _search_keychains([one for one in searched if one != str(keychain_path)])


def _notarize_dmg(dmg_path: Path) -> None:
    """Submit a signed DMG to Apple's notary service and staple the ticket."""
    apple_id = os.environ.get("APPLE_ID", "").strip()
    apple_password = os.environ.get("APPLE_PASSWORD", "").strip()
    apple_team_id = os.environ.get("APPLE_TEAM_ID", "").strip()

    missing = [
        name
        for name, value in (
            ("APPLE_ID", apple_id),
            ("APPLE_PASSWORD", apple_password),
            ("APPLE_TEAM_ID", apple_team_id),
        )
        if not value
    ]
    if missing:
        missing_str = ", ".join(missing)
        raise ValueError(f"--notarize requires environment variables: {missing_str}")

    subprocess.run(
        [
            "xcrun",
            "notarytool",
            "submit",
            str(dmg_path),
            "--apple-id",
            apple_id,
            "--password",
            apple_password,
            "--team-id",
            apple_team_id,
            "--wait",
        ],
        check=True,
    )
    subprocess.run(
        ["xcrun", "stapler", "staple", str(dmg_path)],
        check=True,
    )


def create_dmg(
    *,
    output_path: Path,
    volume_name: str,
    settings: dict[str, Any],
    sign_identity: str | None = None,
    notarize: bool = False,
) -> Path:
    """Build the DMG via `dmgbuild`, optionally sign/notarize it, and move into place."""
    if sys.platform != "darwin":
        raise RuntimeError("Building a macOS DMG requires macOS (darwin).")

    from dmgbuild import build_dmg as run_dmgbuild

    resolved_output = output_path.resolve()
    resolved_output.parent.mkdir(parents=True, exist_ok=True)

    attached_devices: list[str] = []

    def _track_mounts(info: dict[str, Any]) -> None:
        if info.get("type") != "command::finished":
            return
        cmd = info.get("command")
        ret = info.get("ret")
        if cmd == "hdiutil::attach" and ret == 0:
            raw_output = info.get("output")
            entities = (
                raw_output.get("system-entities", [])
                if isinstance(raw_output, dict)
                else []
            )
            for entity in entities:
                if isinstance(entity, dict) and entity.get("mount-point"):
                    dev = entity.get("dev-entry")
                    if isinstance(dev, str) and dev not in attached_devices:
                        attached_devices.append(dev)
        elif cmd == "hdiutil::detach" and ret == 0:
            attached_devices.clear()

    with tempfile.TemporaryDirectory(
        dir=resolved_output.parent,
        prefix=".build-dmg-",
    ) as tmp_dir_name:
        work_dir = Path(tmp_dir_name)
        staged_name = (
            resolved_output.name
            if resolved_output.name.endswith(".dmg")
            else f"{resolved_output.name}.dmg"
        )
        staged_dmg = work_dir / staged_name

        try:
            run_dmgbuild(
                str(staged_dmg),
                volume_name,
                settings=settings,
                lookForHiDPI=False,
                callback=_track_mounts,
            )
        finally:
            for device in attached_devices:
                _force_detach_device(device)
            attached_devices.clear()

        trimmed_identity = sign_identity.strip() if sign_identity else ""
        if trimmed_identity:
            _sign_dmg(staged_dmg, trimmed_identity, work_dir)

        if notarize:
            _notarize_dmg(staged_dmg)

        staged_dmg.replace(resolved_output)

    return resolved_output


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Build a macOS DMG with .DS_Store layout using dmgbuild (no Finder / AppleScript)."
        ),
    )
    parser.add_argument(
        "--app",
        type=Path,
        required=True,
        help="Path to the built .app bundle.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Destination path for the output .dmg file.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to tauri.conf.json (default: {DEFAULT_CONFIG_PATH}).",
    )
    parser.add_argument(
        "--background",
        type=Path,
        default=None,
        help="Optional override path to the DMG background TIFF image.",
    )
    parser.add_argument(
        "--window-width",
        type=int,
        default=None,
        help="Optional override for Finder window width in points.",
    )
    parser.add_argument(
        "--window-height",
        type=int,
        default=None,
        help="Optional override for Finder window height in points (includes 28pt title bar).",
    )
    parser.add_argument(
        "--volume-name",
        type=str,
        default=None,
        help="Optional override for the mounted volume name (default: productName from config).",
    )
    parser.add_argument(
        "--sign-identity",
        type=str,
        default=None,
        help="Optional codesign identity; if non-empty, signs the DMG with timestamp.",
    )
    parser.add_argument(
        "--notarize",
        action="store_true",
        help=(
            "Submit the DMG via `xcrun notarytool submit --wait` and staple it "
            "(requires APPLE_ID, APPLE_PASSWORD, APPLE_TEAM_ID)."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    # Told to end, it still puts the user's keychains back and leaves no certificate behind.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))

    defaults = load_tauri_dmg_defaults(args.config)
    volume_name, settings = build_dmg_settings(
        app_path=args.app,
        defaults=defaults,
        background=args.background,
        window_width=args.window_width,
        window_height=args.window_height,
        volume_name=args.volume_name,
    )
    create_dmg(
        output_path=args.output,
        volume_name=volume_name,
        settings=settings,
        sign_identity=args.sign_identity,
        notarize=args.notarize,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
