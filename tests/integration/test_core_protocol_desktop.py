"""The desktop app's menus, window and files are what `protocol/desktop/` states.

`protocol/desktop/menus.yaml` is held to the menus `desktop/src-tauri/src/menu.rs` builds and the
window `desktop/src-tauri/src/lib.rs` opens, and the paths Section 4 of `desktop/desktop.md`
names to the literals of `desktop/src-tauri` they come from. Nothing is built: the Rust
source is read as text.

What the reading of the Rust source assumes, so that a change it does not follow fails here
rather than passing unread:

- The macOS menu bar is the `Menu::with_items(app, &[...])` of `fn build`, and the tray's menu
  the one of the `#[cfg(windows)]` `pub fn init`; a submenu is `Submenu::with_items(app, <title>,
  true, &[...])`, inline or bound by `let <name> = ...` in the same function.
- An item is one of: `separator()` or `PredefinedMenuItem::separator(app)`;
  `PredefinedMenuItem::<native>(app, <label>, ...)`; `MenuItem::with_id(app, <id>, <label>,
  <enabled>, <accelerator>)`; `item(<id>, <label>[, <accelerator>])`, the closure each function
  defines over `MenuItem::with_id`; or `check(app)`, the item `CHECK` labelled `CHECK_LABEL`.
- A comment between items is on a line of its own.
- A string is a literal, a `const <NAME>: &str = "..."` of `menu.rs`, or `format!("...")` of
  those consts; `None` and `None::<&str>` are no string, `Some(x)` is `x`.
- What an item does is the arm of `fn handle`'s `match` its id names.
- The window is the `WebviewWindowBuilder` of `fn window` in `lib.rs`, with `.title("...")`,
  `.inner_size(w, h)` and `.min_inner_size(w, h)`.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TAURI = ROOT / "desktop" / "src-tauri"
SRC = TAURI / "src"
MENUS = ROOT / "protocol" / "desktop" / "menus.yaml"
DOC = ROOT / "protocol" / "desktop" / "desktop.md"

_CONST = re.compile(r'^(?:pub )?const (\w+): &str = "([^"]*)";', re.MULTILINE)
_CALL = re.compile(r"([\w:]+)\((.*)\)", re.DOTALL)
_OPEN = {"(": ")", "[": "]", "{": "}"}

#: Where a clause of `desktop/desktop.md`, its whitespace made single spaces, ends: the next
#: clause or heading.
_NEXT = re.compile(r" (?:\*\*\d+(?:\.\d+)+\*\*|##+ )")


def _closing(text: str, at: int) -> int:
    """Where the bracket opened at `at` closes, string literals skipped."""
    depth = 0
    quoted = False
    for i in range(at, len(text)):
        c = text[i]
        if quoted:
            quoted = c != '"' or text[i - 1] == "\\"
        elif c == '"':
            quoted = True
        elif c in _OPEN:
            depth += 1
        elif c in _OPEN.values():
            depth -= 1
            if depth == 0:
                return i
    raise AssertionError(f"unclosed bracket at {at}")


def _split(args: str) -> list[str]:
    """Arguments separated by the commas outside every bracket and string."""
    out: list[str] = []
    depth = 0
    quoted = False
    start = 0
    for i, c in enumerate(args):
        if quoted:
            quoted = c != '"' or args[i - 1] == "\\"
        elif c == '"':
            quoted = True
        elif c in _OPEN:
            depth += 1
        elif c in _OPEN.values():
            depth -= 1
        elif c == "," and depth == 0:
            out.append(args[start:i].strip())
            start = i + 1
    if args[start:].strip():
        out.append(args[start:].strip())
    return out


def _call(text: str, name: str, start: int = 0) -> list[str]:
    """The arguments of the first call of `name` from `start`."""
    match = re.compile(rf"(?<![\w:]){re.escape(name)}\(").search(text, start)
    assert match, f"no {name}( in the source"
    end = _closing(text, match.end() - 1)
    return _split(text[match.end() : end])


def _body(text: str, signature: str) -> str:
    """A function's source, from its signature to the `}` that closes it at column 0."""
    at = text.index(signature)
    return text[at : text.index("\n}\n", at)]


