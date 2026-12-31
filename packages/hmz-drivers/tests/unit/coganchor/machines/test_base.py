from __future__ import annotations

from dataclasses import dataclass

import pytest

from hmz.coganchor import AnchorConfig
from hmz.coganchor.machines import (
    Anchored,
    AnchoredConfig,
    MachineBase,
    MachineConfig,
)
from hmz.coganchor.places import MANAGED, NATIVE_CLI, REMOTE, SUPERVISED


@dataclass(frozen=True, kw_only=True)
class Promised(MachineConfig):
    """A machine whose settings promise whatever they are told to."""

    promises: frozenset[str] = frozenset()

    @property
    def capabilities(self) -> frozenset[str]:
        return self.promises

    def create(self) -> Machine:
        return Machine(self)


class Machine(MachineBase):
    def start(self) -> AnchorConfig:
        return AnchorConfig(target="local:/srv/far")


def test_a_setting_comes_to_nothing_it_does_not_say() -> None:
    @dataclass(frozen=True, kw_only=True)
    class Bare(MachineConfig):
        def create(self) -> Machine:
            return Machine(self)

    assert Bare().capabilities == frozenset()
    assert Bare().create().capabilities == frozenset()


def test_a_machine_says_what_its_settings_say_before_it_is_reached() -> None:
    assert Promised(promises=frozenset({MANAGED})).create().capabilities == {MANAGED}


def test_stopping_a_machine_nobody_here_started_does_nothing() -> None:
    machine = Promised().create()

    machine.stop()


@pytest.mark.parametrize(
    ("anchor", "road"),
    [
        (AnchorConfig(target="ssh://box"), SUPERVISED),
        (AnchorConfig(target="ssh://box", native=True), NATIVE_CLI),
    ],
)
def test_an_anchored_machine_is_remote_down_the_road_its_anchor_names(
    anchor: AnchorConfig, road: str
) -> None:
    config = AnchoredConfig(anchor=anchor)

    assert config.capabilities == {REMOTE, road}
    assert MANAGED not in config.capabilities


def test_an_anchored_machine_answers_with_its_anchor_and_takes_nothing_down() -> None:
    anchor = AnchorConfig(target="ssh://box")

    machine = AnchoredConfig(anchor=anchor).create()

    assert isinstance(machine, Anchored)
    assert machine.start() is anchor
    machine.stop()
    assert machine.start() is anchor
