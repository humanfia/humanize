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
# Whether $1 is among the names after it, or beneath one.
is_named() {
  one=$1; shift
  for named in "$@"; do
    case $one/ in ("${named%/}"/*) return ;; esac
  done
  return 1
}
# Git clears its way to a file it puts back of whatever stands where a directory of it was: a file
# or a link that is somebody's, who may not have named it. Whether git tracks the file is not asked,
# as somebody may be staging it.
for p in "$@"; do
  above=$p
  while [ "$above" != "${above%/*}" ]; do
    above=${above%/*}
    if [ -L "$root/$above" ] || { [ -e "$root/$above" ] && [ ! -d "$root/$above" ]; } &&
      ! is_named "$above" "$@"; then
      echo "$above is in the way of $p, and would be lost: move it away, or discard it too" >&2
      exit 6
    fi
  done
done
for p in "$@"; do
  if [ -n "$(g ls-files -- "$p" | head -n 1)" ]; then
    g restore --worktree -- "$p" || exit
  fi
  g clean -f -d -q -- "$p" || exit
done
# Of what is new there, git lists as a directory only a repository, which it never removes.
left=$(g ls-files --others --exclude-standard -- "$@" | grep '/"\{0,1\}$')
[ -z "$left" ] || {
  echo "left as it is, being a repository of its own:" "$left" >&2
  exit 6
}
