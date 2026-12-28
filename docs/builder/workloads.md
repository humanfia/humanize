---
title: Workload flows
description: Agree on roles, inputs, deliverables, previews, budgets, stages, acceptance and recovery for flows that produce files.
---

# Workload flows

Most flows in this guide change a repository: an agent edits code, tests run, and a reviewer
reads the diff. A workload flow produces files instead. It renders a 3D scene and its preview
images, cuts a short film from storyboards and clips, or ports many modules of a large codebase
in parallel. People judge the result by looking at the files, and the work often runs for hours
in several stages.

These are conventions, not a separate API. A workload flow is still a `@flow` function with
agent and environment roles, and everything here builds on [Anatomy of a flow](flow.md),
[Params](params.md), [Context, errors and cleanup](context.md), [Budgets in a flow](budgets.md)
and [Resumable flows](resumable.md). Another flow, a person, a reviewer or a test can then find
the same folders, the same registered files and the same report in a 3D flow and in a video
flow.

## Roles

Declare the roles by what each one is responsible for:

| Role | Type | What it does |
| --- | --- | --- |
| `maker` | `Agent` | Writes the script or scene, calls the renderer, iterates on the work. |
| `reviewer` | `Agent` | Looks at the previews, brief and checks, and returns a typed verdict. |
| `workspace` | `LocalEnv` | Holds inputs, intermediate work, previews and deliverables. Add `ShellEnvMixin` to run renderers and `FilesEnvMixin` to read and write files. |

Keep the reviewer independent of the maker. It is a separate role with a fresh session, and its
instructions never tell it how to produce the deliverable. The maker receives the reviewer's
notes and revises; the reviewer never edits deliverables. A maker grading its own work approves
almost anything, so a separate role matters more than the number of rounds.

Workloads that need a renderer, a GPU or large disks run in an environment that provides them.
Declare that need with an environment driver or with `@flow(env=...)` on the flow, so an epic
without the required environment is refused before spending. The flow itself calls the renderer
only through `envs["workspace"]`, never from the daemon.

## Inputs

Before the first agent turn, turn everything the run depends on into a brief you can register:
the task, the parameters, and any reference files or source assets. Validate that the inputs
exist and are supported first. A missing source file, an unsupported format or a requested
duration no budget can cover should fail before a model is paid.

Write the brief under `inputs/` and register it:

```python
brief = json.dumps({"flow": "postcard", "task": task, "rounds": params.rounds}).encode()
await workspace.write("work/brief.json", brief)
ctx.artifacts.add("inputs/brief.json", brief)
```

Files the user supplied go under `inputs/` too (`inputs/scene.blend`, `inputs/style.png`),
registered once each so a reviewer or a resumed run can find them. An input larger than the
64 MiB artifact limit stays where it is; register a small `inputs/sources.json` manifest with
its path, size and SHA-256 instead.

## Deliverables, previews and names

Use these folders in the workspace, with the same meanings in every workload flow:

| Folder | Holds | Registered as |
| --- | --- | --- |
| `inputs/` | The brief and the files the run was given. | `inputs/brief.json`, ... |
| `work/` | Intermediate files and the working copy of the brief. | Nothing, unless a file is a preview. |
| `preview/` | Small files a person can look at. | `preview/<name>.png`, ... |
| `deliverables/` | The finished output a person asked for. | `deliverables/<name>` |
| `report/` | The manifest of the run. | `report/manifest.json` |

Register a file with `ctx.artifacts.add(name, bytes)` when its bytes are final. A registration
is a record, not a file overwrite: the same content registered twice is kept once in storage but
counts as two of the 256 registrations an epic may make, and registering a new name for changed
content leaves the earlier name in the list. Register each final file once, at the end of the
stage that produced it, and record a marker in `ctx.state` after it so a resumed run skips that
stage.

Names are labels, not paths: relative parts separated by `/`, no leading slash, no `.` or `..`
segments, and no control or direction-override characters. Use names that stay stable between
runs and say what kind of file it is, such as `preview/scene-angle-1.png` or
`report/manifest.json`.

## Previews

The web interface shows these inline in the epic's **Artifacts** list, without a download:

