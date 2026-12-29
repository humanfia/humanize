# Refuses where a partial clone is without what one of these files was in the index, each of which
# git is told to leave out of the worktree and is there, so that a sparse checkout spares it nothing
# and `git diff` would not fetch it.
inside() { printf '%s\n' "$1"; }
if is_partial; then
  tab=$(printf '\t')
  entries=$(g ls-files -s -- "$@") || exit
  needs "$(printf '%s\n' "$entries" |
    LC_ALL=C sed -n "s/^\([0-7]*\) \([0-9a-f]*\) 0$tab/:\1 0 \2 0 M$tab/p")" "show :FILE"
fi
