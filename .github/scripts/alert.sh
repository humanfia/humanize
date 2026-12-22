#!/usr/bin/env bash
# _alert.yml's step: whether `main` is red, said in an issue. Whichever `full-check.yml` run on `main`
# ended, this looks at the newest one, nightly or by hand, at its newest attempt, and does nothing
# while that one is still running or waiting its turn. Once it has ended in failure, cancellation,
# timeout or startup failure, it opens the issue, or comments on the one that is open, once for that
# attempt; once it has passed, it closes the issue. Any other conclusion says nothing either way.
# A first attempt that ended so only because no runner took its jobs, as GitHub's own annotation on
# each of them says, has its failed jobs rerun once instead, and nothing is posted: the rerun is
# noted in this job's summary. A rerun that cannot be made, or confirmed, is told as any other end.
#
# Core fields (run id, attempt, commit sha, conclusion) are validated against their exact form before
# anything is posted; a malformed core field posts nothing and fails the job. Structured details
# (commit subject, trigger, job summary, unsuccessful jobs/steps, and failure annotations) are read
# via the GitHub API, sanitized against control characters, Markdown breaks, and @mentions, and
# bounded in count and length. Failure to fetch optional details degrades gracefully so the alert
# still posts.
#
# Needs GH_TOKEN, GITHUB_REPOSITORY, GITHUB_STEP_SUMMARY, `actions: write`, `checks: read` and
# `issues: write`.
set -euo pipefail
# Byte for byte: a range such as [0-9a-f] below holds those characters alone, whatever the locale.
LC_ALL=C

# The issue: the one open under this title that this workflow's token opened.
TITLE="main is red: full-check.yml did not pass"
AUTHOR="github-actions[bot]"
# GitHub's conclusions of a run.
CONCLUSIONS="success|failure|cancelled|timed_out|startup_failure|action_required|neutral|skipped|stale"
MAX_JOBS=10
MAX_ANNOTATIONS=3
MAX_ANNOTATION_LEN=200
MAX_SUBJECT_LEN=120
MAX_BODY_LEN=60000

# Ends the job before anything is posted: the newest run gives its $1 as something other than $2.
refuse() {
  echo "::error::The newest full-check.yml run on main gives its $1 as something other than $2: nothing is posted."
  exit 1
}

# Sanitizes an untrusted string $1 for safe inline-code Markdown output, truncated to $2 chars.
# Replaces control chars/newlines with spaces, backticks with single quotes, neutralizes @mentions,
# and optionally replaces square brackets when $3 == "link".
sanitize() {
  local raw="$1" limit="$2" mode="${3:-inline}"
  jq -rn --arg s "$raw" --argjson limit "$limit" --arg mode "$mode" '
    $s
    | gsub("[\r\n\t]+"; " ")
    | gsub("[[:cntrl:]]"; "")
    | gsub("`"; "'"'"'")
    | gsub("@(?=[A-Za-z0-9_-])"; "@ ")
    | (if $mode == "link" then gsub("\\["; "(") | gsub("\\]"; ")") else . end)
    | gsub("  +"; " ")
    | sub("^ +"; "") | sub(" +$"; "")
    | if length > $limit then .[:$limit] + "..." else . end
  '
}

# Whether no runner took any job of run $1's first attempt that failed or was cancelled, and there
# is one at least: each has no runner, and the one failure GitHub annotated it with is that none was
# acquired. A job a runner took, one cancelled by hand or by a newer run (each a failure annotated
# so), one that failed for any other reason, or one whose annotations cannot be read says no, and so
# does a run with no such job.
runnerless() {
  local jobs job said
  jobs="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$1/attempts/1/jobs?per_page=100" \
    --jq '.jobs[] | select(.conclusion == "failure" or .conclusion == "cancelled")
      | if (.runner_id // 0) == 0 and (.runner_name // "") == "" then .id else "taken" end')" || return 1
  [[ -n "$jobs" ]] || return 1
  while read -r job; do
    [[ "$job" =~ ^[1-9][0-9]*$ ]] || return 1
    said="$(gh api --paginate "repos/$GITHUB_REPOSITORY/check-runs/$job/annotations?per_page=100" \
      --jq '.[] | select(.annotation_level == "failure")
        | if .message == "The job was not acquired by Runner of type hosted even after multiple attempts"
          then "runnerless" else "failed" end')" || return 1
    [[ "$said" == *runnerless* && "$said" != *failed* ]] || return 1
  done <<< "$jobs"
}

# Reruns the failed jobs of run $1, and whether GitHub took the request and shows the run's second
# attempt within a few seconds.
rerun() {
  local tries shown
  gh api -X POST "repos/$GITHUB_REPOSITORY/actions/runs/$1/rerun-failed-jobs" --silent || return 1
  for tries in 1 2 3 4 5; do
    shown="$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$1" \
      --jq 'if .run_attempt == 2 then "rerun" elif .run_attempt == 1 then "waiting" else "" end')" \
      || return 1
    case "$shown" in
      rerun) return 0 ;;
      waiting) [[ "$tries" == 5 ]] || sleep 2 ;;
      *) return 1 ;;
    esac
  done
  return 1
}

