---
title: Build a flow that asks you
description: Write a flow that stops to ask you a question, answer it in the app and in the terminal, give it a page of its own, test it and run it with nobody there.
---

# Build a flow that asks you

Build the `sign_off` flow. An agent does a task, then the flow shows you the diff and asks you to approve it or send it back. You answer in the app and the terminal, build a custom HTML page for the question, test the flow, and run it unattended.

![A question goes from the flow through Humanize to you, and your answer comes back checked](/diagrams/tutorials-ask-the-person-1.svg)

A flow treats you as a role with the `Outworlder` type. Each `run` call on it asks you one question and returns your answer.

## What you need

- Humanize installed with one signed-in coding agent. See [Finish your first task in Humanize Desktop](first-task-desktop.md) or [in the terminal](first-task-terminal.md).
- A git repository. This tutorial uses `~/shop`.
- Basic familiarity with flow files. See [Write your first flow](first-flow.md).
- `pytest` installed in the same Python environment as `hmz` (for step 5).

## 1. Write the flow

Create `.hmz/flows/sign_off/__init__.py` in your project:

```python
"""Sign-off: an agent does the task, and you approve what it did."""

from typing import Literal

from pydantic import BaseModel, Field

from hmz.flows import (
    Agent,
    AgentCollection,
    Diff,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    Markdown,
    Outworlder,
    ShellEnvMixin,
    flow,
)


class Review(BaseModel):
    verdict: Literal["approve", "request changes"] = Field(
        description="What to do with the change."
    )
    notes: str = Field("", description="What to change, if anything.")


class Agents(AgentCollection):
    coder: Agent
    reviewer: Outworlder


class Workspace(LocalEnv, ShellEnvMixin): ...


class Envs(EnvCollection):
    workspace: Workspace


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def sign_off(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """An agent does the task, and you approve what it did."""
    return await signed_off(
        task, agents["coder"], agents["reviewer"], envs["workspace"]
    )


async def signed_off(
    task: str, coder: Agent, reviewer: Outworlder, workspace: Workspace
) -> str:
    """Has the agent work until you approve what it did."""
    working = await coder.spawn()
    asking = await reviewer.spawn()
    said = await coder.run(task, session=working)
    while True:
        _, patch, _ = await workspace.exec(["git", "diff"])
        review = await reviewer.run(
            "Sign off this change?",
            session=asking,
            output_schema=Review,
            context=(Markdown(title="What the agent says", text=said), Diff(patch=patch)),
        )
        if review.verdict == "approve":
            return "approved"
        said = await coder.run(review.notes, session=working)
```

Then describe it in `.hmz/flows/sign_off/hmz.toml`, beside it. Use the `id` with the project prefix to run it as `@local/sign_off`.

```toml
format = "0"
type = "flow"
id = "sign_off"
name = "Sign off"

[entries.sign_off]
function = "__init__:sign_off"
```

The flow hands its roles to `signed_off`, a function of its own, which step 5 tests. Three parts define the question:

- `reviewer: Outworlder` declares your role. Humanize binds it automatically; you never pass it with `-a`.
- `output_schema=Review` turns `Review` into a form. `verdict` has no default, so it is required. `notes` has a default, so it is optional.
- `context` attaches data for you to read: here a `Markdown` note and a `Diff`. Other available blocks are `Code`, `Table`, `Image`, `Json`, and `Chart`.

## 2. Answer in the app

Open your project in Humanize Desktop.

1. Click **New epic**.
2. Under the message box, confirm **Folder** shows your project. Click **Flow** beside it and pick `@local/sign_off`.
3. In the **Flow setup** panel, under **Budget**, type `10` in **Time, min**.
4. In **Task**, type `Add a discount code to checkout`.
5. Click **Send**.

The agent runs, then the epic pauses. The sidebar marks it **Waiting**, and a question card appears above the message box.

