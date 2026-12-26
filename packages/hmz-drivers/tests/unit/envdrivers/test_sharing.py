"""`hmz.envdrivers.sharing`: what a runtime hands out, shared between the runs asking it."""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import threading
from typing import TYPE_CHECKING

import pytest

import hmz.drivers._internal.places as _hmz_places
from hmz.envdrivers import ResourceUnmet
from hmz.envdrivers.sharing import (
    CPUS,
    GPUS,
    HOST,
    MEMORY,
    OWNER,
    PID,
    PROVIDER,
    ROLE,
    Allocation,
    Asked,
    Has,
    Share,
    allocation,
    held,
    held_async,
    here,
    labels,
    shared,
    stale,
)

if TYPE_CHECKING:
    from pathlib import Path

GIB = 1 << 30


def _theirs(name: str, **amounts: object) -> Allocation:
    """A machine another run, pid 4242 on host `h`, holds."""
    return Allocation(name=name, labels={PID: "4242", HOST: "h"}, **amounts)  # pyright: ignore[reportArgumentType]


def test_a_share_is_what_was_asked_and_the_first_free_gpus() -> None:
    has = Has(cpus=8, memory=16 * GIB, gpus=("0", "1", "2"))
    held_ = [_theirs("a", gpus=("0",))]

    share = shared(Asked(cpus=2, memory=GIB, gpus=1), has, held_, where="d", role="box")

    assert share == Share(2.0, GIB, ("1",))


def test_asking_for_nothing_is_given_no_limit() -> None:
    assert shared(Asked(), Has(cpus=1, memory=0), [], where="d", role="box") == Share(
        None, None, ()
    )


def test_two_asks_of_what_is_there_once_the_second_is_unmet_naming_the_holder() -> None:
    has = Has(cpus=4, memory=8 * GIB)
    first = shared(Asked(cpus=3), has, [], where="docker@big", role="a")
    holder = allocation("humanize-big-a-1", labels("big", "a", first))

    with pytest.raises(ResourceUnmet) as unmet:
        shared(Asked(cpus=3), has, [holder], where="docker@big", role="b")

    said = str(unmet.value)
    assert "docker@big has 1 of 4 CPUs free, and 'b' asks for 3" in said
    assert (
        f"3 CPUs held by humanize-big-a-1, pid {os.getpid()} on {socket.gethostname()}"
        in said
    )


def test_everything_short_is_named_at_once() -> None:
    """REQ-ENVDRV-010."""
    has = Has(cpus=2, memory=2 * GIB, gpus=("0",), gpu_memory=8 * GIB, machines=1)
    held_ = [_theirs("x", cpus=1.0, memory=GIB, gpus="all")]

    with pytest.raises(ResourceUnmet) as unmet:
        shared(
            Asked(cpus=2, memory=2 * GIB, gpus=1, gpu_memory=16 * GIB),
            has,
            held_,
            where="d",
            role="r",
        )

    parts = str(unmet.value).split("; ")
    assert (
        parts[0] == "d runs 1 of the 1 machines it may (one held by x, pid 4242 on h)"
    )
    assert parts[1].startswith("d has 1 of 2 CPUs free")
    assert parts[2].startswith("d has 1 GiB of 2 GiB of memory free")
    assert (
        parts[3]
        == "d has 0 of 1 GPUs free, and 'r' asks for 1 (every GPU held by x, pid 4242 on h)"
    )
    assert parts[4] == "d's GPUs have 8 GiB each, and 'r' asks for 16 GiB"


def test_a_gpu_held_by_another_of_its_ids_is_taken() -> None:
    has = Has(
        cpus=1, memory=0, gpus=("GPU-a", "GPU-b"), known={"0": "GPU-a", "1": "GPU-b"}
    )

    share = shared(Asked(gpus=1), has, [_theirs("x", gpus=("0",))], where="d", role="r")

    assert share.gpus == ("GPU-b",)


def test_gpus_bound_but_not_answering_are_said() -> None:
    has = Has(cpus=1, memory=0, gpus=("0",), listed=3)

    with pytest.raises(
        ResourceUnmet, match="1 of the 3 GPUs it lists are usable: 2 are bound"
    ):
        shared(Asked(gpus=2), has, [], where="d", role="r")


def test_no_gpu_listed_is_said() -> None:
    with pytest.raises(ResourceUnmet, match="lists no GPU by name"):
        shared(Asked(gpus=1), Has(cpus=1, memory=0), [], where="d", role="r")
    with pytest.raises(ResourceUnmet, match="no GPU of its host answers"):
        shared(Asked(gpus=1), Has(cpus=1, memory=0, listed=0), [], where="d", role="r")


