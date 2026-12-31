"""The runtimes written down in Humanize's settings: `hmz.coganchor.machines.store`."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor._internal import settings
from hmz.coganchor._internal.model.machines import (
    APPLE_CONTAINER,
    DOCKER,
    IMPORTED,
    SLURM,
    SSH,
    SWARM,
    TYPED,
    Runtime,
    new,
)
from hmz.coganchor.machines.store import (
    add,
    daemon_of,
    fallbacks,
    find,
    imports,
    node_of,
    remove,
    respelled,
    runtimes,
    saved,
    workdir_of,
    write,
)
from hmz.coganchor.transport import Endpoint

if TYPE_CHECKING:
    from pathlib import Path


def written() -> dict[str, Any]:
    return tomllib.loads(settings.where().read_text())


def ssh(name: str, **config: Any) -> Runtime:
    """An ssh runtime, its config as the ssh driver keeps one."""
    return new(SSH, name, **config)


# ------------------------------------------------------------------------------ store


def test_a_runtime_says_where_it_is_kept() -> None:
    assert ssh("box", host="box.example").at == settings.where()


def test_nothing_is_saved_until_something_is_written() -> None:
    assert runtimes() == []
    assert find(SSH, "gpu") is None
    assert not saved(SSH, "gpu")


def test_a_runtime_written_down_is_read_back() -> None:
    made = ssh("gpu", host="h", made=TYPED, workdir="/w", fallback=["docker:box"])

    assert add(made) == made

    assert find(SSH, "gpu") == made
    assert saved(SSH, "gpu")
    assert written()["machines"]["ssh"]["gpu"] == {
        "host": "h",
        "made": TYPED,
        "workdir": "/w",
        "fallback": ["docker:box"],
    }


def test_a_runtime_cannot_be_added_twice() -> None:
    add(ssh("gpu", host="h"))

    with pytest.raises(ValueError, match="already exists"):
        add(ssh("gpu", host="other"))


def test_writing_replaces_what_was_there() -> None:
    add(ssh("gpu", host="h", user="a"))

    write(ssh("gpu", host="h2"))

    assert find(SSH, "gpu") == ssh("gpu", host="h2")


def test_writing_keeps_every_other_setting() -> None:
    settings.changes(lambda held: held.update(theme="dark", machines="junk"))

    write(new(DOCKER, "box"))

    assert written()["theme"] == "dark"
    assert find(DOCKER, "box") == new(DOCKER, "box")


def test_every_runtime_is_listed_by_driver_then_by_name() -> None:
    write(new(DOCKER, "b"))
    write(new(DOCKER, "a"))
    write(ssh("z", host="h"))
    write(new(APPLE_CONTAINER, "mac"))
    write(new(SLURM, "hpc"))
    write(new("e2b", "sb", template="base"))

    assert [(one.driver, one.name) for one in runtimes()] == [
        (APPLE_CONTAINER, "mac"),
        (DOCKER, "a"),
        (DOCKER, "b"),
        ("e2b", "sb"),
        (SLURM, "hpc"),
        (SSH, "z"),
    ]
    assert [one.name for one in runtimes(DOCKER)] == ["a", "b"]


def test_an_entry_written_before_reads_unchanged_whatever_its_driver() -> None:
    entries = {
        "ssh": {
            "gpu": {"host": "h", "port": 2222, "made": "imported", "workdir": "/w"}
        },
        "docker": {
            "box": {"endpoint": "local", "gpus": ["0"], "fallback": ["ssh:gpu"]}
        },
        "toy": {"t": {"key": "value"}},
    }
    settings.changes(lambda held: held.update(machines=entries))

    gpu, box, toy = find(SSH, "gpu"), find(DOCKER, "box"), find("toy", "t")

    assert gpu == ssh("gpu", host="h", port=2222, made="imported", workdir="/w")
    assert gpu is not None
    assert gpu.made == IMPORTED
    assert box is not None
    assert (box.config, box.fallback) == (
        {"endpoint": "local", "gpus": ["0"]},
        ("ssh:gpu",),
    )
    assert toy is not None
    assert toy.settings() == {"key": "value", "name": "t"}
    assert written()["machines"] == entries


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
            machines={"ssh": {"gpu": {"host": "h", "workdir": "/w", **before}}}
        )
    )

    found = find(SSH, "gpu")
    assert found == ssh("gpu", host="h", workdir="/w")
    assert found is not None
    write(found)
    assert written()["machines"]["ssh"]["gpu"] == {
        "host": "h",
        "workdir": "/w",
        "fallback": [],
    }


def test_the_table_of_earlier_releases_names_none_and_stays_as_it_is() -> None:
    """settings.schema.json: a key it does not name is kept, and `runtimes` is one."""
    earlier = """\
[runtimes.ssh.lab]  # the lab
host   = "lab.example"
harness = "local"

