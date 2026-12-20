# Behavior Specification: flow

## Purpose

Provide the public `hmz.flows` Python authoring API (`protocol/flow/sdk/hmz/**/*.pyi`) and flow reference manifest schema (`protocol/flow/schemas/ref.schema.json`) that user flows import to declare agents, steps, budgets, and outputs without performing side effects outside the declared contract.

## Out of Scope

- `OOS-001`: Exposing private or undocumented public symbols in `hmz.flows` absent from `protocol/flow/sdk/hmz/flows/__init__.pyi`.
- `OOS-002`: Performing filesystem, network, or subprocess side effects directly inside `hmz.flows` declarations (`protocol/flow/effects.yaml` permits none).
- `OOS-003`: Bundling first-party production flows inside Humanize; flows live in external repositories.

## Requirements

### Requirement: REQ-FLOW-001 Public stub parity for hmz.flows

The `hmz.flows` package SHALL expose every public symbol, class, function, and parameter signature declared in `protocol/flow/sdk/hmz/flows/__init__.pyi` with zero undeclared public exports.

#### Scenario: Verifying runtime exports against stubs
- **GIVEN** the installed `hmz.flows` package and `protocol/flow/sdk/hmz/flows/__init__.pyi`
- **WHEN** `mypy.stubtest hmz.flows` executes against `protocol/flow/sdk`
- **THEN** `stubtest` exits with status `0` and reports zero signature or symbol mismatches

### Requirement: REQ-FLOW-002 Flow reference manifest schema compliance

IF a `hmz.toml` flow reference manifest violates `protocol/flow/schemas/ref.schema.json`, THEN schema validation SHALL reject the manifest before execution.

#### Scenario: Rejecting an invalid ref manifest
- **GIVEN** a `hmz.toml` with `type = "ref"` missing required fields declared in `protocol/flow/schemas/ref.schema.json`
- **WHEN** the manifest is validated against `ref.schema.json`
- **THEN** validation fails with a schema error

## Invariants

### Invariant: INV-FLOW-001 Pure zero-effect library surface
- **Category:** `security`
- **Verification:** `contract`

The `hmz.flows` authoring library SHALL perform zero filesystem, network, environment, subprocess, or observability side effects on import or declaration.

### Invariant: INV-FLOW-002 PEP 420 namespace package purity
- **Category:** `integrity`
- **Verification:** `contract`

The `hmz` namespace package root SHALL remain an implicit PEP 420 namespace package with no `__file__` and no `__all__`.