- PNG, JPEG, WebP and GIF images, up to the 64 MiB artifact limit;
- plain text (`text/plain; charset=utf-8`) up to 512 KiB: `.txt`, `.md`, `.json`, `.csv` and
  other source or log extensions.

Everything else, including video files, SVG, PDF and 3D scene files, is offered as a download.
Give every deliverable a preview a browser can show: a poster frame for a video, contact sheets
and rendered angles for a 3D scene, a waveform image and a short text report for audio, or the
file list and acceptance summary for a batch port. A reviewer looks at the preview before the
full file, and so does the person who receives the result.

Run the flow's own checks before asking for review. An empty caption, a missing file or a
broken image signature should be caught by the flow, so the reviewer spends its turn on taste
and correctness.

## Stages, budgets and acceptance

Write the work as visible stages, for example:

1. **Brief**: validate inputs, write `inputs/brief.json` and register it.
2. **Generate**: the maker produces a draft and the renderer builds a preview.
3. **Review**: a reviewer reads the preview and brief and returns a typed verdict.
4. **Revise**: while not approved and rounds remain, the maker revises and re-renders.
5. **Package**: checks pass, the manifest is written, previews and accepted deliverables are
   registered.

Give the run a budget and every expensive call a bound. `ctx.budget` is what the task was
granted; `ctx.usage` is what has been spent so far. Pass a smaller per-turn `Budget` to each
agent turn, check the remaining output tokens before starting another round, and keep
`graceful` for work that can stop between stages. A run that cannot pay for the next render
should finish with what it has and record that in the manifest, rather than fail midway. See
[Budgets in a flow](budgets.md) for the fields, the exceptions and how `duration`, `cost` and
`output_tokens` are counted.

Budget duration counts agent turn time only. A renderer that runs for an hour in the
environment is your own wall-clock; measure it around the call and keep it in the manifest and
in `ctx.state`.

Acceptance belongs to the flow, not to the presence of an artifact. A deliverable is accepted
when the flow's checks pass and the reviewer approved it; only then does it go under
`deliverables/` and get registered. Write `report/manifest.json` in every case, including a
rejected run and one that failed: it records the brief, the stages that ran, the rounds, the
reviewer's notes, the problems found, the files registered and whether anything was accepted.

## Failure recovery

Two mechanisms keep a long run recoverable:

- With `@flow(..., resumable=True)`, `ctx.state` is a JSON mapping written as you go. Store the
  caption, the maker's session, the current round and the reviewer's notes in it. On resume,
  `ctx.resumed` is `True` and the flow skips the stages whose results are already in `ctx.state`.
  See [Resumable flows](resumable.md).
- Raise a `FlowException` only for a failure the run should report as failed; return a result
  such as `"rejected"` for a run that completed and did not meet acceptance. An external stop
  cancels the flow, but `finally` blocks still run for a short grace period; leave the
  workspace consistent and `ctx.state` current at each stage boundary. See
  [Context, errors and cleanup](context.md).

Expect the reviewer to say no at least once. Give the revise stage the notes and the previous
round's preview; cap the rounds in `Params` with pydantic, for example `Field(3, ge=1, le=5)`.
A run that runs out of rounds is a rejected run with a manifest that says why, not an error.

## A minimal example

This flow renders a postcard preview without a renderer: `render` turns the caption into a
solid-colour PNG, which is enough to exercise roles, previews, the reviewer loop, the manifest
and resumption. Replace `render` with the real renderer and `check` with checks for the real
format.

::: code-group

