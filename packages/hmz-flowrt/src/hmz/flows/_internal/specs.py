"""What a flow declares, as the daemon is told, and what a call of it is found by again."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic.errors import PydanticInvalidForJsonSchema
from pydantic.json_schema import GenerateJsonSchema

from .capabilities import machine_mixins_of, names_of
from .saying import permission_said

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from hmz.flows.defining import FlowParams

    from .flows import FlowImpl
    from .roles import AgentRole, EnvRole, PoolRole
    from .typed import AgentType

__all__ = ["agent_line", "digest", "root_of", "spec_of"]


class _Authored(GenerateJsonSchema):
    """A schema with the titles whoever wrote the model gave, and none made up from names."""

    def field_title_should_be_set(self, schema: Any) -> bool:
        del schema
        return False


def _params(model: type[FlowParams]) -> dict[str, Any]:
    try:
        return model.model_json_schema(schema_generator=_Authored)
    except PydanticInvalidForJsonSchema:
        # A field JSON Schema has no words for: the flow's own model checks it all the same.
        return {"type": "object"}


def root_of(flow: FlowImpl) -> str:
    """The directory of a flow's files, its skills among them, or "" for one that is a file."""
    if flow.home is not None:
        return str(flow.home.at)
    from .modules import owner

    held = owner(flow.globals.get("__name__"))
    if held is not None:
        return str(held.at)
    made = Path(flow.fn.__code__.co_filename)
    return str(made.parent) if made.name == "__init__.py" else ""


def _shown(flow: FlowImpl) -> tuple[str, str]:
    """What a flow is shown as, and the line it says: its `hmz.toml`'s, over `@flow`'s."""
    if flow.home is None:
        return flow.name, flow.description or ""
    manifest = flow.home.manifest
    said = manifest.entries[flow.ref.rpartition(":")[2]]
    own = manifest.description if len(manifest.entries) == 1 else ""
    return said.name or flow.name, said.description or own or flow.description or ""


def _agent(role: AgentRole) -> dict[str, Any]:
    asked = role.type
    tools: list[dict[str, Any]] = []
    for one in asked.tools:
        tool: dict[str, Any] = {"name": one.name, "about": one.about, "mode": one.mode}
        if one.mode == "mcp":
            tool["takes"] = one.schema()
        tools.append(tool)
    said: dict[str, Any] = {
        "name": role.name,
        "required": role.required,
        "multiple": role.container is not None,
        "outworlder": asked.outworlder,
        "capabilities": names_of(asked.capabilities),
        "permission": permission_said(asked.permission),
        "skills": list(asked.skills),
        "tools": tools,
    }
    if asked.harness is not None:
        said["harness"] = str(asked.harness)
    if asked.default_agent is not None:
        said["default_agent"] = asked.default_agent
    return said


def _env(role: EnvRole) -> dict[str, Any]:
    asked = role.type
    said: dict[str, Any] = {
        "name": role.name,
        "required": role.required,
        "local": asked.local,
        "capabilities": names_of(
            asked.capabilities | machine_mixins_of(asked.declared)
        ),
    }
    if asked.driver is not None:
        said["driver"] = str(asked.driver)
    if asked.amounts:
        said["amounts"] = dict(asked.amounts)
    if asked.image:
        said["image"] = asked.image
    if asked.default_env is not None:
        said["default_env"] = asked.default_env
    return said


def _pool(role: PoolRole) -> dict[str, Any]:
    said: dict[str, Any] = {
        "name": role.name,
        "required": role.required,
        "env": _env(role.env),
    }
    if role.most:
        said["max"] = dict(role.most)
    if role.total:
        said["total"] = dict(role.total)
    return said


def spec_of(flow: FlowImpl) -> dict[str, Any]:
    """A flow's `FlowSpec`.

    Raises:
      FlowDefinitionError: Something it declares is written wrong.
    """
    if flow.spec is None:
        roles = flow.roles()
        name, description = _shown(flow)
        said: dict[str, Any] = {
            "ref": flow.ref,
            "name": name,
            "description": description,
            "hidden": flow.hidden,
            "resumable": flow.resumable,
            "at": root_of(flow),
            "params": _params(flow.expected_params),
            "agents": [_agent(one) for one in roles.agents],
            "envs": [_env(one) for one in roles.envs],
            "pools": [_pool(one) for one in roles.pools],
        }
        if roles.flow_env is not None:
            said["flow_env"] = _env(roles.flow_env)
        if flow.home is not None and flow.home.files is not None:
            said["files"] = flow.home.files
        flow.spec = said
    return flow.spec


def agent_line(given: Mapping[str, Any], role: AgentType) -> str:
    """An agent as a digest names it: what it is, and what the role grants it.

    Args:
      given: Its `AgentHandle`.
      role: What the callee declares of whoever fills the role.
    """
    permission = json.dumps(
        {
            "preset": role.permission.preset,
            "network": role.permission.network,
            "granular": [[one.path, one.access] for one in role.permission.granular],
        },
        separators=(",", ":"),
    )
    return (
        f"{given['harness']}@{given['provider']}/{given['model']}:{given['effort']}"
        f"|{permission}|{','.join(role.skills)}"
    )


def digest(ref: str, task: str, lines: Iterable[str], params: FlowParams) -> str:
    """What one flow call was called with, as a key a resumed run finds it by."""
    said = "\0".join((ref, task, *lines)).encode(errors="surrogatepass")
    written = params.__pydantic_serializer__.to_json(params)
    return hashlib.blake2b(said + b"\0" + written, digest_size=16).hexdigest()
