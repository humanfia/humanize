"""What every drawn flow begins with. Copied into it as it is, and never imported here."""
# A flow as somebody writes one, not all of whose imports are for every one drawn.
# pyright: basic

import asyncio
import atexit
import collections
import contextlib
import contextvars
import copy
import dataclasses
import datetime
import enum
import functools
import inspect
import json
import logging
import math
import os
import pathlib
import pickle
import sys
import threading
import time
import typing
import warnings
from typing import Literal

import pydantic

import hmz.flows

BRANCH = contextvars.ContextVar("branch", default="main")
LOCK = threading.Lock()
#: The line of what it writes down where all of it holds still, to be killed there; 0 for none.
HOLDS_AT = 0


class Own(Exception):
    """An error of the flow's own, with more to it than a message."""

    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = code


class Verdict(pydantic.BaseModel):
    done: bool
    notes: str = ""


class Deep(pydantic.BaseModel):
    kind: Literal["good", "bad"]
    score: int = pydantic.Field(ge=1, le=9)
    parts: list[Verdict] = []


@dataclasses.dataclass
class Record:
    name: str
    size: int = 3


def is_told(why):
    """Whether what an exception was raised from or in is a flow's to know: its own, or public.

    What Humanize itself, or a library below it, went through is in no contract.
    """
    module = type(why).__module__
    public = module.startswith("hmz.flows") and hasattr(hmz.flows, type(why).__name__)
    return module in {__name__, "pydantic_core._pydantic_core"} or public


def shown(value, deep=0):
    """What a value is, in words that are the same wherever it is."""
    if deep > 4:
        return "..."
    if isinstance(value, BaseException):
        held = {
            one: shown(getattr(value, one), deep + 1)
            for one in (
                "returncode",
                "stdout",
                "stderr",
                "own",
                "code",
                "errno",
                "filename",
            )
            if hasattr(value, one)
        }
        said = {
            "raised": [one.__name__ for one in type(value).__mro__],
            "from": type(value).__module__.partition(".")[0],
            "says": str(value),
            "args": [shown(one, deep + 1) for one in value.args],
            **held,
        }
        if isinstance(value, BaseExceptionGroup):
            said["of"] = sorted(
                (shown(one, deep + 1) for one in value.exceptions), key=json.dumps
            )
        for name in ("__cause__", "__context__"):
            why = getattr(value, name)
            if why is not None and is_told(why):
                said[name] = [type(why).__name__, str(why)]
        return said
    if isinstance(value, pydantic.BaseModel):
        return {type(value).__name__: shown(value.model_dump(), deep + 1)}
    if isinstance(value, dict):
        return {str(key): shown(one, deep + 1) for key, one in value.items()}
    if isinstance(value, tuple) and hasattr(value, "_asdict"):
        return {type(value).__name__: shown(value._asdict(), deep + 1)}
    if isinstance(value, list | tuple):
        return [type(value).__name__, *(shown(one, deep + 1) for one in value)]
    if isinstance(value, set | frozenset):
        return [type(value).__name__, *sorted(map(str, value))]
    if isinstance(value, datetime.timedelta):
        return "a time"
    if isinstance(value, str):
        return f"'{value}'"
    if value is None or isinstance(value, int | float | bool | bytes):
        return repr(value)
    return type(value).__name__


def mine(name):
    """A name no other branch gives anything: what one made another would find, or let go of."""
    return "-".join([name, *BRANCH.get().split("/")[1:]])


def says(what, value=None):
    line = json.dumps([BRANCH.get(), what, shown(value)], ensure_ascii=False)
    with LOCK:
        with open("said.jsonl", "a") as at:
            at.write(line + "\n")
        if HOLDS_AT and not pathlib.Path("go").exists():
            with open("said.jsonl") as at:
                if len(at.readlines()) == HOLDS_AT:
                    pathlib.Path("held").touch()
                    time.sleep(3600)


async def tried(what, does):
    """What an operation comes to, written down, and None where it is refused."""
    try:
        value = await does if inspect.isawaitable(does) else does
    except Exception as why:
        says(what, why)
        return None
    says(what, value)
    return value


def attempt(what, does):
    try:
        value = does()
    except Exception as why:
        says(what, why)
        return None
    says(what, value)
    return value


async def holds():
    """Where the epic is killed, the first time round."""
    if not pathlib.Path("go").exists():
        # Python's journal has what a flow calls a tenth of a second later.
        await asyncio.sleep(0.3)
        pathlib.Path("held").touch()
        await asyncio.sleep(3600)


def spent(usage):
    return [usage.output_tokens, usage.cost, usage.cost_complete, usage.cost_accounted]
