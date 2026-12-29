#!/usr/bin/env bash
# Says to GITHUB_OUTPUT by which `key` the Landlock kernels a run of `full-check.yml` has are to be
# kept: WHOLE where all are there, WHOLE and their number where the run ended before, and none where
# it built no more than those of RESTORED, the key it began with.
set -euo pipefail

built=0 all=0
for version in 5.15 6.8 6.10 6.12 7.1; do
  all=$((all + 1))
  # It is put there under this name when it is whole.
  if compgen -G "$HOME/.cache/landlock-kernels/linux-$version-*/bzImage" >/dev/null; then
    built=$((built + 1))
  fi
done

key="$WHOLE-$built"
if ((built == all)); then key="$WHOLE"; fi
if ((built == 0)) || [[ "$key" == "$RESTORED" ]]; then key=""; fi
echo "$built of $all kernels are built; kept by: ${key:-nothing new}"
echo "key=$key" >> "$GITHUB_OUTPUT"
