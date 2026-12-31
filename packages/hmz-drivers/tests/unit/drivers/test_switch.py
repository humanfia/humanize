"""`hmz.drivers.harnessdriving.switch`: which drivers have their owner start their CLIs."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.drivers.harnessdriving.switch import says

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ('class Driver(Base):\n    starts = "owner"\n', True),
        ('class Driver(Base):\n    starts: ClassVar[str] = "owner"\n', True),
        ("class Driver(Base):\n    starts = 'owner'\n\n\ndriver = Driver()\n", True),
        ('class Driver(Base):\n    starts = "itself"\n', False),
        (
            'class Driver(Base):\n    pass\n\nclass Other:\n    starts = "owner"\n',
            False,
        ),
        ('class Driver(Base):\n    """starts = "owner" is not said."""\n', False),
        ('class Driver(Base):\n    def f(self):\n        starts = "owner"\n', False),
        ('class Driver(Base):\n    starts = "owner"\n    x = (\n', False),
        ('import nothing_there\nclass Driver:\n    starts = "owner"\n', True),
    ],
)
@pytest.mark.parametrize("object_", ["Driver", "driver"])
def test_a_class_says_it_in_its_own_body(
    tmp_path: Path, source: str, object_: str, *, said: bool
) -> None:
    (tmp_path / "it_driver.py").write_text(source)
    made = object_ == "Driver" or "driver = Driver()" in source
    assert says(tmp_path, f"it_driver:{object_}") is (said and made)


def test_a_module_is_found_by_the_name_the_manifest_has(tmp_path: Path) -> None:
    (tmp_path / "inner").mkdir()
    (tmp_path / "inner" / "__init__.py").write_text(
        'class Driver:\n    starts = "owner"\n'
    )
    assert says(tmp_path, "inner:Driver")
    assert says(tmp_path, "hmz.harnessdrivers.builtin.it.inner:Driver")
    assert not says(tmp_path, "outer:Driver")
    assert not says(tmp_path, "inner:Other")
