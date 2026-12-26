---
title: Tutorials
description: Pick a tutorial and follow it from nothing to a finished result.
---

# Tutorials

Each tutorial walks through one job from start to finish. Follow the steps in order to see the expected output at each stage. If you are new, start with the first tutorial in any list.

## Using Humanize

Run agents with Humanize Desktop, the browser page, the terminal or the command line.

- [Finish your first task in Humanize Desktop](first-task-desktop.md): install the app, add an account, chat and run a flow on a small task with a budget.
- [Finish your first task in the terminal](first-task-terminal.md): install the CLI, open the terminal interface, install a flow, give it a task and read the output.
- [Use Humanize from a browser and your phone](browser-and-phone.md): open the page with `hmz web`, reach it from your phone and add a second machine with its secret.
- [Leave a long task running overnight](overnight-run.md): set a time and cost budget, leave the task running and review what it did.
- [Run two coding agents with a fallback](two-agents-with-fallback.md): set up two coding agents and build a virtual nous that falls back from one to the other.
- [Run the work on a server or in a container](work-on-a-server.md): point a chat or an epic at an SSH host or a Docker container.
- [Run a flow every night in CI](nightly-in-ci.md): run `hmz run` in GitHub Actions and save the epic as an artifact.
- [Read back, export and share a run](read-back-a-run.md): open a finished epic, read its trace and usage, export it and back it up.

## Building flows

Write flows in Python.

- [Write your first flow](first-flow.md): write a flow and its `hmz.toml` with one agent and a loop, then run it from the command line and the app.
- [Build an actor–reviewer loop under test](review-loop.md): combine two roles and a typed verdict, testing the loop first, with no agent.
- [Build a flow that asks you](ask-the-person.md): ask a question with a form, answer it in the app and the terminal, and stand in for the person in tests.
- [Fan out agents across git worktrees](parallel-worktrees.md): run agents in parallel in separate worktrees and keep the best one.
- [Publish a flow to a flowverse](publish-a-flow.md): add a manifest, cut a release and install the flow from a flowverse.
- [Drive Humanize from Python](drive-from-python.md): start a flow from a script, follow its events and answer its questions.

## Extending Humanize

Plug your own pieces into Humanize.

- [Plug in your own env driver](custom-env-driver.md): write a driver that gives each environment a fresh directory, check a runtime of it and run a flow there.
- [Plug in your own coding agent CLI](custom-harness-driver.md): write a harness driver for a CLI Humanize does not know, put it in a project and run a flow through it.
- [Write a client in another language](custom-client.md): speak to the daemon over `hmz daemon connect --stdio` from a Node script with no dependencies.

## Next

- [User Guide](../user/index.md): one feature per page on using Humanize.
- [Builder Guide](../builder/index.md): one feature per page on writing flows.
- [Reference](../reference/index.md): every command, key and setting.
- [Maintainer Guide](../maintainer/index.md): working on Humanize itself.
