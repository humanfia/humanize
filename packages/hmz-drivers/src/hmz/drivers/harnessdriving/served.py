"""The one package this process serves: its manifest, its driver once loaded, and what it can do."""

from __future__ import annotations

import threading
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, cast

from hmz.coganchor import harnessed
from hmz.drivers.envdriving.sites import prepared
from hmz.drivers.manifest import FILE, HarnessDriver, read

from .faults import unrecoverable, unsupported
from .finding import Package, builtin
from .known import of
from .loaded import loaded, site_of

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from hmz.coganchor.harnessed import Described
    from hmz.coganchor.harnessed import HarnessDriver as Driver
    from hmz.coganchor.profile import Profile
    from hmz.drivers._internal.hello import Plugin

__all__ = ["Served"]

#: The id of the driver of every CLI added by hand, whose agents name that CLI instead.
ADDED = "acp"


class Served:
    """The package `driver.hello` named, and coganchor's registry of harness drivers: it alone.

    Read off its `hmz.toml` again once that has changed, so that a package that would not load
    is tried as it is now, until it has loaded: then it is what it was loaded as.
    """

    def __init__(self, plugin: Plugin) -> None:
        self.id = plugin.id
        self._plugin = plugin
        self._lock = threading.RLock()
        self._stamp: int | None = None
        self._package: Package | None = None
        self._table: Mapping[str, Described] = MappingProxyType({})
        self._made: Driver | None = None

    # ------------------------------------------------------------------- the package

    def package(self) -> Package:
        """The package, as its `hmz.toml` is now.

        Raises:
          Fault: That it cannot be loaded, where that file cannot be read, is of no harness
            driver or is of another one.
        """
        root = self._plugin.root
        with self._lock:
            if self._package is not None and self._made is not None:
                return self._package
            stamp = _written(root)
            if self._package is None or stamp != self._stamp:
                try:
                    said = read(root)
                except (OSError, ValueError) as why:
                    raise self.refusal(why) from why
                if not isinstance(said, HarnessDriver):
                    raise self.refusal(f"{root / FILE} is of no harness driver")
                if said.id != self.id:
                    raise self.refusal(f"{root / FILE} is of {said.id}")
                origin: Literal["builtin", "user"] = (
                    "builtin"
                    if root.resolve().is_relative_to(builtin().resolve())
                    else "user"
                )
                package = Package(said.id, origin, root, root, said)
                self._table = MappingProxyType({said.id: of(package)})
                self._package, self._stamp = package, stamp
            return self._package

    def refusal(self, why: object) -> Exception:
        """What a call needing a driver that cannot be loaded is refused with."""
        return unrecoverable(
            f"the harness driver {self.id} cannot be loaded: "
            f"{why or type(why).__name__}"
        )

    def prepares(self) -> None:
        """Installs what the package depends on, where that is not installed yet."""
        package = self.package()
        if site_of(package) is None:
            return
        try:
            prepared(package.manifest)
        except (OSError, ValueError) as why:
            raise self.refusal(why) from why

    def driver(self) -> Driver:
        """The driver, loaded once and what it depends on installed first.

        Raises:
          Fault: That it cannot be loaded, and why.
        """
        if self._made is None:
            package = self.package()
            try:
                self._made = loaded(package, prepare=True)
            except (OSError, ValueError) as why:
                raise self.refusal(why) from why
        return self._made

    def profile(self) -> Profile:
        return self.driver().profile

    def capable[T](self, capability: type[T], what: str) -> T:
        """The driver, as one that has a capability.

        Raises:
          Fault: That it has not, or cannot be loaded.
        """
        made = self.driver()
        if not isinstance(made, capability):
            raise unsupported(f"{self.id} cannot {what}")
        return cast("T", made)

    @property
    def mixins(self) -> frozenset[str]:
        """The agent mixins its manifest names."""
        return frozenset(self.package().manifest.driver.agent_mixins)

    @property
    def reflective(self) -> frozenset[str]:
        """The modes of a flow's own tool it takes."""
        return frozenset(self.package().manifest.driver.reflective)

    @property
    def works(self) -> bool:
        """Whether its turns work in an environment, rather than nowhere."""
        return self.package().manifest.driver.environment

    @property
    def own(self) -> bool:
        """Whether it is one of Humanize's own."""
        return self.package().origin == "builtin"

    def answers(self, harness: str) -> bool:
        """Whether an agent of a harness is this package's: its own names, or any added CLI's."""
        return harness in self.package().manifest.names or self.id == ADDED

    # ------------------------------------------------------------------ the registry

    def described(self) -> Mapping[str, Described]:
        self.package()
        return self._table

    def uninstalled(self, name: str) -> str | None:
        del name
        return None

    def driven(self, id_: str, *, prepare: bool = False) -> Driver:
        del prepare
        if id_ != self.id:
            raise KeyError(id_)
        return self.driver()

    def registers(self) -> None:
        """Has coganchor find this package and no other."""
        harnessed.register(self)


def _written(root: Path) -> int:
    try:
        return (root / FILE).stat().st_mtime_ns
    except OSError:
        return 0
