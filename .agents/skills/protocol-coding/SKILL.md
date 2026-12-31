---
name: protocol-coding
description: Enforce Protocol Coding — strict black-box Spec Coding governed solely by machine-validatable Inbound interface protocols, EARS/BDD Behavioral contracts (`protocol/behavior.md`), and a default-deny Outbound effect manifest (`protocol/effects.yaml`) under `protocol/`. Use for ALL design, implementation, refactoring, and verification tasks.
---

# Protocol Coding — Strict Black-Box Spec Coding

## 1. Core Axioms
1. **`protocol/` as Sole Truth:** The `protocol/` directory (at repo root or module root) is the single live source of truth (spec-anchored). It governs ONLY the external boundary across three orthogonal planes:
   - **Inbound Shape (`protocol/*`):** Industry-standard, machine-validatable interface contracts.
   - **Behavioral Contract (`protocol/behavior.md`):** Strict EARS requirements, `GIVEN/WHEN/THEN` scenarios, universal invariants, and explicit `Out of Scope` boundaries.
   - **Outbound Effects (`protocol/effects.yaml`):** Default-deny side-effect whitelist validated by JSON Schema.
2. **Black-Box Interior:** Everything outside `protocol/`—internal architecture, module layout, algorithms, data structures, and refactoring—is 100% unconstrained. NEVER write internal design docs (`design.md`, class diagrams, file layouts) into `protocol/`.
3. **Machine-Enforced Discipline:** Every requirement in `protocol/` is binding (RFC 2119). Specs are validated before coding, tests are written black-box from `protocol/` before implementation, and undocumented behavior or unwhitelisted effects are hard failures.

## 2. Canonical `protocol/` Structure & Standards
Every external surface MUST use the mainstream industry standard for its category—NEVER ad-hoc prose.

| Plane / Surface | Mandatory Standard | Canonical Path in `protocol/` |
| :--- | :--- | :--- |
| **CLI** | POSIX `man` page (`roff`/`mdoc` or `scdoc`) with strict sections: `NAME`, `SYNOPSIS`, `DESCRIPTION`, `OPTIONS`, `EXIT STATUS`, `ENVIRONMENT`, `FILES`, `EXAMPLES` | `protocol/<cmd>.1` (or `.1.scd`) |
| **HTTP / REST API** | OpenAPI 3.1+ | `protocol/openapi.yaml` |
| **Event / Stream / Pub-Sub** | AsyncAPI 3.0+ | `protocol/asyncapi.yaml` |
| **JSON-RPC** | OpenRPC 1.3+ | `protocol/openrpc.yaml` (or `.json`) |
| **gRPC / Binary RPC** | Protocol Buffers (`proto3`) | `protocol/*.proto` |
| **GraphQL** | GraphQL SDL | `protocol/schema.graphql` |
| **SDK / Library** | Language-native interface stubs + doc comments (`.d.ts`, `.pyi`, `.h`, `*.wit`, public traits/interfaces) | `protocol/sdk/<name>.<ext>` |
| **External Persistent Data** | JSON Schema / SQL DDL / Protobuf (ONLY if externally read or persisted across versions) | `protocol/schemas/*` |
| **Behavioral Semantics** | EARS + RFC 2119 + `GIVEN/WHEN/THEN` + Invariants + Out of Scope (Mandatory) | `protocol/behavior.md` |
| **Outbound Side Effects** | Default-Deny Effect Manifest YAML conforming to `schemas/effects.schema.json` bundled with this skill (Mandatory) | `protocol/effects.yaml` |
| **Spec Change Proposal** | Structured Delta (`ADDED`/`MODIFIED`/`REMOVED`/`RENAMED` + Compatibility) (Transient) | `protocol/changes/<change-id>/delta.md` |

## 3. Inbound Protocol Rules
- **Exact Fidelity:** Signatures, CLI flags, schemas, return payloads, exit codes, and error structures MUST match Inbound specs in `protocol/` verbatim.
- **Zero Undocumented Surface:** You MUST NOT add unrequested flags, hidden endpoints, extra JSON fields, implicit fallbacks, or "helpful" behaviors absent from `protocol/`.
- **Machine-Validatable First:** Whenever an Inbound format supports schema validation (OpenAPI, AsyncAPI, OpenRPC, JSON Schema, Protobuf, type stubs), the spec MUST pass its standard validator cleanly.

## 4. Behavioral Specification Rules (`protocol/behavior.md`)
`protocol/behavior.md` holds a clause only for a promise that the other side of the interface relies on and that no schema, man page, stub or `effects.yaml` can say. Where one of those can say it, it is said there, in half a sentence, and gets no clause.

