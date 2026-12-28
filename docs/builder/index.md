---
title: Builder Guide
description: Find the page for the part of a flow you are writing in Python.
---

# Builder Guide

Write flows in Python with this guide. Humanize is the infrastructure a flow runs on, and ships no flow of its own. A flow is an `async def` function decorated with `@flow` that runs agents in environments, can ask the person, and can call other flows. If you are new to flows, start with [Write your first flow](../tutorials/first-flow.md).

![A flow is a Python function that drives agents, environments, the person and other flows](/diagrams/builder-index-1.svg)

## A flow

- [Anatomy of a flow](flow.md): use `@flow`, define arguments, store flows, and run them.
- [Agent roles](agents.md): declare agents, compare harnesses, and scope an agent to one job.
- [Sessions and turns](turns.md): start a session, run and steer a turn, read its output, and handle errors.
- [Loops](loops.md): loop in Python with fresh or persistent sessions, and decide when to stop.
- [Params](params.md): declare typed parameters that render as a form in the app and `-p` flags on the CLI.
- [Context, errors and cleanup](context.md): read `ctx`, catch errors, and clean up when a run stops.
- [Budgets in a flow](budgets.md): read the epic budget, set call or turn budgets, and stop cleanly.
- [Workload flows](workloads.md): agree on roles, inputs, deliverables, previews, budgets, stages, acceptance and recovery for flows that produce files.

## What you can ask an agent

- [Goals](goals.md): give the agent a goal and let it decide when it is done.
- [Typed answers](shapes.md): request structured answers with validation and retries.
- [Hooks](hooks.md): handle turn events like permission requests and agent questions.
- [Tools the agent can call](tools.md): expose flow functions as tools or add commands to `PATH`.
- [Skills and permissions](skills.md): attach skills and control what each role can read, write, and reach.

## People

- [The person as an agent](outworlder.md): ask the person a question, show context, or stand in for them.
- [Faces](faces.md): render a question on a custom page.

## Composing

- [Concurrent turns](async.md): run turns and calls in parallel and gather their results.
- [Call another flow](calling-flows.md): load a flow by reference and run it with its own budget.
- [Branch a conversation](branching.md): fork a session to try alternatives from one point.
- [Resumable flows](resumable.md): save state so a flow resumes where it stopped.

## Environments

- [Environment roles](environments.md): declare environments, run commands, and read and write files.
- [Worktrees, clones and scratch](worktrees.md): isolate an agent in a worktree, clone, or scratch directory, and take snapshots.
- [Machines and moving sessions](machines.md): specify machine requirements and move sessions between environments.
- [Pools](pools.md): acquire environments as the flow goes, each a machine of its own, under caps.
- [Env drivers](env-drivers.md): write the kind of machine environments are brought up on.
- [Harness drivers](harness-drivers.md): drive a coding agent CLI of your own.

## Ship it

- [Test a flow](testing.md): test what a flow decides without an agent, then run the whole of it under a tight budget.
- [Publish and version a flow](publishing.md): add a manifest, cut releases, and list the flow in a flowverse.
- [The Python SDK](sdk.md): start and track runs from your own Python code.

## Next

- [Tutorials](../tutorials/index.md): follow a complete job from nothing to a finished result.
- [Flow API](../reference/flows.md): look up every public name of `hmz.flows`.
- [User Guide](../user/index.md): learn how to run and manage flows in Humanize.
