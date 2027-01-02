"""A skeleton workload flow: copy to .hmz/flows/<id> and replace the marked steps.

The skeleton produces a text deliverable so it runs with no external tool. Swap the renderer
for your tool (Blender, FFmpeg, ComfyUI, a compiler) and keep the same shape: validate inputs,
render, review, register only accepted deliverables, write the manifest.
"""

import hashlib
import json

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
    """The maker produces the artifact; the reviewer approves or asks for a change."""

    maker: Agent
    reviewer: Agent


class Workspace(LocalEnv, FilesEnvMixin):
    """Where the flow keeps its work, preview and deliverables."""


class Envs(EnvCollection):
    """The workspace the flow works in."""

    workspace: Workspace


class Params(FlowParams):
    """Settings for the workload; add the ones your renderer takes."""

    # Replace with the settings your renderer takes (resolution, duration, samples...).
    rounds: int = Field(3, ge=1, le=5)


def render(draft: str) -> bytes:
    """Replace with the real artifact and preview production."""
    return f"# Output\n\n{draft}\n".encode()


def preview_of(artifact: bytes) -> bytes:
    """Replace with a small preview a browser can show (PNG, JPEG, WebP or plain text)."""
    return artifact


def check(artifact: bytes, preview: bytes) -> list[str]:
    """Replace with checks for your format; return what is wrong, empty if nothing is."""
    problems: list[str] = []
    if not artifact.strip():
        problems.append("the output is empty")
    if not preview.strip():
        problems.append("the preview is empty")
    return problems


@flow(agents=Agents, envs=Envs, params=Params, resumable=True)
async def my_workload(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> str:
    """Run one workload: generate, review, accept and register its files."""
    state, workspace = ctx.state, envs["workspace"]
    if state is None:
        raise FlowRuntimeError("my_workload is resumable and needs ctx.state")
    if "brief" not in state:
        brief = json.dumps({"flow": "my_workload", "task": task}).encode()
        await workspace.write("work/brief.json", brief)
        ctx.artifacts.add("inputs/brief.json", brief)
        state["brief"] = True
    if "packaged" not in state:
        if "draft" not in state:
            maker = await agents["maker"].spawn()
            draft = await agents["maker"].run(
                f"Prepare the workload for this task: {task}", session=maker
            )
            state["draft"] = draft.strip() or task
            state["session"] = maker
            state["round"] = 0
            state["approved"] = False
            state["notes"] = ""
        draft = str(state["draft"])
        artifact = render(draft)
        preview = preview_of(artifact)
        problems = check(artifact, preview)
        while state["round"] < params.rounds and not problems and not state["approved"]:
            review = await agents["reviewer"].run(
                f"Review the preview. Approve it or say what to change.\nTask: {task}\n"
                f"Problems: {problems or 'none'}",
                session=await agents["reviewer"].spawn(),
                output_schema=Review,
            )
            state["round"] = state["round"] + 1
            state["approved"] = review.approved
            state["notes"] = review.notes
            if review.approved:
                break
            draft = await agents["maker"].run(
                f"Revise it. The reviewer said: {review.notes}\nTask: {task}",
                session=state["session"],
            )
            state["draft"] = draft.strip() or draft
            draft = str(state["draft"])
            artifact = render(draft)
            preview = preview_of(artifact)
            problems = check(artifact, preview)
        accepted = bool(state["approved"]) and not problems
        state["accepted"] = accepted
        files = [("preview/output.txt", preview)]
        if accepted:
            files.append(("deliverables/output.txt", artifact))
        manifest = json.dumps(
            {
                "flow": "my_workload",
                "task": task,
                "stages": ["brief", "generate", "review", "package"],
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
        for name, data in files:
            await workspace.write(f"work/{name}", data)
        await workspace.write("report/manifest.json", manifest)
        for name, data in files:
            ctx.artifacts.add(name, data)
        ctx.artifacts.add("report/manifest.json", manifest)
        state["packaged"] = True
    return "shipped" if state["accepted"] else "rejected"