- **Not a clause:** mechanisms, timings, retries, orders of clean-up, mended faults, names of files nobody else reads. They belong to the code and its ordinary tests, and need no approval. A longer description in a schema is no place for them either.
- **Not a clause:** that a program is what its interface files say, or keeps to `effects.yaml`. Those files bind by themselves.
- **No clause at all** is what a unit has whose interface files say everything. `## Requirements` then says so in a sentence.
- **Ids stay.** A clause keeps its id for good, and the id of a clause that was removed is never given to another: `git log -S<id> -- protocol` says whether one was ever taken.

### Required Sections
1. `## Purpose`: Concise external responsibility (zero internal architecture references).
2. `## Out of Scope`: At least one explicit `- `OOS-001`: ...` entry stating what the unit MUST NOT do.
3. `## Requirements`: Atomic behavioral rules (`### Requirement: REQ-<DOMAIN>-<NNN> <Title>`), or a sentence that there are none.
4. `## Invariants`: Universal properties (`### Invariant: INV-<DOMAIN>-<NNN> <Title>`), where there are any.

### Strict EARS + RFC 2119 Grammar
Every requirement and invariant normative statement MUST:
- Use an RFC 2119 hard keyword (`SHALL` / `SHALL NOT` / `MUST` / `MUST NOT`; avoid vague `SHOULD`/`MAY`).
- Match one of the 5 **EARS** patterns:
  - **Ubiquitous:** `The <unit> SHALL <response>.`, without `The` for Humanize and for a program called by its name in backticks.
  - **Event-driven:** `WHEN <trigger>, the <unit> SHALL <response>.`
  - **State-driven:** `WHILE <state>, the <unit> SHALL <response>.`
  - **Unwanted behavior:** `IF <condition>, THEN the <unit> SHALL <response>.`
  - **Optional feature:** `WHERE <feature>, the <unit> SHALL <response>.`
- State **one atomic observable behavior** in one sentence of about 200 characters at most.
- Contain **zero ambiguous/unverifiable terms** (`gracefully`, `properly`, `fast`, `efficiently`, `user-friendly`, `etc.`, `and/or`, `TBD`, `TODO`).

### Mandatory Scenarios (`GIVEN / WHEN / THEN`)
- Every `### Requirement:` MUST have at least one `#### Scenario: <Title>` (exact 4 `#`s).
- Every Scenario MUST include at least one `- **WHEN**` (and optional `- **GIVEN**`) step and at least one `- **THEN**` verifiable outcome (`- **AND**` for additional clauses).
- One scenario is enough for a clause, and two are the most. Other cases are ordinary tests.

### Formal Invariants & PBT Binding
Every `### Invariant: INV-<DOMAIN>-<NNN> <Title>` MUST declare:
- `- **Category:**` one of `format`, `boundary`, `idempotency`, `integrity`, `ordering`, `security`, `determinism`.
- `- **Verification:**` one of `pbt` (Property-Based Testing across randomized inputs), `contract` (schema/contract validator), or `formal` (model/SMT check).

