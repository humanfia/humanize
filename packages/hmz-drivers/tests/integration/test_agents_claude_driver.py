"""Claude Code as Humanize's own harness driver: found in hmz, and answering for `claude`.

Everything that asks which harness `claude` is -- `driver`, the profiles, the flow API's
tables, the tables that read its logs -- answers it from the builtin package, which says of
itself exactly what `hmz.flows.ClaudeCodeAgent` declares.
"""

from __future__ import annotations

from hmz.coganchor import backends, harnessed
from hmz.coganchor.agents import driver
from hmz.drivers import harnessdriving
from hmz.harnessdrivers.builtin.claude import claude_agent
from hmz.harnessdrivers.builtin.claude.claude_driver import ClaudeDriver


def test_claude_is_found_among_the_builtin_drivers_by_its_id_and_alias() -> None:
    said = harnessed.find("claude-code")

    assert said is not None
    assert said.id == "claude"
    assert said.name == "Claude Code"
    assert said.origin == "builtin"
    assert said.at == harnessdriving.builtin() / "claude"


def test_claude_is_driven_by_the_package() -> None:
    held = harnessed.driven("claude")

    assert isinstance(held, ClaudeDriver)
    assert driver("claude") == (
        claude_agent.ClaudeCodeAgent,
        claude_agent.ClaudeCodeAgentConfig,
    )
    assert backends.named("claude-code") == held.profile
    assert backends.harnesses()[0] == held.profile