class _Menus:
    """The menus `menu.rs` builds, in the shape of `menus.yaml`."""

    def __init__(self, source: str) -> None:
        self.consts = dict(_CONST.findall(source))
        # Comments on lines of their own, which stand between items.
        self.source = re.sub(r"^\s*//.*\n", "", source, flags=re.MULTILINE)

    def string(self, arg: str) -> str | None:
        arg = arg.strip().removeprefix("&")
        if arg == "None" or arg.startswith("None::"):
            return None
        if arg.startswith("Some(") and arg.endswith(")"):
            return self.string(arg[5:-1])
        if arg.startswith('format!("') and arg.endswith('")'):
            return re.sub(r"\{(\w+)\}", lambda m: self.consts[m[1]], arg[9:-2])
        if arg.startswith('"'):
            return cast("str", json.loads(arg))
        return self.consts[arg]

    def item(self, expr: str, lets: dict[str, Any]) -> Any:
        expr = expr.strip().removeprefix("&").removesuffix("?").strip()
        if expr in lets:
            return lets[expr]
        call = _CALL.fullmatch(expr)
        assert call, f"an item this test cannot read: {expr}"
        name, args = call[1], _split(call[2])
        if name in ("separator", "PredefinedMenuItem::separator"):
            return "separator"
        if name == "Submenu::with_items":
            return self.submenu(args, lets)
        if name.startswith("PredefinedMenuItem::"):
            return {"native": name.split("::")[1], "label": self.string(args[1])}
        if name == "check":
            return self.own(self.consts["CHECK"], self.consts["CHECK_LABEL"], None)
        if name == "MenuItem::with_id":
            return self.own(
                self.string(args[1]), self.string(args[2]), self.string(args[4])
            )
        if name == "item":
            accelerator = self.string(args[2]) if len(args) == 3 else None
            return self.own(self.string(args[0]), self.string(args[1]), accelerator)
        raise AssertionError(f"an item this test cannot read: {expr}")

    @staticmethod
    def own(action: str | None, label: str | None, accelerator: str | None) -> Any:
        return {"action": action, "label": label, "accelerator": accelerator}

    def submenu(self, args: list[str], lets: dict[str, Any]) -> dict[str, Any]:
        return {"title": self.string(args[1]), "items": self.items(args[3], lets)}

    def items(self, array: str, lets: dict[str, Any]) -> list[Any]:
        array = array.strip().removeprefix("&")
        assert array.startswith("["), array
        assert array.endswith("]"), array
        return [self.item(expr, lets) for expr in _split(array[1:-1])]

    def menu(self, body: str) -> list[Any]:
        lets: dict[str, Any] = {}
        for bound in re.finditer(r"let (\w+) = Submenu::with_items\(", body):
            lets[bound[1]] = self.submenu(
                _call(body, "Submenu::with_items", bound.start()), lets
            )
        return self.items(_call(body, "Menu::with_items")[1], lets)

    def handled(self) -> set[str]:
        """The ids `fn handle` gives an arm of its own."""
        body = _body(self.source, "pub fn handle<")
        arms = re.findall(r'^\s*(?:"([\w-]+)"|([A-Z]\w*)) =>', body, re.MULTILINE)
        return {literal or self.consts[const] for literal, const in arms}


@pytest.fixture(scope="module")
def menus() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(MENUS.read_text()))


@pytest.fixture(scope="module")
def built() -> _Menus:
    return _Menus((SRC / "menu.rs").read_text())


def _conf(name: str = "tauri.conf.json") -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads((TAURI / name).read_text()))


def test_the_menu_bar_of_macos_is_the_one_menus_yaml_states(
    menus: dict[str, Any], built: _Menus
) -> None:
    assert built.menu(_body(built.source, "fn build<")) == menus["macos"]


def test_the_tray_menu_of_windows_is_the_one_menus_yaml_states(
    menus: dict[str, Any], built: _Menus
) -> None:
    body = _body(built.source, "#[cfg(windows)]\npub fn init<")
    assert built.menu(body) == menus["windows_tray"]["items"]
    tooltip = re.search(r'\.tooltip\("([^"]*)"\)', body)
    assert tooltip
    assert tooltip[1] == menus["windows_tray"]["tooltip"]


