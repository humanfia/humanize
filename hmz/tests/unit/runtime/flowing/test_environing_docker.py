"""What the container backends that are not packages yet still share through docker's module.

Docker's own backend is a package now (`hmz/tests/unit/envbackends/test_builtin_docker.py`);
the swarm, Apple container and Slurm machines still work a runtime's share out here.
"""

from __future__ import annotations

import pytest

from hmz.flows import ResourceUnmet
from hmz.runtime.flowing.environing_docker import Asked, Has, Share, shared
from tests.unit.runtime.flowing.doubles_u11 import Held, held

BOX = Has(cpus=16, memory=64 << 30, gpus=("0", "1", "2", "3"))


def test_a_share_is_exactly_what_was_asked_and_the_first_gpus_nobody_holds() -> None:
    share = shared(
        Asked(cpus=2, memory=1 << 30, gpus=2),
        BOX,
        held(Held("other", cpus=4, gpus=("0",)), Held("all-of-it", gpus=("2",))),
        where="docker@box",
        role="trainer",
    )

    assert share == Share(2.0, 1 << 30, ("1", "3"))


def test_a_role_asking_nothing_is_given_no_limit_and_no_gpu() -> None:
    assert shared(Asked(), BOX, held(), where="docker", role="x") == Share(
        None, None, ()
    )


def test_what_is_short_is_named_with_who_holds_it() -> None:
    with pytest.raises(ResourceUnmet) as raised:
        shared(
            Asked(cpus=10, memory=60 << 30, gpus=4),
            BOX,
            held(Held("hog", cpus=8, memory=8 << 30, gpus=("0",))),
            where="docker@box",
            role="trainer",
        )

    said = str(raised.value)
    assert "docker@box has 8 of 16 CPUs free, and 'trainer' asks for 10" in said
    assert "56 GiB of 64 GiB of memory free" in said
    assert "3 of 4 GPUs free" in said
    assert "held by hog, pid 42 on gpubox" in said


def test_a_container_holding_every_gpu_leaves_none() -> None:
    with pytest.raises(ResourceUnmet, match="0 of 4 GPUs free"):
        shared(
            Asked(gpus=1), BOX, held(Held("x", gpus="all")), where="docker", role="r"
        )


def test_a_gpu_held_by_another_of_its_names_is_held() -> None:
    has = Has(16, 1 << 30, ("0", "1"), known={"GPU-a": "0"})

    share = shared(
        Asked(gpus=1), has, held(Held("x", gpus=("GPU-a",))), where="d", role="r"
    )

    assert share.gpus == ("1",)


def test_no_more_containers_than_the_runtime_may_run() -> None:
    has = Has(16, 1 << 30, (), containers=1)

    with pytest.raises(ResourceUnmet, match="runs 1 of the 1 containers it may"):
        shared(Asked(), has, held(Held("x")), where="docker@box", role="r")


def test_gpus_too_small_for_the_role_are_refused_where_their_size_is_known() -> None:
    small = Has(16, 1 << 30, ("0",), gpu_memory=8 << 30)
    unknown = Has(16, 1 << 30, ("0",))
    asked = Asked(gpus=1, gpu_memory=16 << 30)

    with pytest.raises(ResourceUnmet, match="have 8 GiB each"):
        shared(asked, small, held(), where="d", role="r")
    assert shared(asked, unknown, held(), where="d", role="r").gpus == ("0",)


@pytest.mark.parametrize(
    ("has", "why"),
    [
        (
            Has(1, 1, ("0",), listed=3),
            "1 of the 3 GPUs it lists are usable: 2 are bound",
        ),
        (Has(1, 1, (), listed=0), "no GPU of its host answers"),
        (Has(1, 1, ()), "its daemon lists no GPU by name"),
    ],
    ids=["some-do-not-answer", "none-answers", "none-listed"],
)
def test_too_few_gpus_say_why_there_are_so_few(has: Has, why: str) -> None:
    with pytest.raises(ResourceUnmet, match=why):
        shared(Asked(gpus=2), has, held(), where="d", role="r")
