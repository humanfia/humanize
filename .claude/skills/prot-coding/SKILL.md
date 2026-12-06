---
name: prot-coding
description: Enforce Protocol Coding (prot coding) — strict black-box development governed solely by standard-compliant interface protocols and an outbound effect manifest under `prot/`. Use for ALL design, implementation, refactoring, and verification tasks.
---

# Protocol Coding (`prot coding`)

## 1. Core Axioms
1. **`prot/` as Sole Truth:** The `prot/` directory (at repo root or module root) is the single source of truth. It defines ONLY two orthogonal boundaries: **Inbound** (standard-compliant interface specifications) and **Outbound** (`prot/effects.yaml`).
2. **Black-Box Interior:** Everything outside `prot/`—internal architecture, module layout, algorithms, data structures, and refactoring—is 100% unconstrained and at your discretion.
3. **Strict Standard Enforcement:** Every requirement in `prot/` is binding (RFC 2119). Undocumented interface behavior is a bug; unwhitelisted external effects are boundary violations.

## 2. Canonical `prot/` Structure & Interface Standards
Every Inbound interface MUST be written in the mainstream industry standard for its category—NEVER ad-hoc prose.

| Surface | Mandatory Standard | Canonical Path in `prot/` |
| :--- | :--- | :--- |
| **CLI** | POSIX `man` page (`roff`/`mdoc` or `scdoc`) with strict sections: `NAME`, `SYNOPSIS`, `DESCRIPTION`, `OPTIONS`, `EXIT STATUS`, `ENVIRONMENT`, `FILES`, `EXAMPLES` | `prot/<cmd>.1` (or `.1.scd`) |
| **HTTP / REST API** | OpenAPI 3.1+ | `prot/openapi.yaml` |
| **Event / Stream / Pub-Sub** | AsyncAPI 3.0+ | `prot/asyncapi.yaml` |
| **JSON-RPC** | OpenRPC 1.3+ | `prot/openrpc.yaml` (or `.json`) |
| **gRPC / Binary RPC** | Protocol Buffers (`proto3`) | `prot/*.proto` |
| **GraphQL** | GraphQL SDL | `prot/schema.graphql` |
| **SDK / Library** | Language-native canonical interface spec + standard doc comments (`.d.ts` for TS/JS, `.pyi` for Python, `.h` + Doxygen for C/C++, `*.wit` for Wasm, public trait/interface definitions for Rust/Go/C#/Java) | `prot/sdk/<name>.<ext>` |
| **External Persistent Data** | JSON Schema / SQL DDL / Protobuf (required ONLY if read by external tools or persisted across versions) | `prot/schemas/*` |
| **Outbound Side Effects** | Effect Manifest YAML (Mandatory for every unit) | `prot/effects.yaml` |

## 3. Inbound Protocol Rules
- **Exact Fidelity:** Signatures, CLI flags, schemas, return payloads, exit codes, and error structures MUST match the standard specs in `prot/` verbatim.
- **Zero Undocumented Surface:** You MUST NOT add unrequested flags, hidden endpoints, implicit fallbacks, or "helpful" extra behaviors absent from `prot/`.
- **Invariants & Errors:** All declared invariants (idempotency, concurrency, ordering, resource bounds) and error contracts MUST be upheld. Do NOT leak internal stack traces unless explicitly permitted by the spec.
- **Machine-Validatable First:** Whenever a spec format supports schema validation (OpenAPI, AsyncAPI, OpenRPC, JSON Schema, Protobuf, type stubs), the spec MUST pass its standard validator cleanly.

## 4. Outbound Effects Rules (`prot/effects.yaml` — Default-Deny)
All external interactions are **FORBIDDEN BY DEFAULT**. Code may ONLY touch resources explicitly whitelisted in `prot/effects.yaml` across six surfaces:
1. **Filesystem:** Exact paths/globs and modes (`read`, `write`, `create`, `delete`). Temp files outside whitelisted paths are forbidden unless `tmpdir` is explicitly allowed.
2. **Network:** Exact protocols, hosts/domains, ports, and direction (`outbound` / `listen`).
3. **Environment:** Exact env var names (`read` / `write`). Reading unlisted env vars (including implicit proxy/config vars) is forbidden.
4. **Subprocesses & IPC:** Exact executables/commands, signals, or sockets permitted.
5. **System & Non-Determinism:** Explicit allowance for clock, randomness, or hardware access when contractually relevant.
6. **Observability:** Explicit channels for logs, metrics, or traces. NEVER write debug logs to `stdout` if `stdout` is an Inbound data interface.

### Canonical `prot/effects.yaml` Schema
Unused surfaces MUST be explicitly set to `[]` or `false` (never omitted):

```yaml
version: 1
unit: <unit-name>

filesystem:
  read: []      # e.g., ["./config/*.toml"]
  write: []     # e.g., ["./output/report.json"]
  create: []
  delete: []
  tmpdir: false

network:
  outbound: []  # e.g., ["https://api.example.com:443/v1/*"]
  listen: []    # e.g., ["tcp://127.0.0.1:8080"]

env:
  read: []      # e.g., ["LOG_LEVEL"]
  write: []

subprocess:
  exec: []      # e.g., ["git"]
  ipc: []       # e.g., ["unix:///tmp/app.sock"]

system:
  clock: false
  random: false
  hardware: []

observability:
  stdout: false # true ONLY if stdout is used for logs, not data
  stderr: true  # e.g., structured logs / error messages
  endpoints: [] # e.g., ["http://localhost:4318/v1/traces"]
```

## 5. Execution Protocol

Follow this exact sequence for every task:
1. **Load & Validate `prot/`:** Read all relevant Inbound specs and `prot/effects.yaml`.
   - If `prot/` or `prot/effects.yaml` does not exist: **STOP.** Draft the standard-compliant Inbound spec(s) and `prot/effects.yaml`, and wait for user approval before writing implementation code.
2. **Boundary Feasibility Check:** Verify that the task can be completed strictly within `prot/`.
   - **Stop on Breach:** If fulfilling the task requires altering any Inbound spec, adding undocumented behavior, or touching an unwhitelisted external resource, **STOP IMMEDIATELY.** Do NOT improvise workarounds or silently expand scope. Report the exact conflict and propose a diff to `prot/` for user approval.
3. **Black-Box Implementation:** Implement or refactor freely inside the boundary. Never leak internal implementation details into `prot/`.
4. **Black-Box & Protocol Verification:**
   - Validate Inbound compliance exclusively through the public interface and standard schema/contract validators.
   - Audit all code paths and introduced third-party dependencies for zero out-of-scope Outbound effects.
   - Prefer black-box acceptance tests derived directly from `prot/` over white-box tests coupled to internal structure.

## 6. Hard Prohibitions

- NEVER modify any file in `prot/` without explicit user approval.
- NEVER weaken or alter `prot/` to fit buggy or convenient implementation behavior.
- NEVER write ad-hoc Markdown prose where a formal standard in Section 2 applies.
- NEVER introduce a dependency that performs unwhitelisted Outbound effects (e.g., telemetry, auto-update checks, reading global config files).
