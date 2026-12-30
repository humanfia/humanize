"""The JavaScript SDK on npm, as the `npm` job of `.github/workflows/publish.yml` puts it there.

The job's own steps are run with npm itself, on a copy of the package and a registry made up, which
keeps what is published to it as npm's does and says what it holds.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
import yaml

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[2]

PACKAGE = ROOT / "packages/hmz-sdk-javascript"

GUIDE = "docs/maintainer/releasing.md"

NAME = "@humanfia/hmz-sdk"

ASKED = "vars.NPM_PUBLISH == 'true'"

#: Where each program of the steps is, found before a test's own `PATH` is set, which may lack it.
FOUND = [shutil.which(tool) for tool in ("npm", "node", "jq", "curl", "openssl")]

needs_npm = pytest.mark.skipif(
    None in FOUND,
    reason="needs npm, node, jq, curl and openssl",
)


def _jobs() -> dict[str, Any]:
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())
    return cast("dict[str, Any]", workflow["jobs"])


def _steps() -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", _jobs()["npm"]["steps"])


def _step(name: str) -> dict[str, Any]:
    (found,) = (one for one in _steps() if one.get("name") == name)
    return found


def _manifest() -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads((PACKAGE / "package.json").read_text()))


class TestTheJob:
    def test_it_goes_once_the_release_is_public_and_nothing_waits_for_it(self) -> None:
        jobs = _jobs()
        assert "release" in jobs["npm"]["needs"]
        for name, job in jobs.items():
            assert "npm" not in job.get("needs", []), name

    def test_npm_knows_it_by_its_environment_and_it_holds_no_token(self) -> None:
        job = _jobs()["npm"]
        assert job["environment"] == {"name": "npm"}
        assert job["permissions"] == {"contents": "read", "id-token": "write"}
        assert "secrets." not in json.dumps(job)
        # Self-hosted runners are not trusted.
        assert job["runs-on"] == "ubuntu-latest"
        # Refused where there is none to be had, in place of published without.
        assert _step("Publish")["env"]["NPM_CONFIG_PROVENANCE"] == "true"

    def test_the_npm_it_packs_and_publishes_with_is_one_version(self) -> None:
        """A rerun packs again, and has to come to the very file the first attempt published."""
        (node,) = (one for one in _steps() if "setup-node" in one.get("uses", ""))
        assert re.fullmatch(r"\d+\.\d+\.\d+", node["with"]["node-version"])
        assert node["with"]["package-manager-cache"] is False

    def test_without_the_variable_it_passes_and_says_where_to_look(
        self, tmp_path: Path
    ) -> None:
        checkout, warns, *rest = _steps()
        assert checkout["uses"].startswith("actions/checkout@")
        assert warns["if"] == ASKED.replace("==", "!=")
        assert rest
        for step in rest:
            assert step["if"] == ASKED, step
        ran = subprocess.run(
            ["bash", "-e", "-c", warns["run"]],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert ran.returncode == 0, ran.stderr
        assert ran.stdout.startswith("::warning::")
        assert NAME in ran.stdout
        (anchor,) = re.findall(rf"{re.escape(GUIDE)}#([\w-]+)", ran.stdout)
        assert f"{{#{anchor}}}" in (ROOT / GUIDE).read_text()


class TestThePackage:
    def test_it_says_where_it_comes_from(self) -> None:
        """No provenance is taken by npm where `repository` is not the one that publishes."""
        manifest = _manifest()
        assert manifest["name"] == NAME
        assert manifest["version"] == "0.0.0"
        assert manifest["repository"] == {
            "type": "git",
            "url": "git+https://github.com/humanfia/humanize.git",
            "directory": PACKAGE.relative_to(ROOT).as_posix(),
        }
        assert manifest["publishConfig"] == {"access": "public"}
        assert manifest["engines"] == {"node": ">=20.3.0"}
        assert not {"dependencies", "peerDependencies"} & set(manifest)

    def test_its_licence_is_the_repository_s(self) -> None:
        assert (PACKAGE / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()

    def test_its_readme_opens_with_its_name_and_description(self) -> None:
        said = (PACKAGE / "README.md").read_text()
        assert said.startswith(f"# {NAME}\n")
        assert f"\n{_manifest()['description']}\n" in said
        sections = re.findall(r"^## (.+)$", said, re.MULTILINE)
        assert sections == ["Install", "Usage", "Contributing", "License"]


class Registry(ThreadingHTTPServer):
    """A registry that holds the versions of one package, or not the package at all."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Answers)
        self.held: dict[str, Any] | None = {
            "name": NAME,
            "dist-tags": {},
            "versions": {},
        }
        #: What is said in place of what is held.
        self.says: tuple[int, bytes] | None = None
        #: What was published to it, in turn.
        self.puts: list[dict[str, Any]] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def holds(self, *versions: str, integrity: str = "sha512-another") -> None:
        assert self.held is not None
        for version in versions:
            self.held["versions"][version] = {
                "name": NAME,
                "version": version,
                "dist": {"integrity": integrity, "tarball": f"{self.url}/one.tgz"},
            }


