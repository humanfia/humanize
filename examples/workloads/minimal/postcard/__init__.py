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
