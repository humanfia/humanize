"""Claude Code as Humanize's own harness driver: found in hmz, and answering for `claude`.

Everything that asks which harness `claude` is -- `driver`, the profiles, the flow API's
tables, the tables that read its logs -- answers it from the builtin package, which says of
itself exactly what `hmz.flows.ClaudeCodeAgent` declares.
"""

from __future__ import annotations

from hmz.coganchor import backends, harnessed
from hmz.coganchor.agents import driver
from hmz.flows import REFLECTIVE_MODES, ClaudeCodeAgent, HarnessKind
from hmz.harnessdrivers.builtin.claude import claude_agent
from hmz.harnessdrivers.builtin.claude.claude_driver import ClaudeDriver
from hmz.runtime import harnessdriving
from hmz.runtime.flowing.spi import AGENT_MIXINS, capabilities_of, nowhere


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


def test_its_manifest_serves_what_the_flow_api_declares_of_claude() -> None:
    said = harnessed.find("claude")
    assert said is not None

    served = frozenset[type]().union(
        *(capabilities_of(AGENT_MIXINS[one]) for one in said.agent_mixins)
    )

    assert served == capabilities_of(ClaudeCodeAgent)
    assert said.reflective == REFLECTIVE_MODES[HarnessKind.CLAUDE]
    assert said.environment
    assert not nowhere("claude")
