"""A real `coganchor controller`, driven over its Unix socket as the daemon side drives it.

The controller is the one door the daemon side has to cogs and anchors: JSON-RPC 2.0, one
message a line, on a socket of the test's own. Through it, programs run on this machine, an
anchor is opened on a target and its files and commands reached, a TCP connection is made from
the target, and a turn of a stand-in agent is taken. A method a build of the controller does
not serve yet skips the test that needs it, by what `rpc.discover` says or what the call
answers; nothing here asks which branch it is on.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import signal
import socket
import stat
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from jsonschema import Draft7Validator
from referencing import Registry
from referencing.jsonschema import DRAFT7

import hmz.coganchor._internal.places as _hmz_places
from hmz.coganchor import binary, controller
from hmz.coganchor._internal.rpc import admit
from hmz.coganchor.fence import READ, Fence
from tests.support.doubles_anchor import (
    GATED,
    LOADER,
    Controlled,
    RpcError,
    controlled,
    echoing,
    fakes,
    helper,
    packed,
    unpacked,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

#: The directory a client names, which the anchor answers from a real one.
VIRTUAL = "/project"

#: How long anything here may take before it is a hang.
PATIENCE = 60

#: The controller's methods, as prot states them.
DOCUMENT = (
    Path(__file__).resolve().parents[4] / "protocol" / "coganchor" / "openrpc.json"
)

#: A mirrored session's agent is supervised by ptrace, which only Linux has, so a mirrored
#: session needs a Linux harness machine; elsewhere a cog drives the target's own program.
SUPERVISED = pytest.mark.skipif(
    sys.platform != "linux", reason="a mirrored session needs Linux"
)


@pytest.fixture
def control() -> Iterator[Controlled]:
    """A controller of the test's own, greeted."""
    with controlled() as held:
        yield held


@pytest.fixture
def real(tmp_path: Path) -> Path:
    """The directory an anchor exports as :data:`VIRTUAL`."""
    held = tmp_path / "target"
    held.mkdir()
    return held.resolve()


@pytest.fixture
def anchor(control: Controlled, real: Path) -> str:
    """An anchor opened on this machine, exporting `real` as :data:`VIRTUAL`."""
    opened = control.call(
        "anchors.open",
        target=f"local:{real}",
        exports=[{"virtual": VIRTUAL, "real": str(real)}],
    )
    return str(opened["anchor"])


def _errno(error: RpcError) -> Any:
    """The OS error an anchor's failure carries, as a number or its name."""
    return cast("dict[str, Any]", error.data or {}).get("errno")


def _is(error: RpcError, *codes: int) -> bool:
    """Whether an anchor's failure is one of `codes`, however `errno` is spelled."""
    said = _errno(error)
    return said in codes or said in {errno.errorcode[one] for one in codes}


def _ran(
    control: Controlled,
    anchor: str,
    argv: list[str],
    *,
    feeding: bytes = b"",
    **options: Any,
) -> tuple[dict[str, Any], dict[int, bytes]]:
    """Runs `argv` on the anchor in :data:`VIRTUAL`, feeds it, and waits for it to end.

    Returns:
      How it ended, and what it wrote, by stream.
    """
    started = control.call(
        "exec.start",
        anchor=anchor,
        argv=argv,
        cwd=VIRTUAL,
        env={},
        tty=options.pop("tty", False),
        **options,
    )
    if feeding:
        control.call("exec.stdin", exec=started["exec"], data=packed(feeding))
    control.call("exec.stdin", exec=started["exec"], data="", eof=True)
    exited = control.until("exec.exited", started["sub"], timeout=PATIENCE)
    return exited, control.said("exec.output", started["sub"])


# --- the session ----------------------------------------------------------------------------


def test_a_client_is_greeted_with_the_protocol_and_the_controllers_pid(
    control: Controlled,
) -> None:
    documented = json.loads(DOCUMENT.read_text("utf-8"))
    # The contract's own version, which admits the client of this package.
    assert control.greeted["protocol"] == documented["info"]["version"]
    admit(controller.PROTOCOL, ours=control.greeted["protocol"])
    assert isinstance(control.greeted["version"], str)
    os.kill(control.pid, 0)  # alive, and a process of this user's


