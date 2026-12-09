"""`hmz.harnessdrivers.builtin.acp.acp_driver`: the protocol as a harness of its own."""

from __future__ import annotations

from hmz.harnessdrivers import UNSAID, HarnessDriver
from hmz.harnessdrivers.builtin.acp.acp_driver import PROFILE, AcpDriver
from hmz.harnessdrivers.engine import AcpAgent, AcpAgentConfig


def test_it_drives_with_the_engines_acp_client() -> None:
    driver = AcpDriver()
    assert isinstance(driver, HarnessDriver)
    assert (driver.agent, driver.config) == (AcpAgent, AcpAgentConfig)


def test_its_profile_says_what_the_protocol_says() -> None:
    assert (PROFILE.name, PROFILE.aliases) == ("acp", ("acp",))
    assert PROFILE.efforts == (UNSAID,)
    assert PROFILE.resumes
    assert PROFILE.forks
    assert PROFILE.logs == ()
