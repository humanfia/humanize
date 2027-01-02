"""A release published from beginning to end against a PyPI and a GitHub made up.

What goes out is run as `.github/workflows/publish.yml` has it: each job once what it `needs` has
passed, each of its uploads in their order, and each of their steps by the script it names. So it
holds the order of a release by what it comes to, and not by how it is written: nobody can install
an `hmz-sdk` whose programs are not there yet, and a run that fails anywhere is finished by running
what failed again.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple, cast

import pytest
import yaml

from tests.support.core.published import PUBLISHED

#: Found before a test's own `PATH` is set, which may not have it.
JQ = shutil.which("jq")

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or JQ is None,
    reason="the steps run on Linux, with GNU's tools and jq",
)

ROOT = Path(__file__).resolve().parents[2]

VERSION, PEP440 = "1.2.0-beta.3", "1.2.0b3"

#: By package, in the order `packages/` has them.
DISTRIBUTIONS = {
    name: [
        f"{name.replace('-', '_')}-{PEP440}{suffix}"
        for suffix in ("-py3-none-any.whl", ".tar.gz")
    ]
    for name in PUBLISHED
}

#: Of each kind of file a release has, one: the archive `hmz-sdk` fetches, and an app.
ASSETS = [
    f"hmz-daemon-{VERSION}-linux-x86_64.tar.gz",
    f"humanize-{VERSION}-macos-universal.dmg",
]

#: PyPI and GitHub as `curl`, `gh` and the action that uploads find them, by the name this is run
#: as. Each thing they are had to write is listed in `did`; that of the number `fails` is not done,
#: or is and not said to be, by `how`.
_OUTSIDE = """
import hashlib, json, os, subprocess, sys
at = os.environ["OUTSIDE"]
world = json.load(open(at))
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]

def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()

def write(said, does, half=lambda: None):
    world["writes"] += 1
    fails = world["writes"] == world["fails"]
    if fails and world["how"] == "not done":
        half()
    else:
        does()
        world["did"].append(said)
    json.dump(world, open(at, "w"))
    if fails:
        sys.exit("HTTP 502")

if name == "upload":
    for path in args:
        file = os.path.basename(path)
        held = world["pypi"]
        if file not in held:
            write(file, lambda: held.update({file: sha(path)}))
    sys.exit()

if name == "curl":
    package, version = args[-1].split("/")[4:6]
    stem = f"{package.replace('-', '_')}-{version}"
    urls = [{"filename": file, "digests": {"sha256": digest}}
            for file, digest in world["pypi"].items()
            if file.startswith((stem + "-", stem + ".tar"))]
    print(json.dumps({"urls": urls}) + "\\n" + ("200" if urls else "404"), end="")
    sys.exit()

releases, refs, tags = world["releases"], world["refs"], world["tags"]

if args[0] == "release":
    (release,) = [one for one in releases if one["tag_name"] == args[2]]
    if args[1] == "upload":
        file = os.path.basename(args[3])
        asset = {"id": world["writes"] + 1000, "name": file, "state": "uploaded",
                 "digest": "sha256:" + sha(args[3])}
        if file in [one["name"] for one in release["assets"]]:
            sys.exit("already exists")
        write(f"asset {file}", lambda: release["assets"].append(asset),
              lambda: release["assets"].append({**asset, "state": "starter", "digest": None}))
    else:
        assert args[1] == "edit" and "--verify-tag" in args and "--draft=false" in args, args
        if "refs/tags/" + args[2] not in refs:
            sys.exit("the tag is not there")
        write("published", lambda: release.update(draft=False))
    sys.exit()

args, method, path, program, fields = args[1:], "GET", "", ".", {}
while args:
    arg = args.pop(0)
    if arg == "--jq":
        program = args.pop(0)
    elif arg == "-X":
        method = args.pop(0)
    elif arg in ("-f", "-F"):
        method = "POST"
        key, _, value = args.pop(0).partition("=")
        fields[key] = open(value[1:]).read() if arg == "-F" and value[:1] == "@" else value
    elif arg != "--paginate":
        path = arg
