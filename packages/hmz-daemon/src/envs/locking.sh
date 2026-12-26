# Whose the lock on the index is. A rewind has `<index>.lock` from its start to its end, as any git at
# work there does, and says so in it: `hmz-rewind`, its pid, and where that pid is one.
index=$($git rev-parse --git-path index)
case $index in /*) ;; *) index=$PWD/$index ;; esac
place="$(uname -n) $(readlink "/proc/$$/ns/pid" 2>/dev/null || :)"
mark="hmz-rewind $$ $place"
marked() {
  said=
  { IFS= read -r said <"$index.lock"; } 2>/dev/null || [ -n "$said" ]
}
is_ours() { marked && [ "$said" = "$mark" ]; }
# Whether the process $1 is a rewind, which has this text to run.
is_rewind() {
  case $1 in "" | $$ | *[!0-9]*) return 1 ;; esac
  if [ -r /proc/self/cmdline ]; then grep -q hmz-rewind "/proc/$1/cmdline" 2>/dev/null
  else ps -ww -p "$1" -o command= 2>/dev/null | grep -q hmz-rewind; fi
}
# Takes away the lock of a rewind that is gone, and no other. Of one elsewhere, as in a container
# that has the repository too, nothing tells but its age.
frees() {
  marked || return 0
  case $said in "hmz-rewind "*) ;; *) return 0 ;; esac
  left=$said by=${said#* }
  at=${by#* } by=${by%% *}
  if [ "$at" = "$place" ]; then
    if is_rewind "$by"; then return 0; fi
  elif [ -z "$(find "$index.lock" -prune -mmin +60 2>/dev/null)" ]; then return 0; fi
  # Another may have done so by now, and have one of its own there.
  aside=$index.hmz-rewind.$$.aside
  mv -f -- "$index.lock" "$aside" 2>/dev/null || return 0
  { IFS= read -r said <"$aside"; } 2>/dev/null || said=
  [ "$said" = "$left" ] || ln -- "$aside" "$index.lock" 2>/dev/null || :
  rm -f -- "$aside"
}