def test_every_action_of_the_menus_is_handled(
    menus: dict[str, Any], built: _Menus
) -> None:
    items: list[Any] = [i for m in menus["macos"] for i in m["items"]]
    items += menus["windows_tray"]["items"]
    actions: set[str] = {
        i["action"] for i in items if isinstance(i, dict) and "action" in i
    }
    assert actions <= built.handled()


def test_the_app_menu_is_titled_as_the_bundle_names_the_app(
    menus: dict[str, Any],
) -> None:
    # macOS titles the app menu by CFBundleName, whatever the menu says.
    assert menus["macos"][0]["title"] == _conf()["bundle"]["macOS"]["bundleName"]


def test_the_window_is_the_one_menus_yaml_states(menus: dict[str, Any]) -> None:
    # tauri.conf.json declares no window: the one window is built in lib.rs alone.
    assert _conf()["app"]["windows"] == []
    body = _body((SRC / "lib.rs").read_text(), "fn window(")
    title = re.search(r'\.title\("([^"]*)"\)', body)
    size = re.search(r"\.inner_size\(([\d.]+), ([\d.]+)\)", body)
    least = re.search(r"\.min_inner_size\(([\d.]+), ([\d.]+)\)", body)
    assert title
    assert size
    assert least
    window = menus["window"]
    assert title[1] == window["title"]
    assert (float(size[1]), float(size[2])) == (
        window["size"]["width"],
        window["size"]["height"],
    )
    assert (float(least[1]), float(least[2])) == (
        window["minimum_size"]["width"],
        window["minimum_size"]["height"],
    )


