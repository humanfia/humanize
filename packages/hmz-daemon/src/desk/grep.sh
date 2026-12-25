# Searches for a pattern under a path, saying no more lines than asked for, and then grep's own
# status as the last line of its errors. $1: the pattern; $2: the path; $3: how many lines. The
# file's name is said of one file too, and ends with a NUL where grep knows --null, which
# BusyBox's does not, and else with a colon.
grep --null -q x /dev/null 2>/dev/null
[ "$?" -lt 2 ] && null=--null || null=
{ grep -rnIsHE $null -e "$1" -- "$2"; echo "$?" >&2; } | head -n "$3"
