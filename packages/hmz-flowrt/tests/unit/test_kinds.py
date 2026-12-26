"""`HarnessKind` and `EnvDriverKind`: a harness and a driver, as `-a` and `-e` name them."""

from __future__ import annotations

import pytest

from hmz.flows import EnvDriverKind, HarnessKind


def test_each_is_the_word_its_flag_takes() -> None:
    harnesses = (
        "claude codex cursor-agent opencode mimo mcode qwen kimi grok pi omp agy dsh "
        "devin litellm acp"
    )
    drivers = "local ssh docker swarm apple-container slurm"

    for kind, words in ((HarnessKind, harnesses), (EnvDriverKind, drivers)):
        assert list(kind) == words.split()
        assert len(kind) == len(words.split())
        for word in words.split():
            member = getattr(kind, word.replace("-", "_").upper())
            assert member == word
            assert kind(word) is member
    assert HarnessKind.CURSOR_AGENT.name == "CURSOR_AGENT"
    assert repr(HarnessKind.CLAUDE) == "<HarnessKind.CLAUDE: 'claude'>"


@pytest.mark.parametrize("kind", [HarnessKind, EnvDriverKind])
def test_any_id_a_driver_may_have_is_one_and_no_member(
    kind: type[HarnessKind | EnvDriverKind],
) -> None:
    for name in ("toy", "e2b", "my-cloud"):
        made = kind(name)
        assert made == name
        assert type(made.value) is str
        assert made not in list(kind)


@pytest.mark.parametrize("name", ["", "Toy", "1x", "a b", "apple_container"])
def test_what_no_driver_may_be_called_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="is not a harness id"):
        HarnessKind(name)
    with pytest.raises(ValueError, match="is not an env driver id"):
        EnvDriverKind(name)