[runtimes.docker]
box = { endpoint = "ssh:lab" } # there

"""
    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(f'{earlier}[machines.ssh.gpu]\nhost = "g"\n')

    assert [one.name for one in runtimes()] == ["gpu"]
    assert find(SSH, "lab") is None
    assert not saved(DOCKER, "box")
    assert not remove(SSH, "lab")
    with pytest.raises(ValueError, match="ssh host 'lab' not found"):
        daemon_of("ssh:lab")

    add(ssh("lab", host="new"))
    assert earlier in at.read_text()
    assert find(SSH, "lab") == ssh("lab", host="new")
    assert remove(SSH, "lab")
    assert earlier in at.read_text()
    assert find(SSH, "lab") is None


def test_an_entry_that_does_not_read_is_saved_but_not_a_runtime() -> None:
    settings.changes(
        lambda held: held.update(
            machines={
                "ssh": {
                    "broken": {"workdir": "relative"},
                    "-bad": {"host": "h"},
                    "list": [1],
                },
                "docker": "not a mapping",
                "local": {"x": {}},
            }
        )
    )

    assert runtimes() == []
    assert saved(SSH, "broken")
    assert find(SSH, "broken") is None
    assert find(SSH, "-bad") is None
    assert find("local", "x") is None


@pytest.mark.parametrize(("driver", "name"), [("No_such", "x"), (SSH, "-x")])
def test_asking_after_a_runtime_there_could_not_be_is_refused(
    driver: str, name: str
) -> None:
    with pytest.raises(ValueError, match=r"env driver's id|invalid runtime name"):
        saved(driver, name)
    assert find(driver, name) is None


def test_a_runtime_taken_away_is_gone() -> None:
    write(new(DOCKER, "box"))
    write(new(DOCKER, "keep"))
    write(new("e2b", "sb"))

    assert remove(DOCKER, "box") is True
    assert remove(DOCKER, "box") is False
    assert remove("e2b", "sb") is True
    assert [one.name for one in runtimes()] == ["keep"]


# -------------------------------------------------------------------------- fallbacks


def test_a_runtime_falls_back_to_its_own_list_in_order() -> None:
    write(ssh("a", host="h", fallback=["docker:b", "e2b:c"]))

    assert fallbacks(SSH, "a") == ((DOCKER, "b"), ("e2b", "c"))
    assert fallbacks(SSH, "missing") == ()


def test_a_runtimes_workdir_is_its_own() -> None:
    write(new("zz", "b", workdir="/w", key=1))

    assert workdir_of("zz", "b") == "/w"
    assert workdir_of("zz", "nope") == ""


# ----------------------------------------------------------------- daemon_of / node_of


@pytest.mark.parametrize(
    ("endpoint", "said"),
    [
        ("local", Endpoint()),
        ("context:prod", Endpoint(context="prod")),
        ("ssh://me@h", Endpoint(host="ssh://me@h")),
        (
            "unix:///var/run/docker.sock",
            Endpoint(host="unix:///var/run/docker.sock"),
        ),
    ],
)
def test_a_daemon_is_the_endpoint_it_spells(endpoint: str, said: Endpoint) -> None:
    assert daemon_of(endpoint) == said


def test_a_daemons_certificates_are_said_beside_it(tmp_path: Path) -> None:
    said = daemon_of("tcp://h:2376", str(tmp_path))

    assert said == Endpoint(host="tcp://h:2376", certs=str(tmp_path))


def test_a_daemon_on_a_saved_ssh_host_is_dialled_as_that_host_is() -> None:
    write(ssh("gpu", host="10.0.0.1", user="me", port=2222, proxy_jump="j"))

    assert daemon_of("ssh:gpu") == Endpoint(
        host="ssh://me@10.0.0.1:2222", options=(("ProxyJump", "j"),)
    )


def test_a_daemon_on_an_imported_ssh_host_is_dialled_through_its_config() -> None:
    write(
        ssh(
            "lab",
            alias="lab",
            host="10.0.0.2",
            config="/etc/cfg",
            identity_file="/k",
            options={"Compression": "yes"},
            made=IMPORTED,
        )
    )

    assert daemon_of("ssh:lab") == Endpoint(
        host="ssh://lab",
        options=(
            ("F", "/etc/cfg"),
            ("HostName", "10.0.0.2"),
            ("IdentityFile", "/k"),
            ("Compression", "yes"),
        ),
    )


def test_a_daemon_on_an_ssh_host_that_is_not_saved_is_refused() -> None:
    with pytest.raises(ValueError, match="not found"):
        daemon_of("ssh:gpu")


@pytest.mark.parametrize(
    "endpoint", ["nowhere", "tcp://h:0", "tcp://h", "tcp://h:1?x=y"]
)
def test_a_daemon_that_does_not_read_is_refused(endpoint: str) -> None:
    with pytest.raises(ValueError, match="is not a docker endpoint"):
        daemon_of(endpoint)


def test_a_node_is_reached_as_the_ssh_host_saved_under_its_name() -> None:
    write(ssh("gpu", host="h"))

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
    write(ssh("box", host="h"))
    write(new(DOCKER, "local"))

    assert respelled("ssh@box/x") == "ssh@box/x"
    assert respelled("docker@local/x") == "docker@local/x"
    assert SWARM in respelled("swarm@local/x")


# ---------------------------------------------------------------- what a driver found


def offered(*aliases: str, config: str = "") -> list[dict[str, Any]]:
    """Hosts of an ssh config, as the ssh driver's `discover` offers them."""
    import re

    return [
        {
            "name": re.sub(r"[^A-Za-z0-9._-]", "-", alias).lstrip("._-"),
            "alias": alias,
            "config": config,
            "made": IMPORTED,
        }
        for alias in aliases
    ]


