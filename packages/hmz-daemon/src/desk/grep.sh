# Searches for a pattern under a path, saying no more lines than asked for, and then grep's own
# status as the last line of its errors. $1: the pattern; $2: the path, from the working
# directory; $3: how many lines. A directory is gone into and seen to be inside before it is
# searched, so that a link put in its place since is not, and its files are said from `./`. The
# file's name is said of one file too, and ends with a NUL where grep knows --null, which
# BusyBox's does not, and else with a colon.
top=$(pwd -P)
at=$2
if [ -d "./$2" ]; then
  cd "./$2" 2>/dev/null || { echo 2 >&2; exit; }
  case $(pwd -P)/ in
    "${top%/}"/*) at=. ;;
    *) printf '%s\n2\n' "$2 leads out of $top" >&2; exit ;;
  esac
fi
grep --null -q x /dev/null 2>/dev/null
[ "$?" -lt 2 ] && null=--null || null=
{ grep -rnIsHE $null -e "$1" -- "$at"; echo "$?" >&2; } | head -n "$3"