![Humanize Desktop with the epic waiting: the question card shows the agent's note, the diff and the form](/shots/tutorials-ask-the-person-asked.svg)

The card displays the prompt, the context blocks, and the form. Click a context block's header to expand it. The send button reads `1 required left` until you pick a verdict.

Click **request changes**, type `add a test` under **Notes**, and click **Send answer**.

![The card is answered with request changes and a note, then the flow asks again with a new diff](/shots/tutorials-ask-the-person-answer.svg)

The agent receives your note, updates the code, and the flow asks again. Click **approve**, then **Send answer**. The epic finishes.

## 3. Answer in the terminal

Run `hmz tui` in your project. On the first run, set a budget: type `/flow @local/sign_off`, open `budget`, set `duration` to `10m`, and save (see [Finish your first task in the terminal](first-task-terminal.md)). Start the flow:

```text
/flow @local/sign_off Add a discount code to checkout
```

The question and its context appear in the transcript, ending with `Form of 2 fields · Enter opens it`.

1. Press <kbd>enter</kbd> on the empty prompt. The form opens at the bottom.
2. Press <kbd>1</kbd> to pick `approve`.
3. Press <kbd>tab</kbd> to select `Answer`, then press <kbd>enter</kbd>.

![The terminal shows the question and its diff, the form opens, approve is picked, and the flow is done](/shots/tutorials-ask-the-person-terminal.svg)

## 4. Give the question a face

A face is an HTML file bundled with your flow that replaces the default form in the app. Create `review.html` next to `__init__.py`:

```html
<!doctype html>
<meta charset="utf-8" />
<style>
  body { margin: 0; padding: 12px; font: 14px/1.5 var(--sans); color: var(--ink); }
  pre { font: 12px/1.5 var(--mono); border: 1px solid var(--line); padding: 8px;
        max-height: 220px; overflow: auto; }
  .add { color: var(--done); }
  .del { color: var(--fail); }
  textarea { width: 100%; box-sizing: border-box; }
  #error { color: var(--fail); }
</style>
<pre id="diff"></pre>
<label for="notes">Notes for the agent</label>
<textarea id="notes" rows="2"></textarea>
<p id="error" role="alert"></p>
<button data-verdict="approve">Approve</button>
<button data-verdict="request changes">Request changes</button>
<script>
  hmz.on("ask", ({ context, errors }) => {
    const diff = document.getElementById("diff");
    diff.replaceChildren();
    const patch = context.find((block) => block.kind === "diff")?.patch ?? "";
    for (const line of patch.split("\n")) {
      const row = document.createElement("div");
      row.textContent = line;
      row.className = line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
      diff.append(row);
    }
    document.getElementById("error").textContent = errors.map((e) => e.message).join("; ");
    hmz.resize(document.body.scrollHeight);
  });
  for (const button of document.querySelectorAll("[data-verdict]")) {
    button.onclick = async () => {
      const notes = document.getElementById("notes").value;
      const said = await hmz.submit({ verdict: button.dataset.verdict, notes });
      if (!said.ok) document.getElementById("error").textContent = said.errors[0].message;
    };
  }
</script>
```

`hmz.on("ask", …)` receives the question data. `hmz.submit(value)` sends your answer, which Humanize validates against `Review`.

In `__init__.py`, import `Face` from `hmz.flows` and pass it when spawning the reviewer session:

```python
    asking = await reviewer.spawn(face=Face.file("review.html", title="Review"))
```

Start a new epic as in step 2.

![The question card now shows the face: the diff in colour, a notes box, and Approve and Request changes buttons](/shots/tutorials-ask-the-person-face.svg)

Click **Plain form** on the card to switch back to the standard form. The terminal always uses the standard form.

## 5. Test it with a stand-in for you

`signed_off` calls a few methods of each role, so any object with those methods can take the role's place. Write one for the agent, one for you and one for the project. Nothing starts, and no token is spent. Create `tests/test_sign_off.py`:

```python
import asyncio

from sign_off import Review, signed_off


class Coder:
    """Stands in for the agent, and keeps every prompt."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def spawn(self) -> object:
        return object()

    async def run(self, prompt: str, *, session: object) -> str:
        self.prompts.append(prompt)
        return "done"


class You:
    """Stands in for you, and gives the next answer to each question."""

    away = False

    def __init__(self, *answers: Review) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    async def spawn(self, face: object = None) -> object:
        return object()

    async def run(self, prompt: str, **_: object) -> Review:
        self.asked.append(prompt)
        return self.answers.pop(0)


class Workspace:
    """Stands in for the project: every command prints nothing."""

    async def exec(self, argv: list[str]) -> tuple[int, str, str]:
        return 0, "", ""


def test_changes_then_approve() -> None:
    you = You(
        Review(verdict="request changes", notes="add a test"), Review(verdict="approve")
    )
    coder = Coder()

    result = asyncio.run(signed_off("add a discount code", coder, you, Workspace()))

    assert result == "approved"
    assert you.asked == ["Sign off this change?", "Sign off this change?"]
    assert coder.prompts == ["add a discount code", "add a test"]
```

Have pytest find your flows by name, in `pyproject.toml`:

```toml
[tool.pytest.ini_options]
pythonpath = [".hmz/flows"]
```

Run the test from the project root:

```sh
pytest -q tests/test_sign_off.py
```

![pytest reports one test passed](/shots/tutorials-ask-the-person-test.svg)

## 6. Run it with nobody there

When you run `hmz run`, nobody is present to answer. `run` returns immediately using the schema's defaults. Because `Review.verdict` has no default, the flow fails with `OutworlderAway`. The same applies in a live epic while you are marked away with `/afk` (see [Answer a flow's questions](../user/questions.md)).

Run the flow unattended:

```sh
hmz run -f @local/sign_off -a coder=claude/claude-haiku-4-5 -p budget.duration=10m "Add a discount code"
```

![hmz run running the agent, then ending with OutworlderAway: nobody is there to answer a Review](/shots/tutorials-ask-the-person-exec-away.svg)

Check `reviewer.away` before asking. In `__init__.py`, add two lines above `while True:`:

```python
    if reviewer.away:
        return "left for review"
```

Run the command again. The agent finishes its turn and the flow exits cleanly without asking.

![The same command now ends after the agent's turn, with no error](/shots/tutorials-ask-the-person-exec.svg)

::: tip
Alternatively, give every field in the schema a default so unattended runs use those defaults.
:::

## What you did

- Declared an `Outworlder` role and asked a question with a schema and context blocks.
- Answered the question in the desktop app and in the terminal.
- Built a custom HTML face in `review.html`.
- Tested what the flow decides with stand-ins for you, the agent and the project.
- Handled unattended runs when nobody is present.

## Next

- [The person as an agent](../builder/outworlder.md): text questions, `show()`, and standing in for the person.
- [Faces](../builder/faces.md): the full `window.hmz` bridge.
- [Answer a flow's questions](../user/questions.md): card and form controls, and going away.
- [Drive Humanize from Python](drive-from-python.md): answer questions from a script.
