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
# So it does of a directory that stands where the file itself was, with what it ignores there and
# whole repositories. What git would list as new is named with a directory it is in; what it ignores
# by a name in there alone.
is_named_apart() {
  from=$1; which=$2; one=$3; shift 3
  for named in "$@"; do
    named=${named%/}
    case $named in
      ("$from") continue ;;
      ("$from"/*) ;;
      (*) [ "$which" = new ] || continue ;;
    esac
    is_named "$one" "$named" && return
  done
  return 1
}
lines() { LC_ALL=C tr '\n\000' '\001\n'; }
# The name a line says, in which \001 stands for the end of one.
unlined() {
  name=$1
  case $1 in (*"$mark"*)
    name=$(printf '%s_' "$1" | LC_ALL=C tr '\001' '\n'); name=${name%_} ;;
  esac
}
mark=$(printf '\001') tab=$(printf '\t')
keeps() {
  echo "$1 is a directory now, and $2 would be lost: move it away${3-, or discard it too}" >&2
  exit 6
}
g ls-files -s -z -- "$@" 2>/dev/null | lines | while IFS= read -r at; do
  # A repository that is tracked as one is let be.
  case $at in (160000*) continue ;; esac
  at=${at#*"$tab"}
  [ -d "$root/$at" ] || { unlined "$at"; at=$name; }
  if [ ! -d "$root/$at" ] || [ -L "$root/$at" ]; then continue; fi
  held=$(find "$root/$at" -name .git | head -n 1)
  [ -z "$held" ] || { held=${held%/.git}; keeps "$at" "the repository ${held#"$root/"}" ''; }
  for which in new ignored; do
    if [ $which = new ]; then g ls-files -o -z -- "$at"
    else g ls-files -o -i --exclude-standard -z -- "$at"
    fi | lines | while IFS= read -r one; do
      unlined "$one"
      is_named_apart "$at" $which "$name" "$@" || keeps "$at" "$name"
    done || exit
  done
done || exit
# What was discarded is told by whoever asks for it, also where git would not go on.
did=
ends() { code=$?; [ -z "$did" ] || code=7; exit $code; }
for p in "$@"; do
  if [ -n "$(g ls-files -- "$p" | head -n 1)" ]; then
    g restore --worktree -- "$p" || ends
  fi
  g clean -f -d -q -- "$p" || ends
  did=1
done
# Of what is new there, git lists as a directory only a repository, which it does not clean away.
left=$(g ls-files --others --exclude-standard -- "$@" | grep '/"\{0,1\}$')
[ -z "$left" ] || {
  echo "left as it is, being a repository of its own:" "$left" >&2
  exit 7
}