route = path.removeprefix("repos/humanfia/humanize/").partition("?")[0].split("/")
found = [one for one in releases if str(one["id"]) in route or one["tag_name"] == route[-1]]
if (method, route) == ("GET", ["releases"]):
    body = releases
elif method == "GET" and route[:2] == ["releases", "tags"]:
    # Of a draft it says nothing by its tag.
    body = next((one for one in found if not one["draft"]), None)
elif method == "GET" and route[0] == "releases":
    body = found[0]["assets"] if route[-1] == "assets" else found[0]
elif (method, route) == ("POST", ["releases"]):
    body = {**fields, "id": world["writes"] + 1, "draft": fields["draft"] == "true", "assets": []}
    write("draft", lambda: releases.append(body))
elif method == "DELETE" and route[:2] == ["releases", "assets"]:
    def drop():
        for one in releases:
            one["assets"] = [asset for asset in one["assets"] if str(asset["id"]) != route[2]]
    write("dropped", drop)
    sys.exit()
elif method == "GET" and route[:2] in (["git", "ref"], ["git", "matching-refs"]):
    ref = "refs/" + "/".join(route[2:])
    held = [{"ref": one, "object": {"type": "tag", "sha": to}} for one, to in refs.items()]
    body = [one for one in held if one["ref"].startswith(ref)]
    body = body if route[1] == "matching-refs" else body[0]
elif (method, route) == ("POST", ["git", "tags"]):
    made = hashlib.sha1(str(world["writes"]).encode()).hexdigest()
    body = {"sha": made, "tag": fields["tag"], "message": fields["message"] + "\\n",
            "object": {"type": fields["type"], "sha": fields["object"]}}
    write("tag object", lambda: tags.update({made: body}))
elif method == "GET" and route[:2] == ["git", "tags"]:
    body = tags.get(route[2])
elif (method, route) == ("POST", ["git", "refs"]):
    assert fields["ref"] not in refs
    body = fields
    write("tag", lambda: refs.update({fields["ref"]: fields["sha"]}))
else:
    sys.exit(f"{method} {path} is not known here")
if body is None:
    sys.exit("gh: Not Found (HTTP 404)")