@pytest.mark.parametrize(
    ("sandbox", "supervised"),
    [("auto", False), ("landlock", False), ("bwrap", False), ("bwrap", True)],
)
def test_what_this_machine_can_fence_is_answered_as_the_protocol_states(
    control: Controlled, sandbox: str, supervised: bool
) -> None:
    """`fence.able` on this machine, held to the result its document states.

    On Linux, also what that result promises of itself: each backend's probes only where
    `sandbox` tries it -- Landlock's unless bubblewrap is pinned, bubblewrap's where pinned and,
    under `auto`, for each fence Landlock cannot hold, never for a supervised agent's wall -- and
    a cause in `missing` exactly where a capability is not there. On a Mac, none of those.
    """
    document = json.loads(DOCUMENT.read_text("utf-8"))
    at = next(
        i for i, one in enumerate(document["methods"]) if one["name"] == "fence.able"
    )
    registry: Registry[Any] = Registry[Any]().with_resource(
        "urn:hmz:coganchor", DRAFT7.create_resource(document)
    )
    schema: Any = Draft7Validator(
        {"$ref": f"urn:hmz:coganchor#/methods/{at}/result/schema"}, registry=registry
    )

    said = control.call("fence.able", sandbox=sandbox, supervised=supervised)

    assert [one.message for one in schema.iter_errors(said)] == [], said
    landlock = ("landlock", "seccomp", "loopback")
    if sys.platform != "linux":
        assert not [
            one for one in (*landlock, "bubblewrap", "missing") if one in said
        ], said
        return
    landlocked = sandbox != "bwrap" or supervised
    reported = [one for one in landlock if one in said]
    assert reported == (list(landlock) if landlocked else []), said
    for capability in ("fs", "net"):
        why = said["missing"][capability]
        assert (why is None) is said[capability], said
        assert why is None or why.strip(), said
    tried: list[str]
    if supervised or sandbox == "landlock":
        tried = []
    elif sandbox == "bwrap":
        tried = ["fs", "net"]
    else:
        alone = control.call("fence.able", sandbox="landlock", supervised=False)
        tried = [one for one in ("fs", "net") if not alone[one]]
    # Where bubblewrap is tried for a capability, its probe is what decides it.
    if tried:
        assert said["bubblewrap"] == {one: said[one] for one in tried}, said
    else:
        assert "bubblewrap" not in said, said


# --- programs on this machine ---------------------------------------------------------------


def test_a_program_run_here_gives_back_its_streams_and_status(
    control: Controlled,
) -> None:
    ran = control.call(
        "procs.run",
        argv=["/bin/sh", "-c", "cat; echo oops >&2; exit 3"],
        input=packed(b"fed\n"),
    )

    assert ran["exit_code"] == 3
    assert unpacked(ran["stdout"]) == b"fed\n"
    assert unpacked(ran["stderr"]) == b"oops\n"


def test_a_program_run_here_out_of_time_is_ended(control: Controlled) -> None:
    ran = control.call("procs.run", argv=["/bin/sh", "-c", "exec sleep 30"], timeout=1)

    assert ran.get("exit_code") not in (0, None) or ran.get("signal") is not None