def _files() -> list[tuple[str, list[str], str, list[str]]]:
    """Clause, what `desktop/desktop.md` says, the file of `desktop/src-tauri` and what it holds."""
    conf = _conf()
    ident = conf["identifier"]
    product = conf["productName"]
    package = tomllib.loads((TAURI / "Cargo.toml").read_text())["package"]["name"]
    epic = conf["bundle"]["fileAssociations"][0]
    windows_epic = _conf("tauri.windows.conf.json")["bundle"]["fileAssociations"][0]
    return [
        ("3.2.1", [f"`{product}`", f"`{ident}`"], "tauri.conf.json", []),
        ("4.2.1", [f"`{product}.app`", f"`{package}.exe`"], "Cargo.toml", []),
        # Tauri's data directory of an app is its identifier under the platform's.
        (
            "4.2.2",
            [f"`~/Library/Application Support/{ident}/`", f"`%APPDATA%\\{ident}\\`"],
            "tauri.conf.json",
            [],
        ),
        # tauri-plugin-log's default target writes `<productName>.log` into the app's log
        # directory and replaces it past 40 000 bytes (KeepOne), unless the builder overrides
        # them, which test_the_log_is_the_plugins_default checks it does not.
        (
            "4.2.3",
            [f"`~/Library/Logs/{ident}/`", f"`%LOCALAPPDATA%\\{ident}\\logs\\`"],
            "src/lib.rs",
            ["tauri_plugin_log::Builder::new()", ".level(log::LevelFilter::Info)"],
        ),
        ("4.4.1", [f"`{product}.log`", "at level info and above"], "src/lib.rs", []),
        ("4.4.3", ["40,000 bytes"], "src/lib.rs", []),
        # tauri-plugin-window-state's default file, which the builder does not rename.
        (
            "4.3.2",
            ["`.window-state.json`", "size, position and maximised state"],
            "src/lib.rs",
            ["StateFlags::SIZE | StateFlags::POSITION | StateFlags::MAXIMIZED"],
        ),
        (
            "4.3.3",
            ["`identity/`"],
            "src/pipes/mod.rs",
            ['context.data.join("identity")'],
        ),
        (
            "4.3.3",
            ["`key.pem`", "`cert.pem`"],
            "src/pipes/identity.rs",
            ['dir.join("key.pem")', 'dir.join("cert.pem")'],
        ),
        (
            "4.3.4",
            ["`easytier/<version>/`"],
            "src/pipes/easytier.rs",
            ['data.join("easytier").join(VERSION)'],
        ),
        (
            "4.3.7",
            ["`easytier.json`"],
            "src/pipes/mod.rs",
            ['context.data.join("easytier.json")'],
        ),
        # tauri-plugin-single-instance names its socket on macOS by the identifier.
        (
            "4.5.1",
            [f"`/tmp/{ident.replace('.', '_')}_si.sock`"],
            "src/lib.rs",
            [".plugin(tauri_plugin_single_instance::init("],
        ),
        ("4.5.2", ["` (<n>)`"], "src/lib.rs", ['format!("{stem} ({n}){ext}")']),
        # NSIS installs per user into %LOCALAPPDATA%\<productName>.
        (
            "4.5.7",
            [f"`%LOCALAPPDATA%\\{product}\\`"],
            "tauri.windows.conf.json",
            ['"installMode": "currentUser"'],
        ),
        (
            "4.6.1",
            [
                (
                    "`uv tool install --force --python '>=3.12' --refresh-package hmz "
                    "hmz[<extras>]==<version>`"
                ),
                "`uv-receipt.toml`",
                "`hmz==<version>`",
            ],
            "src/install.rs",
            [
                '.args(["tool", "install", "--force"])',
                'const PYTHON: &str = ">=3.12";',
                '.args(["--python", PYTHON])',
                '.args(["--refresh-package", "hmz"])',
                'format!("hmz[{}]=={pinned}", extras.join(","))',
                'format!("hmz=={pinned}")',
                "/uv-receipt.toml",
            ],
        ),
        (
            "4.6.6",
            ["`~/.local/bin/uv`", "`0755`"],
            "src/install.rs",
            [
                'const OWN_UV: &str = ".local/bin";',
                'chmod 755 "$new"',
                'mv -f "$new" "$1/uv"',
            ],
        ),
        (
            "4.7.1",
            ["`daemon.json`"],
            "src/install.rs",
            ['"$t/hmz-$u/daemon.json"', '"$t/humanize-$u/daemon.json"'],
        ),
        (
            "4.7.2",
            [
                f"`.{epic['ext'][0]}`",
                f"`{epic['mimeType']}`",
                f"`{epic['exportedType']['identifier']}`",
                f"`{epic['exportedType']['conformsTo'][0]}`",
            ],
            "tauri.conf.json",
            ['"role": "Viewer"', '"rank": "Owner"'],
        ),
        (
            "4.7.4",
            [f"`.{windows_epic['ext'][0]}`"],
            "tauri.windows.conf.json",
            ['"role": "Viewer"'],
        ),
    ]


@pytest.mark.parametrize(
    ("clause", "said", "file", "held"),
    _files(),
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_a_path_of_the_app_is_the_one_desktop_md_names(
    clause: str, said: list[str], file: str, held: list[str]
) -> None:
    doc = " ".join(DOC.read_text().split())
    start = doc.index(f"**{clause}**")
    end = _NEXT.search(doc, start + len(clause) + 4)
    text = doc[start : end.start() if end else None]
    for words in said:
        assert words in text, f"Section {clause} of [DESKTOP] does not say {words}"
    source = " ".join((TAURI / file).read_text().split())
    for literal in held:
        assert literal in source, f"{file} does not hold {literal} (Section {clause})"


def test_the_log_and_the_window_state_keep_the_plugins_defaults() -> None:
    source = (SRC / "lib.rs").read_text()
    plugins = [
        ", ".join(_call(source, ".plugin", m.start()))
        for m in re.finditer(r"\.plugin\(", source)
    ]
    log = next(plugin for plugin in plugins if "tauri_plugin_log" in plugin)
    for override in ("target", "max_file_size", "rotation_strategy", "file_name"):
        assert f".{override}" not in log, (
            f"the log's {override} is not the plugin's default"
        )
    state = next(plugin for plugin in plugins if "tauri_plugin_window_state" in plugin)
    assert "with_filename" not in state