def test_labels_say_whose_and_what_and_read_back() -> None:
    said = labels(
        "big", "box", Share(1.5, GIB, ("0", "1")), {"team": "a", CPUS: "99", OWNER: "0"}
    )

    assert said == {
        "team": "a",
        OWNER: str(os.getuid()),
        PROVIDER: "big",
        ROLE: "box",
        HOST: socket.gethostname(),
        PID: str(os.getpid()),
        CPUS: "1.5",
        MEMORY: str(GIB),
        GPUS: "0,1",
    }
    assert allocation("m", said) == Allocation("m", 1.5, GIB, ("0", "1"), said)


def test_labels_of_no_limit_hold_none() -> None:
    read = allocation("m", labels("p", "r", Share(None, None, ())))

    assert (read.cpus, read.memory, read.gpus) == (None, None, ())


def test_a_label_written_wrong_holds_none() -> None:
    read = allocation("m", {CPUS: "lots", MEMORY: "1.5", GPUS: "all"})

    assert (read.cpus, read.memory, read.gpus) == (None, None, "all")


def test_here_is_this_users_from_this_host() -> None:
    mine = {OWNER: str(os.getuid()), HOST: socket.gethostname()}

    assert here(mine)
    assert not here({**mine, HOST: "elsewhere"})
    assert not here({**mine, OWNER: str(os.getuid() + 1)})
    assert not here({})


def test_stale_is_a_machine_whose_process_here_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gone = 999_999
    asked: list[tuple[int, int]] = []

    def kill(pid: int, signal: int) -> None:
        asked.append((pid, signal))
        if pid == gone:
            raise ProcessLookupError
        if pid == 1:
            raise PermissionError

    monkeypatch.setattr(os, "kill", kill)
    mine = {OWNER: str(os.getuid()), HOST: socket.gethostname()}

    assert stale(Allocation("a", labels={**mine, PID: str(gone)}))
    assert not stale(Allocation("b", labels={**mine, PID: str(os.getpid())}))
    assert not stale(Allocation("c", labels={**mine, PID: "1"}))
    assert not stale(Allocation("d", labels={**mine, PID: "x"}))
    assert not stale(
        Allocation("e", labels={**mine, HOST: "elsewhere", PID: str(gone)})
    )
    assert asked == [(gone, 0), (os.getpid(), 0), (1, 0)]


def test_held_keeps_a_second_holder_out_until_let_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_hmz_places, "machine", lambda: tmp_path)
    order: list[str] = []
    holding = threading.Event()

    def second() -> None:
        holding.wait()
        with held("docker", "big"):
            order.append("second")

    other = threading.Thread(target=second)
    other.start()
    with held("docker", "big"):
        holding.set()
        other.join(0.3)
        order.append("first")
    other.join(5)

    assert order == ["first", "second"]
    assert (tmp_path / ".docker.big.lock").exists()


def test_held_runtimes_of_different_names_do_not_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_hmz_places, "machine", lambda: tmp_path)

    with held("docker", "a"), held("docker", "b"), held("swarm", "a"):
        pass

    assert sorted(path.name for path in tmp_path.iterdir()) == [
        ".docker.a.lock",
        ".docker.b.lock",
        ".swarm.a.lock",
    ]


def test_held_async_waits_without_blocking_and_a_cancelled_wait_holds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_hmz_places, "machine", lambda: tmp_path)

    async def go() -> list[str]:
        order: list[str] = []
        async with held_async("docker", "big"):
            waiting = asyncio.create_task(_take(order, "cancelled"))
            await asyncio.sleep(0.2)
            assert not waiting.done()
            waiting.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await waiting
            second = asyncio.create_task(_take(order, "second"))
            await asyncio.sleep(0.1)
            order.append("first")
        await asyncio.wait_for(second, 5)
        return order

    assert asyncio.run(go()) == ["first", "second"]


async def _take(order: list[str], name: str) -> None:
    async with held_async("docker", "big"):
        order.append(name)


def test_a_lock_names_no_other_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_hmz_places, "machine", lambda: tmp_path)

    with held("docker", "team/../a"):
        pass

    assert [path.name for path in tmp_path.iterdir()] == [".docker.team%2F..%2Fa.lock"]


@pytest.mark.parametrize("said", ["nan", "inf", "-1", "1e400"])
def test_an_amount_that_is_none_holds_none(said: str) -> None:
    read = allocation("m", {CPUS: said, MEMORY: said})

    assert (read.cpus, read.memory) == (None, None)


@pytest.mark.parametrize("pid", ["²", "99999999999999999999999"])
def test_a_pid_written_wrong_is_never_stale(pid: str) -> None:
    mine = {OWNER: str(os.getuid()), HOST: socket.gethostname(), PID: pid}

    assert not stale(Allocation("a", labels=mine))
