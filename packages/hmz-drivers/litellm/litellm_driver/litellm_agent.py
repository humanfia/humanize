"""A model called directly through litellm: a chat completion a turn, over the history.

Not a coding agent. There is no CLI, no shell, no filesystem and no hook of the model's own: a
turn is the conversation so far and the prompt, sent as a chat completion, and the answer is
what came back. Which is what a flow wants where the work is the model's judgement rather than
an agent's hands -- a reviewer that reads what it is shown, a classifier, a judge -- and it costs
one request rather than a CLI starting up.

The one tool a model here may have is a flow's own
(:meth:`~hmz.harnessdrivers.engine.SessionBase.offers`), offered as a function the completion
may call. A completion that calls some has each run here, in this process, and is sent again
with what they answered, until one comes back calling none -- which is the turn's answer.
A command line of the flow's is refused: there is no shell to run one in.

The conversation is a file of Humanize's own, one JSON line per message under the directory
this agent keeps its sessions in, so a turn after the first is the file read back and the
prompt put on the end of it, and a fork is the file copied under a new id as the fork's first
turn goes. What the model spent is on each answer's line, which is where the tally and the
trace read it.

The account is whatever litellm is handed: under an account of Humanize's, its key, its
gateway or its cloud, passed on the call rather than through the environment -- a turn is a
call in this process, and this process's environment is everybody's. The address goes with it,
so that no variable leads an account's key anywhere but to its own provider; nor does one add an
organization or a header to it, or take the place of it. With no account,
litellm reads the variables it always reads, which is the machine's own account for every
vendor it speaks. A variable is one somebody exported: litellm is kept from the `.env` it
would load by itself.

In a chat every line is said as text, with no catalog of native input: there is no harness to
read a `/`, `!` or `@`, only a model, and a line is what the model is sent.
"""

# A session and the agent holding it are two halves of one object declared here.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
import importlib
import json
import os
import queue
import socket
import sys
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass, field
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, Self, cast
from urllib.parse import urlsplit

from hmz.harnessdrivers.engine import (
    IN_SHAPE,
    AgentBase,
    AgentConfig,
    Event,
    Failed,
    Saying,
    SessionBase,
    Unrecoverable,
    Usage,
    Watchdog,
    litellm_params,
    models,
    say,
    serve,
)

from .litellm_models import LITELLM_SDK

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping
    from pathlib import Path
    from types import ModuleType

    import httpx
    from pydantic import BaseModel

    from hmz.harnessdrivers._shared.host import ReflectiveToolProtocol as ReflectiveTool

__all__ = ["LITELLM_SDK", "LiteLLMAgent", "LiteLLMAgentConfig", "LiteLLMSession"]

_EXTRA = (
    "litellm is not installed in this Python environment, where it is the [litellm] extra "
    "rather than part of every install: uv sync --extra litellm from a checkout, or pip "
    f"install '{LITELLM_SDK}'"
)

#: How long the endpoint may say nothing, in seconds, before the turn is given up on.
_SILENCE = 600.0

#: What ends the chunks a turn waits on: put there by the reader once the answer is over, and
#: by a cut to end the turn sooner.
_OVER = object()

#: What litellm says when the conversation no longer fits the model, which another try at the
#: same length meets again.
_TOO_LONG = "ContextWindowExceededError"

#: The fewest characters of a key worth striking, as the daemon strikes one
#: (``store/bundle/scrub.rs``): a placeholder's are in any other word.
_ENOUGH = 8


class _LiteLLM(Protocol):
    """The part of litellm a turn uses."""

    def completion(self, **kwargs: object) -> Iterable[object]: ...

    def supports_response_schema(self, model: str) -> bool: ...

    def get_model_info(
        self, model: str, custom_llm_provider: str
    ) -> Mapping[str, object]: ...

    @property
    def model_cost(self) -> Mapping[str, object]: ...


@dataclass(frozen=True, kw_only=True)
class LiteLLMAgentConfig(AgentConfig):
    """The model and effort every litellm session runs at.

    The model is a litellm model string, its provider in front -- `openai/gpt-5`,
    `anthropic/claude-sonnet-4-5`, `bedrock/...` -- which is how litellm knows where to send it.
    Under an account a bare id is the account's provider's, as
    :func:`hmz.harnessdrivers.engine.litellm_params.spelled` says: `gpt-5` under an OpenAI key is
    `openai/gpt-5`, and under a gateway account it is sent in the protocol the account named.
    """


