"""`hmz.runtime.doing.carrying`: this machine's settings, as the calls that set them elsewhere."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

from hmz.runtime.doing import carrying
from hmz.runtime.doing.carrying import carried

if TYPE_CHECKING:
    import pytest

#: Every page a batch carries, as `hmz.reach.daemons.CARRIED` names them.
PAGES = ("general", "nous", "runtimes", "backup")


def _plain(url: str) -> str:
    """A URL with nothing signed into it, as the flowverses strike one."""
    return url.replace("me:secret@", "***@")


def test_a_batch_carries_the_pages_asked_for_as_settings_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(carrying, "plain", _plain)
    target = SimpleNamespace(
        name="lab",
        url="https://me:secret@example.com/epics.git",
        branch="main",
        policies=("manual",),
        every=30,
    )
    runtime = SimpleNamespace(
        held=lambda: {"backend": "ssh", "name": "gpu", "made": "typed", "host": "g"}
    )

    def _shown(graph: object) -> dict[str, object] | None:
        return None if graph is None else {"start": graph}

    def graph(*names: str) -> SimpleNamespace:
        return SimpleNamespace(
            nodes=tuple(SimpleNamespace(use=name, among=()) for name in names)
        )

    # Written first, but naming `smart` in its `then`: carried after it.
    concrete = SimpleNamespace(
        name="claude/a",
        virtual=False,
        tries=2,
        policy="p",
        timeout=5,
        graph=None,
        then=graph("smart"),
    )
    virtual = SimpleNamespace(
        name="smart",
        virtual=True,
        tries=0,
        policy="q",
        timeout=0,
        graph=graph("codex/b"),
        then=None,
    )
    hmz = SimpleNamespace(
        settings=SimpleNamespace(ai_chan="", details=True, enable_sentry=False),
        nous=SimpleNamespace(
            all=lambda: [concrete, virtual],
            shown=_shown,
        ),
        runtimes=SimpleNamespace(all=lambda: [runtime]),
        backups=SimpleNamespace(targets=lambda: [target], defaults=lambda: ["lab"]),
    )

    sent = carried(hmz, PAGES)

    assert sent == [
        ("settings.set", {"details": True, "reports": False}),
        (
            "nous.set",
            {
                "name": "smart",
                "tries": 0,
                "policy": "q",
                "timeout": 0,
                "graph": {"start": virtual.graph},
                "then": None,
            },
        ),
        (
            "nous.set",
            {
                "name": "claude/a",
                "tries": 2,
                "policy": "p",
                "timeout": 5,
                "graph": None,
                "then": {"start": concrete.then},
            },
        ),
        (
            "runtimes.set",
            {"backend": "ssh", "name": "gpu", "fields": {"host": "g"}, "replace": True},
        ),
        (
            "settings.set",
            {
                "backup": {
                    "targets": [
                        {
                            "name": "lab",
                            "url": "https://***@example.com/epics.git",
                            "branch": "main",
                            "policies": ["manual"],
                            "every": 30,
                        }
                    ],
                    "defaults": ["lab"],
                }
            },
        ),
    ]
    assert carried(hmz, ["general"]) == sent[:1]
