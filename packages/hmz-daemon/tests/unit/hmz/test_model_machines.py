"""What a runtime is, written down: `hmz.model.machines`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from hmz.daemon._internal.model import machines
from hmz.daemon._internal.model.machines import (
    APPLE_CONTAINER,
    DOCKER,
    DRIVERS,
    IMPORTED,
    SLURM,
    SSH,
    SWARM,
    TYPED,
    Runtime,
    SSHHost,
    check_fallback,
    check_workdir,
    destination,
    docker_endpoint,
    imported_as,
    new,
)

# ------------------------------------------------------------------------ the record


def test_a_runtime_of_any_driver_keeps_its_config_as_written() -> None:
    made = new(
        "e2b", "sb", template="base", workdir="/w", fallback=["docker:box"], made=TYPED
    )

    assert made == Runtime(
        driver="e2b",
        name="sb",
        config={"template": "base", "made": TYPED},
        workdir="/w",
        fallback=("docker:box",),
    )
    assert made.made == TYPED
    assert made.settings() == {"template": "base", "made": TYPED, "name": "sb"}
    assert made.held() == {
        "driver": "e2b",
        "name": "sb",
        "config": {"template": "base", "made": TYPED},
        "workdir": "/w",
        "fallback": ["docker:box"],
        "auto": False,
    }


def test_a_runtime_is_kept_as_one_table_its_workdir_only_where_it_has_one() -> None:
    assert new(SSH, "gpu", host="h", workdir="/w").entry() == {
        "host": "h",
        "workdir": "/w",
        "fallback": [],
    }
    assert new(DOCKER, "box", gpus=["0"], fallback=["ssh:gpu"]).entry() == {
        "gpus": ["0"],
        "fallback": ["ssh:gpu"],
    }


def test_a_runtime_that_says_not_how_it_was_made_says_nothing() -> None:
    assert new("toy", "t").made == ""
    assert new(SSH, "h", made=IMPORTED).made == IMPORTED


@pytest.mark.parametrize("harness", [{"harness": "local"}, {"affinity": ["self"]}])
def test_where_a_harness_ran_as_an_earlier_release_wrote_it_is_read_past(
    harness: dict[str, Any],
) -> None:
    assert new(SSH, "gpu", host="h", **harness).config == {"host": "h"}


def test_a_field_called_harness_is_another_drivers_own() -> None:
    assert new("toy", "t", harness="x").config == {"harness": "x"}


@pytest.mark.parametrize(
    ("driver", "name", "fields", "why"),
    [
        ("E2B", "sb", {}, "not an env driver id"),
        ("local", "sb", {}, "local has no runtimes"),
        ("e2b", "sb", {"fallback": ["local:x"]}, "names local, which has no runtimes"),
        ("e2b", "-sb", {}, "invalid runtime name"),
        ("e2b", "sb", {"fallback": "docker:box"}, "fallback cannot be"),
        ("e2b", "sb", {"fallback": ["e2b:sb"]}, "cannot fall back to itself"),
        ("e2b", "sb", {"fallback": ["No_Id:box"]}, "must be <driver>:<name>"),
        ("e2b", "sb", {"fallback": ["a:b", "a:b"]}, "named twice"),
        ("e2b", "sb", {"workdir": 3}, "workdir cannot be"),
        ("e2b", "sb", {"workdir": "relative"}, "must be absolute or under ~/"),
    ],
)
def test_what_no_runtime_is_is_refused(
    driver: str, name: str, fields: dict[str, Any], why: str
) -> None:
    with pytest.raises(ValueError, match=why):
        new(driver, name, **fields)


@pytest.mark.parametrize("key", ["driver", "name", "workdir", "fallback"])
def test_what_is_humanizes_own_is_no_field_of_a_config(key: str) -> None:
    with pytest.raises(ValueError, match="is no field of its config"):
        Runtime(driver="e2b", name="sb", config={key: "x"})


def test_a_runtime_may_fall_back_to_any_drivers_runtime() -> None:
    made = new(SSH, "x", host="h", fallback=["e2b:sandbox", "docker:box"])

    assert made.fallback == ("e2b:sandbox", "docker:box")


@pytest.mark.parametrize("workdir", ["", "~", "~/w", "/abs"])
def test_a_workdir_is_absolute_or_under_home(workdir: str) -> None:
    assert check_workdir(workdir) == workdir
    assert new(SSH, "x", workdir=workdir).workdir == workdir


@pytest.mark.parametrize("workdir", ["w", "~x", 'a"b', "/a\nb"])
def test_what_is_no_workdir_is_refused(workdir: str) -> None:
    with pytest.raises(ValueError, match="workdir"):
        check_workdir(workdir)


def test_a_fallback_list_is_checked_against_its_own_runtime() -> None:
    check_fallback(SSH, "a", ("docker:b",))
    with pytest.raises(ValueError, match="cannot fall back to itself"):
        check_fallback(SSH, "a", ("ssh:a",))


def test_a_runtime_says_the_file_it_is_kept_in_once_something_keeps_them() -> None:
    was = machines.keeps(None)
    try:
        with pytest.raises(LookupError):
            _ = new(SSH, "box").at

        assert machines.keeps(lambda: Path("/kept/settings.toml")) is None

        assert new(SSH, "box").at == Path("/kept/settings.toml")
    finally:
        machines.keeps(was)


def test_the_drivers_an_old_spelling_may_name_are_humanizes_own() -> None:
    assert DRIVERS == (SSH, DOCKER, SWARM, APPLE_CONTAINER, SLURM)


# ------------------------------------------------------------------- what is checked


@pytest.mark.parametrize(
    "endpoint",
    [
        "local",
        "unix:///var/run/docker.sock",
        "tcp://h:2376",
        "ssh://me@h:22",
        "ssh:gpu",
        "context:prod",
    ],
)
def test_every_spelling_of_a_daemon_is_taken(endpoint: str) -> None:
    assert docker_endpoint(endpoint) == endpoint


@pytest.mark.parametrize(
    "endpoint", ["nowhere", "tcp://h:0", "tcp://h", "tcp://h:1?x=y"]
)
def test_an_endpoint_that_does_not_read_is_refused(endpoint: str) -> None:
    with pytest.raises(ValueError, match="is not a docker endpoint"):
        docker_endpoint(endpoint)


@pytest.mark.parametrize(
    ("via", "said"), [("me@h:22", True), ("h", True), ("a b", False), ("-o", False)]
)
def test_an_ssh_destination_is_one_a_docker_endpoint_may_be(
    via: str, said: bool
) -> None:
    assert destination(via) is said


@pytest.mark.parametrize(
    ("alias", "name"), [("gpu", "gpu"), ("a+b", "a-b"), ("._x", "x"), ("+", "")]
)
def test_a_host_is_imported_under_its_alias_made_a_name(alias: str, name: str) -> None:
    assert imported_as(alias) == name


def test_an_ssh_host_is_what_ssh_resolves_it_to() -> None:
    one = SSHHost("box", "10.0.0.1", "me", 22)

    assert (one.identity_files, one.proxy_jump) == ((), "")
