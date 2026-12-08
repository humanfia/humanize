"""The runtimes written down in Humanize's settings: `hmz.coganchor.machines.store`."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import settings
from hmz.coganchor.machines.store import (
    add,
    backend_runtimes,
    daemon,
    daemon_of,
    fallbacks,
    find,
    find_backend,
    imports,
    node_of,
    remove,
    respelled,
    runtimes,
    saved,
    target,
    workdir_of,
    write,
)
from hmz.coganchor.transport import Endpoint
from hmz.model.machines import (
    APPLE_CONTAINER,
    DOCKER,
    IMPORTED,
    SLURM,
    SSH,
    SWARM,
    AppleContainerRuntime,
    BackendRuntime,
    DockerRuntime,
    SlurmRuntime,
    SSHRuntime,
    SwarmRuntime,
)

if TYPE_CHECKING:
    from pathlib import Path


def written() -> dict[str, Any]:
    return tomllib.loads(settings.where().read_text())


# ------------------------------------------------------------------------------ store


def test_an_ssh_runtime_is_dialled_with_everything_it_says() -> None:
    runtime = SSHRuntime(
        name="gpu", host="10.0.0.1", user="me", port=2222, alias="gpu-alias"
    )

    assert target(runtime).startswith("ssh://me@gpu-alias:2222?")
    assert target(SSHRuntime(name="box", host="box.example")) == "ssh://box.example"
    assert runtime.at == settings.where()


def test_nothing_is_saved_until_something_is_written() -> None:
    assert runtimes() == []
    assert find(SSH, "gpu") is None
    assert not saved(SSH, "gpu")


def test_a_runtime_written_down_is_read_back() -> None:
    made = SSHRuntime(name="gpu", host="h", fallback=("docker:box",))

    assert add(made) == made

    assert find(SSH, "gpu") == made
    assert saved(SSH, "gpu")
    assert written()["runtimes"]["ssh"]["gpu"]["host"] == "h"
    assert "backend" not in written()["runtimes"]["ssh"]["gpu"]


def test_a_runtime_cannot_be_added_twice() -> None:
    add(SSHRuntime(name="gpu", host="h"))

    with pytest.raises(ValueError, match="already exists"):
        add(SSHRuntime(name="gpu", host="other"))


def test_writing_replaces_what_was_there() -> None:
    add(SSHRuntime(name="gpu", host="h", user="a"))

    write(SSHRuntime(name="gpu", host="h2"))

    assert find(SSH, "gpu") == SSHRuntime(name="gpu", host="h2")


def test_writing_keeps_every_other_setting() -> None:
    settings.changes(lambda held: held.update(theme="dark", runtimes="junk"))

    write(DockerRuntime(name="box"))

    assert written()["theme"] == "dark"
    assert find(DOCKER, "box") == DockerRuntime(name="box")


def test_every_runtime_is_listed_by_backend_then_by_name() -> None:
    write(DockerRuntime(name="b"))
    write(DockerRuntime(name="a"))
    write(SSHRuntime(name="z", host="h"))
    write(AppleContainerRuntime(name="mac"))
    write(SlurmRuntime(name="hpc"))

    assert [(one.backend, one.name) for one in runtimes()] == [
        (SSH, "z"),
        (DOCKER, "a"),
        (DOCKER, "b"),
        (APPLE_CONTAINER, "mac"),
        (SLURM, "hpc"),
    ]
    assert [one.name for one in runtimes(DOCKER)] == ["a", "b"]


@pytest.mark.parametrize(
    "before",
    [
        {"harness": "local"},
        {"harness": "docker:box"},
        {"affinity": ["self", "local"]},
        {"affinity": "not a list"},
        {"harness": "nowhere", "affinity": []},
    ],
)
def test_where_a_harness_ran_as_an_earlier_release_wrote_it_is_read_past(
    before: dict[str, Any],
) -> None:
    settings.changes(
        lambda held: held.update(
            runtimes={"ssh": {"gpu": {"host": "h", "workdir": "/w", **before}}}
        )
    )

    found = find(SSH, "gpu")
    assert isinstance(found, SSHRuntime)
    assert found == SSHRuntime(name="gpu", host="h", workdir="/w")
    write(found)
    assert written()["runtimes"]["ssh"]["gpu"] == {
        key: value
        for key, value in found.held().items()
        if key not in ("backend", "name")
    }
    assert not {"harness", "affinity"} & set(written()["runtimes"]["ssh"]["gpu"])


def test_an_entry_that_does_not_read_is_saved_but_not_a_runtime() -> None:
    settings.changes(
        lambda held: held.update(
            runtimes={
                "ssh": {"broken": {"port": "x"}, "-bad": {"host": "h"}, "list": [1]},
                "docker": "not a mapping",
            }
        )
    )

    assert runtimes() == []
    assert saved(SSH, "broken")
    assert find(SSH, "broken") is None
    assert find(SSH, "-bad") is None


@pytest.mark.parametrize(("backend", "name"), [("no_such", "x"), (SSH, "-x")])
def test_asking_after_a_runtime_there_could_not_be_is_refused(
    backend: str, name: str
) -> None:
    with pytest.raises(ValueError, match=r"runtime backend|invalid runtime name"):
        saved(backend, name)
    assert find(backend, name) is None


def test_a_runtime_taken_away_is_gone() -> None:
    write(DockerRuntime(name="box"))
    write(DockerRuntime(name="keep"))

    assert remove(DOCKER, "box") is True
    assert remove(DOCKER, "box") is False
    assert [one.name for one in runtimes()] == ["keep"]


def test_a_runtime_naming_a_home_that_is_not_there_is_not_written() -> None:
    with pytest.raises(ValueError, match="home directory not found"):
        write(SSHRuntime(name="x", host="h", config="~nobody-at-all/cfg"))
    with pytest.raises(ValueError, match="home directory not found"):
        write(DockerRuntime(name="x", endpoint="tcp://h:1", tls_dir="~nobody-at-all/c"))


# -------------------------------------------------------------------------- fallbacks


def test_a_runtime_falls_back_to_its_own_list_in_order() -> None:
    write(SSHRuntime(name="a", host="h", fallback=("docker:b", "swarm:c")))

    assert fallbacks(SSH, "a") == ((DOCKER, "b"), (SWARM, "c"))
    assert fallbacks(SSH, "missing") == ()


# ----------------------------------------------------------------- daemon_of / node_of


@pytest.mark.parametrize(
    ("endpoint", "said"),
    [
        ("local", Endpoint()),
        ("context:prod", Endpoint(context="prod")),
        ("ssh://me@h", Endpoint(host="ssh://me@h")),
    ],
)
def test_a_daemon_is_the_endpoint_it_spells(endpoint: str, said: Endpoint) -> None:
    assert daemon_of(endpoint) == said


def test_a_daemons_certificates_are_said_beside_it(tmp_path: Path) -> None:
    said = daemon_of("tcp://h:2376", str(tmp_path))

    assert said == Endpoint(host="tcp://h:2376", certs=str(tmp_path))


def test_a_daemon_on_a_saved_ssh_host_is_dialled_as_that_host_is() -> None:
    write(SSHRuntime(name="gpu", host="10.0.0.1", user="me", port=2222, proxy_jump="j"))

    said = daemon_of("ssh:gpu")

    assert said == Endpoint(
        host="ssh://me@10.0.0.1:2222", options=(("ProxyJump", "j"),)
    )
    assert daemon(DockerRuntime(name="box", endpoint="ssh:gpu")) == said
    assert daemon(SwarmRuntime(name="sw", endpoint="ssh:gpu")) == said


def test_a_daemon_on_an_ssh_host_that_is_not_saved_is_refused() -> None:
    with pytest.raises(ValueError, match="not found"):
        daemon_of("ssh:gpu")


@pytest.mark.parametrize("endpoint", ["nowhere", "tcp://h:0"])
def test_a_daemon_that_does_not_read_is_refused(endpoint: str) -> None:
    with pytest.raises(ValueError, match="is not a docker endpoint"):
        daemon_of(endpoint)


def test_a_node_is_reached_as_the_ssh_host_saved_under_its_name() -> None:
    write(SSHRuntime(name="gpu", host="h"))

    assert node_of("gpu") == "ssh:gpu"
    assert node_of("me@other:22") == "ssh://me@other:22"
    assert node_of("unsaved") == "ssh://unsaved"


def test_a_node_that_is_neither_is_refused() -> None:
    with pytest.raises(ValueError, match="neither a saved ssh host"):
        node_of("a b")


# -------------------------------------------------------------------------- respelled


@pytest.mark.parametrize(
    ("spec", "said"),
    [
        ("ssh/x", "ssh/x"),
        ("ssh@[box]/x", "ssh@[box]/x"),
        ("ssh@box/x", "ssh@[box]/x"),
        ("ssh@me@box/x", "ssh@[me@box]/x"),
        ("docker@local/x", "docker/x"),
        ("swarm@local", "swarm"),
        ("apple-container@local/w", "apple-container/w"),
        ("slurm@local/w", "slurm/w"),
        ("docker@other/x", "docker@other/x"),
        ("local@/x", "local/x"),
        ("ftp@box/x", "ftp@box/x"),
        ("ssh@/x", "ssh@/x"),
    ],
)
def test_an_old_spelling_is_read_as_it_is_spelled_now(spec: str, said: str) -> None:
    assert respelled(spec) == said


def test_a_saved_runtime_is_kept_as_it_was_spelled() -> None:
    write(SSHRuntime(name="box", host="h"))
    write(DockerRuntime(name="local"))

    assert respelled("ssh@box/x") == "ssh@box/x"
    assert respelled("docker@local/x") == "docker@local/x"


# ---------------------------------------------------------------- importing a config


def config_file(tmp_path: Path, said: str) -> Path:
    at = tmp_path / "ssh_config"
    at.write_text(said)
    return at


def test_every_host_of_a_config_is_imported_under_its_alias(tmp_path: Path) -> None:
    at = config_file(tmp_path, "Host gpu box.lan\n  User me\nHost *\n  Port 22\n")

    made = imports(at)

    assert [(one.name, one.alias, one.made) for one in made] == [
        ("gpu", "gpu", IMPORTED),
        ("box.lan", "box.lan", IMPORTED),
    ]
    assert made[0].config == str(at.resolve())
    assert [one.name for one in runtimes(SSH)] == ["box.lan", "gpu"]


def test_a_host_whose_alias_is_no_name_is_called_something_that_is(
    tmp_path: Path,
) -> None:
    at = config_file(tmp_path, "Host my+host _x\n")

    assert [one.name for one in imports(at)] == ["my-host", "x"]


def test_only_the_hosts_asked_for_are_imported(tmp_path: Path) -> None:
    at = config_file(tmp_path, "Host a b\n")

    assert [one.name for one in imports(at, ["b"])] == ["b"]
    assert find(SSH, "a") is None


def test_a_host_the_config_does_not_name_is_refused(tmp_path: Path) -> None:
    at = config_file(tmp_path, "Host a\n")

    with pytest.raises(ValueError, match="has no host c"):
        imports(at, ["c"])


def test_importing_again_leaves_what_is_there_unless_asked_to_update(
    tmp_path: Path,
) -> None:
    at = config_file(tmp_path, "Host a\n")
    imports(at)
    write(
        SSHRuntime(
            name="a", alias="a", made=IMPORTED, workdir="/w", fallback=("docker:d",)
        )
    )

    assert imports(at) == []
    (updated,) = imports(at, update=True)

    assert updated.workdir == "/w"
    assert updated.fallback == ("docker:d",)
    assert updated.config == str(at.resolve())


def test_an_import_never_writes_over_a_runtime_typed_in(tmp_path: Path) -> None:
    at = config_file(tmp_path, "Host a\n")
    write(SSHRuntime(name="a", host="typed"))

    assert imports(at, update=True) == []
    with pytest.raises(ValueError, match="was typed in"):
        imports(at, ["a"], update=True)
    assert find(SSH, "a") == SSHRuntime(name="a", host="typed")


def test_two_hosts_that_would_share_a_name_import_once(tmp_path: Path) -> None:
    at = config_file(tmp_path, "Host a+b a-b\n")

    assert [one.alias for one in imports(at)] == ["a+b"]
    with pytest.raises(ValueError, match="is imported as a-b"):
        imports(at, ["a+b", "a-b"])


# ------------------------------------------------------------- any other backend's runtime


def test_a_runtime_of_another_backend_is_kept_under_its_id() -> None:
    made = BackendRuntime(
        backend="e2b", name="sb", config={"template": "base"}, fallback=("docker:box",)
    )

    assert add(made) == made

    assert find_backend("e2b", "sb") == made
    assert find("e2b", "sb") is None
    assert saved("e2b", "sb")
    assert written()["runtimes"]["e2b"]["sb"] == {
        "template": "base",
        "fallback": ["docker:box"],
    }
    assert fallbacks("e2b", "sb") == (("docker", "box"),)
    assert runtimes() == []
    with pytest.raises(ValueError, match="already exists"):
        add(made)


def test_every_runtime_of_another_backend_is_listed_by_backend_then_by_name() -> None:
    write(BackendRuntime(backend="zz", name="b", config={"workdir": "/w"}))
    write(BackendRuntime(backend="e2b", name="a"))
    write(BackendRuntime(backend="zz", name="a"))
    write(SSHRuntime(name="h", host="h"))
    settings.changes(lambda held: held["runtimes"]["zz"].update(bad="junk"))

    assert [(one.backend, one.name) for one in backend_runtimes()] == [
        ("e2b", "a"),
        ("zz", "a"),
        ("zz", "b"),
    ]
    assert [one.name for one in backend_runtimes("e2b")] == ["a"]
    assert workdir_of("zz", "b") == "/w"
    assert workdir_of("zz", "nope") == ""


def test_a_runtime_of_another_backend_is_taken_away() -> None:
    write(BackendRuntime(backend="e2b", name="sb"))

    assert remove("e2b", "sb")
    assert find_backend("e2b", "sb") is None
    assert not remove("e2b", "sb")