```python [.hmz/flows/postcard/__init__.py]
"""A minimal workload flow: render a postcard preview, review it, register what passed."""

import hashlib
import json
import struct
import zlib

from pydantic import BaseModel, Field

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FilesEnvMixin,
    FlowContext,
    FlowParams,
    FlowRuntimeError,
    LocalEnv,
    flow,
)


class Review(BaseModel):
    """What the reviewer sends back after looking at the preview."""

    approved: bool = False
    notes: str = ""


class Agents(AgentCollection):
    """The maker writes captions; the reviewer approves or asks for a change."""

    maker: Agent
    reviewer: Agent


class Workspace(LocalEnv, FilesEnvMixin):
    """Where the flow keeps its work, preview and deliverables."""


class Envs(EnvCollection):
    """The workspace the flow works in."""

    workspace: Workspace


class Params(FlowParams):
    """How many review rounds the flow may take."""

    rounds: int = Field(3, ge=1, le=5)


def png(color: bytes, width: int = 240, height: int = 135) -> bytes:
    """A flat-colour PNG, so the example needs no renderer."""
    row = b"\x00" + color * width
    raw = zlib.compress(row * height, 9)

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", raw)
        + chunk(b"IEND", b"")
    )


def render(caption: str) -> bytes:
    """Turn a caption into a solid-colour preview; replace with the real renderer."""
    return png(hashlib.sha256(caption.encode()).digest()[:3])


def check(caption: str, preview: bytes) -> list[str]:
    """Problems a preview has before a reviewer sees it."""
    problems: list[str] = []
    if not caption.strip():
        problems.append("the caption is empty")
    if not preview.startswith(b"\x89PNG\r\n\x1a\n"):
        problems.append("the preview is not a PNG")
    return problems


@flow(agents=Agents, envs=Envs, params=Params, resumable=True)
async def postcard(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> str:
    """Render a postcard preview, have it reviewed, and register what was accepted."""
    state, workspace = ctx.state, envs["workspace"]
    if state is None:
        raise FlowRuntimeError("postcard is resumable and needs ctx.state")
    if "brief" not in state:
        brief = json.dumps(
            {"flow": "postcard", "task": task, "rounds": params.rounds}
        ).encode()
        await workspace.write("work/brief.json", brief)
        ctx.artifacts.add("inputs/brief.json", brief)
        state["brief"] = True
    if "packaged" not in state:
        if "caption" not in state:
            session = await agents["maker"].spawn()
            caption = await agents["maker"].run(
                f"Write a short caption (at most 60 characters) for this postcard: {task}",
                session=session,
            )
            state["caption"] = caption.strip() or task
            state["session"] = session
            state["round"] = 0
            state["approved"] = False
            state["notes"] = ""
        caption = str(state["caption"])
        preview = render(caption)
        problems = check(caption, preview)
        while state["round"] < params.rounds and not problems and not state["approved"]:
            review = await agents["reviewer"].run(
                "Review the postcard. Approve it or say what to change.\n"
                f"Caption: {caption}\nBrief: {task}\nProblems: {problems or 'none'}",
                session=await agents["reviewer"].spawn(),
                output_schema=Review,
            )
            state["round"] = state["round"] + 1
            state["approved"] = review.approved
            state["notes"] = review.notes
            if review.approved:
                break
            caption = await agents["maker"].run(
                f"Revise the caption. The reviewer said: {review.notes}\nBrief: {task}",
                session=state["session"],
            )
            state["caption"] = caption.strip() or caption
            caption = str(state["caption"])
            preview = render(caption)
            problems = check(caption, preview)
        accepted = bool(state["approved"]) and not problems
        state["accepted"] = accepted
        deliverable = f"# Postcard\n\n{caption}\n".encode()
        files = [("preview/postcard.png", preview)]
        if accepted:
            files.append(("deliverables/postcard.md", deliverable))
        manifest = json.dumps(
            {
                "flow": "postcard",
                "task": task,
                "caption": caption,
                "stages": [
                    {"name": "brief", "status": "done"},
                    {
                        "name": "review",
                        "status": "done",
                        "rounds": state["round"],
                        "notes": state["notes"],
                    },
                    {"name": "package", "status": "done", "accepted": accepted},
                ],
                "acceptance": {
                    "approved": accepted,
                    "rounds": state["round"],
                    "notes": state["notes"],
                    "problems": problems,
                },
                "artifacts": [
                    {
                        "name": name,
                        "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                    for name, data in files
                ],
            },
            indent=2,
            sort_keys=True,
        ).encode()
        await workspace.write("work/preview.png", preview)
        await workspace.write("report/manifest.json", manifest)
        ctx.artifacts.add("preview/postcard.png", preview)
        if accepted:
            await workspace.write("deliverables/postcard.md", deliverable)
            ctx.artifacts.add("deliverables/postcard.md", deliverable)
        ctx.artifacts.add("report/manifest.json", manifest)
        state["packaged"] = True
    return "shipped" if state["accepted"] else "rejected"
```