## 5. Outbound Effects Rules (`protocol/effects.yaml` — Default-Deny)
All external interactions are **FORBIDDEN BY DEFAULT**. Code may ONLY touch resources explicitly whitelisted in `protocol/effects.yaml` across six surfaces (validated against this skill's bundled `schemas/effects.schema.json`):
1. **Filesystem (`read`, `write`, `create`, `delete`, `tmpdir`):** Exact paths/globs and modes. No temp files unless `tmpdir: true`.
2. **Network (`outbound`, `listen`):** Explicit URI schemes, hosts, ports, and paths (e.g., `https://api.example.com:443/v1/*`, `tcp://127.0.0.1:8080`).
3. **Environment (`read`, `write`):** Exact uppercase env var names (`^[A-Z_][A-Z0-9_]*$`). Implicit config/proxy env reads are forbidden.
4. **Subprocesses & IPC (`exec`, `ipc`):** Exact executables and URI-schemed sockets/pipes (e.g., `unix:///tmp/app.sock`).
5. **System & Non-Determinism (`clock`, `random`, `hardware`):** Explicit opt-in for wall-clock time, randomness, or hardware access.
6. **Observability (`stdout`, `stderr`, `endpoints`):** Explicit logging/telemetry sinks. NEVER set `stdout: true` for logs if `stdout` is an Inbound data interface.

Unused surfaces MUST be explicitly `[]` or `false`—never omitted. Unknown keys are forbidden.

## 6. Spec Evolution Governance (Clarify Gate & Delta Protocol)

### Clarify & Ambiguity Gate (Before Drafting or Changing `protocol/`)
Before writing initial specs or proposing a Delta, explicitly resolve ambiguities across:
1. Exact error responses, status/exit codes, and state-preservation guarantees on failure.
2. Input limits, bounds, ordering, idempotency, and determinism expectations.
3. Explicit `Out of Scope` exclusions (`OOS-NNN`).
4. Minimal required Outbound effects in `protocol/effects.yaml`.

If user intent leaves any of these ambiguous, **STOP and ask clarifying questions** rather than guessing.

### Delta Protocol (`protocol/changes/<change-id>/delta.md`)
NEVER edit existing `protocol/` specs directly without approval. Propose every contract change via `protocol/changes/<change-id>/delta.md` containing:
1. `## Compatibility`: `- **Level:**` (`non-breaking` | `additive` | `breaking`) and `- **Migration:**` (mandatory non-empty caller guidance when `breaking`).
2. `## Inbound Contract Diff` and `## Outbound Effects Diff`.
3. Structured delta sections (include only what changes; none where no clause does):
   - `## ADDED Requirements` / `## ADDED Invariants` (new unique IDs)
   - `## MODIFIED Requirements` / `## MODIFIED Invariants` (existing IDs with FULL updated text & scenarios)
   - `## REMOVED Requirements` / `## REMOVED Invariants` (existing IDs with `- **Reason:**` and migration)
   - `## RENAMED Requirements` (`- **FROM:**` / `- **TO:**` pairs keeping the same ID)

After user approval and passing verification, apply the delta to `protocol/` and delete `protocol/changes/<change-id>/` so `protocol/` remains the single clean live truth.

## 7. Five-Gate Execution Protocol

Execute these 5 gates in strict order for every task:

1. **Gate 1 — Load, Clarify & Validate `protocol/`:**
   - Read all Inbound specs, `protocol/behavior.md`, and `protocol/effects.yaml`.
   - If `protocol/` is missing or incomplete: run the **Clarify Gate**, draft all required `protocol/` files, run this skill's bundled validator (`python3 <skill-dir>/scripts/protocol_validate.py protocol/`), and **STOP** for explicit user approval before writing implementation code.
   - Run the bundled validator (`python3 <skill-dir>/scripts/protocol_validate.py protocol/`) and Inbound schema validators. Exit code MUST be `0`.

2. **Gate 2 — Boundary Feasibility & Delta Gate:**
   - Verify the task can be satisfied strictly within `protocol/`.
   - **Not a breach:** What changes inside a unit, and no Inbound contract, effect or promise of a clause with it, needs neither a stop nor a delta.
   - **Stop on Breach:** If fulfilling the task requires changing an Inbound contract, making, changing or dropping a promise that a clause holds or would have to hold, or touching an unwhitelisted external resource, **STOP IMMEDIATELY.** Write `protocol/changes/<change-id>/delta.md`, validate it (`python3 <skill-dir>/scripts/protocol_validate.py protocol/ --delta ...`), and wait for explicit user approval.

3. **Gate 3 — Failing-Test-First Black-Box Gate (Information Hiding):**
   - **BEFORE writing or modifying implementation code**, author black-box acceptance tests derived **solely from `protocol/`** (never mirror internal implementation structure):
     - Tag each test of a clause with the exact `REQ-*` ID(s) it verifies. Every clause has one; a test of anything else names no ID.
     - For every `INV-*` marked `Verification: pbt`, write a Property-Based Test exercising randomized bounded inputs (target ≥ 100 trials per property) tagged with `INV-*`.
   - Run the newly added/updated black-box tests and confirm they **fail** for the expected missing/changed behavior before implementing.

4. **Gate 4 — Black-Box Implementation & Outbound Audit:**
   - Implement or refactor freely inside the black-box interior to satisfy all tests and contracts.
   - Audit all written code paths and newly introduced third-party dependencies to confirm zero unwhitelisted Outbound effects (no hidden telemetry, update checks, env lookups, or temp files).

5. **Gate 5 — Verification, Traceability & Reverse-Gap Gate:**
   - Run Inbound contract validators (OpenAPI, Protobuf, man, typecheck, etc.).
   - Run `python3 <skill-dir>/scripts/protocol_validate.py protocol/ --tests <blackbox-tests-dir>` and require **100% `REQ-*` / `INV-*` traceability** and **0 orphan trace tags**.
   - Run the full black-box acceptance + PBT test suite and require 100% pass.
   - Run a **Reverse-Gap Check**: confirm no public endpoint, CLI flag, output field, or effect exists in code without a corresponding entry in `protocol/`.
   - Report concrete verification evidence (commands executed, pass/fail counts, and traceability coverage) when finishing.

## 8. Hard Prohibitions
- NEVER modify any file in `protocol/` without explicit user approval (and a validated `delta.md` for existing units).
- NEVER weaken `protocol/` or delete/relax black-box assertions to fit buggy implementation code.
- NEVER leak internal classes, file paths, or algorithms into `protocol/`.
- NEVER write implementation code before Gate 1 (valid `protocol/`) and Gate 3 (failing black-box tests from `protocol/`) pass.
- NEVER write ad-hoc prose where a formal standard in Section 2 or EARS/BDD syntax in Section 4 applies.
- NEVER introduce a dependency that performs unwhitelisted Outbound effects.