# Builds the structured Markdown details for a red run ($1=id, $2=attempt, $3=sha, $4=conclusion,
# $5=event, $6=subject). Optional API lookups degrade gracefully so the alert always posts.
format_red_body() {
  local run_id="$1" run_attempt="$2" run_sha="$3" run_conclusion="$4" run_event="$5" run_subject="$6"
  local short_sha="${run_sha:0:7}"
  local run_url="https://github.com/$GITHUB_REPOSITORY/actions/runs/$run_id"
  local commit_url="https://github.com/$GITHUB_REPOSITORY/commit/$run_sha"
  local out="" jobs_json="" counts="" passed=0 failed=0 cancelled=0 skipped=0
  local bad_jobs_json="" bad_count=0 shown_count=0 idx=0

  out="The newest \`full-check.yml\` run on \`main\` ended with **$run_conclusion** (run $run_id attempt $run_attempt)."
  out+=$'\n\n'"- **Run**: $run_url"
  if [[ -n "$run_subject" ]]; then
    out+=$'\n'"- **Commit**: [\`$short_sha\`]($commit_url) — \`$run_subject\`"
  else
    out+=$'\n'"- **Commit**: [\`$short_sha\`]($commit_url)"
  fi
  if [[ -n "$run_event" ]]; then
    out+=$'\n'"- **Trigger**: \`$run_event\`"
  fi

  if jobs_json="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$run_id/attempts/$run_attempt/jobs?per_page=100" \
    --jq '.jobs[]' 2> /dev/null | jq -s '.' 2> /dev/null)" && [[ -n "$jobs_json" ]]; then
    counts="$(jq -r '[
      ([.[] | select(.conclusion == "success")] | length),
      ([.[] | select(.conclusion == "failure" or .conclusion == "timed_out" or .conclusion == "startup_failure" or .conclusion == "action_required")] | length),
      ([.[] | select(.conclusion == "cancelled")] | length),
      ([.[] | select(.conclusion == "skipped")] | length)
    ] | @tsv' <<< "$jobs_json")"
    IFS=$'\t' read -r passed failed cancelled skipped <<< "$counts"
    out+=$'\n'"- **Jobs**: $passed passed, $failed failed, $cancelled cancelled, $skipped skipped"

    bad_jobs_json="$(jq -c '[.[] | select(.conclusion == "failure" or .conclusion == "cancelled" or .conclusion == "timed_out" or .conclusion == "startup_failure" or .conclusion == "action_required")]' <<< "$jobs_json")"
    bad_count="$(jq 'length' <<< "$bad_jobs_json")"
    if ((bad_count > 0)); then
      out+=$'\n\n'"### Unsuccessful jobs"$'\n'
      shown_count=$((bad_count < MAX_JOBS ? bad_count : MAX_JOBS))
      for ((idx = 0; idx < shown_count; idx++)); do
        local j_id j_name j_concl j_no_runner j_steps_raw j_url safe_name status_note step_note
        j_id="$(jq -r ".[$idx].id // \"\"" <<< "$bad_jobs_json")"
        j_name="$(jq -r ".[$idx].name // \"\"" <<< "$bad_jobs_json")"
        j_concl="$(jq -r ".[$idx].conclusion // \"\"" <<< "$bad_jobs_json")"
        j_no_runner="$(jq -r ".[$idx] | ((.runner_id // 0) == 0 and (.runner_name // \"\") == \"\")" <<< "$bad_jobs_json")"
        j_steps_raw="$(jq -r ".[$idx].steps // [] | [.[] | select(.conclusion == \"failure\" or .conclusion == \"cancelled\" or .conclusion == \"timed_out\") | .name] | join(\"\n\")" <<< "$bad_jobs_json")"

        safe_name="$(sanitize "$j_name" 120 link)"
        [[ -n "$safe_name" ]] || safe_name="job $j_id"
        if [[ "$j_id" =~ ^[1-9][0-9]*$ ]]; then
          j_url="https://github.com/$GITHUB_REPOSITORY/actions/runs/$run_id/job/$j_id"
          out+=$'\n'"- [\`$safe_name\`]($j_url)"
        else
          out+=$'\n'"- \`$safe_name\`"
        fi

        if [[ "$j_no_runner" == "true" ]]; then
          status_note=" (\`$j_concl\`, no runner acquired)"
        else
          status_note=" (\`$j_concl\`)"
        fi
        out+="$status_note"

        if [[ -n "$j_steps_raw" ]]; then
          step_note=""
          local s_name safe_step
          while IFS= read -r s_name; do
            [[ -n "$s_name" ]] || continue
            safe_step="$(sanitize "$s_name" 100 inline)"
            if [[ -n "$step_note" ]]; then
              step_note+=", \`$safe_step\`"
            else
              step_note="\`$safe_step\`"
            fi
          done <<< "$j_steps_raw"
          if [[ -n "$step_note" ]]; then
            out+=" — failed step: $step_note"
          fi
        fi

        if [[ "$j_id" =~ ^[1-9][0-9]*$ ]]; then
          local ann_json ann_count a_idx a_path a_line a_msg safe_loc safe_msg
          if ann_json="$(gh api --paginate "repos/$GITHUB_REPOSITORY/check-runs/$j_id/annotations?per_page=100" \
            --jq '.[] | select(.annotation_level == "failure")' 2> /dev/null | jq -s '
              (map(select((.message // "") != "Process completed with exit code 1."))) as $specific
              | (if ($specific | length) > 0 then $specific else . end)
              | .[:'"$MAX_ANNOTATIONS"']
            ' 2> /dev/null)" && [[ -n "$ann_json" ]]; then
            ann_count="$(jq 'length' <<< "$ann_json")"
            for ((a_idx = 0; a_idx < ann_count; a_idx++)); do
              a_path="$(jq -r ".[$a_idx].path // \"\"" <<< "$ann_json")"
              a_line="$(jq -r ".[$a_idx].start_line // \"\"" <<< "$ann_json")"
              a_msg="$(jq -r ".[$a_idx].message // \"\"" <<< "$ann_json")"
              safe_msg="$(sanitize "$a_msg" "$MAX_ANNOTATION_LEN" inline)"
              [[ -n "$safe_msg" ]] || continue
              if [[ -n "$a_path" && "$a_path" != ".github" ]]; then
                safe_loc="$(sanitize "$a_path" 80 inline)"
                if [[ "$a_line" =~ ^[1-9][0-9]*$ ]]; then
                  out+=$'\n'"  - \`$safe_loc:$a_line\`: \`$safe_msg\`"
                else
                  out+=$'\n'"  - \`$safe_loc\`: \`$safe_msg\`"
                fi
              else
                out+=$'\n'"  - \`$safe_msg\`"
              fi
            done
          fi
        fi
      done
      if ((bad_count > MAX_JOBS)); then
        out+=$'\n'"- _...and $((bad_count - MAX_JOBS)) more unsuccessful jobs._"
      fi
    fi
  else
    out+=$'\n'"- **Jobs**: _Could not fetch job details from GitHub API._"
  fi

  out+=$'\n\n'"This issue is closed once the newest \`full-check.yml\` run on \`main\` passes."
  if ((${#out} > MAX_BODY_LEN)); then
    out="${out:0:$MAX_BODY_LEN}"$'\n\n'"_(truncated)_"
  fi
  printf '%s' "$out"
}

# The newest run on main, nightly or by hand, at its newest attempt.
run="$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/full-check.yml/runs?branch=main&per_page=1" \
  --jq '.workflow_runs[0] // empty')"
[[ -n "$run" ]] || exit 0
# The run's field $1 as JSON, which keeps a string's quotes and spells out every character in it,
# so that a check of it sees the field whole.
field() {
  jq -c --arg name "$1" '.[$name]' <<< "$run"
}
status="$(field status)"
[[ "$status" == '"completed"' ]] || exit 0

id="$(field id)"
attempt="$(field run_attempt)"
sha="$(field head_sha)"
conclusion="$(field conclusion)"
[[ "$id" =~ ^[1-9][0-9]*$ ]] || refuse id "a number"
[[ "$attempt" =~ ^[1-9][0-9]*$ ]] || refuse attempt "a number"
[[ "$sha" =~ ^\"[0-9a-f]{40}\"$ ]] || refuse commit "a full sha"
[[ "$conclusion" =~ ^\"($CONCLUSIONS)\"$ ]] || refuse conclusion "one of GitHub's"
# Of its form, each string holds no quote but its own two.
sha="${sha//\"/}"
conclusion="${conclusion//\"/}"
case "$conclusion" in
  success | failure | cancelled | timed_out | startup_failure) ;;
  *) exit 0 ;;
esac
url="https://github.com/$GITHUB_REPOSITORY/actions/runs/$id"
commit_url="https://github.com/$GITHUB_REPOSITORY/commit/$sha"
short_sha="${sha:0:7}"
# Every post names its attempt so: an attempt is told once, however many alerts look at it.
told="(run $id attempt $attempt)"

event="$(jq -r '.event // ""' <<< "$run")"
[[ "$event" =~ ^[a-z0-9_]+$ ]] || event=""
raw_subject="$(jq -r '((.head_commit.message // "") | split("\n")[0]) // ""' <<< "$run")"
subject=""
if [[ -n "$raw_subject" ]]; then
  subject="$(sanitize "$raw_subject" "$MAX_SUBJECT_LEN" inline)"
fi

issue="$(gh api --paginate "repos/$GITHUB_REPOSITORY/issues?state=open&per_page=100" \
  --jq ".[] | select(.pull_request == null and .user.login == \"$AUTHOR\" and .title == \"$TITLE\")
    | .number")"
issue="${issue%%$'\n'*}"
# What this workflow posted on the issue already: its body and the workflow's own comments.
said=""
if [[ -n "$issue" ]]; then
  body="$(gh api "repos/$GITHUB_REPOSITORY/issues/$issue" --jq .body)"
  comments="$(gh api --paginate "repos/$GITHUB_REPOSITORY/issues/$issue/comments?per_page=100" \
    --jq ".[] | select(.user.login == \"$AUTHOR\") | .body")"
  said="$body"$'\n'"$comments"
fi

if [[ "$conclusion" == success ]]; then
  [[ -n "$issue" ]] || exit 0
  # A close that failed after its comment is tried again, without the comment.
  if [[ "$said" != *"$told"* ]]; then
    gh api -X POST "repos/$GITHUB_REPOSITORY/issues/$issue/comments" --silent \
      -f body="The newest \`full-check.yml\` run on \`main\`, on commit [\`$short_sha\`]($commit_url), passed $told: $url"
  fi
  gh api -X PATCH "repos/$GITHUB_REPOSITORY/issues/$issue" --silent -f state=closed
  exit 0
fi

[[ "$said" != *"$told"* ]] || exit 0
# A first attempt not told yet, whose every unsuccessful job no runner took, is rerun instead.
if [[ "$attempt" == 1 ]] && runnerless "$id" && rerun "$id"; then
  note="No runner took the jobs that did not pass in the first attempt of the newest full-check.yml run on"
  note+=" main, on commit $sha, which ended with the conclusion $conclusion (run $id attempt 1):"
  note+=" they are rerun, as attempt 2: $url"
  echo "$note"
  echo "$note" >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi
text="$(format_red_body "$id" "$attempt" "$sha" "$conclusion" "$event" "$subject")"
if [[ -n "$issue" ]]; then
  gh api -X POST "repos/$GITHUB_REPOSITORY/issues/$issue/comments" --silent -f body="$text"
else
  gh api -X POST "repos/$GITHUB_REPOSITORY/issues" --silent -f title="$TITLE" -f body="$text"
fi
