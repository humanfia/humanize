"""Tests for `hmz.flows.worker` remote worker entry point."""

from __future__ import annotations

import pytest

from hmz.flows import worker


def test_parse_args_requires_flow() -> None:
    ns = worker.parse_args(["--flow", "@local/sample"])
    assert ns.flow == "@local/sample"
    assert worker.main(["--flow", "@local/sample"]) == 0


def test_parse_args_rejects_missing_flow() -> None:
    with pytest.raises(SystemExit):
        worker.parse_args([])
