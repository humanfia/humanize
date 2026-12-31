"""How the hook settings Claude Code reads name what they start, which other CLIs read too."""

from __future__ import annotations

__all__ = ["CLAUDE_HOOK_HANDLER"]

#: Any handler of a hook event counts. HTTP hooks send requests from the CLI's machine,
#: and MCP tool, prompt and agent hooks run there too. Grok also reads HTTP hooks from
#: Claude settings, and Devin reads prompt hooks.
CLAUDE_HOOK_HANDLER = "hooks.*.*.hooks.*"
