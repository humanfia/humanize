#!/usr/bin/env bash
# Plans `full-check.yml`: holds its map of runtimes (RUNTIMES, in YAML) to every suite there is, and
# writes what its jobs go by to GITHUB_OUTPUT. ONLY names the runtimes asked for, or none for all.
set -euo pipefail

matrix="$(yq -o=json '.' <<< "$RUNTIMES")"
py_pkgs="$( { find packages -path 'packages/*/tests/unit/*' -type f -name 'test_*.py'
              find packages -path 'packages/*/tests/integration/*' -type f -name 'test_*.py'; } \
            | sed -E 's|^packages/([^/]+)/tests/.*|\1|' | sort -u | jq -R . | jq -s .)"
topics="$(find tests/integration -maxdepth 1 -type f -name 'test_*_*.py' \
            | sed -E 's|.*/test_([^_]*)_.*|\1|' | sort -u | jq -R . | jq -s .)"

# Of Ubuntu alone: what Linux runs is not run again on macOS and Windows.
jq -n --argjson runtimes "$matrix" --argjson py_pkgs "$py_pkgs" --argjson topics "$topics" '
  [$runtimes[] | select(.id | startswith("ubuntu")) | .tasks[]] as $tasks
  | ([$tasks[] | select(contains("/") | not)] | unique) as $pkgs
  | ([$tasks[] | select(startswith("integration/")) | ltrimstr("integration/")] | unique) as $covered
  | [
      (($py_pkgs - $pkgs) | select(. != []) | "Ubuntu runtimes missing packages: \(join(", "))"),
      (($topics - $covered) | select(. != []) | "Ubuntu runtimes missing topics: \(join(", "))")
    ] as $errors
  | if $errors != [] then error($errors | join("; ")) else empty end
'

matrix="$(jq --arg only "${ONLY:-}" '
  [$only | splits("[ ,]+") | select(. != "")] as $only
  | ($only - map(.id)) as $unknown
  | if $unknown != [] then error("no such runtime: \($unknown | join(", "))") else . end
  | map(select($only == [] or (.id | IN($only[]))))
' <<< "$matrix")"

{
  printf 'matrix=%s\n' "$(jq -c '.' <<< "$matrix")"
  printf 'expected=%s\n' "$(jq -c '[.[] | {id, os, tasks}]' <<< "$matrix")"
  printf 'commit_subject=%s\n' "$(git log -1 --format=%s | tr '\r\n' '  ' | head -c 160)"
  printf 'debug_bins=%s\n' "$(jq 'any(.needs_debug_bins)' <<< "$matrix")"
} >> "$GITHUB_OUTPUT"
