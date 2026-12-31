# AGENTS.md

## Conventions

- ALL design, implementation, and verification tasks MUST load and strictly enforce the `protocol-coding` skill against `protocol/` (Inbound interface specs, `protocol/behavior.md`, and `protocol/effects.yaml`); validate `protocol/` before coding, write black-box failing tests from `protocol/` first, and treat any undeclared interface behavior, unwhitelisted effect, or unapproved `protocol/` edit as a hard failure.
- `protocol/` holds the outward interface of each module and the boundary of its side effects, and nothing else. A clause of `behavior.md` is written only for a promise that the other side of that interface relies on and that no schema, man page, stub or `effects.yaml` can say. Mechanisms, timings, retries, orders of clean-up and mended faults belong to the code and its ordinary tests; they need no clause and no approval.
- MUST adhere to [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/).
- MUST adhere to [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html).
- MUST adhere to the minimal spec of [Standard Readme](https://raw.githubusercontent.com/RichardLitt/standard-readme/refs/heads/main/spec.md) for `README.md`.