done = subprocess.run(["jq", "-r", program], input=json.dumps(body), text=True)
sys.exit(done.returncode)
"""


class _Upload(NamedTuple):
    """A job of the workflow, and the row of its matrix it is run for."""

    job: str
    row: dict[str, str]


class Run:
    """One run of the workflow, from where every file of the release is assembled."""

    def __init__(self, home: Path, *, unheld: str = "") -> None:
        """As the workflow has it, but that no job waits for the one that `unheld` names."""
        workflow = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())
        self._jobs = cast("dict[str, Any]", workflow["jobs"])
        for job in self._jobs.values():
            if unheld and unheld in job.get("needs", []):
                job["needs"].remove(unheld)
        self._home = home
        self._passed: list[_Upload] = []
        self.said = ""
        #: The PyPI and the GitHub there are, which outlive every attempt.
        self._world = home / "world.json"
        self._tells(
            pypi={}, releases=[], refs={}, tags={}, did=[], writes=0, fails=0, how=""
        )
        for name in ("curl", "gh", "upload"):
            self._tool(name, f"#!{sys.executable} -IS\n{_OUTSIDE}")
        self._tool("sleep", "#!/bin/sh\n")
        assert JQ is not None
        (home / "bin/jq").symlink_to(JQ)
        self._assembles()
        self._env = {
            **os.environ,
            "PATH": f"{home / 'bin'}:{os.environ['PATH']}",
            "OUTSIDE": str(self._world),
            "GITHUB_REPOSITORY": "humanfia/humanize",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self._clone = home / "clone"
        self._git("init", "-q", str(self._clone))
        who = ("-c", "user.name=Maintainer", "-c", "user.email=maintainer@example.com")
        self._git(
            *("-C", str(self._clone), *who),
            *("commit", "-q", "--allow-empty", "-m", "feat: what it adds"),
        )
        self._sha = self._git("-C", str(self._clone), "rev-parse", "HEAD")

    def _tool(self, name: str, source: str) -> None:
        at = self._home / "bin" / name
        at.parent.mkdir(exist_ok=True)
        at.write_text(source)
        at.chmod(0o755)

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], env=self._env, check=True, capture_output=True, text=True
        ).stdout.strip()

    def _assembles(self) -> None:
        """Writes what `assemble` keeps, and what `build` does."""
        built = {
            "dist": [file for files in DISTRIBUTIONS.values() for file in files],
            "assembled/release": ASSETS,
        }
        for at, files in built.items():
            held = self._home / "artifacts" / at
            held.mkdir(parents=True)
            for file in files:
                (held / file).write_text(file)
            (self._home / "artifacts/assembled").mkdir(exist_ok=True)
            sums = self._home / f"artifacts/assembled/{Path(at).name}.sha256"
            sums.write_text(
                "".join(
                    f"{hashlib.sha256(file.encode()).hexdigest()}  {file}\n"
                    for file in files
                )
            )

    def _tells(self, **world: Any) -> None:
        held = self.world() if self._world.exists() else dict[str, Any]()
        self._world.write_text(json.dumps({**held, **world}))

    def world(self) -> dict[str, Any]:
        """What PyPI and GitHub hold now, and what was written there."""
        return cast("dict[str, Any]", json.loads(self._world.read_text()))

    def fails(self, at: int, how: str) -> None:
        """Has the write of this number, from the beginning, fail."""
        self._tells(fails=at, how=how)

    def goes(self) -> bool:
        """Runs every job that has not passed, as a run and its rerun do; whether all have now."""
        left = {
            name: {*job["needs"]}
            for name, job in self._jobs.items()
            if job.get("environment", {}).get("name") in ("pypi", "release")
        }
        failed = set[str]()
        while ready := [name for name, needs in left.items() if not needs & {*left}]:
            # The last of those that may go, so that one goes early where nothing holds it.
            name = ready[-1]
            if not (left.pop(name) & failed or not self._rows(name)):
                continue
            failed.add(name)
        return not failed

    def _rows(self, name: str) -> bool:
        """Runs a job, for each row of its matrix that it has not passed for."""
        matrix = self._jobs[name].get("strategy", {}).get("matrix", {})
        for row in matrix.get("include", [{}]):
            one = _Upload(name, row)
            if one not in self._passed:
                if not self._job(one):
                    # As `fail-fast` does: none of the rows after it goes on.
                    return False
                self._passed.append(one)
        return True

    def _job(self, one: _Upload) -> bool:
        """Runs the steps of a job on a machine of its own."""
        at = self._home / f"machine-{len(list(self._home.glob('machine-*')))}"
        shutil.copytree(self._home / "artifacts", at)
        (at / ".git").symlink_to(self._clone / ".git")
        (at / ".github").symlink_to(ROOT / ".github")
        outputs = at / "outputs"
        outputs.touch()
        for step in self._jobs[one.job]["steps"]:
            if asked := step.get("if"):
                assert asked == "steps.draft.outputs.done != 'true'"
                if "done=true" in outputs.read_text().splitlines():
                    continue
            line = step.get("run")
            if step.get("uses", "").startswith("pypa/gh-action-pypi-publish@"):
                assert step["with"]["skip-existing"] is True
                line = f"upload {step['with']['packages-dir']}*"
            if line is None:
                continue
            env = {
                name: self._valued(said, one.row)
                for name, said in step.get("env", {}).items()
            }
            done = subprocess.run(
                ["bash", "-e", "-c", line],
                cwd=at,
                env={
                    **self._env,
                    "RUNNER_TEMP": str(at),
                    "GITHUB_OUTPUT": str(outputs),
                    **env,
                },
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.said += done.stdout + done.stderr
            if done.returncode:
                return False
        return True

    def _valued(self, said: str, row: dict[str, str]) -> str:
        """What an expression of the workflow comes to."""
        known = {
            "needs.plan.outputs.version": VERSION,
            "needs.plan.outputs.pep440": PEP440,
            "needs.plan.outputs.sha": self._sha,
            "github.token": "a token",
            "steps.app-token.outputs.token": "another token",
            **{f"matrix.{name}": value for name, value in row.items()},
        }
        return re.sub(r"\$\{\{ ([\w.-]+) \}\}", lambda found: known[found[1]], said)


def _holds(run: Run) -> None:
    """What is out was of use as soon as it was: all that it needs went before it."""
    did = run.world()["did"]
    released = did.index("published") if "published" in did else len(did)
    for package, files in DISTRIBUTIONS.items():
        for file in files:
            at = did.index(file) if file in did else len(did)
            # What its programs are fetched from, and what its daemon installs for a flow.
            if package == "hmz-flowrt":
                assert at < released or at == len(did), did
                continue
            assert released < at or at == len(did), did
            needs = [
                need
                for line in PUBLISHED[package]["dependencies"]
                if (need := re.split(r"[^\w-]", line)[0]) in DISTRIBUTIONS
            ]
            for need in needs:
                assert at == len(did) or all(
                    one in did[:at] for one in DISTRIBUTIONS[need]
                ), (file, did)


def _whole(run: Run) -> None:
    """Every file is out, each once, and the release is this run's."""
    world = run.world()
    files = [file for files in DISTRIBUTIONS.values() for file in files]
    assert sorted(world["pypi"]) == sorted(files)
    assert sorted(one for one in world["did"] if one in files) == sorted(files)
    (release,) = world["releases"]
    assert (release["tag_name"], release["draft"]) == (f"v{VERSION}", False)
    assert sorted(one["name"] for one in release["assets"]) == sorted(ASSETS)
    assert {one["state"] for one in release["assets"]} == {"uploaded"}
    assert list(world["refs"]) == [f"refs/tags/v{VERSION}"]
    assert world["did"].count("published") == 1


