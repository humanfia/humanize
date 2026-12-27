# Searches for a pattern under a path, saying no more lines than asked for, and then grep's own
# status as the last line of its errors. $1: the pattern; $2: the path, from the working
# directory; $3: how many lines. A directory is gone into and seen to be inside before it is
# searched, so that a link put in its place since is not, and its files are said from `./`. The
# file's name is said of one file too, and ends with a NUL. A grep that knows no --null, as
# BusyBox's, is had to say so by each, and one that may go through links is given a directory's
# files by it. BusyBox's reads no pattern before it has a line.
top=$(pwd -P)
at=$2
if [ -d "./$2" ]; then
  cd "./$2" 2>/dev/null || { echo 2 >&2; exit; }
  case $(pwd -P)/ in
    "${top%/}"/*) at=. ;;
    *) printf '%s\n2\n' "$2 leads out of $top" >&2; exit ;;
  esac
fi
asks
if [ -n "$named" ] && { [ -n "$stays" ] || [ "$at" != . ]; }; then
  # A link that is asked for itself is gone through, which a Mac's does not do where it recurses.
  case $at in .) within=-r ;; *) within= ;; esac
  { grep $within -nIsHE --null -e "$1" -- "$at"; echo "$?" >&2; } | head -n "$3"
elif echo | grep -E -e "$1" >/dev/null; [ "$?" -lt 2 ]; then
  most=$3
  # A file is said as it was asked for, by a name find would read as an option were it a dash's.
  case $at in .) as= ;; *) as=$at at=./$at ;; esac
  each -nE "$1" -H "$at" -type f
  echo 0 >&2
else
  echo 2 >&2
fi
