# What is tracked of the paths said put back as the index has it, and what is not removed: both, of
# a directory that holds both. Git removes a file it cannot put back, so whether a partial clone is
# without any is looked at first.
if is_partial; then
  changed=$(g diff-files --no-abbrev --ignore-submodules=all -- "$@") || exit
  lacks=$(lacking "$changed")
  [ -z "$lacks" ] || {
    echo "this partial clone is without what $lacks were in the index, and nothing is fetched to put" \
      'them back: `git diff`, run there, fetches it' >&2
    exit 6
  }
fi
for p in "$@"; do
  if [ -n "$(g ls-files -- "$p" | head -n 1)" ]; then
    g restore --worktree -- "$p" || exit
  fi
  g clean -f -d -q -- "$p" || exit
done