@pytest.mark.skipif(sys.platform != "linux", reason="a process is looked at in /proc")
def test_a_held_programs_cog_starts_from_the_root_with_no_environment(
    control: Controlled, tmp_path: Path
) -> None:
    """A fenced `procs.run`'s plain cog starts from `/` with no environment.

    The cog runs outside the fence, while the program it holds finds its own environment
    and directory, as it always did.
    """
    if not control.call("fence.able")["fs"]:
        pytest.skip("this machine cannot fence a program")
    work, gate = tmp_path / "work", tmp_path / "gate"
    work.mkdir()
    gate.mkdir()
    fence = Fence(read=("/",), write=(str(gate),))
    env = {**os.environ, **LOADER, "ONLY_FOR_THE_PROGRAM": "yes"}
    ran: dict[str, Any] = {}

    def run() -> None:
        ran.update(
            control.call(
                "procs.run",
                argv=[sys.executable, "-I", "-c", GATED, str(gate)],
                fence={"policy": json.loads(fence.dumps())},
                cwd=str(work),
                env=env,
                timeout=PATIENCE,
            )
        )

    running = threading.Thread(target=run)
    running.start()
    try:
        own, at = helper(
            control.pid, "coganchor", gate, alive=running.is_alive, word="--plain"
        )
    finally:
        (gate / "go").touch()
        running.join(PATIENCE)

    if own:  # names alone, never values, in what a failure says
        pytest.fail(f"the cog was started with {sorted(own)}")
    assert at == "/"
    assert ran.get("exit_code") == 0, unpacked(ran.get("stderr", ""))
    said = json.loads(unpacked(ran["stdout"]))
    assert said["cwd"] == str(work.resolve())
    assert {name: said["env"].get(name) for name in LOADER} == LOADER
    assert said["env"]["ONLY_FOR_THE_PROGRAM"] == "yes"


# --- a target --------------------------------------------------------------------------------


def test_a_local_target_is_checked_for_its_machine_and_exports(
    control: Controlled, real: Path
) -> None:
    found = control.call("targets.check", target=f"local:{real}")

    assert found["platform"] == sys.platform
    assert isinstance(found["pid"], int)
    assert found["hostname"]
    assert set(found["fence"]) >= {"fs", "net"}


def test_one_anchor_per_machine_is_shared_and_outlives_each_controller(
    real: Path,
) -> None:
    (real / "a.txt").write_text("a\n")
    exports = [{"virtual": VIRTUAL, "real": str(real)}]
    with controlled() as one:
        pid = one.call("targets.check", target=f"local:{real}")["pid"]
        opened = one.call("anchors.open", target=f"local:{real}", exports=exports)
        with controlled() as two:
            assert two.call("targets.check", target=f"local:{real}")["pid"] == pid
            theirs = two.call("anchors.open", target=f"local:{real}", exports=[])
            # Its own channel, its own exports: none.
            with pytest.raises(RpcError):
                two.call("fs.stat", anchor=theirs["anchor"], path=f"{VIRTUAL}/a.txt")
        # The other controller and its channel gone, this one's is as it was.
        found = one.call("fs.stat", anchor=opened["anchor"], path=f"{VIRTUAL}/a.txt")
        assert found["size"] == 2
    os.kill(pid, 0)  # the anchor waits out its idle time
    machine = _hmz_places.machine_path()
    assert json.loads((machine / "anchor.json").read_text())["pid"] == pid
    assert (machine / "anchor.sock").is_socket()


def test_a_file_written_through_the_anchor_lands_on_the_target_and_reads_back(
    control: Controlled, anchor: str, real: Path
) -> None:
    payload = os.urandom(300_000)

    control.call(
        "fs.write",
        anchor=anchor,
        path=f"{VIRTUAL}/blob.bin",
        offset=0,
        data=packed(payload),
        mode=0o640,
    )
    read = control.call("fs.read", anchor=anchor, path=f"{VIRTUAL}/blob.bin", offset=0)

    assert (real / "blob.bin").read_bytes() == payload
    assert unpacked(read["data"]) == payload
    assert stat.S_IMODE((real / "blob.bin").stat().st_mode) == 0o640
    # Written aside and renamed over: nothing else is left.
    assert sorted(one.name for one in real.iterdir()) == ["blob.bin"]


def test_a_listing_says_what_each_entry_is(
    control: Controlled, anchor: str, real: Path
) -> None:
    (real / "dir").mkdir()
    (real / "file").write_text("12345")
    (real / "link").symlink_to("file")

    listed = control.call("fs.listdir", anchor=anchor, path=VIRTUAL)
    entries = {one["name"]: one for one in listed["entries"]}

    assert {name: one["kind"] for name, one in entries.items()} == {
        "dir": "dir",
        "file": "file",
        "link": "link",
    }
    assert entries["file"]["size"] == 5
    assert entries["link"]["target"] == "file"