```toml [.hmz/flows/postcard/hmz.toml]
format = "0"
type = "flow"
id = "postcard"
name = "Postcard"
description = "Render a postcard preview, have it reviewed, and register accepted files."

[entries.main]
function = "__init__:postcard"
```

:::

The same files live in `examples/workloads/minimal/postcard/`. Copy the directory into
`.hmz/flows/` to try it in a project.

Write decisions that do not need an agent as functions, and test them on their own:

```python
# tests/test_postcard.py
from postcard import check, render


def test_a_caption_renders_a_png_preview() -> None:
    preview = render("Hello from the shop")

    assert check("Hello from the shop", preview) == []
    assert preview.startswith(b"\x89PNG\r\n\x1a\n")


def test_an_empty_caption_has_a_problem() -> None:
    assert check("", render("")) == ["the caption is empty"]
```

Test the whole flow through the SDK. The test runs the flow against real agents; a test can
script what they answer, as this guide's own documentation test does, or use a cheap model (see
[Test a flow](testing.md)). The assertions here are about the return value and the names
registered in the epic's artifacts, not about the wording of an answer.

```python
# .hmz/tests/test_postcard_runs.py
import pytest

from hmz.sdk import Hmz, Refused

AGENTS = {"maker": "claude/claude-haiku-4-5", "reviewer": "claude/claude-haiku-4-5"}
BUDGET = {"output_tokens": 20000, "duration": 600}


def names_of(epic: str) -> list[str]:
    return [one["name"] for one in Hmz().epics.artifacts(epic)]


def test_the_postcard_ships_when_the_reviewer_approves() -> None:
    run = Hmz().run(
        "@local/postcard",
        "A sunny postcard for the bike shop",
        agents=AGENTS,
        budget=BUDGET,
        params={"rounds": 2},
    )

    assert run.run() == "shipped"
    assert names_of(run.epic) == [
        "inputs/brief.json",
        "preview/postcard.png",
        "deliverables/postcard.md",
        "report/manifest.json",
    ]


def test_a_rejected_postcard_registers_no_deliverable() -> None:
    run = Hmz().run(
        "@local/postcard",
        "REJECT: A rough postcard",
        agents=AGENTS,
        budget=BUDGET,
        params={"rounds": 2},
    )

    assert run.run() == "rejected"
    assert names_of(run.epic) == [
        "inputs/brief.json",
        "preview/postcard.png",
        "report/manifest.json",
    ]


def test_too_few_rounds_is_refused_before_anything_runs() -> None:
    with pytest.raises(Refused):
        Hmz().run(
            "@local/postcard",
            "A sunny postcard for the bike shop",
            agents=AGENTS,
            budget=BUDGET,
            params={"rounds": 0},
        )
```

A passing run returns `"shipped"` and registers the brief, the preview, the deliverable and
the manifest. A rejected run returns `"rejected"` and registers no deliverable. Wrong params
are refused before anything runs.

## A template to copy

`examples/workloads/template/` is a runnable skeleton with the same shape and a text preview,
so nothing outside Python is needed to try it. Copy it and replace the marked parts:

```sh
cp -r examples/workloads/template .hmz/flows/my_workload
```

Then rename the flow id in `hmz.toml`, the flow function and the strings, and replace `render`,
`preview_of` and `check` with your renderer, preview generator and checks. Keep the brief,
review loop, manifest and artifact layout.

## Checklist

- `maker` and `reviewer` are separate roles; the reviewer gets previews and returns a typed
  verdict.
- Inputs are validated and `inputs/brief.json` is registered before spending.
- Previews use a type the web interface shows inline, or are registered as plain text.
- The reviewer loop is capped by `Params`; a rejected run registers no deliverables.
- `report/manifest.json` is written and registered in every outcome.
- The flow is resumable with `ctx.state` markers after each stage.
- Tests use scripted or stand-in agents and assert on the return value and the registered names.
