"""Claude Code, as Humanize's own harness driver: :mod:`.claude_driver` and the modules it is.

The driver is :class:`~hmz.harnessdrivers.builtin.claude.claude_driver.ClaudeDriver`, which
`hmz.toml` names. The rest is what it is made of: the agent and its session
(:mod:`.claude_agent`), the session's layers (:mod:`.claude_launch`, :mod:`.claude_accounting`,
:mod:`.claude_reading`), how a process is billed (:mod:`.claude_billing`), the settings layers it
reads (:mod:`.claude_settings`), what Claude writes down (:mod:`.claude_records`), the profile
(:mod:`.claude_profile`), the model listing (:mod:`.claude_models`) and the transcript reader
(:mod:`.claude_traces`).
"""