def test_every_host_offered_is_imported_under_its_alias() -> None:
    made = imports(SSH, offered("gpu", "box.lan", config="/etc/cfg"))

    assert [(one.name, one.config["alias"], one.made) for one in made] == [
        ("gpu", "gpu", IMPORTED),
        ("box.lan", "box.lan", IMPORTED),
    ]
    assert made[0].config["config"] == "/etc/cfg"
    assert [one.name for one in runtimes(SSH)] == ["box.lan", "gpu"]


def test_only_those_asked_for_are_imported_by_name_or_alias() -> None:
    assert [one.name for one in imports(SSH, offered("a", "b"), ["b"])] == ["b"]
    assert [one.name for one in imports(SSH, offered("c+d"), ["c-d"])] == ["c-d"]
    assert find(SSH, "a") is None


def test_any_driver_found_is_imported_under_the_name_it_gave() -> None:
    (made,) = imports("toy", [{"name": "t1", "key": "v"}])

    assert made == new("toy", "t1", key="v")
    assert written()["machines"]["toy"]["t1"] == {"key": "v", "fallback": []}


def test_an_import_never_writes_over_one_that_says_not_how_it_was_made() -> None:
    settings.changes(
        lambda held: held.update(machines={"ssh": {"a": {"host": "by-hand"}}})
    )

    assert imports(SSH, offered("a"), update=True) == []
    assert find(SSH, "a") == ssh("a", host="by-hand")


def test_one_found_under_no_name_at_all_is_passed_over() -> None:
    assert [one.name for one in imports("toy", [{"key": 1}, {"name": "t"}])] == ["t"]


def test_a_daemon_on_an_ssh_host_ssh_would_read_as_a_flag_is_refused() -> None:
    settings.changes(
        lambda held: held.update(
            machines={
                "ssh": {
                    "bad": {"host": "-oProxyCommand=x"},
                    "opt": {"host": "h", "options": {"-o": "x"}},
                }
            }
        )
    )

    with pytest.raises(ValueError, match="is not a docker endpoint"):
        daemon_of("ssh:bad")
    with pytest.raises(ValueError, match="invalid option"):
        daemon_of("ssh:opt")


def test_one_not_found_is_refused() -> None:
    with pytest.raises(ValueError, match="found no c"):
        imports(SSH, offered("a"), ["c"])


def test_a_host_offered_under_no_name_is_refused_by_name() -> None:
    assert imports(SSH, offered("+++")) == []
    with pytest.raises(ValueError, match="has no name"):
        imports(SSH, offered("+++"), ["+++"])


def test_importing_again_leaves_what_is_there_unless_asked_to_update() -> None:
    imports(SSH, offered("a"))
    write(ssh("a", alias="a", made=IMPORTED, workdir="/w", fallback=["docker:d"]))

    assert imports(SSH, offered("a", config="/c")) == []
    (updated,) = imports(SSH, offered("a", config="/c"), update=True)

    assert updated.workdir == "/w"
    assert updated.fallback == ("docker:d",)
    assert updated.config["config"] == "/c"


def test_an_import_never_writes_over_a_runtime_typed_in() -> None:
    write(ssh("a", host="typed", made=TYPED))

    assert imports(SSH, offered("a"), update=True) == []
    with pytest.raises(ValueError, match="was typed in"):
        imports(SSH, offered("a"), ["a"], update=True)
    assert find(SSH, "a") == ssh("a", host="typed", made=TYPED)


def test_two_hosts_that_would_share_a_name_import_once() -> None:
    assert [one.config["alias"] for one in imports(SSH, offered("a+b", "a-b"))] == [
        "a+b"
    ]
    with pytest.raises(ValueError, match="is imported as a-b"):
        imports(SSH, offered("a+b", "a-b"), ["a+b", "a-b"])