class _Answers(BaseHTTPRequestHandler):
    @property
    def registry(self) -> Registry:
        return cast("Registry", self.server)

    def _say(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.lower() != "/@humanfia%2fhmz-sdk" or self.registry.held is None:
            self._say(404, b'{"error":"Not found"}')
        elif self.registry.says is not None:
            self._say(*self.registry.says)
        else:
            self._say(200, json.dumps(self.registry.held).encode())

    def do_PUT(self) -> None:
        put = json.loads(self.rfile.read(int(self.headers["content-length"])))
        assert self.registry.held is not None
        if set(put["versions"]) & set(self.registry.held["versions"]):
            self._say(403, b'{"error":"You cannot publish over it."}')
            return
        self.registry.puts.append(put)
        self.registry.held["versions"] |= put["versions"]
        self.registry.held["dist-tags"] |= put["dist-tags"]
        self._say(201, b"{}")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Nothing."""


@pytest.fixture
def registry() -> Iterator[Registry]:
    server = Registry()
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield server
    server.shutdown()
    thread.join()
    server.server_close()


@needs_npm
class TestARun:
    def _run(
        self,
        at: Path,
        registry: Registry,
        version: str,
        steps: tuple[str, ...] = ("Pack", "Publish"),
    ) -> subprocess.CompletedProcess[str]:
        """An attempt of the job in a checkout and a runner of its own, as far as it goes."""
        checkout, temp = at / "checkout", at / "temp"
        shutil.copytree(PACKAGE, checkout / PACKAGE.relative_to(ROOT))
        (checkout / ".github").symlink_to(ROOT / ".github")
        temp.mkdir()
        env = {
            name: value
            for name, value in os.environ.items()
            if not name.lower().startswith(("npm_", "actions_"))
        } | {
            "VERSION": version,
            "HOME": str(at),
            "PATH": os.pathsep.join(
                [*(str(Path(one).parent) for one in FOUND if one), os.environ["PATH"]]
            ),
            "RUNNER_TEMP": str(temp),
            "NPM_CONFIG_REGISTRY": registry.url,
            f"npm_config_//127.0.0.1:{registry.server_address[1]}/:_authToken": "one",
        }
        # One after another, as the runner does: the first that fails is the last.
        return subprocess.run(
            ["bash", "-e", "-c", "\n".join(_step(step)["run"] for step in steps)],
            cwd=checkout,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    @staticmethod
    def _packed(at: Path) -> bytes:
        (packed,) = (at / "temp").rglob("*.tgz")
        return packed.read_bytes()

    def test_what_is_published_is_the_package_and_nothing_else(
        self, tmp_path: Path, registry: Registry
    ) -> None:
        ran = self._run(tmp_path, registry, "0.6.0-beta.1")
        assert ran.returncode == 0, ran.stdout + ran.stderr
        (put,) = registry.puts
        assert put["access"] == "public"
        (attached,) = put["_attachments"].values()
        sent = base64.b64decode(attached["data"])
        assert sent == self._packed(tmp_path)
        with tarfile.open(fileobj=io.BytesIO(sent)) as tarball:
            held = {one.name.removeprefix("package/") for one in tarball.getmembers()}
            read = tarball.extractfile("package/package.json")
            assert read is not None
            manifest = json.load(read)
        assert held == {
            "package.json",
            "README.md",
            "LICENSE",
            "index.d.ts",
            *(f"src/{one.name}" for one in (PACKAGE / "src").iterdir()),
        }
        assert manifest == _manifest() | {"version": "0.6.0-beta.1"}

    @pytest.mark.parametrize(
        ("version", "held", "tag"),
        [
            # A beta never takes `latest`, not even where there is no stable version.
            ("0.6.0-beta.1", ["0.0.0"], "beta"),
            ("0.6.0-beta.2", ["0.5.3", "0.6.0-beta.1"], "beta"),
            # An alpha has a tag of its own, and neither takes the other's.
            ("0.6.0-alpha.1", ["0.0.0"], "alpha"),
            ("0.7.0-alpha.1", ["0.6.0-alpha.2", "0.6.0-beta.1"], "alpha"),
            ("0.6.0-alpha.2", ["0.5.3", "0.6.0-beta.1"], "alpha"),
            ("0.5.0-beta.2", ["0.5.0-beta.1", "0.6.0-alpha.1"], "beta"),
            ("0.6.0-alpha.2", ["0.7.0-alpha.1"], "superseded"),
            # The first stable version, and then the newest one, by number and not by letter.
            ("0.6.0", ["0.0.0", "0.6.0-beta.1"], "latest"),
            ("0.10.0", ["0.9.1"], "latest"),
            # A beta that is newer takes nothing from a stable one.
            ("0.6.1", ["0.6.0", "0.7.0-beta.1"], "latest"),
            # A patch of an older line.
            ("0.6.2", ["0.6.1", "0.7.0"], "release-0.6"),
            ("0.9.2", ["0.9.1", "0.10.0"], "release-0.9"),
            # Published late, as by a rerun once the next version is out: no tag goes back.
            ("0.6.0-beta.2", ["0.6.0-beta.1", "0.6.0-beta.10"], "superseded"),
            ("0.6.0-beta.3", ["0.7.0-beta.1"], "superseded"),
            ("0.6.1", ["0.6.0", "0.6.2", "0.7.0"], "superseded"),
            ("0.6.1", ["0.6.0", "0.6.2"], "superseded"),
        ],
    )
    def test_the_tag_it_goes_under(
        self,
        tmp_path: Path,
        registry: Registry,
        version: str,
        held: list[str],
        tag: str,
    ) -> None:
        registry.holds(*held)
        ran = self._run(tmp_path, registry, version)
        assert ran.returncode == 0, ran.stdout + ran.stderr
        (put,) = registry.puts
        assert put["dist-tags"] == {tag: version}

    def test_run_again_it_passes_and_publishes_nothing(
        self, tmp_path: Path, registry: Registry
    ) -> None:
        for attempt in ("one", "two"):
            (tmp_path / attempt).mkdir()
            ran = self._run(tmp_path / attempt, registry, "0.6.0")
            assert ran.returncode == 0, ran.stdout + ran.stderr
        assert len(registry.puts) == 1

    def test_another_file_of_the_version_stops_it(
        self, tmp_path: Path, registry: Registry
    ) -> None:
        registry.holds("0.6.0")
        ran = self._run(tmp_path, registry, "0.6.0")
        assert ran.returncode == 1
        assert f"::error::npm holds another {NAME} 0.6.0" in ran.stdout
        assert not registry.puts

    def test_a_package_npm_does_not_know_is_not_published(
        self, tmp_path: Path, registry: Registry
    ) -> None:
        """A trusted publisher is one of a package that exists."""
        registry.held = None
        ran = self._run(tmp_path, registry, "0.6.0")
        assert ran.returncode == 1
        assert f"::error::npm has no {NAME}" in ran.stdout
        assert GUIDE in ran.stdout

    @pytest.mark.parametrize(
        "says", [(503, b"{}"), (200, b'{"versions": {'), (200, b"{}")]
    )
    def test_nothing_is_published_where_npm_does_not_say(
        self, tmp_path: Path, registry: Registry, says: tuple[int, bytes]
    ) -> None:
        registry.says = says
        ran = self._run(tmp_path, registry, "0.6.0")
        assert ran.returncode == 1
        assert "::error::npm did not say" in ran.stdout
        assert not registry.puts

    def test_the_file_is_the_same_whichever_checkout_it_is_packed_from(
        self, tmp_path: Path, registry: Registry
    ) -> None:
        packed: set[str] = set()
        for umask, name in ((0o022, "one"), (0o077, "two")):
            at = tmp_path / name
            at.mkdir()
            before = os.umask(umask)
            try:
                ran = self._run(at, registry, "0.6.0", ("Pack",))
            finally:
                os.umask(before)
            assert ran.returncode == 0, ran.stdout + ran.stderr
            packed.add(hashlib.sha512(self._packed(at)).hexdigest())
        assert len(packed) == 1