def test_mutations_through_the_anchor_are_applied_on_the_target(
    control: Controlled, anchor: str, real: Path
) -> None:
    def fs(op: str, **params: Any) -> Any:
        return control.call(f"fs.{op}", anchor=anchor, **params)

    fs("mkdir", path=f"{VIRTUAL}/a/b", parents=True)
    fs("write", path=f"{VIRTUAL}/a/b/f", offset=0, data=packed(b"hello"))
    fs("rename", src=f"{VIRTUAL}/a/b/f", dst=f"{VIRTUAL}/a/g")
    fs("symlink", path=f"{VIRTUAL}/a/l", target="g")
    fs("link", src=f"{VIRTUAL}/a/g", dst=f"{VIRTUAL}/a/h")
    fs("chmod", path=f"{VIRTUAL}/a/g", mode=0o600)
    fs("truncate", path=f"{VIRTUAL}/a/g", size=2)
    fs("utime", path=f"{VIRTUAL}/a/g", atime_ns=1_000_000_000, mtime_ns=2_000_000_000)
    fs("rmdir", path=f"{VIRTUAL}/a/b")

    a = real / "a"
    assert sorted(one.name for one in a.iterdir()) == ["g", "h", "l"]
    assert (a / "g").read_bytes() == b"he"
    assert (a / "l").readlink().name == "g"
    assert fs("readlink", path=f"{VIRTUAL}/a/l")["target"] == "g"
    assert fs("stat", path=f"{VIRTUAL}/a/l")["kind"] == "link"
    said = fs("stat", path=f"{VIRTUAL}/a/g")
    assert (said["kind"], said["size"], said["mtime_ns"]) == ("file", 2, 2_000_000_000)
    assert stat.S_IMODE(said["mode"]) == 0o600
    assert (a / "g").stat().st_ino == (a / "h").stat().st_ino

    fs("unlink", path=f"{VIRTUAL}/a/h")
    assert not (a / "h").exists()


def test_a_missing_path_fails_with_the_targets_own_errno(
    control: Controlled, anchor: str
) -> None:
    with pytest.raises(RpcError) as failed:
        control.call("fs.stat", anchor=anchor, path=f"{VIRTUAL}/nope")

    assert _is(failed.value, errno.ENOENT)


def test_a_path_outside_every_export_is_refused(
    control: Controlled, anchor: str
) -> None:
    for path in ("/etc/hosts", f"{VIRTUAL}/../../etc/hosts"):
        with pytest.raises(RpcError) as failed:
            control.call("fs.stat", anchor=anchor, path=path)
        assert _is(failed.value, errno.EACCES, errno.EPERM, errno.ENOENT), path


def test_a_closed_anchor_is_not_reached_again(control: Controlled, anchor: str) -> None:
    control.call("anchors.close", anchor=anchor)

    with pytest.raises(RpcError):
        control.call("fs.stat", anchor=anchor, path=VIRTUAL)


# --- commands on the target ------------------------------------------------------------------


def test_a_command_runs_in_the_targets_directory_with_its_own_streams(
    control: Controlled, anchor: str, real: Path
) -> None:
    (real / "note").write_text("on the target\n")

    exited, said = _ran(
        control,
        anchor,
        ["/bin/sh", "-c", f"pwd; cat note; cat; echo oops >&2; exit 4 # {VIRTUAL}"],
        feeding=b"from stdin\n",
    )

    assert exited.get("exit_code") == 4
    assert said.get(1, b"").decode().splitlines() == [
        str(real),
        "on the target",
        "from stdin",
    ]
    assert said.get(2) == b"oops\n"


def test_a_program_the_target_has_not_got_fails_as_missing(
    control: Controlled, anchor: str
) -> None:
    with pytest.raises(RpcError) as failed:
        _ran(control, anchor, ["/no/such/program"])

    assert _is(failed.value, errno.ENOENT)


