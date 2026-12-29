"""The macOS disk image signed with a certificate of its own, as a release signs it.

`packages/hmz-desktop/scripts/build-dmg.py` runs on a Mac alone. Here it runs anywhere, with
stand-ins for the two of Apple's programs it asks, `security` and `codesign`, and for `dmgbuild`.
The stand-in for `codesign` finds a certificate as the real one does: in a keychain that is on the
user's search list, and in no other, whichever `--keychain` names.
"""

from __future__ import annotations

import base64
import importlib.util
import signal
import subprocess
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

SCRIPT = (
    Path(__file__).resolve().parents[2] / "packages/hmz-desktop/scripts/build-dmg.py"
)

#: The keychains the user has searched before the disk image is signed, one with a space in it.
SEARCHED = ["/Users/x/Library/Keychains/login.keychain-db", "/Users/x/My Keys/a.db"]

#: One that another program adds while the certificate is imported.
ADDED = "/Users/x/Library/Keychains/added.db"

SECURITY = r"""#!/bin/sh
echo "$1" >> "$APPLE/asked"
[ "$1" != "$APPLE_FAILS" ] || exit 1
case "$1" in
  list-keychains)
    shift 3
    if [ "$1" = -s ]; then
      shift
      : > "$APPLE/searched"
      for one in "$@"; do printf '%s\n' "$one" >> "$APPLE/searched"; done
    else
      while IFS= read -r one; do printf '    "%s"\n' "$one"; done < "$APPLE/searched"
    fi ;;
  import)
    [ -z "$APPLE_ADDS" ] || printf '%s\n' "$APPLE_ADDS" >> "$APPLE/searched" ;;
  delete-keychain)
    grep -vxF "$2" "$APPLE/searched" > "$APPLE/left"
    mv "$APPLE/left" "$APPLE/searched" ;;
esac
"""

CODESIGN = r"""#!/bin/sh
cp "$APPLE/searched" "$APPLE/at-signing"
while [ $# -gt 1 ]; do
  if [ "$1" = --keychain ]; then keychain="$2"; fi
  shift
done
if ! grep -qxF "$keychain" "$APPLE/searched"; then
  echo "error: The specified item could not be found in the keychain." >&2
  exit 1
fi
[ "$APPLE_FAILS" != codesign ] || exit 1
[ "$APPLE_FAILS" != ended ] || { kill -TERM "$PPID"; sleep 30; }
"""


@pytest.fixture
def apple(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Where the stand-ins for Apple's programs keep what they are told."""
    programs = tmp_path / "bin"
    programs.mkdir()
    for name, text in (("security", SECURITY), ("codesign", CODESIGN)):
        (programs / name).write_text(text)
        (programs / name).chmod(0o755)
    (tmp_path / "searched").write_text("".join(f"{one}\n" for one in SEARCHED))
    (tmp_path / "out/Humanize Desktop.app").mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{programs}:/usr/bin:/bin")
    monkeypatch.setenv("APPLE", str(tmp_path))
    monkeypatch.setenv("APPLE_FAILS", "")
    monkeypatch.setenv("APPLE_ADDS", "")
    monkeypatch.setenv("APPLE_CERTIFICATE", base64.b64encode(b"a .p12").decode())
    monkeypatch.setenv("APPLE_CERTIFICATE_PASSWORD", "stand-in")

    def build_dmg(filename: str, *_args: object, **_kwargs: object) -> None:
        Path(filename).write_bytes(b"a disk image")

    dmgbuild: Any = types.ModuleType("dmgbuild")
    dmgbuild.build_dmg = build_dmg
    monkeypatch.setitem(sys.modules, "dmgbuild", dmgbuild)
    monkeypatch.setattr(sys, "platform", "darwin")
    ends = signal.getsignal(signal.SIGTERM)
    yield tmp_path
    signal.signal(signal.SIGTERM, ends)


def signs(apple: Path) -> None:
    """Has the script make a disk image in `out` and sign it."""
    spec = importlib.util.spec_from_file_location("build_dmg", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    script: Any = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = script
    try:
        spec.loader.exec_module(script)
        script.main(
            [
                f"--app={apple / 'out/Humanize Desktop.app'}",
                f"--output={apple / 'out/humanize.dmg'}",
                "--sign-identity=Developer ID Application: Nobody",
            ]
        )
    finally:
        del sys.modules[spec.name]


def lines(apple: Path, name: str = "searched") -> list[str]:
    """What the stand-ins have written: the user's search list, first to last, or `name`."""
    return (apple / name).read_text().splitlines()


def made(apple: Path) -> set[str]:
    """What is beside the app, where the certificate was for a while."""
    return {one.name for one in (apple / "out").iterdir()} - {"Humanize Desktop.app"}


def test_the_certificate_given_is_found_beside_the_users_own(apple: Path) -> None:
    signs(apple)
    assert (apple / "out/humanize.dmg").read_bytes() == b"a disk image"
    *before, given = lines(apple, "at-signing")
    assert before == SEARCHED
    assert given not in SEARCHED
    assert lines(apple) == SEARCHED
    assert "delete-keychain" in lines(apple, "asked")
    assert made(apple) == {"humanize.dmg"}


def test_a_keychain_added_meanwhile_stays(
    apple: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APPLE_ADDS", ADDED)
    signs(apple)
    assert lines(apple, "at-signing")[:-1] == [*SEARCHED, ADDED]
    assert lines(apple) == [*SEARCHED, ADDED]


def test_a_keychain_that_cannot_be_deleted_is_searched_no_more(
    apple: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APPLE_FAILS", "delete-keychain")
    signs(apple)
    assert len(lines(apple, "at-signing")) == len(SEARCHED) + 1
    assert lines(apple) == SEARCHED


@pytest.mark.parametrize("fails", ["codesign", "import", "ended"])
def test_nothing_is_left_where_signing_fails(
    apple: Path, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    monkeypatch.setenv("APPLE_FAILS", fails)
    with pytest.raises((subprocess.CalledProcessError, SystemExit)) as failed:
        signs(apple)
    if fails == "ended":
        assert isinstance(failed.value, SystemExit)
        assert failed.value.code == 128 + signal.SIGTERM
    assert lines(apple) == SEARCHED
    assert "delete-keychain" in lines(apple, "asked")
    assert made(apple) == set()
