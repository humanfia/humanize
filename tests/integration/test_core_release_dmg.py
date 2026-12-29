"""The macOS disk image signed with a certificate of its own, as a release signs it.

`packages/hmz-desktop/scripts/build-dmg.py` runs on a Mac alone. Here it runs anywhere, with
stand-ins for the two of Apple's programs it asks, `security` and `codesign`, and for `dmgbuild`.
The stand-in for `codesign` finds a certificate as the real one does: in a keychain that is on the
user's search list, and in no other, whichever `--keychain` names.
"""

from __future__ import annotations

import base64
import importlib.util
import sys
import types
from pathlib import Path
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2] / "packages/hmz-desktop/scripts/build-dmg.py"
)

#: The keychains the user has searched before the disk image is signed, one with a space in it.
SEARCHED = ["/Users/x/Library/Keychains/login.keychain-db", "/Users/x/My Keys/a.db"]

SECURITY = r"""#!/bin/sh
[ -z "$APPLE_FAILS" ] || [ "$1" != "$APPLE_FAILS" ] || exit 1
case "$1" in
  list-keychains)
    shift
    if [ "$1" = -d ]; then shift 2; fi
    if [ "$1" = -s ]; then
      shift
      : > "$APPLE/searched"
      for one in "$@"; do printf '%s\n' "$one" >> "$APPLE/searched"; done
    else
      while IFS= read -r one; do printf '    "%s"\n' "$one"; done < "$APPLE/searched"
    fi ;;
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
[ -z "$APPLE_REFUSES" ] || exit 1
"""


@pytest.fixture
def apple(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the stand-ins for Apple's programs keep what they are told."""
    programs = tmp_path / "bin"
    programs.mkdir()
    for name, text in (("security", SECURITY), ("codesign", CODESIGN)):
        (programs / name).write_text(text)
        (programs / name).chmod(0o755)
    (tmp_path / "searched").write_text("".join(f"{one}\n" for one in SEARCHED))
    monkeypatch.setenv("PATH", f"{programs}:/usr/bin:/bin")
    monkeypatch.setenv("APPLE", str(tmp_path))
    monkeypatch.setenv("APPLE_CERTIFICATE", base64.b64encode(b"a .p12").decode())
    monkeypatch.setenv("APPLE_CERTIFICATE_PASSWORD", "stand-in")

    def build_dmg(filename: str, *_args: object, **_kwargs: object) -> None:
        Path(filename).write_bytes(b"a disk image")

    dmgbuild: Any = types.ModuleType("dmgbuild")
    dmgbuild.build_dmg = build_dmg
    monkeypatch.setitem(sys.modules, "dmgbuild", dmgbuild)
    monkeypatch.setattr(sys, "platform", "darwin")
    return tmp_path


def signs(apple: Path) -> Path:
    """The disk image that the script makes and signs."""
    spec = importlib.util.spec_from_file_location("build_dmg", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    script: Any = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = script
    try:
        spec.loader.exec_module(script)
        return script.create_dmg(
            output_path=apple / "out.dmg",
            volume_name="Humanize",
            settings={},
            sign_identity="Developer ID Application: Nobody",
        )
    finally:
        del sys.modules[spec.name]


def searched(apple: Path, when: str = "searched") -> list[str]:
    """The keychains on the user's search list, first to last."""
    return (apple / when).read_text().splitlines()


def test_the_certificate_given_is_found_beside_the_users_own(apple: Path) -> None:
    assert signs(apple).read_bytes() == b"a disk image"
    during = searched(apple, "at-signing")
    assert len(during) == len(SEARCHED) + 1
    assert [one for one in during if one in SEARCHED] == SEARCHED
    assert searched(apple) == SEARCHED


@pytest.mark.parametrize("fails", ["codesign", "import", "set-key-partition-list"])
def test_the_users_keychains_are_as_they_were_where_signing_fails(
    apple: Path, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    if fails == "codesign":
        monkeypatch.setenv("APPLE_REFUSES", "1")
    else:
        monkeypatch.setenv("APPLE_FAILS", fails)
    with pytest.raises(Exception, match=fails):
        signs(apple)
    assert searched(apple) == SEARCHED
    assert not (apple / "out.dmg").exists()