def test_a_signal_sent_through_the_controller_reaches_the_command(
    control: Controlled, anchor: str
) -> None:
    started = control.call(
        "exec.start",
        anchor=anchor,
        argv=["/bin/sh", "-c", "echo up; exec sleep 30"],
        cwd=VIRTUAL,
        env={},
        tty=False,
    )
    control.until("exec.output", started["sub"], timeout=PATIENCE)

    control.call("exec.signal", exec=started["exec"], sig=int(signal.SIGTERM))

    exited = control.until("exec.exited", started["sub"], timeout=PATIENCE)
    assert exited.get("signal") == int(signal.SIGTERM)


def test_a_command_given_a_tty_sees_one_and_its_window_resized(
    control: Controlled, anchor: str
) -> None:
    started = control.call(
        "exec.start",
        anchor=anchor,
        argv=["/bin/sh", "-c", "test -t 1 && echo tty; stty size; read x; stty size"],
        cwd=VIRTUAL,
        env={},
        tty=True,
        winsize=[24, 80],
    )
    control.until(
        "exec.output",
        started["sub"],
        timeout=PATIENCE,
        then=lambda _: (
            b"24 80" in control.said("exec.output", started["sub"]).get(1, b"")
        ),
    )

    control.call("exec.resize", exec=started["exec"], rows=40, cols=100)
    control.call("exec.stdin", exec=started["exec"], data=packed(b"\n"))

    control.until("exec.exited", started["sub"], timeout=PATIENCE)
    said = control.said("exec.output", started["sub"]).get(1, b"")
    assert b"tty" in said
    assert b"40 100" in said


def test_a_fenced_command_runs_inside_the_targets_wall(
    control: Controlled, anchor: str, real: Path
) -> None:
    checked = control.call("targets.check", target=f"local:{real}")
    if not checked["fence"]["fs"]:
        pytest.skip("this machine cannot fence a command")
    (real / "note").write_text("on the target\n")

    exited, said = _ran(
        control,
        anchor,
        ["/bin/sh", "-c", "cat note; touch written"],
        fence={"rules": [["/", READ], ["~", READ], [".", READ]], "online": True},
    )

    # The workspace read, and not written: the wall is the target's own, around its paths.
    assert said.get(1) == b"on the target\n"
    assert exited.get("exit_code") not in (0, None) or exited.get("signal") is not None
    assert not (real / "written").exists()


def test_an_unfenced_command_runs_without_the_wall(
    control: Controlled, anchor: str, real: Path
) -> None:
    outside = real.parent / "outside"
    outside.mkdir()

    exited, _ = _ran(control, anchor, ["/bin/sh", "-c", f"touch {outside}/reached"])

    assert exited.get("exit_code") == 0
    assert (outside / "reached").exists()


def test_rules_that_are_no_fences_are_refused(
    control: Controlled, anchor: str, real: Path
) -> None:
    ran_at = real / "ran"

    with pytest.raises(RpcError):
        _ran(
            control,
            anchor,
            ["/bin/sh", "-c", f"touch {ran_at}"],
            fence={"rules": [["/", "most"]], "online": True},
        )

    assert not ran_at.exists()


# --- connections from the target -------------------------------------------------------------


def test_a_tunnel_opened_from_the_target_carries_bytes_both_ways(
    control: Controlled, anchor: str
) -> None:
    for host, port in echoing("127.0.0.1"):
        opened = control.call("tunnel.open", anchor=anchor, host=host, port=port)

        control.call("tunnel.send", tunnel=opened["tunnel"], data=packed(b"ping"))
        control.call("tunnel.send", tunnel=opened["tunnel"], data="", eof=True)

        control.until(
            "tunnel.data",
            opened["sub"],
            timeout=PATIENCE,
            then=lambda _, sub=opened["sub"]: (
                control.said("tunnel.data", sub).get(1, b"").startswith(b"echo:ping")
            ),
        )
        assert b"".join(control.said("tunnel.data", opened["sub"]).values()) == (
            b"echo:ping"
        )