#: The writes of a release that nothing goes wrong in: each file on PyPI and in the release, and
#: the draft, the tag's object, the tag, and the release out of draft.
WRITES = 2 * len(DISTRIBUTIONS) + len(ASSETS) + 4


def test_a_release_is_whole_and_each_part_of_it_after_what_it_needs(
    tmp_path: Path,
) -> None:
    run = Run(tmp_path)
    assert run.goes(), run.said
    _holds(run)
    _whole(run)
    assert run.world()["writes"] == WRITES


@pytest.mark.parametrize("how", ["not done", "not said"])
@pytest.mark.parametrize("at", range(1, WRITES + 1))
def test_a_release_that_failed_anywhere_is_finished_by_running_it_again(
    tmp_path: Path, at: int, how: str
) -> None:
    run = Run(tmp_path)
    run.fails(at, how)
    assert not run.goes()
    assert "HTTP 502" in run.said, run.said
    # As whoever installs it meanwhile finds it.
    _holds(run)
    assert run.goes(), run.said
    _holds(run)
    _whole(run)


def test_hmz_sdk_waits_for_the_release_itself_and_not_for_its_job(
    tmp_path: Path,
) -> None:
    """Were nothing to hold its job back, its upload would still not start."""
    run = Run(tmp_path, unheld="release")
    assert not run.goes()
    assert "is not published with this run's files" in run.said
    assert not {*DISTRIBUTIONS["hmz-sdk"]} & {*run.world()["pypi"]}
    _holds(run)
    assert run.goes(), run.said
    _whole(run)
