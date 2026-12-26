# Of each directory said, a line: 1 where rewinding this repository changes what is there, 0 where
# it does not. A repository within this one is another only where cleaning this one leaves it be.
top=$(g rev-parse --show-toplevel 2>/dev/null) && [ -n "$top" ] ||
  top=$(cd -- "$root" && pwd -P) || exit
# It takes no literal pathspec, and reads what it is given as no pattern.
ignores() (
  export $shut
  git --no-optional-locks -c core.fsmonitor=false -C "$top" check-ignore -q -- "$1" 2>/dev/null
)
# The `.hmz` at the top is left be, and that of the workspace, which is $under it.
under=$(g rev-parse --show-prefix 2>/dev/null) || under=
in_hmz() {
  case $1/ in .hmz/* | "$under".hmz/*) ;; *) return 1 ;; esac
}
for at in "$@"; do
  case $at in "~") at=$HOME ;; "~/"*) at=$HOME/${at#"~/"} ;; esac
  at=$(cd -- "$at" 2>/dev/null && pwd -P || printf '%s\n' "$at")
  case $at/ in "${top%/}"/*) ;; *) echo 0; continue ;; esac
  own=$(root=$at; g rev-parse --show-toplevel 2>/dev/null) || own=$top
  # The outermost on the way: cleaning takes one away with all that is in it, or leaves it all be.
  rest=${own#"${top%/}/"}/ way=
  while [ "$own" != "$top" ] && [ -n "$rest" ]; do
    way=$way${way:+/}${rest%%/*} rest=${rest#*/}
    [ ! -e "$top/$way/.git" ] || break
  done
  if [ "$own" = "$top" ]; then echo 1
  elif in_hmz "$way" || ignores "./$way"; then echo 0
  else echo 1; fi
done