def test_a_tunnel_to_a_port_nobody_listens_on_fails_when_it_is_opened(
    control: Controlled, anchor: str
) -> None:
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        port = held.getsockname()[1]

    with pytest.raises(RpcError) as refused:
        control.call("tunnel.open", anchor=anchor, host="127.0.0.1", port=port)

    assert refused.value.code == 409
    assert _is(refused.value, errno.ECONNREFUSED)


# --- turns -----------------------------------------------------------------------------------


@SUPERVISED
def test_a_turn_of_a_stand_in_agent_carries_its_streams_and_its_status(
    control: Controlled, real: Path
) -> None:
    started = control.call(
        "turns.start",
        cog={
            "target": f"local:{real}",
            "workspace": "/w",
            "shadow": str(real.with_name("mirror")),
        },
        argv=["/bin/sh", "-c", 'echo agent; read line; echo "got:$line"; exit 5'],
    )
    control.until("turns.output", started["sub"], timeout=PATIENCE)

    control.call("turns.stdin", turn=started["turn"], data=packed(b"hi\n"), eof=True)

    exited = control.until("turns.exited", started["sub"], timeout=PATIENCE)
    assert exited.get("exit_code") == 5
    said = control.said("turns.output", started["sub"]).get(1, b"").decode()
    assert said.splitlines() == ["agent", "got:hi"]


def test_a_native_turn_runs_the_targets_program_over_the_cogs_edge(
    control: Controlled, real: Path
) -> None:
    (real / "said.txt").write_text("from the target\n")
    started = control.call(
        "turns.start",
        cog={"target": f"local:{real}", "workspace": str(real), "native": True},
        argv=["/bin/sh", "-c", "cat said.txt; read line; echo got:$line; exit 5"],
    )
    control.call("turns.stdin", turn=started["turn"], data=packed(b"hi\n"), eof=True)

    exited = control.until("turns.exited", started["sub"], timeout=PATIENCE)
    assert exited.get("exit_code") == 5
    said = control.said("turns.output", started["sub"]).get(1, b"").decode()
    assert said.splitlines() == ["from the target", "got:hi"]


def test_a_turn_with_no_cog_is_a_program_of_this_machine(
    control: Controlled, real: Path
) -> None:
    started = control.call(
        "turns.start",
        argv=["/bin/sh", "-c", "pwd; exit 4"],
        cwd=str(real),
    )

    exited = control.until("turns.exited", started["sub"], timeout=PATIENCE)
    assert exited.get("exit_code") == 4
    said = control.said("turns.output", started["sub"]).get(1, b"").decode()
    assert os.path.realpath(said.strip()) == str(real)


def test_turns_of_every_controller_run_side_by_side_on_one_cog_that_outlives_them(
    real: Path,
) -> None:
    machine = _hmz_places.machine_path()
    with controlled() as one, controlled() as two:
        long = one.call("turns.start", argv=["/bin/sh", "-c", "echo up; exec sleep 60"])
        one.until("turns.output", long["sub"], timeout=PATIENCE)
        short = two.call(
            "turns.start", argv=["/bin/sh", "-c", "pwd; exit 6"], cwd=str(real)
        )
        exited = two.until("turns.exited", short["sub"], timeout=PATIENCE)
        assert exited.get("exit_code") == 6
        cog = json.loads((machine / "cog.json").read_text())["pid"]
        # The program is the cog's child, never a process of the controller's own.
        assert long["pid"] != cog
        os.kill(long["pid"], 0)
        one.call("turns.signal", turn=long["turn"], sig=int(signal.SIGKILL))
        exited = one.until("turns.exited", long["sub"], timeout=PATIENCE)
        assert exited.get("signal") == int(signal.SIGKILL)
    os.kill(cog, 0)  # the cog waits out its idle time
    assert (machine / "cog.sock").is_socket()


