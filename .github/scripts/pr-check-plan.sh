#!/usr/bin/env bash
# Plans pr-check.yml, as its `dispatch` job's last step: which checks a pull request runs, by the path
# filters it matched. Refuses filters that are not the suites there are, or that PR_INVENTORY lacks.
#
#   MATCHED        the filters that matched, a JSON list, and WORKFLOW and TASK_RUNNER, whether these did
#   PR_FILES       how many files changed: every check runs where that is too many to have been listed
#   PR_INVENTORY   the packages and topics there are, in YAML
#   REPO, BASE     what the workflow is compared with, asked of GitHub with GH_TOKEN
#
# A check's `rust_cache_key` is that of the machine of full-check.yml that runs the same on `main`.
#
# Writes `matrix`, `built_matrix` and `debug_bins` to $GITHUB_OUTPUT.
set -euo pipefail
here=.github/workflows/pr-check.yml
filters="$(yq '.jobs.dispatch.steps[] | select(.id == "filter") | .with.filters' "$here" | yq -o=json 'keys')"
found="$( { find tests/integration -maxdepth 1 -type f -name 'test_*_*.py' | sed -E 's|.*/test_([^_]*)_.*|integration-\1|'
            find packages -path 'packages/*/tests/unit/*' -type f -name 'test_*.py' | sed -E 's|^packages/([^/]+)/tests/unit/.*|unit-\1|'
            find packages -path 'packages/*/tests/integration/*' -type f -name 'test_*.py' | sed -E 's|^packages/([^/]+)/tests/integration/.*|pkg-\1|'; } \
          | sort -u | jq -R . | jq -s .)"
jq -n --argjson filters "$filters" --argjson found "$found" \
  '[$filters[] | select(startswith("unit-") or startswith("pkg-") or startswith("integration-"))] as $declared
   | [(($found - $declared) | select(. != []) | "suites with no filter: \(join(", "))"),
      (($declared - $found) | select(. != []) | "filters with no suite: \(join(", "))")] as $errors
   | if $errors != [] then error($errors | join("; ")) else empty end'

run_all=false
if (( ${PR_FILES:-0} >= 3000 )) || [[ "$TASK_RUNNER" == true ]]; then
  run_all=true
elif [[ "$WORKFLOW" == true ]]; then
  if [[ -n "$BASE" ]] && gh api -H 'Accept: application/vnd.github.raw' "repos/$REPO/contents/$here?ref=$BASE" > "$RUNNER_TEMP/base.yml"; then
    same() { [[ "$(yq -o=json "explode(.) | $1" "$RUNNER_TEMP/base.yml")" == "$(yq -o=json "explode(.) | $1" "$here")" ]]; }
    if ! (same '.env' && same '.permissions' && same '.on' && same '.jobs["debug-bins"]' && same '.jobs.run' && same '.jobs["run-built"]'); then
      run_all=true
    fi
  else
    run_all=true
  fi
fi

