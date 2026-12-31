#!/usr/bin/env python3
"""Strict machine validator for Protocol Coding (`protocol/`).

Zero external dependencies (Python 3.9+ stdlib; uses PyYAML if installed, with a
built-in strict YAML subset fallback for `protocol/effects.yaml`).

Validates:
  1. Canonical Inbound interface specs under `protocol/`
  2. Default-deny `protocol/effects.yaml` against `schemas/effects.schema.json` rules
  3. Strict `protocol/behavior.md` (EARS + RFC 2119 + GIVEN/WHEN/THEN + Invariants + Out of Scope)
  4. Delta change proposals (`--delta` or active `protocol/changes/*/delta.md`)
  5. Requirement & Invariant test traceability matrix (`--tests`)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml as _pyyaml  # type: ignore
except ImportError:
    _pyyaml = None


# ---------------------------------------------------------------------------
# Constants & Patterns
# ---------------------------------------------------------------------------

UNIT_RE = re.compile(r"^[a-z][a-z0-9._-]*$")
ENV_VAR_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
ENDPOINT_RE = re.compile(r"^[a-z][a-z0-9+.-]*://\S+$")

REQ_ID_RE = re.compile(r"^REQ-[A-Z0-9]+-\d{3}$")
INV_ID_RE = re.compile(r"^INV-[A-Z0-9]+-\d{3}$")
OOS_ID_RE = re.compile(r"^OOS-\d{3}$")
ANY_TRACE_ID_RE = re.compile(r"\b((?:REQ|INV)-[A-Z0-9]+-\d{3})\b")

REQ_HEADER_RE = re.compile(r"^###\s+Requirement:\s*(\S+)\s+(.+?)\s*$")
INV_HEADER_RE = re.compile(r"^###\s+Invariant:\s*(\S+)\s+(.+?)\s*$")
SCENARIO_HEADER_RE = re.compile(r"^####\s+Scenario:\s*(.+?)\s*$")
BAD_SCENARIO_HEADER_RE = re.compile(r"^(#{1,3}|#{5,6})\s+Scenario:\s*(.+?)\s*$")

NAMED_UNIT_RE = re.compile(r"(?:`[^`]+`|Humanize) (?:SHALL|MUST)\b")
#: What a section of a delta says that has nothing to say.
NOTHING = ("", "none", "none.", "no change", "no change.", "n/a", "none required", "none required.")
#: The sections of a `behavior.md`, and of a delta.
BEHAVIOR_SECTIONS = ("Purpose", "Out of Scope", "Requirements", "Invariants")
DELTA_OPS = (
    "ADDED Requirements",
    "MODIFIED Requirements",
    "REMOVED Requirements",
    "RENAMED Requirements",
    "ADDED Invariants",
    "MODIFIED Invariants",
    "REMOVED Invariants",
)
DELTA_SECTIONS = ("Inbound Contract Diff", "Outbound Effects Diff", *DELTA_OPS, "Compatibility")
NORMATIVE_RE = re.compile(r"\b(SHALL NOT|SHALL|MUST NOT|MUST)\b")
WEAK_KEYWORD_RE = re.compile(r"\b(SHOULD NOT|SHOULD|MAY)\b")
VAGUE_TERMS_RE = re.compile(
    r"\b("
    r"gracefully|properly|appropriately|as appropriate|user-friendly|"
    r"fast|quickly|efficiently|seamlessly|robustly|somehow|reasonably|"
    r"tbd|todo|fixme|and/or"
    r")\b|\betc\.",
    re.IGNORECASE,
)

STEP_GIVEN_RE = re.compile(r"^\s*[-*]\s+(?:\*\*)?GIVEN(?:\*\*)?\b")
STEP_WHEN_RE = re.compile(r"^\s*[-*]\s+(?:\*\*)?WHEN(?:\*\*)?\b")
STEP_THEN_RE = re.compile(r"^\s*[-*]\s+(?:\*\*)?THEN(?:\*\*)?\b")

INV_CATEGORY_RE = re.compile(r"^\s*[-*]\s+\*\*Category:\*\*\s+`?([a-z]+)`?\s*$")
INV_VERIFICATION_RE = re.compile(r"^\s*[-*]\s+\*\*Verification:\*\*\s+`?([a-z]+)`?\s*$")
COMPAT_LEVEL_RE = re.compile(r"^\s*[-*]\s+\*\*Level:\*\*\s+`?(non-breaking|additive|breaking)`?\s*$")
COMPAT_MIGRATION_RE = re.compile(r"^\s*[-*]\s+\*\*Migration:\*\*\s*(.+?)\s*$")
REMOVED_REASON_RE = re.compile(r"^\s*[-*]\s+\*\*Reason:\*\*\s*(.+?)\s*$")
RENAME_FROM_RE = re.compile(r"^\s*[-*]\s+\*\*FROM:\*\*\s+`?(REQ-[A-Z0-9]+-\d{3})`?\s+(.+?)\s*$")
RENAME_TO_RE = re.compile(r"^\s*[-*]\s+\*\*TO:\*\*\s+`?(REQ-[A-Z0-9]+-\d{3})`?\s+(.+?)\s*$")

VALID_INV_CATEGORIES = {
    "format",
    "boundary",
    "idempotency",
    "integrity",
    "ordering",
    "security",
    "determinism",
}
VALID_INV_VERIFICATIONS = {"pbt", "contract", "formal"}

MAN_REQUIRED_SECTIONS = [
    "NAME",
    "SYNOPSIS",
    "DESCRIPTION",
    "OPTIONS",
    "EXIT STATUS",
    "ENVIRONMENT",
    "FILES",
    "EXAMPLES",
]

EFFECTS_SCHEMA_SPEC: dict[str, dict[str, str]] = {
    "filesystem": {
        "read": "str_list",
        "write": "str_list",
        "create": "str_list",
        "delete": "str_list",
        "tmpdir": "bool",
    },
    "network": {
        "outbound": "endpoint_list",
        "listen": "endpoint_list",
    },
    "env": {
        "read": "env_list",
        "write": "env_list",
    },
    "subprocess": {
        "exec": "str_list",
        "ipc": "endpoint_list",
    },
    "system": {
        "clock": "bool",
        "random": "bool",
        "hardware": "str_list",
    },
    "observability": {
        "stdout": "bool",
        "stderr": "bool",
        "endpoints": "endpoint_list",
    },
}

SKIP_WALK_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    "target",
    ".mypy_cache",
    ".pytest_cache",
}


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

@dataclass
class Issue:
    severity: str  # "error" | "warning"
    code: str
    path: str
    message: str
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "severity": self.severity,
            "code": self.code,
            "path": self.path,
            "message": self.message,
        }
        if self.line is not None:
            data["line"] = self.line
        return data


@dataclass
class ValidationReport:
    protocol_dir: str
    issues: list[Issue] = field(default_factory=list)
    inbound_files: list[str] = field(default_factory=list)
    requirements: dict[str, str] = field(default_factory=dict)
    invariants: dict[str, dict[str, str]] = field(default_factory=dict)
    out_of_scope: list[str] = field(default_factory=list)
    traceability: dict[str, Any] | None = None

    def error(self, code: str, path: str, message: str, line: int | None = None) -> None:
        self.issues.append(Issue("error", code, path, message, line))

    def warn(self, code: str, path: str, message: str, line: int | None = None) -> None:
        self.issues.append(Issue("warning", code, path, message, line))

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    def passed(self, strict_warnings: bool = False) -> bool:
        if self.errors:
            return False
        if strict_warnings and self.warnings:
            return False
        return True

    def to_dict(self, strict_warnings: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            "status": "pass" if self.passed(strict_warnings) else "fail",
            "protocol_dir": self.protocol_dir,
            "summary": {
                "inbound_files": self.inbound_files,
                "requirements_count": len(self.requirements),
                "invariants_count": len(self.invariants),
                "out_of_scope_count": len(self.out_of_scope),
                "errors": len(self.errors),
                "warnings": len(self.warnings),
            },
            "errors": [i.to_dict() for i in self.errors],
            "warnings": [i.to_dict() for i in self.warnings],
        }
        if self.traceability is not None:
            result["traceability"] = self.traceability
        return result


# ---------------------------------------------------------------------------
# Zero-Dependency Strict YAML Subset Parser (Fallback when PyYAML is absent)
# ---------------------------------------------------------------------------

def _strip_yaml_comment(raw: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    out: list[str] = []
    for i, ch in enumerate(raw):
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if in_double and ch == "\\":
            out.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            out.append(ch)
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            out.append(ch)
            continue
        if ch == "#" and not in_single and not in_double:
            if i == 0 or raw[i - 1].isspace():
                break
        out.append(ch)
    return "".join(out).rstrip()


def _parse_yaml_scalar(text: str) -> Any:
    s = text.strip()
    if s == "":
        return None
    if s == "[]":
        return []
    if s == "{}":
        return {}
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        items: list[Any] = []
        buf: list[str] = []
        in_single = False
        in_double = False
        escaped = False
        for ch in inner:
            if escaped:
                buf.append(ch)
                escaped = False
                continue
            if in_double and ch == "\\":
                buf.append(ch)
                escaped = True
                continue
            if ch == "'" and not in_double:
                in_single = not in_single
                buf.append(ch)
                continue
            if ch == '"' and not in_single:
                in_double = not in_double
                buf.append(ch)
                continue
            if ch == "," and not in_single and not in_double:
                items.append(_parse_yaml_scalar("".join(buf)))
                buf = []
                continue
            buf.append(ch)
        if buf:
            items.append(_parse_yaml_scalar("".join(buf)))
        return items
    if (s.startswith('"') and s.endswith('"')) and len(s) >= 2:
        return json.loads(s)
    if (s.startswith("'") and s.endswith("'")) and len(s) >= 2:
        return s[1:-1].replace("''", "'")
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return s


def parse_simple_yaml(text: str) -> Any:
    """Parse the YAML subset used by `protocol/effects.yaml` without external deps."""
    lines: list[tuple[int, int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        cleaned = _strip_yaml_comment(raw)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if "\t" in cleaned[:indent]:
            raise ValueError(f"Line {lineno}: tabs are not allowed for YAML indentation")
        lines.append((lineno, indent, cleaned.strip()))

    if not lines:
        return None

    def parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        lineno, indent, content = lines[idx]
        if content.startswith("- ") or content == "-":
            arr: list[Any] = []
            while idx < len(lines):
                ln, ind, cnt = lines[idx]
                if ind < indent:
                    break
                if ind != indent or not (cnt.startswith("- ") or cnt == "-"):
                    raise ValueError(f"Line {ln}: malformed YAML list indentation")
                val_str = cnt[1:].strip()
                arr.append(_parse_yaml_scalar(val_str))
                idx += 1
            return arr, idx

        mapping: dict[str, Any] = {}
        while idx < len(lines):
            ln, ind, cnt = lines[idx]
            if ind < indent:
                break
            if ind != indent:
                raise ValueError(f"Line {ln}: unexpected indentation")
            if ":" not in cnt:
                raise ValueError(f"Line {ln}: expected 'key: value' mapping entry")
            key, rest = cnt.split(":", 1)
            key = key.strip()
            if not key:
                raise ValueError(f"Line {ln}: empty YAML key")
            rest = rest.strip()
            idx += 1
            if rest == "":
                if idx < len(lines) and lines[idx][1] > indent:
                    val, idx = parse_block(idx, lines[idx][1])
                    mapping[key] = val
                else:
                    mapping[key] = None
            else:
                mapping[key] = _parse_yaml_scalar(rest)
        return mapping, idx

    result, next_idx = parse_block(0, lines[0][1])
    if next_idx != len(lines):
        raise ValueError(f"Line {lines[next_idx][0]}: trailing unparsed YAML content")
    return result


def load_yaml(text: str, *, force_fallback: bool = False) -> Any:
    if _pyyaml is not None and not force_fallback:
        return _pyyaml.safe_load(text)
    return parse_simple_yaml(text)


# ---------------------------------------------------------------------------
# Markdown Utilities
# ---------------------------------------------------------------------------

def strip_html_comments(text: str) -> str:
    """Replace HTML comments while preserving line count."""
    def _repl(match: re.Match[str]) -> str:
        return "\n" * match.group(0).count("\n")

    return re.sub(r"<!--.*?-->", _repl, text, flags=re.DOTALL)


def strip_code_spans(text: str) -> str:
    return re.sub(r"`[^`]*`", "", text)


def split_markdown_h2(text: str) -> list[tuple[str, int, list[tuple[int, str]]]]:
    """Split markdown into (h2_title, start_line, [(lineno, line), ...])."""
    sections: list[tuple[str, int, list[tuple[int, str]]]] = []
    current_title: str | None = None
    current_start = 1
    current_lines: list[tuple[int, str]] = []
    in_fence = False

    for lineno, line in enumerate(text.splitlines(), start=1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## ") and not line.startswith("### "):
            if current_title is not None:
                sections.append((current_title, current_start, current_lines))
            current_title = line[3:].strip()
            current_start = lineno
            current_lines = []
        elif current_title is not None:
            current_lines.append((lineno, line))

    if current_title is not None:
        sections.append((current_title, current_start, current_lines))

    return sections


def _known_sections(
    sections: list[tuple[str, int, list[tuple[int, str]]]],
    known: tuple[str, ...],
    code: str,
    rel: str,
    report: ValidationReport,
) -> None:
    """Refuse a section that nothing reads: one of another name, or one stated twice."""
    seen: set[str] = set()
    for title, start, _ in sections:
        if title not in known:
            report.error(code, rel, f"Unknown section `## {title}`.", start)
        elif title in seen:
            report.error(code, rel, f"Section `## {title}` stands here twice.", start)
        seen.add(title)


def is_valid_ears(statement: str) -> tuple[bool, str]:
    """Validate that a requirement statement conforms to an EARS pattern + RFC 2119."""
    normalized = " ".join(statement.strip().split())
    if not NORMATIVE_RE.search(normalized):
        return False, "Missing RFC 2119 normative keyword (SHALL / SHALL NOT / MUST / MUST NOT)."

    upper = normalized.upper()
    if upper.startswith("IF "):
        if " THEN " not in upper:
            return False, "EARS unwanted-behavior rule starting with 'IF' must include 'THEN'."
        return True, "unwanted"
    if upper.startswith("WHEN "):
        return True, "event-driven"
    if upper.startswith("WHILE "):
        return True, "state-driven"
    if upper.startswith("WHERE "):
        return True, "optional-feature"
    # Humanize, or a program called by its own name, has no article.
    if upper.startswith("THE ") or NAMED_UNIT_RE.match(normalized):
        return True, "ubiquitous"

    return (
        False,
        "Statement must match an EARS pattern starting with 'The ...', 'Humanize ...', a program's "
        "name in backticks, 'WHEN ...', 'WHILE ...', 'IF ... THEN ...', or 'WHERE ...'.",
    )


# ---------------------------------------------------------------------------
# 1. Inbound Validation
# ---------------------------------------------------------------------------

def validate_inbound(protocol_dir: Path, report: ValidationReport) -> None:
    inbound: list[Path] = []

    for child in sorted(protocol_dir.iterdir()):
        if child.name in ("effects.yaml", "behavior.md", "changes") or child.name.startswith("."):
            continue
        if child.is_file():
            if (
                child.name.endswith(".1")
                or child.name.endswith(".1.scd")
                or child.name in ("openapi.yaml", "openapi.yml", "openapi.json")
                or child.name in ("asyncapi.yaml", "asyncapi.yml", "asyncapi.json")
                or child.name in ("openrpc.yaml", "openrpc.yml", "openrpc.json")
                or child.suffix in (".proto", ".graphql")
            ):
                inbound.append(child)
        elif child.is_dir() and child.name in ("sdk", "schemas"):
            subfiles = [p for p in sorted(child.rglob("*")) if p.is_file()]
            inbound.extend(subfiles)

    if not inbound:
        report.error(
            "INBOUND_MISSING",
            str(protocol_dir),
            "No canonical Inbound interface specification found in `protocol/` "
            "(expected OpenAPI, AsyncAPI, OpenRPC, Protobuf, GraphQL, POSIX man `.1`/`.1.scd`, `sdk/*`, or `schemas/*`).",
        )
        return

    report.inbound_files = [str(p.relative_to(protocol_dir)) for p in inbound]

    for spec in inbound:
        rel = str(spec)
        if spec.name.endswith(".1.scd") or spec.name.endswith(".1"):
            content = spec.read_text(encoding="utf-8")
            missing_sections: list[str] = []
            for sec in MAN_REQUIRED_SECTIONS:
                scdoc_pat = re.compile(rf"^#\s+{re.escape(sec)}\s*$", re.MULTILINE)
                roff_pat = re.compile(rf"^\.(?:SH|Sh)\s+\"?{re.escape(sec)}\"?\s*$", re.MULTILINE)
                if not (scdoc_pat.search(content) or roff_pat.search(content)):
                    missing_sections.append(sec)
            if missing_sections:
                report.error(
                    "INBOUND_MAN_SECTIONS",
                    rel,
                    f"POSIX man page is missing required section(s): {', '.join(missing_sections)}.",
                )
        elif spec.name in ("openapi.yaml", "openapi.yml", "openapi.json"):
            content = spec.read_text(encoding="utf-8")
            m = re.search(r'(?m)^"?openapi"?\s*:\s*"?(\d+\.\d+)', content)
            if not m:
                report.error(
                    "INBOUND_OPENAPI_VERSION",
                    rel,
                    "OpenAPI spec is missing a top-level `openapi` version field.",
                )
            else:
                ver = tuple(int(x) for x in m.group(1).split("."))
                if ver < (3, 1):
                    report.warn(
                        "INBOUND_OPENAPI_OLD_VERSION",
                        rel,
                        f"OpenAPI version {m.group(1)} found; Protocol Coding recommends OpenAPI 3.1+.",
                    )


# ---------------------------------------------------------------------------
# 2. Outbound Effects Validation (`protocol/effects.yaml`)
# ---------------------------------------------------------------------------

def validate_effects(
    effects_path: Path,
    report: ValidationReport,
    *,
    force_fallback_yaml: bool = False,
) -> None:
    rel = str(effects_path)
    if not effects_path.is_file():
        report.error("EFFECTS_MISSING", rel, "Mandatory `protocol/effects.yaml` file is missing.")
        return

    try:
        data = load_yaml(effects_path.read_text(encoding="utf-8"), force_fallback=force_fallback_yaml)
    except Exception as exc:
        report.error("EFFECTS_PARSE_ERROR", rel, f"Failed to parse YAML: {exc}")
        return

    if not isinstance(data, dict):
        report.error("EFFECTS_TYPE_ERROR", rel, "Top-level `protocol/effects.yaml` must be a YAML mapping.")
        return

    expected_top = {"version", "unit", *EFFECTS_SCHEMA_SPEC.keys()}
    actual_top = set(data.keys())

    for key in sorted(expected_top - actual_top):
        report.error("EFFECTS_MISSING_KEY", rel, f"Missing required top-level key `{key}`.")
    for key in sorted(actual_top - expected_top):
        report.error("EFFECTS_UNKNOWN_KEY", rel, f"Unknown top-level key `{key}` (additionalProperties disallowed).")

    if "version" in data:
        if type(data["version"]) is not int or data["version"] != 1:
            report.error("EFFECTS_INVALID_VERSION", rel, "`version` MUST be integer `1`.")

    if "unit" in data:
        unit = data["unit"]
        if not isinstance(unit, str) or not (1 <= len(unit) <= 128) or not UNIT_RE.match(unit):
            report.error(
                "EFFECTS_INVALID_UNIT",
                rel,
                f"`unit` MUST match `^[a-z][a-z0-9._-]*$` (got {unit!r}).",
            )

    for surface, fields in EFFECTS_SCHEMA_SPEC.items():
        if surface not in data:
            continue
        section = data[surface]
        if not isinstance(section, dict):
            report.error("EFFECTS_SECTION_TYPE", rel, f"`{surface}` MUST be a YAML mapping.")
            continue

        expected_sub = set(fields.keys())
        actual_sub = set(section.keys())
        for key in sorted(expected_sub - actual_sub):
            report.error(
                "EFFECTS_MISSING_KEY",
                rel,
                f"Missing required key `{surface}.{key}` (unused surfaces must be explicitly `[]` or `false`).",
            )
        for key in sorted(actual_sub - expected_sub):
            report.error(
                "EFFECTS_UNKNOWN_KEY",
                rel,
                f"Unknown key `{surface}.{key}` (additionalProperties disallowed).",
            )

        for key, kind in fields.items():
            if key not in section:
                continue
            val = section[key]
            full_key = f"{surface}.{key}"
            if kind == "bool":
                if type(val) is not bool:
                    report.error("EFFECTS_TYPE_ERROR", rel, f"`{full_key}` MUST be a boolean (`true` or `false`).")
            else:
                if not isinstance(val, list):
                    report.error("EFFECTS_TYPE_ERROR", rel, f"`{full_key}` MUST be a list.")
                    continue
                seen: set[str] = set()
                for idx, item in enumerate(val):
                    if not isinstance(item, str) or not item:
                        report.error("EFFECTS_ITEM_TYPE", rel, f"`{full_key}[{idx}]` MUST be a non-empty string.")
                        continue
                    if item in seen:
                        report.error("EFFECTS_DUPLICATE_ENTRY", rel, f"Duplicate entry `{item}` in `{full_key}`.")
                    seen.add(item)
                    if kind == "env_list" and not ENV_VAR_RE.match(item):
                        report.error(
                            "EFFECTS_INVALID_ENV",
                            rel,
                            f"`{full_key}[{idx}]` ({item!r}) MUST be an uppercase env var name matching `^[A-Z_][A-Z0-9_]*$`.",
                        )
                    elif kind == "endpoint_list" and not ENDPOINT_RE.match(item):
                        report.error(
                            "EFFECTS_INVALID_ENDPOINT",
                            rel,
                            f"`{full_key}[{idx}]` ({item!r}) MUST include an explicit URI scheme (e.g. `https://...`, `tcp://...`, `unix://...`).",
                        )


# ---------------------------------------------------------------------------
# 3. Behavioral Specification Validation (`protocol/behavior.md`)
# ---------------------------------------------------------------------------

def _validate_requirement_blocks(
    lines: list[tuple[int, str]],
    rel_path: str,
    report: ValidationReport,
    *,
    seen_ids: set[str],
    collected: dict[str, str],
    none_allowed: bool = False,
) -> None:
    blocks: list[tuple[int, str, list[tuple[int, str]]]] = []
    current: tuple[int, str, list[tuple[int, str]]] | None = None
    in_fence = False

    for lineno, line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("### "):
            if current is not None:
                blocks.append(current)
            current = (lineno, line.strip(), [])
        elif current is not None:
            current[2].append((lineno, line))

    if current is not None:
        blocks.append(current)

    if not blocks:
        # A unit whose interface files say everything has no clause, and says so in words.
        for lineno, line in lines:
            if line.startswith("#") or ANY_TRACE_ID_RE.search(line) or NORMATIVE_RE.search(line):
                report.error(
                    "BEHAVIOR_REQ_HEADER",
                    rel_path,
                    f"Malformed requirement `{line.strip()}` (expected `### Requirement: REQ-<DOMAIN>-<NNN> <Title>`).",
                    lineno,
                )
        if not none_allowed or not any(line.strip() for _, line in lines):
            report.error(
                "BEHAVIOR_NO_REQUIREMENTS",
                rel_path,
                "Requirements section must hold a clause, or, in `behavior.md`, a sentence that the unit has none.",
            )
        return

    for hdr_line, hdr_text, body_lines in blocks:
        m = REQ_HEADER_RE.match(hdr_text)
        if not m:
            report.error(
                "BEHAVIOR_REQ_HEADER",
                rel_path,
                f"Malformed requirement heading `{hdr_text}` (expected `### Requirement: REQ-<DOMAIN>-<NNN> <Title>`).",
                hdr_line,
            )
            continue

        req_id, title = m.group(1), m.group(2)
        if not REQ_ID_RE.match(req_id):
            report.error(
                "BEHAVIOR_REQ_ID",
                rel_path,
                f"Invalid requirement ID `{req_id}` (expected `REQ-<DOMAIN>-<NNN>`, e.g. `REQ-AUTH-001`).",
                hdr_line,
            )
            continue

        if req_id in seen_ids:
            report.error("BEHAVIOR_DUPLICATE_ID", rel_path, f"Duplicate requirement ID `{req_id}`.", hdr_line)
        seen_ids.add(req_id)
        collected[req_id] = title

        # Split normative statement vs scenarios
        stmt_lines: list[tuple[int, str]] = []
        scenarios: list[tuple[int, str, list[tuple[int, str]]]] = []
        cur_sc: tuple[int, str, list[tuple[int, str]]] | None = None
        in_sc_fence = False

        for ln, text in body_lines:
            if text.strip().startswith("```"):
                in_sc_fence = not in_sc_fence
            if not in_sc_fence:
                bad_sc = BAD_SCENARIO_HEADER_RE.match(text.strip())
                if bad_sc:
                    report.error(
                        "BEHAVIOR_SCENARIO_LEVEL",
                        rel_path,
                        f"Scenario heading `{text.strip()}` MUST use exactly 4 hashtags (`#### Scenario: ...`).",
                        ln,
                    )
                    continue
                sc_m = SCENARIO_HEADER_RE.match(text.strip())
                if sc_m:
                    if cur_sc is not None:
                        scenarios.append(cur_sc)
                    cur_sc = (ln, sc_m.group(1), [])
                    continue
            if cur_sc is None:
                if text.strip():
                    stmt_lines.append((ln, text.strip()))
            else:
                cur_sc[2].append((ln, text))

        if cur_sc is not None:
            scenarios.append(cur_sc)

        statement = " ".join(t for _, t in stmt_lines).strip()
        stmt_line = stmt_lines[0][0] if stmt_lines else hdr_line

        if not statement:
            report.error(
                "BEHAVIOR_REQ_EMPTY",
                rel_path,
                f"Requirement `{req_id}` has an empty normative statement.",
                hdr_line,
            )
        else:
            if len(statement) > 500:
                report.error(
                    "BEHAVIOR_REQ_TOO_LONG",
                    rel_path,
                    f"Requirement `{req_id}` description is {len(statement)} chars (limit: 500). Split into atomic requirements.",
                    stmt_line,
                )
            ok_ears, ears_msg = is_valid_ears(statement)
            if not ok_ears:
                report.error(
                    "BEHAVIOR_REQ_EARS",
                    rel_path,
                    f"Requirement `{req_id}` violates EARS/RFC 2119 syntax: {ears_msg}",
                    stmt_line,
                )
            modals = NORMATIVE_RE.findall(statement)
            # Two are what one promise takes: what is done, and what is not done in its stead.
            if len(modals) > 2:
                report.warn(
                    "BEHAVIOR_REQ_MULTI_SHALL",
                    rel_path,
                    f"Requirement `{req_id}` contains {len(modals)} normative keywords; state one promise per requirement.",
                    stmt_line,
                )
            weak = WEAK_KEYWORD_RE.findall(strip_code_spans(statement))
            if weak:
                report.warn(
                    "BEHAVIOR_WEAK_KEYWORD",
                    rel_path,
                    f"Requirement `{req_id}` uses weak keyword(s) {', '.join(sorted(set(weak)))}; prefer deterministic SHALL/MUST.",
                    stmt_line,
                )
            vague = VAGUE_TERMS_RE.search(strip_code_spans(statement))
            if vague:
                report.error(
                    "BEHAVIOR_VAGUE_TERM",
                    rel_path,
                    f"Requirement `{req_id}` contains ambiguous/unverifiable term `{vague.group(0)}`.",
                    stmt_line,
                )

        if not scenarios:
            report.error(
                "BEHAVIOR_NO_SCENARIO",
                rel_path,
                f"Requirement `{req_id}` MUST include at least one `#### Scenario: <Title>` block.",
                hdr_line,
            )
        else:
            for sc_line, sc_title, sc_lines in scenarios:
                has_when = any(STEP_WHEN_RE.match(l) for _, l in sc_lines)
                has_given = any(STEP_GIVEN_RE.match(l) for _, l in sc_lines)
                has_then = any(STEP_THEN_RE.match(l) for _, l in sc_lines)
                if not (has_when or has_given):
                    report.error(
                        "BEHAVIOR_SCENARIO_NO_TRIGGER",
                        rel_path,
                        f"Scenario `{sc_title}` under `{req_id}` MUST include a `WHEN` (or `GIVEN`) step.",
                        sc_line,
                    )
                elif not has_when:
                    report.warn(
                        "BEHAVIOR_SCENARIO_NO_WHEN",
                        rel_path,
                        f"Scenario `{sc_title}` under `{req_id}` has `GIVEN` without an explicit `WHEN` trigger.",
                        sc_line,
                    )
                if not has_then:
                    report.error(
                        "BEHAVIOR_SCENARIO_NO_THEN",
                        rel_path,
                        f"Scenario `{sc_title}` under `{req_id}` MUST include a `THEN` verifiable outcome.",
                        sc_line,
                    )


def _validate_invariant_blocks(
    lines: list[tuple[int, str]],
    rel_path: str,
    report: ValidationReport,
    *,
    seen_ids: set[str],
    collected: dict[str, dict[str, str]],
) -> None:
    blocks: list[tuple[int, str, list[tuple[int, str]]]] = []
    current: tuple[int, str, list[tuple[int, str]]] | None = None
    in_fence = False

    for lineno, line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("### "):
            if current is not None:
                blocks.append(current)
            current = (lineno, line.strip(), [])
        elif current is not None:
            current[2].append((lineno, line))

    if current is not None:
        blocks.append(current)

    for hdr_line, hdr_text, body_lines in blocks:
        m = INV_HEADER_RE.match(hdr_text)
        if not m:
            report.error(
                "BEHAVIOR_INV_HEADER",
                rel_path,
                f"Malformed invariant heading `{hdr_text}` (expected `### Invariant: INV-<DOMAIN>-<NNN> <Title>`).",
                hdr_line,
            )
            continue

        inv_id, title = m.group(1), m.group(2)
        if not INV_ID_RE.match(inv_id):
            report.error(
                "BEHAVIOR_INV_ID",
                rel_path,
                f"Invalid invariant ID `{inv_id}` (expected `INV-<DOMAIN>-<NNN>`).",
                hdr_line,
            )
            continue

        if inv_id in seen_ids:
            report.error("BEHAVIOR_DUPLICATE_ID", rel_path, f"Duplicate invariant ID `{inv_id}`.", hdr_line)
        seen_ids.add(inv_id)

        category: str | None = None
        verification: str | None = None
        stmt_lines: list[tuple[int, str]] = []

        for ln, text in body_lines:
            cat_m = INV_CATEGORY_RE.match(text)
            if cat_m:
                category = cat_m.group(1)
                continue
            ver_m = INV_VERIFICATION_RE.match(text)
            if ver_m:
                verification = ver_m.group(1)
                continue
            if text.strip():
                stmt_lines.append((ln, text.strip()))

        if category not in VALID_INV_CATEGORIES:
            report.error(
                "BEHAVIOR_INV_CATEGORY",
                rel_path,
                f"Invariant `{inv_id}` MUST declare `- **Category:** `<cat>`` in {sorted(VALID_INV_CATEGORIES)}.",
                hdr_line,
            )
        if verification not in VALID_INV_VERIFICATIONS:
            report.error(
                "BEHAVIOR_INV_VERIFICATION",
                rel_path,
                f"Invariant `{inv_id}` MUST declare `- **Verification:** `<ver>`` in {sorted(VALID_INV_VERIFICATIONS)}.",
                hdr_line,
            )

        collected[inv_id] = {
            "title": title,
            "category": category or "",
            "verification": verification or "",
        }

        statement = " ".join(t for _, t in stmt_lines).strip()
        stmt_line = stmt_lines[0][0] if stmt_lines else hdr_line
        if not statement:
            report.error("BEHAVIOR_INV_EMPTY", rel_path, f"Invariant `{inv_id}` has an empty statement.", hdr_line)
        else:
            if len(statement) > 500:
                report.error(
                    "BEHAVIOR_INV_TOO_LONG",
                    rel_path,
                    f"Invariant `{inv_id}` statement exceeds 500 characters ({len(statement)}).",
                    stmt_line,
                )
            ok_ears, ears_msg = is_valid_ears(statement)
            if not ok_ears:
                report.error(
                    "BEHAVIOR_INV_EARS",
                    rel_path,
                    f"Invariant `{inv_id}` violates EARS/RFC 2119 syntax: {ears_msg}",
                    stmt_line,
                )
            vague = VAGUE_TERMS_RE.search(strip_code_spans(statement))
            if vague:
                report.error(
                    "BEHAVIOR_VAGUE_TERM",
                    rel_path,
                    f"Invariant `{inv_id}` contains ambiguous/unverifiable term `{vague.group(0)}`.",
                    stmt_line,
                )


def validate_behavior(behavior_path: Path, report: ValidationReport) -> None:
    rel = str(behavior_path)
    if not behavior_path.is_file():
        report.error("BEHAVIOR_MISSING", rel, "Mandatory `protocol/behavior.md` specification is missing.")
        return

    raw = behavior_path.read_text(encoding="utf-8")
    cleaned = strip_html_comments(raw)
    sections = split_markdown_h2(cleaned)
    by_title = {title: (start, lines) for title, start, lines in sections}

    _known_sections(sections, BEHAVIOR_SECTIONS, "BEHAVIOR_UNKNOWN_SECTION", rel, report)
    for required in ("Purpose", "Out of Scope", "Requirements"):
        if required not in by_title:
            report.error("BEHAVIOR_MISSING_SECTION", rel, f"Missing required section `## {required}`.")

    if "Purpose" in by_title:
        start, lines = by_title["Purpose"]
        purpose_text = " ".join(t.strip() for _, t in lines if t.strip())
        if not purpose_text:
            report.error("BEHAVIOR_EMPTY_PURPOSE", rel, "`## Purpose` section cannot be empty.", start)

    if "Out of Scope" in by_title:
        start, lines = by_title["Out of Scope"]
        oos_seen: set[str] = set()
        for ln, line in lines:
            m = re.match(r"^\s*[-*]\s+`(OOS-\d{3})`:\s+(.+?)\s*$", line)
            if m:
                oos_id = m.group(1)
                if oos_id in oos_seen:
                    report.error("BEHAVIOR_DUPLICATE_OOS", rel, f"Duplicate Out-of-Scope ID `{oos_id}`.", ln)
                oos_seen.add(oos_id)
                report.out_of_scope.append(oos_id)
        if not report.out_of_scope:
            report.error(
                "BEHAVIOR_NO_OOS",
                rel,
                "`## Out of Scope` MUST list at least one explicit `- `OOS-001`: ...` boundary.",
                start,
            )

    seen_ids: set[str] = set()
    if "Requirements" in by_title:
        _, lines = by_title["Requirements"]
        _validate_requirement_blocks(lines, rel, report, seen_ids=seen_ids, collected=report.requirements, none_allowed=True)

    if "Invariants" in by_title:
        _, lines = by_title["Invariants"]
        _validate_invariant_blocks(lines, rel, report, seen_ids=seen_ids, collected=report.invariants)


# ---------------------------------------------------------------------------
# 4. Delta Proposal Validation (`delta.md`)
# ---------------------------------------------------------------------------

def validate_delta(
    delta_path: Path,
    report: ValidationReport,
    base_reqs: dict[str, str],
    base_invs: dict[str, dict[str, str]],
) -> None:
    rel = str(delta_path)
    if not delta_path.is_file():
        report.error("DELTA_MISSING", rel, f"Delta proposal file not found: {rel}")
        return

    cleaned = strip_html_comments(delta_path.read_text(encoding="utf-8"))
    sections = split_markdown_h2(cleaned)
    by_title = {title: (start, lines) for title, start, lines in sections}

    # Compatibility section
    if "Compatibility" not in by_title:
        report.error("DELTA_NO_COMPATIBILITY", rel, "Delta proposal MUST include `## Compatibility`.")
    else:
        start, lines = by_title["Compatibility"]
        level: str | None = None
        migration: str | None = None
        for _, line in lines:
            lm = COMPAT_LEVEL_RE.match(line)
            if lm:
                level = lm.group(1)
            mm = COMPAT_MIGRATION_RE.match(line)
            if mm:
                migration = mm.group(1).strip()
        if level is None:
            report.error(
                "DELTA_COMPAT_LEVEL",
                rel,
                "`## Compatibility` MUST declare `- **Level:** `non-breaking` | `additive` | `breaking``.",
                start,
            )
        elif level == "breaking":
            if not migration or migration.lower() in NOTHING:
                report.error(
                    "DELTA_BREAKING_MIGRATION",
                    rel,
                    "Breaking delta proposal MUST provide concrete caller migration instructions under `- **Migration:**`.",
                    start,
                )

    _known_sections(sections, DELTA_SECTIONS, "DELTA_UNKNOWN_SECTION", rel, report)

    active_ops = 0
    for op in DELTA_OPS:
        if op not in by_title:
            continue
        start, lines = by_title[op]
        non_empty = [(ln, l) for ln, l in lines if l.strip()]
        if not non_empty:
            continue
        active_ops += 1

        if op in ("ADDED Requirements", "MODIFIED Requirements"):
            seen: set[str] = set()
            collected: dict[str, str] = {}
            _validate_requirement_blocks(lines, rel, report, seen_ids=seen, collected=collected)
            for req_id in collected:
                if op == "ADDED Requirements" and req_id in base_reqs:
                    report.error(
                        "DELTA_ADDED_EXISTS",
                        rel,
                        f"ADDED requirement `{req_id}` already exists in `protocol/behavior.md`; use `MODIFIED Requirements`.",
                        start,
                    )
                if op == "MODIFIED Requirements" and req_id not in base_reqs:
                    report.error(
                        "DELTA_MODIFIED_MISSING",
                        rel,
                        f"MODIFIED requirement `{req_id}` does not exist in `protocol/behavior.md`; use `ADDED Requirements`.",
                        start,
                    )

        elif op in ("ADDED Invariants", "MODIFIED Invariants"):
            seen = set()
            collected_inv: dict[str, dict[str, str]] = {}
            _validate_invariant_blocks(lines, rel, report, seen_ids=seen, collected=collected_inv)
            for inv_id in collected_inv:
                if op == "ADDED Invariants" and inv_id in base_invs:
                    report.error(
                        "DELTA_ADDED_EXISTS",
                        rel,
                        f"ADDED invariant `{inv_id}` already exists in `protocol/behavior.md`.",
                        start,
                    )
                if op == "MODIFIED Invariants" and inv_id not in base_invs:
                    report.error(
                        "DELTA_MODIFIED_MISSING",
                        rel,
                        f"MODIFIED invariant `{inv_id}` does not exist in `protocol/behavior.md`.",
                        start,
                    )

        elif op in ("REMOVED Requirements", "REMOVED Invariants"):
            is_req = op == "REMOVED Requirements"
            hdr_re = REQ_HEADER_RE if is_req else INV_HEADER_RE
            base_map = base_reqs if is_req else base_invs
            blocks: list[tuple[int, str, list[tuple[int, str]]]] = []
            cur: tuple[int, str, list[tuple[int, str]]] | None = None
            for ln, l in lines:
                if l.startswith("### "):
                    if cur is not None:
                        blocks.append(cur)
                    cur = (ln, l.strip(), [])
                elif cur is not None:
                    cur[2].append((ln, l))
            if cur is not None:
                blocks.append(cur)
            for hdr_ln, hdr_txt, blk in blocks:
                m = hdr_re.match(hdr_txt)
                if not m:
                    report.error("DELTA_REMOVED_HEADER", rel, f"Malformed removed heading `{hdr_txt}`.", hdr_ln)
                    continue
                item_id = m.group(1)
                if item_id not in base_map:
                    report.error(
                        "DELTA_REMOVED_MISSING",
                        rel,
                        f"REMOVED item `{item_id}` does not exist in `protocol/behavior.md`.",
                        hdr_ln,
                    )
                if not any(REMOVED_REASON_RE.match(l) for _, l in blk):
                    report.error(
                        "DELTA_REMOVED_NO_REASON",
                        rel,
                        f"REMOVED item `{item_id}` MUST include `- **Reason:** <why>`.",
                        hdr_ln,
                    )

        elif op == "RENAMED Requirements":
            from_ids: list[tuple[int, str]] = []
            to_ids: list[tuple[int, str]] = []
            for ln, l in lines:
                fm = RENAME_FROM_RE.match(l)
                if fm:
                    from_ids.append((ln, fm.group(1)))
                tm = RENAME_TO_RE.match(l)
                if tm:
                    to_ids.append((ln, tm.group(1)))
            if not from_ids or len(from_ids) != len(to_ids):
                report.error(
                    "DELTA_RENAMED_FORMAT",
                    rel,
                    "`## RENAMED Requirements` MUST contain matched `- **FROM:**` and `- **TO:**` pairs.",
                    start,
                )
            else:
                for (fln, fid), (_, tid) in zip(from_ids, to_ids):
                    if fid != tid:
                        report.error(
                            "DELTA_RENAMED_ID_MISMATCH",
                            rel,
                            f"RENAMED entry must keep the same ID (got FROM `{fid}` vs TO `{tid}`).",
                            fln,
                        )
                    if fid not in base_reqs:
                        report.error(
                            "DELTA_RENAMED_MISSING",
                            rel,
                            f"RENAMED requirement `{fid}` does not exist in `protocol/behavior.md`.",
                            fln,
                        )

    # One that changes an interface or an effect may change no clause.
    active_ops += sum(
        any(
            not line.startswith("#") and line.strip(" \t-*").lower() not in NOTHING
            for _, line in by_title[diff][1]
        )
        for diff in ("Inbound Contract Diff", "Outbound Effects Diff")
        if diff in by_title
    )
    if active_ops == 0:
        report.error(
            "DELTA_EMPTY",
            rel,
            "Delta proposal must contain at least one non-empty delta section "
            "(Inbound Contract Diff, Outbound Effects Diff, or ADDED/MODIFIED/REMOVED/RENAMED "
            "Requirements or Invariants).",
        )


# ---------------------------------------------------------------------------
# 5. Requirement & Invariant Traceability Matrix (`--tests`)
# ---------------------------------------------------------------------------

def validate_traceability(test_paths: list[Path], report: ValidationReport) -> None:
    declared: set[str] = set(report.requirements.keys()) | set(report.invariants.keys())
    coverage: dict[str, set[str]] = {item_id: set() for item_id in sorted(declared)}
    orphans: dict[str, set[str]] = {}

    files_scanned = 0
    for root in test_paths:
        if not root.exists():
            report.error("TRACE_PATH_MISSING", str(root), f"Test path does not exist: {root}")
            continue
        candidates = [root] if root.is_file() else [p for p in sorted(root.rglob("*")) if p.is_file()]
        for path in candidates:
            if any(part in SKIP_WALK_DIRS for part in path.parts):
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            files_scanned += 1
            for match in ANY_TRACE_ID_RE.finditer(content):
                tag = match.group(1)
                if tag in coverage:
                    coverage[tag].add(str(path))
                else:
                    orphans.setdefault(tag, set()).add(str(path))

    uncovered: list[str] = []
    for item_id in sorted(declared):
        if not coverage[item_id]:
            uncovered.append(item_id)
            report.error(
                "TRACE_UNCOVERED",
                report.protocol_dir,
                f"Declared spec ID `{item_id}` has no covering test trace tag in provided test path(s).",
            )

    for orphan_id in sorted(orphans):
        files_str = ", ".join(sorted(orphans[orphan_id]))
        report.error(
            "TRACE_ORPHAN_TAG",
            files_str,
            f"Test references undeclared spec ID `{orphan_id}` (not found in `protocol/behavior.md`).",
        )

    total = len(declared)
    covered_count = total - len(uncovered)
    report.traceability = {
        "files_scanned": files_scanned,
        "total_ids": total,
        "covered_ids": covered_count,
        "coverage_percent": round((covered_count / total * 100.0), 1) if total else 100.0,
        "uncovered": uncovered,
        "orphan_tags": {k: sorted(v) for k, v in sorted(orphans.items())},
        "matrix": {k: sorted(v) for k, v in sorted(coverage.items())},
    }


# ---------------------------------------------------------------------------
# Entrypoint & Human-Readable Output
# ---------------------------------------------------------------------------

def validate_protocol_dir(
    protocol_dir: Path,
    *,
    test_paths: list[Path] | None = None,
    delta_paths: list[Path] | None = None,
    check_active_deltas: bool = True,
    force_fallback_yaml: bool = False,
) -> ValidationReport:
    report = ValidationReport(protocol_dir=str(protocol_dir))

    if not protocol_dir.is_dir():
        report.error("PROTOCOL_DIR_MISSING", str(protocol_dir), f"Protocol directory does not exist: {protocol_dir}")
        return report

    validate_inbound(protocol_dir, report)
    validate_effects(protocol_dir / "effects.yaml", report, force_fallback_yaml=force_fallback_yaml)
    validate_behavior(protocol_dir / "behavior.md", report)

    deltas_to_check: list[Path] = []
    if check_active_deltas:
        changes_dir = protocol_dir / "changes"
        if changes_dir.is_dir():
            deltas_to_check.extend(sorted(changes_dir.glob("*/delta.md")))
    if delta_paths:
        for dp in delta_paths:
            if dp not in deltas_to_check:
                deltas_to_check.append(dp)

    for dp in deltas_to_check:
        validate_delta(dp, report, report.requirements, report.invariants)

    if test_paths:
        validate_traceability(test_paths, report)

    return report


def format_human_report(report: ValidationReport, strict_warnings: bool = False) -> str:
    lines: list[str] = []
    status = "PASS" if report.passed(strict_warnings) else "FAIL"
    lines.append(f"Protocol Coding Validation: {status} ({report.protocol_dir})")
    lines.append(
        f"  Inbound specs : {', '.join(report.inbound_files) if report.inbound_files else '(none)'}"
    )
    lines.append(
        f"  Behavior spec : {len(report.requirements)} requirement(s), "
        f"{len(report.invariants)} invariant(s), {len(report.out_of_scope)} out-of-scope item(s)"
    )

    if report.traceability is not None:
        tr = report.traceability
        lines.append(
            f"  Traceability  : {tr['covered_ids']}/{tr['total_ids']} "
            f"({tr['coverage_percent']}%) across {tr['files_scanned']} test file(s)"
        )

    if report.errors:
        lines.append(f"\nErrors ({len(report.errors)}):")
        for issue in report.errors:
            loc = f"{issue.path}:{issue.line}" if issue.line else issue.path
            lines.append(f"  [ERROR] {issue.code} ({loc}): {issue.message}")

    if report.warnings:
        lines.append(f"\nWarnings ({len(report.warnings)}):")
        for issue in report.warnings:
            loc = f"{issue.path}:{issue.line}" if issue.line else issue.path
            lines.append(f"  [WARN]  {issue.code} ({loc}): {issue.message}")

    if not report.errors and not report.warnings:
        lines.append("\nAll protocol checks passed cleanly.")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Strict validator for Protocol Coding (`protocol/`) specs, effects, deltas, and test traceability."
    )
    parser.add_argument(
        "protocol_dir",
        nargs="?",
        default="protocol",
        help="Path to the `protocol/` directory (default: ./protocol).",
    )
    parser.add_argument(
        "--tests",
        action="append",
        default=[],
        help="Path to black-box test file or directory for REQ/INV traceability verification (repeatable).",
    )
    parser.add_argument(
        "--delta",
        action="append",
        default=[],
        help="Explicit path to a `delta.md` change proposal to validate against `protocol/behavior.md` (repeatable).",
    )
    parser.add_argument(
        "--no-active-deltas",
        action="store_true",
        help="Skip automatic validation of `protocol/changes/*/delta.md`.",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Treat warnings as failures (exit code 1).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )

    args = parser.parse_args(argv)
    report = validate_protocol_dir(
        Path(args.protocol_dir),
        test_paths=[Path(p) for p in args.tests] if args.tests else None,
        delta_paths=[Path(p) for p in args.delta] if args.delta else None,
        check_active_deltas=not args.no_active_deltas,
    )

    if args.as_json:
        print(json.dumps(report.to_dict(strict_warnings=args.strict_warnings), indent=2))
    else:
        print(format_human_report(report, strict_warnings=args.strict_warnings))

    return 0 if report.passed(strict_warnings=args.strict_warnings) else 1


if __name__ == "__main__":
    sys.exit(main())
