"""What is installed for drivers is what the lock file beside their hosts states, and no other.

REQ-DAEMON-106, with the real `uv` and `pip` and an index of the test's own: a program of a checkout
that has one lock file, of one package, brings what its drivers are hosted on.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import io
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import zipfile
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from hmz.sdk._internal.reach import daemon as daemon_bin
from tests.support import daemons

if TYPE_CHECKING:
    from collections.abc import Iterator

#: Found before a test's own `PATH` is set, which has none of what the suite is run with.
UV = shutil.which("uv")
pytestmark = [
    pytest.mark.timeout(180),
    pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built"),
]

NAME = "hmz_locked_stand_in"
WHEEL, SOURCES = f"{NAME}-1.0-py3-none-any.whl", f"{NAME}-1.0.tar.gz"


def _wheel(says: str) -> bytes:
    """A wheel of one module that says this."""
    about = f"{NAME}-1.0.dist-info"
    files = {
        f"{NAME}.py": f"SAYS = {says!r}\n",
        f"{about}/METADATA": f"Metadata-Version: 2.1\nName: {NAME}\nVersion: 1.0\n",
        f"{about}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = ""
    for name, text in files.items():
        digest = hashlib.sha256(text.encode()).digest()
        said = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        record += f"{name},sha256={said},{len(text.encode())}\n"
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
        archive.writestr(f"{about}/RECORD", f"{record}{about}/RECORD,,\n")
    return held.getvalue()


def _sources(ran: Path) -> bytes:
    """An archive of sources that writes a file as it is built, or as it is asked what it is."""
    files = {
        "PKG-INFO": f"Metadata-Version: 2.1\nName: {NAME}\nVersion: 1.0\n",
        "setup.py": f"import pathlib\npathlib.Path({str(ran)!r}).touch()\n",
    }
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz") as archive:
        for name, text in files.items():
            one = tarfile.TarInfo(f"{NAME}-1.0/{name}")
            one.size = len(text)
            archive.addfile(one, io.BytesIO(text.encode()))
    return held.getvalue()


class Bench(NamedTuple):
    """A checkout with one lock file, and an index that has what is put there."""

    program: Path
    serves: Path
    env: dict[str, str]
    data: Path

    def fetches(self, of: bytes) -> subprocess.CompletedProcess[str]:
        """Brings what drivers need, the lock file having the hash of an archive of these bytes."""
        lock = self.program.parents[2] / "packages/hmz-drivers/_kit/requirements.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        # Whatever the umask is: a daemon runs no drivers that another user may have put there.
        for one in lock.parents[:4]:
            one.chmod(0o755)
        digest = hashlib.sha256(of).hexdigest()
        lock.write_text(f"{NAME}==1.0 \\\n    --hash=sha256:{digest}\n")
        return subprocess.run(
            [self.program, "fetch"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def made(self) -> list[Path]:
        """The environments there are, and whatever else is beside them."""
        return [*(self.data / "hmz/python").glob("*")]


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Says nothing."""


@pytest.fixture(params=["uv", "pip"])
def bench(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Bench]:
    built = daemon_bin.found()
    assert built is not None
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    if request.param == "uv":
        if UV is None:
            pytest.skip("uv is not on PATH")
        (bin_ / "uv").symlink_to(UV)
    program = tmp_path / "checkout/target/debug/hmz-daemon"
    program.parent.mkdir(parents=True)
    for one in ("hmz-daemon", "coganchor"):
        shutil.copy2(Path(built).with_name(one), program.with_name(one))
    index = tmp_path / "index"
    (index / NAME.replace("_", "-")).mkdir(parents=True)
    serves = partial(_Quiet, directory=str(index))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), serves) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        at = f"http://127.0.0.1:{server.server_address[1]}/"
        monkeypatch.setenv("PATH", daemons.path(bin_, "/usr/bin", "/bin"))
        monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "cache"))
        monkeypatch.setenv("UV_DEFAULT_INDEX", at)
        monkeypatch.setenv("PIP_INDEX_URL", at)
        data = Path(os.environ["XDG_DATA_HOME"])
        env = {**os.environ, "HMZ_PYTHON": sys.executable}
        yield Bench(program, index / NAME.replace("_", "-"), env, data)
        server.shutdown()


def _put(bench: Bench, **files: bytes) -> None:
    """Has the index hold these archives of the package."""
    names = {"wheel": WHEEL, "sources": SOURCES}
    links = ""
    for kind, held in files.items():
        (bench.serves / names[kind]).write_bytes(held)
        links += f'<a href="{names[kind]}">{names[kind]}</a>\n'
    (bench.serves / "index.html").write_text(links)


def test_req_daemon_106_an_archive_of_the_lock_file_is_installed(bench: Bench) -> None:
    wheel = _wheel("the one")
    _put(bench, wheel=wheel)
    ended = bench.fetches(wheel)
    assert ended.returncode == 0, ended.stderr
    (made,) = bench.made()
    (module,) = made.glob(f"lib/python*/site-packages/{NAME}.py")
    assert module.read_text() == "SAYS = 'the one'\n"


@pytest.mark.parametrize("elsewhere", ["user", "prefix", "root", "target"])
def test_req_daemon_106_it_goes_nowhere_else_by_the_users_own_settings(
    bench: Bench, tmp_path: Path, elsewhere: str
) -> None:
    """What a user has `pip` do with every install is not done with this one."""
    wheel = _wheel("the one")
    _put(bench, wheel=wheel)
    settings = tmp_path / "pip.conf"
    to = "true" if elsewhere == "user" else tmp_path / "else"
    settings.write_text(f"[install]\n{elsewhere} = {to}\n")
    bench.env["PIP_CONFIG_FILE"] = str(settings)
    ended = bench.fetches(wheel)
    assert ended.returncode == 0, ended.stderr
    (made,) = bench.made()
    assert [*made.glob(f"lib/python*/site-packages/{NAME}.py")]
    assert not (tmp_path / "else").exists()


def test_req_daemon_106_another_archive_than_the_lock_file_states_is_refused(
    bench: Bench,
) -> None:
    """An index that answers another archive: nothing is installed, and the reason is said."""
    _put(bench, wheel=_wheel("another"))
    ended = bench.fetches(_wheel("the one"))
    assert (ended.returncode, ended.stdout) == (1, "")
    assert "could not be made" in ended.stderr
    said = ended.stderr.lower().replace("-", "_")
    assert "hash" in said
    assert NAME in said
    assert bench.made() == []


def test_req_daemon_106_nothing_is_built_from_source(
    bench: Bench, tmp_path: Path
) -> None:
    """An archive of sources is not taken, though its hash is the one stated."""
    ran = tmp_path / "ran"
    sources = _sources(ran)
    _put(bench, sources=sources)
    ended = bench.fetches(sources)
    assert (ended.returncode, ended.stdout) == (1, "")
    assert "could not be made" in ended.stderr
    assert not ran.exists()
    assert bench.made() == []