inventory="$(yq -o=json '.' <<< "$PR_INVENTORY")"
jq -rn --argjson matched "${MATCHED:-[]}" --argjson filters "$filters" \
  --argjson run_all "$run_all" --argjson inv "$inventory" '
  def hit($name): $run_all or (($matched | index($name)) != null);
  def has_filter($name): ($filters | index($name)) != null;
  def item($id; $task; $opts):
    {
      id: $id,
      task: $task,
      timeout: 15,
      fetch_depth: 1,
      needs_uv: false,
      needs_node: false,
      needs_pnpm: false,
      needs_rust: false,
      rust_cache_key: "",
      needs_static_caches: false,
      needs_debug_bins: false,
      needs_bwrap: false,
      needs_coganchor: false,
      run_unit: true,
      run_int: true,
      run_js: true,
      run_vendor: true,
      run_rust: true
    } + $opts;

  # Every unit/pkg-integration/topic filter must belong to PR_INVENTORY.
  ($inv.pkg_python + $inv.pkg_dedicated) as $all_pkgs
  | ([$filters[] | select(startswith("unit-")) | ltrimstr("unit-")] - $all_pkgs) as $lost_unit
  | if $lost_unit != [] then error("unit packages not in PR_INVENTORY: \($lost_unit | join(", "))") else . end
  | ([$filters[] | select(startswith("pkg-")) | ltrimstr("pkg-")] - $all_pkgs) as $lost_pkg
  | if $lost_pkg != [] then error("pkg-integration packages not in PR_INVENTORY: \($lost_pkg | join(", "))") else . end
  | ([$filters[] | select(startswith("integration-")) | ltrimstr("integration-")] - $inv.topics) as $lost_topic
  | if $lost_topic != [] then error("topics not in PR_INVENTORY.topics: \($lost_topic | join(", "))") else . end

  | [item("static"; "static"; {timeout: 15, needs_uv: true, needs_static_caches: true})]
    + (if hit("docs") then
         [item("docs"; "docs"; {timeout: 25, fetch_depth: 0, needs_node: true, needs_pnpm: true})]
       else [] end)
    + [ $inv.pkg_python[] as $p
        | (has_filter("unit-" + $p) and hit("unit-" + $p)) as $u
        | (has_filter("pkg-" + $p) and hit("pkg-" + $p)) as $i
        | select($u or $i)
        | item($p; $p; {needs_uv: true, run_unit: $u, run_int: $i})
      ]
    + ( (hit("unit-hmz-web")) as $u
      | (hit("js-hmz-web")) as $js
      | (hit("vendor-hmz-web")) as $v
      | if ($u or $js or $v) then
          [item("hmz-web"; "hmz-web"; {
            needs_uv: $u, needs_node: ($js or $v), needs_pnpm: $v,
            run_unit: $u, run_js: $js, run_vendor: $v
          })]
        else [] end)
    + (if hit("js-hmz-sdk-javascript") then
         [item("hmz-sdk-javascript"; "hmz-sdk-javascript"; {needs_node: true})]
       else [] end)
    + (if hit("rust-hmz-connector") then
         [item("hmz-connector"; "hmz-connector"; {
           timeout: 20, needs_rust: true, rust_cache_key: "ubuntu-0-native"
         })]
       else [] end)
    + ( (hit("rust-coganchor")) as $rs
      # The Python that starts it is of hmz-drivers.
      | (hit("unit-hmz-drivers")) as $u
      | (hit("debug-bins") or hit("pkg-hmz-drivers")) as $i
      | if ($rs or $u or $i) then
          [item("coganchor"; "coganchor"; {
            timeout: 30, needs_uv: true, needs_rust: $rs,
            rust_cache_key: "ubuntu-0-native",
            needs_debug_bins: $i,
            run_rust: $rs, run_unit: $u, run_int: $i
          })]
        else [] end)
    + (if hit("rust-hmz-daemon") then
         [item("hmz-daemon"; "hmz-daemon"; {
           timeout: 30, needs_uv: true, needs_rust: true,
           rust_cache_key: "coganchor-musl", needs_bwrap: true, needs_coganchor: true
         }),
         item("hmz-daemon/alone"; "hmz-daemon/alone"; {
           timeout: 30, needs_uv: true, needs_rust: true,
           rust_cache_key: "coganchor-musl", needs_bwrap: true, needs_coganchor: true
         }),
         item("hmz-daemon/differential"; "hmz-daemon/differential"; {
           timeout: 20, needs_uv: true, needs_debug_bins: true, needs_bwrap: true
         })]
       else [] end)
    + ( (hit("unit-hmz-drivers")) as $u
      | (hit("debug-bins") or hit("pkg-hmz-drivers")) as $i
      | if ($u or $i) then
          [item("hmz-drivers"; "hmz-drivers"; {
            timeout: 20, needs_uv: true,
            needs_debug_bins: $i, needs_bwrap: $i,
            run_unit: $u, run_int: $i
          })]
        else [] end)
    + [ $inv.topics[] as $t
        | select(hit("debug-bins") or hit("integration-" + $t))
        | item("integration/" + $t; "integration/" + $t; {
            timeout: 20, needs_uv: true, needs_debug_bins: true, needs_bwrap: true
          })
      ]
  | . as $matrix
  | "matrix=\($matrix | map(select(.needs_debug_bins | not)) | tojson)",
    "built_matrix=\($matrix | map(select(.needs_debug_bins)) | tojson)",
    "debug_bins=\(($matrix | any(.needs_debug_bins)) | tostring)"' \
  | tee -a "$GITHUB_OUTPUT"
