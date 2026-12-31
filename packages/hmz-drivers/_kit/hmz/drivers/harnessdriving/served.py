"""The one package this process serves: its manifest, its driver once loaded, and what it can do."""

from __future__ import annotations

import threading
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal, cast

from hmz.coganchor import harnessed
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.wire import Fault
from hmz.drivers.envdriving.sites import prepared
from hmz.drivers.manifest import FILE, HarnessDriver, read

from .faults import unrecoverable, unsupported
from .finding import Package, builtin
from .known import of
from .loaded import loaded, site_of
from .switch import OWNER, STARTS, says
from .waiting import waited

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from hmz.coganchor.harnessed import Described
    from hmz.coganchor.harnessed import HarnessDriver as Driver
    from hmz.coganchor.profile import Profile
    from hmz.drivers._internal.hello import Plugin

__all__ = ["Served", "Unprepared"]

#: The id of the driver of every CLI added by hand, whose agents name that CLI instead.
ADDED = "acp"

#: How many seconds an install given up on is given to be gone before its call is answered.
_GOING: Final = 6.0


class Unprepared(Exception):  # noqa: N818 -- what it says is of the driver
    """What the package depends on could not be installed, and why."""


class _Install:
    """One installing of what the package depends on, for all who wait for it.

    Attributes:
      site: Where it installs it.
      waiting: How many calls wait for it.
      given_up: Set as the last of them no longer does, which ends it.
      over: Set once nothing of it runs.
      failed: What it failed with.
    """

    def __init__(self, manifest: HarnessDriver, site: Path) -> None:
        self.site = site
        self.waiting = 0
        self.given_up = Cancelled()
        self.over = threading.Event()
        self.failed: BaseException | None = None
        self._manifest = manifest
        threading.Thread(target=self._runs, name="install", daemon=True).start()

    def _runs(self) -> None:
        try:
            prepared(self._manifest, self.given_up)
        except BaseException as why:  # noqa: BLE001 -- raised by each call that waits
            self.failed = why
        finally:
            self.over.set()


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
        self._installing: _Install | None = None
        #: Whether the last installing failed.
        self._lacks = False
        #: Whether its owner starts its CLIs, and whether that could not be read.
        self._starts: bool | None = None
        self._unread = False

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

    def prepares(self, cancelled: Cancelled) -> None:
        """Installs what the package depends on, where that is not installed yet.

        Once for every call that waits for it, and until the last of them is given up.

        Raises:
          Unprepared: That it cannot be installed, and why.
          Fault: That the package cannot be read; Cancelled, where the call was given up.
        """
        package = self.package()
        site = site_of(package)
        if site is None or site.is_dir():
            return
        with self._lock:
            one = self._installing
            if one is None or one.site != site:
                one = self._installing = _Install(package.manifest, site)
            one.waiting += 1
        try:
            waited(one.over.wait, cancelled)
        finally:
            with self._lock:
                one.waiting -= 1
                last = not one.waiting
                if last and self._installing is one:
                    self._installing = None
            if last:
                one.given_up.set()
                one.over.wait(_GOING)
        self._lacks = one.failed is not None
        if one.failed is not None:
            why = str(one.failed) or type(one.failed).__name__
            raise Unprepared(why) from one.failed

    def readies(self, cancelled: Cancelled) -> Driver:
        """The driver, as :meth:`driver` has it, waited for until its call is given up.

        One of Humanize's own is driven without what cannot be installed for it, and says itself
        that it is missing, as a CLI that is not installed is: whoever drives it may go on to
        another. That is tried once, and again as `driver.prepare` asks for it.

        Raises:
          Fault: That it cannot be loaded, and why; Cancelled, where the call was given up.
        """
        if self._made is not None and not self.own:
            # What it says of itself it holds already, whether or not that is still on disk.
            return self._made
        if not (self.own and self._lacks):
            try:
                self.prepares(cancelled)
            except Unprepared as why:
                if not self.own:
                    raise self.refusal(why) from why
        return waited(self._loads, cancelled)

    def knows(self, cancelled: Cancelled) -> Driver:
        """The driver, as :meth:`readies` has it, for a call that drives no agent.

        One of Humanize's own is loaded without what it depends on, and says itself what that
        call wants of it: a daemon asks each of them what it is, and downloads none of it for
        whoever never drives it.
        """
        if not self.own:
            return self.readies(cancelled)
        return waited(self._loads, cancelled)

    def driver(self) -> Driver:
        """The driver, loaded once and, but for one of Humanize's own, with what it depends on.

        Raises:
          Fault: That it cannot be loaded, and why.
        """
        return self._made or self._loads()

    def _loads(self) -> Driver:
        if self._made is None or self.own:
            package = self.package()
            try:
                made = loaded(package, prepare=not self.own)
            except (OSError, ValueError) as why:
                raise self.refusal(why) from why
            if self.own and getattr(made, STARTS, None) == OWNER and not self.starts:
                # As `driver.hello` was answered, which could not know.
                raise self.refusal(
                    f"{FILE} could not be read as this process was started, so its owner was "
                    "not told that it starts its CLIs; start the driver again"
                    if self._unread
                    else f"{package.manifest.driver.object} says `{STARTS} = {OWNER!r}` other than "
                    "in the body of its own class, in the module named, where it is looked for"
                )
            self._made = made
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
    def starts(self) -> bool:
        """Whether it is one of Humanize's own whose class says that its owner starts its CLIs.

        Read off its source, and not read of a package from anywhere else, which starts its own.
        As it was when it was first asked, which is what the owner was told. A package that cannot
        be read says nothing of it: what needs it is refused with why.
        """
        if self._starts is None:
            try:
                package = self.package()
                self._starts = self.own and says(
                    package.root, package.manifest.driver.object
                )
            except Fault:
                self._starts, self._unread = False, True
        return self._starts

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