class LiteLLMAgent(AgentBase):
    """A model called through litellm, with only the flow's tools: see the module docstring."""

    #: The flow's tools are called by the model in its completions, which this process sends
    #: and reads: nothing bridges them, and they reach the model wherever the flow is.
    pipes_tools: ClassVar[bool] = True

    #: What it counts: the four kinds a chat completion's usage names.
    counts: ClassVar[frozenset[str]] = frozenset(
        {"input", "output", "cache_read", "cache_write"}
    )

    def __init__(self, config: LiteLLMAgentConfig, *, name: str | None = None) -> None:
        super().__init__(config, name=name)

    def natively(self, fence: Any) -> Any:
        """The whole of it: a turn runs nothing, reads nothing and writes nothing.

        A turn is requests from this process to the model's endpoint, and the model has no
        tool to reach anything with but the flow's own, which run as the flow. So there is
        nothing to put a fence around: what a flow's permission keeps an agent from is what
        this one cannot do at all.

        Args:
          fence: The fence this agent is held to.

        Returns:
          A fence that holds nothing more from outside.
        """
        return fence.without(filesystem=True, network=True)

    def new(self, cwd: str | os.PathLike[str] | None = None) -> LiteLLMSession:
        """Opens a conversation, which has no history until its first turn."""
        return LiteLLMSession(self, cwd)


