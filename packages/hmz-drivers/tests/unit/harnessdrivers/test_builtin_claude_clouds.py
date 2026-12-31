"""The hosts of the cloud a Claude Code is switched onto, which its driver alone can name."""

from __future__ import annotations

import pytest

from claude_driver import claude_clouds
from claude_driver.claude_profile import PROFILE


def test_every_switch_is_a_variable_the_owner_reads_of_the_environment() -> None:
    """One of the user's own is then another's no more, and an account is told from it."""
    assert {one.switch for one in claude_clouds.CLOUDS} <= set(PROFILE.accounts())


@pytest.mark.parametrize(
    ("switch", "named", "reached"),
    [
        (
            "CLAUDE_CODE_USE_BEDROCK",
            {"AWS_REGION": "eu-west-1"},
            [
                "bedrock-runtime.eu-west-1.amazonaws.com",
                "bedrock.eu-west-1.amazonaws.com",
                "sts.eu-west-1.amazonaws.com",
            ],
        ),
        (
            "CLAUDE_CODE_USE_BEDROCK",
            {},
            [
                "bedrock-runtime.us-east-1.amazonaws.com",
                "bedrock.us-east-1.amazonaws.com",
                "sts.us-east-1.amazonaws.com",
            ],
        ),
        (
            "CLAUDE_CODE_USE_VERTEX",
            {},
            [
                "us-east5-aiplatform.googleapis.com",
                "aiplatform.googleapis.com",
                "oauth2.googleapis.com",
            ],
        ),
        (
            "CLAUDE_CODE_USE_FOUNDRY",
            {"ANTHROPIC_FOUNDRY_RESOURCE": "one"},
            ["one.services.ai.azure.com"],
        ),
        ("CLAUDE_CODE_USE_FOUNDRY", {}, []),
        (
            "CLAUDE_CODE_USE_MANTLE",
            {"AWS_REGION": "eu-west-1"},
            ["bedrock-mantle.eu-west-1.api.aws", "sts.eu-west-1.amazonaws.com"],
        ),
        (
            "CLAUDE_CODE_USE_ANTHROPIC_AWS",
            {},
            ["aws-external-anthropic.us-east-1.api.aws", "sts.us-east-1.amazonaws.com"],
        ),
        (
            "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
            {},
            ["claude.googleapis.com", "oauth2.googleapis.com"],
        ),
    ],
)
def test_a_cloud_is_reached_where_its_account_has_it(
    switch: str, named: dict[str, str], reached: list[str]
) -> None:
    assert claude_clouds.hosts({switch: "1", **named}) == reached


def test_no_cloud_is_reached_unless_switched_onto() -> None:
    regions = {"AWS_REGION": "eu-west-1", "ANTHROPIC_FOUNDRY_RESOURCE": "one"}
    assert claude_clouds.hosts(regions) == []
    assert claude_clouds.hosts({**regions, "CLAUDE_CODE_USE_BEDROCK": ""}) == []


def test_two_clouds_name_a_host_of_both_once() -> None:
    both = {"CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_MANTLE": "1"}
    assert claude_clouds.hosts(both).count("sts.us-east-1.amazonaws.com") == 1


@pytest.mark.parametrize(
    "region", ["evil.test/", "a.b", "-a", "a-", "a b", "a@b", "x" * 64, "a\n"]
)
def test_a_region_names_no_host_of_its_own(region: str) -> None:
    said = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": region}
    assert claude_clouds.hosts(said) == []


@pytest.mark.parametrize(
    ("said", "host"),
    [
        ("https://Gateway.test/v1", "gateway.test"),
        ("https://one:two@a.test.:8443/x?y@z", "a.test:8443"),
        ("a.test", "a.test"),
        ("a.test:80", "a.test:80"),
        ("a.test:", "a.test"),
        ("http://[::1]:80/", "[::1]:80"),
        ("http://[::1]/", "::1"),
        ("", None),
        ("  ", None),
        ("https://", None),
        ("a.test:x", None),
        ("a.test:70000", None),
        ("a b.test", None),
        ("[oops]:1", None),
    ],
)
def test_where_an_account_moves_a_cloud_to_is_reached_too(
    said: str, host: str | None
) -> None:
    moved = {
        "CLAUDE_CODE_USE_FOUNDRY": "1",
        "ANTHROPIC_FOUNDRY_BASE_URL": said,
    }
    assert claude_clouds.hosts(moved) == ([] if host is None else [host])
