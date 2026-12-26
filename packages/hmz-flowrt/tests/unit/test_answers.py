"""A shaped answer, read out of what an agent says around it."""

from __future__ import annotations

import pydantic
import pytest

from hmz.flows._internal.answers import read_answer
from hmz.flows.errors import OutputSchemaError


class Answer(pydantic.BaseModel):
    value: int
    note: str = ""


@pytest.mark.parametrize(
    ("opening", "closing"),
    [
        ("```JSON", "```"),
        ("```jsonc", "```"),
        ("``` json", "```"),
        ("~~~json", "~~~"),
        ("````json", "````"),
    ],
)
def test_the_first_valid_block_wins(opening: str, closing: str) -> None:
    said = (
        f'Result:\n{opening}\n{{"value": 1}}\n{closing}\n'
        'Previous result:\n```json\n{"value": 2}\n```'
    )
    assert read_answer(said, Answer) == Answer(value=1)


@pytest.mark.parametrize(
    ("said", "read"),
    [
        # Braces in the prose around it do not hide it.
        ('I set {value}:\n```JSON\n{"value": 1}\n```', Answer(value=1)),
        # A longer fence is not closed by the backticks in it.
        (
            'The {result}:\n````json\n{"value": 1, "note": "```"}\n````',
            Answer(value=1, note="```"),
        ),
        # One of no language, closed on the line the answer ends.
        ('Sure ```\n{"value": 1}``` there', Answer(value=1)),
        # All there is, and with room around it.
        ('{"value": 1}', Answer(value=1)),
        ('  {"value": 1}\n', Answer(value=1)),
        # With no block, it is read where it stands.
        ('I think {"value": 1} is right.', Answer(value=1)),
        # One that is no answer is passed over.
        (
            '```JSON\n{"note": "no value"}\n```\n~~~json\n{"value": 2}\n~~~',
            Answer(value=2),
        ),
    ],
)
def test_a_block_is_found_among_the_words(said: str, read: Answer) -> None:
    assert read_answer(said, Answer) == read


def test_no_answer_at_all_is_said() -> None:
    with pytest.raises(OutputSchemaError, match="not a Answer"):
        read_answer("I {could} not.", Answer)
