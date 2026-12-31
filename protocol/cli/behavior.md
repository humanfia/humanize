# Behavior Specification: cli

## Purpose

Provide the `hmz` command-line interface that `protocol/cli/hmz*.1.scd` documents, over the daemon of this machine or of another.

## Out of Scope

- `OOS-001`: Accepting undocumented CLI flags, subcommands, or implicit fallback arguments absent from `protocol/cli/hmz*.1.scd`.
- `OOS-002`: Writing diagnostic logs to standard output when standard output carries command data or JSON payloads.
- `OOS-003`: Embedding daemon orchestration logic that bypasses the daemon JSON-RPC contract.

## Requirements

There are none beyond what the files beside this one state and what `protocol/sdk/behavior.md` promises.
