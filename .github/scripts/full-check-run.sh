#!/usr/bin/env bash
# Runs the tasks of one runtime of `full-check.yml`, RUNTIME (its entry in the map, in JSON), and
# writes `results/<id>.json`.
set -euo pipefail

one() { jq -r "$1" <<< "$RUNTIME" | tr -d '\r'; }

tasks=()
while IFS= read -r task; do tasks+=("$task"); done < <(one '.tasks[]')
id="$(one .id)"
.github/scripts/ci-run-task.sh report \
  --runtime "$id" \
  --os "$(one .os)" \
  --out "results/$id.json" \
  --at-once "$(one '.at_once // 1')" \
  --alone "$(one '.alone // 0')" \
  --within "$(one '.within // ""')" \
  "${tasks[@]}"