class LiteLLMSession(SessionBase):
    """One conversation with a model, kept as a file of its messages."""

    #: Handed the schema, as litellm's `response_format`, rather than asked in the prompt.
    shapes: ClassVar[bool] = True

    #: The history is a file rather than a directory's, so a fork goes wherever it is asked.
    forks_elsewhere: ClassVar[bool] = True

    #: Offered the flow's tools as functions its completions may call, run in this process.
    takes_tools: ClassVar[bool] = True

    #: A model and nothing else: there is no shell for a command line to be run in.
    takes_clis: ClassVar[bool] = False

    def __init__(
        self, agent: LiteLLMAgent, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        super().__init__(agent, cwd)
        #: The answer being streamed now, so that a cut can close it from another thread.
        self._live: object | None = None
        #: What the turn now running waits on for the answer's chunks, so that a cut can end it.
        self._chunks: queue.SimpleQueue[object] | None = None

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Sends the history and the prompt as a chat completion, and reads the answer.

        With the flow's tools offered, one turn is as many completions as the model asks for:
        each that comes back with calls has them run here and their results sent with the
        next, until one comes back with none -- which is the answer.
        """
        # Named here and kept here, as the history the turn adds to: a session no answer was
        # kept for is no session at all, and is named to nobody -- the run among them.
        session_id = self._id or f"session-{uuid.uuid4().hex}"
        model = self._model()
        saying = Saying()
        usage = Usage()
        spent = Usage()
        history: list[dict[str, object]] = []
        added: list[tuple[float, dict[str, object]]] = []
        asked: dict[str, object] = {"role": "user", "content": prompt}
        text = reasoning = key = ""
        try:
            module = _litellm()
            history = self._history()
            call: dict[str, object] = {
                "model": model,
                "stream": True,
                "stream_options": {"include_usage": True},
                "timeout": _SILENCE,
                # A parameter one provider takes and another refuses -- a reasoning effort
                # sent to a model with none -- is left off rather than failing the turn.
                "drop_params": True,
                **self._credentials(module, model),
            }
            key = str(call.get("api_key", "")).strip()
            if effort := self.effort:
                call["reasoning_effort"] = effort
            if schema is not None:
                call["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema.__name__,
                        "schema": schema.model_json_schema(),
                    },
                }

            # This conversation's own, rather than every one the agent holds: there is no
            # CLI here that is told of the agent's tools once for all of them.
            def offered() -> tuple[ReflectiveTool, ...]:
                return self.tools

            if tools := offered():
                call["tools"] = [_function(one) for one in tools]
            sent = self._held_to(module, model, asked, schema)
            answered = False
            for _ in range(_ROUNDS):
                saying, spent = Saying(), Usage()
                call["messages"] = [*history, sent, *(_wire(one) for _, one in added)]
                done = self._round(module, call, saying, model)
                spent = done.spent
                usage += spent
                said = saying.rest()
                text = "".join(one.text for one in said if one.kind == "text")
                reasoning = "".join(one.text for one in said if one.kind == "reasoning")
                for event in said:
                    yield self._shows(event)
                if not done.calls or self._cut:
                    answered = True
                    break
                added.append((time.time(), _reaching(text, reasoning, done, model)))
                for one in done.calls:
                    yield self._shows(Event(kind="tool", text=_about(one)))
                    added.append((time.time(), _answering(one, offered)))
                text = reasoning = ""
                if self._cut:
                    break
            else:
                # Kept all the same: its tools have run, and a turn taken again is to know.
                self._keep(session_id, history, asked, added, None, model)
                self._adopt(session_id)
                said = (
                    f"litellm: {model} called tools {_ROUNDS} times in one turn without "
                    "answering"
                )
                yield self._shows(Event(kind="failed", text=said))
                raise Unrecoverable(1, ["litellm", model], output="", stderr=said)  # noqa: TRY301 -- re-raised as it is below
            self._keep(
                session_id,
                history,
                asked,
                added,
                (text, reasoning, spent) if answered else None,
                model,
            )
            self._adopt(session_id)
            tokens = int(usage.total)
            result = Event(
                kind="result",
                text=text,
                tokens={model: tokens} if tokens else {},
                spent=usage,
            )
            if not self._agent._watchers:
                say(result.text, sys.stdout)
            yield result
        except Exception as why:
            words = f"{type(why).__name__}: {why}"
            # An endpoint may say back what it was sent, and this is kept in logs: so without the
            # key, and without what was raised, which has it too.
            is_known = len(key) >= _ENOUGH
            said = words.replace(key, "[the account's key]") if is_known else words
            cause = why if said == words else None
            if isinstance(why, (ModuleNotFoundError, ValueError, RuntimeError, Failed)):
                if cause is not None:
                    raise
                raise Unrecoverable(1, ["litellm", model], "", said) from None
            rest = saying.rest()
            for event in rest:
                yield self._shows(event)
            kind = Unrecoverable if _TOO_LONG in words else Failed
            if self._cut:
                # Taken away underneath its own reader, which is the cut rather than a
                # failure of the turn's own: the turn answers with what had been said, and
                # the conversation goes on from it.
                text = "".join(one.text for one in rest if one.kind == "text")
                self._keep(session_id, history, asked, added, (text, "", spent), model)
                self._adopt(session_id)
                raise OSError(said) from cause
            if added:
                # Failed after tools of the flow's had run, which a turn taken again must
                # not take for never having happened: they are kept, with no answer.
                self._keep(session_id, history, asked, added, None, model)
                self._adopt(session_id)
            yield self._shows(Event(kind="failed", text=said))
            raise kind(1, ["litellm", model], output="", stderr=said) from cause
        finally:
            self._live = None
            self._chunks = None

    def _round(
        self,
        module: _LiteLLM,
        call: dict[str, object],
        saying: Saying,
        model: str,
    ) -> _Round:
        """Sends one completion of the turn and reads it to its end.

        Under a clock of its own, as every read a turn blocks on is: an endpoint that has
        stopped sending without closing is put down by the watchdog through `_lets_go`. One
        per completion rather than one for the turn, since what runs between two of them is
        a tool of the flow's, which may take as long as the flow it starts and is not the
        endpoint going quiet.

        Args:
          module: litellm.
          call: What the completion is sent with.
          saying: Where its words are gathered.
          model: The model it is sent to, for what a turn the watchdog gave up on says.

        Returns:
          What the completion cost, called and thought.
        """
        done = _Round()
        with Watchdog(self) as watch:
            for chunk in self._answered(module, call):
                watch.saw()
                for choice in _listed(_field(chunk, "choices")):
                    delta = _field(choice, "delta")
                    for kind, name in (
                        ("reasoning", "reasoning_content"),
                        ("text", "content"),
                    ):
                        piece = _field(delta, name)
                        if isinstance(piece, str) and piece:
                            saying.delta(kind, piece)
                    for piece in _listed(_field(delta, "tool_calls")):
                        done.gathers(piece)
                    for piece in _listed(_field(delta, "thinking_blocks")):
                        done.thinks(piece)
                counted = _usage(_field(chunk, "usage"))
                if counted.total:
                    done.spent = counted
                if self._cut:
                    break
            # Cut, the chunks end as cleanly as a finished answer's do: a turn the watchdog
            # gave up on is not one that finished, and is raised here for the watchdog to say
            # what it failed with.
            _unless_wedged(self, model)
        if done.spent.total:
            self._spends(done.spent)
        for one in done.calls:
            one["id"] = one["id"] or f"call-{uuid.uuid4().hex}"
        done.calls = [one for one in done.calls if one["name"]]
        return done

    @staticmethod
    def _held_to(
        module: _LiteLLM,
        model: str,
        asked: dict[str, object],
        schema: type[BaseModel] | None,
    ) -> dict[str, object]:
        """The prompt as it is sent: with the schema under it, where the model may not hold one.

        `response_format` is a parameter `drop_params` leaves off for a model that does not
        take it -- and an id litellm does not know, which every gateway's is, is one it cannot
        say takes it. Such a turn is asked for the shape in its prompt as well, so that the
        model is told one way or the other. What is kept in the conversation is the prompt as
        the flow wrote it.
        """
        if schema is None:
            return asked
        try:
            held = module.supports_response_schema(model=model)
        except Exception:  # noqa: BLE001 -- a model litellm cannot place is one it cannot vouch for
            held = False
        if held:
            return asked
        shape = json.dumps(schema.model_json_schema(), indent=2)
        return {
            **asked,
            "content": f"{asked['content']}{IN_SHAPE.format(schema=shape)}",
        }

    def _answered(self, module: _LiteLLM, call: dict[str, object]) -> Iterator[object]:
        """The answer's chunks, read on a thread of their own so that a cut ends the turn.

        A read blocked on a socket is not one another thread can be sure of freeing: on macOS
        a socket shut and closed under it can leave it waiting all the same, for the whole of
        the request's timeout. So the turn waits on a queue, which a cut puts an end on, and
        the reader left behind on a socket nobody will answer is a daemon that goes with it.
        """
        chunks: queue.SimpleQueue[object] = queue.SimpleQueue()
        self._chunks = chunks
        # Looked at after the queue is published, as a cut sets its flag before looking for
        # the queue, so one of the two always sees the other.
        if self._cut or self._wedged:
            return
        threading.Thread(
            target=self._reads,
            args=(module, call, chunks),
            name="hmz-litellm",
            daemon=True,
        ).start()
        while (chunk := chunks.get()) is not _OVER:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk

    def _reads(
        self,
        module: _LiteLLM,
        call: dict[str, object],
        chunks: queue.SimpleQueue[object],
    ) -> None:
        """Sends the completion and puts its chunks, or what it failed with, on the queue."""
        try:
            answer = module.completion(**call)
            if self._chunks is not chunks or self._cut or self._wedged:
                _closed(answer)  # cut, or over, before it was even opened
                return
            self._live = answer
            for chunk in answer:
                chunks.put(chunk)
        except Exception as why:  # noqa: BLE001 -- raised again on the turn's own thread
            chunks.put(why)
        finally:
            chunks.put(_OVER)

    def _cuts(self) -> None:
        """Ends the turn's wait for the answer, and closes the answer being streamed.

        The socket under it is shut as well, to free its reader rather than the turn: an
        endpoint gone silent would otherwise hold that thread for the request's timeout.
        """
        chunks = self._chunks
        if chunks is not None:
            chunks.put(_OVER)
        _closed(self._live)

    def _lets_go(self) -> None:
        """The same, for a watchdog: the answer being streamed is the whole transport."""
        self._cuts()

    def _shows(self, event: Event) -> Event:
        """Shows an event on an unwatched run and returns it for the stream."""
        if not self._agent._watchers:
            say(event.text, sys.stderr)
        return event

    def _model(self) -> str:
        """The litellm model string this turn is sent to, as :func:`litellm_params.spelled` says."""
        return litellm_params.spelled(self._agent.config.model, self._agent.provider)

    def _credentials(self, module: _LiteLLM, model: str) -> dict[str, object]:
        """What the account this turn runs under is, as litellm's own parameters.

        Passed on the call rather than set in the environment, which is this process's and
        every other turn's. Nothing at all with no account, for litellm to read the variables
        of this machine's own as it always does.

        Args:
          module: litellm, whose catalogue says which models have locations of their own.
          model: The model the turn is sent to.

        Raises:
          Failed: For an account made some way this backend does not offer, while every
            call of litellm's is sent to its proxy, or while a variable names a sign-in litellm
            puts before the account's.
        """
        provider = self._agent.provider
        if provider is None:
            return {}
        try:
            if os.environ.get(_PROXIED, "").strip().lower() == "true":
                raise ValueError(  # noqa: TRY301 -- said as the other refusals are
                    f"{_PROXIED} has litellm send every call to a proxy, and the account "
                    f"{provider.name!r} goes to its own provider; unset it, or use no account"
                )
            if name := litellm_params.outranking(
                provider,
                model,
                os.environ,
                responses=_responding(module, model),
                profile=_profiled(provider.env.get("AWS_PROFILE", "")),
                boto=_boto_keyed(),
            ):
                raise ValueError(  # noqa: TRY301 -- the same
                    f"{name} has litellm sign in as it names, and not as the account "
                    f"{provider.name!r}; unset it, or use no account"
                )
            known = _mapping(module.model_cost.get(model))
            served = [str(one) for one in _listed(known.get("supported_regions"))]
            said = litellm_params.credentials(provider, model, served)
            return {**said, **_alone(model, said)}
        except ValueError as why:
            raise Failed(
                1, ["litellm", provider.name], output="", stderr=str(why)
            ) from why

    def _file(self, session_id: str) -> Path:
        """Where one conversation of this agent is kept."""
        kept = self._agent.kept()
        assert kept is not None  # noqa: S101 -- litellm's home is always known
        return kept / "sessions" / f"{session_id}.jsonl"

    def _history(self) -> list[dict[str, object]]:
        """The conversation so far, as the messages a chat completion is sent.

        Read off this conversation's own file once it has one, and off the one it was forked
        from for a fork's first turn, which is where the fork is cut. The tools a turn called
        and what they answered are in it as the model was sent them, so that the next turn's
        model knows what it did.

        Raises:
          RuntimeError: If a conversation that has turns has no file to read them from.
        """
        whose = self._id or self._forked_from
        if whose is None:
            return []
        path = self._file(whose)
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            raise RuntimeError(f"litellm: no conversation kept at {path}") from None
        held: list[dict[str, object]] = []
        for line in lines:
            row = _mapping(_loaded(line))
            message = _mapping(row.get("message"))
            role, content = message.get("role"), message.get("content")
            if isinstance(role, str) and (
                isinstance(content, str) or _listed(message.get("tool_calls"))
            ):
                held.append(_wire(message))
        return held

    def _keep(
        self,
        session_id: str,
        history: list[dict[str, object]],
        asked: dict[str, object],
        added: list[tuple[float, dict[str, object]]],
        answer: tuple[str, str, Usage] | None,
        model: str,
    ) -> None:
        """Writes the turn down, where the next turn reads the conversation back from.

        The whole file for the turn that opens a conversation -- a fork's included, which is
        where the history it was cut from is copied -- and the new lines for every turn after
        it: the prompt, each completion that called tools and what they answered, each when
        it was, and the answer. Each completion's line carries what that one cost, so that
        the lines of a turn add up to the turn.

        Args:
          session_id: The conversation.
          history: What it was before this turn.
          asked: The prompt, as the flow wrote it.
          added: The completions that called tools and what the tools answered, as they
            came, each with when.
          answer: What the completion ending the turn said, thought and cost; or None for a
            turn that ended on its tools, with no completion after them.
          model: The model it was sent to.
        """
        path = self._file(session_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()
        rows: list[dict[str, object]] = []
        if self._id is None:
            rows.append(
                {
                    "type": "session",
                    "id": session_id,
                    "parent": self._forked_from,
                    "cwd": self.cwd,
                    "model": model,
                    "timestamp": now,
                }
            )
            # What it was cut from, as the words alone: what those turns spent was spent by
            # the conversation they were taken in, and is counted there.
            rows.extend(
                dict[str, object](type="message", timestamp=now, message=one)
                for one in history
            )
        rows.append({"type": "message", "timestamp": now, "message": asked})
        rows.extend(
            dict[str, object](type="message", timestamp=at, message=one)
            for at, one in added
        )
        if answer is not None:
            text, reasoning, usage = answer
            said: dict[str, object] = {
                "role": "assistant",
                "content": text,
                "model": model,
                "usage": dict(usage),
            }
            if reasoning:
                said["reasoning"] = reasoning
            rows.append({"type": "message", "timestamp": time.time(), "message": said})
        with path.open("a" if self._id is not None else "w", encoding="utf-8") as kept:
            kept.writelines(json.dumps(row) + "\n" for row in rows)


#: What tells litellm to read the catalogue of models and prices it ships rather than fetch a
#: newer one as it is imported: a fetch every import is seconds of a turn, or of a catalogue
#: being asked for, spent reaching GitHub, and a machine with no route there waits it out.
LOCAL_MAP = "LITELLM_LOCAL_MODEL_COST_MAP"

#: The same for its table of Anthropic's beta headers, which it would fetch in the first turn
#: that needs one.
LOCAL_HEADERS = "LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS"

#: What litellm reads as it is imported to say whether to load the nearest `.env` above the
#: directory it is installed in: that of the home as a rule, whose addresses and keys nobody
#: said were for it.
_MODE = "LITELLM_MODE"

#: What sends every call of litellm's to a proxy of its own, whatever a call says.
_PROXIED = "USE_LITELLM_PROXY"

#: Held while litellm is loaded.
_LOADING = threading.Lock()


def _litellm() -> _LiteLLM:
    """Loads litellm only when a turn needs it."""
    os.environ.setdefault(LOCAL_MAP, "True")
    os.environ.setdefault(LOCAL_HEADERS, "True")
    # One at a time, for two first turns at once would each put back what the other had said.
    with _LOADING:
        said = os.environ.get(_MODE)
        os.environ[_MODE] = "PRODUCTION"
        try:
            module = importlib.import_module("litellm")
            _past_proxies(module)
        except ModuleNotFoundError as why:
            if why.name != "litellm":
                raise
            raise ModuleNotFoundError(_EXTRA) from why
        finally:
            # Said for this import alone: a program started from here may be a litellm of
            # somebody's own.
            if said is None:
                del os.environ[_MODE]
            else:
                os.environ[_MODE] = said
    return cast("_LiteLLM", module)


class _Road:
    """How litellm's requests leave: past any proxy to this machine, and as they would elsewhere.

    A transport of httpx's, asked at each request, so that a redirect is judged by where it
    leads and an address litellm takes from a variable, or from itself, by what it is. Every
    turn has the same two ways: neither keeps a cookie, which would tell one account's turn
    from another's, nor counts its connections, nor speaks HTTP/2, where two turns would
    share the one that is cut to stop either.
    """

    def __init__(self, direct: httpx.BaseTransport, usual: httpx.Client) -> None:
        self._direct, self._usual = direct, usual

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if models.on_this_machine(request.url.host):
            return self._direct.handle_request(request)
        return self._usual.send(request, stream=True, follow_redirects=False)

    def close(self) -> None:
        """Nothing: every client of litellm's has this one, and closes it with itself."""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _past_proxies(module: ModuleType) -> None:
    """Has litellm call an endpoint of this machine past any proxy the environment names.

    By the two places it has for a transport of one's own, OpenAI's client and every other
    being made apart. Neither is set where no proxy is named, as it goes straight then, nor
    where either has been: here, in an earlier turn, or by whoever this process is of.
    """
    if any(
        getattr(module, one, None) is not None
        for one in ("client_session", "sync_transport")
    ):
        return
    named = urllib.request.getproxies()
    if not any(named.get(one) for one in ("http", "https", "all")):
        return
    httpx = importlib.import_module("httpx")
    handler = importlib.import_module("litellm.llms.custom_httpx.http_handler")
    # As litellm makes its own, by the certificates it was told of: one to be known by is put
    # into this context as a client of its own is made.
    context = httpx.create_ssl_context(verify=handler.get_ssl_configuration())
    handler.HTTPHandler(ssl_verify=context).close()
    said = {
        "verify": context,
        "limits": httpx.Limits(max_connections=None, max_keepalive_connections=20),
    }
    kept = CookieJar(DefaultCookiePolicy(allowed_domains=()))
    road = _Road(
        httpx.HTTPTransport(**said, trust_env=False), httpx.Client(**said, cookies=kept)
    )
    session = httpx.Client(transport=road, cookies=kept, follow_redirects=True)
    vars(module).update(client_session=session, sync_transport=road)


#: What OpenAI's client takes from the environment beside the key it is given, each with what it
#: is where nothing is: the organization, which litellm sets too, the project, the headers, and
#: Azure's token, which it sends in place of the key.
_BESIDE: Mapping[str, object] = {
    "organization": None,
    "project": None,
    "_custom_headers": {},
    "_azure_ad_token": None,
}

#: The versions of Azure's API that are called as OpenAI's own is.
_UNDATED = frozenset({"v1", "latest", "preview"})


def _responding(module: _LiteLLM, model: str) -> bool:
    """Whether litellm calls a model of Bedrock through OpenAI's Responses API.

    Where its spelling or the catalogue asks for that, and the catalogue says that the model is
    served so: litellm translates the call of any other into one of Bedrock's own.
    """
    provider, _, rest = model.partition("/")
    if provider != "bedrock":
        return False
    if not rest.startswith("responses/"):
        try:
            known = module.get_model_info(rest, custom_llm_provider=provider)
        except Exception:  # noqa: BLE001 -- how litellm says that it does not know the model
            return False
        if known.get("mode") != "responses":
            return False
    named = rest.replace("responses/", "").removeprefix("chat_completions/")
    return any(
        "/v1/responses" in _listed(_mapping(held).get("supported_endpoints"))
        for held in map(module.model_cost.get, (named, f"{provider}/{named}"))
    )


def _profiled(name: str) -> frozenset[str] | None:
    """What an AWS profile holds that boto3 heeds, by name, or None where it finds none."""
    if not name:
        return None
    try:
        session = importlib.import_module("botocore.session")
        held = session.Session(profile=name).get_scoped_config()
    except Exception:  # noqa: BLE001 -- a turn under it fails on the same, and says so
        return None
    if held.get("web_identity_token_file") == "":
        # boto3 passes over a token's file of no name, and over the role beside it.
        return frozenset(held) - {"web_identity_token_file", "role_arn"}
    return frozenset(held)


def _boto_keyed() -> bool:
    """Whether the file `BOTO_CONFIG` names holds keys that boto3 would sign in with."""
    if "BOTO_CONFIG" not in os.environ:
        return False  # boto3 looks at files of the machine's own then, which no variable names
    try:
        held = importlib.import_module("botocore.credentials")
        return held.BotoProvider().load() is not None
    except Exception:  # noqa: BLE001 -- a turn that needs the file fails on the same
        return False


def _only(held: object) -> property:
    """An attribute that is `held`, whatever it is set to."""

    def says(_: object) -> object:
        return held

    def sets(_: object, said: object) -> None:
        del said

    return property(says, sets)


def _alone(model: str, said: Mapping[str, str]) -> dict[str, object]:
    """The client litellm is to send an account's key with, where it would make one of OpenAI's.

    One made by litellm sends what the environment has beside the key. litellm uses a client it
    is handed as it is, and signs in to nothing for it.

    Args:
      model: The model the turn is sent to, its provider in front.
      said: The account, as litellm's parameters.

    Returns:
      The parameter it is handed as; nothing for a provider litellm calls without such a client.
    """
    prefix, _, served = model.partition("/")
    if prefix not in {"openai", "azure"}:
        return {}
    module = importlib.import_module("litellm")
    if prefix == "azure" and module._is_non_openai_azure_model(model):
        # Mistral's and Cohere's, whose address litellm calls as one that speaks OpenAI's API.
        prefix = "openai"
    base = said["api_base"]
    kind = "OpenAI"
    where = {"base_url": base}
    if prefix == "azure":
        # As litellm makes its own of an address, which may name the deployment already, or be
        # Cloudflare's, where the deployment comes last but for a model of the o-series.
        dated = module.AZURE_DEFAULT_API_VERSION
        series = module.AzureOpenAIO1Config().is_o_series_model(model=served)
        version, by = said.get("api_version") or dated, "azure_endpoint"
        kind = "AzureOpenAI"
        if urlsplit(base).hostname == "gateway.ai.cloudflare.com" and not series:
            base, by = f"{base.removesuffix('/')}/{served}", "base_url"
        elif version in _UNDATED:
            base, by, kind = f"{base}/openai/v1/", "base_url", "OpenAI"
        elif "/openai/deployments" in base:
            by = "base_url"
        where = {by: base}
        if kind == "AzureOpenAI":
            where["api_version"] = version
    made = getattr(importlib.import_module("openai"), kind)
    held = {name: _only(nothing) for name, nothing in _BESIDE.items()}
    # litellm's own transport, which knows the certificates and the proxies it was told of.
    common = importlib.import_module("litellm.llms.openai.common_utils")
    wire = common.BaseOpenAILLM._get_sync_http_client()
    alone = type(kind, (made,), held)
    return {"client": alone(api_key=said["api_key"], http_client=wire, **where)}


def _unless_wedged(session: LiteLLMSession, model: str) -> None:
    """Raises for a turn the watchdog gave up on, however its read ended."""
    if session._wedged:
        raise OSError(f"litellm: {model} stopped answering")


def _closed(live: object) -> None:
    """Closes a streamed answer, the socket under it shut first.

    Closing the stream does not wake a thread blocked reading that socket; shutting it is
    what usually does.
    """
    stream = _field(live, "completion_stream")
    held = _field(_field(stream, "response"), "extensions")
    wire = _mapping(held).get("network_stream")
    info = getattr(wire, "get_extra_info", None)
    sock = info("socket") if callable(info) else None
    if isinstance(sock, socket.socket):
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
    for holder in (live, stream):
        close = getattr(holder, "close", None)
        if callable(close):
            with contextlib.suppress(Exception):
                close()


def _field(held: object, name: str) -> object:
    """One field of a litellm object or of a mapping, or None where it has none."""
    if isinstance(held, dict):
        return cast("dict[str, object]", held).get(name)
    return getattr(held, name, None)


def _listed(held: object) -> list[object]:
    """A list off the wire, or nothing for anything else."""
    return cast("list[object]", held) if isinstance(held, list) else []


def _mapping(held: object) -> Mapping[str, object]:
    """A mapping off the wire, or an empty one for anything else."""
    return cast("Mapping[str, object]", held) if isinstance(held, dict) else {}


def _loaded(line: str) -> object:
    """One line of a conversation's file, or None for one that is not JSON."""
    try:
        return cast("object", json.loads(line))
    except json.JSONDecodeError:
        return None


def _count(held: object) -> float:
    """A token count off the wire, or nothing for anything else."""
    return (
        float(held)
        if isinstance(held, int | float) and not isinstance(held, bool)
        else 0.0
    )


def _usage(held: object) -> Usage:
    """A chat completion's usage, under Humanize's names and with its kinds apart.

    A prompt's cached tokens are inside its `prompt_tokens` on the OpenAI contract, so they
    are taken back out of the input rather than counted twice; Anthropic's cache writes are
    beside it.
    """
    if held is None:
        return Usage()
    prompt = _count(_field(held, "prompt_tokens"))
    read = _count(_field(_field(held, "prompt_tokens_details"), "cached_tokens"))
    written = _count(_field(held, "cache_creation_input_tokens"))
    kinds = {
        "input": max(prompt - read - written, 0.0),
        "output": _count(_field(held, "completion_tokens")),
    }
    if read:
        kinds["cache_read"] = read
    if written:
        kinds["cache_write"] = written
    return Usage(kinds)


#: What of a message a chat completion is sent: what Humanize writes beside it on the line
#: kept -- the model that answered, what it cost, what it thought -- is the trace's.
_WIRE = ("role", "content", "tool_calls", "tool_call_id", "name", "thinking_blocks")

#: How much of a call's arguments the line saying it carries.
_ROOM = 120

#: How many completions one turn may take before a model that only ever calls tools is
#: given up on: far more than any answer needs, and a bound on one that never comes.
_ROUNDS = 100


def _wire(message: Mapping[str, object]) -> dict[str, object]:
    """One message as a chat completion is sent it."""
    return {key: message[key] for key in _WIRE if key in message}


def _function(tool: ReflectiveTool) -> dict[str, object]:
    """One of the flow's tools, as a chat completion offers the model a function."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.about,
            "parameters": tool.schema(),
        },
    }


@dataclass
class _Round:
    """One completion of a turn, as it came back: what it cost, called and thought.

    Attributes:
      spent: What it cost.
      calls: The tools it called, each an id, a name and the arguments as the JSON text the
        model wrote, in the order it called them.
      thinking: Its thinking as the provider signs it, where one does -- Anthropic's, which
        a completion that called tools must be sent back with for the next to be answered.
    """

    spent: Usage = field(default_factory=Usage)
    calls: list[dict[str, str]] = field(default_factory=list[dict[str, str]])
    thinking: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    #: Which of `calls` each number the provider streams them under is now.
    _numbered: dict[int, int] = field(default_factory=dict[int, int])

    def gathers(self, piece: object) -> None:
        """Takes one streamed fragment of a tool call into the call it is a piece of.

        A call is streamed as its id and name first and its arguments a fragment at a time
        after them, each fragment numbered by which of the completion's calls it is of. Some
        providers number every call alike, so a fragment opening with an id of its own is a
        call of its own whatever its number; one with neither is of the call last opened.
        """
        at = _field(piece, "index")
        number = at if isinstance(at, int) and not isinstance(at, bool) else None
        marked = _field(piece, "id")
        marked = marked if isinstance(marked, str) else ""
        held: dict[str, str] | None = None
        if number is not None and number in self._numbered:
            held = self.calls[self._numbered[number]]
        elif number is None and marked:
            held = next((one for one in self.calls if one["id"] == marked), None)
        elif number is None and not marked and self.calls:
            held = self.calls[-1]
        if held is None or (marked and held["id"] and held["id"] != marked):
            held = {"id": "", "name": "", "arguments": ""}
            self.calls.append(held)
            if number is not None:
                self._numbered[number] = len(self.calls) - 1
        if marked:
            held["id"] = marked
        function = _field(piece, "function")
        named = _field(function, "name")
        if isinstance(named, str) and named:
            held["name"] = named
        arguments = _field(function, "arguments")
        if isinstance(arguments, str):
            held["arguments"] += arguments

    def thinks(self, piece: object) -> None:
        """Takes one streamed fragment of signed thinking into the block it is a piece of.

        A block's thinking comes a fragment at a time and its signature at its end, so the
        fragments of one kind are put together; a redacted block comes whole.
        """
        block = _mapping(piece)
        kind = block.get("type")
        last = self.thinking[-1] if self.thinking else None
        if (
            kind != "thinking"
            or last is None
            or last.get("type") != "thinking"
            or (last.get("signature") and block.get("thinking"))
        ):
            self.thinking.append(dict(block))
            return
        for key in ("thinking", "signature"):
            more = block.get(key)
            if isinstance(more, str) and more:
                last[key] = f"{last.get(key) or ''}{more}"


def _reaching(text: str, reasoning: str, done: _Round, model: str) -> dict[str, object]:
    """A completion that called tools, as the conversation holds it and the file keeps it."""
    message: dict[str, object] = {
        "role": "assistant",
        "content": text or None,
        "tool_calls": [
            {
                "id": one["id"],
                "type": "function",
                "function": {
                    "name": one["name"],
                    "arguments": one["arguments"] or "{}",
                },
            }
            for one in done.calls
        ],
        "model": model,
        "usage": dict(done.spent),
    }
    if done.thinking:
        message["thinking_blocks"] = done.thinking
    if reasoning:
        message["reasoning"] = reasoning
    return message


def _answering(
    call: dict[str, str], offered: Callable[[], tuple[ReflectiveTool, ...]]
) -> dict[str, object]:
    """Runs one tool the model called, here, and says what it answered as the model reads it.

    Served as every backend's call of a flow's tool is
    (:func:`~hmz.harnessdrivers.engine.serve`), in this process and on the thread taking the
    turn: there is no CLI between the model and the flow, so there is no bridge either, and
    the tool runs wherever the flow does. A call the tool
    refuses, or one that names no tool, is answered to the model as what went wrong, for it
    to call again: a flow must not end because a model called one of its tools wrongly.
    """
    try:
        given: object = json.loads(call["arguments"] or "{}")
    except json.JSONDecodeError as why:
        said = f"the arguments are not JSON: {why}"
    else:
        asking = {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "tools/call",
            "params": {"name": call["name"], "arguments": given},
        }
        answer = _mapping(serve(json.dumps(asking), offered))
        if error := _mapping(answer.get("error")):
            said = str(error.get("message") or "")
        else:
            content = _listed(_mapping(answer.get("result")).get("content"))
            said = "".join(str(_mapping(one).get("text") or "") for one in content)
    return {"role": "tool", "tool_call_id": call["id"], "content": said}


def _about(call: dict[str, str]) -> str:
    """The line saying a tool was called: its name, and what it was called with."""
    return f"{call['name']} {call['arguments']}".strip()[:_ROOM]