def test_closing_a_session_ends_its_turns_and_not_another_sessions(
    real: Path,
) -> None:
    with controlled() as keeping:
        kept = keeping.call("turns.start", argv=["/bin/sh", "-c", "sleep 2; echo kept"])
        with controlled() as closing:
            ended = closing.call("turns.start", argv=["/bin/sh", "-c", "exec sleep 60"])
        exited = keeping.until("turns.exited", kept["sub"], timeout=PATIENCE)
        assert exited.get("exit_code") == 0
        said = keeping.said("turns.output", kept["sub"]).get(1, b"")
        assert said == b"kept\n"
        deadline = time.monotonic() + PATIENCE
        while time.monotonic() < deadline:
            try:
                os.kill(ended["pid"], 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            pytest.fail("a turn outlived its session")


@SUPERVISED
def test_a_turn_signalled_through_the_controller_ends_by_that_signal(
    control: Controlled, real: Path
) -> None:
    started = control.call(
        "turns.start",
        cog={
            "target": f"local:{real}",
            "workspace": "/w",
            "shadow": str(real.with_name("mirror")),
        },
        argv=["/bin/sh", "-c", "echo up; exec sleep 30"],
    )
    control.until("turns.output", started["sub"], timeout=PATIENCE)

    control.call("turns.signal", turn=started["turn"], sig=int(signal.SIGTERM))

    exited = control.until("turns.exited", started["sub"], timeout=PATIENCE)
    assert exited.get("signal") == int(signal.SIGTERM) or exited.get("exit_code") == (
        128 + int(signal.SIGTERM)
    )


# --- nodes on other machines -----------------------------------------------------------------


def test_coganchor_is_shipped_over_ssh_once_and_serves_the_anchor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, real: Path
) -> None:
    far = fakes(tmp_path, monkeypatch)
    target = f"ssh://ship-{tmp_path.name}"
    (real / "a.txt").write_text("a\n")

    with controlled() as control:
        for _ in range(2):
            opened = control.call(
                "anchors.open",
                target=target,
                exports=[{"virtual": VIRTUAL, "real": str(real)}],
            )
            listed = control.call("fs.listdir", anchor=opened["anchor"], path=VIRTUAL)
            assert [one["name"] for one in listed["entries"]] == ["a.txt"]
            control.call("anchors.close", anchor=opened["anchor"])

    built = binary.here().read_bytes()
    landed = far.home / ".cache" / "hmz"
    digest = hashlib.sha256(built).hexdigest()[:16]
    assert [one.name for one in landed.iterdir()] == [f"coganchor-{digest}"]
    assert stat.S_IMODE((landed / f"coganchor-{digest}").stat().st_mode) == 0o700
    assert all("-T" in argv for argv in far.calls("ssh"))


@pytest.mark.parametrize("user", [None, os.getuid()], ids=["root", "user"])
def test_a_docker_container_is_reached_through_docker_exec_in_its_own_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, real: Path, user: int | None
) -> None:
    far = fakes(tmp_path, monkeypatch)
    name = f"box-{tmp_path.name}"
    (real / "a.txt").write_text("a\n")

    with controlled() as control:
        opened = control.call(
            "anchors.open",
            target=f"docker://{name}" + ("" if user is None else f"?user={user}"),
            exports=[{"virtual": VIRTUAL, "real": str(real)}],
        )
        exited, said = _ran(control, opened["anchor"], ["/bin/sh", "-c", "cat a.txt"])

    assert exited.get("exit_code") == 0
    assert said.get(1) == b"a\n"
    if user is None:
        assert list((far.root / "tmp" / "hmz").glob("coganchor-*"))
        assert all(argv[:3] == ["exec", "-i", name] for argv in far.calls("docker"))
    else:
        cache = far.root / "tmp" / f"hmz-{user}"
        assert list(cache.glob("coganchor-*"))
        assert stat.S_IMODE(cache.lstat().st_mode) == 0o700
        assert all(
            argv[:5] == ["exec", "-i", "-u", str(user), name]
            for argv in far.calls("docker")
        )
