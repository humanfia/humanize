# Has $1 hold what the rest writes. What is missing from a list is lost, and some awks and
# seds do not tell that they could not write, as on a full disk; every cat does.
keeps() {
  to=$1; shift
  failed=$({ { "$@" 3>&- || echo x >&3; } | cat >"$to" || echo x >&3; } 3>&1)
  [ -z "$failed" ] || { echo "what is here could not be listed" >&2; exit 8; }
}
# Git was told not to look at some files: those assumed unchanged, and those skipped, as what a
# sparse checkout leaves out is. One that is there all the same may be edited, and nothing says so.
# Has the index $1, a copy, be one that looks at each that is there. What was marked is named in
# $2.assumed and $2.skipped, as git quotes names.
#
# With sparse checkouts off, git takes what is outside of one for files as others are. A git from
# 2.34 on adds none of those otherwise, and one before leaves them out and does not say so.
looks() {
  sees="$git -c core.sparseCheckout=false -c core.quotePath=true"
  GIT_INDEX_FILE=$1 $sees ls-files -v >"$2.marks"
  keeps "$2.assumed" sed -n 's/^[abcdefghijklmnopqrstuvwxyz] //p' "$2.marks"
  keeps "$2.skipped" sed -n 's/^[Ss] //p' "$2.marks"
  if [ -s "$2.assumed" ]; then
    GIT_INDEX_FILE=$1 $sees update-index --no-assume-unchanged --stdin <"$2.assumed"
  fi
  if [ -s "$2.skipped" ]; then
    GIT_INDEX_FILE=$1 $sees update-index --no-skip-worktree --stdin <"$2.skipped"
    GIT_INDEX_FILE=$1 $sees ls-files -d >"$2.missing"
    keeps "$2.absent" awk 'FILENAME == ARGV[1] { skipped[$0]; next } $0 in skipped' \
      "$2.skipped" "$2.missing"
    GIT_INDEX_FILE=$1 $sees update-index --skip-worktree --stdin <"$2.absent"
  fi
}
